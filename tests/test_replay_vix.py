"""The live VIX>40 override in the harness's --replay-session mode only (parity replay; backtests unchanged)."""

import os
import sys
import unittest
from unittest import mock

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scripts.validate_backtest_pipeline as h  # noqa: E402


def vix_frame(closes):
    idx = pd.DatetimeIndex(list(closes))
    cols = pd.MultiIndex.from_tuples([("Close", "^VIX"), ("Open", "^VIX")], names=["Price", "Ticker"])
    return pd.DataFrame([[v, v] for v in closes.values()], index=idx, columns=cols)


class TestReplayVix(unittest.TestCase):
    def test_override_matches_the_live_rule(self):
        self.assertEqual(h.vix_regime("bull", 41.2), "bear")
        self.assertEqual(h.vix_regime("bull", 40.0), "bull")              # live: strictly above 40
        self.assertEqual(h.vix_regime("sideways", None), "sideways")      # no VIX: no override, as live

    def test_the_replayed_sessions_close_is_read(self):
        frame = vix_frame({"2026-12-03": 38.0, "2026-12-04": 42.5})
        with mock.patch("yfinance.download", return_value=frame):
            self.assertEqual(h.replay_vix_close("2026-12-04"), 42.5)
            self.assertIsNone(h.replay_vix_close("2026-12-05"))           # no bar that day
        with mock.patch("yfinance.download", side_effect=RuntimeError("rate limited")):
            self.assertIsNone(h.replay_vix_close("2026-12-04"))


if __name__ == "__main__":
    unittest.main()
