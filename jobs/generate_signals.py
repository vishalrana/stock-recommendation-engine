"""
Generate Signals — Canonical Production Release (Strategy 1.3 Rev B / Master Spec v2.3+)
========================================================================================
Regime-aware, gated, multi-strategy stock recommendation generator.

Pipeline Flow:
  1. Detect market regime (SPY vs 200 DMA, HMM, VIX safety override)
  2. Load US Equities Master universe with point-in-time liquidity & volume gates
  3. Scan eligible tickers across all registered canonical strategies
  4. Merge with point-in-time historical backtest metrics from ticker_metrics
  5. Apply central multi-strategy SignalRanker with strategy-specific weight vectors
  6. Calculate ATR-based targets, reach probabilities, and scale-out plans
  7. Reconcile active recommendation lifecycles against latest market data
  8. Log results with regime metadata and gate rejection breakdown

Usage:
    python -m jobs.generate_signals [--dry-run]
"""

from __future__ import annotations

import os
import re
import sys
import glob
import json
import time
import logging
import argparse
from datetime import datetime, timedelta, timezone
from io import StringIO
from typing import Any, Dict, List, Optional, Set, Tuple

import pandas as pd
import numpy as np
import requests


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src"))
sys.path.insert(0, PROJECT_ROOT)

from indicators import calculate_indicators
from downloader import fetch_ohlcv_data
from regime import get_regime
from jobs.supabase_client import get_client
from jobs.strategies import STRATEGIES
from src.data.cache_manager import get_cache_manager
from src.providers.base import DataQuality
from src.utils.metrics_cache import load_cached_metrics, save_cached_metrics
from src.strategies.target_calculator import calculate_targets
from src.filters.earnings_filter import (
    fetch_earnings_calendar,
    earnings_risk_filter,
    resolve_ticker_earnings,
    GLOBAL_EARNINGS_TRACKER,
    GLOBAL_PROVIDER_BUDGET,
    reset_session_cache,
    EarningsStatus,
)
from src.filters.survivorship_bias import compute_reach_prob_with_survivorship
from src.quant_config import (
    STRATEGY_STOP_CONFIG,
    normalize_strategy_key,
    US_UNIVERSE_MIN_PRICE,
    US_UNIVERSE_MIN_DOLLAR_VOLUME,
    US_UNIVERSE_MIN_HISTORY_DAYS,
    US_UNIVERSE_DOLLAR_VOLUME_WINDOW,
)
from src.entry_location import evaluate_entry_location
from src.universe import (
    USEquitiesUniverseProvider,
    evaluate_point_in_time_liquidity,
    to_canonical_ticker,
    to_provider_ticker,
)

VIX_EMERGENCY_THRESHOLD: float = 40.0


def get_cache_mode(args) -> str:
    """Determine cache refresh mode based on CLI flags, env vars, and environment.

    Priority chain:
      1. --force-refresh flag  → "force"
      2. --cache-mode CLI arg  → whatever the user typed
      3. CACHE_MODE env var    → whatever is set
      4. GITHUB_ACTIONS=true   → "incremental"
      5. default               → "local"
    """
    if args.force_refresh:
        return "force"
    if hasattr(args, "cache_mode") and args.cache_mode:
        return args.cache_mode
    env_mode = os.environ.get("CACHE_MODE", "").lower()
    if env_mode in ("local", "incremental", "force"):
        return env_mode
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return "incremental"
    return "local"

# Strategy activation by market regime
REGIME_STRATEGY_MAP = {
    "bull": [
        "Pullback Recovery",
        "Trend Following",
        "Sector Rotation",
        "Post-Earnings Drift",
        # "52-Week High" switched off 2026-10-10: 72% of issued ideas and the weakest strategy.
        # Without it, beta-adjusted return per idea improved by +0.23%/trade (CI +0.02 to +0.45) over
        # the full backtest and +0.36 (CI +0.04 to +0.67) in the late period; stricter 52-week rules
        # did less well (CLAUDE.md, "52-Week High decision"). Re-adding it requires a new backtest.
        "Cross-Sectional Momentum",
    ],
    "sideways": [
        "Pullback Recovery",
        "Mean Reversion",
        "Sector Rotation",
        "Post-Earnings Drift",
        "Cross-Sectional Momentum",
    ],
    "bear": [
        "Mean Reversion",
        "Post-Earnings Drift",
        # Defensive only: no trend following, no 52-week high, no cross-sectional
    ],
}

BLACKLIST = {"XYZ", "TEST", "PLACEHOLDER"}

# Incremental downloads re-request the last week as well. Yahoo serves a ticker's whole date
# range in one request, so the overlap costs no extra requests and refills any bars a failed
# chunk missed on an earlier run.
INCREMENTAL_OVERLAP_DAYS = 7
MAX_STALE_TICKER_SHARE = 0.01   # more tickers than this without the session's bar: the scan is stale_data
TOP_N = 3

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)


def load_sp500_nasdaq_universe() -> tuple[list, dict, dict]:
    """Load S&P 500 + Nasdaq-100 universe from Wikipedia (deduplicated) as benchmark set."""
    tickers: list[str] = []
    company_names: dict[str, str] = {}
    industries: dict[str, str] = {}
    sp500_set: set[str] = set()

    try:
        logger.info("Fetching S&P 500 company info from Wikipedia...")
        url = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
        response = requests.get(
            url,
            headers={"User-Agent": "stock-recommendation-engine/1.3b"},
            timeout=15,
        )
        response.raise_for_status()
        raw_table = pd.read_html(StringIO(response.text))[0]
        for _, row in raw_table.iterrows():
            ticker = str(row["Symbol"]).strip().upper().replace(".", "-")
            if ticker in BLACKLIST:
                continue
            tickers.append(ticker)
            sp500_set.add(ticker)
            company_names[ticker] = str(row["Security"]).strip()
            industries[ticker] = str(row["GICS Sub-Industry"]).strip()
        logger.info("S&P 500: loaded %d tickers from Wikipedia.", len(sp500_set))
    except Exception as e:
        # No substitute list: the old fallback (a 100-row outputs/backtest_summary.csv) silently
        # shrank the universe. Without the S&P 500 list the benchmark has not loaded.
        logger.error("S&P 500 Wikipedia fetch failed: %s. Benchmark universe unavailable.", e)
        return [], {}, {}

    sp500_count = len(sp500_set)
    ndx_unique_count = 0
    try:
        logger.info("Fetching Nasdaq-100 company info from Wikipedia...")
        ndx_url = "https://en.wikipedia.org/wiki/Nasdaq-100"
        ndx_response = requests.get(
            ndx_url,
            headers={"User-Agent": "stock-recommendation-engine/1.3b"},
            timeout=15,
        )
        ndx_response.raise_for_status()
        ndx_tables = pd.read_html(StringIO(ndx_response.text))
        ndx_table = None
        for t in ndx_tables:
            if "Ticker" in t.columns:
                ndx_table = t
                break
        if ndx_table is not None:
            for _, row in ndx_table.iterrows():
                ticker = str(row["Ticker"]).strip().upper().replace(".", "-")
                if ticker in BLACKLIST or ticker in sp500_set:
                    continue
                tickers.append(ticker)
                company_names[ticker] = str(row.get("Company", ticker)).strip()
                industries[ticker] = str(row.get("GICS Sector", "Unknown")).strip()
                ndx_unique_count += 1
            logger.info("Nasdaq-100: added %d non-overlapping tickers.", ndx_unique_count)
        else:
            logger.warning("Nasdaq-100 Wikipedia table not found. Skipping NDX expansion.")
    except Exception as e:
        logger.warning("Nasdaq-100 Wikipedia fetch failed: %s. Skipping NDX expansion.", e)

    logger.info(
        "Universe: %d S&P 500 + %d Nasdaq-100 non-overlapping = %d total tickers",
        sp500_count,
        ndx_unique_count,
        len(tickers),
    )
    return tickers, company_names, industries


LAST_UNIVERSE_IS_FALLBACK: bool = False


def is_universe_degraded() -> bool:
    """Return whether the most recently loaded universe degraded from broad to fallback."""
    global LAST_UNIVERSE_IS_FALLBACK
    return LAST_UNIVERSE_IS_FALLBACK


def load_universe(source: Optional[str] = None) -> tuple[list, dict, dict]:
    """
    Load stock discovery universe.
    Governed by UNIVERSE_SOURCE env var or argument:
      - 'expanded' (default): Broad US-listed common equities from USEquitiesUniverseProvider
      - 'benchmark' / 'sp500_nasdaq': S&P 500 + Nasdaq-100 constituents
    """
    global LAST_UNIVERSE_IS_FALLBACK
    if source is None:
        source = os.environ.get("UNIVERSE_SOURCE", "expanded").lower()

    if source in {"benchmark", "sp500_nasdaq", "legacy"}:
        LAST_UNIVERSE_IS_FALLBACK = False
        logger.info("Loading benchmark universe (S&P 500 + Nasdaq-100)...")
        return load_sp500_nasdaq_universe()

    try:
        provider = USEquitiesUniverseProvider()
        records = provider.get_universe()
        if not records or getattr(provider, "is_fallback", False):
            LAST_UNIVERSE_IS_FALLBACK = True
            logger.warning("[UNIVERSE DEGRADED] USEquitiesUniverseProvider degraded to fallback. Loading the benchmark universe.")
            return load_sp500_nasdaq_universe()

        tickers = []
        company_names = {}
        industries = {}
        for r in records:
            t = r.data_provider_ticker
            if t in BLACKLIST:
                continue
            tickers.append(t)
            company_names[t] = r.company_name
            industries[t] = r.sector if r.sector and r.sector != "Unknown" else r.industry

        LAST_UNIVERSE_IS_FALLBACK = False
        logger.info("Loaded broad US equity universe: %d eligible common equities.", len(tickers))
        return tickers, company_names, industries
    except Exception as e:
        LAST_UNIVERSE_IS_FALLBACK = True
        logger.error("[UNIVERSE DEGRADED] Failed to load broad US universe: %s. Falling back to S&P/Nasdaq benchmark...", e)
        return load_sp500_nasdaq_universe()


def load_etf_universe() -> list[str]:
    """Load sector ETF universe."""
    from jobs.strategies.sector_rotation import SECTOR_ETFS
    return list(SECTOR_ETFS.keys())


def run_cross_sectional_screen(universe: list[str], cache_manager, as_of_date: Optional[str] = None,
                               ranking: Optional[dict] = None) -> list[tuple]:
    """
    Cross-Sectional Momentum pre-screen for the scan session: the backtest's definition
    (src/pipeline_steps.cross_sectional_screen) on the cached closes of the last 120 days, so both
    rank the same stocks the same way. Returns [(ticker, 63-session return %), ...]. A `ranking` dict
    is filled with the session's full ranking (session, ranked, cutoff, rows of ticker, 63-session
    return %, rank), which the nightly saves for the parity replay.
    """
    from src.pipeline_steps import cross_sectional_screen
    ref_dt = datetime.fromisoformat(as_of_date).date() if as_of_date else datetime.now().date()
    start_date_str = (ref_dt - timedelta(days=120)).isoformat()
    closes = {}
    for ticker in universe:
        try:
            raw = cache_manager.get_ticker_history(ticker, start_date_str, ref_dt.isoformat())
            if raw is not None and len(raw):
                closes[ticker] = raw["CLOSE" if "CLOSE" in raw.columns else "Close"]
        except Exception:
            continue
    if not closes:
        logger.info("[CROSS-SECTIONAL] No closes available; returning empty candidate list.")
        return []
    frame = pd.DataFrame(closes).sort_index()
    frame.index = pd.DatetimeIndex(frame.index).tz_localize(None).normalize()
    frame = frame.loc[:pd.Timestamp(ref_dt)]
    if frame.empty:
        return []
    top = cross_sectional_screen(frame).get(frame.index[-1], [])
    logger.info("[CROSS-SECTIONAL] %s: top 15%% of 63-session returns selects %d candidates.",
                frame.index[-1].date(), len(top))
    if ranking is not None:
        from src.pipeline_steps import cross_sectional_ranking
        r = cross_sectional_ranking(frame, frame.index[-1])
        ranking.update(session=frame.index[-1].date().isoformat(), ranked=len(r), cutoff=len(top), rows=r.values.tolist())
    return top


def load_metrics(ticker: str, metrics_map: dict, company_names: dict, industries: dict) -> dict:
    """Build per-ticker metrics dict for strategy scan using Bayesian shrinkage (Section 2)."""
    from src.utils.metrics_pipeline import build_hardened_metrics
    t_up = ticker.upper()
    m_record = metrics_map.get(t_up)
    hardened = build_hardened_metrics(ticker=t_up, raw_record=m_record)
    hardened["company_name"] = company_names.get(ticker, ticker)
    hardened["industry"] = industries.get(ticker, "Unknown")
    return hardened



def _attach_context(c: dict, data: tuple, in_score: bool) -> None:
    """
    Store fetched context on a candidate. With in_score=False (production since 2026-10-20) the
    fields are kept for display, and the composite score excludes context exactly as the backtest
    does (context_available=False, remaining weights renormalized).
    """
    (c["context_score"], c["context_analyst"], c["context_earnings"], c["context_fundamental"], c["context_news"],
     c["de_ratio"], c["current_ratio"], c["earnings_surprise_pct"], c["finbert_sentiment"], c["target_consensus"],
     c["pe_ratio"], c["context_max_points"]) = data
    c["context_available"] = bool(in_score)
    if not in_score:
        c["context_max_points"] = None


def _mark_context_unavailable(c: dict) -> None:
    """
    Context data could not be obtained (provider failure, timeout, or NLP skipped).
    The composite score then excludes the context component and renormalizes the
    remaining weights, instead of scoring the missing data as a genuine 0.
    """
    c["context_available"] = False
    c["context_score"] = None
    c["context_max_points"] = None
    c["context_analyst"] = 0.0
    c["context_earnings"] = 0.0
    c["context_fundamental"] = 0.0
    c["context_news"] = 0.0
    c["de_ratio"] = None
    c["current_ratio"] = None
    c["earnings_surprise_pct"] = None
    c["finbert_sentiment"] = None
    c["target_consensus"] = None


def attach_relative_strength(candidates: list, cache_manager, stock_universe: list, etf_tickers: list,
                             start: str, end: str) -> int:
    """
    12-1 month relative-strength percentile (MOMENTUM_MODEL "relative_strength_12m") for each
    candidate on the scan date: stocks ranked among the liquid universe stocks, sector ETFs among
    sector ETFs. Uses the cached history of the whole universe, so a targeted refresh ranks against
    the same cross-section as the nightly scan. Returns the size of the ranked cross-section.
    """
    from src.pipeline_steps import relative_strength_percentiles
    etfs = {t.upper() for t in etf_tickers}

    def _closes(tickers, liquid_only):
        cols = {}
        for t in tickers:
            raw = cache_manager.get_ticker_history(t, start, end)
            if raw is None or raw.empty:
                continue
            if liquid_only:
                ok, _, _ = evaluate_point_in_time_liquidity(
                    raw, as_of_date=end, min_price=US_UNIVERSE_MIN_PRICE,
                    min_dollar_volume=US_UNIVERSE_MIN_DOLLAR_VOLUME,
                    min_history_days=US_UNIVERSE_MIN_HISTORY_DAYS,
                    dollar_volume_window=US_UNIVERSE_DOLLAR_VOLUME_WINDOW,
                )
                if not ok:
                    continue
            close_col = "CLOSE" if "CLOSE" in raw.columns else "Close"
            cols[t.upper()] = raw[close_col]
        return pd.DataFrame(cols).sort_index()

    rs: Dict[str, float] = {}
    stocks = [t.upper() for t in stock_universe if t.upper() not in etfs and t.upper() not in BLACKLIST]
    for tickers, liquid_only in ((stocks, True), (sorted(etfs), False)):
        closes = _closes(tickers, liquid_only)
        if closes.empty:
            continue
        last = relative_strength_percentiles(closes).iloc[-1]
        rs.update({t: float(v) for t, v in last.items() if np.isfinite(v)})
    for c in candidates:
        c["rs_percentile_12m"] = rs.get(str(c.get("ticker", "")).upper())
    return len(rs)


