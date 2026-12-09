"""
Nightly swing signals job
=========================
Runs after the US close on GitHub Actions (.github/workflows/swing_signals.yml). Every sleeve input
comes from src/swing/engine.py, the code the holdout backtest (scripts/research_swing.py) runs:
run_book() for the latest session, simulate_swing_trade() for open signals.

  1. Fresh daily bars for U1 (+ SPY, sector ETFs, open-signal tickers), incremental, own cache.
  2. Stale data: if SPY's latest bar is not the latest completed NYSE session, no BUYs are
     published; open signals are still reconciled against the bars that exist.
  3. SEC filings since 2006 (refreshed only for companies with new filings in the daily indexes),
     insider purchases (quarterly data sets + daily Form 4 XML), earnings dates for G0 from the
     earnings_calendar table, else estimated from SEC history, else issued with earnings_unknown.
  4. Reconcile open signals (stop / target / rule exits; pending SELLs decided at tonight's close).
  5. New signals per sleeve in its mode from config/swing_sleeves.json (LIVE on U1, LIVE-SP500 on
     current S&P 500 members, SHADOW tracked on U1 and never alerted). The combined live book holds
     one open signal per ticker, priority E > I > N > P > T. BUYs are decided for the latest session
     only: each sleeve's decision is a SCAN line in that session's ledger file, and every earlier
     session it never decided (a missed run, stale data, a skipped sleeve) gets a GAP line instead.
  6. Supabase (swing_signals, swing_ledger, swing_events, swing_sleeve_status), ledger/*.jsonl,
     Apprise alerts (APPRISE_URLS) for LIVE sleeves only.
"""

import argparse
import json
import logging
import os
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
import pandas as pd

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)
os.environ.setdefault("SKIP_NLP", "true")

from src.swing.engine import build_context, run_book  # noqa: E402
from src.swing.exits import max_holding_sessions_for_sleeve, simulate_swing_trade  # noqa: E402
from src.swing.ledger import native, record_ledger_entry, record_marker  # noqa: E402
from src.swing.rules import SLEEVE_PRIORITY  # noqa: E402
from src.outcome.outcome_calculator import rebase_levels  # noqa: E402
from src.utils.market_date import next_open_utc  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("generate_swing_signals")

CONFIG = os.path.join(PROJECT_ROOT, "config", "swing_sleeves.json")
STATE = os.path.join(PROJECT_ROOT, "data", "swing_live", "state.json")
LIVE_SEC_DIR = os.path.join(PROJECT_ROOT, "data", "swing_live", "sec_filings")
SLEEVES = ("T", "E", "N", "P", "I")
SLEEVE_NAMES = {"T": "Trend", "E": "Earnings reaction", "N": "Catalyst gap", "P": "Large-cap pullback",
                "I": "Insider cluster buying"}
LIVE_MODES = ("LIVE", "LIVE-SP500")
PANEL_SESSIONS = 800


def sessions_after(a: date, b: date, cal) -> int:
    """Sessions from session a to session b (0 when b <= a)."""
    n = 0
    while a < b and n < 400:
        a, n = cal.shift(a, 1), n + 1
    return n


def blocked_until(open_keys, recent_closed, cal) -> Dict[str, Dict[str, date]]:
    """Per sleeve, ticker -> first session a new signal is allowed (run_book's open_until): date.max while a
    signal is open, else 11 sessions after the latest recent exit (the 10-session cooldown). A cooldown never
    overrides an open signal, and the latest exit wins (both broke on 2026-11-02: re-entries while open)."""
    busy: Dict[str, Dict[str, date]] = defaultdict(dict)
    for sl, t in open_keys:
        busy[sl][t] = date.max
    for r in recent_closed:
        sl, t = r["sleeve"], r["ticker"]
        if busy[sl].get(t) != date.max:
            busy[sl][t] = max(busy[sl].get(t, date.min), cal.shift(date.fromisoformat(r["exit_date"]), 11))
    return busy


def processed_sessions(status_rows: Dict[str, Dict[str, Any]]) -> Tuple[Optional[date], Dict[str, Optional[date]]]:
    """(the job's last processed session, each sleeve's last session with a BUY scan), from
    swing_sleeve_status.details: last_session (stale runs excluded) and processed_session. A row written
    before processed_session existed falls back to the job's session."""
    details = {sl: (r.get("details") or {}) for sl, r in status_rows.items()}
    job = [date.fromisoformat(d["last_session"]) for d in details.values() if d.get("last_session") and not d.get("stale")]
    job_last = max(job) if job else None
    own = {sl: (date.fromisoformat(details[sl]["processed_session"]) if details.get(sl, {}).get("processed_session")
                else job_last) for sl in SLEEVES}
    return job_last, own


