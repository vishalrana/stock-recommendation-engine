"""Portfolio study (docs/portfolio-study.md, scripts/portfolio_study.py): ranking and the keep-while-rank-50 rule,
rebalance timing without look-ahead, routine and opportunistic classification, the volatility scaling, the
bootstrap, one-sided p and Holm, and the Form 4 parsing."""

import io
import os
import sys
import unittest
import zipfile
from datetime import date, datetime

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scripts.portfolio_study as ps  # noqa: E402

NAMES = [f"S{i:03d}" for i in range(100)]


def scores(order):
    """Descending scores for names listed best first."""
    return pd.Series({t: float(len(order) - i) for i, t in enumerate(order)})


class TestRanking(unittest.TestCase):
    def test_first_month_buys_the_top_25(self):
        self.assertEqual(ps.rank_select(scores(NAMES), [], set(NAMES)), sorted(NAMES[:25]))

    def test_keep_while_rank_50_or_better_and_refill_with_the_best_not_held(self):
        held = sorted(NAMES[:25])
        # S000 drops to rank 50 (kept), S001 to rank 51 (sold); S002-S024 stay on top
        order = NAMES[2:25] + NAMES[25:51] + ["S000", "S001"] + NAMES[51:]
        self.assertEqual(order.index("S000") + 1, 50)
        new = ps.rank_select(scores(order), held, set(NAMES))
        self.assertIn("S000", new)
        self.assertNotIn("S001", new)
        self.assertIn("S025", new)                       # the best-ranked name not held
        self.assertEqual(len(new), 25)
        self.assertEqual(sorted(set(new) - set(held)), ["S025"])

    def test_names_without_a_rank_or_an_open_are_neither_kept_nor_bought(self):
        s = scores(NAMES)
        s["S003"] = np.nan                               # left the universe
        new = ps.rank_select(s, sorted(NAMES[:25]), set(NAMES) - {"S000"})
        self.assertNotIn("S003", new)
        self.assertNotIn("S000", new)                    # no bar at the next open
        self.assertEqual(len(new), 25)
        self.assertEqual(sorted(set(new) - set(NAMES[:25])), ["S025", "S026"])

    def test_ties_break_by_ticker(self):
        s = pd.Series(1.0, index=NAMES[:30])
        self.assertEqual(ps.rank_select(s, [], set(NAMES)), NAMES[:25])

    def test_p1_book_starts_from_cash_and_carries_holdings(self):
        dates = pd.DatetimeIndex(["2020-01-31", "2020-02-28"])
        order2 = NAMES[2:25] + NAMES[25:51] + ["S000", "S001"] + NAMES[51:]
        c6 = pd.DataFrame([scores(NAMES), scores(order2)], index=dates)[NAMES]
        ones = pd.DataFrame(True, index=dates, columns=NAMES)
        book = ps.p1_book(dates, c6, ones, ones)
        self.assertEqual(book[0], sorted(NAMES[:25]))
        self.assertIn("S000", book[1])
        self.assertNotIn("S001", book[1])


