"""Workflow health check (scripts/workflow_health.py): cron slots, states, weekly runs, and the last 10 sessions:
unrecorded misses fail, recorded gaps and late sessions warn, the token expiry warns."""

import datetime as dt
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scripts.workflow_health as wh

UTC = dt.timezone.utc


def T(s):
    return dt.datetime.fromisoformat(s).replace(tzinfo=UTC)


class FakeGitHub:
    def __init__(self, workflows=(), runs=None, jobs=None):
        self._workflows, self._runs, self._jobs = list(workflows), runs or {}, jobs or {}
        self.enabled = []

    def workflows(self):
        return self._workflows

    def runs(self, workflow, since):
        return [r for r in self._runs.get(workflow, []) if wh._ts(r["created_at"]) >= since]

    def jobs(self, run_id):
        return self._jobs.get(run_id, [])

    def put(self, path):
        self.enabled.append(path)


def run(i, created, event="schedule", conclusion="success", started=None, updated=None):
    return {"id": i, "event": event, "created_at": created, "run_started_at": started or created,
            "updated_at": updated or created, "conclusion": conclusion}


SCHEDULED = {"nightly_scan.yml": ["0 1 * * 2-6", "0 4 * * 2-6"], "swing_signals.yml": ["20 1 * * 2-6"],
             "parity_replay.yml": ["0 12 * * 6"], "refresh_earnings.yml": ["0 12 * * 0"],
             "price_refresh_timing.yml": ["0 12 * * 0"]}


class TestCron(unittest.TestCase):
    def test_last_fire(self):
        self.assertEqual(wh.last_fire("0 12 * * 6", T("2026-11-29T14:07")), T("2026-11-28T12:00"))   # Sun -> Sat
        self.assertEqual(wh.last_fire("0 1 * * 2-6", T("2026-11-28T00:30")), T("2026-11-27T01:00"))  # before Sat's slot
        self.assertEqual(wh.last_fire("20 1 * * 2-6", T("2026-11-30T14:07")), T("2026-11-28T01:20"))  # Mon -> Sat
        self.assertEqual(wh.last_fire("0 12 * * 0", T("2026-11-29T12:00")), T("2026-11-29T12:00"))    # on the minute
        self.assertEqual(wh.last_fire("7 14 * * *", T("2026-11-29T14:06")), T("2026-11-28T14:07"))

    def test_every_repo_cron_parses(self):
        found = wh.crons()
        self.assertTrue({"nightly_scan.yml", "swing_signals.yml", "parity_replay.yml"} <= set(found))
        for name, cs in found.items():
            for c in cs:
                wh.last_fire(c, T("2026-11-28T14:07"))


class TestStates(unittest.TestCase):
    def test_inactivity_is_undone_and_reported_manual_is_only_reported(self):
        gh = FakeGitHub(workflows=[
            {"id": 1, "path": ".github/workflows/nightly_scan.yml", "state": "disabled_inactivity"},
            {"id": 2, "path": ".github/workflows/parity_replay.yml", "state": "disabled_manually"},
            {"id": 3, "path": ".github/workflows/swing_signals.yml", "state": "active"}])
        fails = wh.check_states(gh, {k: SCHEDULED[k] for k in ("nightly_scan.yml", "parity_replay.yml",
                                                                 "swing_signals.yml", "refresh_earnings.yml")})
        self.assertEqual(gh.enabled, ["/actions/workflows/1/enable"])               # never the manual one
        self.assertEqual(len(fails), 3)
        self.assertTrue(any("re-enabled" in f and "nightly_scan" in f for f in fails))
        self.assertTrue(any("disabled_manually" in f and "not re-enabled" in f for f in fails))
        self.assertTrue(any("refresh_earnings.yml: not registered" in f for f in fails))


