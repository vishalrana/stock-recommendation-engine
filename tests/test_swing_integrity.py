"""Swing record integrity (2026-11-28): re-entry while open, the processed-session guard, rebased
levels, late SELLs, idempotent ledger writes, the consistency check and the correction plan."""

import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from datetime import date
from types import SimpleNamespace

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobs.generate_swing_signals import (blocked_until, gap_reason, ledger_key, missed_sessions, processed_sessions,
                                         review_inputs, scan_window, sessions_after, simulate_row)
from scripts.check_swing_ledger import differences, effective, expected
from scripts.correct_swing_records import first_run_end, ledger_redates, plan, replay_book
from scripts.merge_ledger import merge
from scripts import swing_replay_compare as src_cmp
from src.swing.engine import g0_book_state
from src.swing.rules import check_g0
from src.trade_hygiene import SessionCalendar

CAL = SessionCalendar()


class TestReentry(unittest.TestCase):
    def test_an_open_signal_with_a_recent_close_gives_no_new_buy(self):
        # 2026-11-02 on: a pair with an open signal and a closed one in the last 30 days was re-issued nightly
        busy = blocked_until({("T", "GSL")}, [{"sleeve": "T", "ticker": "GSL", "exit_date": "2026-10-15"}], CAL)
        self.assertEqual(busy["T"]["GSL"], date.max)
        d = date(2026, 11, 10)
        open_keys, cooldowns = g0_book_state(busy["T"], "T", "GSL", d)
        ok, why = check_g0("GSL", "T", d, True, False, open_keys, cooldowns, [], CAL)
        self.assertFalse(ok)
        self.assertEqual(why, "Open signal already active")

    def test_the_latest_exit_sets_the_cooldown(self):
        closes = [{"sleeve": "P", "ticker": "HUM", "exit_date": "2026-11-25"}, {"sleeve": "P", "ticker": "HUM", "exit_date": "2026-10-30"}]
        busy = blocked_until(set(), closes, CAL)
        self.assertEqual(busy["P"]["HUM"], CAL.shift(date(2026, 11, 25), 11))   # not the last row's


class TestProcessedGuard(unittest.TestCase):
    def rows(self, **processed):
        return {sl: {"details": {"last_session": "2026-11-25", "stale": False,
                                 **({"processed_session": processed[sl]} if sl in processed else {})}}
                for sl in ("T", "E", "N", "P", "I")}

    def test_a_rerun_of_a_processed_session_issues_nothing_but_a_skipped_sleeve_decides_it(self):
        last = date(2026, 11, 25)                                   # Thanksgiving: no new session on 11-27
        job_last, own = processed_sessions(self.rows(T="2026-11-25", I="2026-11-24"))
        self.assertIsNone(scan_window(own["T"], job_last, last))                  # T scanned 11-25 already
        self.assertIsNone(scan_window(own["E"], job_last, last))                  # rows before the marker: the job's session
        self.assertEqual(scan_window(own["I"], job_last, last), (last, True))     # I was skipped: decides 11-25, late
        self.assertEqual(missed_sessions(own["I"], last, CAL), [])                # nothing between 11-24 and 11-25

    def test_buys_only_for_the_latest_session_and_gaps_for_the_ones_missed(self):
        """D7 (2026-12-07): a lagging sleeve no longer catches up BUYs; its missed sessions get GAP lines."""
        job_last, own = processed_sessions(self.rows(I="2026-11-20"))
        last = date(2026, 11, 27)
        self.assertEqual(scan_window(own["T"], job_last, last), (last, False))
        self.assertEqual(scan_window(own["I"], job_last, last), (last, False))
        self.assertEqual(missed_sessions(own["T"], last, CAL), [])                # T decided 11-25; 11-26 was a holiday
        self.assertEqual(missed_sessions(own["I"], last, CAL), [date(2026, 11, 23), date(2026, 11, 24), date(2026, 11, 25)])
        self.assertIn("skipped on the run that processed this session", gap_reason(date(2026, 11, 24), job_last, last, "7"))
        self.assertIn("no run processed this session", gap_reason(date(2026, 11, 26), job_last, last, "7"))
        self.assertEqual(missed_sessions(None, last, CAL), [])                    # a first run records nothing