class TestTiming(unittest.TestCase):
    def test_signal_at_each_month_end_and_trade_at_the_next_session(self):
        sessions = pd.bdate_range("2020-01-01", "2020-04-10")
        signals, entries = ps.periods(sessions, "2020-01-01", "2020-03-31")
        self.assertEqual([d.date() for d in signals], [date(2020, 1, 31), date(2020, 2, 28)])
        self.assertEqual([d.date() for d in entries], [date(2020, 2, 3), date(2020, 3, 2), date(2020, 4, 1)])

    def test_period_return_runs_open_to_open(self):
        idx = pd.bdate_range("2020-01-30", periods=6)            # Thu 30 Jan .. Thu 6 Feb
        opn = pd.DataFrame({"A": [10, 10, 12, 13, 14, 20]}, index=idx, dtype=float)
        close = pd.DataFrame({"A": [10, 11, 12.5, 13.5, 14.5, 21]}, index=idx, dtype=float)
        px = ps.open_prices(opn, close)
        # month-end close 31 Jan (11) is not the fill: the fill is the 3 Feb open (12); the period ends at the 6 Feb open
        sim = ps.simulate([["A"]], [1.0], px, [idx[2], idx[5]])
        self.assertAlmostEqual(sim["gross"][0], 20 / 12 - 1)

    def test_a_session_without_a_bar_is_valued_at_the_last_close(self):
        idx = pd.bdate_range("2020-02-03", periods=4)
        opn = pd.DataFrame({"A": [10.0, np.nan, np.nan, np.nan]}, index=idx)
        close = pd.DataFrame({"A": [11.0, np.nan, np.nan, np.nan]}, index=idx)
        self.assertEqual(ps.open_prices(opn, close)["A"].tolist()[1:], [11.0, 11.0, 11.0])

    def test_selection_at_t_ignores_later_bars(self):
        """C6, the universe and P1's holdings at month-ends up to t are the same with or without later bars."""
        from scripts.research_signal_ic import ADOPTABLE, composite_c6, compute_features
        rng = np.random.default_rng(11)
        idx = pd.bdate_range("2017-01-02", periods=800)
        names = [f"T{i:02d}" for i in range(40)]
        close = pd.DataFrame(np.exp(np.cumsum(rng.normal(0.0004, 0.02, (800, 40)), axis=0)) * 30, index=idx, columns=names)
        high, vol = close * 1.01, pd.DataFrame(1e6, index=idx, columns=names)
        spy = pd.Series(np.exp(np.cumsum(rng.normal(0.0003, 0.01, 800))) * 100, index=idx)
        etf = pd.DataFrame(index=idx)
        sectors = {t: None for t in names}
        t_cut = pd.Timestamp("2019-12-31")

        def holdings(end):
            c, h, v, s = close.loc[:end], high.loc[:end], vol.loc[:end], spy.loc[:end]
            signals, _ = ps.periods(c.index, "2019-03-01", "2019-12-31")
            rows = pd.DatetimeIndex(signals)
            members = pd.DataFrame(True, index=rows, columns=names)
            m2, _ = ps.universe_masks(c, c, c, v, rows, members, set(names))
            f = compute_features(c, h, v, s, etf.loc[:end], sectors)
            c6 = composite_c6({k: f[k].loc[rows] for k in ADOPTABLE}, m2)
            tradable = pd.DataFrame(True, index=rows, columns=names)
            return ps.p1_book(signals, c6, m2, tradable), c6

        short, c6_short = holdings(pd.Timestamp("2020-01-02"))   # the session after the last month-end only
        full, c6_full = holdings(idx[-1])
        self.assertEqual(short, full)
        pd.testing.assert_frame_equal(c6_short, c6_full.loc[c6_short.index])
        self.assertTrue(all(len(h) == 25 for h in full))
        self.assertLessEqual(c6_full.index[-1], t_cut)


class TestUniverse(unittest.TestCase):
    def test_history_price_membership_and_u1_top_by_adv20(self):
        idx = pd.bdate_range("2019-01-01", periods=300)
        names = ["A", "B", "C", "D"]
        close = pd.DataFrame(20.0, index=idx, columns=names)
        close.loc[: idx[100], "D"] = np.nan                          # D: fewer than 252 sessions by the end
        raw = close.copy()
        raw["C"] = 4.0                                               # C: traded close under $5
        vol = pd.DataFrame({"A": 1e6, "B": 3e6, "C": 2e6, "D": 4e6}, index=idx)
        rows = pd.DatetimeIndex([idx[-1]])
        members = pd.DataFrame({"A": [True], "B": [False], "C": [True], "D": [True]}, index=rows)
        m2, m1 = ps.universe_masks(close, raw, close, vol, rows, members, {"A", "B", "C", "D"}, top=1)
        self.assertEqual(list(m2.columns[m2.iloc[0].to_numpy()]), ["A"])
        self.assertEqual(list(m1.columns[m1.iloc[0].to_numpy()]), ["B"])   # highest ADV20 among A and B


def hist_df(rows):
    d = pd.DataFrame(rows, columns=["owner_cik", "trans_date", "filing_date", "accession"])
    d["trans_date"], d["filing_date"] = pd.to_datetime(d["trans_date"]), pd.to_datetime(d["filing_date"])
    return d