class TestWeekly(unittest.TestCase):
    def test_a_missed_saturday_replay_fails_on_sunday(self):
        ok = {"refresh_earnings.yml": [run(5, "2026-11-22T18:53:00Z")],
              "price_refresh_timing.yml": [run(6, "2026-11-22T19:18:00Z")]}
        gh = FakeGitHub(runs=dict(ok, **{"parity_replay.yml": []}))
        fails = wh.check_weekly(gh, SCHEDULED, T("2026-11-29T14:07"))
        self.assertEqual(fails, ["parity_replay.yml: no run since its Sat 2026-11-28 12:00 UTC slot"])
        gh = FakeGitHub(runs=dict(ok, **{"parity_replay.yml": [run(7, "2026-11-28T17:30:00Z")]}))
        self.assertEqual(wh.check_weekly(gh, SCHEDULED, T("2026-11-29T14:07")), [])
        gh = FakeGitHub(runs=dict(ok, **{"parity_replay.yml": [run(7, "2026-11-28T17:30:00Z", conclusion="cancelled")]}))
        self.assertEqual(len(wh.check_weekly(gh, SCHEDULED, T("2026-11-29T14:07"))), 1)   # a cancelled run did nothing
        # Saturday's check, two hours after the slot: last week's run still counts
        gh = FakeGitHub(runs=dict(ok, **{"parity_replay.yml": [run(7, "2026-11-21T18:46:00Z")]}))
        self.assertEqual(wh.check_weekly(gh, SCHEDULED, T("2026-11-28T14:07")), [])

    def test_first_sunday_rebuild_must_have_run(self):
        runs = {"parity_replay.yml": [run(1, "2026-12-05T17:00:00Z")], "refresh_earnings.yml": [run(2, "2026-12-06T17:00:00Z")],
                "price_refresh_timing.yml": [run(3, "2026-12-06T18:00:00Z")]}
        skipped = {3: [{"steps": [{"name": "Monthly only", "conclusion": "success"}, {"name": "Run", "conclusion": "skipped"}]}]}
        fails = wh.check_weekly(FakeGitHub(runs=runs, jobs=skipped), SCHEDULED, T("2026-12-07T14:07"))
        self.assertEqual(fails, ["price_refresh_timing.yml: the first-Sunday rebuild of 2026-12-06 did not run or failed its checks"])
        rebuilt = {3: [{"steps": [{"name": "Run", "conclusion": "success"}]}]}
        self.assertEqual(wh.check_weekly(FakeGitHub(runs=runs, jobs=rebuilt), SCHEDULED, T("2026-12-07T14:07")), [])


def scan_log(rows):
    client = mock.MagicMock()
    client.table.return_value.select.return_value.gte.return_value.lte.return_value.execute.return_value.data = rows
    return client


S = [dt.date(2026, 11, d) for d in (20, 23, 24, 25, 27, 30)] + [dt.date(2026, 12, d) for d in (1, 2, 3, 4)]
NOW = T("2026-12-07T15:10")                                                     # the health job's slot


def ok_row(s, **kw):
    return dict({"scan_date": s.isoformat(), "status": "success", "created_at": f"{s + dt.timedelta(days=1)}T08:00:00+00:00",
                 "updated_at": None, "error_message": None}, **kw)


def scan(s, sl, decided_at=None):
    return {"action": "SCAN", "sleeve": sl, "session_date": s.isoformat(), "run_id": 1,
            "decided_at": decided_at or f"{s + dt.timedelta(days=1)}T09:00:00+00:00", "logged_at": "2026-12-07T06:00:00+00:00"}


def full_ledger(skip=()):
    return {s: [scan(s, sl) for sl in wh.SLEEVES if (s, sl) not in skip] for s in S}


class TestSessions(unittest.TestCase):
    def test_the_last_ten_sessions_past_their_deadline(self):
        self.assertEqual(wh.checked_sessions(NOW), S)                          # Monday: Friday's deadline was 14:30 UTC
        self.assertEqual(wh.checked_sessions(T("2026-12-07T14:10"))[-1], dt.date(2026, 12, 3))   # Friday's not yet due
        self.assertEqual(wh.checked_sessions(T("2026-12-05T17:00"))[-1], dt.date(2026, 12, 3))


