"""Nightly second attempt (nightly_scan.yml): a scheduled run exits when the session already succeeded; no run
scans a session after its next open (D10)."""

import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import jobs.generate_signals as gs


def _client(rows=None, error=None):
    c = mock.Mock()
    q = c.table.return_value.select.return_value.eq.return_value
    if error:
        q.execute.side_effect = error
    else:
        q.execute.return_value.data = rows
    return c


class TestSecondAttempt(unittest.TestCase):
    def _done(self, client):
        with mock.patch.object(gs, "get_client", return_value=client), \
                mock.patch("src.utils.market_date.latest_completed_session", return_value=date(2026, 10, 20)):
            done = gs.session_already_succeeded()
        client.table.return_value.select.return_value.eq.assert_called_with("scan_date", "2026-10-20")
        return done

    def test_only_a_successful_scan_of_the_session_counts(self):
        self.assertTrue(self._done(_client([{"status": "success"}])))
        for status in ("stale_data", "degraded_sec", "degraded_universe", "failed"):
            self.assertFalse(self._done(_client([{"status": status}])), status)
        self.assertFalse(self._done(_client([])))
        self.assertFalse(self._done(_client(error=RuntimeError("down"))))   # unreadable: scan again

    def test_main_skips_before_any_download(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "out")
            env = {"SKIP_IF_SESSION_DONE": "true", "GITHUB_OUTPUT": out}
            with mock.patch.dict(os.environ, env), mock.patch.object(sys, "argv", ["generate_signals"]), \
                    mock.patch.object(gs, "past_next_open", return_value=False), \
                    mock.patch.object(gs, "session_already_succeeded", return_value=True), \
                    mock.patch.object(gs, "run_scan") as run:
                gs.main()
            run.assert_not_called()
            self.assertEqual(open(out).read(), "skipped=true\n")
            with mock.patch.dict(os.environ, {"SKIP_IF_SESSION_DONE": "false"}), \
                    mock.patch.object(sys, "argv", ["generate_signals", "--cache-mode", "force"]), \
                    mock.patch.object(gs, "past_next_open", return_value=False), \
                    mock.patch.object(gs, "session_already_succeeded") as check, \
                    mock.patch.object(gs, "run_scan") as run:
                gs.main()                                                   # manual dispatch: always scans
            check.assert_not_called()
            self.assertEqual(run.call_args.kwargs["cache_mode"], "force")


def utc(s):
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


class TestNothingAfterTheNextOpen(unittest.TestCase):
    """D10: a run before the session's next open scans; a run after it scans nothing and records the gap."""

    def test_a_run_at_14_00_decides_and_one_at_15_00_records_the_gap(self):
        c = _client([])                                               # Mon 2026-12-07 has no scan_log row
        self.assertFalse(gs.past_next_open(utc("2026-12-08T14:00"), c))   # Tue 14:00 UTC: the open is 14:30 UTC
        c.table.return_value.upsert.assert_not_called()
        self.assertTrue(gs.past_next_open(utc("2026-12-08T15:00"), c))
        row = c.table.return_value.upsert.call_args.args[0]
        self.assertEqual((row["scan_date"], row["status"], row["signals_recommended"]), ("2026-12-07", "missed", 0))
        self.assertIn("after the session's next open (2026-12-08 14:30 UTC)", row["error_message"])

    def test_an_existing_row_is_kept_and_a_dry_run_writes_nothing(self):
        for status in ("success", "stale_data", "degraded_sec", "missed"):
            c = _client([{"status": status}])
            self.assertTrue(gs.past_next_open(utc("2026-12-08T15:00"), c), status)
            c.table.return_value.upsert.assert_not_called()
        c = _client([])
        self.assertTrue(gs.past_next_open(utc("2026-12-08T15:00"), c, dry_run=True))
        c.table.return_value.upsert.assert_not_called()
        c = _client(error=RuntimeError("down"))                       # unreadable: still nothing scanned
        self.assertTrue(gs.past_next_open(utc("2026-12-08T15:00"), c))

    def test_dst_holidays_and_early_closes(self):
        c = _client([{"status": "success"}])
        # Summer time: the open is 13:30 UTC, so 13:45 UTC is already past it (Mon 2027-03-15 -> Tue)
        self.assertTrue(gs.past_next_open(utc("2027-03-16T13:45"), c))
        self.assertFalse(gs.past_next_open(utc("2027-03-16T13:29"), c))
        # Wed 2026-11-25 before Thanksgiving: its next open is Fri 2026-11-27 14:30 UTC, not Thursday
        self.assertFalse(gs.past_next_open(utc("2026-11-27T14:29"), c))
        self.assertTrue(gs.past_next_open(utc("2026-11-27T14:31"), c))
        # Fri 2026-11-27 closed early (13:00 ET); in the evening it is the session decided, until Monday's open
        self.assertFalse(gs.past_next_open(utc("2026-11-27T23:05"), c))
        self.assertFalse(gs.past_next_open(utc("2026-11-30T14:29"), c))
        self.assertTrue(gs.past_next_open(utc("2026-11-30T14:30"), c))

    def test_main_after_the_open_scans_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "out")
            with mock.patch.dict(os.environ, {"SKIP_IF_SESSION_DONE": "false", "GITHUB_OUTPUT": out}), \
                    mock.patch.object(sys, "argv", ["generate_signals"]), \
                    mock.patch.object(gs, "past_next_open", return_value=True), \
                    mock.patch.object(gs, "run_scan") as run:
                gs.main()                                                   # a manual dispatch too
            run.assert_not_called()
            self.assertEqual(open(out).read(), "skipped=true\n")
            with mock.patch.object(sys, "argv", ["generate_signals", "--tickers", "AAPL"]), \
                    mock.patch.object(gs, "past_next_open") as check, mock.patch.object(gs, "run_scan") as run:
                gs.main()                                                   # Refresh is not a session decision
            check.assert_not_called()
            run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