class TestClassification(unittest.TestCase):
    T = pd.Timestamp("2015-06-30")

    def test_routine_opportunistic_and_excluded(self):
        rows = [(1, f"{y}-03-10", f"{y}-03-12", f"a1{y}") for y in (2012, 2013, 2014)]                  # March each year
        rows += [(2, f"{y}-{m:02d}-05", f"{y}-{m:02d}-07", f"a2{y}") for y, m in ((2012, 1), (2013, 6), (2014, 11))]
        rows += [(3, f"{y}-05-05", f"{y}-05-07", f"a3{y}") for y in (2012, 2014)]                         # no 2013
        h = ps.InsiderHistory(hist_df(rows), {})
        self.assertEqual(h.classify(1, self.T), "routine")
        self.assertEqual(h.classify(2, self.T), "opportunistic")
        self.assertEqual(h.classify(3, self.T), "excluded")
        self.assertEqual(h.classify(9, self.T), "excluded")

    def test_routine_needs_one_month_shared_by_all_three_years(self):
        rows = [(1, "2012-03-01", "2012-03-02", "x1"), (1, "2013-03-01", "2013-03-02", "x2"), (1, "2014-04-01", "2014-04-02", "x3"),
                (1, "2014-09-01", "2014-09-02", "x4")]
        self.assertEqual(ps.InsiderHistory(hist_df(rows), {}).classify(1, self.T), "opportunistic")
        rows.append((1, "2014-03-20", "2014-03-21", "x5"))
        self.assertEqual(ps.InsiderHistory(hist_df(rows), {}).classify(1, self.T), "routine")

    def test_the_decision_year_and_older_years_do_not_count(self):
        rows = [(1, "2011-03-01", "2011-03-02", "x0"), (1, "2013-03-01", "2013-03-02", "x2"), (1, "2014-03-01", "2014-03-02", "x3"),
                (1, "2015-03-01", "2015-03-02", "x4")]
        self.assertEqual(ps.InsiderHistory(hist_df(rows), {}).classify(1, self.T), "excluded")   # no 2012

    def test_a_trade_counts_only_once_its_filing_is_known(self):
        rows = [(4, "2012-02-01", "2012-02-03", "x1"), (4, "2013-02-01", "2013-02-03", "x2"), (4, "2014-07-01", "2015-06-30", "x3")]
        late = {"x3": datetime(2015, 6, 30, 20, 5)}
        h = ps.InsiderHistory(hist_df(rows), late)
        self.assertEqual(h.classify(4, self.T), "excluded")
        self.assertEqual(h.classify(4, pd.Timestamp("2015-07-31")), "opportunistic")
        self.assertEqual(ps.InsiderHistory(hist_df(rows), {"x3": datetime(2015, 6, 30, 19, 59)}).classify(4, self.T), "opportunistic")
        self.assertEqual(ps.InsiderHistory(hist_df(rows), {}).classify(4, self.T), "excluded")    # no time: from the next day

    def test_2008_needs_the_insiders_2005_filings(self):
        t = pd.Timestamp("2008-01-31")
        rows = [(5, "2006-03-01", "2006-03-02", "y1"), (5, "2007-03-01", "2007-03-02", "y2")]
        with self.assertRaises(RuntimeError):
            ps.InsiderHistory(hist_df(rows), {}, fetched_2005=set()).classify(5, t)
        self.assertEqual(ps.InsiderHistory(hist_df(rows), {}, fetched_2005={5}, incomplete_2005={5}).classify(5, t), "unknown")
        self.assertEqual(ps.InsiderHistory(hist_df(rows), {}, fetched_2005={5}).classify(5, t), "excluded")
        rows.append((5, "2005-03-10", "2005-03-11", "y0"))
        self.assertEqual(ps.InsiderHistory(hist_df(rows), {}, fetched_2005={5}).classify(5, t), "routine")
        # an insider without trades in both 2006 and 2007 never needs 2005
        self.assertEqual(ps.InsiderHistory(hist_df(rows[:1]), {}, fetched_2005=set()).classify(5, t), "excluded")