class TestMisses(unittest.TestCase):
    def test_an_unrecorded_miss_two_sessions_back_fails(self):
        rows = [ok_row(s) for s in S if s != dt.date(2026, 12, 2)]
        f, w, _ = wh.check_nightly(scan_log(rows), S)
        self.assertEqual(f, ["nightly: session 2026-12-02 has no scan_log row (an unrecorded miss)"])
        ledger = full_ledger(skip={(dt.date(2026, 12, 2), "I")})                # the later sessions are all decided
        f, w, _ = wh.check_swing(lambda s: ledger.get(s, []), S)
        self.assertEqual(f, ["swing: session 2026-12-02 has no BUY decision or GAP line for sleeve(s) I (an unrecorded miss)"])
        self.assertEqual(w, [])

    def test_a_recorded_gap_is_a_warning_not_a_failure(self):
        rows = [ok_row(s) if s != dt.date(2026, 12, 1) else ok_row(s, status="stale_data", error_message="Stale bars")
                for s in S]
        f, w, notes = wh.check_nightly(scan_log(rows), S)
        self.assertEqual(f, [])
        self.assertEqual(w, ["nightly: session 2026-12-01 is a recorded gap (stale_data): Stale bars"])
        ledger = full_ledger(skip={(dt.date(2026, 12, 3), sl) for sl in wh.SLEEVES})
        ledger[dt.date(2026, 12, 3)] = [{"action": "GAP", "sleeve": sl, "session_date": "2026-12-03", "reason": "stale run",
                                        "run_id": 2} for sl in wh.SLEEVES]
        f, w, notes = wh.check_swing(lambda s: ledger.get(s, []), S)
        self.assertEqual(f, [])
        self.assertEqual(w, ["swing: session 2026-12-03 is a recorded gap for sleeve(s) T, E, N, P, I: stale run"])
        self.assertEqual(notes[dt.date(2026, 12, 3)], "swing: decided -, gap TENPI")

    def test_a_buy_line_is_a_decision_and_sells_are_not(self):
        s = dt.date(2026, 12, 4)
        lines = [{"action": "BUY", "sleeve": sl, "session_date": s.isoformat(), "logged_at": "2026-12-05T09:30:00+00:00"}
                 for sl in "TENP"] + [{"action": "SELL", "sleeve": "I", "session_date": s.isoformat()}]
        f, _, _ = wh.check_swing(lambda d: lines, [s])
        self.assertEqual(f, ["swing: session 2026-12-04 has no BUY decision or GAP line for sleeve(s) I (an unrecorded miss)"])

    def test_a_two_session_swing_catch_up_records_gaps_the_check_accepts(self):
        """The swing job, last decided on 12-02, runs on 12-04's bars: BUYs for 12-04 only, GAP lines for 12-03."""
        import tempfile
        from jobs import generate_swing_signals as job
        from src.swing import ledger as led
        from src.trade_hygiene import SessionCalendar
        cal = SessionCalendar()
        own, job_last, last = dt.date(2026, 12, 2), dt.date(2026, 12, 2), dt.date(2026, 12, 4)
        self.assertEqual(job.scan_window(own, job_last, last), (last, False))          # BUYs for 12-04 only
        missed = job.missed_sessions(own, last, cal)
        self.assertEqual(missed, [dt.date(2026, 12, 3)])
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(led, "LEDGER_DIR", tmp):
            for sl in wh.SLEEVES:
                for d in missed:
                    led.record_marker(d, "GAP", sl, "99", reason=job.gap_reason(d, job_last, last, "99"))
                led.record_marker(last, "SCAN", sl, "99", decided_at="2026-12-05T01:40:00+00:00", signals=0, issued=0)
            read = lambda d: [json.loads(x) for x in open(os.path.join(tmp, f"{d}.jsonl"))] if os.path.exists(
                os.path.join(tmp, f"{d}.jsonl")) else []
            f, w, notes = wh.check_swing(read, [dt.date(2026, 12, 3), last])
        self.assertEqual(f, [])
        self.assertTrue(w[0].startswith("swing: session 2026-12-03 is a recorded gap for sleeve(s) T, E, N, P, I: "
                                        "No BUY decision: no run processed this session"))
        self.assertEqual(notes[last], "swing: decided TENPI, gap -")


