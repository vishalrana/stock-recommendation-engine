"""
Swing replay comparison (report only: nothing is written to Supabase or the ledger)
==================================================================================
Replays each sleeve's book with today's code from an empty book over [start, end] (src/swing/engine.run_book
on the live job's context and data rules; jobs/generate_swing_signals.py --replay-report) and compares it with
the corrected live book (swing_signals, voided signals excluded). Each difference comes with its cause:
  - replay only: the live book held the pair (an earlier signal open or cooling down), or the live job did not
    scan that session for the sleeve (stale data, insider data incomplete, a failed run, no run), or it
    scanned and the night's data did not trigger it;
  - live only: the replay's book held the pair, or today's bars no longer trigger it (no raw trigger, G0's
    reason, or the sleeve's rule);
  - exits: status, exit session and reason on both sides.
Returns are never computed or reported.

  python scripts/swing_replay_compare.py nights --since 2026-10-13 --out outputs/swing_nights.json   (gh CLI)
"""

import argparse
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

COOLDOWN = 11   # a new signal is allowed from the 11th session after the exit (run_book, blocked_until)
Key = Tuple[str, str]   # (ticker, signal date)


def nights(since: str, workflow: str = "swing_signals.yml") -> Dict[str, List[Dict[str, Any]]]:
    """Session -> the scheduled live runs that processed it, read from their logs: stale data, sleeve I's
    insider data, sleeves that had already scanned it, and whether the run reached its end. A run whose log is
    gone (a job-level failure) is dated by the latest completed session at its creation and counts as failed."""
    from datetime import datetime
    from src.utils.market_date import latest_completed_session
    runs = json.loads(subprocess.check_output(["gh", "run", "list", "--workflow", workflow, "--event", "schedule",
                                               "--limit", "300", "--json", "databaseId,createdAt,conclusion,status"]))
    out: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in sorted(runs, key=lambda r: r["createdAt"]):
        if r["createdAt"][:10] < since or r["status"] != "completed":
            continue
        log = subprocess.run(["gh", "run", "view", str(r["databaseId"]), "--log"], capture_output=True, text=True).stdout
        m = re.search(r"Latest completed NYSE session: (\d{4}-\d{2}-\d{2})", log)
        if not m:
            created = datetime.fromisoformat(r["createdAt"].replace("Z", "+00:00"))
            out[latest_completed_session(created).isoformat()].append({
                "run_id": r["databaseId"], "conclusion": r["conclusion"], "stale": False, "insider_incomplete": False,
                "done": False, "log_missing": True, "already_scanned": []})
            continue
        out[m.group(1)].append({
            "run_id": r["databaseId"], "conclusion": r["conclusion"], "stale": "[STALE DATA]" in log,
            "insider_incomplete": ("Sleeve I: insider data incomplete" in log or "Insider data unavailable" in log),
            "done": "Swing signals done:" in log,
            "already_scanned": sorted(set(re.findall(r"Sleeve (\w) already scanned session", log)))})
    return dict(out)


def replay_records(res: Dict[str, Any]) -> Dict[Key, Dict[str, Any]]:
    """run_book's signals: closed (with exit session and reason) or open at the data's end."""
    closed = {(tr.ticker, tr.signal_date.isoformat()): tr for tr in res["trades"]}
    out = {}
    for s in res["signals"]:
        k = (s.ticker, s.signal_date.isoformat())
        tr = closed.get(k)
        out[k] = {"status": "closed" if tr else "open", "exit_date": tr.exit_date.isoformat() if tr else None,
                  "exit_reason": tr.exit_reason if tr else None}
    return out


def live_records(rows: List[Dict[str, Any]], sleeve: str, start: str, end: str) -> Dict[Key, Dict[str, Any]]:
    """The corrected live book of one sleeve (voided signals excluded)."""
    return {(r["ticker"], r["signal_date"]): {"status": r["status"], "exit_date": r.get("exit_date"),
                                              "exit_reason": r.get("exit_reason"), "id": r.get("id"),
                                              "pending_exit": (r.get("details") or {}).get("pending_exit")}
            for r in rows if r["sleeve"] == sleeve and r["status"] != "void" and start <= r["signal_date"] <= end}


def blocked(book: Dict[Key, Dict[str, Any]], ticker: str, s: str, cal) -> Optional[str]:
    """Why the book had no room for (ticker) at session s: an earlier signal still open, or its cooldown."""
    for (t, sd), r in sorted(book.items(), key=lambda kv: kv[0][1]):
        if t != ticker or sd >= s:
            continue
        if r["status"] == "open" or not r.get("exit_date") or r["exit_date"] >= s:
            return f"open (signal {sd})"
        until = cal.shift(date.fromisoformat(r["exit_date"]), COOLDOWN)
        if date.fromisoformat(s) < until:
            return f"cooling down until {until} after the exit of {r['exit_date']} (signal {sd})"
    return None


def replay_only_cause(sleeve: str, ticker: str, s: str, live: Dict[Key, Dict[str, Any]], issued: set,
                      night_runs: List[Dict[str, Any]], cal) -> str:
    b = blocked(live, ticker, s, cal)
    if b:
        return f"live book: the pair was {b}"
    if (sleeve, s) in issued:
        return "the live job scanned this session for the sleeve (it issued other signals); this one did not trigger on the night's data"
    ids = ", ".join(str(r["run_id"]) for r in night_runs)
    if not night_runs:
        return "no scheduled live run processed this session"
    if all(r["stale"] for r in night_runs):
        return f"stale data on the night (run {ids}): no BUYs"
    if sleeve == "I" and all(r["stale"] or r["insider_incomplete"] for r in night_runs):
        return f"insider data incomplete on the night (run {ids}): sleeve I issued nothing"
    if all(not r["done"] for r in night_runs):
        gone = " (job failure; its log is no longer available)" if all(r.get("log_missing") for r in night_runs) else ""
        return f"the live run failed before its BUY step (run {ids}){gone}: no BUYs for this session"
    return f"the live job scanned this session (run {ids}) and issued nothing for the sleeve: the night's data did not trigger it"