def scan_window(own: Optional[date], job_last: Optional[date], last_bar: date) -> Optional[Tuple[date, bool]]:
    """(the session to scan, re-run) for one sleeve, or None when it already scanned last_bar (no BUYs twice for
    a session). BUYs are decided for the latest session only; the earlier sessions a sleeve missed get GAP lines
    (missed_sessions), never a late BUY: their next-open fills had passed (user decision D7, 2026-12-07)."""
    if own is not None and own >= last_bar:
        return None
    return last_bar, job_last is not None and job_last >= last_bar


def missed_sessions(own: Optional[date], last_bar: date, cal) -> List[date]:
    """Sessions after the sleeve's last BUY decision and before last_bar: none was or will be made for them."""
    out: List[date] = []
    s = cal.shift(own, 1) if own is not None else last_bar
    while s < last_bar and len(out) < 400:
        out.append(s)
        s = cal.shift(s, 1)
    return out


def gap_reason(s: date, job_last: Optional[date], last_bar: date, run_id: Optional[str]) -> str:
    if job_last is not None and s <= job_last:
        why = "the sleeve was skipped on the run that processed this session (incomplete inputs, e.g. insider data)"
    else:
        why = "no run processed this session before the next one; its exits were reconciled later"
    return f"No BUY decision: {why}. Run {run_id} processed {last_bar}. Forward-test gap; no backfill."


def after_open_gaps(own: Dict[str, Optional[date]], session: date, now: datetime, cal) -> Optional[Dict[str, List[date]]]:
    """D10 (2026-12-09): nothing is decided after a session's next open, when its fills had passed. None before
    that open (the run decides as usual); after it, for each sleeve that has not decided the session, the sessions
    that get GAP lines (any earlier undecided ones, then the session itself) and no BUYs."""
    if now < next_open_utc(session):
        return None
    return {sl: missed_sessions(d, session, cal) + [session] for sl, d in own.items() if d is None or d < session}


def open_gap_reason(session: date, opens: datetime, run_id: Optional[str]) -> str:
    return (f"No BUY decision: the session's next open ({opens:%Y-%m-%d %H:%M} UTC) had passed when run {run_id} "
            "reached its decision (D10). Forward-test gap; no backfill.")


def simulate_row(r: Dict[str, Any], a, ctx):
    """(trade, rebase ratio) for an issued signal on tonight's bars. Levels are in actual prices on the signal
    date; a refetch after a dividend or split re-adjusts the bars (false stops logged days late, 2026-10/11),
    so they are replayed on the bars' basis, as the Ideas lifecycle does (rebase_levels)."""
    sd = date.fromisoformat(r["signal_date"])
    i = a.pos(sd)
    (stop, target), ratio = rebase_levels([float(r["stop_loss"]), float(r["target"]) if r.get("target") else None],
                                          r.get("entry_signal_close"), float(a.c[i]))
    lk = a.locked_array()
    locked = [a.index[k].date() for k in range(i + 1, len(a.c)) if lk[k]]
    tr = simulate_swing_trade(r["ticker"], r["sleeve"], sd, stop, target, a.bars(), (ctx.spy_open, ctx.spy_close),
                              next_reaction_sessions=a.reactions, event_locked_sessions=locked, beta=r.get("beta"))
    return tr, ratio


def review_inputs(rows: List[Dict[str, Any]], ctx, cost: float = 0.10):
    """The forward-test review's swing inputs (report only; docs/forward-test-reviews.md). Every non-void signal
    is replayed on tonight's bars (simulate_row): closed ones keep their beta-adjusted return and get the median
    of 200 placebo runs built like the holdout's (SwingPlacebo); open ones are marked at the latest close, net
    of costs, beta-adjusted against SPY from the fill-day open. Returns (rows, marks, placebo medians) by id."""
    from src.swing.engine import SwingPlacebo
    out, marks, closed = [], {}, defaultdict(list)
    for r in rows:
        a = ctx.tickers.get(r["ticker"])
        sd = date.fromisoformat(r["signal_date"])
        i = a.pos(sd) if a is not None else None
        if r["status"] == "void" or i is None:
            continue
        tr, _ = simulate_row(r, a, ctx)
        if tr is not None and tr.exit_date is not None:
            tr.details = dict(tr.details or {}, atr14=float(a.atr[i]), signal_close=float(a.c[i]))
            closed[r["sleeve"]].append((r["id"], tr))
            out.append({"id": r["id"], "sleeve": r["sleeve"], "status": "closed", "beta_adj_pct": tr.beta_adj_pct,
                        "signal_date": r["signal_date"]})
            continue
        out.append({"id": r["id"], "sleeve": r["sleeve"], "status": "open", "beta_adj_pct": None, "signal_date": r["signal_date"]})
        if i + 1 < len(a.c) and r.get("beta") is not None:
            so, sc = ctx.spy_open.get(a.index[i + 1].date()), ctx.spy_close.get(a.index[-1].date())
            fill = float(a.o[i + 1])
            if so and sc and fill > 0:
                marks[r["id"]] = (float(a.c[-1]) / fill - 1) * 100 - 2 * cost - float(r["beta"]) * (sc / so - 1) * 100
    medians = {}
    placebo = SwingPlacebo(ctx, cost_pct_per_side=cost) if closed else None
    for sl, items in closed.items():
        med = placebo.run(sl, [tr for _, tr in items])["per_trade_median"]
        medians.update({k: (float(m) if np.isfinite(m) else None) for (k, _), m in zip(items, med)})
    return out, marks, medians