class TestDecisionLines(unittest.TestCase):
    """SCAN and GAP lines record decisions, never signals: one line per (session, action, sleeve), and invisible to
    the consistency check and the correction plan."""

    def test_markers_are_written_once_and_never_counted(self):
        from src.swing import ledger as led
        with tempfile.TemporaryDirectory() as tmp:
            new, branch = os.path.join(tmp, "new"), os.path.join(tmp, "branch")
            with unittest.mock.patch.object(led, "LEDGER_DIR", new):
                for _ in range(2):                                            # a re-run writes them again
                    led.record_marker(date(2026, 12, 3), "GAP", "T", "11", reason="stale run")
                    led.record_marker(date(2026, 12, 4), "SCAN", "T", "11", decided_at="2026-12-05T01:40:00+00:00",
                                      signals=1, issued=1)
                led.record_ledger_entry(date(2026, 12, 4), "BUY", "AAA", "T", 10.0, signal_date=date(2026, 12, 4))
                with self.assertRaises(ValueError):
                    led.record_marker(date(2026, 12, 4), "BUY", "T", "11")
            self.assertEqual(merge(new, branch), {"appended": 3, "skipped": 2})
            events = [json.loads(x) for f in sorted(os.listdir(branch)) for x in open(os.path.join(branch, f))]
        self.assertEqual(sorted(e["action"] for e in events), ["BUY", "GAP", "SCAN"])
        exp = expected([{"status": "open", "sleeve": "T", "ticker": "AAA", "signal_date": "2026-12-04"}])
        self.assertEqual(differences(exp, effective(events)), [])            # only the BUY counts


def utc(s):
    from datetime import datetime, timezone
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


class TestAttemptsAndTheNextOpen(unittest.TestCase):
    """D9: a later attempt stops before any download once every sleeve decided the session. D10: after the
    session's next open nothing is decided; undecided sleeves get GAP lines instead."""

    def test_a_run_at_14_00_decides_and_one_at_15_00_records_the_gap(self):
        from jobs.generate_swing_signals import SLEEVES, after_open_gaps, open_gap_reason
        from src.utils.market_date import next_open_utc
        s = date(2026, 12, 7)                                                  # Monday; Tuesday opens 14:30 UTC
        own = dict({sl: date(2026, 12, 4) for sl in SLEEVES}, T=s, I=date(2026, 12, 3))   # T decided; I missed Friday
        self.assertIsNone(after_open_gaps(own, s, utc("2026-12-08T14:00"), CAL))
        self.assertEqual(after_open_gaps(own, s, utc("2026-12-08T15:00"), CAL),
                         {"E": [s], "N": [s], "P": [s], "I": [date(2026, 12, 4), s]})
        self.assertIn("next open (2026-12-08 14:30 UTC) had passed when run 77",
                      open_gap_reason(s, next_open_utc(s), "77"))
        # Summer time (the open is 13:30 UTC) and an early close (Fri 2026-11-27: Monday's open still decides)
        self.assertIsNotNone(after_open_gaps({"T": None}, date(2027, 3, 15), utc("2027-03-16T13:45"), CAL))
        self.assertIsNone(after_open_gaps({"T": None}, date(2027, 3, 15), utc("2027-03-16T13:29"), CAL))
        self.assertIsNone(after_open_gaps({"T": None}, date(2026, 11, 27), utc("2026-11-30T14:29"), CAL))
        self.assertEqual(after_open_gaps({"T": None}, date(2026, 11, 27), utc("2026-11-30T14:30"), CAL),
                         {"T": [date(2026, 11, 27)]})

    def test_a_later_attempt_stops_before_the_price_and_sec_loads(self):
        import jobs.generate_swing_signals as job
        from src.swing import live
        s = date(2026, 12, 7)
        status = {sl: {"sleeve": sl, "details": {"last_session": "2026-12-07", "processed_session": "2026-12-07"}}
                  for sl in job.SLEEVES}

        def rows(_client, table, **_):
            return list(status.values()) if table == "swing_sleeve_status" else []

        def run():
            with tempfile.TemporaryDirectory() as tmp, \
                    unittest.mock.patch.dict(os.environ, {"GITHUB_OUTPUT": os.path.join(tmp, "out")}), \
                    unittest.mock.patch.object(sys, "argv", ["generate_swing_signals.py"]), \
                    unittest.mock.patch.object(job, "load_config", return_value=({sl: {"status": "SHADOW"} for sl in job.SLEEVES}, {})), \
                    unittest.mock.patch.object(job, "client_or_none", return_value=object()), \
                    unittest.mock.patch.object(job, "fetch_rows", side_effect=rows), \
                    unittest.mock.patch.object(live, "latest_completed_session", return_value=s), \
                    unittest.mock.patch.object(live, "update_live_prices", side_effect=RuntimeError("prices loaded")):
                rc = job.main()
                return rc, open(os.path.join(tmp, "out")).read()

        self.assertEqual(run(), (0, "skipped=true\n"))
        status["I"]["details"]["processed_session"] = "2026-12-04"          # one sleeve still to decide: carry on
        with self.assertRaisesRegex(RuntimeError, "prices loaded"):
            run()