def deduplicate_by_ticker(signals: list[dict]) -> list[dict]:
    """Keep highest quality_score per ticker."""
    best: dict[str, dict] = {}
    for sig in signals:
        ticker = sig["ticker"]
        if ticker not in best or sig["quality_score"] > best[ticker]["quality_score"]:
            best[ticker] = sig
    return list(best.values())


# Analytical fields refreshed on an open recommendation when it still qualifies.
# Trade parameters (entry, stop, targets, reach probabilities, R:R) and strategy identity
# are frozen at issuance and never overwritten by a later scan.
REFRESHABLE_ANALYTICS_FIELDS = (
    "composite_score", "score", "quality_score", "tier_label",
    "current_rsi", "volume_ratio", "adx_value", "macd_histogram", "ema20",
    "pe_ratio", "de_ratio", "current_ratio", "eps_ttm", "fundamentals_source", "fundamentals_as_of",
    "negative_equity",
)

# Columns added by migration_lifecycle_replay_and_pe.sql; dropped and retried if not yet migrated.
OPTIONAL_LIFECYCLE_COLUMNS = ("entry_fill_price", "position_state", "current_stop", "pe_ratio",
                              "eps_ttm", "fundamentals_source", "fundamentals_as_of", "negative_equity")

# Insert columns added by later migrations; dropped and retried if the table is not yet migrated.
OPTIONAL_INSERT_COLUMNS = (
    "reference_entry_price", "weighted_scaleout_rr", "entry_location_zone", "pe_ratio",
    "reach_prob_t1_ci_low", "reach_prob_t1_ci_high", "reach_prob_effective_samples",
    "reach_prob_source", "strategy_win_rate", "strategy_expectancy_pct", "strategy_trades",
    "strategy_beta_adjusted_pct", "strategy_excess_vs_spy_pct",
    "eps_ttm", "fundamentals_source", "fundamentals_as_of", "negative_equity",
    "strategy_expected_r", "strategy_exit_stop_pct", "strategy_exit_target_pct", "strategy_exit_expiry_pct",
    "strategy_t2_hit_pct", "strategy_t3_hit_pct", "earnings_unknown", "event_lock_unknown",
)

# Used only when a recommendation's strategy is unknown (no holding period to apply).
NO_EXPIRY_HOLDING_DAYS = 10 ** 9


_MISSING_COLUMN_PATTERNS = (
    re.compile(r"Could not find the '([A-Za-z0-9_]+)' column"),   # PostgREST PGRST204
    re.compile(r'column "([A-Za-z0-9_]+)"[^"]* does not exist'),  # Postgres 42703
)


def _missing_column(err: Exception) -> Optional[str]:
    text = str(err)
    for pattern in _MISSING_COLUMN_PATTERNS:
        m = pattern.search(text)
        if m:
            return m.group(1)
    return None


def write_with_missing_column_retry(write, rows, allowed_to_drop, max_retries: int = 20):
    """
    Run write(rows), dropping ONLY the column(s) the database reports as missing and retrying.
    Previously one unmigrated column caused every optional field (P/E, strategy evidence, ...)
    to be discarded. Only columns in allowed_to_drop may be removed; anything else re-raises.
    rows: dict or list of dicts (mutated copies are used). Returns the dropped column names.
    """
    single = isinstance(rows, dict)
    payload = [dict(rows)] if single else [dict(r) for r in rows]
    dropped = []
    for _ in range(max_retries):
        try:
            write(payload[0] if single else payload)
            if dropped:
                logger.warning("[SCHEMA] Wrote without unmigrated column(s) %s. Apply the pending Supabase migrations.", dropped)
            return dropped
        except Exception as e:
            col = _missing_column(e)
            if not col or col not in allowed_to_drop or col in dropped:
                raise
            dropped.append(col)
            for r in payload:
                r.pop(col, None)
    raise RuntimeError(f"Too many missing columns: {dropped}")


def _safe_signal_update(supabase, signal_id: str, fields: dict) -> None:
    """Update one signals row by id, dropping only unmigrated optional columns."""
    write_with_missing_column_retry(
        lambda f: supabase.table("signals").update(f).eq("id", signal_id).execute(),
        fields,
        allowed_to_drop=set(OPTIONAL_LIFECYCLE_COLUMNS) | set(OPTIONAL_INSERT_COLUMNS),
    )


PROVIDER_HEALTH: Dict[str, Any] = {}

UNIVERSE_UNAVAILABLE_MESSAGE = (
    "Neither the broad universe nor the S&P 500 + Nasdaq-100 benchmark loaded; "
    "no new ideas published, lifecycle tracking of open ideas ran"
)


def open_idea_tickers(supabase) -> List[str]:
    """Tickers of open / pending ideas (tracked even when no universe loads)."""
    rows = supabase.table("signals").select("ticker").in_("status", ["open", "pending"]).execute().data or []
    return sorted({str(r["ticker"]).upper() for r in rows if r.get("ticker")})


def record_universe_unavailable(supabase, scan_date: str, regime: str, dry_run: bool, tracked: int) -> Dict[str, Any]:
    """Log the degraded status of a nightly that could load no universe (no ideas were published)."""
    row = {
        "scan_date": scan_date,
        "tickers_scanned": 0,
        "signals_generated": 0,
        "signals_qualified": 0,
        "signals_recommended": 0,
        "status": "degraded_universe",
        "error_message": f"{UNIVERSE_UNAVAILABLE_MESSAGE} ({tracked} open ideas tracked)",
        "regime": regime,
    }
    logger.error("[UNIVERSE UNAVAILABLE] %s", row["error_message"])
    if not dry_run and supabase is not None:
        try:
            supabase.table("scan_log").upsert(row, on_conflict="scan_date").execute()
        except Exception as e:
            logger.error("Failed to record degraded scan status: %s", e)
    return {"status": "degraded_universe", "error_message": row["error_message"], "tracked_open_ideas": tracked}


def _github_notice(title: str, message: str) -> None:
    """Emit a GitHub Actions annotation (readable via the public check-runs API)."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        safe = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::notice title={title}::{safe}", flush=True)


def report_provider_health() -> str:
    """One-line summary of data-provider health for logs and the GitHub run page."""
    from src.providers.context.sec_fundamentals import get_sec_provider
    sec = get_sec_provider()
    parts = [f"SEC {'on' if sec.available else 'OFF (set SEC_USER_AGENT)'} req={sec.stats['requests']} ok={sec.stats['ok']} "
             f"failed={sec.stats['failed']} cache={sec.stats['cache_hits']} no_cik={sec.stats['no_cik']}"]
    if _DISPLAY_METADATA is not None:
        PROVIDER_HEALTH["open_ideas_metadata"] = dict(_DISPLAY_METADATA.stats)
    if _SEC_FILINGS is not None:   # earnings dates: refused = responses in the other acceptanceDateTime convention
        PROVIDER_HEALTH["sec_filings"] = dict(_SEC_FILINGS.stats, convention=_SEC_FILINGS._convention)
    for name, stats in PROVIDER_HEALTH.items():
        parts.append(f"{name}: " + " ".join(f"{k}={v}" for k, v in stats.items()))
    line = " | ".join(parts)
    logger.info("[PROVIDER HEALTH] %s", line)
    _github_notice("Provider health", line)
    return line


_DISPLAY_METADATA = None


DISPLAY_FUNDAMENTAL_FIELDS = ("pe_ratio", "de_ratio", "current_ratio", "eps_ttm", "fundamentals_source",
                              "fundamentals_as_of", "negative_equity")


_SEC_FILINGS = None


def _sec_filings():
    global _SEC_FILINGS
    if _SEC_FILINGS is None:
        from src.providers.context.sec_filings import SecFilingsProvider
        _SEC_FILINGS = SecFilingsProvider()
    return _SEC_FILINGS


_RECENT_8K_CIKS: Optional[set] = None   # CIKs with an 8-K in the last days (None: index unavailable)
_EVENTS_CACHE: Dict[str, Any] = {}
_SEC_UNAVAILABLE: Dict[str, str] = {}    # ticker -> trade_hygiene.SEC_UNAVAILABLE_CAUSES key, this run
_SEC_REJECTIONS: Dict[str, int] = {}     # cause -> new ideas rejected for it, this run


def _prepare_sec_earnings(as_of, lookback_days: int = 10) -> None:
    """
    Make SEC 8-K item 2.02 events the scan's earnings source (src/earnings_pit.py), as in the backtest.
    Companies with an 8-K in EDGAR's daily index over the last `lookback_days` get their cached
    filings refetched, so a report filed since the last run is seen tonight.
    """
    global _RECENT_8K_CIKS
    from src.earnings_pit import set_events_lookup
    _EVENTS_CACHE.clear()
    _SEC_UNAVAILABLE.clear()
    _SEC_REJECTIONS.clear()
    _RECENT_8K_CIKS = None
    prov = _sec_filings()
    if prov.available:
        try:
            from src.swing.live import daily_index
            ciks = set()
            for k in range(lookback_days + 1):
                idx = daily_index(as_of - timedelta(days=k), prov.sec)
                if idx is not None and len(idx):
                    ciks |= set(idx.loc[idx["form"].isin(["8-K", "8-K/A"]), "cik"].astype(int))
            _RECENT_8K_CIKS = ciks
            for cik in ciks:
                path = prov._path(cik)
                if os.path.exists(path):
                    with open(path, encoding="utf-8") as f:
                        doc = json.load(f)
                    if doc.get("fetched_at"):
                        doc["fetched_at"] = 0   # refetch the recent block when this company is needed
                        with open(path, "w", encoding="utf-8") as f:
                            json.dump(doc, f)
            logger.info("[SEC EARNINGS] %d companies filed an 8-K in the last %d days", len(ciks), lookback_days)
        except Exception as idx_err:
            logger.warning("[SEC EARNINGS] EDGAR daily index unavailable (%s); every needed company is read in full.", idx_err)
            _RECENT_8K_CIKS = None
    else:
        logger.warning("[SEC EARNINGS] SEC_USER_AGENT not set: no earnings dates; PEAD finds no reports, "
                       "new ideas fail the earnings gate (SEC unavailable) and the run is degraded_sec.")
    set_events_lookup(_ticker_earnings_events)


def _ticker_earnings_events(ticker: str, recent_only: bool = False):
    """A ticker's SEC 8-K item 2.02 events (None without SEC data). recent_only: [] when the company
    filed no 8-K recently, so PEAD (a report within 5 days) skips it without a request."""
    from src.providers.context.sec_filings import earnings_events
    prov = _sec_filings()
    if not prov.available:
        _SEC_UNAVAILABLE[ticker] = "no_user_agent"
        return None
    if recent_only and _RECENT_8K_CIKS is not None and ticker not in _EVENTS_CACHE:
        cik = prov.sec.cik_for(ticker)
        if cik is None or int(cik) not in _RECENT_8K_CIKS:
            return []
    if ticker not in _EVENTS_CACHE:
        filings = prov.filings(ticker)
        _EVENTS_CACHE[ticker] = earnings_events(filings) if filings is not None else None
        if filings is None:
            _SEC_UNAVAILABLE[ticker] = "no_cik" if prov.sec.cik_for(ticker) is None else "fetch_failed"
    return _EVENTS_CACHE[ticker]


SEC_MAX_FETCH_FAILED_PCT = 5.0   # above this share of failed SEC reads the run is degraded_sec (rescanned)


def _sec_run_status() -> Tuple[Optional[str], bool]:
    """(note for scan_log.error_message, degraded) for this run's SEC earnings reads. Degraded when
    there is no SEC_USER_AGENT, every read failed, or more than SEC_MAX_FETCH_FAILED_PCT of the reads
    the run needed failed to fetch (a transient outage the 04:00 retry can repair). A missing CIK
    mapping is structural, not an outage, so it does not count toward the share."""
    usable = sum(1 for t, v in _EVENTS_CACHE.items() if v is not None)
    failed = len(_SEC_UNAVAILABLE)
    fetch_failed = sum(1 for c in _SEC_UNAVAILABLE.values() if c == "fetch_failed")
    fetch_failed_pct = 100.0 * fetch_failed / (usable + fetch_failed) if usable + fetch_failed else 0.0
    rejected = sum(_SEC_REJECTIONS.values())
    degraded = ((not _sec_filings().available) or (failed > 0 and usable == 0)
                or fetch_failed_pct > SEC_MAX_FETCH_FAILED_PCT)
    if not (rejected or degraded):
        return None, False
    causes = ", ".join(f"{k} {v}" for k, v in sorted(_SEC_REJECTIONS.items())) or "none"
    return (f"SEC earnings unavailable: {rejected} new ideas rejected ({causes}); "
            f"{usable} of {usable + failed} SEC reads usable; fetch failures {fetch_failed_pct:.1f}%"), degraded


def _trade_hygiene_rejection(sig: Dict[str, Any], ticker_df: Optional[pd.DataFrame], scan_date,
                             earnings_calendar: Optional[Dict[str, Any]]) -> Optional[str]:
    """
    Issuance filters of the profitability program (src/trade_hygiene.py), each behind its switch in
    src/quant_config.py, in the order the backtest applies them: stop cap, earnings, event lock.
    Returns the rejection reason, or None. Earnings come from SEC 8-K item 2.02 filings known at the
    decision (trade_hygiene.earnings_gate, the same function as the backtest); the provider calendar
    is shown on the card but no longer gates. An unknown report date rejects (REJECT_UNKNOWN_EARNINGS).
    """
    from src import quant_config as qc
    from src.quant_config import normalize_strategy_key
    from src.pipeline_steps import holding_days_for
    from src.trade_hygiene import SessionCalendar, earnings_gate, rr_stop_enabled, rr_stop_rejection
    from datetime import timedelta as _td

    ticker = sig["ticker"].upper()
    is_etf = bool(sig.get("is_etf")) or normalize_strategy_key(sig["strategy"]) == "sector_rotation"
    if rr_stop_enabled():
        reason = rr_stop_rejection(sig.get("entry_price"), sig.get("stop_loss"), sig.get("target_1"), sig.get("atr_14"))
        if reason:
            return f"Stop cap / R:R floor: {reason}"
    rule, reason = earnings_gate(sig["strategy"], is_etf, scan_date, _ticker_earnings_events(ticker),
                                 SessionCalendar(), holding_days_for(sig["strategy"]) or 20,
                                 unavailable_cause=_SEC_UNAVAILABLE.get(ticker))
    if rule in ("earnings_unknown", "earnings_sec_unavailable"):
        sig["earnings_unknown"] = True
    if rule == "earnings_sec_unavailable":
        cause = _SEC_UNAVAILABLE.get(ticker, "unknown")
        _SEC_REJECTIONS[cause] = _SEC_REJECTIONS.get(cause, 0) + 1
    if reason:
        sig["earnings_rejected"] = True
        return reason
    if qc.EVENT_LOCK_ENABLED and not is_etf:
        from src.providers.context.sec_filings import event_lock, price_pin, rights_days_for
        prov = _sec_filings()
        filings = prov.filings(ticker)
        if filings is None:
            sig["event_lock_unknown"] = True
        else:
            rights = prov.rights_offering_days(scan_date - _td(days=200), scan_date)
            lock = event_lock(filings, scan_date, rights_days_for(rights, prov.sec.cik_for(ticker)))
            if lock:
                return f"Event lock: {lock['form']} filed (since {lock['since']})"
        if ticker_df is not None and "CLOSE" in ticker_df.columns and len(ticker_df) > 140:
            if bool(price_pin(ticker_df["CLOSE"]).iloc[-1]):
                return "Event lock: price pinned after a > 15% move (possible pending deal)"
    return None


def _replace_history_audit(client, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Make signals_history idempotent per scan date + ticker + strategy before a write. A rerun of a
    scan date replaces the earlier run's rejected rows for the same keys (the latest run wins); a key
    that already holds a published idea's row (lifecycle outcome) is never duplicated or replaced.
    Returns the rows to insert.
    """
    keep: List[Dict[str, Any]] = []
    by_date: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        by_date.setdefault(str(r.get("scan_date")), []).append(r)
    for scan_date, batch in by_date.items():
        existing = (client.table("signals_history").select("ticker,strategy,outcome")
                    .eq("scan_date", scan_date).limit(20000).execute().data or [])
        published = {(e["ticker"], e["strategy"]) for e in existing if e.get("outcome") != "rejected"}
        audit = {(e["ticker"], e["strategy"]) for e in existing if e.get("outcome") == "rejected"}
        batch = [r for r in batch if (r["ticker"], r["strategy"]) not in published]
        replace: Dict[str, List[str]] = {}
        for r in batch:
            if (r["ticker"], r["strategy"]) in audit:
                replace.setdefault(r["strategy"], []).append(r["ticker"])
        for strategy, tickers in replace.items():
            for i in range(0, len(tickers), 100):
                (client.table("signals_history").delete().eq("scan_date", scan_date).eq("strategy", strategy)
                 .eq("outcome", "rejected").in_("ticker", tickers[i:i + 100]).execute())
        if replace:
            logger.info("[HISTORY] Rerun of %s: replaced %d earlier audit rows", scan_date, sum(map(len, replace.values())))
        keep.extend(batch)
    return keep


