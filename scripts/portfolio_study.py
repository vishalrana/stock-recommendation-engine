"""
Portfolio study: ranked and insider portfolios on US stocks, 2008-2022
=====================================================================
Pre-registered 2026-11-29 in docs/portfolio-study.md (PR #86, merge 4dc5573) and applied here
mechanically. Research only: nothing here is read by the Ideas engine, the swing sleeves or the
forward test.

Designs (docs/portfolio-study.md)
  P1   U2 ranked by C6 at each month-end (scripts/research_signal_ic.compute_features and
       composite_c6, unchanged); the top 25 at equal weight; a holding is kept while its rank is 50
       or better and sold names are replaced by the best-ranked names not held.
  P1v  P1's holdings at an exposure of min(1, 15% / P1's annualized realized volatility over the
       prior 126 sessions); the rest in cash at 0%.
  P2   at equal weight, every U2 stock with an opportunistic open-market purchase (original Form 4,
       code P, by an officer or director) accepted during the month by 20:00 ET on its last
       session; held one month; cash if there are none. Routine and opportunistic follow Cohen,
       Malloy and Pomorski (2012), per insider (reporting-owner CIK) over the insider's open-market
       trades (codes P and S, any issuer, by transaction date) in the three prior calendar years:
       routine = a trade in the same calendar month in each of the three years; opportunistic =
       trades in each of the three years and not routine; otherwise excluded.

Data
  Prices      scripts/build_long_history.py from 2004 (total-return OHLC, traded close, volume).
  U2          S&P 500 members at the month-end (data/reference/sp500_ticker_start_end.csv, the swing
              program's point-in-time membership) with a bar that day, >= 252 sessions of history
              and a traded close >= $5. U1 (confirmation only): today's production universe, the
              1,000 highest ADV20 (traded dollar volume) among names passing the same filters.
  Form 4      SEC Insider Transactions Data Sets 2006Q1-2022Q3 (the insider sleeve's source). They
              start at 2006Q1, so the insiders the 2008 classification needs (2008 buyers with trades
              in both 2006 and 2007) get their Form 4s filed in 2005 from EDGAR itself, the filings
              the data sets are built from: each insider's filing list (data.sec.gov submissions) and
              each filing's full text (header acceptance time and ownershipDocument XML).
              Cross-check, fixed before any run: the same EDGAR route applied to the U2 insiders'
              Form 4s filed in 2006-2007 must reproduce the data sets' (insider, year, month) cells
              with a P or S trade with a Jaccard index of at least 0.98, or the study stops.
  Acceptance  A Form 4 is dated on its acceptance day (EDGAR takes Section 16 filings until 22:00 ET),
              so only filings dated on a month's last session need the time. It is read from the
              EDGAR header (Eastern) for every such filing of that month's candidate insiders; a
              filing without a time counts from the next month-end.
  Earnings    SEC 8-K item 2.02 reaction sessions (src/providers/context/sec_filings.earnings_events),
              for P1's earnings-month share (report only).

Timing and returns
  Signals at the close of each month's last session t (bars through t; filings accepted by 20:00 ET
  on t). Trades at the open of the next session e. A period runs from the open of e to the open of
  the next e, on total-return prices; a name without a bar is valued at its last close. Equal weights
  are restored at each rebalance; costs are 10 bps per side of traded weight (sum of |target weight
  - drifted weight|), deducted at the rebalance. A name without a bar at e cannot be bought (the next
  name in rank order is used). P1v's volatility is read from P1's daily open-to-open returns; for the
  first months it uses a warm-up P1 run from the 2007-06-29 signal (used for nothing else).

Statistics
  CAPM alpha (12 x the monthly intercept) and beta of monthly net returns against SPY over the same
  periods, cash at 0%. 95% CI and one-sided p = (#{alpha* <= 0} + 1) / (2,000 + 1) from 2,000
  moving-block bootstrap resamples (12-month blocks, seed 7); Newey-West t of the intercept (Bartlett,
  4(n/100)^(2/9) lags); Holm across P1, P1v and P2. Blocks by return month (the month of e): B1
  2008-2012, B2 2013-2017, B3 2018-2022. Placebo: 200 draws a month of as many random U2 names as the
  design holds (P1v at its exposure), before costs; the paired monthly difference against the
  placebo median, with the same bootstrap CI.

Usage (the GitHub workflow .github/workflows/portfolio_study.yml runs these as jobs)
  python scripts/portfolio_study.py universe [--limit N]   ticker lists -> outputs/portfolio_universe.json
  python scripts/portfolio_study.py prices                 long histories (data/backtest_history_long)
  python scripts/portfolio_study.py insider                Form 4 data -> data/portfolio_study/
  python scripts/portfolio_study.py run [--markdown PATH]  -> outputs/portfolio_study.json, portfolio_monthly.csv
"""

import argparse
import hashlib
import io
import json
import logging
import math
import os
import re
import sys
import threading
import time
import zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np
import pandas as pd

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)
os.environ.setdefault("SKIP_NLP", "true")

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger("portfolio_study")

PREREG_PATH = os.path.join(PROJECT_ROOT, "docs", "portfolio-study.md")
PREREG_SHA256 = "2fd608556853455d64a7b3da49136986acfdfa32ed4d8ab923978e1eb9e2fdd3"   # PR #86 (LF line endings)
PREREG_COMMIT = "4dc55731fa7be848f7f11b6272ce884b516dda89"
OUT_DIR = os.path.join(PROJECT_ROOT, "outputs")
DATA_DIR = os.path.join(PROJECT_ROOT, "data", "portfolio_study")
UNIVERSE_JSON = os.path.join(OUT_DIR, "portfolio_universe.json")
RESULTS_JSON = os.path.join(OUT_DIR, "portfolio_study.json")
MONTHLY_CSV = os.path.join(OUT_DIR, "portfolio_monthly.csv")

SIGNAL_FIRST, SIGNAL_LAST, FINAL_MONTH_END = "2008-01-31", "2022-08-31", "2022-09-30"
WARMUP_FIRST = "2007-06-29"
PANEL_START, PANEL_END = "2005-01-03", "2022-10-31"     # C6's longest window (RESMOM) needs ~525 sessions
PRICE_START = "2004-01-01"
MEMBERS_FROM, MEMBERS_TO = "2007-01-01", "2022-12-31"
BLOCKS = (("B1", "2008-01", "2012-12"), ("B2", "2013-01", "2017-12"), ("B3", "2018-01", "2022-12"))
TOP_N, KEEP_RANK, U1_TOP, MIN_HISTORY, MIN_PRICE = 25, 50, 1000, 252, 5.0
VOL_TARGET, VOL_WINDOW = 0.15, 126
COST, COST_HIGH = 0.0010, 0.0020
N_PLACEBO, N_BOOT, BLOCK_LEN, SEED = 200, 2000, 12, 7
MIN_MONTHS = 60
MTUM_FROM = "2013-05"
CUTOFF_SECONDS = 20 * 3600                              # 20:00 ET (sec_filings.DECISION_CUTOFF_HOUR)
DERA_FIRST, DERA_LAST = (2006, 1), (2022, 3)
EDGAR_YEAR = 2005
CROSSCHECK_YEARS = (2006, 2007)
CROSSCHECK_MIN_JACCARD = 0.98
DESIGNS = ("P1", "P1v", "P2")

SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
SUBMISSIONS_PAGE_URL = "https://data.sec.gov/submissions/{name}"
ARCHIVE_TXT_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{nodash}/{acc}.txt"


# ----------------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------------
def write_json(path: str, obj: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, default=str)


def read_json(path: str) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def prereg_sha256(path: str = PREREG_PATH) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()


def month_end_sessions(first: str, last: str) -> List[date]:
    """The last NYSE session of each month from `first` to `last` (YYYY-MM), from the standing-rule calendar."""
    from src.utils.market_date import is_nyse_session
    out = []
    for p in pd.period_range(first, last, freq="M"):
        d = p.end_time.date()
        while not is_nyse_session(d):
            d -= timedelta(days=1)
        out.append(d)
    return out


_SEC_LOCK = threading.Lock()
_SEC_LAST = [0.0]


def sec_get(sec, url: str, timeout: int = 60, attempts: int = 5) -> Tuple[Any, Optional[bytes]]:
    """Throttled GET (< 7 requests a second over all threads, the provider's rate) with back-off.
    Returns (status, body); body is None unless the status is 200."""
    status: Any = None
    for attempt in range(attempts):
        with _SEC_LOCK:
            wait = sec.MIN_INTERVAL_S - (time.time() - _SEC_LAST[0])
            if wait > 0:
                time.sleep(wait)
            _SEC_LAST[0] = time.time()
        try:
            r = sec._session.get(url, headers={"User-Agent": sec.user_agent, "Accept-Encoding": "gzip, deflate"},
                                 timeout=timeout)
            if r.status_code == 200:
                return 200, r.content
            if r.status_code == 404:
                return 404, None
            status = r.status_code
        except Exception as e:  # network errors are retried
            status = type(e).__name__
        time.sleep(2.0 * (2 ** attempt))
    return status, None