def asset(lows, closes):
    idx = pd.bdate_range("2026-11-02", periods=len(closes))
    c = np.array(closes, float)
    a = SimpleNamespace(index=idx, c=c, reactions=[])
    a.pos = lambda d: int(idx.get_loc(pd.Timestamp(d))) if pd.Timestamp(d) in idx else None
    a.locked_array = lambda: np.zeros(len(c), bool)
    a.bars = lambda: pd.DataFrame({"TR_OPEN": c, "TR_HIGH": c * 1.01, "TR_LOW": np.array(lows, float), "TR_CLOSE": c,
                                   "SMA5": c}, index=idx)
    spy = {d.date(): 400.0 for d in idx}                     # SwingContext holds SPY as {date: price}
    return a, SimpleNamespace(spy_open=spy, spy_close=spy), idx


class TestRebase(unittest.TestCase):
    def test_a_refetched_history_no_longer_stops_out_on_the_old_basis(self):
        # Issued at 100 with stop 97; a later dividend re-adjusts the history by 0.97, so the old-basis stop sits
        # at the bars' entry level. The rebased stop (94.09) does not trigger.
        closes = [100 * 0.97] * 8
        a, ctx, idx = asset([c * 0.995 for c in closes], closes)
        row = {"ticker": "PSTL", "sleeve": "T", "signal_date": str(idx[0].date()), "stop_loss": 97.0, "target": 130.0,
               "entry_signal_close": 100.0, "beta": 1.0}
        tr, ratio = simulate_row(row, a, ctx)
        self.assertAlmostEqual(ratio, 0.97)
        self.assertTrue(tr is None or tr.exit_date is None)           # still open (None: no exit before the data ends)
        tr0, _ = simulate_row(dict(row, entry_signal_close=97.0), a, ctx)   # no rebase: the false stop
        self.assertEqual(tr0.exit_reason, "stop")

    def test_review_inputs_mark_open_signals_and_skip_voided(self):
        closes = [97.0] * 8
        a, ctx, idx = asset([c * 0.995 for c in closes], closes)
        a.o, a.atr = a.c, a.c * 0.02
        ctx.tickers = {"PSTL": a}
        row = {"id": 1, "ticker": "PSTL", "sleeve": "T", "signal_date": str(idx[0].date()), "stop_loss": 97.0,
               "target": 130.0, "entry_signal_close": 100.0, "beta": 1.0, "status": "open"}
        rows, marks, medians = review_inputs([row, dict(row, id=2, status="void"), dict(row, id=3, ticker="NONE")], ctx)
        self.assertEqual([(r["id"], r["status"]) for r in rows], [(1, "open")])
        self.assertAlmostEqual(marks[1], -0.2)          # flat price and SPY: both sides' cost only
        self.assertEqual(medians, {})                   # no closed signal, no placebo

    def test_late_sells_count_sessions(self):
        self.assertEqual(sessions_after(date(2026, 10, 19), date(2026, 11, 13), CAL), 19)
        self.assertEqual(sessions_after(date(2026, 11, 25), date(2026, 11, 25), CAL), 0)


