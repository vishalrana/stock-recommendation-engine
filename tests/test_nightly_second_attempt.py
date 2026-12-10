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


def _night(session, start, write):
    """The nightly's main on `session`, providers mocked and no scan_log row yet; D10's clock reads `start` at the start
    and `write` at the second check, right before the session's writes. Returns what the run wrote."""
    import argparse
    from tests.test_stale_share import NoSignal, _history
    tickers = [f"T{i:03d}" for i in range(20)]
    tables = {}
    client = mock.MagicMock()
    client.table.side_effect = lambda name: tables.setdefault(name, mock.MagicMock())
    client.table("scan_log").select.return_value.eq.return_value.execute.return_value.data = []
    cm = mock.MagicMock()
    cm.is_stale.return_value = False
    cm.get_last_cached_date.return_value = session
    cm.pending_refetch.return_value = set()
    cm.split_flagged.return_value = set()
    cm.get_ticker_history.side_effect = lambda t, s, e: _history(session.isoformat())
    real, clock = gs.past_next_open, iter([utc(start), utc(write)])
    with tempfile.TemporaryDirectory() as d:
        out, excl = os.path.join(d, "out"), os.path.join(d, "exclusions.json")
        with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": out, "SKIP_IF_SESSION_DONE": "false"}), \
                mock.patch.object(gs, "past_next_open", side_effect=lambda **kw: real(now=next(clock), **kw)), \
                mock.patch.object(gs, "get_client", return_value=client), \
                mock.patch("src.utils.market_date.latest_completed_session", return_value=session), \
                mock.patch.object(gs, "get_regime", return_value={"regime": "bull", "spy_price": 500, "spy_200dma": 450,
                                                                  "date": session.isoformat()}), \
                mock.patch.object(gs, "apply_vix_override", return_value=("bull", ["Trend Following"])), \
                mock.patch.object(gs.glob, "glob", return_value=["dummy.parquet"]), \
                mock.patch.object(gs, "load_universe", return_value=(tickers, {}, {})), \
                mock.patch.object(gs, "open_idea_tickers", return_value=[]), \
                mock.patch("jobs.strategies.sector_rotation.SECTOR_ETFS", {}), \
                mock.patch.object(gs, "get_cache_manager", return_value=cm), \
                mock.patch.object(gs, "fetch_earnings_calendar", return_value={}), \
                mock.patch.object(gs, "load_cached_metrics", return_value={}), \
                mock.patch.object(gs, "_prepare_sec_earnings"), \
                mock.patch.object(gs, "_sec_run_status", return_value=(None, False)), \
                mock.patch.object(gs, "STRATEGIES", [NoSignal()]), \
                mock.patch.object(gs, "reconcile_recommendation_lifecycle") as lifecycle, \
                mock.patch.object(gs, "EXCLUSIONS_PATH", excl), \
                mock.patch("argparse.ArgumentParser.parse_args", return_value=argparse.Namespace(
                    dry_run=False, force_refresh=False, verbose=False, cache_mode="local")):
            gs.main()
        return {"scan_log": [c.args[0] for c in tables["scan_log"].upsert.call_args_list],
                "lifecycle": lifecycle.call_count, "signals": tables.get("signals", mock.MagicMock()).method_calls,
                "history": "signals_history" in tables, "exclusions": os.path.exists(excl),
                "skipped": os.path.exists(out) and open(out).read() == "skipped=true\n"}


class TestTheSecondCheck(unittest.TestCase):
    """D10 again right before the nightly writes: a scan that started before the next open and reaches its writes
    after it writes nothing for the session and records `missed`; one that reaches them before the open writes."""

    def _crossed(self, w):
        self.assertEqual([(r["scan_date"], r["status"]) for r in w["scan_log"]], [(w["session"], "missed")])
        self.assertIn("(D10)", w["scan_log"][0]["error_message"])
        self.assertEqual(w["lifecycle"], 0)
        self.assertFalse([c for c in w["signals"] if c[0] in ("insert", "delete", "update", "upsert")])
        self.assertFalse(w["history"])
        self.assertFalse(w["exclusions"])
        self.assertTrue(w["skipped"])

    def _wrote(self, w):
        self.assertEqual([(r["scan_date"], r["status"]) for r in w["scan_log"]], [(w["session"], "success")])
        self.assertEqual(w["lifecycle"], 1)
        self.assertTrue(w["exclusions"])
        self.assertFalse(w["skipped"])

    def test_winter_the_open_is_14_30_utc(self):
        mon = date(2026, 12, 7)
        with self.assertLogs("jobs.generate_signals", "WARNING") as logs:
            self._crossed(dict(_night(mon, "2026-12-08T14:22", "2026-12-08T14:31"), session="2026-12-07"))
        self.assertTrue(any("crossed session 2026-12-07's next open (2026-12-08 14:30 UTC)" in m for m in logs.output))
        self._wrote(dict(_night(mon, "2026-12-08T14:22", "2026-12-08T14:29"), session="2026-12-07"))

    def test_summer_the_open_is_13_30_utc(self):
        mon = date(2027, 3, 15)                                       # US clocks went forward on 2027-03-14
        self._crossed(dict(_night(mon, "2027-03-16T13:22", "2027-03-16T13:31"), session="2027-03-15"))
        self._wrote(dict(_night(mon, "2027-03-16T13:22", "2027-03-16T13:29"), session="2027-03-15"))

    def test_an_existing_row_is_kept(self):
        c = _client([{"status": "stale_data"}])                       # an earlier attempt's row records the gap
        self.assertTrue(gs.past_next_open(utc("2026-12-08T14:31"), c, session=date(2026, 12, 7)))
        c.table.return_value.upsert.assert_not_called()


if __name__ == "__main__":
    unittest.main()