def ledger_key(session_date, action, sleeve, ticker, signal_date=None) -> Tuple:
    """One BUY and one SELL per signal: (session, action, sleeve, ticker, signal date). A BUY's session is its
    signal date; SELLs logged before 2026-11-28 carry no signal date."""
    sd = signal_date or (session_date if action == "BUY" else None)
    return (str(session_date)[:10], action, sleeve, ticker, None if sd is None else str(sd)[:10])


def load_config() -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """Sleeve modes from the research run. Anything missing or unproven is SHADOW."""
    try:
        with open(CONFIG, encoding="utf-8") as f:
            doc = json.load(f)
    except Exception:
        doc = {}
    sleeves = doc.get("sleeves") if isinstance(doc.get("sleeves"), dict) else {}
    prov = doc.get("provenance") or {}
    if not prov.get("github_run_id") or prov.get("smoke"):
        sleeves = {}                                         # no real research run: nothing is LIVE
    out = {}
    for s in SLEEVES:
        c = dict(sleeves.get(s) or {})
        c.setdefault("status", "SHADOW")
        c.setdefault("reasons", ["not yet tested"] if not sleeves else [])
        out[s] = c
    return out, prov


def client_or_none():
    try:
        from jobs.supabase_client import get_client
        return get_client()
    except Exception as e:
        logger.warning("Supabase unavailable (%s): nothing will be written to the database.", e)
        return None


def fetch_rows(client, table: str, **eq) -> List[Dict[str, Any]]:
    if client is None:
        return []
    out, start = [], 0
    while True:
        q = client.table(table).select("*")
        for k, v in eq.items():
            q = q.eq(k, v)
        r = q.range(start, start + 999).execute().data or []
        out += r
        if len(r) < 1000:
            return out
        start += 1000