class TestLedger(unittest.TestCase):
    def test_merge_writes_each_event_once(self):
        buy = {"timestamp": "2026-11-27T10:08:13+00:00", "session_date": "2026-11-25", "action": "BUY", "ticker": "COHR",
               "sleeve": "T", "signal_date": "2026-11-25", "price": 1.0}
        with tempfile.TemporaryDirectory() as d:
            new, branch = os.path.join(d, "new"), os.path.join(d, "branch")
            os.makedirs(new)
            os.makedirs(branch)
            with open(os.path.join(branch, "2026-11-25.jsonl"), "w") as f:     # an older line: no signal_date
                f.write(json.dumps(dict(buy, timestamp="2026-11-26T09:58:00+00:00", signal_date=None)) + "\n")
            with open(os.path.join(new, "2026-11-25.jsonl"), "w") as f:
                f.write(json.dumps(buy) + "\n" + json.dumps(buy) + "\n" + json.dumps(dict(buy, ticker="FISI")) + "\n")
            self.assertEqual(merge(new, branch), {"appended": 1, "skipped": 2})
            self.assertEqual(merge(new, branch), {"appended": 0, "skipped": 3})      # idempotent
        self.assertEqual(ledger_key("2026-11-20", "SELL", "T", "GSL"), ("2026-11-20", "SELL", "T", "GSL", None))

    def test_consistency_counts_corrections(self):
        sigs = [{"sleeve": "T", "ticker": "A", "signal_date": "2026-11-02", "status": "closed", "exit_date": "2026-11-05"},
                {"sleeve": "T", "ticker": "A", "signal_date": "2026-11-03", "status": "void", "exit_date": "2026-11-06"},
                {"sleeve": "T", "ticker": "B", "signal_date": "2026-11-02", "status": "open", "exit_date": None}]
        ev = [{"action": "BUY", "sleeve": "T", "ticker": "A", "session_date": "2026-11-02"},
              {"action": "BUY", "sleeve": "T", "ticker": "A", "session_date": "2026-11-03"},
              {"action": "SELL", "sleeve": "T", "ticker": "A", "session_date": "2026-11-04"},
              {"action": "SELL", "sleeve": "T", "ticker": "A", "session_date": "2026-11-06"},
              {"action": "BUY", "sleeve": "T", "ticker": "B", "session_date": "2026-11-02"},
              {"action": "BUY", "sleeve": "T", "ticker": "B", "session_date": "2026-11-02"},
              {"action": "SELL", "sleeve": "T", "ticker": "B", "session_date": "2026-11-04"}]
        self.assertEqual(len(differences(expected(sigs), effective(ev))), 6)
        fixes = [{"action": "CORRECTION", "change": "void", "target": {"sleeve": "T", "ticker": "A", "signal_date": "2026-11-03", "exit_session": "2026-11-06"}},
                 {"action": "CORRECTION", "change": "exit_changed", "target": {"sleeve": "T", "ticker": "A", "signal_date": "2026-11-02", "exit_session": "2026-11-04"},
                  "new": {"exit_session": "2026-11-05"}},
                 {"action": "CORRECTION", "change": "duplicate", "target": {"sleeve": "T", "ticker": "B", "action": "BUY", "session_date": "2026-11-02", "extra": 1}},
                 {"action": "CORRECTION", "change": "reopen", "target": {"sleeve": "T", "ticker": "B", "signal_date": "2026-11-02", "exit_session": "2026-11-04"}}]
        self.assertEqual(differences(expected(sigs), effective(ev + fixes)), [])