class TestP2(unittest.TestCase):
    def test_filing_month_and_the_20h_cutoff_on_the_last_session(self):
        t = pd.Timestamp("2015-06-30")                     # last session of June 2015
        hist = [(o, f"{y}-{m:02d}-05", f"{y}-{m:02d}-07", f"h{o}{y}") for o in (1, 2, 3, 4)
                for y, m in ((2012, 1), (2013, 6), (2014, 11))]
        hist += [(9, f"{y}-03-10", f"{y}-03-12", f"r{y}") for y in (2012, 2013, 2014)]      # routine insider
        h = ps.InsiderHistory(hist_df(hist), {})
        pur = pd.DataFrame({
            "accession": ["p1", "p2", "p3", "p4", "p9", "p5"],
            "filing_date": pd.to_datetime(["2015-06-10", "2015-06-30", "2015-06-30", "2015-05-29", "2015-06-12", "2015-06-11"]),
            "owner_cik": [1, 2, 3, 4, 9, 1],
            "ticker": ["AAA", "BBB", "CCC", "DDD", "EEE", "ZZZ"],
        })
        accepted = {"p2": datetime(2015, 6, 30, 19, 59), "p3": datetime(2015, 6, 30, 20, 1)}
        names = ["AAA", "BBB", "CCC", "DDD", "EEE", "ZZZ"]
        rows = pd.DatetimeIndex([t])
        el = pd.DataFrame(True, index=rows, columns=names)
        el["ZZZ"] = False
        holds, stats = ps.p2_book([t], pur, h, accepted, el, pd.DataFrame(True, index=rows, columns=names))
        self.assertEqual(holds, [["AAA", "BBB"]])          # CCC after 20:00, DDD filed in May, EEE routine, ZZZ not in U2
        self.assertEqual(stats[0]["after_cutoff"], 1)
        self.assertEqual(stats[0]["routine"], 1)
        self.assertEqual(stats[0]["not_eligible"], 1)
        self.assertEqual(stats[0]["opportunistic"], 2)


class TestVolScaling(unittest.TestCase):
    def setUp(self):
        self.idx = pd.bdate_range("2020-01-01", periods=300)
        self.daily = pd.Series(np.random.default_rng(3).normal(0, 0.02, 300), index=self.idx)

    def test_exposure_is_target_over_realized_capped_at_1(self):
        d = self.idx[-1]
        sigma = self.daily.iloc[-126:].std(ddof=1) * np.sqrt(252)
        self.assertAlmostEqual(ps.vol_exposure(self.daily, [d])[0], 0.15 / sigma)
        self.assertEqual(ps.vol_exposure(self.daily * 0.1, [d])[0], 1.0)

    def test_only_returns_known_at_the_month_end(self):
        later = self.daily.copy()
        later.iloc[-1] = 5.0
        d = self.idx[-2]
        self.assertEqual(ps.vol_exposure(self.daily, [d]), ps.vol_exposure(later, [d]))

    def test_too_little_history_fails(self):
        with self.assertRaises(ValueError):
            ps.vol_exposure(self.daily.iloc[:100], [self.idx[99]])

    def test_p1v_holds_p1_scaled_with_cash(self):
        idx = pd.bdate_range("2020-02-03", periods=5)
        px = pd.DataFrame({"A": [10, 11, 12, 12, 15], "B": [10, 10, 8, 8, 8]}, index=idx, dtype=float)
        e = [idx[0], idx[2], idx[4]]
        p1 = ps.simulate([["A", "B"], ["A"]], [1.0, 1.0], px, e)
        v = ps.simulate([["A", "B"], ["A"]], [0.5, 0.8], px, e)
        np.testing.assert_allclose(v["gross"], [0.5 * p1["gross"][0], 0.8 * p1["gross"][1]])
        self.assertAlmostEqual(v["traded"][0], 0.5)
        # before the second rebalance (value 1.0): A 0.25 x 1.2 = 0.30, B 0.25 x 0.8 = 0.20; target A 0.80
        self.assertAlmostEqual(v["traded"][1], abs(0.8 - 0.30) + 0.20)


