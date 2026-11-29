"""Quality study (docs/quality-study.md): harness flags (validate_backtest_pipeline --block) and the pass rule
(scripts/quality_study.py)."""

import json
import os
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scripts.validate_backtest_pipeline as h  # noqa: E402
import scripts.quality_study as qs  # noqa: E402


def old_block_bootstrap_ci(values, clusters, stat, n_boot=2000, seed=7):
    """The harness's CI before the refactor, verbatim."""
    uniq = np.unique(clusters)
    if len(uniq) < 2:
        return None, None
    groups = [values[clusters == c] for c in uniq]
    rng = np.random.default_rng(seed)
    stats = []
    for _ in range(n_boot):
        pick = rng.integers(0, len(groups), len(groups))
        sample = np.concatenate([groups[i] for i in pick])
        if len(sample):
            stats.append(stat(sample))
    lo, hi = np.percentile(stats, [2.5, 97.5])
    return float(lo), float(hi)


class TestBootstrap(unittest.TestCase):
    def test_ci_unchanged_and_p_from_the_same_resamples(self):
        rng = np.random.default_rng(1)
        v = rng.normal(0.3, 2.0, 400)
        m = np.array([f"20{10 + i // 40}-01" for i in range(400)])
        self.assertEqual(h.block_bootstrap_ci(v, m, np.mean), old_block_bootstrap_ci(v, m, np.mean))
        stats = h.block_bootstrap_stats(v, m, np.mean)
        self.assertEqual(h.block_bootstrap_p_gt0(v, m), (np.sum(stats <= 0) + 1) / (len(stats) + 1))
        self.assertLess(h.block_bootstrap_p_gt0(v + 5, m), 0.001)
        self.assertGreater(h.block_bootstrap_p_gt0(v - 5, m), 0.999)
        self.assertIsNone(h.block_bootstrap_p_gt0([1.0, 2.0], ["2010-01", "2010-01"]))   # one cluster


def long_frame(n=300, tr_close=3.0, unadj=6.0, volume=1_000_000.0, start="2007-01-02"):
    idx = pd.bdate_range(start, periods=n)
    c = np.full(n, tr_close)
    return pd.DataFrame({"OPEN": c, "HIGH": c * 1.01, "LOW": c * 0.99, "CLOSE": np.full(n, unadj), "ADJ_CLOSE": c,
                         "VOLUME": np.full(n, volume), "SPLIT": 0.0, "DIVIDEND": 0.0, "TR_OPEN": c, "TR_HIGH": c * 1.01,
                         "TR_LOW": c * 0.99, "TR_CLOSE": c, "UNADJ_CLOSE": np.full(n, unadj)}, index=idx).astype("float32")


class TestLongHistory(unittest.TestCase):
    def test_total_return_prices_and_actual_price_liquidity(self):
        with tempfile.TemporaryDirectory() as d:
            long_frame().to_parquet(os.path.join(d, "BRK-B.parquet"))
            raw = h.load_long_history(["BRK.B", "NONE"], "2007-03-01", "2008-01-31", directory=d)
            self.assertEqual(list(raw), ["BRK.B"])                       # the Yahoo symbol's file, BRK.B's key
            f = raw["BRK.B"]
            self.assertEqual(f.index[0], pd.Timestamp("2007-03-01"))
            self.assertLessEqual(f.index[-1], pd.Timestamp("2008-01-31"))
            self.assertAlmostEqual(f["CLOSE"].iloc[0], 3.0, places=5)    # total-return close
            self.assertAlmostEqual(f["UNADJ_CLOSE"].iloc[0], 6.0, places=5)
        full = h.load_long_history(["X"], "2000-01-01", "2030-01-01", directory=self._dir_with(long_frame()))["X"]
        liquid = h.prepare_frame(full)["_LIQUID"]
        self.assertFalse(liquid.iloc[250])          # under 252 bars of history
        self.assertTrue(liquid.iloc[260])           # traded $6 x 1M shares: liquid though the adjusted close is $3
        default = full.drop(columns=["UNADJ_CLOSE", "NOMINAL_CLOSE"])
        self.assertFalse(h.prepare_frame(default)["_LIQUID"].any())   # without them, the old rule: adjusted $3 < $5

    def _dir_with(self, frame):
        d = tempfile.mkdtemp()
        frame.to_parquet(os.path.join(d, "X.parquet"))
        return d


def bars(closes, opens=None, start="2015-01-05"):
    idx = pd.bdate_range(start, periods=len(closes))
    c = np.asarray(closes, float)
    o = np.asarray(opens if opens is not None else closes, float)
    return pd.DataFrame({"OPEN": o, "HIGH": np.maximum(o, c) * 1.001, "LOW": np.minimum(o, c) * 0.999, "CLOSE": c,
                         "VOLUME": 1e6, "ATR_14": c * 0.02}, index=idx)


def idea(ticker, sd, score, stop=95.0, t1=110.0, strategy="Trend Following"):
    return {"ticker": ticker, "signal_date": sd, "strategy": strategy, "composite_score": score, "stop_loss": stop,
            "target_1": t1, "target_2": None, "target_3": None, "regime": "bull"}