class TestDeadlineAndToken(unittest.TestCase):
    def test_done_after_the_deadline_warns_whatever_ran_it(self):
        s = dt.date(2026, 12, 2)
        f, w, _ = wh.check_nightly(scan_log([ok_row(s, created_at="2026-12-02T22:45:44+00:00",
                                                    updated_at="2026-12-03T15:05:00+00:00")]), [s])
        self.assertEqual(w, ["nightly: session 2026-12-02 done at 2026-12-03 15:05 UTC, after its deadline (2026-12-03 14:30 UTC)"])
        f, w, _ = wh.check_nightly(scan_log([ok_row(s, created_at="2026-12-02T22:45:44+00:00")]), [s])   # no updated_at
        self.assertEqual(w, [])
        lines = [scan(s, sl) for sl in "TENP"] + [scan(s, "I", decided_at="2026-12-04T09:00:00+00:00")]
        f, w, _ = wh.check_swing(lambda d: lines, [s])
        self.assertEqual(w, ["swing: session 2026-12-02 decided after its deadline (2026-12-03 14:30 UTC) for sleeve(s) I"])

    def test_token_expiry_warns_from_14_days_before(self):
        md = "- **External trigger**: `GH_DISPATCH_TOKEN` (fine-grained) expires 2027-03-07 (GitHub's header)."
        self.assertIsNone(wh.token_expiry_warning(dt.date(2027, 2, 20), md))
        self.assertIn("in 14 days", wh.token_expiry_warning(dt.date(2027, 2, 21), md))
        self.assertIn("expired", wh.token_expiry_warning(dt.date(2027, 3, 8), md))
        self.assertIn("no expiry date", wh.token_expiry_warning(dt.date(2027, 1, 1), "nothing here"))

    def test_claude_md_records_githubs_expiry_2027_03_06(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        md = open(os.path.join(root, "CLAUDE.md"), encoding="utf-8").read()
        self.assertEqual(wh.TOKEN_EXPIRY.search(md).group(1), "2027-03-06")   # GitHub's header, 18:30 UTC
        self.assertIsNone(wh.token_expiry_warning(dt.date(2027, 2, 19), md))
        self.assertIn("expires on 2027-03-06 (in 14 days)", wh.token_expiry_warning(dt.date(2027, 2, 20), md))

    def test_a_check_that_cannot_run_fails_and_apprise_is_reported(self):
        gh = FakeGitHub(workflows=[{"id": 1, "path": f".github/workflows/{k}", "state": "active"} for k in SCHEDULED])
        broken = mock.MagicMock()
        broken.table.side_effect = RuntimeError("supabase down")

        def no_ledger(d):
            raise RuntimeError("no ref")
        fails, warns, notes = wh.run_checks(gh, broken, NOW, S, SCHEDULED, no_ledger, "GH_DISPATCH_TOKEN expires 2027-03-07")
        self.assertTrue(any(f.startswith("nightly: the check could not run") for f in fails))
        self.assertTrue(any(f.startswith("swing: the check could not run") for f in fails))
        with mock.patch.dict(os.environ, {"APPRISE_URLS": ""}):
            self.assertIn("APPRISE_URLS is not set", wh.notify("x", True))

    def test_the_ledger_reader_treats_a_missing_file_as_empty(self):
        self.assertEqual(wh.ledger_reader("HEAD")(dt.date(1999, 1, 4)), [])          # main holds no ledger/ files
        with self.assertRaises(RuntimeError):
            wh.ledger_reader("no-such-ref-xyz")(dt.date(1999, 1, 4))


class TestDeadlineSession(unittest.TestCase):
    """A session's deadline is its next open (D10); the session checked is the latest whose deadline has passed."""

    def test_weekday(self):
        # Tue 2026-12-01: Monday's deadline is Tuesday's 14:30 UTC open, so before it Friday's session is checked
        self.assertEqual(wh.deadline_session(T("2026-12-01T14:07")), dt.date(2026, 11, 27))
        self.assertEqual(wh.deadline_session(T("2026-12-01T14:29")), dt.date(2026, 11, 27))
        self.assertEqual(wh.deadline_session(T("2026-12-01T14:30")), dt.date(2026, 11, 30))   # on the deadline
        self.assertEqual(wh.deadline_session(T("2026-12-01T23:07")), dt.date(2026, 11, 30))   # Tuesday's not due
        self.assertEqual(wh.deadline_session(T("2026-12-02T02:07")), dt.date(2026, 11, 30))
        self.assertEqual(wh.deadline_session(T("2026-11-30T23:07")), dt.date(2026, 11, 27))

    def test_weekend_holiday_and_early_close(self):
        # Fri 2026-11-27 closed early (13:00 ET); its deadline is still Monday's open. Wed 11-25's was Friday's
        # open (Thursday was Thanksgiving)
        self.assertEqual(wh.deadline_of(dt.date(2026, 11, 25)), T("2026-11-27T14:30"))
        self.assertEqual(wh.deadline_of(dt.date(2026, 11, 27)), T("2026-11-30T14:30"))
        self.assertEqual(wh.deadline_of(dt.date(2026, 12, 24)), T("2026-12-28T14:30"))   # early close, then Christmas
        for now in ("2026-11-28T14:07", "2026-11-29T14:07", "2026-11-30T14:29"):
            self.assertEqual(wh.deadline_session(T(now)), dt.date(2026, 11, 25), now)
        self.assertEqual(wh.deadline_session(T("2026-11-30T15:07")), dt.date(2026, 11, 27))

    def test_daylight_saving_time(self):
        # The US moves to summer time on Sun 2027-03-14: Friday's deadline is Monday 13:30 UTC, not 14:30
        self.assertEqual(wh.deadline_of(dt.date(2027, 3, 12)), T("2027-03-15T13:30"))
        self.assertEqual(wh.deadline_of(dt.date(2027, 3, 11)), T("2027-03-12T14:30"))
        self.assertEqual(wh.deadline_session(T("2027-03-15T13:29")), dt.date(2027, 3, 11))
        self.assertEqual(wh.deadline_session(T("2027-03-15T13:31")), dt.date(2027, 3, 12))
        self.assertEqual(wh.deadline_of(dt.date(2026, 10, 30)), T("2026-11-02T14:30"))   # back to winter time


if __name__ == "__main__":
    unittest.main()