class TestSimulate(unittest.TestCase):
    def test_returns_traded_weight_and_daily_series(self):
        idx = pd.bdate_range("2020-02-03", periods=6)
        px = pd.DataFrame({"A": [10, 11, 12, 13, 14, 15], "B": [20, 20, 20, 22, 22, 22], "C": [5, 5, 5, 5, 5, 6]}, index=idx, dtype=float)
        e = [idx[0], idx[3], idx[5]]
        sim = ps.simulate([["A", "B"], ["B", "C"]], [1.0, 1.0], px, e)
        np.testing.assert_allclose(sim["gross"], [0.2, 0.1])
        np.testing.assert_allclose(sim["traded"], [1.0, 0.5 * 1.3 / 1.2 + (0.5 - 0.5 * 1.1 / 1.2) + 0.5])
        self.assertEqual(len(sim["daily"]), 5)
        self.assertAlmostEqual(float(np.prod(1 + sim["daily"].loc[idx[1]:idx[3]]) - 1), 0.2)
        self.assertAlmostEqual(sim["name_returns"][1]["C"], 0.2)

    def test_cash_month_sells_everything(self):
        idx = pd.bdate_range("2020-02-03", periods=3)
        px = pd.DataFrame({"A": [10.0, 12.0, 12.0]}, index=idx)
        sim = ps.simulate([["A"], []], [1.0, 1.0], px, list(idx))
        np.testing.assert_allclose(sim["gross"], [0.2, 0.0])
        np.testing.assert_allclose(sim["traded"], [1.0, 1.0])

    def test_costs_are_taken_at_the_rebalance(self):
        self.assertAlmostEqual(ps.net_returns(np.array([0.1]), np.array([2.0]), 0.001)[0], (1 - 0.002) * 1.1 - 1)


class TestPlacebo(unittest.TestCase):
    def test_median_of_random_draws_scaled_by_exposure(self):
        r = [np.arange(10, dtype=float) / 100, np.ones(5) * 0.02, np.array([0.5])]
        out = ps.placebo_medians(r, [10, 0, 3], [0.5, 1.0, 1.0], np.random.default_rng(1), draws=50)
        np.testing.assert_allclose(out, [0.5 * 0.045, 0.0, 0.5])
        a = ps.placebo_medians([np.arange(30.0)], [3], [1.0], np.random.default_rng(2))
        b = ps.placebo_medians([np.arange(30.0)], [3], [1.0], np.random.default_rng(2))
        np.testing.assert_array_equal(a, b)