def sig(i, signal_date, status="open", exit_date=None, reason=None, ticker="GSL"):
    return {"id": i, "sleeve": "T", "ticker": ticker, "signal_date": signal_date, "status": status, "exit_date": exit_date,
            "exit_reason": reason, "exit_price": 1.0, "entry_signal_close": 1.0, "created_at": signal_date}


class TestPlan(unittest.TestCase):
    def test_book_replay_voids_reentries_and_reopens_a_false_stop(self):
        rows = [sig(1, "2026-10-15", "closed", "2026-11-05", "stop"),      # the false stop, logged 11-21
                sig(2, "2026-11-10"), sig(3, "2026-11-11", "closed", "2026-11-20", "stop"),
                sig(4, "2026-10-01", "closed", "2026-10-02", "target", ticker="KDP"), sig(5, "2026-10-08", ticker="KDP"),
                sig(6, "2026-10-20", ticker="KDP")]
        out = replay_book(rows, {1: {"open": True, "ratio": 0.98}}, CAL)
        ch = {c["id"]: c["change"] for c in out["corrections"]}
        # 2 and 3 were issued while 1 (reopened) is open; 5 inside KDP's cooldown; 6 after it ends (10-19)
        self.assertEqual(ch, {1: "reopen", 2: "void", 3: "void", 5: "void"})
        self.assertIn("cooldown", next(c["reason"] for c in out["corrections"] if c["id"] == 5))
        self.assertEqual(next(c for c in out["corrections"] if c["id"] == 3)["target"]["exit_session"], "2026-11-20")

    def test_a_kept_signal_after_the_cooldown_stays(self):
        rows = [sig(4, "2026-10-01", "closed", "2026-10-02", "target", ticker="KDP"), sig(6, "2026-10-20", ticker="KDP")]
        self.assertEqual(replay_book(rows, {}, CAL)["corrections"], [])

    def test_late_buys_are_those_of_a_later_run(self):
        ev = [{"action": "BUY", "session_date": "2026-11-25", "timestamp": t} for t in
              ("2026-11-26T09:57:00+00:00", "2026-11-26T10:02:00+00:00", "2026-11-27T10:08:13+00:00")]
        self.assertEqual(first_run_end(ev)["2026-11-25"].isoformat(), "2026-11-26T10:02:00+00:00")

    def test_redating_matches_one_line_per_row(self):
        ev = [{"action": "SELL", "sleeve": "T", "ticker": "GSL", "session_date": d, "timestamp": t, "price": p}
              for d, t, p in (("2026-11-05", "2026-11-21T08:49:01+00:00", 38.3584), ("2026-11-19", "2026-11-21T08:50:47+00:00", 39.6519),
                              ("2026-11-20", "2026-11-21T08:50:41+00:00", 38.909))]
        led = [{"id": i, "action": "SELL", "sleeve": "T", "ticker": "GSL", "session_date": "2026-11-20", "created_at": t, "price": p}
               for i, t, p in ((1, "2026-11-21T08:48:36+00:00", 38.35840), (2, "2026-11-21T08:48:36+00:00", 39.65190),
                               (3, "2026-11-21T08:48:36+00:00", 38.90900))]
        self.assertEqual({x["ledger_id"]: x["session_date"] for x in ledger_redates(led, ev)}, {1: "2026-11-05", 2: "2026-11-19"})

    def test_plan_counts_before_and_after(self):
        rows = [sig(1, "2026-11-02"), sig(2, "2026-11-03"), sig(3, "2026-11-04", ticker="ZZZ")]
        ev = [{"action": "BUY", "sleeve": "T", "ticker": r["ticker"], "session_date": r["signal_date"],
               "timestamp": r["signal_date"] + "T09:00:00+00:00", "price": 1.0} for r in rows]
        doc = plan(rows, {}, CAL, ev, [], "1")
        self.assertEqual(doc["counts"]["before"]["pairs_with_several_open"], 1)
        self.assertEqual(doc["counts"]["after"]["pairs_with_several_open"], 0)
        self.assertEqual(doc["counts"]["changes"], {"void": 1})


