"""
Quality study: pooled results and the pass rule (docs/quality-study.md, pre-registered 2026-11-29)
==================================================================================================
combine:   reads the block runs' outputs (outputs/quality_<block>.json and quality_<block>_trades.csv, from
           scripts/validate_backtest_pipeline.py --block), pools each version's ideas over the full window and
           applies the pre-registered pass rule mechanically to Q1, Q2 and Q3 (Q0 is reported only):
             1. at least 100 closed ideas in the full window;
             2. the full-window mean beta-adjusted % > 0 with its 95% CI lower bound > 0 (2,000 signal-month
                block-bootstrap resamples), and its one-sided bootstrap p, Holm-adjusted across Q1-Q3, < 0.05;
             3. the paired difference against the per-idea placebo median > 0 with its CI lower bound > 0;
             4. the mean > 0 in each of B1, B2 and B3;
             5. the full-window mean > 0 at 20 bps per side.
           It never decides on a smoke run, a partial run or fewer than all three blocks.
reference-data / reference: the check that the harness changes leave the 2022-2026 results unchanged. The
           data job downloads run 40205392302's window (2022-10-21 as bar 260, last bar 2026-10-09, before the
           forward test); the harness then runs on it at the commit before the changes (base) and after (head),
           and `reference` requires identical outputs and compares head with run 40205392302's issued ideas.

  python scripts/quality_study.py combine DIR [DIR ...] [--out outputs/quality_study_results.json] [--markdown PATH]
  python scripts/quality_study.py reference-data
  python scripts/quality_study.py reference BASE_DIR HEAD_DIR [--markdown PATH]
"""

import argparse
import glob
import json
import os
import sys
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

BLOCKS = ("B1", "B2", "B3")
CANDIDATES = ("Q1", "Q2", "Q3")
VERSIONS = ("Q0",) + CANDIDATES
MIN_CLOSED = 100
ALPHA = 0.05
COST_20BPS_EXTRA = 0.20            # 20 instead of 10 bps per side: 0.20 percentage points more per idea
REF_FIRST_EVAL = "2022-10-21"      # run 40205392302's first evaluation session (bar 260 of its history)
REF_LAST_BAR = "2026-10-09"        # its last bar, before the forward test (scan dates from 2026-10-19)
REF_TRADES = os.path.join(PROJECT_ROOT, "data", "forward_test", "backtest_40205392302_trades.csv")


TRADE_COLUMNS = ("version", "block", "signal_date", "beta_adjusted_pct", "placebo_median", "exit_reason", "outcome",
                 "half_spread_pct")


def _rows(trades: pd.DataFrame) -> pd.DataFrame:
    return trades[trades["beta_adjusted_pct"].notna()]


def read_trades(path: str) -> pd.DataFrame:
    """A block's trades CSV; an empty book still has the columns the measures read."""
    t = pd.read_csv(path) if os.path.exists(path) and os.path.getsize(path) > 1 else pd.DataFrame()
    for c in TRADE_COLUMNS:
        if c not in t.columns:
            t[c] = pd.Series(dtype=float if c in ("beta_adjusted_pct", "placebo_median", "half_spread_pct") else object)
    return t


def mean_ci_p(values: Sequence[float], months: Sequence[str]) -> Dict[str, Any]:
    """Mean, 95% signal-month block-bootstrap CI and one-sided p of mean > 0 (the harness's functions)."""
    from scripts.validate_backtest_pipeline import block_bootstrap_ci, block_bootstrap_p_gt0
    v, m = np.asarray(values, dtype=float), np.asarray(months)
    if not len(v):
        return {"n": 0, "mean": None, "ci95": None, "p_gt0": None}
    lo, hi = block_bootstrap_ci(v, m, np.mean)
    return {"n": int(len(v)), "mean": round(float(v.mean()), 4), "ci95": None if lo is None else [round(lo, 4), round(hi, 4)],
            "p_gt0": block_bootstrap_p_gt0(v, m)}