class TestBestIdeaOfWeek(unittest.TestCase):
    def setUp(self):
        from src.outcome.outcome_calculator import evaluate_signal_outcome
        self.outcome = evaluate_signal_outcome
        self.frames = {t: bars([100.0] * 30) for t in ("AAA", "BBB", "CCC")}
        self.sessions = list(self.frames["AAA"].index)      # Mon 2015-01-05 .. ; week 1 ends Fri 01-09

    def run_q3(self, issued, reject=lambda *a: None, hold=3):
        return h.best_idea_of_week(issued, self.frames, self.sessions, reject, self.outcome, lambda s: hold, "STOP_FIRST")

    def test_highest_score_then_earlier_session_then_ticker(self):
        issued = [idea("BBB", "2015-01-06", 70), idea("AAA", "2015-01-07", 70), idea("CCC", "2015-01-06", 70),
                  idea("AAA", "2015-01-13", 66), idea("CCC", "2015-01-14", 68)]
        trades, censored, funnel = self.run_q3(issued)
        self.assertEqual([(t["ticker"], t["original_signal_date"]) for t in trades],
                         [("BBB", "2015-01-06"), ("CCC", "2015-01-14")])     # one a week; tie: earlier session, then A-Z
        self.assertEqual(trades[0]["signal_date"], "2015-01-09")          # the week's last session
        self.assertEqual(trades[0]["fill_date"], "2015-01-12")            # entered at the next session's open
        self.assertEqual(trades[0]["exit_reason"], "expiry")
        self.assertEqual(trades[0]["holding_days"], 3)                    # the hold counts from the new fill
        self.assertEqual(funnel["weeks_with_ideas"], 2)

    def test_skips_open_beyond_the_levels_and_failed_checks(self):
        self.frames["AAA"] = bars([100.0] * 30, opens=[100.0] * 5 + [94.0] + [100.0] * 24)     # 01-12 opens at 94
        self.frames["BBB"] = bars([100.0] * 30, opens=[100.0] * 10 + [110.0] + [100.0] * 19)   # 01-19 opens at 110
        trades, _, funnel = self.run_q3([idea("AAA", "2015-01-06", 80), idea("BBB", "2015-01-13", 80)])
        self.assertEqual(trades, [])
        self.assertEqual((funnel["open_at_or_below_stop"], funnel["open_at_or_above_target_1"]), (1, 1))
        trades, _, funnel = self.run_q3([idea("CCC", "2015-01-06", 80)], reject=lambda t, d, sig, loc: "event_lock")
        self.assertEqual((trades, funnel["event_lock_blocked"]), ([], 1))

    def test_a_target_hit_after_the_delayed_fill(self):
        self.frames["AAA"] = bars([100.0] * 6 + [111.0] * 24)             # 01-13 gaps through the 110 target
        trades, _, _ = self.run_q3([idea("AAA", "2015-01-05", 75)])
        t = trades[0]
        # T1's share fills at the 111 gap open; with no T2 the rest expires on the 3rd session from the new fill
        self.assertEqual((t["fill_date"], t["outcome"], t["exit_date"], t["exit_reason"]),
                         ("2015-01-12", "hit_t1", "2015-01-14", "expiry"))
        self.assertAlmostEqual(t["raw_return_pct"], 11.0)
        self.assertAlmostEqual(t["net_return_pct"], 10.8)


class TestFilters(unittest.TestCase):
    def test_versions(self):
        self.assertFalse(h.STUDY_FILTERS["no_trend_following"]("Trend Following"))
        self.assertTrue(h.STUDY_FILTERS["no_trend_following"]("Post-Earnings Drift"))
        self.assertTrue(h.STUDY_FILTERS["pead_only"]("Post-Earnings Drift"))
        self.assertFalse(h.STUDY_FILTERS["pead_only"]("Mean Reversion"))
        self.assertEqual(h.STUDY_BLOCKS["B3"], ("2018-01-02", "2022-09-30"))


def block_doc(block, means, n=150, smoke=False, run_id="123", sha="abc"):
    """A block's JSON and trades: per version, n ideas over 20 signal months with the given mean."""
    rng = np.random.default_rng(hash(block) % 1000)
    start = {"B1": 2008, "B2": 2013, "B3": 2018}[block]
    rows, versions = [], {}
    for v, mu in means.items():
        for i in range(n):
            ba = float(mu + rng.normal(0, 0.5))
            rows.append({"version": v, "block": block, "signal_date": f"{start + i // 120}-{1 + (i // 10) % 12:02d}-15",
                         "beta_adjusted_pct": ba, "placebo_median": ba - mu, "exit_reason": "target", "outcome": "hit_t1",
                         "half_spread_pct": 0.05})
        versions[v] = {"issued": n, "closed": n}
    doc = {"metadata": {"block": block, "signal_months": 60, "smoke": smoke, "limit": 50 if smoke else None,
                        "run_id": run_id, "git_sha": sha, "signals": [], "data": []},
           "versions": versions, "coverage_by_year": {str(start): {"stocks_with_prices": 1, "stock_setups": 1,
                                                                   "setups_with_known_earnings_date_pct": 100.0,
                                                                   "unknown_date_rejections": {},
                                                                   "survivorship_missing_member_days_pct": 30.0}}}
    return doc, pd.DataFrame(rows)