# ----------------------------------------------------------------------------
# 1. Universe (ticker lists shared by every job)
# ----------------------------------------------------------------------------
def cmd_universe(limit: Optional[int]) -> Dict[str, Any]:
    from scripts.build_long_history import SECTOR_ETFS
    from scripts.validate_backtest_pipeline import production_universe
    from src.research.survivorship import load_membership, yahoo_symbol
    u1 = sorted({yahoo_symbol(t) for t in production_universe()[0]})
    m = load_membership()
    lo, hi = pd.Timestamp(MEMBERS_FROM), pd.Timestamp(MEMBERS_TO)
    sp = sorted({r.ticker for r in m.itertuples(index=False)
                 if r.start_date <= hi and (pd.isna(r.end_date) or r.end_date >= lo)})
    if limit:
        u1, sp = u1[:limit], sp[:limit]
    from src.swing.data import sector_map           # reads the security master production_universe() just cached
    etfs = sorted(set(SECTOR_ETFS) | {"SPY", "MTUM"})
    stocks = sorted(set(u1) | set(sp))
    sectors = sector_map(stocks)
    mapped = sum(1 for t in u1 if sectors.get(t))
    if mapped < 0.5 * len(u1):        # C6's REV21 and RESMOM use the sector ETF (SPY when unmapped)
        raise RuntimeError(f"Security master sectors missing: {mapped} of {len(u1)} U1 stocks mapped to a sector ETF")
    out = {"limit": limit, "smoke": bool(limit), "u1": u1, "sp500": sp, "etfs": etfs, "stocks": stocks,
           "tickers": sorted(set(stocks) | set(etfs)), "sectors": sectors}
    write_json(UNIVERSE_JSON, out)
    logger.info("Universe: %d U1 stocks, %d S&P 500 members (%s to %s), %d ETFs, smoke=%s",
                len(u1), len(sp), MEMBERS_FROM, MEMBERS_TO, len(etfs), bool(limit))
    return out


# ----------------------------------------------------------------------------
# 2. Prices
# ----------------------------------------------------------------------------
def cmd_prices() -> int:
    from scripts.build_long_history import build_long_history, verify_adjustment_identities
    u = read_json(UNIVERSE_JSON)
    check: Dict[str, Any] = {}
    ok, failed = build_long_history(tickers=u["tickers"], start_date=PRICE_START, history_check=check)
    out = {"tickers": len(u["tickers"]), "ok": ok, "failed": failed, "history_check": check,
           "identities_pass": verify_adjustment_identities()}
    write_json(os.path.join(OUT_DIR, "portfolio_prices_summary.json"), out)
    logger.info("Prices: %s", out)
    return 0 if out["identities_pass"] else 1


# ----------------------------------------------------------------------------
# 3. Insider data: data sets, EDGAR 2005, cross-check, acceptance times
# ----------------------------------------------------------------------------
def parse_dera(blob: bytes) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Original Form 4 non-derivative rows with code P or S, one per (filing, owner, transaction), and
    the issuer symbol rows of every filing (for the historical symbol -> CIK map)."""
    from scripts.build_insider_history import clean_symbol
    z = zipfile.ZipFile(io.BytesIO(blob))
    read = lambda n, cols: pd.read_csv(z.open(n), sep="\t", dtype=str, usecols=lambda c: c in cols,  # noqa: E731
                                       on_bad_lines="skip", low_memory=False, quoting=3)
    sub = read("SUBMISSION.tsv", {"ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE", "ISSUERCIK", "ISSUERTRADINGSYMBOL"})
    sub["FILING_DATE"] = pd.to_datetime(sub["FILING_DATE"], format="%d-%b-%Y", errors="coerce")
    sub["ISSUERCIK"] = pd.to_numeric(sub["ISSUERCIK"], errors="coerce")
    sub = sub.dropna(subset=["FILING_DATE", "ISSUERCIK"])
    sym = sub[["ISSUERTRADINGSYMBOL", "ISSUERCIK", "FILING_DATE"]].dropna()
    f4 = sub[sub["DOCUMENT_TYPE"].str.strip() == "4"]
    nd = read("NONDERIV_TRANS.tsv", {"ACCESSION_NUMBER", "TRANS_DATE", "TRANS_CODE"})
    nd["code"] = nd["TRANS_CODE"].str.strip()
    nd = nd[nd["code"].isin(["P", "S"])].copy()
    nd["trans_date"] = pd.to_datetime(nd["TRANS_DATE"], format="%d-%b-%Y", errors="coerce")
    own = read("REPORTINGOWNER.tsv", {"ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNER_RELATIONSHIP"})
    rel = own["RPTOWNER_RELATIONSHIP"].fillna("")
    own["officer_director"] = rel.str.contains("Director") | rel.str.contains("Officer")
    own["owner_cik"] = pd.to_numeric(own["RPTOWNERCIK"], errors="coerce")
    m = (nd[["ACCESSION_NUMBER", "code", "trans_date"]]
         .merge(f4[["ACCESSION_NUMBER", "FILING_DATE", "ISSUERCIK", "ISSUERTRADINGSYMBOL"]], on="ACCESSION_NUMBER")
         .merge(own[["ACCESSION_NUMBER", "owner_cik", "officer_director"]], on="ACCESSION_NUMBER"))
    m = m.dropna(subset=["owner_cik", "trans_date"])
    out = pd.DataFrame({
        "accession": m["ACCESSION_NUMBER"].str.strip().astype(str),
        "filing_date": m["FILING_DATE"].dt.normalize(),
        "issuer_cik": m["ISSUERCIK"].astype(np.int64),
        "symbol": m["ISSUERTRADINGSYMBOL"].map(clean_symbol).astype(str),
        "owner_cik": m["owner_cik"].astype(np.int64),
        "officer_director": m["officer_director"].astype(bool),
        "trans_date": m["trans_date"].dt.normalize(),
        "code": m["code"].astype(str),
    })
    return out.reset_index(drop=True), sym


def load_dera(sec, cache: str, limit_quarters: Optional[int] = None) -> Tuple[pd.DataFrame, pd.DataFrame, Dict[str, Any]]:
    """Every quarter's rows (parsed once, cached as parquet), the symbol map and per-year filing counts."""
    from scripts.build_insider_history import URL, quarters
    os.makedirs(cache, exist_ok=True)
    qs = quarters(date(*DERA_FIRST, 1), date(DERA_LAST[0], 3 * DERA_LAST[1], 1))
    parts, syms, missing = [], [], []
    for y, q in qs:
        path, spath = os.path.join(cache, f"{y}q{q}.parquet"), os.path.join(cache, f"{y}q{q}_sym.parquet")
        if not (os.path.exists(path) and os.path.exists(spath)):
            status, body = sec_get(sec, URL.format(y=y, q=q), timeout=300)
            if body is None:
                missing.append(f"{y}q{q}:{status}")
                continue
            p, s = parse_dera(body)
            p.to_parquet(path)
            s.to_parquet(spath)
            logger.info("%dQ%d: %d P/S rows", y, q, len(p))
        parts.append(pd.read_parquet(path))
        syms.append(pd.read_parquet(spath))
    if missing:
        raise RuntimeError(f"Insider data sets missing: {missing}")
    rows = pd.concat(parts, ignore_index=True)
    sym = pd.concat(syms, ignore_index=True)
    from scripts.build_insider_history import clean_symbol
    sym["symbol"] = sym["ISSUERTRADINGSYMBOL"].map(clean_symbol)
    sym = sym[sym["symbol"] != ""]
    sym = (sym.groupby(["symbol", "ISSUERCIK"])["FILING_DATE"].agg(["min", "max", "count"]).reset_index()
              .rename(columns={"ISSUERCIK": "cik", "min": "first", "max": "last"}))
    sym["cik"] = sym["cik"].astype(np.int64)
    filings = rows.drop_duplicates("accession")
    per_year = filings.groupby(filings["filing_date"].dt.year).size()
    stats = {"quarters": len(qs), "rows": int(len(rows)),
             "form4_filings_with_p_or_s_by_year": {str(k): int(v) for k, v in per_year.items()}}
    return rows, sym, stats


def issuer_tickers(rows: pd.DataFrame, stocks: Iterable[str], resolver) -> pd.Series:
    """Price ticker of each row's issuer, as the insider sleeve maps it (src/swing/data.load_insider):
    the ticker whose SEC CIK is the issuer's CIK, else the filed symbol when that ticker has no CIK on
    record; recycled symbols are not guessed. NaN when unmapped."""
    stocks = set(stocks)
    cik_to_t = resolver.ticker_map(stocks)
    known = set(cik_to_t.values())
    pairs = rows[["issuer_cik", "symbol"]].drop_duplicates()
    out = {}
    for c, s in zip(pairs["issuer_cik"], pairs["symbol"]):
        t = cik_to_t.get(int(c))
        if t is None and s and s in stocks and s not in known:
            t = s
        out[(int(c), s)] = t
    return pd.Series([out[(int(c), s)] for c, s in zip(rows["issuer_cik"], rows["symbol"])], index=rows.index, dtype=object)