def earnings_lookup(client, filings_ctx_tickers, cal):
    """G0 earnings dates for live: earnings_calendar table, else SEC estimate, else unknown."""
    from src.trade_hygiene import estimate_next_earnings
    table = {}
    for r in fetch_rows(client, "earnings_calendar"):
        nd = r.get("next_earnings_date")
        if nd:
            try:
                table[str(r["ticker"]).upper()] = date.fromisoformat(str(nd)[:10])
            except ValueError:
                pass

    def known(ctx_tickers):
        def f(t: str, d: date):
            a = ctx_tickers[t]
            past = [x for x in a.reactions if x <= d]
            nxt = table.get(t)
            if nxt is not None and nxt >= d:
                return sorted(set(past + [nxt, cal.shift(nxt, 1)])), False     # timing unknown: that day or the next
            est = estimate_next_earnings(a.reactions, d) if a.reactions else None
            if est is not None:
                return sorted(set(past + [est])), False
            return past, True
        return f
    return known, len(table)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="No database writes, no alerts")
    ap.add_argument("--limit", type=int, default=None, help="Smoke test on the first N U1 tickers")
    ap.add_argument("--no-alerts", action="store_true")
    ap.add_argument("--form4-budget", type=int, default=8000)
    ap.add_argument("--plan-corrections", default=None, metavar="PATH",
                    help="write the swing-record correction plan (scripts/correct_swing_records.py) and stop: no writes")
    ap.add_argument("--review-report", default=None, metavar="PATH",
                    help="write the forward-test review's swing section (scripts/forward_test_review.py) and stop: no writes")
    ap.add_argument("--replay-report", default=None, metavar="PATH",
                    help="replay every sleeve from --replay-start to --replay-end and compare it with the live book "
                         "(scripts/swing_replay_compare.py), then stop: no writes")
    ap.add_argument("--replay-start", default="2026-10-13")
    ap.add_argument("--replay-end", default=None, help="the last session; the bars must end on it")
    ap.add_argument("--replay-nights", default=None, help="scripts/swing_replay_compare.py nights output")
    args = ap.parse_args()

    from scripts.research_signal_ic import SECTOR_TO_ETF
    from scripts.validate_backtest_pipeline import production_universe
    from src.providers.context.sec_fundamentals import get_sec_provider
    from src.research.survivorship import load_membership
    from src.swing import live
    from src.swing.data import CikResolver, load_filings, load_price_frames, sector_map
    from src.swing.engine import qualifying_purchases
    from src.trade_hygiene import SessionCalendar

    health: Dict[str, Any] = {}
    cfg, prov = load_config()
    session = live.latest_completed_session()
    logger.info("Latest completed NYSE session: %s; sleeve modes %s (research run %s)", session,
                {s: c["status"] for s, c in cfg.items()}, prov.get("github_run_id"))
    reads_only = bool(args.plan_corrections or args.review_report or args.replay_report)
    client = None if (args.dry_run and not reads_only) else client_or_none()   # a plan or review reads, never writes
    all_rows = fetch_rows(client, "swing_signals")
    open_rows = [r for r in all_rows if r["status"] == "open"]
    recent_closed = [r for r in all_rows if r["status"] == "closed"
                     and r.get("exit_date") and r["exit_date"] >= (session - timedelta(days=30)).isoformat()]
    issued_keys = {(r["sleeve"], r["ticker"], r["signal_date"]) for r in all_rows}
    status_rows = {r["sleeve"]: r for r in fetch_rows(client, "swing_sleeve_status")}
    if not reads_only and all(d is not None and d >= session for d in processed_sessions(status_rows)[1].values()):
        # D9: the first attempt with fresh data decided the session (or D10 recorded its gap): later attempts stop
        # here, before the price and SEC loads. That run also reconciled the exits on the same bars.
        logger.info("Every sleeve has decided session %s: nothing to do.", session)
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
                f.write("skipped=true\n")
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                f.write(f"### Swing signals, session {session}\n\n- Every sleeve had already decided it: nothing to do.\n")
        return 0
    ledger_keys = {ledger_key(r["session_date"], r["action"], r["sleeve"], r["ticker"], (r.get("details") or {}).get("signal_date"))
                   for r in fetch_rows(client, "swing_ledger") if r["action"] in ("BUY", "SELL")}

    # 1. Prices
    u1, _ = production_universe()
    u1 = sorted(u1)[: args.limit] if args.limit else sorted(u1)
    etfs = sorted(set(SECTOR_TO_ETF.values()))
    want = sorted(set(u1) | set(etfs) | {"SPY"} | {r["ticker"] for r in open_rows})
    health["prices"] = live.update_live_prices(want)
    frames = load_price_frames(live.PRICE_DIR, want)
    if "SPY" not in frames:
        logger.error("No SPY bars: nothing can be evaluated.")
        return 1
    spy = frames.pop("SPY")
    etf_close = pd.DataFrame({e: frames[e]["TR_CLOSE"] for e in etfs if e in frames})
    for e in etfs:
        frames.pop(e, None)
    last_bar = spy.index[-1].date()
    stale = last_bar != session
    u1_set = set(u1)
    fresh_pct, fresh_n = live.fresh_share({t: f for t, f in frames.items() if t in u1_set}, session)
    health["latest_bar"] = last_bar.isoformat()
    health["fresh_pct"] = round(fresh_pct, 2)
    if stale:
        logger.warning("[STALE DATA] SPY's latest bar %s is not the latest completed session %s: "
                       "no BUYs tonight; open signals are reconciled on the bars that exist.", last_bar, session)
    elif fresh_pct < live.MIN_FRESH_PCT:
        stale = True
        logger.warning("[STALE DATA] only %.1f%% of %d recently trading tickers have the %s bar (minimum %.0f%%): "
                       "no BUYs tonight; open signals are reconciled on the bars that exist.",
                       fresh_pct, fresh_n, session, live.MIN_FRESH_PCT)
    health["stale"] = stale

    # 2. SEC filings (refresh companies with new filings since the last run) and insider data
    sec = get_sec_provider()
    resolver = CikResolver(sec)
    state = {}
    if os.path.exists(STATE):
        try:
            state = json.load(open(STATE))
        except Exception:
            state = {}
    since = date.fromisoformat(state["last_session"]) if state.get("last_session") else session - timedelta(days=10)
    cal = SessionCalendar([d.date() for d in spy.index])
    days = [since + timedelta(days=k) for k in range((session - since).days + 1)]
    refresh = live.recent_filer_ciks(days, sec)
    filings, rights, health["sec"] = load_filings(frames, resolver, cache_dir=LIVE_SEC_DIR, refresh_ciks=refresh)
    health["sec"]["refreshed_ciks"] = len(refresh)

    insider = None
    # www.sec.gov connections pooled at the filing-index step sit idle through the ~20-minute SEC load; the
    # runner's network can drop them silently, and reusing one hung for the 300 s read timeout (runs
    # 46218128468, 46684670099, 46691244064). Drop the pool so the insider step reconnects.
    sec._session.close()
    try:
        from scripts.build_insider_history import build as build_insider, PURCHASES
        q_start = date(session.year - 4, 1, 1)
        health["insider_datasets"] = build_insider(start=q_start)
        hist = pd.read_parquet(PURCHASES)
        last_q_end = pd.to_datetime(hist["filing_date"]).max().date()
        # Clusters need the last 30 days of Form 4s; the routine test needs prior calendar years, which the
        # quarterly data sets cover. Daily XML therefore only for the last 40 days not yet in a data set.
        first_f4 = max(last_q_end + timedelta(days=1), session - timedelta(days=40))
        f4_days = [first_f4 + timedelta(days=k) for k in range((session - first_f4).days + 1)]
        f4, health["form4"] = live.form4_purchases(f4_days, set(resolver.ticker_map(frames)), sec, budget=args.form4_budget)
        raw = pd.concat([hist, f4], ignore_index=True) if len(f4) else hist
        cik_to_t = resolver.ticker_map(frames)
        insider = qualifying_purchases(raw, lambda c, s, fd: cik_to_t.get(int(c)) if c == c else None)
        health["insider_complete"] = health["form4"]["complete_days"] >= len(f4_days)
    except Exception as e:
        logger.warning("Insider data unavailable (%s): sleeve I issues no signals tonight.", e)
        health["insider_complete"] = False

    # 3. Context on U1 (and current S&P 500 members for LIVE-SP500 sleeves)
    first = spy.index[max(0, len(spy) - PANEL_SESSIONS)].date().isoformat()
    sectors = sector_map(frames)
    ctx = build_context("u1", frames, spy, etf_close, sectors, filings, rights, u1_tickers=set(u1),
                        window=(first, last_bar.isoformat()), with_c6=True,
                        insider=insider if health.get("insider_complete") else None)
    known, health["earnings_calendar_rows"] = earnings_lookup(client, None, ctx.cal)
    ctx.earnings_known = known(ctx.tickers)
    ctx_sp = None
    if any(c["status"] == "LIVE-SP500" for c in cfg.values()):
        m = load_membership()
        current = m[m["end_date"].isna()]
        ctx_sp = build_context("u2", frames, spy, etf_close, sectors, filings, rights, membership=current,
                               window=(first, last_bar.isoformat()), with_c6=True, insider=ctx.insider, tick=ctx.tickers)
        ctx_sp.earnings_known = ctx.earnings_known

    if args.plan_corrections:
        from scripts.check_swing_ledger import jsonl_events
        from scripts.correct_swing_records import plan, trade_fields
        resim = {}
        for r in all_rows:
            a = ctx.tickers.get(r["ticker"])
            if r["status"] != "void" and a is not None and a.pos(date.fromisoformat(r["signal_date"])) is not None:
                resim[r["id"]] = trade_fields(*simulate_row(r, a, ctx))
        doc = plan(all_rows, resim, ctx.cal, jsonl_events("origin/signals-ledger"), fetch_rows(client, "swing_ledger"),
                   os.environ.get("GITHUB_RUN_ID"))
        os.makedirs(os.path.dirname(os.path.abspath(args.plan_corrections)), exist_ok=True)
        with open(args.plan_corrections, "w", encoding="utf-8") as f:
            json.dump(native(doc), f, indent=1, default=str)
        logger.info("Correction plan (counts only): %s", json.dumps(doc["counts"]))
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                f.write("### Swing correction plan (counts only)\n\n```\n" + json.dumps(doc["counts"], indent=1) + "\n```\n")
        return 0

    if args.review_report:
        from scripts.forward_test_review import swing_report
        rep = swing_report(*review_inputs(all_rows, ctx))
        os.makedirs(os.path.dirname(os.path.abspath(args.review_report)), exist_ok=True)
        with open(args.review_report, "w", encoding="utf-8") as f:
            json.dump(native(rep), f, indent=1, default=str)
        logger.info("Forward-test review: swing section written to %s", args.review_report)
        return 0

    if args.replay_report:
        from scripts.swing_replay_compare import compare_sleeve
        if args.replay_end and last_bar.isoformat() != args.replay_end:
            logger.error("Replay: the bars end on %s, not %s; the live book would not be comparable.", last_bar, args.replay_end)
            return 1
        night_map = json.load(open(args.replay_nights, encoding="utf-8")) if args.replay_nights else {}
        rep = {"start": args.replay_start, "end": last_bar.isoformat(), "insider_complete": bool(health.get("insider_complete")),
               "night_sessions": len(night_map), "sleeves": {}}
        for sl in SLEEVES:
            if sl == "I" and not health.get("insider_complete"):
                rep["sleeves"][sl] = {"skipped": "insider data incomplete on this run: sleeve I not replayed"}
                continue
            c = ctx_sp if cfg[sl]["status"] == "LIVE-SP500" else ctx
            res = run_book(c, sl, date.fromisoformat(args.replay_start), last_bar)
            rep["sleeves"][sl] = compare_sleeve(c, sl, all_rows, res, args.replay_start, last_bar.isoformat(), night_map)
        os.makedirs(os.path.dirname(os.path.abspath(args.replay_report)), exist_ok=True)
        with open(args.replay_report, "w", encoding="utf-8") as f:
            json.dump(native(rep), f, indent=1, default=str)
        counts = {sl: {k: (len(v) if isinstance(v, list) else v) for k, v in x.items() if k != "replay_funnel"}
                  for sl, x in rep["sleeves"].items()}
        logger.info("Swing replay comparison (counts): %s", json.dumps(counts))
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                f.write("### Swing replay vs the live book (counts)\n\n```\n" + json.dumps(counts, indent=1) + "\n```\n")
        return 0

    # 4. Reconcile open signals
    sells, warns = [], []
    unreconciled: Dict[str, int] = defaultdict(int)
    now = datetime.now(timezone.utc).isoformat()
    for r in open_rows:
        t, sl = r["ticker"], r["sleeve"]
        a = ctx.tickers.get(t)
        if a is None:
            warns.append({"ticker": t, "warning": "no price data tonight: exits not checked"})
            unreconciled["no price data tonight"] += 1
            logger.warning("[RECONCILE] %s/%s (signal %s): no price data tonight, exits not checked.", sl, t, r["signal_date"])
            continue
        sd = date.fromisoformat(r["signal_date"])
        i = a.pos(sd)
        if i is None:
            unreconciled["signal session not in the bars"] += 1
            logger.warning("[RECONCILE] %s/%s (signal %s): the signal session is not in its bars, exits not checked.",
                           sl, t, r["signal_date"])
            continue
        tr, ratio = simulate_row(r, a, ctx)
        if ratio != 1.0:
            health["rebased"] = health.get("rebased", 0) + 1
            logger.info("[REBASE] %s/%s (signal %s): bars re-adjusted since the signal (x%.4f); stop and target rescaled.",
                        sl, t, r["signal_date"], ratio)
        upd: Dict[str, Any] = {"updated_at": now}
        if tr is not None:
            upd.update({"fill_date": tr.fill_date.isoformat(), "entry_fill_price": tr.fill_price,
                        "holding_sessions": tr.holding_sessions})
        if tr is not None and tr.exit_date is not None:
            # A SELL for an earlier session than tonight's (a failed or missed run) is late, never silent
            delay = sessions_after(tr.exit_date, last_bar, ctx.cal)
            late = {"late": True, "late_sessions": delay, "logged_at": now} if delay > 0 else {}
            upd.update({"status": "closed", "exit_date": tr.exit_date.isoformat(), "exit_price": tr.exit_price,
                        "exit_reason": tr.exit_reason, "net_return_pct": tr.net_return_pct,
                        "spy_return_pct": tr.spy_return_pct, "excess_pct": tr.excess_pct, "beta_adj_pct": tr.beta_adj_pct})
            if late:
                upd["details"] = dict(r.get("details") or {}, **late)
                logger.warning("[RECONCILE] %s/%s (signal %s): SELL for %s logged %d session(s) late.",
                               sl, t, r["signal_date"], tr.exit_date, delay)
            sells.append({"id": r["id"], "ticker": t, "sleeve": sl, "reason": tr.exit_reason, "fill": tr.exit_price,
                          "net_return_pct": tr.net_return_pct, "holding_sessions": tr.holding_sessions,
                          "is_live": r.get("mode") in LIVE_MODES, "exit_date": tr.exit_date,
                          "signal_date": r["signal_date"], "late": late})
            record_ledger_entry(tr.exit_date, "SELL", t, sl, tr.exit_price, signal_date=sd,
                                details={"exit_reason": tr.exit_reason, "mode": r.get("mode"), **late})
        elif tr is not None and (tr.details or {}).get("pending_exit"):
            upd["details"] = dict(r.get("details") or {}, pending_exit=tr.exit_reason, decided_on=tr.details["decided_on"])
            sells.append({"id": r["id"], "ticker": t, "sleeve": sl, "reason": f"{tr.exit_reason} (sell at the next open)", "fill": None,
                          "net_return_pct": None, "holding_sessions": tr.holding_sessions,
                          "is_live": r.get("mode") in LIVE_MODES})
        if client is not None:
            client.table("swing_signals").update(native(upd)).eq("id", r["id"]).execute()
    health["reconciled_open"] = len(open_rows) - sum(unreconciled.values())
    health["unreconciled"] = dict(unreconciled)
    health["closed_tonight"] = sum(1 for s in sells if s["fill"] is not None)

    # 5. New signals for tonight's session (same run_book as the backtest), unless the data is stale
    new_rows: List[Dict[str, Any]] = []
    job_last, own = processed_sessions(status_rows)
    ran: Dict[str, date] = {}
    run_id = os.environ.get("GITHUB_RUN_ID")
    gaps: Dict[str, List[date]] = {}
    settled: Dict[str, date] = {}
    opens = next_open_utc(session)
    after_open = after_open_gaps(own, session, datetime.now(timezone.utc), ctx.cal)
    if after_open is not None:
        for sl, ds in after_open.items():                   # exits were reconciled above, as on every run
            gaps[sl] = ds
            for s in ds:
                record_marker(s, "GAP", sl, run_id, reason=open_gap_reason(session, opens, run_id) if s == session
                              else gap_reason(s, job_last, last_bar, run_id))
            settled[sl] = session
        health["d10_gap"] = {session.isoformat(): sorted(settled)}
        logger.warning("[D10] Session %s's next open (%s UTC) has passed: GAP lines for %s, no BUYs.",
                       session, opens.strftime("%Y-%m-%d %H:%M"), ", ".join(sorted(settled)) or "no sleeve")
    elif not stale:
        closed_now = {s["id"] for s in sells if s["fill"] is not None}
        still_open = {(r["sleeve"], r["ticker"]) for r in open_rows if r["id"] not in closed_now}
        closes = recent_closed + [{"sleeve": s["sleeve"], "ticker": s["ticker"], "exit_date": s["exit_date"].isoformat()}
                                  for s in sells if s["fill"] is not None]          # tonight's exits start a cooldown too
        busy = blocked_until(still_open, closes, ctx.cal)
        by_sleeve = {}
        for sl in SLEEVES:
            mode = cfg[sl]["status"]
            # Sessions this sleeve never decided (missed runs, stale data, a skipped sleeve): GAP lines, never BUYs
            gaps[sl] = missed_sessions(own[sl], last_bar, ctx.cal)
            for s in gaps[sl]:
                record_marker(s, "GAP", sl, run_id, reason=gap_reason(s, job_last, last_bar, run_id))
            if sl == "I" and not health.get("insider_complete"):
                logger.warning("Sleeve I: insider data incomplete, no signals tonight.")
                continue
            win = scan_window(own[sl], job_last, last_bar)
            if win is None:
                logger.info("Sleeve %s already scanned session %s: no new signals.", sl, last_bar)
                health[f"sleeve_{sl}"] = {"mode": mode, "already_processed": last_bar.isoformat()}
                continue
            first, rerun = win
            c = ctx_sp if mode == "LIVE-SP500" else ctx
            res = run_book(c, sl, first, last_bar, open_until=busy[sl])
            ran[sl] = last_bar
            by_sleeve[sl] = (mode, res["signals"], res["funnel"], rerun)
            health[f"sleeve_{sl}"] = {"mode": mode, "signals": len(res["signals"]), "funnel": res["funnel"],
                                      **({"rerun": True} if rerun else {})}
        live_tickers = {r["ticker"] for r in open_rows if r.get("mode") in LIVE_MODES}
        for sl in SLEEVE_PRIORITY:                            # combined live book: E > I > N > P > T
            if sl not in by_sleeve:
                continue
            mode, sigs, _, rerun = by_sleeve[sl]
            for s in sigs:
                if (sl, s.ticker, s.signal_date.isoformat()) in issued_keys:     # never issue a signal twice
                    continue
                # issued after a run had already processed its session (a skipped sleeve or a holiday re-run): late
                late = {"late": True, "logged_at": now} if rerun else {}
                if mode in LIVE_MODES:
                    if s.ticker in live_tickers:
                        continue
                    live_tickers.add(s.ticker)
                a = ctx.tickers[s.ticker]
                fut = [x for x in a.reactions if x > s.signal_date]
                new_rows.append({
                    "ticker": s.ticker, "sleeve": sl, "status": "open", "mode": mode,
                    "signal_date": s.signal_date.isoformat(), "entry_signal_close": round(float(s.entry_signal_close), 4),
                    "stop_loss": float(s.stop_loss), "target": float(s.target) if s.target is not None else None,
                    "atr14": round(float(s.atr14), 4), "c6_pct": s.c6_pct, "ear_pct": s.ear_pct, "avol_pct": s.avol_pct,
                    "cluster_value": s.cluster_value, "gap_pct": s.gap_pct, "rsi2": s.rsi2, "beta": s.beta,
                    "earnings_unknown": bool(s.earnings_unknown), "earnings_date": fut[0].isoformat() if fut else None,
                    "details": native(dict({k: v for k, v in (s.details or {}).items()
                                          if isinstance(v, (int, float, str, bool, date, np.generic)) or v is None},
                                         **({"late_buy": True, "buy_logged_at": now} if late else {}))),
                    "created_at": now, "updated_at": now,
                })
                issued_keys.add((sl, s.ticker, s.signal_date.isoformat()))
                record_ledger_entry(s.signal_date, "BUY", s.ticker, sl, s.entry_signal_close, signal_date=s.signal_date,
                                    details={"mode": mode, "stop_loss": s.stop_loss, "target": s.target, **late})
        for sl, (mode, sigs, _, _) in by_sleeve.items():      # the BUY decision itself, with or without BUYs
            record_marker(last_bar, "SCAN", sl, run_id, decided_at=now, signals=len(sigs),
                          issued=sum(1 for r in new_rows if r["sleeve"] == sl))
        for row in new_rows:
            if client is not None:
                client.table("swing_signals").upsert(native(row), on_conflict="sleeve,ticker,signal_date").execute()
                k = ledger_key(row["signal_date"], "BUY", row["sleeve"], row["ticker"], row["signal_date"])
                if k not in ledger_keys:
                    late = {"late": True} if row["details"].get("late_buy") else {}
                    client.table("swing_ledger").insert(native({"session_date": row["signal_date"], "action": "BUY", "ticker": row["ticker"],
                                                         "sleeve": row["sleeve"], "price": row["entry_signal_close"],
                                                         "details": {"mode": row["mode"], "signal_date": row["signal_date"],
                                                                     "logged_at": now, **late}})).execute()
                    ledger_keys.add(k)
    for s in sells:
        if client is not None and s["fill"] is not None:
            # one date convention everywhere: the exit session, plus logged_at (the run's session kept apart)
            k = ledger_key(s["exit_date"], "SELL", s["sleeve"], s["ticker"], s["signal_date"])
            if k not in ledger_keys:
                client.table("swing_ledger").insert(native({"session_date": s["exit_date"].isoformat(), "action": "SELL",
                                                     "ticker": s["ticker"], "sleeve": s["sleeve"], "price": s["fill"],
                                                     "details": {"exit_reason": s["reason"], "signal_date": s["signal_date"],
                                                                 "logged_at": now, "run_session": session.isoformat(),
                                                                 **s["late"]}})).execute()
                ledger_keys.add(k)

    # 6. Sleeve status (real research numbers or "not yet tested")
    if client is not None:
        for sl in SLEEVES:
            c = cfg[sl]
            client.table("swing_sleeve_status").upsert(native({
                "sleeve": sl, "name": SLEEVE_NAMES[sl], "status": c["status"], "universe": c.get("universe", "shadow"),
                "u2_beta_adj": (c.get("u2") or {}).get("mean_beta_adj_pct"), "u1_beta_adj": (c.get("u1") or {}).get("mean_beta_adj_pct"),
                "reasons": c.get("reasons") or [],
                "details": {"u2": c.get("u2"), "u1": c.get("u1"), "last_session": last_bar.isoformat(), "stale": stale,
                            # the processed marker: the last session this sleeve's BUY scan ran on (read by the next run
                            # and by workflow_health.py)
                            # (or, after D10, the session it recorded as a gap)
                            "processed_session": (ran.get(sl) or settled.get(sl) or own.get(sl)).isoformat()
                            if (ran.get(sl) or settled.get(sl) or own.get(sl)) else None,
                            **({"processed_at": now} if sl in ran else
                               {k: v for k, v in ((status_rows.get(sl) or {}).get("details") or {}).items() if k == "processed_at"})},
                "research_run_id": prov.get("github_run_id"), "last_evaluated_at": now,
            }), on_conflict="sleeve").execute()
        if not stale:
            client.table("swing_ledger").select("id").limit(1).execute()

    # 7. Alerts: LIVE sleeves only; shadow signals are computed and shown, never alerted
    from src.alerts import send_alerts
    live_buys = [{"ticker": r["ticker"], "sleeve": r["sleeve"], "is_live": True, "entry_signal_close": r["entry_signal_close"],
                  "stop_loss": r["stop_loss"], "target": r["target"], "why_summary": None}
                 for r in new_rows if r["mode"] in LIVE_MODES]
    live_sells = [s for s in sells if s["is_live"]]
    if not args.dry_run:
        health["alerts"] = send_alerts(sells=live_sells, buys=live_buys, warns=warns, no_alerts=args.no_alerts)

    if not args.dry_run and not stale:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        json.dump({"last_session": session.isoformat()}, open(STATE, "w"))
    health["new_signals"] = {"live": len(live_buys), "shadow": len(new_rows) - len(live_buys)}
    by_gap: Dict[date, List[str]] = defaultdict(list)
    for sl, ds in gaps.items():
        for d in ds:
            by_gap[d].append(sl)
    health["gaps"] = {d.isoformat(): sls for d, sls in sorted(by_gap.items())}
    health["late_sells"] = sum(1 for s in sells if s.get("late"))
    health["late_buys"] = sum(1 for r in new_rows if (r.get("details") or {}).get("late_buy"))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("\n".join([
                f"### Swing signals, session {last_bar}{' (stale data: no BUYs)' if stale else ''}", "",
                f"- Open signals reconciled: {health['reconciled_open']}; not reconciled: {sum(unreconciled.values())}"
                + (f" ({', '.join(f'{k}: {v}' for k, v in unreconciled.items())})" if unreconciled else ""),
                f"- Stops and targets rebased onto re-adjusted bars: {health.get('rebased', 0)}",
                f"- SELLs logged late: {health['late_sells']}; BUYs logged late: {health['late_buys']}",
                f"- Sleeves that had already scanned {last_bar}: "
                + (", ".join(sl for sl in SLEEVES if (health.get(f'sleeve_{sl}') or {}).get('already_processed')) or "none"),
                "- Earlier sessions without a BUY decision (GAP lines, no late BUYs): "
                + ("; ".join(f"{d} ({', '.join(sls)})" for d, sls in health["gaps"].items()) or "none"),
                *([f"- After session {session}'s next open ({opens:%Y-%m-%d %H:%M} UTC, D10): no BUYs; GAP lines for "
                   + (", ".join(settled) or "no sleeve (all had decided)")] if "d10_gap" in health else []),
                f"- New signals: {len(new_rows)}", ""]) + "\n")
    print("::notice title=Swing provider health::" + json.dumps(health, default=str)[:3500])
    logger.info("Swing signals done: %s", json.dumps(health, default=str)[:2000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