def placebo_diff(trades: pd.DataFrame) -> Dict[str, Any]:
    """Paired difference of each idea's beta-adjusted % against its placebo median, with the block-bootstrap CI."""
    r = _rows(trades)
    r = r[r["placebo_median"].notna()] if "placebo_median" in r else r.iloc[0:0]
    out = mean_ci_p((r["beta_adjusted_pct"] - r["placebo_median"]).to_numpy(), r["signal_date"].astype(str).str[:7].to_numpy())
    out.pop("p_gt0", None)
    return out


def version_summary(name: str, docs: Dict[str, Dict], trades: Dict[str, pd.DataFrame],
                    blocks: Sequence[str] = BLOCKS) -> Dict[str, Any]:
    """The pooled window and each block for one version."""
    from src.research.costs import cost_scenarios
    per_block = {}
    for b in blocks:
        t = trades[b]
        r = _rows(t)
        per_block[b] = {"ideas": docs[b]["versions"][name]["issued"], "closed": int(len(t)),
                        "beta_adjusted": mean_ci_p(r["beta_adjusted_pct"], r["signal_date"].astype(str).str[:7]),
                        "placebo_paired_diff": placebo_diff(t)}
    full = pd.concat([trades[b] for b in blocks], ignore_index=True)
    r = _rows(full)
    ba = mean_ci_p(r["beta_adjusted_pct"], r["signal_date"].astype(str).str[:7])
    months = sum(int(docs[b]["metadata"]["signal_months"]) for b in blocks)
    issued = sum(per_block[b]["ideas"] for b in blocks)
    ba_vals = r["beta_adjusted_pct"].to_numpy(dtype=float)
    return {
        "full": {"ideas": issued, "closed": int(len(full)), "ideas_a_month": round(issued / months, 3) if months else None,
                 "beta_adjusted": ba, "placebo_paired_diff": placebo_diff(full),
                 "mean_beta_adjusted_pct_20bps": round(ba["mean"] - COST_20BPS_EXTRA, 4) if ba["mean"] is not None else None,
                 "exits_by_type": dict(Counter(full["exit_reason"].astype(str))) if len(full) else {},
                 "outcomes": dict(Counter(full["outcome"].astype(str))) if len(full) else {},
                 "left_tail": {"p05_beta_adjusted_pct": round(float(np.percentile(ba_vals, 5)), 3) if len(ba_vals) else None,
                               "worst_beta_adjusted_pct": round(float(ba_vals.min()), 3) if len(ba_vals) else None},
                 "break_even_bps_per_side": cost_scenarios(r.to_dict("records")).get("break_even_bps_per_side") if len(r) else None},
        "blocks": per_block,
    }