def parse_form4_text(txt: str) -> Dict[str, Any]:
    """EDGAR full submission text of a Form 4: the header's acceptance time (Eastern) and filing date,
    and the ownershipDocument's type, owners ((cik, officer or director)) and non-derivative P/S trades."""
    m = re.search(r"<ACCEPTANCE-DATETIME>\s*(\d{14})", txt)
    accepted = datetime.strptime(m.group(1), "%Y%m%d%H%M%S") if m else None
    fd = re.search(r"FILED AS OF DATE:\s*(\d{8})", txt)
    filed = datetime.strptime(fd.group(1), "%Y%m%d").date() if fd else None
    out: Dict[str, Any] = {"accepted": accepted, "filed": filed, "doc_type": None, "owners": [], "trades": [], "xml": False}
    x = re.search(r"<XML>\s*(.*?)\s*</XML>", txt, re.S)
    if not x:
        return out
    body = re.sub(r"^\s*<\?xml[^>]*\?>", "", x.group(1).strip())
    root = ET.fromstring(body)
    out["xml"] = True
    out["doc_type"] = (root.findtext("documentType") or "").strip()
    for ro in root.findall("reportingOwner"):
        cik = (ro.findtext("reportingOwnerId/rptOwnerCik") or "").strip()
        flag = lambda k: (ro.findtext(f"reportingOwnerRelationship/{k}") or "").strip().lower() in ("1", "true")  # noqa: E731
        if cik.isdigit():
            out["owners"].append((int(cik), flag("isDirector") or flag("isOfficer")))
    for t in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
        code = (t.findtext("transactionCoding/transactionCode") or "").strip()
        d = (t.findtext("transactionDate/value") or "").strip()[:10]
        if code in ("P", "S") and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            out["trades"].append((d, code))
    return out


def owner_form4s(sec, cik: int, years: Set[int]) -> Optional[List[Tuple[str, str]]]:
    """(accession, filing date) of the owner's Form 4s (not amendments) filed in `years`; None when the
    owner's filing list cannot be read."""
    status, body = sec_get(sec, SUBMISSIONS_URL.format(cik=cik))
    if body is None:
        return None
    d = json.loads(body)
    blocks = [d.get("filings", {}).get("recent", {})]
    for f in d.get("filings", {}).get("files", []) or []:
        lo, hi = str(f.get("filingFrom", "")), str(f.get("filingTo", ""))
        if lo[:4] <= str(max(years)) and hi[:4] >= str(min(years)):
            st, b = sec_get(sec, SUBMISSIONS_PAGE_URL.format(name=f["name"]))
            if b is None:
                return None
            blocks.append(json.loads(b))
    out = set()
    for blk in blocks:
        for acc, fd, form in zip(blk.get("accessionNumber", []), blk.get("filingDate", []), blk.get("form", [])):
            if form == "4" and fd[:4].isdigit() and int(fd[:4]) in years:
                out.add((acc, fd))
    return sorted(out)


def fetch_filing(sec, cik: int, acc: str) -> Tuple[Any, Optional[Dict[str, Any]]]:
    status, body = sec_get(sec, ARCHIVE_TXT_URL.format(cik=cik, nodash=acc.replace("-", ""), acc=acc))
    if body is None:
        return status, None
    try:
        return 200, parse_form4_text(body.decode("latin-1"))
    except Exception as e:  # a malformed filing is recorded as a failure, not guessed
        return f"parse:{type(e).__name__}:{str(e)[:60]}", None