class TestStats(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(5)
        self.m = rng.normal(0.008, 0.045, 180)
        self.noise = rng.normal(0, 0.01, 180)

    def test_capm_recovers_alpha_and_beta(self):
        a, b = ps.capm(0.002 + 1.2 * self.m, self.m)
        self.assertAlmostEqual(a, 0.002)
        self.assertAlmostEqual(b, 1.2)

    def test_bootstrap_ci_and_one_sided_p(self):
        up = ps.alpha_stats(0.01 + 0.9 * self.m + self.noise, self.m)
        self.assertGreater(up["ci95"][0], 0)
        self.assertAlmostEqual(up["p_one_sided"], 1 / 2001)
        self.assertAlmostEqual(up["alpha_ann"], 12 * ps.capm(0.01 + 0.9 * self.m + self.noise, self.m)[0])
        down = ps.alpha_stats(-0.01 + 0.9 * self.m + self.noise, self.m)
        self.assertLess(down["ci95"][1], 0)
        self.assertAlmostEqual(down["p_one_sided"], 1.0)
        again = ps.alpha_stats(0.01 + 0.9 * self.m + self.noise, self.m)
        self.assertEqual(up, again)                      # fixed seed

    def test_block_resample_uses_whole_12_month_blocks(self):
        idx = ps.block_indices(30, np.random.default_rng(0))
        self.assertEqual(len(idx), 30)
        for k in range(0, 24, 12):
            self.assertTrue((np.diff(idx[k:k + 12]) == 1).all())
        with self.assertRaises(ValueError):
            ps.block_indices(10, np.random.default_rng(0))

    def test_newey_west_intercept_matches_the_mean_version_without_a_market_move(self):
        from src.research.stats import newey_west_t
        r = 0.003 + self.noise
        self.assertAlmostEqual(ps.nw_t_alpha(r, np.zeros(len(r))), newey_west_t(r), places=10)

    def test_max_drawdown(self):
        self.assertAlmostEqual(ps.max_drawdown(np.array([0.1, -0.5, 0.2])), -0.5)

    def test_rules_use_holm_across_the_three_designs(self):
        from src.research.stats import holm

        def res(p, alpha=0.05, lo=0.01, months=176, blocks=(0.1, 0.1, 0.1), diff=(0.002, 0.0005), a20=0.04):
            out = {"full": {"months_with_holdings": months, "alpha_ann": alpha, "ci95": [lo, 0.1], "p_one_sided": p,
                            "placebo_diff_monthly": {"mean": diff[0], "ci95": [diff[1], 0.01]}, "alpha_ann_20bps": a20}}
            for b, a in zip(("B1", "B2", "B3"), blocks):
                out[b] = {"alpha_ann": a}
            return out

        results = {"P1": res(0.01), "P1v": res(0.02), "P2": res(0.03, months=59)}
        rules = ps.apply_rules(results)
        for d, q in zip(ps.DESIGNS, holm([0.01, 0.02, 0.03])):
            self.assertAlmostEqual(rules[d]["holm_p"], q)
        self.assertTrue(rules["P1"]["passed"])                        # Holm 0.03 < 0.05
        self.assertTrue(rules["P1v"]["passed"])                       # Holm 0.04 < 0.05
        self.assertFalse(rules["P2"]["rules"]["R1_at_least_60_months_with_holdings"])
        self.assertFalse(rules["P2"]["passed"])
        # raw p below 0.05 for all three, Holm-adjusted 0.06 for all three: R2 fails everywhere
        strict = ps.apply_rules({"P1": res(0.02), "P1v": res(0.03), "P2": res(0.04)})
        self.assertEqual({d: round(r["holm_p"], 4) for d, r in strict.items()}, {"P1": 0.06, "P1v": 0.06, "P2": 0.06})
        self.assertFalse(any(r["rules"]["R2_alpha_ci_and_holm_p"] for r in strict.values()))
        results["P1"] = res(0.001, blocks=(0.1, -0.01, 0.1))
        self.assertFalse(ps.apply_rules(results)["P1"]["rules"]["R3_alpha_positive_in_B1_B2_B3"])
        results["P1"] = res(0.001, diff=(0.002, -0.0001))
        self.assertFalse(ps.apply_rules(results)["P1"]["rules"]["R4_placebo_diff_and_ci_above_0"])
        results["P1"] = res(0.001, a20=-0.001)
        self.assertFalse(ps.apply_rules(results)["P1"]["rules"]["R5_alpha_positive_at_20bps"])
        self.assertEqual(set(ps.verdict(ps.apply_rules(results), smoke=True).values()), {"smoke run: decides nothing"})


SAMPLE = """<SEC-DOCUMENT>0001209191-05-017175.txt : 20050323
<SEC-HEADER>0001209191-05-017175.hdr.sgml : 20050323
<ACCEPTANCE-DATETIME>20050323110238
ACCESSION NUMBER:\t\t0001209191-05-017175
CONFORMED SUBMISSION TYPE:\t4
FILED AS OF DATE:\t\t20050323
</SEC-HEADER>
<DOCUMENT>
<TYPE>4
<TEXT>
<XML>
<?xml version="1.0"?>
<ownershipDocument>
<documentType>4</documentType>
<issuer><issuerCik>0000895421</issuerCik><issuerTradingSymbol>MWD</issuerTradingSymbol></issuer>
<reportingOwner><reportingOwnerId><rptOwnerCik>0001183832</rptOwnerCik></reportingOwnerId>
<reportingOwnerRelationship><isDirector>0</isDirector><isOfficer>1</isOfficer></reportingOwnerRelationship></reportingOwner>
<nonDerivativeTable>
<nonDerivativeTransaction><transactionDate><value>2005-03-21</value></transactionDate><transactionCoding><transactionCode>P</transactionCode></transactionCoding></nonDerivativeTransaction>
<nonDerivativeTransaction><transactionDate><value>2005-03-21</value></transactionDate><transactionCoding><transactionCode>M</transactionCode></transactionCoding></nonDerivativeTransaction>
<nonDerivativeTransaction><transactionDate><value>2005-03-22-05:00</value></transactionDate><transactionCoding><transactionCode>S</transactionCode></transactionCoding></nonDerivativeTransaction>
</nonDerivativeTable>
</ownershipDocument>
</XML>
</TEXT>
</DOCUMENT>
</SEC-DOCUMENT>
"""


class TestForm4(unittest.TestCase):
    def test_header_and_ownership_document(self):
        doc = ps.parse_form4_text(SAMPLE)
        self.assertEqual(doc["accepted"], datetime(2005, 3, 23, 11, 2, 38))
        self.assertEqual(doc["filed"], date(2005, 3, 23))
        self.assertEqual(doc["doc_type"], "4")
        self.assertEqual(doc["owners"], [(1183832, True)])
        self.assertEqual(doc["trades"], [("2005-03-21", "P"), ("2005-03-22", "S")])
        rows = ps.edgar_rows(1183832, "0001209191-05-017175", "2005-03-23", doc)
        self.assertEqual([(r["code"], r["trans_date"].date()) for r in rows], [("P", date(2005, 3, 21)), ("S", date(2005, 3, 22))])
        self.assertEqual(ps.edgar_rows(42, "x", "2005-03-23", doc), [])          # not a reporting owner of this filing

    def test_known_from_uses_the_acceptance_time(self):
        fd = pd.Series(pd.to_datetime(["2015-06-30", "2015-06-30", "2015-06-10"]))
        acc = pd.Series([datetime(2015, 6, 30, 20, 0, 0), datetime(2015, 6, 30, 20, 0, 1), None])
        self.assertEqual(list(ps.known_from(fd, acc).dt.date), [date(2015, 6, 30), date(2015, 7, 1), date(2015, 6, 11)])

    def test_failed_fetches_get_one_more_try(self):
        calls = []

        def fn(i):
            calls.append(i)
            return None if (i == 2 and calls.count(2) == 1) or i == 3 else i * 10

        out = ps.with_retry_pass([1, 2, 3], fn, lambda r: r is None, "test", pause=0)
        self.assertEqual(out, {1: 10, 2: 20, 3: None})
        self.assertEqual(sorted(calls), [1, 2, 2, 3, 3])

    def test_jaccard(self):
        self.assertAlmostEqual(ps.jaccard({1, 2}, {2, 3}), 1 / 3)
        self.assertIsNone(ps.jaccard(set(), set()))

    def test_data_set_rows_keep_original_form_4_p_and_s(self):
        def tsv(header, rows):
            return "\t".join(header) + "\n" + "".join("\t".join(r) + "\n" for r in rows)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("SUBMISSION.tsv", tsv(["ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE", "ISSUERCIK", "ISSUERTRADINGSYMBOL"],
                                             [["a1", "05-JAN-2007", "4", "320193", "AAPL"], ["a2", "06-JAN-2007", "4/A", "320193", "AAPL"]]))
            z.writestr("NONDERIV_TRANS.tsv", tsv(["ACCESSION_NUMBER", "TRANS_DATE", "TRANS_CODE"],
                                                 [["a1", "03-JAN-2007", "P"], ["a1", "03-JAN-2007", "M"], ["a1", "04-JAN-2007", "S"],
                                                  ["a2", "03-JAN-2007", "P"]]))
            z.writestr("REPORTINGOWNER.tsv", tsv(["ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNER_RELATIONSHIP"],
                                                 [["a1", "0001000001", "Director,Officer"], ["a1", "0001000002", "TenPercentOwner"],
                                                  ["a2", "0001000001", "Director"]]))
        rows, sym = ps.parse_dera(buf.getvalue())
        self.assertEqual(sorted(set(rows["accession"])), ["a1"])                  # 4/A left out
        self.assertEqual(sorted(rows["code"]), ["P", "P", "S", "S"])              # two owners x (P, S); M left out
        self.assertEqual(dict(zip(rows["owner_cik"], rows["officer_director"])), {1000001: True, 1000002: False})
        self.assertEqual(rows["filing_date"].iloc[0], pd.Timestamp("2007-01-05"))
        self.assertEqual(len(sym), 2)


class TestEarningsShare(unittest.TestCase):
    def test_share_of_return_in_announcement_months(self):
        e = [pd.Timestamp("2020-02-03"), pd.Timestamp("2020-03-02"), pd.Timestamp("2020-04-01")]
        holds = [["A", "B"], ["A", "C"]]
        rets = [{"A": 0.10, "B": 0.02}, {"A": -0.04, "C": 0.08}]
        reactions = {"A": [date(2020, 2, 20)], "B": [date(2020, 2, 3)], "C": None}   # B reacted at the fill open: not inside
        out = ps.earnings_share(holds, rets, e, reactions)
        self.assertEqual(out["earnings_holding_months"], 1)
        self.assertEqual(out["holding_months_without_sec_data"], 1)
        self.assertAlmostEqual(out["share_of_return"], 0.05 / (0.05 + 0.01 - 0.02))


if __name__ == "__main__":
    unittest.main()