def live_only_cause(ctx, sleeve: str, ticker: str, s: str, replay: Dict[Key, Dict[str, Any]],
                    triggers: Dict[Tuple[str, str], Dict[str, Any]]) -> str:
    """Why today's replay does not issue a live signal, checked on today's bars in run_book's order."""
    import pandas as pd
    from src.swing.engine import build_signal, earnings_reactions
    from src.swing.events import detect_insider_clusters_on_date
    from src.swing.rules import check_g0
    b = blocked(replay, ticker, s, ctx.cal)
    if b:
        return f"replay book: the pair was {b}"
    if (s, ticker) not in triggers:
        return "no raw trigger on today's bars (the data changed since the night)"
    extra, ts, d = triggers[(s, ticker)], pd.Timestamp(s), date.fromisoformat(s)
    a = ctx.tickers[ticker]
    i, si = a.pos(ts), ctx.sessions.get_loc(ts)
    if sleeve == "I":
        rows = ctx.insider[ctx.insider["ticker"] == ticker].to_dict("records") if ctx.insider is not None else []
        cl = detect_insider_clusters_on_date(extra["D"], ticker, rows, None)
        if cl is None:
            return "no insider cluster on today's data"
        extra = dict(extra, cluster=cl)
    reactions, _ = earnings_reactions(ctx, ticker, d)
    ok, why = check_g0(ticker, sleeve, d, bool(ctx.members[ticker].iat[si] and ctx.liquid[ticker].iat[si]),
                       a.locked(i), set(), {}, reactions, ctx.cal)
    if not ok:
        note = " (earnings dates known today, including reports filed since the night)" if "arnings" in why else ""
        return f"G0 on today's bars: {why}{note}"
    if build_signal(ctx, sleeve, ticker, ts, extra) is None:
        return "the sleeve's rule fails on today's bars"
    return "triggers on today's bars too; the replay skipped it for another reason"


def exit_cause(lv: Dict[str, Any], rp: Dict[str, Any]) -> str:
    if "next_earnings" in (lv.get("exit_reason"), rp.get("exit_reason")):
        return (f"next-earnings exit: the replay reads today's earnings dates (reports filed since the night) and exits "
                f"{rp['exit_date'] or 'not yet'} ({rp['exit_reason'] or 'open'}); the live book exited "
                f"{lv['exit_date'] or 'not yet'} ({lv['exit_reason'] or 'open'}) on the dates it knew then")
    if lv["status"] == "open" and rp["status"] == "closed":
        return ("the live book decided this exit and sells at the next open" if lv.get("pending_exit") else
                f"the replay exits on {rp['exit_date']} ({rp['exit_reason']}) on today's bars; the live book has no exit yet")
    if lv["status"] == "closed" and rp["status"] == "open":
        return f"the live exit of {lv['exit_date']} ({lv['exit_reason']}) does not occur on today's bars"
    return f"different exit: live {lv['exit_date']} ({lv['exit_reason']}), replay {rp['exit_date']} ({rp['exit_reason']})"


def compare_sleeve(ctx, sleeve: str, rows: List[Dict[str, Any]], res: Dict[str, Any], start: str, end: str,
                   night_map: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
    from src.swing.engine import raw_triggers
    live, replay = live_records(rows, sleeve, start, end), replay_records(res)
    issued = {(r["sleeve"], r["signal_date"]) for r in rows}           # every signal issued live, voided ones too
    triggers = {(ts.date().isoformat(), t): extra for ts, t, extra in raw_triggers(ctx, sleeve)}
    only_replay = [{"ticker": t, "signal_date": sd, "cause": replay_only_cause(sleeve, t, sd, live, issued,
                                                                               night_map.get(sd, []), ctx.cal)}
                   for (t, sd) in sorted(set(replay) - set(live), key=lambda k: (k[1], k[0]))]
    only_live = [{"ticker": t, "signal_date": sd, "cause": live_only_cause(ctx, sleeve, t, sd, replay, triggers)}
                 for (t, sd) in sorted(set(live) - set(replay), key=lambda k: (k[1], k[0]))]
    exits = []
    for k in sorted(set(live) & set(replay), key=lambda k: (k[1], k[0])):
        lv, rp = live[k], replay[k]
        if (lv["status"], lv["exit_date"], lv["exit_reason"]) != (rp["status"], rp["exit_date"], rp["exit_reason"]):
            exits.append({"ticker": k[0], "signal_date": k[1],
                          "live": {x: lv[x] for x in ("status", "exit_date", "exit_reason")},
                          "replay": {x: rp[x] for x in ("status", "exit_date", "exit_reason")},
                          "cause": exit_cause(lv, rp)})
    return {"live_signals": len(live), "replay_signals": len(replay), "in_both": len(set(live) & set(replay)),
            "only_replay": only_replay, "only_live": only_live, "exits_differ": exits, "replay_funnel": res.get("funnel")}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("nights")
    n.add_argument("--since", default="2026-10-13")
    n.add_argument("--out", default=os.path.join(PROJECT_ROOT, "outputs", "swing_nights.json"))
    a = ap.parse_args(argv)
    res = nights(a.since)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(res, open(a.out, "w", encoding="utf-8"), indent=1)
    print(f"{sum(len(v) for v in res.values())} scheduled runs over {len(res)} sessions -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