def edgar_rows(owner: int, acc: str, filed: str, doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The owner's P/S trades in one EDGAR filing, in the data-set row layout."""
    if doc.get("doc_type") != "4" or owner not in {o for o, _ in doc["owners"]}:
        return []
    od = dict(doc["owners"])[owner]
    return [{"accession": acc, "filing_date": pd.Timestamp(filed), "owner_cik": owner, "officer_director": od,
             "trans_date": pd.Timestamp(d), "code": c, "accepted": doc["accepted"]} for d, c in doc["trades"]]


def with_retry_pass(items: Sequence[Any], fn, failed, label: str, pause: float = 60.0) -> Dict[Any, Any]:
    """fn over items (4 threads, throttled by sec_get); items whose result `failed(result)` are tried once
    more after a pause (EDGAR answers some requests with 504 for a minute or more)."""
    with ThreadPoolExecutor(max_workers=4) as pool:
        out = dict(zip(items, pool.map(fn, items)))
    again = [i for i, r in out.items() if failed(r)]
    if again:
        logger.info("%s: %d failed, trying them once more after %.0fs", label, len(again), pause)
        time.sleep(pause)
        for i in again:
            out[i] = fn(i)
    return out


def jaccard(a: Set, b: Set) -> Optional[float]:
    return (len(a & b) / len(a | b)) if (a or b) else None


def trade_cells(df: pd.DataFrame) -> Set[Tuple[int, int, int]]:
    return set(zip(df["owner_cik"].astype(int), df["trans_date"].dt.year.astype(int), df["trans_date"].dt.month.astype(int)))


def cmd_insider() -> int:
    from src.providers.context.sec_fundamentals import get_sec_provider
    from src.research.survivorship import load_membership
    from src.swing.data import CikResolver
    sec = get_sec_provider()
    if not sec.available:
        raise SystemExit("SEC_USER_AGENT is required for the SEC data.")
    u = read_json(UNIVERSE_JSON)
    os.makedirs(DATA_DIR, exist_ok=True)
    rows, sym, dera_stats = load_dera(sec, os.path.join(DATA_DIR, "dera"))
    sym_path = os.path.join(DATA_DIR, "symbol_cik.parquet")
    sym.to_parquet(sym_path)
    resolver = CikResolver(symbol_map_path=sym_path)

    # Candidate purchases: code P by an officer or director in a mapped universe stock (U1 or S&P 500)
    buys = rows[(rows["code"] == "P") & rows["officer_director"]].copy()
    buys["ticker"] = issuer_tickers(buys, u["stocks"], resolver)
    buys = buys.dropna(subset=["ticker"])
    owners = set(buys["owner_cik"].astype(int))
    history = rows[rows["owner_cik"].isin(owners)].copy()
    logger.info("Candidate purchases: %d rows, %d owners; their P/S history: %d rows", len(buys), len(owners), len(history))

    # Insiders the 2008 classification needs: 2008 buyers with trades in both 2006 and 2007
    years = history.groupby("owner_cik")["trans_date"].agg(lambda s: set(s.dt.year))
    b08 = buys[buys["filing_date"].dt.year == 2008]
    need = sorted(o for o in set(b08["owner_cik"].astype(int)) if {2006, 2007} <= years.get(o, set()))
    need_set = set(need)
    spans = defaultdict(list)
    for r in load_membership().itertuples(index=False):
        spans[r.ticker].append((r.start_date, r.end_date))

    def member(t: str, d: pd.Timestamp) -> bool:
        return any(s <= d and (pd.isna(e) or d <= e) for s, e in spans.get(t, ()))

    u2_owners = {int(o) for o, t, d in zip(b08["owner_cik"], b08["ticker"], b08["filing_date"])
                 if int(o) in need_set and member(t, d)}
    logger.info("EDGAR %d: %d insiders (%d bought an S&P 500 member in 2008, the cross-check set)", EDGAR_YEAR, len(need), len(u2_owners))

    # Filing lists, then filings (2005 for all; 2006-2007 for the cross-check set)
    lists = with_retry_pass(need, lambda o: owner_form4s(sec, o, {EDGAR_YEAR} | (set(CROSSCHECK_YEARS) if o in u2_owners else set())),
                            lambda r: r is None, "EDGAR filing lists")
    jobs = [(o, acc, fd) for o, lst in lists.items() if lst for acc, fd in lst]
    logger.info("EDGAR filings to read: %d (owner lists unreadable: %d)", len(jobs), sum(1 for v in lists.values() if v is None))
    fetched = with_retry_pass(jobs, lambda j: fetch_filing(sec, j[0], j[1]), lambda r: r[1] is None, "EDGAR filings")
    erows, failures, date_mismatch = [], [], 0
    for (o, acc, fd), (status, doc) in fetched.items():
        if doc is None:
            failures.append({"owner": o, "accession": acc, "filed": fd, "status": str(status)})
            continue
        if doc["accepted"] is not None and doc["accepted"].date().isoformat() != fd:
            date_mismatch += 1
        erows.extend(edgar_rows(o, acc, fd, doc))
    edgar = pd.DataFrame(erows, columns=["accession", "filing_date", "owner_cik", "officer_director", "trans_date", "code", "accepted"])
    for c in ("filing_date", "trans_date", "accepted"):
        edgar[c] = pd.to_datetime(edgar[c])
    edgar["owner_cik"] = edgar["owner_cik"].astype(np.int64)
    status_by_owner = {}
    failed_owners = {f["owner"] for f in failures if f["filed"].startswith(str(EDGAR_YEAR))}
    for o in need:
        status_by_owner[o] = ("unreadable_list" if lists.get(o) is None else "incomplete" if o in failed_owners else "ok")

    # Cross-check on 2006-2007 (U2 insiders): EDGAR route vs the data sets
    cc_owners = u2_owners
    e_cc = edgar[edgar["owner_cik"].isin(cc_owners) & edgar["filing_date"].dt.year.isin(CROSSCHECK_YEARS)]
    d_cc = rows[rows["owner_cik"].isin(cc_owners) & rows["filing_date"].dt.year.isin(CROSSCHECK_YEARS)]
    a, b = trade_cells(e_cc), trade_cells(d_cc)
    jac = jaccard(a, b)
    cross = {"owners": len(cc_owners), "years": list(CROSSCHECK_YEARS), "edgar_cells": len(a), "dataset_cells": len(b),
             "both": len(a & b), "edgar_only": len(a - b), "dataset_only": len(b - a), "jaccard": jac,
             "threshold": CROSSCHECK_MIN_JACCARD, "edgar_filings": int(e_cc["accession"].nunique()),
             "dataset_filings": int(d_cc["accession"].nunique()),
             "examples_edgar_only": sorted(a - b)[:20], "examples_dataset_only": sorted(b - a)[:20],
             "passed": bool(jac is not None and jac >= CROSSCHECK_MIN_JACCARD)}
    logger.info("Cross-check: %s", {k: v for k, v in cross.items() if not k.startswith("examples")})

    # Acceptance times for filings dated on a month's last session (candidate insiders of that month)
    ends = set(pd.Timestamp(d) for d in month_end_sessions(SIGNAL_FIRST[:7], SIGNAL_LAST[:7]))
    buys["ym"] = buys["filing_date"].dt.to_period("M")
    cand = buys[buys["filing_date"].isin(ends)]
    month_owners = buys.groupby("ym")["owner_cik"].agg(lambda s: set(s.astype(int)))
    hist_me = history[history["filing_date"].isin(ends)].copy()
    hist_me["ym"] = hist_me["filing_date"].dt.to_period("M")
    keep = [int(o) in month_owners.get(ym, set()) for o, ym in zip(hist_me["owner_cik"], hist_me["ym"])]
    need_acc = (pd.concat([cand[["accession", "issuer_cik", "owner_cik"]], hist_me[keep][["accession", "issuer_cik", "owner_cik"]]])
                .drop_duplicates("accession"))
    logger.info("Acceptance times to read: %d filings dated on a month's last session", len(need_acc))

    def accept(r):
        acc, issuer, owner = r
        status, doc = fetch_filing(sec, int(issuer), acc)
        if doc is None:
            status, doc = fetch_filing(sec, int(owner), acc)
        return acc, (doc or {}).get("accepted"), str(status), (doc or {}).get("filed")

    acc_rows = list(with_retry_pass(list(need_acc.itertuples(index=False, name=None)), accept, lambda r: r[1] is None,
                                    "Acceptance times").values())
    acceptance = pd.DataFrame(acc_rows, columns=["accession", "accepted", "status", "filed"])
    acc_mismatch = int(sum(1 for a_, f_ in zip(acceptance["accepted"], acceptance["filed"])
                           if a_ is not None and f_ is not None and pd.notna(a_) and a_.date() != f_))

    # Outputs
    buys.drop(columns=["ym"]).to_parquet(os.path.join(DATA_DIR, "purchases.parquet"))
    hist_out = pd.concat([history.assign(source="dataset")[["accession", "filing_date", "owner_cik", "trans_date", "code", "source"]],
                          edgar[edgar["filing_date"].dt.year == EDGAR_YEAR].assign(source="edgar")[
                              ["accession", "filing_date", "owner_cik", "trans_date", "code", "source"]]], ignore_index=True)
    hist_out.to_parquet(os.path.join(DATA_DIR, "history.parquet"))
    acc_all = pd.concat([acceptance[["accession", "accepted"]],
                         edgar[edgar["filing_date"].dt.year == EDGAR_YEAR][["accession", "accepted"]]], ignore_index=True)
    acc_all["accepted"] = pd.to_datetime(acc_all["accepted"])
    acc_all = acc_all.dropna().drop_duplicates("accession")
    acc_all.to_parquet(os.path.join(DATA_DIR, "acceptance.parquet"))
    summary = {
        "smoke": u.get("smoke"), "dataset": dera_stats, "candidate_purchase_rows": int(len(buys)),
        "candidate_owners": len(owners), "history_rows": int(len(history)),
        "edgar": {"year": EDGAR_YEAR, "owners_needed": len(need), "status": {s: sum(1 for v in status_by_owner.values() if v == s)
                                                                              for s in ("ok", "incomplete", "unreadable_list")},
                  "filings_read": len(jobs) - len(failures), "filing_failures": failures[:200], "n_failures": len(failures),
                  "rows_2005": int((edgar["filing_date"].dt.year == EDGAR_YEAR).sum()),
                  "acceptance_date_not_filing_date": date_mismatch},
        "acceptance": {"needed": int(len(need_acc)), "read": int(acceptance["accepted"].notna().sum()),
                       "failed": int(acceptance["accepted"].isna().sum()), "acceptance_date_not_filing_date": acc_mismatch},
        "crosscheck": cross,
    }
    write_json(os.path.join(DATA_DIR, "edgar_owners.json"), {str(k): v for k, v in status_by_owner.items()})
    write_json(os.path.join(DATA_DIR, "insider_summary.json"), summary)
    write_json(os.path.join(OUT_DIR, "portfolio_insider_summary.json"), summary)
    if not cross["passed"]:
        logger.error("STOP: the EDGAR route does not reproduce the data sets on %s (Jaccard %s < %s)",
                     CROSSCHECK_YEARS, jac, CROSSCHECK_MIN_JACCARD)
        return 2
    return 0


# ----------------------------------------------------------------------------
# 4. Portfolio construction
# ----------------------------------------------------------------------------
def periods(sessions: pd.DatetimeIndex, first: str, final_month_end: str) -> Tuple[List[pd.Timestamp], List[pd.Timestamp]]:
    """Month-end signal sessions from `first`, and each one's entry: the next session. The last month-end
    (`final_month_end`) only closes the last period, so there is one more entry than signals."""
    from scripts.research_signal_ic import month_ends
    ends = month_ends(sessions, first, pd.Timestamp(final_month_end))
    pos = sessions.get_indexer(ends)
    if (pos < 0).any() or pos[-1] + 1 >= len(sessions):
        raise ValueError("periods: the panel must hold every month-end and the session after the last one")
    return list(ends[:-1]), [sessions[i + 1] for i in pos]


def universe_masks(close: pd.DataFrame, raw: pd.DataFrame, nominal: pd.DataFrame, vol: pd.DataFrame,
                   rows: pd.DatetimeIndex, members: pd.DataFrame, u1: Set[str], top: int = U1_TOP) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """U2 and U1 at the month-end `rows`: a bar that day, >= 252 sessions of history and a traded close >= $5.
    U2 adds S&P 500 membership; U1 is today's production universe, the `top` highest ADV20 (traded dollar volume)."""
    history = close.notna().cumsum()
    base = close.loc[rows].notna() & (history.loc[rows] >= MIN_HISTORY) & (raw.loc[rows] >= MIN_PRICE)
    mask_u2 = base & members.reindex(index=rows, columns=base.columns, fill_value=False)
    cand = pd.DataFrame(base.to_numpy() & base.columns.isin(list(u1))[None, :], index=base.index, columns=base.columns)
    adv = (nominal * vol).rolling(20, min_periods=20).mean().loc[rows]
    mask_u1 = cand & (adv.where(cand).rank(axis=1, ascending=False, method="first") <= top)
    return mask_u2, mask_u1


def open_prices(opn: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
    """Each session's open; for a name without a bar that session, its last close before it."""
    return opn.where(opn.notna(), close.ffill().shift(1))


def rank_select(scores: pd.Series, held: Sequence[str], tradable: Set[str], top: int = TOP_N, keep: int = KEEP_RANK) -> List[str]:
    """One month-end of P1: rank the scored names (best first, ties by ticker); keep holdings ranked
    `keep` or better, then add the best-ranked names not held up to `top`. Names that cannot trade at
    the next open are neither kept nor bought."""
    s = scores.dropna()
    order = sorted(s.index, key=lambda t: (-float(s[t]), t))
    rank = {t: i + 1 for i, t in enumerate(order)}
    kept = [t for t in held if rank.get(t, keep + 1) <= keep and t in tradable]
    new = [t for t in order if t not in kept and t in tradable][: max(0, top - len(kept))]
    return sorted(kept + new)


def p1_book(dates: Sequence[pd.Timestamp], c6: pd.DataFrame, eligible: pd.DataFrame, tradable: pd.DataFrame) -> List[List[str]]:
    """P1's holdings after each month-end in `dates`, starting from cash."""
    held: List[str] = []
    out = []
    for d in dates:
        held = rank_select(c6.loc[d].where(eligible.loc[d]), held, set(tradable.columns[tradable.loc[d].to_numpy(dtype=bool)]))
        out.append(held)
    return out


def known_from(filing_date: pd.Series, accepted: pd.Series) -> pd.Series:
    """First month-end decision date that may use each filing: its acceptance day when accepted by 20:00 ET,
    else the next day. Without a time, the day after the filing date (decisions fall on month-ends only,
    so this is exact for filings dated on other days)."""
    a = pd.to_datetime(accepted)
    secs = a.dt.hour * 3600 + a.dt.minute * 60 + a.dt.second
    late = (secs > CUTOFF_SECONDS).astype("int64")
    with_time = a.dt.normalize() + pd.to_timedelta(late, unit="D")
    return with_time.where(a.notna(), pd.to_datetime(filing_date) + pd.Timedelta(days=1))


class InsiderHistory:
    """Per insider: the calendar months with an open-market trade (P or S, by transaction date) and the
    first decision date at which each month is known (known_from of the earliest filing showing it)."""

    def __init__(self, history: pd.DataFrame, accepted: Dict[str, Any], fetched_2005: Optional[Set[int]] = None,
                 incomplete_2005: Optional[Set[int]] = None):
        h = history[["owner_cik", "trans_date", "filing_date", "accession"]].copy()
        h["kf"] = known_from(h["filing_date"], h["accession"].map(accepted))
        h["y"], h["m"] = h["trans_date"].dt.year, h["trans_date"].dt.month
        best = h.groupby(["owner_cik", "y", "m"])["kf"].min()
        self.cells: Dict[int, Dict[int, List[Tuple[int, pd.Timestamp]]]] = defaultdict(lambda: defaultdict(list))
        for (o, y, m), kf in best.items():
            self.cells[int(o)][int(y)].append((int(m), kf))
        self.fetched_2005 = fetched_2005
        self.incomplete_2005 = incomplete_2005 or set()

    def months(self, owner: int, year: int, t: pd.Timestamp) -> Set[int]:
        return {m for m, kf in self.cells.get(owner, {}).get(year, ()) if kf <= t}

    def classify(self, owner: int, t: pd.Timestamp) -> str:
        Y = t.year
        ms = [self.months(owner, y, t) for y in (Y - 1, Y - 2, Y - 3)]
        if Y - 3 <= EDGAR_YEAR and ms[0] and ms[1] and self.fetched_2005 is not None:
            if owner in self.incomplete_2005:
                return "unknown"
            if owner not in self.fetched_2005:
                raise RuntimeError(f"Insider {owner} needs Form 4s filed in {EDGAR_YEAR} but none were read")
        if not all(ms):
            return "excluded"
        return "routine" if ms[0] & ms[1] & ms[2] else "opportunistic"


def p2_book(dates: Sequence[pd.Timestamp], purchases: pd.DataFrame, hist: InsiderHistory, accepted: Dict[str, Any],
            eligible: pd.DataFrame, tradable: pd.DataFrame) -> Tuple[List[List[str]], List[Dict[str, Any]]]:
    """P2's holdings after each month-end, and per month the qualifying purchase rows by insider class.
    A purchase counts for the month-end t of its filing month when known by t (accepted by 20:00 ET on t)."""
    p = purchases[["accession", "filing_date", "owner_cik", "ticker"]].drop_duplicates(["accession", "owner_cik", "ticker"]).copy()
    p["kf"] = known_from(p["filing_date"], p["accession"].map(accepted))
    p["ym"] = p["filing_date"].dt.year * 100 + p["filing_date"].dt.month
    by_month = {k: g for k, g in p.groupby("ym")}
    holds, stats = [], []
    for d in dates:
        g = by_month.get(d.year * 100 + d.month)
        row = {"date": d.date().isoformat(), "opportunistic": 0, "routine": 0, "excluded": 0, "unknown": 0,
               "after_cutoff": 0, "not_eligible": 0, "stocks": 0}
        held: Set[str] = set()
        if g is not None:
            el = eligible.loc[d]
            tr = tradable.loc[d]
            for acc, o, tk, kf in zip(g["accession"], g["owner_cik"], g["ticker"], g["kf"]):
                if kf > d:
                    row["after_cutoff"] += 1
                    continue
                if not (tk in el.index and bool(el[tk]) and bool(tr[tk])):
                    row["not_eligible"] += 1
                    continue
                c = hist.classify(int(o), d)
                row[c] += 1
                if c == "opportunistic":
                    held.add(tk)
        row["stocks"] = len(held)
        holds.append(sorted(held))
        stats.append(row)
    return holds, stats


def vol_exposure(daily: pd.Series, dates: Sequence[pd.Timestamp]) -> List[float]:
    """P1v: min(1, 15% / annualized std of the latest 126 daily returns known at each month-end close)."""
    out = []
    for d in dates:
        w = daily.loc[:d].iloc[-VOL_WINDOW:]
        if len(w) < VOL_WINDOW or not np.isfinite(w.to_numpy(dtype=float)).all():
            raise ValueError(f"P1v: fewer than {VOL_WINDOW} sessions of P1 returns at {d.date()}")
        sigma = float(w.std(ddof=1)) * math.sqrt(252)
        out.append(min(1.0, VOL_TARGET / sigma) if sigma > 0 else 1.0)
    return out


def simulate(holds: Sequence[Sequence[str]], expo: Sequence[float], px: pd.DataFrame, entries: Sequence[pd.Timestamp]) -> Dict[str, Any]:
    """Period k holds `holds[k]` at equal weight x expo[k] (the rest in cash at 0%) from the open of
    entries[k] to the open of entries[k+1]. px: open prices (the last close where a name has no bar).
    Returns gross period returns, traded weight at each rebalance (sum |target - drifted|), daily
    open-to-open returns and each holding's period return."""
    if len(entries) != len(holds) + 1 or len(expo) != len(holds):
        raise ValueError("simulate: entries must have one more element than holds and expo")
    pos = {d: i for i, d in enumerate(px.index)}
    gross, traded, daily, name_ret = [], [], [], []
    prev: Dict[str, float] = {}
    for k, h in enumerate(holds):
        i0, i1 = pos[entries[k]], pos[entries[k + 1]]
        h = list(h)
        x = float(expo[k]) if h else 0.0
        if h:
            seg = px.iloc[i0:i1 + 1][h].to_numpy(dtype=float)
            if not np.isfinite(seg).all():
                raise ValueError(f"simulate: missing prices for a holding in the period from {entries[k].date()}")
            rel = seg / seg[0]
            v = x * rel.mean(axis=1) + (1.0 - x)
            r_i = rel[-1] - 1.0
        else:
            v, r_i = np.ones(i1 - i0 + 1), np.array([])
        target = {n: x / len(h) for n in h}
        traded.append(float(sum(abs(target.get(n, 0.0) - prev.get(n, 0.0)) for n in set(target) | set(prev))))
        gross.append(float(v[-1] - 1.0))
        daily.append(pd.Series(v[1:] / v[:-1] - 1.0, index=px.index[i0 + 1:i1 + 1]))
        name_ret.append(dict(zip(h, (float(r) for r in r_i))))
        prev = {n: (x / len(h)) * (1.0 + r) / v[-1] for n, r in zip(h, r_i)}
    return {"gross": np.array(gross), "traded": np.array(traded), "daily": pd.concat(daily) if daily else pd.Series(dtype=float),
            "name_returns": name_ret}


def net_returns(gross: np.ndarray, traded: np.ndarray, cost: float) -> np.ndarray:
    """Costs at the rebalance: capital (1 - cost x traded weight) earns the period's gross return."""
    return (1.0 - cost * traded) * (1.0 + gross) - 1.0


def placebo_medians(universe_returns: Sequence[np.ndarray], n_hold: Sequence[int], expo: Sequence[float],
                    rng: np.random.Generator, draws: int = N_PLACEBO) -> np.ndarray:
    """Per month: the median over `draws` of the equal-weight return of n_hold[k] random names drawn
    from that month's universe (without replacement), times the design's exposure; 0 when it holds none."""
    out = []
    for r, n, x in zip(universe_returns, n_hold, expo):
        if n <= 0 or len(r) == 0:
            out.append(0.0)
            continue
        n = min(int(n), len(r))
        vals = [r[rng.choice(len(r), n, replace=False)].mean() for _ in range(draws)]
        out.append(float(x) * float(np.median(vals)))
    return np.array(out)


# ----------------------------------------------------------------------------
# 5. Statistics and the pass rule
# ----------------------------------------------------------------------------
def capm(r: np.ndarray, m: np.ndarray) -> Tuple[float, float]:
    """Monthly intercept and slope of r on m (OLS)."""
    X = np.column_stack([np.ones(len(m)), m])
    b = np.linalg.lstsq(X, r, rcond=None)[0]
    return float(b[0]), float(b[1])


def nw_t_alpha(r: np.ndarray, m: np.ndarray, lags: Optional[int] = None) -> float:
    """Newey-West (Bartlett) t of the CAPM intercept; lags default 4(n/100)^(2/9) as src.research.stats.newey_west_t."""
    n = len(r)
    if n < 3:
        return float("nan")
    X = np.column_stack([np.ones(n), m])
    b = np.linalg.lstsq(X, r, rcond=None)[0]
    u = X * (r - X @ b)[:, None]
    L = int(math.floor(4 * (n / 100.0) ** (2.0 / 9.0))) if lags is None else lags
    S = u.T @ u / n
    for lag in range(1, min(L, n - 1) + 1):
        G = u[lag:].T @ u[:-lag] / n
        S += (1.0 - lag / (L + 1.0)) * (G + G.T)
    Q = np.linalg.pinv(X.T @ X / n)
    var = (Q @ S @ Q / n)[0, 0]
    return float(b[0] / math.sqrt(var)) if var > 0 else float("nan")


def block_indices(n: int, rng: np.random.Generator, block: int = BLOCK_LEN) -> np.ndarray:
    """One moving-block resample of n consecutive-month indices (blocks of `block` months)."""
    if n < block:
        raise ValueError(f"block bootstrap: {n} months < block length {block}")
    starts = rng.integers(0, n - block + 1, -(-n // block))
    return (starts[:, None] + np.arange(block)).ravel()[:n]


def alpha_stats(r: np.ndarray, m: np.ndarray, seed: int = SEED, n_boot: int = N_BOOT) -> Dict[str, Any]:
    a, b = capm(r, m)
    rng = np.random.default_rng(seed)
    boots = np.array([12.0 * capm(r[i], m[i])[0] for i in (block_indices(len(r), rng) for _ in range(n_boot))])
    lo, hi = np.percentile(boots, [2.5, 97.5])
    return {"months": int(len(r)), "alpha_ann": 12.0 * a, "beta": b, "ci95": [float(lo), float(hi)],
            "p_one_sided": float((np.sum(boots <= 0) + 1) / (n_boot + 1)), "nw_t": nw_t_alpha(r, m)}


def mean_stats(d: np.ndarray, seed: int = SEED, n_boot: int = N_BOOT) -> Dict[str, Any]:
    rng = np.random.default_rng(seed)
    boots = np.array([d[block_indices(len(d), rng)].mean() for _ in range(n_boot)])
    lo, hi = np.percentile(boots, [2.5, 97.5])
    return {"months": int(len(d)), "mean": float(d.mean()), "ci95": [float(lo), float(hi)]}


def max_drawdown(net: np.ndarray) -> float:
    w = np.concatenate([[1.0], np.cumprod(1.0 + net)])
    return float((w / np.maximum.accumulate(w) - 1.0).min())


def evaluate(gross: np.ndarray, traded: np.ndarray, n_hold: np.ndarray, placebo: np.ndarray, spy: np.ndarray,
             blocks: np.ndarray) -> Dict[str, Any]:
    """Every pre-registered measure of one design (full window and each block)."""
    net, net20 = net_returns(gross, traded, COST), net_returns(gross, traded, COST_HIGH)
    diff = gross - placebo

    def window(sel):
        s = alpha_stats(net[sel], spy[sel])
        s["months_with_holdings"] = int((n_hold[sel] > 0).sum())
        s["alpha_ann_20bps"] = 12.0 * capm(net20[sel], spy[sel])[0]
        s["placebo_diff_monthly"] = mean_stats(diff[sel])
        return s

    out = {"full": window(np.ones(len(net), dtype=bool))}
    for name, _, _ in BLOCKS:
        out[name] = window(blocks == name)
    out["turnover_monthly_traded_weight"] = float(traded[1:].mean()) if len(traded) > 1 else None
    out["first_month_traded_weight"] = float(traded[0]) if len(traded) else None
    out["mean_holdings"] = float(n_hold.mean())
    out["max_drawdown"] = max_drawdown(net)
    out["worst_month"] = float(net.min())
    out["mean_net_monthly"] = float(net.mean())
    return out


def apply_rules(results: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """The pre-registered five-part rule, with Holm across the designs on the full-window one-sided p."""
    from src.research.stats import holm
    names = [d for d in DESIGNS if d in results]
    adj = dict(zip(names, holm([results[d]["full"]["p_one_sided"] for d in names])))
    out = {}
    for d in names:
        f = results[d]["full"]
        rules = {
            "R1_at_least_60_months_with_holdings": f["months_with_holdings"] >= MIN_MONTHS,
            "R2_alpha_ci_and_holm_p": f["alpha_ann"] > 0 and f["ci95"][0] > 0 and adj[d] < 0.05,
            "R3_alpha_positive_in_B1_B2_B3": all(results[d][b]["alpha_ann"] > 0 for b, _, _ in BLOCKS),
            "R4_placebo_diff_and_ci_above_0": (f["placebo_diff_monthly"]["mean"] > 0 and f["placebo_diff_monthly"]["ci95"][0] > 0),
            "R5_alpha_positive_at_20bps": f["alpha_ann_20bps"] > 0,
        }
        out[d] = {"holm_p": adj[d], "rules": {k: bool(v) for k, v in rules.items()}, "passed": bool(all(rules.values()))}
    return out


def verdict(rules: Dict[str, Any], smoke: bool) -> Dict[str, str]:
    if smoke:
        return {d: "smoke run: decides nothing" for d in rules}
    return {d: ("PASS: a candidate for a forward shadow portfolio; nothing is built or traded until the user has read the report"
                if r["passed"] else "FAIL: closed for good, no re-tuning") for d, r in rules.items()}


# ----------------------------------------------------------------------------
# 6. The study run
# ----------------------------------------------------------------------------
def block_of(month: str) -> str:
    for name, lo, hi in BLOCKS:
        if lo <= month <= hi:
            return name
    raise ValueError(month)


def survivorship_by_year(frames: Dict[str, pd.DataFrame], sessions: pd.DatetimeIndex, membership: pd.DataFrame) -> Dict[str, Any]:
    from src.research.survivorship import survivorship_gauge
    bars = {t: f.index for t, f in frames.items()}
    out = {}
    for y in range(2008, 2023):
        g = survivorship_gauge(bars, sessions[sessions.year == y], membership)
        out[str(y)] = {"member_days": g["member_days"], "no_bar": g["missing_member_days"], "share_pct": g["missing_share_pct"]}
    return out


def earnings_share(holds: Sequence[Sequence[str]], name_ret: Sequence[Dict[str, float]], entries: Sequence[pd.Timestamp],
                   reactions: Dict[str, Optional[List[date]]]) -> Dict[str, Any]:
    """Share of P1's gross return (sum of weight x period return over holding-months) earned in holding-months
    whose stock had an 8-K item 2.02 reaction session inside the holding period (after the entry open, up to
    and including the exit session). Holding-months of stocks without SEC filings are left out and counted."""
    tot = flagged = 0.0
    n = n_flag = n_unknown = 0
    for k, (h, rets) in enumerate(zip(holds, name_ret)):
        lo, hi = entries[k].date(), entries[k + 1].date()
        for t, r in rets.items():
            ev = reactions.get(t)
            if ev is None:
                n_unknown += 1
                continue
            c = r / len(h)
            n += 1
            tot += c
            if any(lo < d <= hi for d in ev):
                n_flag += 1
                flagged += c
    return {"holding_months_with_sec_data": n, "holding_months_without_sec_data": n_unknown,
            "earnings_holding_months": n_flag, "sum_contrib_all": tot, "sum_contrib_earnings_months": flagged,
            "share_of_return": (flagged / tot) if tot else None}


def load_reactions(tickers: Iterable[str]) -> Tuple[Dict[str, Optional[List[date]]], Dict[str, Any]]:
    from src.providers.context.sec_filings import SecFilingsProvider, earnings_events
    from src.swing.data import CikResolver
    prov = SecFilingsProvider(cache_dir=os.path.join(DATA_DIR, "sec_filings"), ttl_hours=None, since=date(2007, 1, 1))
    if not prov.available:
        raise SystemExit("SEC_USER_AGENT is required for the earnings dates.")
    prov.sec.ticker_map()
    resolver = CikResolver(symbol_map_path=os.path.join(DATA_DIR, "symbol_cik.parquet"))

    def one(t):
        c = resolver(t)
        f = prov.filings_for_cik(int(c)) if c is not None else None
        return t, (None if f is None else [e.reaction for e in earnings_events(f)])

    with ThreadPoolExecutor(max_workers=4) as pool:
        out = dict(pool.map(one, sorted(set(tickers))))
    return out, dict(prov.stats, tickers=len(out), with_filings=sum(1 for v in out.values() if v is not None))


def markdown(res: Dict[str, Any]) -> str:
    pct = lambda x: "-" if x is None else f"{100 * x:+.2f}%"  # noqa: E731
    lines = [f"### Portfolio study ({'SMOKE: decides nothing' if res['provenance']['smoke'] else 'full run'})", "",
             f"Pre-registration sha256 {res['provenance']['preregistration']['sha256'][:12]} (commit {PREREG_COMMIT[:7]}); "
             f"run {res['provenance']['github_run_id']}, sha {str(res['provenance']['git_sha'])[:7]}.", "",
             "| Design | Window | Months held | Alpha/yr (95% CI) | Beta | p (Holm) | Placebo diff/mo (95% CI) | Alpha 20 bps |",
             "|---|---|---|---|---|---|---|---|"]
    for d in DESIGNS:
        r = res["u2"][d]
        for w in ("full",) + tuple(b for b, _, _ in BLOCKS):
            s = r[w]
            p = f"{res['rules'][d]['holm_p']:.4f}" if w == "full" else f"raw {s['p_one_sided']:.4f}"
            pdm = s["placebo_diff_monthly"]
            lines.append(f"| {d} | {w} | {s['months_with_holdings']}/{s['months']} | {pct(s['alpha_ann'])} ({pct(s['ci95'][0])}, {pct(s['ci95'][1])}) "
                         f"| {s['beta']:.2f} | {p} | {pct(pdm['mean'])} ({pct(pdm['ci95'][0])}, {pct(pdm['ci95'][1])}) | {pct(s['alpha_ann_20bps'])} |")
    lines += ["", "| Design | R1 | R2 | R3 | R4 | R5 | Verdict |", "|---|---|---|---|---|---|---|"]
    for d in DESIGNS:
        rr = res["rules"][d]["rules"]
        lines.append(f"| {d} | " + " | ".join("pass" if v else "fail" for v in rr.values()) + f" | {res['verdict'][d]} |")
    lines += ["", "U1 (confirmation only): " + "; ".join(
        f"{d} alpha {pct(res['u1'][d]['full']['alpha_ann'])} ({pct(res['u1'][d]['full']['ci95'][0])}, {pct(res['u1'][d]['full']['ci95'][1])})"
        for d in DESIGNS)]
    return "\n".join(lines) + "\n"


def cmd_run(markdown_path: Optional[str]) -> int:
    from scripts.research_signal_ic import ADOPTABLE, SECTOR_TO_ETF, composite_c6, compute_features
    from src.research.survivorship import load_membership
    from src.research.trials import git_sha, record_trial
    from src.swing.data import CikResolver, load_price_frames
    from src.swing.engine import u2_membership

    sha = prereg_sha256()
    if sha != PREREG_SHA256:
        raise SystemExit(f"docs/portfolio-study.md changed since registration (sha256 {sha} != {PREREG_SHA256})")
    u = read_json(UNIVERSE_JSON)
    smoke = bool(u.get("smoke"))
    t0 = time.time()

    # Prices and panels
    frames = load_price_frames(tickers=u["tickers"])
    spy = frames.pop("SPY")
    mtum = frames.pop("MTUM", None)
    etfs = sorted(set(SECTOR_TO_ETF.values()))
    etf_frames = {e: frames.pop(e) for e in etfs if e in frames}
    stock_set, u1_set = set(u["stocks"]), set(u["u1"])
    stocks = sorted(t for t in frames if t in stock_set)
    frames = {t: frames[t] for t in stocks}
    sessions = spy.loc[PANEL_START:PANEL_END].index
    wide = lambda col: pd.DataFrame({t: f[col] for t, f in frames.items()}).reindex(sessions)  # noqa: E731
    close, high, opn, vol = wide("TR_CLOSE"), wide("TR_HIGH"), wide("TR_OPEN"), wide("VOLUME")
    raw = pd.DataFrame({t: (f["UNADJ_CLOSE"] if "UNADJ_CLOSE" in f else f["CLOSE"]) for t, f in frames.items()}).reindex(sessions)
    nominal = wide("CLOSE")
    spy_c = spy["TR_CLOSE"].reindex(sessions)
    etf_close = pd.DataFrame({e: f["TR_CLOSE"] for e, f in etf_frames.items()}).reindex(sessions)
    sectors = {t: (u["sectors"].get(t) if u["sectors"].get(t) in etf_close.columns else None) for t in stocks}
    logger.info("Panel: %d stocks x %d sessions (%.0fs)", len(stocks), len(sessions), time.time() - t0)

    # Month-ends, entries, and the calendar check against the insider job's calendar
    all_signals, all_entries = periods(sessions, WARMUP_FIRST, FINAL_MONTH_END)
    cal = [pd.Timestamp(d) for d in month_end_sessions(WARMUP_FIRST[:7], FINAL_MONTH_END[:7])]
    if all_signals + [pd.Timestamp(FINAL_MONTH_END)] != cal:
        raise RuntimeError(f"SPY month-ends differ from the NYSE calendar: {sorted(set(all_signals) ^ set(cal))[:5]}")
    i0 = all_signals.index(pd.Timestamp(SIGNAL_FIRST))
    signals, entries = all_signals[i0:], all_entries[i0:]
    if signals[-1] != pd.Timestamp(SIGNAL_LAST):
        raise RuntimeError(f"last signal {signals[-1].date()} != {SIGNAL_LAST}")

    # C6 (unchanged code) and the universes at month-ends
    feats = compute_features(close, high, vol, spy_c, etf_close, sectors)
    rows = pd.DatetimeIndex(all_signals)
    membership = load_membership()
    mask_u2, mask_u1 = universe_masks(close, raw, nominal, vol, rows, u2_membership(rows, stocks, membership), u1_set)
    fs = {k: feats[k].loc[rows] for k in ADOPTABLE}
    c6 = {"u2": composite_c6(fs, mask_u2), "u1": composite_c6(fs, mask_u1)}
    masks = {"u2": mask_u2, "u1": mask_u1}
    del feats, fs
    tradable = pd.DataFrame(opn.loc[all_entries[:-1]].notna().to_numpy(), index=rows, columns=opn.columns)
    logger.info("C6 and universes (%.0fs): U2 eligible per month-end median %d, U1 %d", time.time() - t0,
                int(mask_u2.sum(axis=1).median()), int(mask_u1.sum(axis=1).median()))

    # Prices for returns: the open, or the last close for sessions without a bar
    span = sessions[(sessions >= all_entries[0]) & (sessions <= all_entries[-1])]
    px = open_prices(opn, close).loc[span]
    spy_px = spy["TR_OPEN"].reindex(span)
    spy_ret = np.array([spy_px[entries[k + 1]] / spy_px[entries[k]] - 1.0 for k in range(len(signals))])
    mt = mtum["TR_OPEN"].reindex(span) if mtum is not None else pd.Series(np.nan, index=span)
    mtum_ret = np.array([mt[entries[k + 1]] / mt[entries[k]] - 1.0 for k in range(len(signals))])
    months = [e.strftime("%Y-%m") for e in entries[:-1]]
    blocks = np.array([block_of(m) for m in months])

    # Insider data
    purchases = pd.read_parquet(os.path.join(DATA_DIR, "purchases.parquet"))
    ins_hist = pd.read_parquet(os.path.join(DATA_DIR, "history.parquet"))
    acc_df = pd.read_parquet(os.path.join(DATA_DIR, "acceptance.parquet"))
    accepted = dict(zip(acc_df["accession"], pd.to_datetime(acc_df["accepted"])))
    owners_2005 = {int(k): v for k, v in read_json(os.path.join(DATA_DIR, "edgar_owners.json")).items()}
    ins_summary = read_json(os.path.join(DATA_DIR, "insider_summary.json"))
    if not ins_summary["crosscheck"]["passed"]:
        raise SystemExit("The EDGAR cross-check failed: the study stops (see insider_summary.json).")
    hist = InsiderHistory(ins_hist, accepted, fetched_2005={o for o, s in owners_2005.items() if s != "unreadable_list"},
                          incomplete_2005={o for o, s in owners_2005.items() if s != "ok"})

    results: Dict[str, Any] = {}
    books: Dict[str, Any] = {}
    monthly = pd.DataFrame({"signal": [d.date() for d in signals], "entry": [d.date() for d in entries[:-1]],
                            "exit": [d.date() for d in entries[1:]], "return_month": months, "block": blocks,
                            "spy": spy_ret, "mtum": mtum_ret})
    for ui, uname in enumerate(("u2", "u1")):
        mask, score = masks[uname], c6[uname]
        # P1 (fresh at the first signal) and the warm-up run used only for P1v's first volatility estimates
        p1_holds = p1_book(signals, score, mask, tradable)
        p1 = simulate(p1_holds, [1.0] * len(signals), px, entries)
        warm_holds = p1_book(all_signals[:i0], score, mask, tradable)
        warm = simulate(warm_holds, [1.0] * len(warm_holds), px, all_entries[:i0 + 1])
        daily = pd.concat([warm["daily"][warm["daily"].index <= entries[0]], p1["daily"]])
        expo = vol_exposure(daily, signals)
        p1v = simulate(p1_holds, expo, px, entries)
        p2_holds, p2_stats = p2_book(signals, purchases, hist, accepted, mask, tradable)
        p2 = simulate(p2_holds, [1.0] * len(signals), px, entries)
        # Placebo universes: every eligible, tradable name's period return
        uni_ret = []
        for k, d in enumerate(signals):
            names = list(mask.columns[(mask.loc[d] & tradable.loc[d]).to_numpy(dtype=bool)])
            a0 = px.loc[entries[k], names].to_numpy(dtype=float)
            a1 = px.loc[entries[k + 1], names].to_numpy(dtype=float)
            uni_ret.append(a1 / a0 - 1.0)
        res_u: Dict[str, Any] = {}
        for di, (dname, sim, holds, x) in enumerate((("P1", p1, p1_holds, [1.0] * len(signals)), ("P1v", p1v, p1_holds, expo),
                                                       ("P2", p2, p2_holds, [1.0] * len(signals)))):
            n_hold = np.array([len(h) for h in holds])
            plc = placebo_medians(uni_ret, n_hold, x, np.random.default_rng(SEED + 10 * ui + di))
            res_u[dname] = evaluate(sim["gross"], sim["traded"], n_hold, plc, spy_ret, blocks)
            col = f"{uname}_{dname}"
            monthly[f"{col}_n"] = n_hold
            monthly[f"{col}_exposure"] = x
            monthly[f"{col}_gross"] = sim["gross"]
            monthly[f"{col}_traded"] = sim["traded"]
            monthly[f"{col}_net10"] = net_returns(sim["gross"], sim["traded"], COST)
            monthly[f"{col}_net20"] = net_returns(sim["gross"], sim["traded"], COST_HIGH)
            monthly[f"{col}_placebo_median"] = plc
            if dname in ("P1", "P1v"):
                sel = np.array([m >= MTUM_FROM for m in months]) & np.isfinite(mtum_ret)
                dd = net_returns(sim["gross"], sim["traded"], COST)[sel] - mtum_ret[sel]
                ms = mean_stats(dd) if sel.sum() >= BLOCK_LEN else None
                res_u[dname]["vs_mtum_from_2013_05"] = None if ms is None else {
                    "months": ms["months"], "mean_monthly_diff": ms["mean"], "ci95": ms["ci95"],
                    "annualized_diff": 12.0 * ms["mean"],
                    "cum_design": float(np.prod(1.0 + net_returns(sim["gross"], sim["traded"], COST)[sel]) - 1.0),
                    "cum_mtum": float(np.prod(1.0 + mtum_ret[sel]) - 1.0)}
        res_u["P1v"]["exposure"] = {"mean": float(np.mean(expo)), "min": float(np.min(expo)), "share_months_below_1": float(np.mean(np.array(expo) < 1))}
        res_u["P2"]["purchases_by_month"] = p2_stats
        results[uname] = res_u
        books[uname] = {"p1": p1_holds, "p1_sim": p1, "p2": p2_holds, "p2_stats": p2_stats}
        logger.info("%s done (%.0fs): %s", uname, time.time() - t0,
                    {d: round(res_u[d]["full"]["alpha_ann"], 4) for d in DESIGNS})

    rules = apply_rules(results["u2"])
    rules_u1 = apply_rules(results["u1"])
    reactions, sec_stats = load_reactions({t for h in books["u2"]["p1"] for t in h})
    earn = earnings_share(books["u2"]["p1"], books["u2"]["p1_sim"]["name_returns"], entries, reactions)

    # Coverage by year
    p2s = pd.DataFrame(books["u2"]["p2_stats"])
    p2s["year"] = p2s["date"].str[:4]
    resolver = CikResolver(symbol_map_path=os.path.join(DATA_DIR, "symbol_cik.parquet"))
    resolver_cov = {t: resolver(t) is not None for t in stocks}
    coverage = {}
    for y in range(2008, 2023):
        ds = [d for d in signals if d.year == y]
        mem = u2_membership(pd.DatetimeIndex(ds), sorted(set(membership["ticker"])), membership)
        el = mask_u2.loc[ds]
        names_y = sorted({t for d in ds for t in el.columns[el.loc[d].to_numpy(dtype=bool)]})
        g = p2s[p2s["year"] == str(y)]
        coverage[str(y)] = {
            "u2_members_mean": float(mem.sum(axis=1).mean()),
            "u2_members_with_bar_mean": float((close.loc[ds].notna() & u2_membership(pd.DatetimeIndex(ds), stocks, membership)).sum(axis=1).mean()),
            "u2_eligible_mean": float(el.sum(axis=1).mean()),
            "u2_eligible_with_sec_cik_pct": round(100.0 * float(np.mean([resolver_cov.get(t, False) for t in names_y])), 1) if names_y else None,
            "form4_filings_with_p_or_s_all_issuers": ins_summary["dataset"]["form4_filings_with_p_or_s_by_year"].get(str(y)),
            "u2_purchase_rows_in_window": int(g[["opportunistic", "routine", "excluded", "unknown"]].to_numpy().sum()),
            "opportunistic": int(g["opportunistic"].sum()), "routine": int(g["routine"].sum()),
            "excluded_no_3y_history": int(g["excluded"].sum()), "unknown_2005": int(g["unknown"].sum()),
            "after_cutoff": int(g["after_cutoff"].sum()),
            "p2_months_with_holdings": int((g["stocks"] > 0).sum()), "p2_mean_stocks": float(g["stocks"].mean()) if len(g) else None,
        }
    surv = survivorship_by_year({t: frames[t] for t in stocks}, spy.index, membership)

    prov = {"github_run_id": os.environ.get("GITHUB_RUN_ID"), "git_sha": git_sha(), "smoke": smoke,
            "generated_at": pd.Timestamp.now(tz="UTC").isoformat(),
            "preregistration": {"path": "docs/portfolio-study.md", "sha256": sha, "commit": PREREG_COMMIT},
            "signals": [SIGNAL_FIRST, SIGNAL_LAST], "months": len(signals), "stocks_with_prices": len(stocks),
            "universe_limit": u.get("limit")}
    res = {"provenance": prov, "u2": results["u2"], "u1": results["u1"], "rules": rules, "verdict": verdict(rules, smoke),
           "u1_rules_for_confirmation_only": rules_u1, "p1_earnings_share": earn, "sec_earnings_stats": sec_stats,
           "coverage_by_year": coverage, "survivorship_by_year": surv, "insider": ins_summary,
           "settings": {"top": TOP_N, "keep_rank": KEEP_RANK, "vol_target": VOL_TARGET, "vol_window": VOL_WINDOW,
                        "cost_per_side": COST, "cost_high": COST_HIGH, "placebo": N_PLACEBO, "bootstrap": N_BOOT,
                        "block_months": BLOCK_LEN, "seed": SEED, "u1_top": U1_TOP, "warmup_first_signal": WARMUP_FIRST}}
    write_json(RESULTS_JSON, res)
    monthly.to_csv(MONTHLY_CSV, index=False)
    for uname in ("u2", "u1"):
        for d in DESIGNS:
            f = results[uname][d]["full"]
            r = (rules if uname == "u2" else rules_u1)[d]
            record_trial(f"portfolio-{d}-{uname.upper()}", "portfolio",
                         {"design": d, "universe": uname, "signals": [SIGNAL_FIRST, SIGNAL_LAST], "limit": u.get("limit"),
                          "preregistration": "docs/portfolio-study.md"},
                         f["months_with_holdings"], None, f["ci95"], None, series_path="outputs/portfolio_monthly.csv", smoke=smoke,
                         extra={"metric": "annualized CAPM alpha of monthly net returns vs SPY", "alpha_ann": f["alpha_ann"],
                                "beta": f["beta"], "p_one_sided": f["p_one_sided"], "holm_p": r["holm_p"], "rules": r["rules"],
                                "passed": r["passed"], "report_only": uname == "u1"})
    text = markdown(res)
    if markdown_path:
        with open(markdown_path, "a", encoding="utf-8") as f:
            f.write(text)
    logger.info("Done (%.0fs)\n%s", time.time() - t0, text)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("universe")
    s.add_argument("--limit", type=int, default=None, help="Smoke run: the first N S&P 500 members and N U1 stocks")
    sub.add_parser("prices")
    sub.add_parser("insider")
    s = sub.add_parser("run")
    s.add_argument("--markdown", default=None)
    args = ap.parse_args()
    if args.cmd == "universe":
        cmd_universe(args.limit)
        return 0
    if args.cmd == "prices":
        return cmd_prices()
    if args.cmd == "insider":
        return cmd_insider()
    return cmd_run(args.markdown)


if __name__ == "__main__":
    sys.exit(main())