class TestReplayCompare(unittest.TestCase):
    """scripts/swing_replay_compare.py: book state and causes (report only)."""

    def test_blocked_matches_run_books_open_and_cooldown(self):
        book = {("AAA", "2026-11-02"): {"status": "closed", "exit_date": "2026-11-05", "exit_reason": "stop"},
                ("BBB", "2026-11-02"): {"status": "open", "exit_date": None, "exit_reason": None}}
        self.assertEqual(src_cmp.blocked(book, "AAA", "2026-11-04", CAL), "open (signal 2026-11-02)")
        self.assertIn("cooling down until 2026-11-20", src_cmp.blocked(book, "AAA", "2026-11-19", CAL))   # 11 sessions on
        self.assertIsNone(src_cmp.blocked(book, "AAA", "2026-11-20", CAL))
        self.assertEqual(src_cmp.blocked(book, "BBB", "2026-11-25", CAL), "open (signal 2026-11-02)")
        self.assertIsNone(src_cmp.blocked(book, "BBB", "2026-11-02", CAL))       # only earlier signals block

    def test_replay_only_causes(self):
        live = {("AAA", "2026-11-02"): {"status": "open", "exit_date": None, "exit_reason": None}}
        c = lambda t, s, issued=(), runs=(), sl="T": src_cmp.replay_only_cause(sl, t, s, live, set(issued), list(runs), CAL)
        self.assertTrue(c("AAA", "2026-11-04").startswith("live book: the pair was open"))
        self.assertIn("issued other signals", c("BBB", "2026-11-04", issued=[("T", "2026-11-04")]))
        self.assertEqual(c("BBB", "2026-11-04"), "no scheduled live run processed this session")
        stale = {"run_id": 1, "stale": True, "insider_incomplete": False, "done": True}
        self.assertTrue(c("BBB", "2026-11-04", runs=[stale]).startswith("stale data on the night"))
        ins = dict(stale, stale=False, insider_incomplete=True)
        self.assertTrue(c("BBB", "2026-11-04", runs=[ins], sl="I").startswith("insider data incomplete"))
        self.assertIn("did not trigger it", c("BBB", "2026-11-04", runs=[ins], sl="T"))
        gone = {"run_id": 41178793179, "stale": False, "insider_incomplete": False, "done": False, "log_missing": True}
        self.assertEqual(c("BBB", "2026-10-30", runs=[gone]), "the live run failed before its BUY step (run 41178793179) "
                         "(job failure; its log is no longer available): no BUYs for this session")

    def test_exit_causes(self):
        lv = {"status": "open", "exit_date": None, "exit_reason": None, "pending_exit": None}
        rp = {"status": "closed", "exit_date": "2026-11-20", "exit_reason": "stop"}
        self.assertIn("no exit yet", src_cmp.exit_cause(lv, rp))
        self.assertIn("sells at the next open", src_cmp.exit_cause(dict(lv, pending_exit="time"), rp))
        self.assertIn("does not occur", src_cmp.exit_cause(dict(rp, pending_exit=None), dict(lv, status="open")))
        ne = src_cmp.exit_cause({"status": "closed", "exit_date": "2026-11-18", "exit_reason": "stop"},
                                {"status": "closed", "exit_date": "2026-11-05", "exit_reason": "next_earnings"})
        self.assertTrue(ne.startswith("next-earnings exit: the replay reads today's earnings dates"))


if __name__ == "__main__":
    unittest.main()