def _fundamentals_fields(f) -> Dict[str, Any]:
    """Display fields from a FundamentalContext (never used in scoring)."""
    if f is None or f.quality != DataQuality.VALID:
        return {}
    out: Dict[str, Any] = {}
    for key, val in (("pe_ratio", f.trailing_pe), ("de_ratio", f.debt_to_equity),
                     ("current_ratio", f.current_ratio), ("eps_ttm", f.eps_ttm)):
        try:
            out[key] = round(float(val), 4) if val is not None and np.isfinite(float(val)) else None
        except (TypeError, ValueError):
            out[key] = None
    out["fundamentals_source"] = f.source
    out["fundamentals_as_of"] = f.balance_sheet_date
    out["negative_equity"] = f.negative_equity
    return out


def _display_fundamentals(ticker: str, price: Optional[float] = None) -> Dict[str, Any]:
    """P/E, D/E, current ratio (+ EPS, source, as-of) for open ideas. SEC first, Yahoo for gaps."""
    global _DISPLAY_METADATA
    from src.providers.context.metadata_provider import MetadataProvider
    if _DISPLAY_METADATA is None:
        _DISPLAY_METADATA = MetadataProvider()
    try:
        return _fundamentals_fields(_DISPLAY_METADATA.get_fundamentals(ticker, price=price))
    except Exception:
        return {}


LIFECYCLE_SKIPPED_NO_BASIS: List[str] = []   # open ideas whose scan-date bar is not cached, this run


EXCLUSIONS_PATH = os.path.join(PROJECT_ROOT, "outputs", "nightly_exclusions.json")


def write_exclusions(session, pending, flagged, stale, cs_ranking: Optional[dict] = None) -> None:
    """The session's full lists of tickers the scan left out on purpose (pending refetch, split Yahoo
    left unadjusted, stale bar) and the Cross-Sectional ranking its screen used; the nightly uploads it
    as an artifact for the parity replay (class (a) labels, ranking comparison). scan_log.error_message
    keeps only 15 of each list."""
    try:
        os.makedirs(os.path.dirname(EXCLUSIONS_PATH), exist_ok=True)
        with open(EXCLUSIONS_PATH, "w", encoding="utf-8") as f:
            json.dump({"session": str(session)[:10], "pending": sorted(pending), "split_flagged": sorted(flagged),
                       "stale": sorted(stale), "cs_ranking": cs_ranking or None}, f, indent=1)
    except Exception as e:
        logger.warning("Could not write the exclusions file: %s", e)


def data_note(pending, flagged) -> Optional[str]:
    """Price-data items for scan_log.error_message: tickers awaiting a refetch, splits Yahoo left
    unadjusted, and open ideas skipped by the lifecycle for want of their scan-date bar."""
    def few(items):
        items = sorted(items)
        return ", ".join(items[:15]) + (f" (+{len(items) - 15})" if len(items) > 15 else "")
    parts = []
    if pending:
        parts.append(f"{len(pending)} awaiting a price refetch: {few(pending)}")
    if flagged:
        parts.append(f"{len(flagged)} with a split Yahoo left unadjusted: {few(flagged)}")
    if LIFECYCLE_SKIPPED_NO_BASIS:
        parts.append(f"lifecycle skipped, no scan-date bar: {few(LIFECYCLE_SKIPPED_NO_BASIS)}")
    return ("Price data: " + "; ".join(parts)) if parts else None


def reconcile_recommendation_lifecycle(
    supabase,
    qualified_tickers: set,
    scan_successful: bool = True,
    scanned_count: int = 0,
    min_required_scanned: int = 50,
    disqualification_reasons: dict = None,
    target_tickers: set = None,
    updated_analytics: dict = None,
    successfully_evaluated_tickers: Optional[Set[str]] = None,
    universe_is_fallback: bool = False,
    current_scan_date: Optional[str] = None,
    refresh_fundamentals: bool = False,
):
    """
    Reconcile active recommendations against market data.
    Pure recommendation engine lifecycle:
    1. Scan Failure Safeguard: If scan failed or scanned_count < min_required_scanned, skip the run
       (the next run replays the full path, so nothing is lost).
    2. Per-Ticker Data Safeguard: If price history is unavailable, skip lifecycle transition.
    3. Trade Activation Separation: A recommendation issued on scan_date D is filled at the open of the
       first bar after D (D+1). Bars on or before D are never evaluated.
    4. Full Path Replay: Every bar from D+1 through the current scan date is replayed through the
       canonical PositionScaleOutTracker (stop, T1/T2/T3 scale-outs, breakeven/T1 stop ratchets,
       STOP_FIRST ambiguity), so hits on days without a successful scan are never missed.
    5. Exits: stop, final target, or the strategy's holding period (hold_days, in trading bars from
       the fill) -> stopped / hit_t1 / hit_t2 / hit_t3 / expired, with the scale-out realized return
       measured from the D+1 fill, the bar date it occurred, and the trading-day holding period.
       Failing to requalify in a later scan is NOT an exit: the trade is measured as designed.
    6. Still Active: status 'open'; price and lifecycle state are refreshed, plus analytical fields
       when the ticker re-qualified tonight. Entry, stop, targets and strategy stay frozen as issued.
       With refresh_fundamentals=True, display fundamentals (P/E, D/E, current ratio) are refreshed
       for every open idea, re-qualified or not.

    qualified_tickers / disqualification_reasons / successfully_evaluated_tickers / universe_is_fallback
    no longer drive transitions (kept for call compatibility).

    Crucial:
    - Never touch another recommendation instance for the same ticker (exact signal_id & scan_date targeting).
    - None of these actions blacklist the stock. Tickers remain 100% eligible for future scans.
    """
    LIFECYCLE_SKIPPED_NO_BASIS.clear()
    if not scan_successful:
        logger.warning("[LIFECYCLE SAFEGUARD] Scan did not complete successfully. Skipping lifecycle reconciliation this run.")
        return

    eff_min_scanned = len(target_tickers) if target_tickers is not None else min_required_scanned
    if scanned_count < eff_min_scanned:
        logger.warning(f"[LIFECYCLE SAFEGUARD] Incomplete scan detected ({scanned_count} < {eff_min_scanned} tickers scanned). Skipping lifecycle reconciliation this run.")
        return

    try:
        from src.pipeline_steps import holding_days_for
        from jobs.supabase_client import get_bars_after, update_signals_price, update_signals_status, update_history_outcome
        from src.outcome.outcome_calculator import evaluate_signal_outcome, rebase_levels

        res = supabase.table("signals").select("id, ticker, status, stop_loss, entry_price, price, target_1, target_2, target_3, strategy, scan_date").in_("status", ["open", "pending"]).execute()
        active_signals = res.data or []

        if not active_signals:
            logger.info("No active recommendations in database for lifecycle reconciliation.")
            return

        eff_current_date = str(current_scan_date)[:10] if current_scan_date else None
        from src.data.cache_manager import get_cache_manager
        refetch_pending = get_cache_manager().pending_refetch() | get_cache_manager().split_flagged()

        logger.info("Reconciling recommendation lifecycle for %d active recommendations...", len(active_signals))
        for existing in active_signals:
            ticker = existing["ticker"].upper()
            if target_tickers is not None and ticker not in target_tickers:
                continue
            if ticker in refetch_pending:
                logger.warning(f"[LIFECYCLE DATA WARNING] {ticker}: cached history awaits a full refetch after a dividend or split, or Yahoo left a split unadjusted. Skipping lifecycle transition.")
                continue

            signal_id = existing.get("id")
            scan_date = existing.get("scan_date")
            if not scan_date:
                logger.warning(f"[LIFECYCLE DATA WARNING] {ticker}: missing scan_date. Skipping lifecycle transition.")
                continue

            # Trade activation separation: recommendations generated on scan_date D
            # only begin trade evaluation on D+1 (next trading day).
            if eff_current_date and str(scan_date)[:10] >= eff_current_date:
                logger.info(f"[LIFECYCLE SEPARATION] {ticker}: created on current scan date {scan_date}. Trade activates next trading day (D+1). Skipping stop/target evaluation.")
                continue

            # From the scan date itself: its cached close tells whether the bars were re-adjusted
            scan_day = datetime.fromisoformat(str(scan_date)[:10]).date()
            frame = get_bars_after(ticker, (scan_day - timedelta(days=1)).isoformat(), eff_current_date)
            if frame is None:
                logger.warning(f"[LIFECYCLE DATA WARNING] {ticker}: Unable to retrieve price history. Skipping lifecycle transition.")
                continue
            basis = frame[frame.index.date == scan_day]
            bars = frame[frame.index.date > scan_day]
            if bars.empty:
                logger.info(f"[LIFECYCLE SEPARATION] {ticker}: no bar after scan date {scan_date} yet. Awaiting D+1 fill.")
                continue
            if basis.empty:   # without it the stored levels cannot be put on the bars' basis: never replay unrebased
                logger.warning(f"[LIFECYCLE DATA WARNING] {ticker}: no cached bar on the scan date {scan_date}. Skipping lifecycle transition.")
                LIFECYCLE_SKIPPED_NO_BASIS.append(f"{ticker} ({str(scan_date)[:10]})")
                continue

            first_bar = bars.iloc[0]
            fill_raw = first_bar.get("OPEN")
            if fill_raw is None or pd.isna(fill_raw) or float(fill_raw) <= 0:
                logger.warning(f"[LIFECYCLE DATA WARNING] {ticker}: D+1 open price unavailable. Skipping lifecycle transition.")
                continue
            entry_fill = float(fill_raw)
            fill_idx = bars.index[0]
            entry_fill_date = fill_idx.date().isoformat() if hasattr(fill_idx, "date") else str(fill_idx)[:10]

            stop_loss = float(existing.get("stop_loss") or 0.0)
            target_1 = float(existing.get("target_1") or 0.0) or None
            target_2 = float(existing.get("target_2") or 0.0) or None
            target_3 = float(existing.get("target_3") or 0.0) or None
            if stop_loss <= 0:
                logger.warning(f"[LIFECYCLE DATA WARNING] {ticker}: missing stop loss. Skipping lifecycle transition.")
                continue
            if not target_1:
                # Legacy record without targets: only the stop or the holding period can close it.
                target_1, target_2, target_3 = float("inf"), None, None
            # A split or dividend may have re-adjusted the bars: put the levels on their basis
            (stop_loss, target_1, target_2, target_3), ratio = rebase_levels(
                (stop_loss, target_1, target_2, target_3), existing.get("entry_price"), basis["CLOSE"].iloc[-1])
            if ratio != 1.0:
                logger.info(f"[LIFECYCLE REBASE] {ticker}: cached history re-adjusted since {scan_date} (x{ratio:.4f}); stop and targets rescaled for the replay.")

            hold_days = holding_days_for(existing.get("strategy"))
            if hold_days is None:
                logger.warning(f"[LIFECYCLE DATA WARNING] {ticker}: unknown strategy '{existing.get('strategy')}'; no holding-period expiry applied.")
                hold_days = NO_EXPIRY_HOLDING_DAYS

            path = evaluate_signal_outcome(
                bars, entry_fill, stop_loss, target_1, target_2, target_3,
                max_holding_days=hold_days, ambiguity_policy="STOP_FIRST", return_open=True,
            )
            if path is None:
                logger.warning(f"[LIFECYCLE DATA WARNING] {ticker}: no valid bars after scan date. Skipping lifecycle transition.")
                continue

            # 1. Terminal outcome reached somewhere along the replayed path
            if path["is_closed"]:
                outcome = path["outcome"]
                if path.get("exit_reason") == "expiry":
                    reason = f"Holding period ended ({hold_days} trading days)"
                elif outcome == "stopped":
                    reason = "Stop loss hit"
                else:
                    reason = f"{outcome.upper()} hit"
                logger.info(f"[LIFECYCLE CLOSED] {ticker}: {outcome} ({path.get('exit_reason')}) on {path['outcome_date']} at ${path['exit_price']:.2f} ({path['realized_return_pct']:+.2f}% from fill ${entry_fill:.2f}).")
                update_signals_status(ticker, outcome, path["exit_price"], True, reason, signal_id=signal_id, exit_date=path["outcome_date"])
                update_history_outcome(
                    ticker, outcome, path["exit_price"], True, signal_id=signal_id, scan_date=scan_date,
                    sell_signal_reason=reason, return_pct=path["realized_return_pct"],
                    outcome_date=path["outcome_date"], holding_days=path["holding_days"],
                    entry_fill_price=round(entry_fill, 2),
                )
                continue

            close_price = float(path["last_close"])

            # 2. Still Active — refresh price, lifecycle state and analytical (non-trade) fields
            update_signals_price(ticker, close_price, signal_id=signal_id)
            if not signal_id:
                logger.error(f"[LIFECYCLE REFUSED] Refusing unsafe lifecycle update for {ticker}. Exact signal_id is required.")
                continue
            update_fields = {
                "status": "open",
                "entry_date": entry_fill_date,
                "entry_fill_price": round(entry_fill, 2),
                "position_state": path["outcome"],
                "current_stop": path["current_stop"],
            }
            if updated_analytics and ticker in updated_analytics:
                ana = updated_analytics[ticker]
                for k in REFRESHABLE_ANALYTICS_FIELDS:
                    if ana.get(k) is not None:
                        update_fields[k] = ana[k]
            if refresh_fundamentals:
                fund = _display_fundamentals(ticker, close_price)
                for k, v in fund.items():
                    if k not in update_fields and v is not None:
                        update_fields[k] = v
                if fund.get("negative_equity") is True:
                    update_fields["de_ratio"] = None  # an older D/E must not outlive negative equity
            try:
                _safe_signal_update(supabase, signal_id, update_fields)
            except Exception as ana_err:
                logger.warning(f"Could not update lifecycle/analytical data in signals for {ticker}: {ana_err}")
            requalified = "re-qualified" if ticker in (qualified_tickers or set()) else "not re-qualified (kept open until stop/target/holding period)"
            logger.info(f"[LIFECYCLE ACTIVE] {ticker}: {path['outcome']}, day {path['holding_days']}/{hold_days}, {requalified}.")
    except Exception as e:
        logger.warning("Could not reconcile recommendation lifecycle: %s", e)