def apply_rules(summary: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """The pre-registered pass rule, mechanically (docs/quality-study.md)."""
    from src.research.stats import holm
    p = [summary[v]["full"]["beta_adjusted"]["p_gt0"] for v in CANDIDATES]
    adj = holm([x if x is not None else 1.0 for x in p])
    out = {}
    for v, a in zip(CANDIDATES, adj):
        f = summary[v]["full"]
        ba, pl = f["beta_adjusted"], f["placebo_paired_diff"]
        blocks = [summary[v]["blocks"][b]["beta_adjusted"]["mean"] for b in BLOCKS]
        rules = {
            "1_at_least_100_closed": f["closed"] >= MIN_CLOSED,
            "2_mean_ci_and_holm": bool(ba["mean"] is not None and ba["mean"] > 0 and ba["ci95"] and ba["ci95"][0] > 0 and a < ALPHA),
            "3_placebo_paired_diff": bool(pl["mean"] is not None and pl["mean"] > 0 and pl["ci95"] and pl["ci95"][0] > 0),
            "4_every_block_above_0": all(x is not None and x > 0 for x in blocks),
            "5_above_0_at_20bps": bool(f["mean_beta_adjusted_pct_20bps"] is not None and f["mean_beta_adjusted_pct_20bps"] > 0),
        }
        out[v] = {"holm_adjusted_p": round(a, 4), "rules": rules, "passes": all(rules.values())}
    return out


def refusal(docs: Dict[str, Dict]) -> List[str]:
    """Reasons the inputs cannot decide anything: a missing block, a smoke or limited run, mixed code or runs."""
    why = [f"block {b} missing" for b in BLOCKS if b not in docs]
    for b, d in docs.items():
        m = d["metadata"]
        if m.get("smoke") or m.get("limit"):
            why.append(f"block {b} is a smoke run (limit {m.get('limit')})")
        if not m.get("run_id"):
            why.append(f"block {b} has no GitHub Actions run id")
        missing = [v for v in VERSIONS if v not in d["versions"]]
        if missing:
            why.append(f"block {b} lacks versions {missing}")
    if len({d["metadata"].get("git_sha") for d in docs.values()}) > 1:
        why.append("blocks come from different commits")
    if len({d["metadata"].get("run_id") for d in docs.values()}) > 1:
        why.append("blocks come from different workflow runs")
    return why


def combine(dirs: List[str]) -> Dict[str, Any]:
    docs, trades = {}, {}
    for d in dirs:
        for path in glob.glob(os.path.join(d, "**", "quality_B*.json"), recursive=True):
            doc = json.load(open(path, encoding="utf-8"))
            b = doc["metadata"]["block"]
            docs[b] = doc
            trades[b] = read_trades(path[:-5] + "_trades.csv")
    why = refusal(docs)
    present = [b for b in BLOCKS if b in docs]
    out: Dict[str, Any] = {"blocks": {b: {k: docs[b]["metadata"].get(k) for k in
                                          ("signals", "data", "run_id", "git_sha", "smoke", "limit", "evidence",
                                           "evaluation_sessions", "signal_months", "universe")} for b in present},
                           "coverage_by_year": {y: c for b in present for y, c in docs[b]["coverage_by_year"].items()},
                           "vix_override_sessions": {b: len(docs[b]["metadata"].get("vix_override_sessions") or []) for b in present},
                           "refused": why}
    by_version = {}
    for v in VERSIONS:
        if all(v in docs[b]["versions"] for b in present):
            by_version[v] = version_summary(v, docs, {b: trades[b][trades[b]["version"] == v] for b in present}, present)
    out["versions"] = by_version   # computed for a smoke or partial run too, but never decided on
    if why:
        out["verdict"] = "NO DECISION: " + "; ".join(why)
        return out
    out["rules"] = apply_rules(by_version)
    passed = [v for v in CANDIDATES if out["rules"][v]["passes"]]
    out["passed"] = passed
    out["verdict"] = (f"{', '.join(passed)} pass the pre-registered rule. Nothing goes live; the next step is the user's decision. "
                      "A pass is weak evidence: survivorship flatters these results." if passed else
                      "No version passes: Ideas profit research ends. The engine stays a screener, with no further tuning "
                      "for profit on US data. The forward test and its reviews continue unchanged.")
    return out


def _fmt(x: Optional[Dict[str, Any]]) -> str:
    if not x or x.get("mean") is None:
        return "n/a"
    ci = x.get("ci95")
    return f"{x['mean']:+.3f}" + (f" ({ci[0]:+.3f} to {ci[1]:+.3f})" if ci else "")


def markdown(res: Dict[str, Any]) -> str:
    L = ["### Quality study (docs/quality-study.md)", ""]
    if res.get("refused"):
        L += [f"**{res['verdict']}**", ""]
    L += ["| Version | Window | Ideas | Closed | Mean beta-adj %/idea (95% CI) | Placebo paired diff (95% CI) | "
          "Holm p | Mean at 20 bps | Rules 1-5 |", "|---|---|---|---|---|---|---|---|---|"]
    for v, s in res["versions"].items():
        r = (res.get("rules") or {}).get(v)
        f = s["full"]
        rules = (" ".join(("pass" if ok else "FAIL") for ok in r["rules"].values()) if r else
                 "reported only" if v == "Q0" else "not decided")
        raw_p = f["beta_adjusted"]["p_gt0"]
        L.append(f"| {v} | full | {f['ideas']} | {f['closed']} | {_fmt(f['beta_adjusted'])} | {_fmt(f['placebo_paired_diff'])} | "
                 f"{r['holm_adjusted_p'] if r else ('raw ' + str(round(raw_p, 4)) if raw_p is not None else 'n/a')} | "
                 f"{f['mean_beta_adjusted_pct_20bps']} | {rules} |")
        for b, x in s["blocks"].items():
            L.append(f"| {v} | {b} | {x['ideas']} | {x['closed']} | {_fmt(x['beta_adjusted'])} | {_fmt(x['placebo_paired_diff'])} | | | |")
    L += ["", f"**Verdict:** {res['verdict']}", "", "| Year | Stocks with prices | Stock setups | Known earnings date % | "
          "Unknown-date rejections (unknown / SEC unavailable) | S&P 500 member-days with no bar % |", "|---|---|---|---|---|---|"]
    for y, c in sorted(res["coverage_by_year"].items()):
        u = c.get("unknown_date_rejections") or {}
        L.append(f"| {y} | {c['stocks_with_prices']} | {c['stock_setups']} | {c['setups_with_known_earnings_date_pct']} | "
                 f"{u.get('earnings_unknown_blocked', 0)} / {u.get('earnings_sec_unavailable_blocked', 0)} | "
                 f"{c['survivorship_missing_member_days_pct']} |")
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------------------- reference check (2022-2026)
def reference_data() -> Dict[str, Any]:
    """Run 40205392302's window into data/backtest_history (both commits read these files), with SEC filings."""
    import scripts.validate_backtest_pipeline as h
    from jobs.strategies.sector_rotation import SECTOR_ETFS
    from src.utils.market_date import nyse_busdaycal
    start = str(np.busday_offset(REF_FIRST_EVAL, -h.WARMUP_BARS, roll="backward", busdaycal=nyse_busdaycal()))
    end = str(np.busday_offset(REF_LAST_BAR, 1, roll="forward", busdaycal=nyse_busdaycal()))   # yfinance end is exclusive
    stocks, etfs = h.production_universe()
    raw = h.load_history(stocks + etfs + ["SPY"], refresh=True, start=start, end=end)
    # A ticker Yahoo returned nothing for gets an empty file, so neither run downloads it on its own (with the
    # default 5-year period, which would differ between the runs and reach into the forward test)
    empty = pd.DataFrame(columns=["OPEN", "HIGH", "LOW", "CLOSE", "VOLUME", "SPLIT"], dtype=float,
                         index=pd.DatetimeIndex([], name="Date"))
    stubs = [t for t in stocks + etfs + ["SPY"] if not os.path.exists(os.path.join(h.BACKTEST_DATA_DIR, f"{t}.parquet"))]
    for t in stubs:
        empty.to_parquet(os.path.join(h.BACKTEST_DATA_DIR, f"{t}.parquet"))
    spy = raw["SPY"].dropna(subset=["CLOSE"]).sort_index()
    first_eval, last = spy.index[h.WARMUP_BARS].date().isoformat(), spy.index[-1].date().isoformat()
    if (first_eval, last) != (REF_FIRST_EVAL, REF_LAST_BAR):
        raise RuntimeError(f"Reference window {first_eval}..{last}, not run 40205392302's {REF_FIRST_EVAL}..{REF_LAST_BAR}")
    sec = h.load_sec_events(sorted(t for t in raw if t != "SPY" and t not in SECTOR_ETFS), spy.index[-1].date())
    return {"start": start, "end_exclusive": end, "first_eval": first_eval, "last_bar": last, "tickers": len(raw),
            "universe_stocks": len(stocks), "empty_stubs": len(stubs), "sec": sec["stats"] if sec else None}


def reference(base_dir: str, head_dir: str) -> Dict[str, Any]:
    """Base and head must match exactly; head is then compared with run 40205392302's issued ideas."""
    def load(d):
        s = json.load(open(os.path.join(d, "production_backtest_summary_production_universe.json"), encoding="utf-8"))
        t = pd.read_csv(os.path.join(d, "production_backtest_trades_production_universe.csv"))
        return s, t.sort_values(["signal_date", "ticker", "strategy"]).reset_index(drop=True)
    (sb, tb), (sh, th) = load(base_dir), load(head_dir)
    same_trades = tb.round(6).equals(th.round(6))
    keys = ("all_trades", "by_strategy", "by_regime", "left_tail", "cost_scenarios", "survivorship_gauge")
    same_stats = all(sb.get(k) == sh.get(k) for k in keys) and sb["metadata"]["funnel"] == sh["metadata"]["funnel"]
    ref = pd.read_csv(REF_TRADES)
    k = ["ticker", "signal_date", "strategy"]
    m = th.merge(ref, on=k, suffixes=("_head", "_ref"))
    out = {"base_equals_head": bool(same_trades and same_stats), "trades_equal": bool(same_trades), "stats_equal": bool(same_stats),
           "head": {"evaluation_window": sh["metadata"]["evaluation_window"], "issued": sh["metadata"]["funnel"].get("issued"),
                    "closed": int(len(th)), "mean_beta_adjusted_pct": sh["all_trades"].get("mean_beta_adjusted_pct"),
                    "ci95": sh["all_trades"].get("beta_adjusted_ci95_block_bootstrap")},
           "run_40205392302": {"evaluation_window": ["2022-10-21", "2026-10-09"], "issued": 1640, "closed": int(len(ref)),
                               "mean_beta_adjusted_pct": round(float(ref["beta_adjusted_pct"].mean()), 3), "ci95": [-1.393, -0.224]},
           "matched_ideas": int(len(m)), "matched_share_of_run_pct": round(100.0 * len(m) / len(ref), 2),
           "matched_mean_beta_adjusted_pct": {"head": round(float(m["beta_adjusted_pct_head"].mean()), 4) if len(m) else None,
                                              "run_40205392302": round(float(m["beta_adjusted_pct_ref"].mean()), 4) if len(m) else None},
           "matched_identical_returns": int((m["beta_adjusted_pct_head"].round(4) == m["beta_adjusted_pct_ref"].round(4)).sum())}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("combine")
    c.add_argument("dirs", nargs="+")
    c.add_argument("--out", default=os.path.join(PROJECT_ROOT, "outputs", "quality_study_results.json"))
    c.add_argument("--markdown", default=None)
    sub.add_parser("reference-data")
    r = sub.add_parser("reference")
    r.add_argument("base_dir")
    r.add_argument("head_dir")
    r.add_argument("--markdown", default=None)
    a = ap.parse_args(argv)
    if a.cmd == "reference-data":
        print(json.dumps(reference_data(), indent=2, default=str))
        return 0
    if a.cmd == "reference":
        res = reference(a.base_dir, a.head_dir)
        text = "### Reference check (2022-2026, run 40205392302's window)\n\n```\n" + json.dumps(res, indent=2) + "\n```\n"
        print(text)
        if a.markdown:
            open(a.markdown, "a", encoding="utf-8").write(text)
        return 0 if res["base_equals_head"] else 1    # STOP rule: a harness change altered a 2022-2026 result
    res = combine(a.dirs)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(res, open(a.out, "w", encoding="utf-8"), indent=2, default=str)
    text = markdown(res)
    print(text)
    if a.markdown:
        open(a.markdown, "a", encoding="utf-8").write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