class TestCombine(unittest.TestCase):
    def write(self, d, block, doc, trades):
        json.dump(doc, open(os.path.join(d, f"quality_{block}.json"), "w"))
        trades.to_csv(os.path.join(d, f"quality_{block}_trades.csv"), index=False)

    def test_pass_rule(self):
        with tempfile.TemporaryDirectory() as d:
            for b, q3 in (("B1", 1.0), ("B2", 1.0), ("B3", -0.6)):
                self.write(d, b, *block_doc(b, {"Q0": 0.1, "Q1": 1.0, "Q2": -1.0, "Q3": q3}))
            res = qs.combine([d])
        self.assertEqual(res["refused"], [])
        self.assertTrue(res["rules"]["Q1"]["passes"])
        self.assertFalse(res["rules"]["Q2"]["rules"]["2_mean_ci_and_holm"])
        self.assertFalse(res["rules"]["Q3"]["rules"]["4_every_block_above_0"])    # B3 below 0
        self.assertNotIn("Q0", res["rules"])                                      # reported only
        self.assertEqual(res["passed"], ["Q1"])
        self.assertGreaterEqual(res["rules"]["Q1"]["holm_adjusted_p"], res["versions"]["Q1"]["full"]["beta_adjusted"]["p_gt0"])
        self.assertAlmostEqual(res["versions"]["Q1"]["full"]["mean_beta_adjusted_pct_20bps"],
                               res["versions"]["Q1"]["full"]["beta_adjusted"]["mean"] - 0.20, places=4)
        self.assertIn("Q1 pass", qs.markdown(res))

    def test_no_version_passes_and_the_rule_needs_100_closed(self):
        with tempfile.TemporaryDirectory() as d:
            for b in ("B1", "B2", "B3"):
                self.write(d, b, *block_doc(b, {"Q0": 0.5, "Q1": 0.5, "Q2": 0.5, "Q3": 0.5}, n=30))
            res = qs.combine([d])
        self.assertEqual(res["passed"], [])
        self.assertFalse(res["rules"]["Q3"]["rules"]["1_at_least_100_closed"])   # 90 closed in the full window
        self.assertTrue(res["verdict"].startswith("No version passes"))

    def test_never_decides_on_smoke_or_partial_runs(self):
        with tempfile.TemporaryDirectory() as d:
            self.write(d, "B3", *block_doc("B3", {"Q0": 1, "Q1": 1, "Q2": 1, "Q3": 1}, smoke=True))
            res = qs.combine([d])
        self.assertTrue(res["verdict"].startswith("NO DECISION"))
        self.assertIn("block B1 missing", res["refused"])
        self.assertIn("Q1", res["versions"])          # still computed, so a smoke run exercises the measures
        self.assertNotIn("rules", res)
        with tempfile.TemporaryDirectory() as d:
            for b, sha in (("B1", "a"), ("B2", "a"), ("B3", "b")):
                self.write(d, b, *block_doc(b, {"Q0": 1, "Q1": 1, "Q2": 1, "Q3": 1}, sha=sha))
            self.assertIn("blocks come from different commits", qs.combine([d])["refused"])


class TestReference(unittest.TestCase):
    def outputs(self, d, shift=0.0):
        os.makedirs(d, exist_ok=True)
        ref = pd.read_csv(qs.REF_TRADES).head(50)
        t = ref.assign(beta_adjusted_pct=ref["beta_adjusted_pct"] + shift)
        t.to_csv(os.path.join(d, "production_backtest_trades_production_universe.csv"), index=False)
        s = {"metadata": {"funnel": {"issued": 50}, "evaluation_window": ["2022-10-21", "2026-10-09"]},
             "all_trades": {"mean_beta_adjusted_pct": round(float(t["beta_adjusted_pct"].mean()), 3)}}
        json.dump(s, open(os.path.join(d, "production_backtest_summary_production_universe.json"), "w"))

    def test_base_must_equal_head(self):
        with tempfile.TemporaryDirectory() as d:
            self.outputs(os.path.join(d, "base"))
            self.outputs(os.path.join(d, "head"))
            res = qs.reference(os.path.join(d, "base"), os.path.join(d, "head"))
            self.assertTrue(res["base_equals_head"])
            self.assertEqual((res["matched_ideas"], res["matched_identical_returns"]), (50, 50))
            self.outputs(os.path.join(d, "head"), shift=0.01)
            self.assertFalse(qs.reference(os.path.join(d, "base"), os.path.join(d, "head"))["base_equals_head"])


if __name__ == "__main__":
    unittest.main()