def get_next_trading_day(date_obj):
    """Return the next trading day (skip weekends)."""
    next_day = date_obj + timedelta(days=1)
    while next_day.weekday() >= 5:  # Saturday=5, Sunday=6
        next_day += timedelta(days=1)
    return next_day


def apply_vix_override(regime, strategies):
    import yfinance as yf
    try:
        vix_ticker = yf.Ticker("^VIX")
        vix_history = vix_ticker.history(period="1d")
        if not vix_history.empty:
            vix = float(vix_history["Close"].iloc[-1])
            if vix > VIX_EMERGENCY_THRESHOLD:
                regime = "bear"
                strategies = ["Mean Reversion", "Post-Earnings Drift"]
                logger.info(f"[VIX OVERRIDE] VIX={vix:.1f} > 40 — forced bear regime")
            else:
                logger.info(f"[VIX] VIX level: {vix:.1f} (Normal)")
        else:
            logger.warning("VIX history empty, skipping VIX override check.")
    except Exception as e:
        logger.warning(f"Failed to fetch VIX info: {e}")
    return regime, strategies


def run_scan(
    dry_run: bool = False,
    cache_mode: Optional[str] = None,
    force_refresh: bool = False,
    target_tickers: Optional[List[str]] = None,
    verbose: bool = False,
    universe_source: Optional[str] = None,
    max_provider_fetches: Optional[int] = None,
) -> dict:
    start_time = time.time()

    is_targeted = target_tickers is not None and len(target_tickers) > 0

    # If dry-run is requested, set SKIP_NLP=true to bypass model loading entirely
    if dry_run:
        os.environ["SKIP_NLP"] = "true"

    if force_refresh:
        cache_mode = "force"
    elif cache_mode is None:
        cache_mode = "local" if is_targeted else "incremental"

    # Enforce request budget for external earnings provider
    if max_provider_fetches is None:
        env_budget = os.environ.get("MAX_PROVIDER_EARNINGS_FETCHES")
        if env_budget is not None:
            try:
                max_provider_fetches = int(env_budget)
            except ValueError:
                max_provider_fetches = 0
        else:
            max_provider_fetches = 0

    GLOBAL_PROVIDER_BUDGET.set_budget(max_provider_fetches)
    GLOBAL_EARNINGS_TRACKER.reset()
    reset_session_cache()

    allow_earnings_net = (max_provider_fetches > 0) and not (dry_run or cache_mode == "local")
    GLOBAL_EARNINGS_TRACKER.provider_fetching_disabled = not allow_earnings_net

    logger.info("=" * 60)
    logger.info("Strategy 1.3 Rev B — Regime-Aware Signal Generator")
    if dry_run:
        logger.info("DRY RUN ACTIVE — database writes will be skipped")
    if is_targeted:
        logger.info(f"TARGETED REFRESH ACTIVE — evaluating current ideas: {target_tickers}")
    logger.info("Cache mode: %s", cache_mode.upper())
    logger.info("Earnings provider budget: %d requests (network fetching %s)", max_provider_fetches, "ENABLED" if allow_earnings_net else "DISABLED")
    logger.info("=" * 60)

    from src.utils.market_date import get_execution_timestamp_utc
    scan_execution_timestamp = get_execution_timestamp_utc()

    regime_info = get_regime()
    sma_regime = regime_info["regime"]
    regime_str = sma_regime

    # The session to scan comes from the NYSE calendar and the run's clock, never from the latest
    # cached bar: a run before the session's bars are posted must be stale, not a silent scan of the
    # session before (the freshness guard below withholds new ideas; lifecycle still runs).
    from src.utils.market_date import latest_completed_session
    market_data_date = latest_completed_session().isoformat()
    spy_bar_date = regime_info.get("date")
    if spy_bar_date and str(spy_bar_date)[:10] < market_data_date:
        logger.error("[STALE DATA] SPY's latest bar %s is older than the latest completed session %s.",
                     spy_bar_date, market_data_date)
    recommendation_date = market_data_date
    scan_date_today = market_data_date
    signal_date = market_data_date
    import datetime as dt_module
    scan_date_dt = dt_module.datetime.fromisoformat(market_data_date).date() if isinstance(market_data_date, str) else market_data_date

    def crossed_open() -> bool:
        """D10, second check, right before a whole-universe run writes for its session: True (nothing to write) when
        the session's next open passed while it ran."""
        if past_next_open(dry_run=dry_run, session=scan_date_dt):
            mark_skipped()
            return True
        return False

    logger.info("Market data date: %s | Execution timestamp (UTC): %s", market_data_date, scan_execution_timestamp)

    use_hmm = os.environ.get("USE_HMM", "false").lower() == "true"
    if use_hmm:
        try:
            from src.hmm_regime import RollingHMM
            hmm = RollingHMM()
            hmm_regime = hmm.get_regime()
            logger.info(f"[REGIME COMPARISON] HMM={hmm_regime}, SMA={sma_regime}")
            regime_str = hmm_regime
        except Exception as e:
            logger.warning(f"Failed to calculate HMM regime: {e}. Falling back to SMA.")
            regime_str = sma_regime
    if regime_str in ("unknown", "unavailable"):
        logger.warning(
            "Market regime is %s due to market data unavailability. Fail-safe active: no regime-dependent strategies activated.",
            regime_str.upper(),
        )
        allowed_strategies = []
    else:
        allowed_strategies = REGIME_STRATEGY_MAP.get(regime_str, [])

    # TASK 2: VIX Emergency Override
    if allowed_strategies:
        regime_str, allowed_strategies = apply_vix_override(regime_str, allowed_strategies)

    logger.info(
        "REGIME: %s | SPY: $%.2f | 200 DMA: $%.2f",
        regime_str.upper(),
        regime_info["spy_price"],
        regime_info["spy_200dma"],
    )
    logger.info("Regime detected: %s", regime_str)
    logger.info("Active strategies: %s", ", ".join(allowed_strategies))

    all_u_tickers, all_u_names, all_u_industries = load_universe(source=universe_source)
    universe_unavailable = not is_targeted and not all_u_tickers
    if universe_unavailable:
        # Neither the broad universe nor the benchmark loaded. Publish nothing new, but keep tracking
        # open ideas: run the targeted path over them (download, re-evaluate, lifecycle reconcile).
        logger.error("[UNIVERSE UNAVAILABLE] Neither the broad universe nor the S&P 500 + Nasdaq-100 benchmark "
                     "loaded. No new ideas will be published; open ideas are still tracked.")
        _github_notice("Universe unavailable", "No new ideas published; lifecycle of open ideas still ran.")
        try:
            target_tickers = open_idea_tickers(get_client())
        except Exception as open_err:
            logger.error("Could not read open ideas for lifecycle tracking: %s", open_err)
            target_tickers = []
        if not target_tickers:
            if crossed_open():
                return None
            return record_universe_unavailable(None if dry_run else get_client(), signal_date, regime_str, dry_run, 0)
        is_targeted = True
    if is_targeted:
        clean_targets = []
        for item in target_tickers:
            if item:
                for sub in str(item).replace(",", " ").split():
                    s_clean = sub.strip().upper()
                    if s_clean and s_clean not in clean_targets:
                        clean_targets.append(s_clean)
        tickers = [t for t in clean_targets if t not in BLACKLIST]
        company_names = {t: all_u_names.get(t, t) for t in tickers}
        industries = {t: all_u_industries.get(t, "Unknown") for t in tickers}
        logger.info(f"[TARGETED UNIVERSE] Restricted scan to {len(tickers)} current ideas: {', '.join(tickers)}")
    else:
        tickers = all_u_tickers
        company_names = all_u_names
        industries = all_u_industries

    # ── Cache Mode Detection ──────────────────────────────────────────
    cache_manager = get_cache_manager()
    by_date_dir = os.path.join(PROJECT_ROOT, "data", "cache", "by_date")

    from jobs.strategies.sector_rotation import SECTOR_ETFS
    etf_tickers = list(SECTOR_ETFS.keys())
    if is_targeted:
        all_download_tickers = [t for t in tickers if t not in BLACKLIST]
    else:
        all_download_tickers = list(dict.fromkeys(tickers + etf_tickers))
        all_download_tickers = [t for t in all_download_tickers if t not in BLACKLIST]
        # Open and pending ideas keep getting bars even when their ticker leaves the universe; the
        # list is saved with the cache so the (Supabase-free) rebuild downloads them too.
        if not dry_run:
            try:
                open_now = open_idea_tickers(get_client())
                all_download_tickers = list(dict.fromkeys(all_download_tickers + open_now))
                from src.data.cache_manager import OPEN_TICKERS_FILE
                os.makedirs(os.path.dirname(os.path.join(PROJECT_ROOT, OPEN_TICKERS_FILE)), exist_ok=True)
                with open(os.path.join(PROJECT_ROOT, OPEN_TICKERS_FILE), "w", encoding="utf-8") as f:
                    json.dump(open_now, f)
            except Exception as open_err:
                logger.warning("[CACHE SYNC] Open idea tickers unavailable (%s); downloading the universe only.", open_err)

    # ── Cache Refresh (mode-aware) ────────────────────────────────────
    t_download_start = time.time()
    end_date_dt = scan_date_dt

    if cache_mode == "force":
        logger.info("FORCE: Clearing all cache and re-downloading full history...")
        cache_manager.clear_all()
        # Also clean up any legacy per-ticker files
        for lf in glob.glob(os.path.join(PROJECT_ROOT, "data", "cache", "*.parquet")):
            try:
                os.remove(lf)
            except Exception:
                pass
        start_date_dt = end_date_dt - timedelta(days=500)
        cache_manager.refresh_cache(all_download_tickers, start_date_dt.isoformat(), end_date_dt.isoformat())
        logger.info(f"Force refresh completed in {time.time() - t_download_start:.1f}s")

    elif cache_mode == "incremental":
        last_cached = cache_manager.get_last_cached_date()
        incremental_tickers = all_download_tickers
        if last_cached and last_cached >= end_date_dt:
            # The newest daily file can hold the session for a few tickers only (a rebuild run before
            # Yahoo posted most bars): decide per ticker, never on that file's date alone.
            incremental_tickers = cache_manager.tickers_without_close(all_download_tickers, end_date_dt)
            if incremental_tickers:
                start_date_dt = end_date_dt - timedelta(days=INCREMENTAL_OVERLAP_DAYS)
                logger.info("INCREMENTAL: %d of %d tickers have no %s close; downloading %s to %s for them.",
                            len(incremental_tickers), len(all_download_tickers), end_date_dt, start_date_dt, end_date_dt)
            else:
                start_date_dt = end_date_dt + timedelta(days=1)  # every ticker has the session: nothing to download
                logger.info(f"INCREMENTAL: Cache already covers {end_date_dt} for every ticker.")
        elif last_cached:
            start_date_dt = last_cached - timedelta(days=INCREMENTAL_OVERLAP_DAYS)
            logger.info(f"INCREMENTAL: Downloading from {start_date_dt} to {end_date_dt} (last cached: {last_cached}, {INCREMENTAL_OVERLAP_DAYS}-day overlap)")
        else:
            start_date_dt = end_date_dt - timedelta(days=500)
            logger.info(f"INCREMENTAL: No cache found. Full download from {start_date_dt} to {end_date_dt}")
        full_start = (end_date_dt - timedelta(days=500)).isoformat()
        if not dry_run and start_date_dt <= end_date_dt:
            if last_cached:   # new bars, plus a full refetch of tickers with a new dividend or split
                cache_manager.refresh_with_actions(incremental_tickers, start_date_dt.isoformat(), end_date_dt.isoformat(),
                                                   full_start=full_start, since=last_cached)
            else:
                cache_manager.refresh_cache(all_download_tickers, start_date_dt.isoformat(), end_date_dt.isoformat())
            logger.info(f"Incremental refresh completed in {time.time() - t_download_start:.1f}s")
        elif not dry_run and cache_manager.pending_refetch():
            cache_manager.refresh_with_actions([], end_date_dt.isoformat(), end_date_dt.isoformat(),
                                               full_start=full_start, since=last_cached)
        else:
            logger.info("INCREMENTAL: Skipping network download (dry_run=%s, start_date=%s, end_date=%s).", dry_run, start_date_dt, end_date_dt)

    else:  # local
        last_cached = cache_manager.get_last_cached_date()
        if last_cached is None:
            start_date_dt = end_date_dt - timedelta(days=500)
            logger.info(f"LOCAL: No cache found. Full download from {start_date_dt}...")
            cache_manager.refresh_cache(all_download_tickers, start_date_dt.isoformat(), end_date_dt.isoformat())
            logger.info(f"Local refresh completed in {time.time() - t_download_start:.1f}s")
        elif not dry_run and (cache_manager.is_stale(max_age_trading_days=2) or (is_targeted and last_cached < end_date_dt)):
            # A targeted refresh only needs its few tickers, so it always brings them up to the
            # market date (the per-ticker freshness gate below would otherwise skip them).
            start_date_dt = last_cached - timedelta(days=INCREMENTAL_OVERLAP_DAYS)
            logger.info(f"LOCAL: Cache behind (last: {last_cached}). Downloading {start_date_dt} to {end_date_dt}...")
            cache_manager.refresh_with_actions(all_download_tickers, start_date_dt.isoformat(), end_date_dt.isoformat(),
                                               full_start=(end_date_dt - timedelta(days=500)).isoformat(), since=last_cached)
            logger.info(f"Local refresh completed in {time.time() - t_download_start:.1f}s")
        else:
            logger.info("LOCAL: Using existing cache (last: %s). Skipping downloads.", last_cached)

    # Tickers whose history mixes two adjustments (a dividend or split whose full refetch failed):
    # no new idea and no lifecycle step on them until a refetch succeeds (retried every run).
    refetch_pending = cache_manager.pending_refetch()
    if refetch_pending:
        logger.warning("[CACHE SYNC] %d tickers await a full refetch after a dividend or split; excluded from new "
                       "ideas and lifecycle tonight: %s", len(refetch_pending), ", ".join(sorted(refetch_pending)[:30]))
    # Yahoo listed a split but left the history unadjusted (src/data/splits.py): no new idea, no
    # lifecycle step and no Cross-Sectional ranking, as in the backtest harness
    split_flagged = cache_manager.split_flagged()
    if split_flagged:
        logger.warning("[CACHE SYNC] %d tickers with a split Yahoo did not adjust; excluded from new ideas, lifecycle "
                       "and the Cross-Sectional ranking: %s", len(split_flagged), ", ".join(sorted(split_flagged)[:30]))
    refetch_pending = refetch_pending | split_flagged

    daily_files = glob.glob(os.path.join(by_date_dir, "*.parquet"))
    total_files = len(daily_files)
    logger.info("Found %d date-partitioned daily files in data/cache/by_date", total_files)

    if total_files == 0:
        logger.error("No cached daily files found. Cannot generate signals.")
        sys.exit(1)

    # Freshness guard: signals must be computed on the market session the scan is labelled with.
    try:
        _last = cache_manager.get_last_cached_date()
        last_cached_after_refresh = pd.Timestamp(_last).date() if _last is not None and not pd.isna(_last) else None
    except Exception:
        last_cached_after_refresh = None
    data_is_stale = last_cached_after_refresh is None or last_cached_after_refresh < scan_date_dt
    if data_is_stale:
        logger.error(
            "[STALE DATA] Latest cached session %s is older than market date %s. "
            "No new recommendations will be published from stale bars; lifecycle tracking still runs.",
            last_cached_after_refresh, scan_date_dt,
        )

    # ── Supabase Client ───────────────────────────────────────────────
    try:
        supabase = get_client()
    except Exception as e:
        logger.error("Failed to initialize Supabase client: %s", e)
        sys.exit(1)

    # ── Earnings Calendar Preload (Cached Daily - Zero Network Queries at Startup) ─
    earnings_calendar_cache = {}
    try:
        earnings_calendar_cache = fetch_earnings_calendar(
            tickers,
            supabase=supabase,
            allow_network=False,  # Startup preload from local/Supabase cache only; zero network queries across broad universe
            max_provider_fetches=0,
        )
        logger.info(f"[EARNINGS CALENDAR] Preloaded {len(earnings_calendar_cache)} ticker schedules from cache")
    except Exception as ec_err:
        logger.warning(f"Could not load earnings calendar: {ec_err}")

    # Recommendation engine operates independently of portfolio equity / simulated cash state
    risk_multiplier = 1.0

    # ── Ticker Metrics (with local cache for zero-network local mode) ─
    metrics_map: dict = {}
    if cache_mode == "local":
        metrics_map = load_cached_metrics() or {}

    if not metrics_map:
        try:
            logger.info("Fetching historical metrics from Supabase ticker_metrics...")
            res = supabase.table("ticker_metrics").select(
                "ticker, win_rate, expectancy_pct, total_signals, wins, losses, median_win_return"
            ).execute()
            for row in res.data:
                ticker = row["ticker"].upper()
                wins = int(row["wins"]) if row.get("wins") is not None else None
                losses = int(row["losses"]) if row.get("losses") is not None else None
                completed = (wins or 0) + (losses or 0)
                # Missing values stay None (never coerced to 0). A ticker with zero completed
                # trades has no observed win rate or expectancy; the seed job writes 0.0 placeholders.
                has_observations = completed > 0
                metrics_map[ticker] = {
                    "win_rate": float(row["win_rate"]) if (has_observations and row.get("win_rate") is not None) else None,
                    "expectancy_pct": float(row["expectancy_pct"]) if (has_observations and row.get("expectancy_pct") is not None) else None,
                    "total_signals": int(row["total_signals"] or 0),
                    "wins": wins,
                    "losses": losses,
                    "median_win_return": float(row.get("median_win_return") or 0.0),
                }
            logger.info("Loaded metrics for %d tickers.", len(metrics_map))
            save_cached_metrics(metrics_map)
        except Exception as e:
            logger.warning("Could not load ticker metrics: %s. Using fallback values.", e)

    all_signals: list[dict] = []
    strategy_counts: dict[str, int] = {}
    skipped_strategies: dict[str, str] = {}
    scanned_count = 0
    signals_qualified = 0
    successfully_evaluated_tickers: Set[str] = set()
    gate_rejections = {
        "failed_rsi_gate": 0,
        "failed_adx_gate": 0,
        "failed_trend_gate": 0,
        "failed_volume_gate": 0,
        "failed_maxrisk_gate": 0,
        "failed_minrisk_gate": 0,
        "failed_maxgap_gate": 0,
        "failed_earnings_gate": 0,
        "failed_trade_hygiene": 0,
        "failed_trades_gate": 0,
        "failed_liquidity_gate": 0,
        "momentum_exceptions": 0,
    }
    rsi_passed_count = 0
    signals_strong_buy = 0
    signals_buy = 0
    signals_blocked = 0

    # Preload the entire daily cache history into memory once for all tickers to maximize speed!
    preload_end_str = market_data_date
    preload_start_str = (scan_date_dt - timedelta(days=500)).isoformat()
    cache_manager.preload_history(preload_start_str, preload_end_str)

    # Indicator cache across strategy passes to prevent redundant DataFrame calculations
    evaluated_dfs: dict = {}
    # Tickers whose latest cached bar is older than the market session (e.g. a failed download
    # chunk): never evaluated, so no signal can be issued from stale bars.
    stale_bar_tickers: Set[str] = set()
    # Tickers with current price data, whether or not they pass the strategy filters (liquidity,
    # history length). The targeted refresh's lifecycle safeguard needs data, not eligibility: an
    # open idea that slipped under the liquidity floor must not block updates for every idea.
    data_ready_tickers: Set[str] = set()

    _prepare_sec_earnings(scan_date_dt)   # PEAD, Pullback and the earnings gate read SEC filings
    cs_ranking: Dict[str, Any] = {}   # filled by the Cross-Sectional screen, saved with the exclusion lists
    for strategy in STRATEGIES:
        if hasattr(strategy, "set_earnings_calendar"):
            strategy.set_earnings_calendar(earnings_calendar_cache, supabase=supabase)

        if strategy.name not in allowed_strategies:
            skipped_strategies[strategy.name] = regime_str
            strategy_counts[strategy.name] = 0
            logger.info(
                "[REGIME] Skipping %s — not active in %s regime",
                strategy.name,
                regime_str,
            )
            continue

        if hasattr(strategy, "reset_scan_stats"):
            strategy.reset_scan_stats()

        strategy_signals: list[dict] = []

        # Determine universe based on strategy type
        if strategy.name == 'Sector Rotation':
            if is_targeted:
                from jobs.strategies.sector_rotation import SECTOR_ETFS
                current_universe = [t for t in tickers if t in SECTOR_ETFS]
            else:
                current_universe = load_etf_universe()
        elif strategy.name == 'Cross-Sectional Momentum':
            if is_targeted:
                current_universe = tickers
            else:
                screened_info = run_cross_sectional_screen([t for t in tickers if t not in split_flagged], cache_manager,
                                                           as_of_date=market_data_date, ranking=cs_ranking)
                current_universe = [x[0] for x in screened_info]
        else:
            current_universe = tickers

        t_strat_start = time.time()
        for idx, ticker in enumerate(current_universe, 1):
            ticker = ticker.upper()
            if ticker in BLACKLIST or ticker in refetch_pending:
                continue

            try:
                # Fast indicator & liquidity cache across strategies
                if ticker in evaluated_dfs:
                    df = evaluated_dfs[ticker]
                    if df is None:
                        continue
                else:
                    raw = cache_manager.get_ticker_history(ticker, preload_start_str, preload_end_str)
                    if raw is None or raw.empty:
                        evaluated_dfs[ticker] = None
                        continue

                    if pd.Timestamp(raw.index[-1]).date() < scan_date_dt:
                        stale_bar_tickers.add(ticker)
                        evaluated_dfs[ticker] = None
                        continue
                    data_ready_tickers.add(ticker)

                    if len(raw) < 60:
                        logger.warning(
                            "%s: not enough history (%d bars) for stable ADX. Skipping.",
                            ticker,
                            len(raw),
                        )
                        gate_rejections["failed_adx_gate"] += 1
                        evaluated_dfs[ticker] = None
                        continue

                    # Canonical OHLCV Mathematical & Financial Invariant Validation
                    from src.data_validation import validate_ohlcv
                    is_valid_ohlcv, ohlcv_reason, _ = validate_ohlcv(raw, min_lookback=60, check_open=False)
                    if not is_valid_ohlcv:
                        logger.warning("%s: OHLCV invariant validation failed: %s. Skipping.", ticker, ohlcv_reason)
                        gate_rejections["failed_liquidity_gate"] += 1
                        evaluated_dfs[ticker] = None
                        continue

                    # Point-in-time liquidity & data integrity filter for common equities
                    if strategy.name != 'Sector Rotation':
                        is_liquid, liq_reason, _ = evaluate_point_in_time_liquidity(
                            raw,
                            as_of_date=preload_end_str,
                            min_price=US_UNIVERSE_MIN_PRICE,
                            min_dollar_volume=US_UNIVERSE_MIN_DOLLAR_VOLUME,
                            min_history_days=US_UNIVERSE_MIN_HISTORY_DAYS,
                            dollar_volume_window=US_UNIVERSE_DOLLAR_VOLUME_WINDOW,
                        )
                        if not is_liquid:
                            gate_rejections["failed_liquidity_gate"] += 1
                            evaluated_dfs[ticker] = None
                            continue

                    # Older bars with missing OHLC values pass validation (only the recent window
                    # must be complete), but one NaN would propagate through the recursive
                    # Wilder RSI/ATR/ADX smoothing and disable the ticker permanently. Drop them.
                    ohlc_cols = [c for c in raw.columns if str(c).upper() in ("HIGH", "LOW", "CLOSE")]
                    raw = raw.dropna(subset=ohlc_cols)
                    df = calculate_indicators(raw).sort_index()
                    evaluated_dfs[ticker] = df

                scanned_count += 1
                successfully_evaluated_tickers.add(ticker)

                metrics = load_metrics(ticker, metrics_map, company_names, industries)
                signal = strategy.scan(ticker, df, regime_str, metrics)

                if signal is not None:
                    # ponytail: carry ATR into signal for hybrid exit calc later
                    signal["atr_14"] = float(df["ATR_14"].iloc[-1]) if "ATR_14" in df.columns else 0.0
                    signals_qualified += 1
                    strategy_signals.append(signal)
                    logger.debug(
                        "[QUALIFIED] %s | Entry: $%.2f | Stop: $%.2f | Exit: $%.2f | "
                        "RSI: %.1f | Vol: %.2fx | ADX: %.1f | MACD Hist: %.4f",
                        ticker,
                        signal["entry_price"],
                        signal["stop_loss"],
                        signal["exit_price"],
                        signal["current_rsi"],
                        signal["volume_ratio"],
                        signal["adx_value"],
                        signal["macd_histogram"],
                    )

            except Exception as e:
                logger.error("Error scanning %s: %s", ticker, e)

        logger.info(
            "%s: Scanned %d tickers, found %d qualified signals in %.2fs",
            strategy.name,
            len(current_universe),
            len(strategy_signals),
            time.time() - t_strat_start
        )

        if hasattr(strategy, "gate_rejections"):
            for key, count in strategy.gate_rejections.items():
                gate_rejections[key] = gate_rejections.get(key, 0) + count
        if hasattr(strategy, "rsi_passed_count"):
            rsi_passed_count += strategy.rsi_passed_count

        if strategy_signals:
            strategy_counts[strategy.name] = len(strategy_signals)
            all_signals.extend(strategy_signals)
            if hasattr(strategy, "signals_blocked"):
                signals_blocked += strategy.signals_blocked
        else:
            strategy_counts[strategy.name] = 0

    logger.info(
        "Technical scan complete. Scanned: %d, Qualified: %d",
        scanned_count,
        signals_qualified,
    )
    PROVIDER_HEALTH["price_data"] = {"stale_tickers_skipped": len(stale_bar_tickers)}
    if stale_bar_tickers:
        logger.warning(
            "[FRESHNESS] Skipped %d tickers whose latest bar is older than %s: %s",
            len(stale_bar_tickers), scan_date_dt, ", ".join(sorted(stale_bar_tickers)[:20]),
        )
    # A mostly stale scan is stale data: the Cross-Sectional ranking needs the whole cross-section,
    # so no new ideas, status stale_data (the 04:00 attempt rescans). 1-3 of ~5,500 on normal nights.
    stale_detail = None
    stale_share = len(stale_bar_tickers) / max(1, len(all_download_tickers))
    if not is_targeted and stale_share > MAX_STALE_TICKER_SHARE:
        stale_detail = (f"Stale bars: {len(stale_bar_tickers)} of {len(all_download_tickers)} tickers "
                        f"({100 * stale_share:.1f}%) have no {scan_date_dt} bar")
        logger.error("[STALE DATA] %s; no new recommendations are published.", stale_detail)
        data_is_stale = True

    ranked_signals: list[dict] = []
    error_msg = None
    rejected_signals_to_insert: list[dict] = []
    qualified_recommendations: list[dict] = []
    active_qualified_recommendations: Dict[str, dict] = {}
    qualified_tickers: set = set()

    if all_signals:
        # P0-5: All strategy candidates reach central SignalRanker before ticker deduplication
        candidates = list(all_signals)
        logger.info(f"[CENTRAL RANKER] Processing {len(candidates)} strategy candidates across all strategies...")

        from src.ranker import (
            SignalRanker,
            compute_momentum_score,
            compute_expectancy_score,
            compute_regime_alignment,
            validate_candidate_features,
        )
        from src.providers.context.aggregator import ContextAggregator
        from src.scorers.context_scorer import ContextScorer

        ranker = SignalRanker()
        context_aggregator = ContextAggregator()
        context_scorer = ContextScorer()
        skip_nlp = os.getenv("SKIP_NLP", "false").lower() == "true"

        # P0-2: Momentum, strategy-evidence (win rate / expectancy from the production-pipeline
        # backtest, shrunk by trade count) and regime sub-scores. Shared with the backtest.
        from src.pipeline_steps import prepare_candidate_scores, composite_score, build_trade_plan, BUY_THRESHOLD, selection_settings
        settings = selection_settings()
        logger.info(
            "[SELECTION] momentum=%s | entry location=%s | context in score=%s",
            settings.momentum_model, settings.entry_location_mode, ",".join(settings.context_components) or "none",
        )
        if settings.momentum_model == "relative_strength_12m":
            n_rs = attach_relative_strength(candidates, cache_manager, all_u_tickers, etf_tickers, preload_start_str, preload_end_str)
            logger.info("[RELATIVE STRENGTH] 12-1 month percentiles over %d tickers", n_rs)
        for sig in candidates:
            prepare_candidate_scores(sig, regime_str, settings=settings)

        # Context (analyst, news). It counts toward the composite score only for the components in
        # settings.context_components: none since 2026-10-20, because the backtest has no history of
        # this data and scores every setup without it (weights renormalized). It is still fetched,
        # stored and shown (quant_config.CONTEXT_DISPLAY_COMPONENTS) for the ideas that qualify.
        from src import quant_config as _qc
        ctx_in_score = bool(settings.context_components)
        ctx_components = tuple(settings.context_components) or tuple(getattr(_qc, "CONTEXT_DISPLAY_COMPONENTS", ()))
        if not skip_nlp and candidates and ctx_components:
            logger.info(f"Computing context for {len(candidates)} candidates ({'in the score' if ctx_in_score else 'display only'})...")
            def _score_ctx(cand):
                t = cand["ticker"]
                try:
                    price_df = ranker._fetch_price_history(t)
                    if price_df is not None and not price_df.empty:
                        ctx = context_aggregator.get_aggregated(t, price_df)
                        if ctx.quality != DataQuality.VALID:
                            return (t, None)  # Provider failed: context unavailable, not "weak"
                        c_score, c_analyst, c_fundamental, c_news, c_max_points = context_scorer.calculate_with_components(
                            ctx, float(cand.get("entry_price") or cand.get("price", 1.0)), ctx_components
                        )
                        if c_score is None:
                            return (t, None)  # No context component had data: unavailable, not zero
                        if ctx.cached_score is None and ctx.analyst.target_mean_price is not None:
                            from src.providers.context.aggregator import save_context_to_cache
                            save_context_to_cache(t, c_score, ctx)
                        # Veto inputs only for components that count in the score (the ranker's
                        # distress / news / analyst-downside gates read these fields).
                        scored = set(ctx_components)
                        de_val = ctx.fundamental.debt_to_equity if ("fundamental" in scored and ctx.fundamental) else None
                        cr_val = ctx.fundamental.current_ratio if ("fundamental" in scored and ctx.fundamental) else None
                        finbert = ctx.news.headline_sentiment if ("news" in scored and ctx.news) else None
                        target_c = ctx.analyst.target_mean_price if ("analyst" in scored and ctx.analyst) else None
                        pe_val = ctx.fundamental.trailing_pe if ctx.fundamental else None  # display only
                        return (t, c_score, c_analyst, 0.0, c_fundamental, c_news, de_val, cr_val, None, finbert, target_c, pe_val, c_max_points)
                except Exception as ctx_err:
                    logger.warning(f"Context scoring failed for {t}: {ctx_err}")
                return (t, None)  # Context unavailable (not a genuine zero score)

            from concurrent.futures import ThreadPoolExecutor, as_completed
            # Deduplicate by ticker for parallel context fetching
            # Only candidates that could reach the Buy threshold even with a perfect (100) context
            # score need context. For the rest it cannot change the outcome: with context missing the
            # renormalized score non_ctx/(1-w) is never above non_ctx + 100*w. This cuts provider
            # calls (and Yahoo throttling) from hundreds of tickers to the plausible few.
            def _best_case_score(cand):
                probe = dict(cand)
                if ctx_in_score:
                    probe.update(context_available=True, context_score=100.0, context_analyst=0.0,
                                 context_fundamental=0.0, context_news=0.0)
                else:
                    probe.update(context_available=False)  # display only: the score is final without it
                try:
                    return ranker.compute_composite_score(probe, regime_str)["total"]
                except Exception:
                    return 0.0

            unique_cands_by_ticker = {}
            for c in candidates:
                t = c["ticker"]
                if t not in unique_cands_by_ticker or _best_case_score(c) > _best_case_score(unique_cands_by_ticker[t]):
                    unique_cands_by_ticker[t] = c
            ctx_targets = [c for c in unique_cands_by_ticker.values() if _best_case_score(c) >= BUY_THRESHOLD]
            logger.info(f"[CONTEXT] {len(ctx_targets)}/{len(unique_cands_by_ticker)} tickers "
                        f"{'can reach' if ctx_in_score else 'reach'} the Buy threshold; fetching context for those only.")

            executor = ThreadPoolExecutor(max_workers=4)
            ctx_map = {}
            try:
                futures = {executor.submit(_score_ctx, c): c["ticker"] for c in ctx_targets}
                for future in as_completed(futures, timeout=300.0):
                    try:
                        res_data = future.result(timeout=10.0)
                        if len(res_data) > 2:
                            ctx_map[res_data[0]] = res_data[1:]
                    except Exception as res_err:
                        logger.warning(f"Error reading context result: {res_err}")
            except Exception as batch_err:
                logger.warning(f"Parallel context batch timeout: {batch_err}")
            finally:
                try:
                    executor.shutdown(wait=False, cancel_futures=True)
                except TypeError:
                    executor.shutdown(wait=False)
            PROVIDER_HEALTH["context"] = {"targets": len(ctx_targets), "with_data": len(ctx_map)}
            PROVIDER_HEALTH["metadata"] = dict(context_aggregator.metadata.stats)
            logger.info(
                f"[CONTEXT] Real context data for {len(ctx_map)}/{len(ctx_targets)} tickers; "
                f"{len(ctx_targets) - len(ctx_map)} unavailable (provider failure/timeout)"
                f"{' and excluded from scoring' if ctx_in_score else ''}."
            )

            for c in candidates:
                t = c["ticker"]
                if t in ctx_map:
                    _attach_context(c, ctx_map[t], in_score=ctx_in_score)
                else:
                    _mark_context_unavailable(c)
        else:
            for c in candidates:
                _mark_context_unavailable(c)

        # P0-2: Central Composite Scoring with strict validation
        scored_candidates = []
        for sig in candidates:
            score_err = composite_score(sig, regime_str, ranker)
            if score_err:
                logger.warning(f"[SCORING] Dropping {sig.get('ticker')}: {score_err}")
                sig["status"] = "rejected"
                sig["rejection_reason"] = score_err
                rejected_signals_to_insert.append(sig)
                continue
            scored_candidates.append(sig)

        # Sort ALL valid candidates by composite score DESC
        # P0-3: DO NOT TRUNCATE TO TOP_N HERE!
        scored_candidates.sort(key=lambda x: float(x.get('composite_score', 0.0)), reverse=True)
        final_signals = scored_candidates
        logger.info(f"Central ranking complete: {len(final_signals)} candidates scored.")

        # Fetch active open recommendations from Supabase to prevent duplicate active recommendations
        open_positions = []
        open_tickers = set()
        try:
            res_open = supabase.table("signals").select("ticker, status").in_("status", ["open", "pending"]).execute()
            open_positions = res_open.data or []
            open_tickers = {row['ticker'].upper() for row in open_positions}
            logger.info(f"[RECOMMENDATIONS] Found {len(open_tickers)} existing active recommendations in database.")
        except Exception as e:
            logger.warning("Failed to fetch active recommendations from Supabase: %s", e)

        # Pre-calculate trade setups, risk analytics, and tier qualification
        earnings_rejected_count = 0
        reach_rejected_count = 0
        qualified_recommendations = []
        active_qualified_recommendations: Dict[str, dict] = {}
        qualified_tickers = set()
        seen_qualified_strategy_tickers: Dict[str, dict] = {}

        for sig in final_signals:
            ticker = sig["ticker"]

            strategy_name = sig["strategy"]

            score = float(sig.get("composite_score", sig.get("score", 0.0)))

            # 1. Quantitative Score Threshold Gate (Canonical Buy Threshold >= 65.0)
            # Candidates scoring < 65.0 do NOT qualify and NEVER trigger detailed earnings resolution.
            if score < BUY_THRESHOLD:
                sig["tier_label"] = "Rejected"
                sig["status"] = "rejected"
                sig["rejection_reason"] = f"Composite score {score:.1f} below Buy threshold (65.0)"
                rejected_signals_to_insert.append(sig)
                continue

            # 2. Score >= 65.0: Candidate qualifies quantitatively!
            # Resolve earnings data strictly for score-qualified candidates before the Earnings Risk Gate.
            if ticker not in earnings_calendar_cache or earnings_calendar_cache[ticker].get("status") == EarningsStatus.UNKNOWN.value:
                resolve_ticker_earnings(ticker, earnings_calendar_cache, supabase=supabase, allow_network=allow_earnings_net)

            from datetime import datetime as dt_cls
            scan_dt = dt_cls.strptime(sig["scan_date"], "%Y-%m-%d").date() if isinstance(sig["scan_date"], str) else sig["scan_date"]
            er_res = earnings_risk_filter(
                ticker=ticker,
                scan_date=scan_dt,
                strategy=strategy_name,
                earnings_calendar=earnings_calendar_cache,
                instrument_type=sig.get("instrument_type"),
                is_etf=sig.get("is_etf"),
                earnings_surprise_pct=sig.get("earnings_surprise_pct") if ctx_in_score else None,
                news_sentiment=sig.get("finbert_sentiment") if ctx_in_score else None,
                catalyst_type=sig.get("catalyst_override") if ctx_in_score else None,
                allow_unknown_date=True,
            )
            # Card date = the date the earnings gate tests (SEC filings known at the decision), and
            # days_to_earnings = NYSE sessions after the scan date. An issued idea only carries the
            # estimate: a filed report's reaction is the next session, inside every hold window.
            from src.trade_hygiene import gate_earnings_date
            from src.utils.market_date import trading_sessions_between
            is_etf_sig = bool(sig.get("is_etf")) or normalize_strategy_key(strategy_name) == "sector_rotation"
            nxt = None if is_etf_sig else gate_earnings_date(_ticker_earnings_events(ticker), scan_dt)
            sig["next_earnings_date"] = nxt.isoformat() if nxt else None
            sig["days_to_earnings"] = trading_sessions_between(scan_dt, nxt) if nxt else None
            sig["earnings_reason_code"] = er_res.get("reason_code")

            # Display only since 2026-10-20: the earnings rules that gate are the backtest's
            # (SEC filings known at the decision, in _trade_hygiene_rejection), not this calendar.
            sig["earnings_rejected"] = False

            # 2. Trade plan from the strategy's own stop (used as issued: no floor, no cap),
            #    canonical targets, setup-conditional reach probabilities and scale-out plan.
            ticker_df = None
            if cache_manager:
                try:
                    ticker_df = cache_manager.get_ticker_history(ticker, preload_start_str, preload_end_str)
                except Exception as e:
                    logger.debug("Could not fetch ticker history for %s: %s", ticker, e)

            calc_res = build_trade_plan(sig, ticker_df)

            # If target calculation is invalid (e.g. invalid setup or mathematical impossibility), reject setup safely
            if not calc_res.is_valid:
                logger.warning(f"[TARGET CALCULATION INVALID] Rejecting candidate {ticker} ({strategy_name}): {calc_res.rejection_reason}")
                sig["status"] = "rejected"
                sig["rejection_reason"] = f"Target calculation invalid: {calc_res.rejection_reason}"
                rejected_signals_to_insert.append(sig)
                continue

            # Assign tier based on composite score & honest scale-out R:R
            from src.ranker import assign_tier
            sig["tier_label"] = assign_tier(score, calc_res.weighted_scaleout_rr)
            if sig["tier_label"] not in ("Strong Buy", "Buy"):
                logger.info(f"[TIER FILTER] Candidate {ticker} ({strategy_name}) not in buy tier: {sig['tier_label']} (Score={score:.2f}, Scale-Out R:R={calc_res.weighted_scaleout_rr:.2f})")
                sig["status"] = "rejected"
                sig["rejection_reason"] = f"Tier {sig['tier_label']} (Score {score:.1f}, R:R {calc_res.weighted_scaleout_rr:.2f})"
                rejected_signals_to_insert.append(sig)
                continue

            # Trade hygiene (profitability program, Phase 2; switches in src/quant_config.py).
            # New ideas only: an active idea that keeps qualifying is never closed by these rules.
            if ticker.upper() not in open_tickers:
                hygiene_reason = _trade_hygiene_rejection(sig, ticker_df, scan_dt, earnings_calendar_cache)
                if hygiene_reason:
                    logger.info(f"[TRADE HYGIENE] Rejected {ticker} ({strategy_name}): {hygiene_reason}")
                    sig["status"] = "rejected"
                    sig["rejection_reason"] = hygiene_reason
                    gate_rejections["failed_trade_hygiene"] += 1
                    if sig.get("earnings_rejected"):
                        earnings_rejected_count += 1
                        gate_rejections["failed_earnings_gate"] += 1
                    rejected_signals_to_insert.append(sig)
                    continue

            # 3. Evaluate Entry Location & Market Structure
            loc_res = evaluate_entry_location(sig, ticker_df, strategy_name)
            sig["entry_state"] = loc_res.state
            sig["entry_location_reason"] = loc_res.reason
            sig["entry_location_zone"] = loc_res.zone
            sig["support_level"] = loc_res.support_level
            sig["resistance_level"] = loc_res.resistance_level
            sig["range_position_pct"] = loc_res.range_position_pct

            t_upper = ticker.upper()
            is_already_active = t_upper in open_tickers

            if not is_already_active:
                if settings.blocks_entry(loc_res.state) and loc_res.state == "WAIT":
                    logger.info(f"[ENTRY LOCATION WAIT] Candidate {ticker} ({strategy_name}): {loc_res.reason}")
                    sig["status"] = "rejected"
                    sig["rejection_reason"] = f"WAIT: {loc_res.reason}"
                    rejected_signals_to_insert.append(sig)
                    continue
                elif settings.blocks_entry(loc_res.state):
                    logger.info(f"[ENTRY LOCATION REJECT] Candidate {ticker} ({strategy_name}): {loc_res.reason}")
                    sig["status"] = "rejected"
                    sig["rejection_reason"] = f"Rejected location: {loc_res.reason}"
                    rejected_signals_to_insert.append(sig)
                    continue
                elif loc_res.reason:
                    # Market-structure note (in "info" mode this includes WAIT / REJECT verdicts)
                    sig["narrative"] = f"{sig.get('narrative', '')} | {loc_res.reason}".strip(" |")

            # Candidate passes all filters and qualifies!
            if t_upper in seen_qualified_strategy_tickers:
                winner_sig = seen_qualified_strategy_tickers[t_upper]
                logger.info(
                    f"[STRATEGY DEDUPLICATION] Ticker {ticker} qualified for multiple strategies: "
                    f"'{winner_sig['strategy']}' (canonical score {winner_sig['composite_score']:.2f}) vs "
                    f"'{strategy_name}' (canonical score {score:.2f}). Discarding lower-ranked '{strategy_name}' candidate."
                )
                sig["status"] = "rejected"
                sig["rejection_reason"] = f"Strategy deduplication: preferred '{winner_sig['strategy']}' (Score {winner_sig['composite_score']:.1f} vs {score:.1f})"
                rejected_signals_to_insert.append(sig)
                continue
            seen_qualified_strategy_tickers[t_upper] = sig

            qualified_tickers.add(t_upper)

            if t_upper in open_tickers:
                active_qualified_recommendations[t_upper] = sig
                logger.info(f"Ticker {ticker} is already an active recommendation and continues to qualify.")
                continue

            # Qualified Recommendation Setup!
            sig["status"] = "pending"
            sig["rejection_reason"] = None

            qualified_recommendations.append(sig)

        logger.info(
            f"Scan Summary: {scanned_count} scanned | "
            f"{len(qualified_recommendations)} qualified recommendations | "
            f"{earnings_rejected_count} earnings-rejected | "
            f"{reach_rejected_count} reach-prob-rejected | "
            f"{len(rejected_signals_to_insert)} total rejected/audit logged"
        )

        if data_is_stale and qualified_recommendations:
            stale_reason = (f"Price data stale ({stale_detail}); not published" if stale_detail else
                            f"Price data stale (latest session {last_cached_after_refresh} < market date {scan_date_dt}); not published")
            for s in qualified_recommendations:
                s["status"] = "rejected"
                s["rejection_reason"] = stale_reason
            rejected_signals_to_insert.extend(qualified_recommendations)
            logger.error("[STALE DATA] Withheld %d qualified recommendations.", len(qualified_recommendations))
            qualified_recommendations = []

        # Informational fundamentals (P/E, D/E, current ratio, EPS) for every idea shown to the user.
        # Never used in scoring. SEC filings first (cached across runs), Yahoo only for gaps.
        display_targets = list(qualified_recommendations) + list(active_qualified_recommendations.values())
        if not dry_run and display_targets:
            metadata_provider = context_aggregator.metadata
            for s in display_targets:
                try:
                    fields = _fundamentals_fields(
                        metadata_provider.get_fundamentals(s["ticker"], price=s.get("price") or s.get("entry_price"))
                    )
                    for key, val in fields.items():
                        if val is not None or key not in s:
                            s[key] = val
                except Exception as pe_err:
                    logger.debug("Could not fetch fundamentals for %s: %s", s.get("ticker"), pe_err)
            got = sum(1 for s in display_targets if s.get("pe_ratio") is not None or s.get("de_ratio") is not None)
            PROVIDER_HEALTH["display_fundamentals"] = {"ideas": len(display_targets), "with_data": got}
            logger.info(f"[FUNDAMENTALS] Display fundamentals available for {got}/{len(display_targets)} ideas.")

        # Phase 3: Construct final ranked signals list for database insertion
        all_signals_to_save = qualified_recommendations + rejected_signals_to_insert
        import uuid
        for sig in all_signals_to_save:
            is_rejected = sig.get("status") == "rejected"
            sig_id = sig.get("id") or str(uuid.uuid4())
            sig["id"] = sig_id

            ranked_signals.append(
                {
                    "id": sig_id,
                    "scan_date": sig["scan_date"],
                    "ticker": sig["ticker"],
                    "company_name": sig["company_name"],
                    "industry": sig["industry"],
                    "price": sig["price"],
                    "entry_price": sig["entry_price"],
                    "reference_entry_price": sig.get("reference_entry_price") or sig["entry_price"],
                    "stop_loss": sig["stop_loss"],
                    "exit_price": sig.get("exit_price"),
                    "upside_pct": sig.get("upside_pct"),
                    "risk_reward": sig.get("risk_reward"),
                    "current_rsi": sig.get("current_rsi"),
                    "rsi_min_10d": sig.get("rsi_min_10d"),
                    "volume_ratio": sig.get("volume_ratio"),
                    "adx_value": sig.get("adx_value"),
                    "macd_histogram": sig.get("macd_histogram"),
                    "ema20": sig.get("ema20"),
                    "score": sig.get("composite_score", sig.get("score", 0.0)),
                    "composite_score": sig.get("composite_score", sig.get("score", 0.0)),
                    "quality_score": sig.get("quality_score", sig.get("composite_score", 0.0)),
                    "tier_label": sig.get("tier_label", "Rejected"),
                    "strategy": sig["strategy"],
                    "regime": regime_str,
                    "is_fallback": bool(sig.get("is_fallback", False)),
                    "target_1": sig.get("target_1"),
                    "target_2": sig.get("target_2"),
                    "target_3": sig.get("target_3"),
                    "target_1_atr": sig.get("target_1_atr"),
                    "target_2_atr": sig.get("target_2_atr"),
                    "target_3_atr": sig.get("target_3_atr"),
                    "target_1_pct": sig.get("target_1_pct"),
                    "target_2_pct": sig.get("target_2_pct"),
                    "target_3_pct": sig.get("target_3_pct"),
                    "reach_prob_t1": sig.get("reach_prob_t1"),
                    "reach_prob_t2": sig.get("reach_prob_t2"),
                    "reach_prob_t3": sig.get("reach_prob_t3"),
                    "scale_out_weights": sig.get("scale_out_weights", "50/30/20"),
                    "weighted_rr": sig.get("weighted_rr"),
                    "weighted_rr_honest": sig.get("weighted_rr_honest"),
                    "weighted_scaleout_rr": sig.get("weighted_scaleout_rr", sig.get("weighted_rr_honest")),
                    "entry_location_zone": sig.get("entry_location_zone"),
                    "position_sizing": None,
                    "narrative": sig.get("narrative"),
                    "strategy_name": sig["strategy"],
                    "context_score": sig.get("context_score", 0.0),
                    # GTM persistence columns
                    "entry_date": get_next_trading_day(datetime.strptime(sig["scan_date"], "%Y-%m-%d").date()).isoformat(),
                    "status": "rejected" if is_rejected else "pending",
                    "sell_signal": False,
                    "sell_signal_reason": sig.get("rejection_reason") if is_rejected else None,
                    "rejection_reason": sig.get("rejection_reason") if is_rejected else None,
                    "sell_price": None,
                    # Context breakdown columns
                    "context_analyst": float(sig.get("context_analyst") or 0.0),
                    "context_earnings": float(sig.get("context_earnings") or 0.0),
                    "context_fundamental": float(sig.get("context_fundamental") or 0.0),
                    "context_news": float(sig.get("context_news") or 0.0),
                    # Veto and ratios
                    "de_ratio": sig.get("de_ratio"),
                    "current_ratio": sig.get("current_ratio"),
                    "earnings_surprise_pct": sig.get("earnings_surprise_pct"),
                    "finbert_sentiment": sig.get("finbert_sentiment"),
                    # Legacy schema compatibility columns (pure recommendation engine does not size)
                    "allocated_dollars": None,
                    "exact_shares": None,
                    "max_shares": None,
                    # Earnings and Survivorship Risk columns
                    "next_earnings_date": sig.get("next_earnings_date"),
                    "days_to_earnings": sig.get("days_to_earnings"),
                    "earnings_rejected": bool(sig.get("earnings_rejected", False)),
                    "reach_prob_raw": sig.get("reach_prob_raw"),
                    "reach_prob_adjusted": sig.get("reach_prob_adjusted"),
                    "reach_prob_t1_ci_low": sig.get("reach_prob_t1_ci_low"),
                    "reach_prob_t1_ci_high": sig.get("reach_prob_t1_ci_high"),
                    "reach_prob_effective_samples": sig.get("reach_prob_effective_samples"),
                    "reach_prob_source": sig.get("reach_prob_source"),
                    "strategy_win_rate": sig.get("strategy_win_rate"),
                    "strategy_expectancy_pct": sig.get("strategy_expectancy_pct"),
                    "strategy_trades": sig.get("strategy_trades"),
                    "strategy_beta_adjusted_pct": sig.get("strategy_beta_adjusted_pct"),
                    "strategy_excess_vs_spy_pct": sig.get("strategy_excess_vs_spy_pct"),
                    "strategy_expected_r": sig.get("strategy_expected_r"),
                    "strategy_exit_stop_pct": sig.get("strategy_exit_stop_pct"),
                    "strategy_exit_target_pct": sig.get("strategy_exit_target_pct"),
                    "strategy_exit_expiry_pct": sig.get("strategy_exit_expiry_pct"),
                    "strategy_t2_hit_pct": sig.get("strategy_t2_hit_pct"),
                    "strategy_t3_hit_pct": sig.get("strategy_t3_hit_pct"),
                    "earnings_unknown": sig.get("earnings_unknown"),
                    "event_lock_unknown": sig.get("event_lock_unknown"),
                    "pe_ratio": sig.get("pe_ratio"),
                    "eps_ttm": sig.get("eps_ttm"),
                    "fundamentals_source": sig.get("fundamentals_source"),
                    "fundamentals_as_of": sig.get("fundamentals_as_of"),
                    "negative_equity": sig.get("negative_equity"),
                }
            )
    else:
        logger.info("No technically qualified signals found.")

    rsi_breadth_pct = round(100.0 * rsi_passed_count / scanned_count, 1) if scanned_count > 0 else 0.0
    signals_recommended = len([s for s in ranked_signals if s.get("status") != "rejected"])
    
    if ranked_signals:
        logger.info("=== FINAL RECOMMENDED SIGNALS ===")
        for s in ranked_signals:
            logger.info(f"Ticker: {s['ticker']:<5} | Strategy: {s['strategy']:<25} | Composite Score: {s['composite_score']:.2f} | Status: {s['status']} | Tier: {s['tier_label']}")
        logger.info("=================================")
    else:
        logger.info("No qualifying stock ideas tonight.")

    duration = round(time.time() - start_time, 2)
    status = "success"

    # Collect disqualification reasons from rejected signals
    disqualification_reasons = {}
    for r_sig in rejected_signals_to_insert:
        t = r_sig.get("ticker", "").upper()
        if t:
            disqualification_reasons[t] = r_sig.get("rejection_reason") or "Filter rejected"

    if is_targeted:
        logger.info(f"[TARGETED REFRESH] Finished evaluating {len(tickers)} current ideas. Qualified: {sorted(list(qualified_tickers))}")
        if universe_unavailable and crossed_open():   # a Refresh (--tickers) is not a session decision
            return None
        if dry_run:
            logger.info("[DRY RUN] Targeted refresh: would reconcile active recommendations against qualified tickers.")
        else:
            updated_analytics = dict(active_qualified_recommendations)
            for sig in (qualified_recommendations if 'qualified_recommendations' in locals() else []):
                updated_analytics[sig["ticker"].upper()] = sig
            try:
                data_ready_targets = data_ready_tickers & {t.upper() for t in tickers}
                missing_data = sorted({t.upper() for t in tickers} - data_ready_targets)
                if missing_data:
                    logger.warning("[TARGETED REFRESH] No current price data for: %s", ", ".join(missing_data))
                reconcile_recommendation_lifecycle(
                    supabase=supabase,
                    qualified_tickers=qualified_tickers,
                    scan_successful=True,
                    scanned_count=len(data_ready_targets),
                    min_required_scanned=len(tickers),
                    disqualification_reasons=disqualification_reasons,
                    target_tickers=set(tickers),
                    updated_analytics=updated_analytics,
                    successfully_evaluated_tickers=successfully_evaluated_tickers,
                    current_scan_date=market_data_date,
                    refresh_fundamentals=True,
                )
                logger.info("[TARGETED REFRESH] Reconciled active recommendations for targeted tickers.")
            except Exception as e:
                logger.error("Failed to reconcile targeted lifecycle: %s", e)
                error_msg = f"Lifecycle reconciliation failed: {e}"

        report_provider_health()
        if universe_unavailable:
            return record_universe_unavailable(supabase, signal_date, regime_str, dry_run, len(tickers))
        return {
            "status": "completed",
            "scanned_count": len(successfully_evaluated_tickers),
            "qualified_tickers": list(qualified_tickers),
            "disqualification_reasons": disqualification_reasons,
        }

    if crossed_open():   # no lifecycle, signals, history, exclusions or scan_log for the session (a gap gets `missed`)
        return None
    if dry_run:
        logger.info(f"[DRY RUN] Qualified tickers tonight ({len(qualified_tickers)}): {sorted(list(qualified_tickers))}")
        logger.info("[DRY RUN] Would reconcile active recommendations against qualified tickers and market quotes.")
        logger.info("[DRY RUN] Skipped lifecycle reconciliation, archiving, clearing, and inserting signals.")
    else:
        min_req = min(50, len(tickers) // 4) if len(tickers) >= 50 else 1
        updated_analytics = dict(active_qualified_recommendations)
        for sig in (qualified_recommendations if 'qualified_recommendations' in locals() else []):
            updated_analytics[sig["ticker"].upper()] = sig
        try:
            reconcile_recommendation_lifecycle(
                supabase=supabase,
                qualified_tickers=qualified_tickers,
                scan_successful=True,
                scanned_count=len(successfully_evaluated_tickers),
                min_required_scanned=min_req,
                disqualification_reasons=disqualification_reasons,
                updated_analytics=updated_analytics,
                successfully_evaluated_tickers=successfully_evaluated_tickers,
                universe_is_fallback=LAST_UNIVERSE_IS_FALLBACK,
                current_scan_date=market_data_date,
                refresh_fundamentals=True,
            )
            logger.info("Clearing previous rejected audit entries from Supabase...")
            supabase.table("signals").delete().eq("status", "rejected").execute()
            logger.info("Previous audit entries cleared.")
        except Exception as e:
            logger.error("Failed to reconcile lifecycle or clear signals: %s", e)
            error_msg = f"Lifecycle reconciliation failed: {e}"

        try:
            if ranked_signals:
                logger.info("Inserting %d ranked signals...", len(ranked_signals))
                
                # Also archive new signals to signals_history as open outcomes
                history_rows = []
                for sig in ranked_signals:
                    ticker = sig.get("ticker", "")
                    history_rows.append({
                        "signal_id": sig.get("id"),
                        "scan_date": sig.get("scan_date"),
                        "ticker": ticker,
                        "company_name": sig.get("company_name"),
                        "industry": sig.get("industry"),
                        "price": sig.get("price"),
                        "entry_price": sig.get("entry_price"),
                        "reference_entry_price": sig.get("reference_entry_price") or sig.get("entry_price"),
                        "stop_loss": sig.get("stop_loss"),
                        "exit_price": sig.get("exit_price"),
                        "upside_pct": sig.get("upside_pct"),
                        "risk_reward": sig.get("risk_reward"),
                        "current_rsi": sig.get("current_rsi"),
                        "rsi_min_10d": sig.get("rsi_min_10d"),
                        "volume_ratio": sig.get("volume_ratio"),
                        "adx_value": sig.get("adx_value"),
                        "macd_histogram": sig.get("macd_histogram"),
                        "ema20": sig.get("ema20"),
                        "score": sig.get("composite_score", sig.get("score", 0.0)),
                        "composite_score": sig.get("composite_score", sig.get("score", 0.0)),
                        "quality_score": sig.get("quality_score", sig.get("composite_score", 0.0)),
                        "tier_label": sig.get("tier_label", "Rejected"),
                        "strategy": sig.get("strategy"),
                        # Strategy-level backtest evidence the score used (not legacy per-ticker metrics)
                        "past_win_rate": sig.get("strategy_win_rate"),
                        "expectancy_pct": sig.get("strategy_expectancy_pct"),
                        "total_trades": sig.get("strategy_trades") or None,
                        "regime": regime_str,
                        "earnings_date": sig.get("earnings_date"),
                        "is_momentum_exception": sig.get("is_momentum_exception", False),
                        "distance_from_high_pct": sig.get("distance_from_high_pct"),
                        "target_1": sig.get("target_1"),
                        "target_2": sig.get("target_2"),
                        "target_3": sig.get("target_3"),
                        "target_1_atr": sig.get("target_1_atr"),
                        "target_2_atr": sig.get("target_2_atr"),
                        "target_3_atr": sig.get("target_3_atr"),
                        "target_1_pct": sig.get("target_1_pct"),
                        "target_2_pct": sig.get("target_2_pct"),
                        "target_3_pct": sig.get("target_3_pct"),
                        "reach_prob_t1": sig.get("reach_prob_t1"),
                        "reach_prob_t2": sig.get("reach_prob_t2"),
                        "reach_prob_t3": sig.get("reach_prob_t3"),
                        "scale_out_weights": sig.get("scale_out_weights", "50/30/20"),
                        "weighted_rr": sig.get("weighted_rr"),
                        "weighted_rr_honest": sig.get("weighted_rr_honest"),
                        "weighted_scaleout_rr": sig.get("weighted_scaleout_rr", sig.get("weighted_rr_honest")),
                        "entry_location_zone": sig.get("entry_location_zone"),
                        "position_sizing": None,
                        "narrative": sig.get("narrative"),
                        "strategy_name": sig.get("strategy_name"),
                        "outcome": "rejected" if sig.get("status") == "rejected" else "open",
                        "sell_signal_reason": sig.get("rejection_reason"),
                        "rejection_reason": sig.get("rejection_reason"),
                        "context_score": sig.get("context_score", 0.0),
                        "context_analyst": float(sig.get("context_analyst") or 0.0),
                        "context_earnings": float(sig.get("context_earnings") or 0.0),
                        "context_fundamental": float(sig.get("context_fundamental") or 0.0),
                        "context_news": float(sig.get("context_news") or 0.0),
                        "de_ratio": sig.get("de_ratio"),
                        "current_ratio": sig.get("current_ratio"),
                        "earnings_surprise_pct": sig.get("earnings_surprise_pct"),
                        "finbert_sentiment": sig.get("finbert_sentiment"),
                        "allocated_dollars": None,
                        "exact_shares": None,
                        "max_shares": None,
                        "next_earnings_date": sig.get("next_earnings_date"),
                        "days_to_earnings": sig.get("days_to_earnings"),
                        "earnings_rejected": bool(sig.get("earnings_rejected", False)),
                        "reach_prob_raw": sig.get("reach_prob_raw"),
                        "reach_prob_adjusted": sig.get("reach_prob_adjusted"),
                        "reach_prob_t1_ci_low": sig.get("reach_prob_t1_ci_low"),
                        "reach_prob_t1_ci_high": sig.get("reach_prob_t1_ci_high"),
                        "reach_prob_effective_samples": sig.get("reach_prob_effective_samples"),
                        "reach_prob_source": sig.get("reach_prob_source"),
                        "strategy_win_rate": sig.get("strategy_win_rate"),
                        "strategy_expectancy_pct": sig.get("strategy_expectancy_pct"),
                        "strategy_trades": sig.get("strategy_trades"),
                        "strategy_beta_adjusted_pct": sig.get("strategy_beta_adjusted_pct"),
                        "strategy_excess_vs_spy_pct": sig.get("strategy_excess_vs_spy_pct"),
                        "strategy_expected_r": sig.get("strategy_expected_r"),
                        "strategy_exit_stop_pct": sig.get("strategy_exit_stop_pct"),
                        "strategy_exit_target_pct": sig.get("strategy_exit_target_pct"),
                        "strategy_exit_expiry_pct": sig.get("strategy_exit_expiry_pct"),
                        "strategy_t2_hit_pct": sig.get("strategy_t2_hit_pct"),
                        "strategy_t3_hit_pct": sig.get("strategy_t3_hit_pct"),
                        "earnings_unknown": sig.get("earnings_unknown"),
                        "event_lock_unknown": sig.get("event_lock_unknown"),
                        "pe_ratio": sig.get("pe_ratio"),
                        "eps_ttm": sig.get("eps_ttm"),
                        "fundamentals_source": sig.get("fundamentals_source"),
                        "fundamentals_as_of": sig.get("fundamentals_as_of"),
                        "negative_equity": sig.get("negative_equity"),
                    })
                
                # Direct persistence with full schema parity and exact instance identity.
                # Unmigrated optional columns are dropped one at a time (only those named by the DB).
                droppable = set(OPTIONAL_INSERT_COLUMNS)
                write_with_missing_column_retry(
                    lambda rows: supabase.table("signals").insert(rows).execute(), ranked_signals, droppable,
                )

                def _write_history(rows):
                    try:
                        supabase.table("signals_history").upsert(rows, on_conflict="signal_id").execute()
                    except Exception as hist_err:
                        if "42P10" in str(hist_err):
                            logger.warning("PostgREST 42P10 detected (partial index requires predicate). Inserting history records directly.")
                            supabase.table("signals_history").insert(rows).execute()
                        else:
                            raise

                write_with_missing_column_retry(_write_history, _replace_history_audit(supabase, history_rows), droppable)
                logger.info("Signals inserted and archived successfully.")
            else:
                logger.info("No signals to insert.")
        except Exception as e:
            status = "failed"
            error_msg = str(e)
            logger.error("Database insertion failed: %s", e)

    logger.info(
        "RSI breadth: %d/%d tickers passed RSI gate (%.1f%%)",
        rsi_passed_count,
        scanned_count,
        rsi_breadth_pct,
    )

    effective_universe_source = (universe_source or os.environ.get("UNIVERSE_SOURCE", "expanded")).lower()
    if status == "success" and LAST_UNIVERSE_IS_FALLBACK and effective_universe_source == "expanded":
        status = "degraded_universe"
    if status == "success" and data_is_stale:
        status = "stale_data"
        error_msg = error_msg or stale_detail or f"Latest cached session {last_cached_after_refresh} < market date {scan_date_dt}"
    if not is_targeted:
        write_exclusions(signal_date, cache_manager.pending_refetch(), cache_manager.split_flagged(), stale_bar_tickers,
                         cs_ranking)
    note = data_note(cache_manager.pending_refetch(), cache_manager.split_flagged())
    if note:
        logger.warning("[CACHE SYNC] %s", note)
        error_msg = f"{error_msg}; {note}" if error_msg else note
    sec_note, sec_degraded = _sec_run_status()
    if sec_note:
        logger.warning("[SEC EARNINGS] %s", sec_note)
        error_msg = f"{error_msg}; {sec_note}" if error_msg else sec_note
    if status == "success" and sec_degraded:
        status = "degraded_sec"

    scan_log_row = {
        "scan_date": signal_date,
        "tickers_scanned": scanned_count,
        "signals_generated": signals_qualified,
        "signals_qualified": signals_qualified,
        "signals_recommended": signals_recommended,
        "scan_duration_secs": duration,
        "status": status,
        "error_message": error_msg,
        "regime": regime_str,
        "failed_rsi_gate": gate_rejections["failed_rsi_gate"],
        "failed_adx_gate": gate_rejections["failed_adx_gate"],
        "failed_trend_gate": gate_rejections["failed_trend_gate"],
        "failed_volume_gate": gate_rejections["failed_volume_gate"],
        "failed_maxrisk_gate": gate_rejections["failed_maxrisk_gate"],
        "failed_minrisk_gate": gate_rejections["failed_minrisk_gate"],
        "failed_maxgap_gate": gate_rejections["failed_maxgap_gate"],
        "failed_earnings_gate": gate_rejections["failed_earnings_gate"],
        "failed_trades_gate": gate_rejections["failed_trades_gate"],
        "momentum_exceptions": gate_rejections["momentum_exceptions"],
        "rsi_breadth_pct": rsi_breadth_pct,
        "signals_strong_buy": signals_strong_buy,
        "signals_buy": signals_buy,
        "signals_blocked": signals_blocked,
        "strategy_breakdown": strategy_counts,
        "active_strategies": len(allowed_strategies),
        "skipped_strategies": skipped_strategies,
    }

    if not dry_run:
        try:
            # when this status was written (created_at keeps the first attempt); read by the health check's deadline
            scan_log_row["updated_at"] = get_execution_timestamp_utc()
            logger.info("Logging scan to scan_log: %s", scan_log_row)
            write_with_missing_column_retry(lambda r: supabase.table("scan_log").upsert(r, on_conflict="scan_date").execute(),
                                            scan_log_row, allowed_to_drop={"updated_at"})
            logger.info("Scan log recorded successfully.")
        except Exception as e:
            logger.error("Failed to record scan log: %s", e)
            sys.exit(1)
    else:
        logger.info("[DRY RUN] Skipped logging scan to scan_log. Row: %s", scan_log_row)

    if status == "failed":
        sys.exit(1)

    logger.info(GLOBAL_EARNINGS_TRACKER.format_summary())
    report_provider_health()

    logger.info("=" * 60)
    logger.info("Strategy 1.3 Rev B signal generation complete.")
    logger.info(
        "Regime: %s | Scanned: %d | Qualified: %d | Recommended: %d | Duration: %.1fs",
        regime_str.upper(),
        scanned_count,
        signals_qualified,
        signals_recommended,
        duration,
    )
    logger.info("=" * 60)


def session_already_succeeded() -> bool:
    """
    Scheduled reruns (nightly_scan.yml's second attempt): True when scan_log already records a
    successful scan of the latest completed session. Any other status, or an unreadable scan_log,
    means the session is scanned again.
    """
    from src.utils.market_date import latest_completed_session
    session = latest_completed_session().isoformat()
    try:
        rows = get_client().table("scan_log").select("status").eq("scan_date", session).execute().data or []
    except Exception as e:
        logger.warning("[SECOND ATTEMPT] scan_log unreadable (%s); scanning %s.", e, session)
        return False
    if any(r.get("status") == "success" for r in rows):
        logger.info("[SECOND ATTEMPT] Session %s already scanned successfully; nothing to do.", session)
        return True
    return False


def mark_skipped() -> None:
    """Tell nightly_scan.yml this run decided nothing (its outcome-validation job is skipped)."""
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write("skipped=true\n")


def past_next_open(now: Optional[datetime] = None, client=None, dry_run: bool = False, session=None) -> bool:
    """
    D10 (2026-12-09): nothing is decided after a session's next open; its fills had passed. True when the latest
    completed session's next open has passed: the run then scans nothing. A session without a scan_log row gets
    a not-success `missed` row; an existing row (a success, or a stale_data or other attempt that already records
    the gap and its cause) is left as it is. With `session` (the run's own), it is the second check, made right
    before a scan that started earlier writes its results: True means the run crossed the open and writes none.
    """
    from src.utils.market_date import latest_completed_session, next_open_utc
    now = now or datetime.now(timezone.utc)
    crossed = session is not None
    session = session or latest_completed_session(now)
    opens = next_open_utc(session)
    if now < opens:
        return False
    if crossed:
        logger.warning("[D10] This run crossed session %s's next open (%s UTC) before writing its results: "
                       "nothing written for the session.", session, opens.strftime("%Y-%m-%d %H:%M"))
    try:
        client = client or get_client()
        rows = client.table("scan_log").select("status").eq("scan_date", session.isoformat()).execute().data or []
    except Exception as e:
        logger.error("[D10] Session %s's next open (%s UTC) has passed and scan_log is unreadable (%s): nothing "
                     "scanned, nothing recorded.", session, opens.strftime("%Y-%m-%d %H:%M"), e)
        return True
    if rows:
        logger.info("[D10] Session %s's next open (%s UTC) has passed; scan_log already records it (%s): nothing to do.",
                    session, opens.strftime("%Y-%m-%d %H:%M"), rows[0].get("status"))
        return True
    row = {"scan_date": session.isoformat(), "status": "missed", "tickers_scanned": 0, "signals_generated": 0,
           "signals_qualified": 0, "signals_recommended": 0, "updated_at": now.isoformat(),
           "error_message": f"No scan: this run started after the session's next open ({opens:%Y-%m-%d %H:%M} UTC). "
                            "Forward-test gap; no backfill (D10)."}
    logger.warning("[D10] Session %s's next open (%s UTC) has passed with no scan: recording it as missed.",
                   session, opens.strftime("%Y-%m-%d %H:%M"))
    if dry_run:
        logger.info("[DRY RUN] Skipped writing scan_log row: %s", row)
    else:
        write_with_missing_column_retry(lambda r: client.table("scan_log").upsert(r, on_conflict="scan_date").execute(),
                                        row, allowed_to_drop={"updated_at"})
    return True


def main():
    parser = argparse.ArgumentParser(description="Generate Nightly Stock Signals")
    parser.add_argument("--dry-run", action="store_true", help="Run scan logic without writing to database")
    parser.add_argument(
        "--force-refresh",
        "--force",
        dest="force_refresh",
        action="store_true",
        help="Delete all cached parquet files and re-download fresh data from yfinance for the full universe",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable verbose logging")
    parser.add_argument(
        "--cache-mode",
        choices=["local", "incremental", "force"],
        default=None,
        help="Override automatic cache mode detection (local=no downloads, incremental=missing days only, force=full re-download)",
    )
    parser.add_argument(
        "--tickers",
        nargs="+",
        default=None,
        help="Targeted evaluation for specified tickers only (e.g. for Refresh Current Ideas)",
    )
    parser.add_argument(
        "--universe",
        choices=["expanded", "benchmark"],
        default=None,
        help="Universe source ('expanded' for broad US common equities, 'benchmark' for S&P 500 + Nasdaq-100)",
    )
    parser.add_argument(
        "--max-provider-fetches",
        type=int,
        default=None,
        help="Maximum external earnings provider network requests allowed (default 0 for normal market scan; unbounded provider fetching is prohibited)",
    )
    args = parser.parse_args()
    sanitized_tickers = None
    if getattr(args, "tickers", None):
        import re
        raw_list = args.tickers
        flat_tickers = []
        for item in raw_list:
            for t in re.split(r"[,\s]+", str(item).strip()):
                t_clean = t.strip().upper()
                if t_clean and re.match(r"^[A-Z0-9.\-]{1,10}$", t_clean):
                    flat_tickers.append(t_clean)
        if flat_tickers:
            sanitized_tickers = sorted(list(set(flat_tickers)))

    # A whole-universe scan decides a session: never after its next open (D10). Refresh (--tickers) is not one.
    if not sanitized_tickers and (past_next_open(dry_run=getattr(args, "dry_run", False)) or (
            os.environ.get("SKIP_IF_SESSION_DONE") == "true" and session_already_succeeded())):
        mark_skipped()
        return

    run_scan(
        dry_run=getattr(args, "dry_run", False),
        cache_mode=getattr(args, "cache_mode", "auto"),
        force_refresh=getattr(args, "force_refresh", False),
        target_tickers=sanitized_tickers,
        verbose=getattr(args, "verbose", False),
        universe_source=getattr(args, "universe", None),
        max_provider_fetches=getattr(args, "max_provider_fetches", None),
    )


if __name__ == "__main__":
    main()
