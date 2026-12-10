# Research history and decision records

Moved verbatim from CLAUDE.md on 2026-10-14; CLAUDE.md holds the binding rules and links here.

## Status log (CLAUDE.md "Current status", to 2026-10-14)

- **2026-10-14: swing fix merged (PR #3) and recommendation data reset.** All five swing sleeves are SHADOW (research run 38436737951; see "Swing signals program: results and operations").
  - Why reset: remove the records written by the placeholder swing engine and earlier scans before the fixed engine's first run.
  - How: `scripts/clear_and_reset_db.py --yes --reseed-sleeves`. It first backed up all 15 tables (2,797 rows) to `backups/supabase_20261013T230522Z/`, which is kept locally only, gitignored, and must never be committed.
  - Cleared (rows before): `signals` (180), `signals_history` (369), `scan_log` (2), `context_cache` (21). `portfolio_state`, `swing_signals`, `swing_events`, `swing_sleeve_status`, `swing_ledger`, `news_items`, `news_labels` and `analyst_snapshots` were already empty.
  - Kept, unchanged: `earnings_calendar` (1,710), `ticker_metrics` (515), `delisted_tickers` (0). No other tables exist; the `recommendations` view rebuilds from the tables.
  - Afterwards, `swing_sleeve_status` was reseeded from `config/swing_sleeves.json` (T, E, N, P, I all SHADOW). There was no `signals-ledger` branch to delete.

- **2026-10-11: profitability program completed** (see that section). Production then applied the full-hold earnings blackout, the event lock and the stop cap / R:R floor (about 2–3 new ideas a month: run 38122679781, 127 ideas in 49 months, R:R floor on). Later the same day the R:R floor was turned off (commit 03e2169); the configuration without it averages about 45 ideas a month (run 38500883442, 2,227 ideas), with far fewer in earnings season (see "Live Ideas configuration backtest" and "Live vs backtest funnel"). Evidence comes from run 38122679781. The final verdict is no edge.

- Import errors in the universe provider and Supabase client were fixed. A project report claims 39 regression suites passed and a benchmark dry run succeeded.
- The hosted nightly workflow completed on 2026-10-09 but, because of the one-session cache lag and an unmigrated `reference_entry_price` column, it published ideas from stale bars and dropped every optional field. Both are fixed in code, and `supabase/migration_2026_10_10_fundamentals.sql` (applied 2026-10-10) adds those columns and the fundamentals provenance columns.
- Yahoo blocks GitHub's runners, so fundamentals now come from SEC EDGAR first. The `SEC_USER_AGENT` repository secret (a name and contact email) is set; refresh run 38056801266 made 31 of 31 SEC requests successfully. Without it, fundamentals fall back to Yahoo and stay mostly empty in CI.
- Survivorship in both backtests:
  - The cache_start run uses the 2025-02-13 cache constituents (516 stocks) from 2022-10-21, so results before the universe date are survivorship-inflated.
  - The production-universe run applies today's security master to the whole window, so stocks that delisted are missing throughout, which flatters small caps.
  - The late period (from 2025-04-09) is the cleaner test.
- Earnings blackout (user-approved 2026-10-10): `EARNINGS_BLACKOUT_DAYS` now counts NYSE trading sessions after the scan date up to and including the report date (`trading_sessions_between` in `src/utils/market_date.py`, which applies the NYSE holiday rules). Before this it counted calendar days. `days_to_earnings` stays in calendar days, because that is what the card shows. Since 2026-10-11 the full-hold rule replaces this window for new ideas (see Profitability program, Phase 2), and the backtest tests both on SEC 8-K item 2.02 dates.
- **Universe (user decision 2026-10-10): keep the broad universe.** `UNIVERSE_SOURCE` stays `expanded`: 5,598 common equities, about 2,750 of them liquid. Strategy evidence now comes from the production-universe backtest run 38059174571, adopted into `config/strategy_performance.json`, so scores and cards are measured on the universe the scan covers. Delisted stocks are missing from that run, which flatters small caps.
- **Recommendation data reset (2026-10-10):**
  - Why: a clean start after adopting the production-universe evidence. The existing ideas had been scored with the 516-stock evidence and the pre-fix pipeline.
  - How: `scripts/clear_and_reset_db.py --yes`. It first backed up all 8 tables (7,305 rows) to `backups/supabase_20261010T164159Z/`, which is kept locally only, gitignored, and must never be committed.
  - Cleared: `signals` (611 rows), `signals_history` (3,539), `scan_log` (21), `context_cache` (908) and the decommissioned `portfolio_state` (1).
  - Kept, unchanged: `earnings_calendar` (1,710), `ticker_metrics` (515), `delisted_tickers` (0). The `recommendations` view rebuilds from the tables.
  - First scan after the reset: nightly run 38068760022, market date 2026-10-09, status success, 3 ideas (TEVA, SNOW, PBT). Refresh run 38069398766 reconciled all three.
- CI failed on every push because `get_client()` called `sys.exit()` without secrets. This is fixed: the suite passes 40/40 with and without Supabase credentials.
- The earlier backtest figures (−0.45% OOS expectancy) came from a harness that did not run the production pipeline, so they are superseded.
- **Evidence basis (adopted 2026-10-10): production-universe run 38059174571.**
  - 7,261 issued ideas: −0.50%/idea beta-adjusted (CI −1.14 to +0.20), late period −0.32. There is no edge.
  - All setups, beta-adjusted %/trade: Trend Following −0.77, Pullback −0.48, Cross-Sectional −1.05, Mean Reversion +0.01, Sector Rotation −0.73.
- Earlier cache_start (516-stock) run (2026-10-10, with 52-Week High switched off): 2,984 issued trades.
  - Net +0.66%/trade (CI +0.05% to +1.29%). That CI excludes zero, but only because the market rose; the raw `edge_verdict_*` therefore reads "positive" and must not be taken as an edge.
  - Excess vs SPY −0.21%/trade (CI −0.71% to +0.31%). Beta-adjusted −0.18%/trade (CI −0.63% to +0.29%), mean β 0.92. Late period (1,110 trades): beta-adjusted −0.26%/trade (CI −1.18% to +0.72%). There is still no selection edge.
  - Before the switch-off (52-Week High on): 4,405 trades, excess −0.52%/trade, beta-adjusted −0.41%/trade (CI −0.90% to +0.04%).
- Previous run (2026-10-09; 516 stocks + 15 ETFs; Oct 2022 – Oct 2026; 4,917 issued trades):
  - Net expectancy was +0.39%/trade (95% block-bootstrap CI −0.21% to +0.93%), so **no edge was detected**.
  - Holding SPY over the same windows returned +0.94%/trade, putting **excess vs SPY at −0.55%/trade (CI −1.12% to −0.06%)**. The recommendations underperformed simply holding the index.
  - Almost no trades reach T2 or T3, and most exit at the holding-period limit.
  - Ideas that scored ≥65 did worse than all setups of the same strategy (52-Week High: +0.31% vs +0.66%), so the composite score is not adding selection value in this test.
  - The sample is almost entirely a bull market (bear/sideways: 74 trades).

## Research findings (2026-10-10, setup level)

Method: all 27,268 strategy setups from the production-pipeline backtest (Oct 2022 – Oct 2026), point-in-time features, forward net return minus SPY over the same window. Ranking power is measured as the monthly Spearman rank-IC (t-stat over months), with differences given as signal-month block-bootstrap 95% CIs. The sample is almost all bull market, so treat every result as provisional.

- **Momentum sub-score (45–50% of the trend and breakout weights) does not rank stocks.** IC: 52-Week High −0.02 (t −0.8), Cross-Sectional −0.04 (t −2.8), Pullback −0.03, Trend +0.01, Mean Reversion +0.04. It is not reliably positive in either half of the sample, and its quintiles are not monotonic.
- **The composite ≥ 65 cut adds nothing.** Excess per setup, ≥ 65 vs < 65: 52-Week High −0.44 vs −0.46, Cross-Sectional −0.68 vs −0.17, Trend −0.17 vs −0.35. Pullback setups never reach 65.
- **12-month return ranks better.** IC: 52-Week High +0.06 (t 1.8), Cross-Sectional +0.06 (t 2.3), Pullback +0.07 (t 3.2), positive in both halves, which matches the documented momentum anomaly. ATR% also "predicts" (IC +0.05 to +0.14), but that is beta in a rising market, not skill.
- **The entry-location gate keeps the worse setups.** Mean excess: BUY −0.46 (11,626), WAIT −0.26 (14,555), REJECT −0.11 (1,087). For Trend Following, BUY minus blocked is −0.30 (CI −0.60 to −0.03).
- **Fundamentals carry no information (point-in-time SEC, D/E coverage 82%).** Excess with the trait minus without it: D/E < 1 −0.01 (CI −0.27 to +0.28); current ratio > 1.5 +0.21 (−0.23 to +0.62); distress veto −0.01 (−0.54 to +0.53); P/E below median +0.16 (−0.13 to +0.50). Loss-makers beat profitable companies by +1.13 (+0.44 to +1.85), which is speculative beta in a bull sample, not a quality signal.

## Profitability program (pre-registered 2026-10-11)

Recorded before any of its backtests or IC studies were run. The definitions and keep/kill rules below are verbatim and are applied mechanically. Only the trials listed here may be run. Any other trial must be logged as an extra trial and reported as such. Nothing in this program guarantees profitability: the realistic best case is a few %/yr of beta-adjusted alpha with large tracking error, statistically indistinguishable from zero over 4 years for a 3–10-name book. Never write "edge" unless the EDGE CLAIM criteria pass.

**Definitions (verbatim):**
- Primary metric: beta-adjusted %/issued idea (existing beta_adjusted_pct), with signal-month block-bootstrap 95% CI (existing machinery), net of 10 bps/side.
- Periods: FULL (whole window) and LATE (signals from 2025-04-09).
- Paired diff: paired_block_diff of a variant vs production on the same pass.
- Random-stock placebo (new): for every issued idea of a book, draw a random stock from the same date's eligible liquid universe (price >= $5, ADV20 >= $5M, not event-locked), with the same entry rule (next open), same hold_days, the same stop distance in ATR multiples, the same costs. Repeat 200 times with fixed seeds. Report the book's percentile vs the placebo distribution, and the paired diff vs the placebo median with a block-bootstrap CI.
- Multiple testing: every variant run (including smoke-run failures that produce statistics) is appended to outputs/research_trials.jsonl (name, phase, git sha, params, n_ideas, mean beta-adj, CI, late mean, daily or per-idea return series path). Apply a Holm correction across all variants in a phase, and run arch.bootstrap.StepM (stationary bootstrap) on the per-signal-month beta-adjusted return series of all variants vs production.

**Keep/kill rules (verbatim, decided now, applied mechanically later):**
- R1 RISK-CONTROL FILTERS (Phase 2: earnings_full_hold, event_lock, rr_floor_stop_cap, and their combination): ADOPT unless the full-period paired diff vs production has a 95% CI entirely below zero (then KILL). Also report the left tail (5th-percentile idea return, worst idea, share of stops gapped through, share of ideas with earnings inside the hold). If the point estimate is below -0.10 in both periods but the CI includes zero, ADOPT and flag it in the report as "costs return; kept as a risk rule".
- R2 SELECTION/STRUCTURE IMPROVEMENTS (Phases 4-6 variants): ADOPT only if the paired diff vs production (post-Phase-2 production) is > 0 in BOTH FULL and LATE, AND the FULL CI excludes zero, AND it survives the Holm correction within its phase. If several pass, adopt the one with the largest FULL gain. Ties: prefer the one with fewer parameters.
- R3 SIGNAL ADOPTION (Phase 3 IC study, horizon 20 sessions, monthly non-overlapping rank IC on the liquid universe vs forward return minus beta x SPY): a signal or composite is "valid" if mean IC > 0 with Newey-West t >= 2.0, positive in both halves and in the LATE period. The pre-specified composite C6 is adopted as the ranking signal if valid AND its IC is >= the 12-1 momentum IC (paired monthly diff point estimate >= 0). Otherwise use 12-1 momentum alone if valid. Otherwise adopt nothing.
- R4 PATTERN FEATURES (Phase 5): a pattern feature is kept as a ranking input only if its INCREMENTAL IC (residualized on 12-1 momentum and 52w-high proximity each month) has t >= 3.0, positive in both halves. The hs_top_veto filter follows R2. Failing features stay computed and displayed only, or are removed if unused.
- R5 ML (Phase 7, gated): run ONLY if R3 adopted something. Adopt LightGBM only if its purged walk-forward OOS monthly rank IC exceeds the adopted signal's IC with a paired bootstrap CI above zero, in both halves and LATE. Otherwise KILL and delete the model code path (keep the research script).
- EDGE CLAIM (separate from adoption): the cards and CLAUDE.md may say "positive beta-adjusted edge (backtest)" only if the final production book has a FULL beta-adjusted CI > 0, LATE mean > 0, is above the 95th percentile of the random placebo, and survives StepM at 5%. Otherwise the cards keep the vs-SPY figure and add the plain line "Backtest: no edge vs SPY after beta; holding SPY did as well or better."

**Pre-registered trials (the complete list):**

| Phase | Rule | Trials |
|---|---|---|
| 2 Trade hygiene | R1 | `earnings_full_hold`, `event_lock`, `rr_floor_stop_cap`, `hygiene_all` (all three together) |
| 3 Signal IC (20-session horizon) | R3 | `MOM12_1`, `RESMOM`, `HI52`, `FIP` (used as −FIP), `REV21` (−), `RVOL252` (−), `C6` (equal-weight average of those six ranks). Reported only, never adoptable: `MOM63`, `beta252`, `MAX21`, `ADV20`, sector-ETF 12-1 momentum |
| 4 Selection / structure | R2 (Holm over these six) | `rank_select`, `cs_mom_12_1`, `momentum_rank_book`, `trail_after_t1`, `mr_liquid_only`, `no_rebound_entries` |
| 5 Patterns | R4 (features), R2 (veto) | Features `hs_top_confirmed_20d`, `inv_hs_confirmed_20d`, `double_bottom_breakout_20d`, `base_depth_pct`, `contraction_count`, `dist_to_neckline_atr`, `breakout_volume_ratio`; variant `hs_top_veto` |
| 7 ML (only if R3 adopts a signal) | R5 | `lightgbm_ranker` (purged walk-forward OOS) |
| Final | EDGE CLAIM | the final production book |

- Trials registry: `config/research_trials.jsonl` (committed), one JSON record per trial per run with its `run_id`. Each run writes `outputs/research_trials.jsonl` (`src/research/trials.py`, uploaded with the artifact, kept 90 days) and the workflow merges it into the committed file on main (`scripts/persist_trials.py`, deduplicated, retried when another run pushed first). Smoke runs that produce statistics are recorded too, marked `smoke`. Backfill 2026-10-20: 85 records from the 12 runs whose artifacts were still available, plus 116 local smoke records (`run_id` null); backtest run 38059174571 (2026-10-10, before the registry) has no artifact left.
- Phase 4 is skipped, along with Phase 7, if neither C6 nor MOM12_1 is valid under R3.

**Program progress:**
- Phase 1 (2026-10-11): measurement tools only, with no strategy change.
  - `src/research/` contains:
    - `trials.py`: the trials registry.
    - `placebo.py`: the random-stock placebo, plus a fast numpy exit engine that matches `evaluate_signal_outcome` on 1,500 random paths.
    - `costs.py`: the Corwin-Schultz half-spread with the pairwise overnight adjustment, the three cost scenarios and the break-even cost.
    - `stats.py`: Holm, Newey-West t, a paired month bootstrap with one-sided p-values, a StepM wrapper and the deflated Sharpe ratio.
    - `survivorship.py`: the S&P 500 member-day gauge.
  - Harness (`scripts/validate_backtest_pipeline.py`):
    - New flags: `--placebo N` (200 by default, 20 with `--limit`, 0 = off) and `--trial-phase`.
    - LATE is fixed at signals from 2025-04-09 (`LATE_FROM`).
    - Each book reports its cost scenarios and placebo percentile.
    - Holm and StepM run over the run's variants (`multiple_testing`).
    - The survivorship gauge is listed in the limitations.
    - Every book of every run goes into the registry. Smoke runs also write `production_backtest_summary*_smoke.json`.
  - The workflow `backtest_production_universe.yml` has new inputs `variants`, `trial_phase` and `placebo`. It installs `requirements-research.txt` (research only; `requirements.txt` is unchanged) and uploads the registry.
  - Corwin-Schultz caveat: daily high-low estimators overstate the spreads of liquid large caps (AAPL ≈ 0.25% half-spread, against about 0.01% in reality). Cost scenario (b) is therefore pessimistic for them. The break-even cost per side does not depend on the estimate.
  - Tests: `scripts/test_research_program.py`.
- Phase 2 (2026-10-11, R1): trade hygiene, GitHub run 38118783161.
  - Setup:
    - Production universe: 5,592 stocks, Oct 2022 – Oct 2026.
    - The SEC calendar covers 3,720 of 5,135 stocks with filings: 79,951 earnings events.
    - The baseline now applies the live fixed-days blackout and lets PEAD fire.
    - The rights-offering search hit 288 tickers.

    | Variant | Ideas | Beta-adj. %/idea (CI) | LATE | Paired vs production, full (CI) | Late | R1 |
    |---|---|---|---|---|---|---|
    | production (baseline) | 6,950 | −0.54 (−1.20 to +0.09) | −0.34 | — | — | — |
    | `earnings_full_hold` | 5,668 | −0.59 (−1.12 to −0.05) | −0.42 | −0.05 (−0.29 to +0.18) | −0.07 | ADOPT |
    | `event_lock` | 6,709 | −0.52 (−1.19 to +0.12) | −0.32 | +0.01 (−0.01 to +0.04) | +0.02 | ADOPT |
    | `rr_floor_stop_cap` | 162 | −0.64 (−1.40 to +0.17) | −1.10 | −0.11 (−0.95 to +0.73) | −0.76 | ADOPT, flagged "costs return; kept as a risk rule" |
    | `hygiene_all` | 127 | −0.34 (−1.16 to +0.50) | −0.45 | +0.19 (−0.68 to +1.06) | −0.11 | ADOPT |

  - Holm-adjusted one-sided p (variant > production): 1.00 / 0.66 / 1.00 / 0.95. StepM: no variant superior.
  - Left tail, production → `hygiene_all`:
    - 5th-percentile idea −12.9% → −7.1%; worst idea −48.4% → −9.7%.
    - Stops gapped through: 14.5% → 14.0%.
    - Ideas with earnings inside the hold: 16.4% → 0%.
  - **All three rules are now production defaults** (`EARNINGS_BLACKOUT_MODE = "full_hold"`, `EVENT_LOCK_ENABLED`, `RR_FLOOR_STOP_CAP_ENABLED`).
    - The R:R floor removes about 98% of ideas, because T1 is a median 0.8 R away. Expect about 2–3 new ideas a month instead of about 7 a day (R:R floor on; superseded the same day when the floor was turned off: about 45 a month, run 38500883442).
    - They apply to new ideas only. The open TEVA, SNOW and PBT ideas keep being tracked to their exits.
  - Royalty trusts (PBT among them) are excluded from the universe; they produced 0 issued ideas in the evidence run.
  - Live checks (tests): a TEVA-like idea is blocked by the full-hold rule (next report est. 2026-10-28, inside the hold). PBT is locked by its Form 425s since 2026-05-18. A SNOW-like stop of −14.2% exceeds the cap.
  - SEC calendar vs the stored `earnings_calendar`:
    - Overall, 88.6% of 1,656 match within ±1 session, just under the 90% target.
    - Among SEC 8-K item 2.02 filers the match is 97.2%.
    - Most misses (144) are foreign private issuers that report on Form 6-K and so have no SEC calendar. Only 28 recent dates truly disagree.
  - Production baseline book:
    - Placebo: 89.5th percentile. The paired diff vs the placebo median is −0.14 (CI −0.58 to +0.31). The placebo means have a fat right tail (95th percentile +2.34), probably from bad prices among randomly drawn small caps, so the median-based diff is the robust figure.
    - Costs: break-even −16.8 bps/side, so it loses before costs. With the Corwin-Schultz half-spread (mean 0.35%) the book is −1.24%/idea.
    - Survivorship gauge: 4.3% of S&P 500 member-days have no bar (44 members never seen).
  - PEAD now fires: 299 issued ideas at −0.24, and 8,417 setups at −0.53.
- Phase 3 (2026-10-11, R3): signal IC study, GitHub run 38119537011.
  - Setup: `scripts/research_signal_ic.py`, production universe (5,140 stocks with history), 47 monthly non-overlapping dates from Oct 2022. Target: 20-session forward log return − β252 × SPY.
  - Survivorship: today's security master is applied to the whole window, so delisted stocks are missing.

    | Signal | Mean IC | NW t | 1st half | 2nd half | LATE | R3 valid |
    |---|---|---|---|---|---|---|
    | MOM12_1 | 0.029 | 1.81 | 0.038 | 0.021 | 0.001 | no |
    | RESMOM (34 months) | 0.005 | 0.37 | 0.015 | −0.006 | −0.006 | no |
    | HI52 | 0.074 | 3.88 | 0.079 | 0.068 | 0.053 | yes |
    | −FIP | 0.003 | 0.25 | 0.008 | −0.003 | −0.015 | no |
    | −REV21 | −0.012 | −1.23 | −0.004 | −0.020 | −0.021 | no |
    | −RVOL252 | 0.097 | 5.21 | 0.121 | 0.073 | 0.059 | yes |
    | **C6** | **0.062** | **3.30** | 0.082 | 0.044 | 0.023 | **yes** |

  - Report-only signals (IC, NW t): MOM63 −0.007 (−0.47), β252 −0.058 (−2.62), MAX21 −0.071 (−4.45), ADV20 0.031 (2.91), sector-ETF momentum −0.021 (−1.34).
  - **Decision: C6 is adopted as the ranking signal.** It is valid, and C6 − MOM12_1 = +0.033 IC (CI +0.013 to +0.055). Phases 4 and 7 therefore run.
  - Reading:
    - C6's strength comes from low volatility and 52-week-high proximity: a low-risk / betting-against-beta tilt, measured beta-adjusted, in a bull sample.
    - Plain 12-1 momentum does not pass in this universe and window.
    - An IC is a ranking statistic, not a tradable return.

- Phase 4 (2026-10-11, R2, Holm over six): run 38122679781.
  - Production here is the post-Phase-2 book: 127 ideas, −0.34%/idea beta-adjusted (CI −1.16 to +0.50), LATE −0.45.

    | Variant | Ideas | Beta-adj. %/idea | Paired full (CI) | Paired late | Holm p | R2 |
    |---|---|---|---|---|---|---|
    | `rank_select` (C6 ≥ 80th pct) | 1,302 | −0.60 | −0.25 (−1.15 to +0.61) | −0.06 | 1.00 | KILL |
    | `cs_mom_12_1` (C6 top 10% screen) | 113 | −0.32 | +0.02 (−0.40 to +0.44) | +0.18 | 1.00 | KILL |
    | `momentum_rank_book` | 2,012 | +0.40 (−0.90 to +1.75) | +0.75 (−0.56 to +2.13) | +2.07 | 0.94 | KILL |
    | `trail_after_t1` | 126 | −0.34 | +0.00 (−0.18 to +0.20) | −0.10 | 1.00 | KILL |
    | `mr_liquid_only` | 127 | −0.34 | 0.00 | 0.00 | 1.00 | KILL |
    | `no_rebound_entries` (no Pullback / Mean Reversion ideas) | 127 | −0.34 | 0.00 | 0.00 | 1.00 | KILL |

  - Nothing adopted. StepM finds no variant superior.
  - `mr_liquid_only` and `no_rebound_entries` change nothing, because the 127-idea book holds no Mean Reversion or Pullback ideas (Pullback setups never reach 65).
  - The momentum rank book is the only positive point estimate. Its CI includes zero, and it is a different product (about 10 ideas a week), so treat it as a hypothesis, not a result.
- Phase 5 (2026-10-11, R4 / R2):
  - Setup: `src/patterns.py` uses ATR-zigzag and rolling-window pivots with confirmation indices (design adapted from neurotrader888/TechnicalAnalysisAutomation, MIT). The H&S, inverse H&S, double-bottom, flat-base / contraction and bull-flag templates are point-in-time; `scripts/test_no_lookahead.py` checks this.
  - R4, incremental IC residualized on MOM12_1 and HI52 (IC run 38119537011):
    - Only `hs_top_confirmed_20d` qualifies (+0.035, t 3.04, positive in both halves). Its sign is the opposite of a bearish pattern: recent H&S tops did slightly *better*.
    - The rest are not kept: inverse H&S −0.014; double-bottom breakout −0.037 (t −4.4); base depth −0.063 (t −4.6); contraction count +0.002; distance to neckline −0.012; breakout volume ratio −0.044 (t −4.9).
    - The kept feature is not used in ranking: C6 is the adopted signal, and R4 only permits keeping it. The features stay computed in research only.
  - R2: the `hs_top_veto` variant gives −0.02 (CI −0.07 to 0.00), late −0.06: KILL.
- Phase 6 (2026-10-11): display only.
  - Cards show the strategy's realized expected R and exit mix. T2/T3 are labelled "rarely reached in backtest (x%)" below a 10% hit rate. An idea issued without a known earnings date shows an earnings-unknown note.
  - Browser-local sizing guidance (see "What this is not").
  - An edge banner whose wording comes from `frontend/src/lib/backtest-verdict.ts`.
- Phase 7 (2026-10-11, R5): run 38120977022.
  - Setup: LightGBM on monthly feature ranks, purged walk-forward (one month purged), 34 out-of-sample months.
  - Out-of-sample IC 0.070 (NW t 3.66) vs C6 0.065 on the same months. Paired diff +0.005 (CI −0.035 to +0.043); first half −0.007.
  - **KILL.** There was no production model path to delete; the research code stays in `scripts/research_signal_ic.py --ml`.
- **Final verdict (2026-10-11, EDGE CLAIM, run 38122679781): no edge.**
  - The final production book: 127 ideas, 38 signal months.
    - Beta-adjusted −0.34%/idea (CI −1.16 to +0.50); LATE −0.45 (44 ideas).
    - Excess vs SPY −0.74 (CI −1.71 to +0.26); mean β 0.80.
  - Placebo: 80th percentile. The paired diff vs the placebo median is +1.35 (CI +0.40 to +2.21): stocks drawn at random with the same ATR-scaled plan did worse. This is not one of the EDGE CLAIM criteria.
  - StepM: nothing superior. Break-even cost: −7 bps/side.
  - None of the four EDGE CLAIM criteria passes. The cards say "Backtest: no edge vs SPY after beta; holding SPY did as well or better."
  - Evidence: `config/strategy_performance.json` was adopted from this run (108 fields reproduced). It now includes PEAD, expected R and the exit mix.
  - Trials run: 4 (Phase 2), 7 signals + 7 pattern features (Phases 3 and 5), 6 + 1 variants (Phases 4 and 5), 1 ML. Registry: `outputs/research_trials.jsonl` (local), with smoke runs marked.

#### Swing fix (2026-10-12 to 2026-10-14, branch `swing-fix`, PR #3)
- PR #2 had been merged with placeholder logic and fabricated results. Its research and live scripts used constants instead of inputs:
  - `c6_pct = 0.95`, EAR/AVOL percentiles `0.85`;
  - `has_8k_or_6k=True`, `has_neg8k=False`, `is_g0=True`;
  - a fixed $150,000 insider cluster, `rsi2 = 8.5`, `beta or 1.0`;
  - a noise "placebo".
  The sleeve results, the pattern "t < -2.5" statement and the replication figures previously recorded here were not produced by any run. They have been removed.
- Research and live now share `src/swing/` (`engine.py`, `data.py`, `live.py`, `exits.py`), so both use the same point-in-time definitions:
  - T uses C6pct;
  - E uses 8-K item 2.02 reactions, EAR vs the sector ETF, AVOL, and percentiles against the prior 63 sessions' announcers;
  - N uses real 8-K/6-K lookups with a 20:00 ET cutoff;
  - I uses the SEC Form 3/4/5 data sets plus live Form 4 XML;
  - G0 runs the real checks, and beta is BETA252;
  - the placebo is a `PlaceboEngine` subclass that draws random eligible stocks, 200 runs.
- Tests:
  - `tests/test_swing_pit.py`: placeholder scan, input variation, truncation look-ahead harness, G0 gates and placebo;
  - `tests/test_long_history.py`: guard against truncated price histories.
  CI runs pytest.
- Live job (`jobs/generate_swing_signals.py`):
  - It keeps its own incremental price cache (`swing-live-v2-*`).
  - It issues no BUYs unless the latest bar is the latest completed NYSE session, but still reconciles exits on stale data.
  - Only LIVE sleeves alert.
- The decide stage writes `config/swing_sleeves.json` and `config/swing/{decisions,replication,patterns}.json` only from a non-smoke GitHub run, with all five sleeves and replication present, at least 98% U1 price coverage, and the price-history check run. Each file records the run id.
- Run 38189718125 (2026-10-12) was not adopted. It reused cached files from a throttled run, and the split check had written NVDA from 2024 only. `scripts/build_long_history.py` now re-downloads every ticker, never replaces a cached file with a history that starts later, and stops retrying once a retry pass recovers nothing.

## Live Ideas configuration backtest (2026-10-14, GitHub run 38500883442, sha c88ab5e)

- Why: production applies the full-hold earnings blackout, event lock and stop cap with the R:R floor off (user decision 2026-10-11), a combination never backtested. The harness also gated the stop cap on the retired `RR_FLOOR_STOP_CAP_ENABLED`; backtest and live now share `trade_hygiene.rr_stop_enabled()` and `rr_stop_rejection()` (PR #6). Ad hoc measurement (`trial_phase` adhoc): no rule was changed or adopted.
- Window: signals 2022-10-21..2026-10-09 (996 sessions), production universe (5,592 stocks + 15 sector ETFs; survivorship as in the earlier production-universe runs), 10 bps/side, placebo 200.
- Ideas issued: 2,227 (2,216 closed, 11 censored). Per month: mean 45.2, median 36, range 0–145 (1 of 49 months with none).
- Ideas per trading day: mean 2.23, median 1; 0 ideas on 36.9% of days, 1 on 21.0%, 2–5 on 32.3%, 6+ on 9.7% (max 37).
- Candidates removed, in harness order (each count is among the survivors of the previous filter), from 387,741 scored setups:

  | Filter | Removed |
  |---|---|
  | Score < 65 | 360,641 |
  | Fixed-days earnings blackout (live earnings filter) | 2,979 |
  | Earnings full-hold | 4,848 |
  | Event lock | 821 |
  | Stop cap | 10,698 |
  | Entry-location gate | 3,339 |
  | Already an active idea / issued that day / invalid plan | 2,188 |
  | Issued | 2,227 |

- Results, beta-adjusted %/idea (signal-month block-bootstrap 95% CI):
  - FULL −0.42 (−1.04 to +0.15); excess vs SPY −0.48 (−1.16 to +0.15); mean β 0.88.
  - LATE (signals from 2025-04-09, 951 ideas) −0.36 (−1.46 to +0.66).
  - Placebo: 94.5th percentile; paired diff vs placebo median +0.49 (CI +0.00 to +0.98).
  - Break-even cost −11.2 bps/side (it loses before costs). With the Corwin-Schultz half-spread, −1.09 (−1.70 to −0.53).
  - Left tail: 5th-percentile idea −8.73%, worst idea −18.07%; 11.4% of stops gapped through; 0% of ideas with earnings inside the hold.
  - By strategy (ideas, beta-adj): Trend Following 1,853, −0.54; Mean Reversion 187, +0.58; Post-Earnings Drift 106, +0.32; Cross-Sectional Momentum 62, −1.20; Sector Rotation 8, −1.25. Exits: 1,264 expiry, 950 stop, 2 target.
- Verdict: no edge (every `edge_*_verdict` is NO_EDGE_DETECTED_CI_INCLUDES_ZERO; the EDGE CLAIM criteria fail: FULL CI includes zero, LATE mean < 0, placebo below the 95th percentile).
- Correction: with the R:R floor off, the live book issues about 45 ideas a month, not the 2–3 a month of the floor-on book (run 38122679781, 127 ideas).

## Card evidence switched to run 38500883442 (2026-10-14, PR #7)

- `config/strategy_performance.json` was adopted from run 38500883442 (all 108 setup-level fields reproduce). It replaces 38122679781, but the setup-level evidence is the same: it is measured on all setups (one open per strategy+ticker), which the R:R floor never touched. The two runs differ by one Cross-Sectional Momentum setup out of 23,108, so the score inputs are effectively unchanged.
- New, display only: per-strategy stats of the run's issued ideas (`issued_ideas_by_strategy`, copied to `frontend/src/lib/issued-evidence.json`). The cards show them, and any per-strategy stat with n < 100 shows "insufficient sample (n=X)" (`MIN_STRATEGY_SAMPLE`, `frontend/src/lib/strategy-sample.ts`).

  | Strategy | Issued ideas | Win rate % (95% CI) | Net %/idea (CI) | Beta-adj. %/idea (CI) |
  |---|---|---|---|---|
  | Trend Following | 1,853 | 50.0 (44.9 to 55.1) | +0.05 (−0.58 to +0.68) | −0.54 (−1.24 to +0.15) |
  | Mean Reversion | 187 | 70.1 (42.9 to 74.6) | +1.61 (−1.37 to +2.50) | +0.58 (+0.43 to +1.48) |
  | Post-Earnings Drift | 106 | 58.5 (49.0 to 63.8) | +0.96 (−0.51 to +2.03) | +0.32 (−0.44 to +1.66) |
  | Cross-Sectional Momentum | 62 | insufficient sample | | |
  | Sector Rotation | 8 | insufficient sample | | |

  - Mean Reversion's beta-adjusted CI excludes zero. This is not evidence of an edge: it is one strategy among several looked at, and at setup level Mean Reversion is +0.01 (CI −0.60 to +0.71).
- Survivorship: delisted stocks are missing from the universe, which flatters these results.

## Exit decomposition (2026-10-14, GitHub run 38580020684; research only)

- Question: does the loss come from the stop and exit mechanics or from what is picked?
  - Method: the 2,216 closed ideas of run 38500883442 were re-scored with fixed-horizon exits (no stop, no target; exit at the close of holding day h, with the fill bar as day 1). Same fill (next open), same point-in-time beta, 10 bps/side.
  - Placebo: the same `PlaceboEngine` draws (random liquid stocks, seed 20261011, 200 per idea) under the same exits.
  - `scripts/research_exit_decomposition.py`, workflow `research_exit_decomposition.yml`.
- Self-check: the engine's simulation of the live rules matches the harness's recorded returns (mean absolute difference 0.011 pp; 99.5% of ideas within 0.05 pp), and it reproduces the live book's placebo percentile (94.5).
- Results, beta-adjusted %/idea (signal-month block-bootstrap 95% CI):

  | Exit | Period | n | Book mean (CI) | Placebo mean | Placebo pct | Paired diff vs placebo median (CI) | Break-even bps/side |
  |---|---|---|---|---|---|---|---|
  | Live rules (stop, targets, hold) | FULL | 2,216 | −0.42 (−1.04 to +0.15) | −0.47 | 94.5 | +0.49 (+0.00 to +0.98) | −11.2 |
  | Live rules | LATE | 951 | −0.36 (−1.46 to +0.66) | +0.66 | 72.5 | +0.10 (−0.73 to +0.96) | −8.1 |
  | 5 days | FULL | 2,216 | −0.09 (−0.45 to +0.27) | −0.31 | 95.0 | +0.33 (+0.09 to +0.56) | +5.4 |
  | 5 days | LATE | 951 | −0.17 (−0.82 to +0.44) | +0.06 | 71.5 | +0.16 (−0.20 to +0.47) | +1.3 |
  | 10 days | FULL | 2,216 | −0.35 (−0.90 to +0.17) | −0.50 | 93.5 | +0.42 (+0.08 to +0.75) | −7.4 |
  | 10 days | LATE | 951 | −0.37 (−1.41 to +0.60) | +0.25 | 59.0 | +0.20 (−0.40 to +0.81) | −8.6 |
  | 20 days | FULL | 2,206 | −0.41 (−1.21 to +0.39) | −0.55 | 94.5 | +0.72 (+0.31 to +1.16) | −10.4 |
  | 20 days | LATE | 941 | +0.02 (−1.42 to +1.34) | +0.97 | 75.5 | +0.76 (−0.08 to +1.58) | +10.8 |

  - 10 ideas had fewer than 20 bars of data left; they are censored, not forced to close.
  - Placebo means have a fat right tail in the LATE period (for example, live rules: mean +0.66 against a 95th percentile of +0.71), probably from bad prices among randomly drawn small caps. The percentile and the paired median diff are the robust figures.
- Stop gap-through (run 38500883442, 710 initial-stop exits):
  - 9 ideas opened below their stop at the fill and exited there for about 0% (+0.007% mean).
  - 72 (10.1%) gapped through the stop during the hold. Overshoot past the stop: mean 1.33%, median 0.49%, 95th percentile 6.16%, max 10.12%. Planned vs realized loss from the fill on those 72: 6.10% vs 7.34%.
  - Across all stop-outs during the hold: planned 6.14% vs realized 6.27%. 18 losses exceeded 10%; the worst were FOXA −17.1% (planned −7.8%), M −16.2%, LAUR −14.9% and NVS −13.0%.
  - Some planned losses exceed the 10% cap because the cap is measured from the signal close and the fill opened higher.
- Reading:
  - The stop and exit mechanics are not the main source of the loss. With no stop and no target, a 20-day hold loses the same as the live rules (−0.41 vs −0.42). Gap-through adds about 0.13 pp per stop-out. The stop cap binds on average.
  - The loss grows with the holding period: about −0.02%/idea/day at 5 and 20 days.
  - Random stocks from the same universe also lose after beta in the FULL period at every horizon (−0.31 to −0.55). The negative baseline is the universe vs SPY over these windows (survivorship-flattered small caps, a size factor that beta leaves in), not the exits.
  - Selection: in the FULL period the book beats the placebo median at every horizon, with CIs excluding zero (+0.33 to +0.72). In the cleaner LATE period every paired CI includes zero and the placebo percentiles are 59–76. The selection information is not confirmed out of sample.
- Survivorship: delisted stocks are missing from both the book and the placebo universe, which flatters results.

## R:R floor on vs off (2026-10-14, report only)

- Why it was turned off:
  - Commit 03e2169 (2026-10-11, "Phase 0: R:R floor off (user decision)") split `RR_FLOOR_STOP_CAP_ENABLED` into `STOP_CAP_ENABLED = True` and `RR_FLOOR_ENABLED = False`. The commit and CLAUDE.md record it only as "user decision, not a tested result".
  - No reason is recorded in the commits, the docs or the session transcript.
  - Documented context: the Phase 2 record (commit 8c4157a) notes the floor removed about 98% of ideas (T1 is a median 0.8 R away), leaving about 2–3 new ideas a month, and R1 flagged `rr_floor_stop_cap` "costs return; kept as a risk rule".
- Side by side (both production-universe runs, same window, 10 bps/side, placebo 200):

  | | Run 38122679781 (floor on) | Run 38500883442 (floor off) |
  |---|---|---|
  | Ideas | 127 | 2,227 |
  | Ideas / month | 2.6 | 45.2 |
  | Beta-adj. %/idea (CI) | −0.34 (−1.16 to +0.50) | −0.42 (−1.04 to +0.15) |
  | LATE | −0.45 (44 ideas) | −0.36 (951 ideas) |
  | Placebo percentile | 80.0 | 94.5 |
  | Break-even bps/side | −7.2 | −11.2 |
  | 5th-percentile idea | −7.07% | −8.73% |
  | Worst idea | −9.66% | −18.07% |

  - Neither passes the edge criteria. The floor shrinks the left tail mostly by issuing 17× fewer ideas.
- Survivorship: delisted stocks are missing, which flatters both runs.

## Live vs backtest funnel (2026-10-20; diagnosis, no rule change)

- Question: since the 2026-10-14 reset the nightly scan published one idea (OBE, 2026-10-16) in five sessions (2026-10-12 to 10-16), against "about 45 a month" (2.2 a session) in run 38500883442.
- Live: nightly runs 38482415942 and 38495006619 (both 10-12), 38519581800 and 38588371160 (both 10-13), 38688490634 (10-14), 38857173638 (10-15) and 39006338293 (10-16).
  - All status success. No `[STALE DATA]`, `stale_tickers_skipped` 0, earnings provider budget 0.
  - About 2,540 liquid tickers per run, 271 candidates a session.
  - Counts below come from `signals_history`, latest run per scan date.
- Backtest: per-session funnel from GitHub run 39355364038 (same configuration; harness now writes `production_backtest_funnel_by_date*.csv`). It reproduces run 38500883442: 2,213 ideas, −0.43%/idea beta-adjusted.
- Per session (mean). Live order: earnings filter, stop cap, full-hold, event lock, entry gate. Backtest order: fixed-days, full-hold, event lock, stop cap, entry gate.
- Caveat (added 2026-10-20): the two sides applied the stages in different orders, so only the totals compare, not the per-stage counts. "Score ≥ 65" also compares two formulas: live scores then included analyst and news context, the backtest never did. Both are fixed (see "Parity correction"); from run 39384088732 the harness uses the live order.

  | Stage | Live 10-12..10-16 (5 sessions) | Backtest, all sessions | Backtest, Octobers | Backtest, Oct 10–20 of 2023–25 | Backtest, last 20 sessions |
  |---|---|---|---|---|---|
  | Scored candidates | 271.4 | 389.3 | 326.8 | 352.8 | 336.5 |
  | Score < 65 | 245.2 | 362.2 | 306.7 | 336.6 | 317.7 |
  | Score ≥ 65 | 26.2 | 27.1 | 20.1 | 16.2 | 18.8 |
  | Already active / same ticker that day | 0 | 2.2 | 1.1 | 1.0 | 1.7 |
  | Fixed-days earnings filter | 0.2 | 3.1 | 3.3 | 1.7 | 0.5 |
  | Earnings full-hold | 8.4 | 4.8 | 5.8 | 7.0 | 6.3 |
  | Event lock | 0 | 0.8 | 0.5 | 0.4 | 1.0 |
  | Stop cap | 17.0 | 10.7 | 6.4 | 4.9 | 6.3 |
  | Entry-location gate | 0.4 | 3.3 | 1.8 | 0.9 | 2.1 |
  | Issued | 0.2 | 2.22 | 1.16 | 0.39 | 1.05 |

- Reading:
  - The score stage is not the gap: live passes 26 candidates a session at ≥ 65, as many as the backtest average and more than the backtest's mid-October sessions.
  - The hygiene stage removes almost everything in mid-October, live and in the backtest alike. Backtest October is the lowest month after April (1.16 a session). Oct 10–20 of 2023–2025 issued 9 ideas in 23 sessions, 0.39 a session; 2023 had none in 9 sessions.
  - At the backtest's mid-October pass-through (2.4% of score-qualified candidates), the live week's 131 candidates imply about 3 ideas. One was issued (Poisson probability of one or fewer ≈ 0.17).
  - "About 45 a month" is an annual average: by month the backtest issues 1.05 (April) to 3.75 (November) a session.
  - If the stop cap were off, the full-hold rule alone would block 109 of the 131 (83%). All 47 actual full-hold rejections used estimated dates; only 2 were blocked by the ±5-session band alone.
  - Of the 22 candidates full-hold would let through, 9 have no known earnings date (E, BTE, EDU, VET, OBE, TTE: foreign 6-K filers). In reporting season the unknown-date policy (issue and flag) mostly lets through names whose report probably falls inside the hold. OBE's 6-K history (2025-10-30, 2026-05-07, 2026-07-30) points to about 2026-10-29, inside its hold.
- Live-vs-backtest mismatches found (each reported for a decision; none changed):
  - Context cache: `context_cache` keeps the analyst target but not the analyst rating, so a cache hit loses the 10-point buy-rating bonus. Context falls 25 points (100 → 75, 62.5 → 37.5) and composites 2.5–3.75. The two scans of 2026-10-12 on identical prices had 19 and 9 candidates at ≥ 65. The backtest never has context (weights renormalized).
  - PEAD: live finds the last report only in the weekly-refreshed `earnings_calendar` (1,710 tickers) and counts days from the run date. The backtest uses SEC 8-K item 2.02 dates for every filer and the bar date. Live PEAD produced 0 candidates in five sessions; the backtest averages 19 a session, 4.7 in Oct 10–20.
  - Market date: the scan takes its market date from SPY's latest cached bar. A run before Yahoo posts the session (runs 38482415942 and 38495006619, after the 2026-10-13 close) silently scans the previous session instead of logging `stale_data`.
  - Audit: `rejected_signals_to_insert` is reset after the scoring loop (`jobs/generate_signals.py` around line 1491), so candidates that fail scoring validation are never logged. Reruns of a scan date duplicate `signals_history` (10-12: 356 rows for 178 candidates; 10-13: 520 for 260).
- Survivorship: the backtest universe is today's security master, so delisted stocks are missing, which flatters results.

## Parity correction (2026-10-20; PRs #14–#18)

- Goal: the live Ideas scan implements exactly the configuration the backtest measures, so the forward test is an out-of-sample check of it. No rule was loosened to raise the idea count.
- Root causes (each a live-vs-backtest difference):
  - Context in the score: live composites included analyst and news context (weight 0.10–0.20 by strategy); the backtest never has it. A setup at 65 in the backtest scored about 68.5 live with context 100 and about 62 with context 37.5.
  - Earnings-date look-ahead in the backtest: the fixed-days rule, the full-hold rule (`confirmed = [e.reaction ... if e.reaction > d]`) and Pullback's earnings buffer read the actual later 8-K date. Live only has estimates.
  - Unknown earnings dates: issued and flagged in both; now rejected in both (user decision).
  - PEAD: live read the last report from the weekly `earnings_calendar` (1,710 tickers) and counted days from the run's clock; the backtest used SEC 8-K item 2.02 dates and the bar date. Live PEAD found 0 candidates in the week of 2026-10-12; the first parity scan found 3.
  - Live earnings filter: news sentiment > 0.20 could override the fixed-days blackout and ≤ −0.30 could veto it; the backtest had neither.
  - Market date from SPY's latest bar (a run before the bars were posted scanned the session before); audit rows of scoring failures dropped; reruns duplicated `signals_history`.
- Changes:
  - PR #14: `CONTEXT_SCORE_COMPONENTS = ()`; context is display-only (`CONTEXT_DISPLAY_COMPONENTS`); news no longer reaches the earnings filter. Test `tests/test_score_parity.py`.
  - PR #15: `src/earnings_pit.py` (SEC 8-K item 2.02 reports accepted by 20:00 ET) feeds PEAD, Pullback and `trade_hygiene.earnings_gate` in live and backtest; next report = point-in-time estimate with the ±5-session band; unknown → rejected (`REJECT_UNKNOWN_EARNINGS`); harness hygiene order = live order (stop cap, earnings, event lock).
  - PR #16: market date = latest completed NYSE session from the run's clock; lagging bars → `stale_data`. Test `tests/test_market_date_guard.py`.
  - PR #17: scoring failures logged; `signals_history` idempotent per scan date + ticker + strategy; `scripts/dedupe_signals_history.py`.
  - PR #18: `--replay-session` parity replay (`parity_replay.yml`, `scripts/parity_replay.py`) and the `stop_cap_off` variant.
- Unknown earnings dates before the change (run 39355364038 issued ideas, beta-adjusted %/idea, signal-month block-bootstrap 95% CI):

  | Period | Unknown date | Known date | Unknown − known |
  |---|---|---|---|
  | FULL | +0.34 (−0.80 to +1.43), n 341 | −0.57 (−1.22 to +0.05), n 1,861 | +0.91 (−0.28 to +2.01) |
  | LATE | +0.68 (−1.10 to +2.16), n 187 | −0.62 (−1.82 to +0.52), n 763 | +1.29 (−0.74 to +2.77) |

  Rejecting them removed ideas that did better in this sample; every CI includes zero.
- Supabase (approved): after PR #17, `scripts/dedupe_signals_history.py --yes` backed up `signals_history` (2,033 rows) to `backups/supabase_20261020T064853Z/` and removed the earlier run's rejected rows: 2026-10-12 356 → 178, 2026-10-13 520 → 260; 2,033 → 1,595 rows.

### Parity run (GitHub run 39384088732, sha 4d2f2b7; extra trial "parity-correction-extra")

- Logged in the trials registry (now `config/research_trials.jsonl`) as an extra trial (a parity correction, not a rule search), with the stop-cap trial in the same pass.

  | | Run 38500883442 (before) | Run 39384088732 (parity) |
  |---|---|---|
  | Ideas issued | 2,227 | 1,663 |
  | Ideas a month (mean / median) | 45.2 / 36 | 33.8 / 26 |
  | Ideas a session | 2.22 | 1.66 |
  | Beta-adj. %/idea FULL (CI) | −0.42 (−1.04 to +0.15) | −0.79 (−1.39 to −0.24) |
  | LATE (CI) | −0.36 (−1.46 to +0.66), n 951 | −0.95 (−2.06 to +0.06), n 672 |
  | Excess vs SPY | −0.48 | −0.82 |
  | Placebo percentile; paired diff vs placebo median (CI) | 94.5; +0.49 (+0.00 to +0.98) | 85.5; +0.30 (−0.20 to +0.77) |
  | Break-even cost | −11.2 bps/side | −29.5 bps/side |
  | 5th-percentile / worst idea | −8.73% / −18.07% | −8.93% / −18.58% |
  | Ideas with a report inside the hold (actual, ex post) | 0.0% (look-ahead) | 6.7% (of 1,646 with SEC dates) |

- Ideas a session by calendar month (parity run): Jan 0.99, Feb 2.87, Mar 0.77, Apr 0.69, May 1.64, Jun 1.04, Jul 1.65, Aug 2.07, Sep 1.96, Oct 0.76, Nov 3.32, Dec 2.29 (before: Jan 1.83, Feb 3.44, Mar 1.16, Apr 1.06, May 2.06, Jun 2.12, Jul 2.01, Aug 2.47, Sep 2.85, Oct 1.13, Nov 3.77, Dec 2.93).
- Funnel (live order): 387,275 scored; 27,000 at ≥ 65; stop cap 15,964; earnings unknown 1,256, fixed days 1,355, full hold 2,512; event lock 233; entry gate 2,424; issued 1,663.
- By strategy (issued ideas, beta-adj.): Trend Following 1,347, −1.03 (CI −1.65 to −0.37); Mean Reversion 157, +0.54; PEAD 100, +0.34; Cross-Sectional 42, −0.60; Sector Rotation 8, −1.25.
- Verdict: the FULL beta-adjusted CI is below zero (`edge_beta_adjusted_verdict_all` NEGATIVE_EDGE); LATE includes zero. The earlier figures were flattered by the earnings look-ahead and by the unknown-date ideas (+0.34). No EDGE CLAIM criterion passes.
- Evidence adopted from this run: `config/strategy_performance.json` (108 setup-level fields reproduce) and `frontend/src/lib/issued-evidence.json` (the cards' issued-idea lines; their label "Issued ideas (backtest, live filters)" is now accurate).

### Stop-cap trial (report only; same pass, extra trial)

| | Stop cap on (production) | Stop cap off |
|---|---|---|
| Ideas | 1,654 closed | 4,025 closed |
| Ideas a month (mean / median) | 33.8 / 26 | 82.1 / 68 |
| Beta-adj. %/idea FULL (CI) | −0.79 (−1.39 to −0.24) | −0.82 (−1.38 to −0.28) |
| LATE | −0.95 | −0.88 (CI −2.05 to +0.15) |
| Paired diff off − on, FULL (CI) | | −0.04 (−0.37 to +0.31) |
| Paired diff off − on, LATE (CI) | | +0.06 (−0.53 to +0.65) |
| Placebo percentile | 85.5 | 86.5 |

- The stop cap removes 59% of the ideas without a measurable effect on the return per idea in either period. Nothing was changed.

### Parity replay (GitHub run 39384095078, session 2026-10-19)

- The live nightly scan of 2026-10-19 (run 39377064887) and the harness's replay of the same session (prices re-downloaded, the live evidence file, OBE open as the book):
  - Issued sets equal: none on either side.
  - Candidates: live 238, harness 235; 232 in common, all at the same stage; largest composite gap 0.60 (DRI, at 49.5), four above 0.05, all below 65.
  - Differences: ABBV (Trend Following) and DEO (Cross-Sectional) were candidates in the harness only, both rejected by the stop cap. Cause: the strategy scan saw different price bars (the harness re-downloaded adjusted history on 2026-10-20; the live cache adds bars to history adjusted earlier). Six live-only candidates all scored below 65.
- Survivorship: the universe is today's security master, so delisted stocks are missing, which flatters every result above.

## Parity follow-up 2 (2026-10-20; PRs #20–#27)

- User decisions: Ideas go to SHADOW (PR #25); the stop cap stays on; a second nightly attempt at 04:00 UTC and a weekly full price refresh (PR #26). Nothing else changes the forward test's rules (it started with scan date 2026-10-19).
- Fixes:
  - PR #20, Cross-Sectional screen: live and backtest call `src/pipeline_steps.cross_sectional_screen`. Before, the backtest ranked only stocks with more than 265 bars and live took each ticker's own 64th row back, so the 15% cut-off differed.
  - PR #21, SEC unavailable: `earnings_sec_unavailable` (no `SEC_USER_AGENT`, no CIK mapping, fetch failed) is kept apart from `earnings_unknown` (filings read, no report), under the same switch. Live writes per-cause counts to `scan_log.error_message` and marks the run `degraded_sec` when SEC returned nothing usable; the harness counts the rule and sets `sec_degraded`.
  - PR #22, card earnings date: the card shows the date the gate tested (`trade_hygiene.gate_earnings_date`), labelled "estimated ±5 sessions", and warns with the gate's own test (band against fill .. hold + 2 sessions).
  - PR #24, trials registry: committed `config/research_trials.jsonl`, pushed by each research workflow (`scripts/persist_trials.py`); artifacts kept 90 days; backfilled with 85 records from 12 runs and 116 local smoke records. The first automatic push came from run 39451924637 (commit bcce3a5).
  - PR #23: backtest variant `allow_unknown_earnings` (the decomposition below).
- Parity replay of 2026-10-19 after PR #20 (GitHub run 39397672788). The issued sets are equal (none). Candidates: live 238, harness 243, 237 in common. Every one-sided candidate, before and after the fix:

  | Candidate | First replay (39384095078) | After PR #20 (39397672788) | Cause |
  |---|---|---|---|
  | DK, FLXS, NDSN, NUE, RGA / Cross-Sectional | live only (scores 38–63) | in both | the two screens (fixed) |
  | DEO / Pullback | live only (49.9) | live only (49.9) | dividend-adjusted bars (DEO ex-dividend 2026-10-16) |
  | ABBV / Trend Following | harness only, stop cap | harness only, stop cap | dividend-adjusted bars (ex-dividend 2026-10-15) |
  | DEO / Cross-Sectional | harness only, stop cap | harness only, stop cap | ex-dividend 2026-10-16, or the old live screen |
  | IGR / Cross-Sectional | harness only (33.7) | harness only (33.7) | monthly distributions in the window, or the old live screen |
  | HAS, GGB, JOE / Cross-Sectional | — | harness only (HAS 68.1 stop cap; GGB 55.6, JOE 59.4) | the new screen admits them; the live scan of 2026-10-19 still used the old one (or ex-dividend days 08-19 / 08-21 / 08-21 in the window) |

  - No candidate changes an outcome: the only harness-only ones at 65 or more (ABBV, DEO, HAS) fail the stop cap.
  - The live cache adds bars to history adjusted at an earlier download, while the harness re-downloads adjusted history. The weekly full refresh (PR #26) realigns them every Saturday; between refreshes an ex-dividend day can still move a candidate.
  - The first clean check of the shared screen is a replay of 2026-10-20, the first live session that used it.

### Decomposition run (GitHub run 39451924637, sha cf140e2; extra trial "parity-decomposition-extra")

The production book (the parity configuration with the shared screen) and `allow_unknown_earnings` were run in one pass. Beta-adjusted %/idea, signal-month block-bootstrap 95% CI; differences are paired signal-month bootstraps:

| Book | FULL | LATE |
|---|---|---|
| Run 39355364038 (earnings dates from the actual later filing; unknown dates issued) | −0.43 (−1.05 to +0.15), n 2,202 | −0.36 (−1.47 to +0.66), n 950 |
| `allow_unknown_earnings` (point-in-time dates; unknown dates issued) | −0.56 (−1.14 to −0.02), n 2,012 | −0.58 (−1.61 to +0.39), n 860 |
| Production (point-in-time dates; unknown dates rejected) | −0.77 (−1.37 to −0.23), n 1,651 | −0.95 (−2.06 to +0.07), n 672 |
| Parity run 39384088732 (old screen) | −0.79 (−1.39 to −0.24), n 1,654 | −0.95 (−2.06 to +0.06), n 672 |

| Step | FULL | LATE |
|---|---|---|
| Point-in-time dates (variant − run 39355364038) | −0.13 (−0.29 to +0.02) | −0.22 (−0.52 to +0.05) |
| Unknown-date rejection (production − variant) | −0.21 (−0.44 to −0.02) | −0.37 (−0.78 to +0.03) |
| Shared screen (production − parity run) | +0.02 (−0.00 to +0.04) | −0.00 (−0.03 to +0.02) |
| Total (production − run 39355364038) | −0.34 (−0.60 to −0.12) | |

- The variant's dated ideas are exactly the production set, so the rejection step compares the same ideas plus the 361 unknown-date ones (+0.41, CI −0.72 to +1.39).
- The shared screen changed 9 of 1,657 ideas (3 new, 6 dropped).
- Funnel: earnings unknown 1,235, SEC unavailable 16 (7 tickers without a CIK mapping), fixed days 1,349, full hold 2,503, stop cap 15,913, event lock 232, entry gate 2,410; issued 1,660, 33.9 a month (median 26).
- Placebo: percentile 88.5; paired diff vs the per-idea placebo median +0.30 (−0.18 to +0.77). The parity run gave 85.5 and +0.30 (−0.20 to +0.77). The placebo book means are right-skewed: a few extreme draws put their mean (−0.37) above their 95th percentile (−0.46).
- Verdict: the FULL CI is below zero (NEGATIVE_EDGE); LATE includes zero. No EDGE CLAIM criterion passes.
- Evidence: the cards' issued-idea figures (`frontend/src/lib/issued-evidence.json`) and the verdict line now come from this run. *Replaced by run 40205392302 (the same configuration with correct SEC acceptance times; follow-up to the 2026-10-26 report).*
  - The scoring evidence (`config/strategy_performance.json`) stays at run 39384088732 so live scores do not move during the forward test.
  - This run's setup-level aggregates differ slightly: win rate within 0.04 points and expectancy within 0.008%/setup for 5 strategies.

### Unknown-date ideas: left tail (run 39355364038, report only)

| | Unknown date (n 341) | Known date (n 1,861) |
|---|---|---|
| 5th-percentile idea | −9.23% | −8.66% |
| Worst idea | −14.67% | −18.07% |
| Initial-stop exits gapped through | 16.9% (21 of 124) | 10.3% (60 of 582) |
| A report inside the hold (actual, ex post) | 23.3% (77 of 331 with Yahoo dates; SEC has no item 2.02 for them) | 0.0% in this run (gated on the actual later filing); 6.7% under point-in-time dates (parity run) |

- The 77 unknown-date ideas with a report inside the hold averaged +3.70%/idea beta-adjusted and the other 254 averaged −0.68%.
- In run 39451924637 the 361 unknown-date ideas show the same shape: 5th percentile −9.05%, worst −13.58%, 15.9% of stops gapped (21 of 132); the known-date ideas show −8.89%, −18.58% and 13.3% (72 of 542).

### Robustness (production book, run 39451924637; run 39384088732 gives the same to the second decimal)

- Mean Reversion: 157 ideas in 3 signal months only (2022-10: 10, 2022-11: 100, 2022-12: 47), all in the 2022 bear market; +0.54. Without its best month (2022-10) +0.48. Leave-one-month-out range +0.48 to +0.79. A month bootstrap over 3 months is not informative.
- PEAD: 101 ideas in 10 months, 91% of them (92) from 2022-10 to 2023-02; +0.37 (−0.31 to +1.71). Without its best month (2022-10) −0.14 (−0.40 to +0.31). Leave-one-month-out range −0.14 to +0.59.
- Trend Following vs all other strategies:

  | | Trend Following | Others |
  |---|---|---|
  | FULL | −1.02 (−1.65 to −0.35), n 1,342 | +0.31 (−0.36 to +0.89), n 309 |
  | LATE | −0.95 (−2.09 to +0.11), n 642 | −0.88 (−2.45 to +1.16), n 30 |

  - The FULL gap comes from Mean Reversion and PEAD in late 2022 and early 2023. In LATE the others have 30 ideas and are no better.

## Data handling after the forward-test start (2026-10-21; PRs #28–#39)

Changes to data handling and display made after the forward test started. No rule, threshold or scoring input changed. `config/strategy_performance.json` stays at run 39384088732 and unknown earnings dates stay rejected (user decisions).

- Forward-test configuration: final from scan date 2026-10-20. The 2026-10-19 scan ran the Cross-Sectional screen from before PR #20 and issued nothing, so no forward-test data is affected.
- Fix 1, price history (PRs #28, #29, #37, #38, #39):
  - #28 reverted the Saturday force refresh of #26 before its first run. It wiped the cache inside the job that scans Friday's session, nothing checked completeness, and a partial cache would have stayed all week.
  - #29, design (a): the nightly's incremental download brings dividends and splits. A ticker with one after the last cached session is re-downloaded in full and its rows replaced; #39 makes that the whole cached span. A replacement must keep at least 98% of the cached bars. A failed refetch is retried every run, and the ticker gets no new idea and no lifecycle step until then. #37 does the replacement in one pass over the daily files.
  - Why (a) over (b):
    - history stays on one basis every night; with (b) it would be mixed for up to a week, and the incremental overlap leaves a step at every split;
    - the scan never depends on a full download;
    - it is the swing job's tested rule.
  - Timing on GitHub (`price_refresh_timing.yml`, no Supabase):
    - run 39633503248, the full universe (5,606 tickers), counting a heavy week of actions (since 2026-10-14): 441 s in total; the incremental download took 426 s, and refetching and replacing 199 tickers took 15 s;
    - 3 tickers stayed pending: JAN and PWRL are 2026 listings and OBAI did a 1-for-20 reverse split on 2026-10-19, so Yahoo's history is shorter than the cached rows;
    - a normal night is the nightly's download (324 s on 2026-10-21, run 39552049144) plus a few seconds of refetch;
    - the first attempt (run 39631673097) replaced none of 202 tickers, because the live cache keeps days older than the 500-day refetch start; that is the bug #39 fixed.
  - One-off rebuild (run 39634873548), outside any scan: the live cache had been built incrementally for weeks, so older dividends were still mixed in. A full adjusted download (5,606 tickers, 500 days, 505.5 s) went into a fresh directory. It passed every check: 99.98% of the tickers the live cache had on 2026-10-20 present, 100% of tickers with a year of history keep it, last bar 2026-10-20. It is saved as the newest nightly cache (`Linux-data-cache-v2-39634873548`), and 24 tickers that were short in the live cache now have a full year. On the rebuilt cache a normal-night refresh took 456 s and found nothing to refetch (run 39636361598).
- Fix 2, open ideas across splits (PR #30): before each replay, the stored stop and targets are rescaled by the ratio of the bars' scan-date close to the stored scan close when the two differ by more than 0.1% (`rebase_levels`, in the lifecycle and `validate_ranking`). Stored levels never change.
- Display and operations:
  - per-strategy card figures need at least 100 ideas and 12 signal months (#31);
  - `degraded_sec` is also set when more than 5% of the SEC reads failed to fetch (#32);
  - the latest scan's status and note show next to the scan date (#33);
  - SHADOW cards have no sizing guide and a neutral tier badge (#34);
  - the nightly HEAD check allows trials-registry commits (#35);
  - the parity replay runs every Saturday for a successful Friday nightly (#36).

### Parity replay of 2026-10-20 (GitHub run 39618808815; the first session on the shared screen)

- Issued sets are equal: none on either side. Candidates: live 347, harness 356, 346 in common. The live screen diagnostic on the live cache as the nightly used it (run 39631673097) ranked 5,482 stocks, top 822.

| Candidate | Live | Harness | Cause |
|---|---|---|---|
| WSM, ABBV, OSCR, RGA, TREX, FFIV / Cross-Sectional | — | candidates (TREX 68.9 earnings full hold; the others below 65) | live screen ranks 824, 830, 831, 832, 835 and 837, just below the live cutoff of 822. On the rebuilt (re-adjusted) cache the same session ranks them 793, 787, 817, 818, 821 and 824, with cutoff 823 (run 39636361598). So the cause is the live cache's mixed dividend adjustment; 11 more stocks are ranked after the rebuild, a minor part. |
| IGR / Cross-Sectional | — | 33.4 | Yahoo did not adjust IGR's history for its 1-for-3 reverse split on 2026-09-08: a false +147% 63-session return (live rank 50) on both sides; the longer harness history gives a candidate below 65 |
| MTN, APOG / Trend Following; DGX / Pullback | — | 65.3 entry gate; 62.9; 52.6 | ex-dividend 10-08, 10-20 and 10-06: the live cache's older bars are on an earlier adjustment (the 7-day overlap re-adjusts only recent bars) |
| CBC / Pullback | 51.6 | — | ex-dividend 2026-08-21: older bars on an earlier adjustment |
| Common, scores differ (DCOM 73.0 vs 74.5, both stop cap; ABBV TF 64.5 vs 63.9; DEO, DRI, SAIC, A) | | | ex-dividend 10-16, 10-15, 10-16, 10-09, 10-09 and 10-06: the same cause |

- No difference changes an outcome. The only ones at 65 or more are TREX, rejected by the earnings rule, and MTN, blocked by the entry gate.
- Every price-history cause is what the refetch (#29, #39) prevents from now on. The validated rebuild replaces what the live cache had accumulated.
- IGR is a provider error that no refetch can repair.

### 2026-10-22 follow-up (PRs #41–#49)

Data handling, tooling and display only; no strategy, scoring or threshold change.

- **#41, parity replay can fail:** before, every difference got a generic cause and the replay always exited 0. It now exits 1 when the issued sets differ, or when a candidate scoring 65 or more on either side has a different stage. The summary and the difference table go to the job summary. Under this rule the 2026-10-20 replay fails: TREX (68.9) and MTN (65.3) are candidates in the harness only.
- **#42, actions listed late:** before storing the overlap bars, each ticker's downloaded closes are compared with its cached closes on the overlap sessions before the last cached one. A difference above 0.05% refetches the ticker in full. This also catches re-adjustments that come with no event.
- **#43, tickers new to the cache:** a ticker with no cached bar before the overlap window is refetched in full, once (the attempt is recorded). Open and pending ideas' tickers are always downloaded; the nightly saves them with the cache for the rebuild. A bar without a close is never stored (newer pandas kept close-less rows).
- **#44, short refetches:** a refetch shorter than the cache is accepted when the next night's refetch repeats its first date and bar count.
- **#45 and #49, unadjusted splits** (`src/data/splits.py`, live and harness):
  - **Live:** a split whose close-to-close move matches the unadjusted move 1 ÷ ratio flags the ticker. A flagged ticker gets no new idea, no lifecycle step and no Cross-Sectional ranking, and is refetched with actions nightly until Yahoo adjusts it.
  - **Harness:** a flagged ticker's bars from the split on are dropped.
  - **#49 (deviation from the rule as specified):** only splits of at least 5-for-4 are checked. Below that the move test cannot separate a stock dividend listed as a split (SCCO 1.008, GAB 1.01, SNFCA 1.05) from an ordinary day. The first replay under #45 (run 39702117760) truncated 58 harness tickers on such events, BDX from 2022 among them.
- **#46, fail closed:** an idea without its scan-date bar gets no lifecycle step and no `validate_ranking` evaluation. Such ideas, and pending and flagged tickers, go into `scan_log.error_message`, which the app shows whenever it is not empty.
- **#47, monthly rebuild:** first Sunday of the month at 12:00 UTC, with a drift report (closes moved > 0.1%, newly 252+ bars, fewer bars, split flags) in the job summary before any swap. Coverage is now measured on the live cache's last session, and history counts closes, not rows.
- **#48, ranking dumps:** `cross_sectional_ranking` for the replay (harness) and the live cache (any saved cache key).

#### Split sweep and first monthly-style rebuild (run 39701680622, passed, saved as `Linux-data-cache-v2-39701680622`)

- Coverage of 2026-10-20: 99.98%; tickers keeping a year of bars: 99.98%; last bar 2026-10-21; 488.9 s.
- An earlier attempt (run 39700279150) refused correctly on two bugs in its own checks, which #47 fixed.
- Drift report:

  | Item | Count | Tickers |
  |---|---|---|
  | Closes moved > 0.1% | 3 | AXNX, DKI, EHGO |
  | Newly at 252+ bars | 2 | AXNX, DKI |
  | Fewer bars | 3 | AGNT, BURU, ISNR |
  | Unadjusted split, rule of #45 | 40 | see below |

- Flagged under #45: AIM, BDAI, BRTX, BTLN, BTOC, BURU, CAPS, CPOP, CYCU, DHY, DLXY, FRGT, GAB, GIBO, GMEX, GP, GTBP, HLSQ, HUBC, IGR (2026-09-08), IPDN, IQST, JRI, KNDI, METCB, MTNB, NFE, NXXT, OBAI, OPTT, PFSA, SCCO, SKIN, SNFCA, SOAR, SRTM, UTF, VIVK, WCT, YAAS.
- Six of them are stock dividends listed as splits and drop out under #49: SCCO, METCB, SNFCA, GAB, JRI, UTF. The nightly recomputes the flags on every refresh.

#### Cross-Sectional ranking on 2026-10-20 (report only)

Sources: the live ranking from the cache the 2026-10-20 nightly saved (`Linux-data-cache-v2-39552049144`, run 39704947240), and the harness ranking from a replay under the corrected split rule (run 39704943366). Downloaded on 2026-10-22, so dividends since the session move a few harness returns.

| | Live | Harness |
|---|---|---|
| Stocks ranked | 5,482 | 5,470 |
| Cutoff (top 15%) | rank 822, 63-session return 14.30% | rank 820, 13.79% |
| FFIV | rank 837 (14.00%) | rank 814 (14.00%), inside |

- **Ranked live only, 26 stocks:** APRE, CPOP, DFNS, DFSC, DLXY, FRGT, GIBO, GMEX, HLSQ, HUBC, IPDN, JL, KGEI, KNDI, NFE, NXDR, NXXT, OPTT, PFSA, POCI, PPCB, PRE, QXL, SRXH, TECX, YAAS.
  - Every one is a split Yahoo left unadjusted, which the harness truncates at the split.
  - Eleven sat inside the live top 822 on false returns: NFE +1,027% (rank 7), IPDN +772%, CPOP +760%, KNDI +417%, DLXY +340%, OPTT +206%, GIBO +100%, NXXT +52%, YAAS +37%, KGEI +30%, HLSQ +15%. They pushed every real stock 11 ranks down, which is why FFIV, OSCR, RGA and TREX (identical returns on both sides) fell below the live cutoff.
  - From 2026-10-22 the live ranking leaves flagged tickers out (#45).
- **Ranked by the harness only, 14 stocks:**
  - AXNX, DCM, FFR, GCDT, IRLA, LCU, LUMN, POM, RNTZ, SKYD, SRTM and WORX had 0–22 closes in the live cache's last 120 days. They had joined the download list and got only the overlap bars; #43 refetches them.
  - CIG-C and RDIB had 84 closes but lacked one of the two closes the screen compares (thin trading).
- WSM and ABBV differ in return as well as rank: dividends re-adjusted their history between the two downloads.

### 2026-10-25 follow-up (PRs #51–#54)

#### 2026-10-21 is a forward-test gap (user decision)

- **Nightly run 39730873219** (started 05:56 UTC on 2026-10-22).
  - It restored `Linux-data-cache-v2-39701680622`, saved by the split sweep and rebuild that started at 00:46 UTC, i.e. 20:46 ET on 2026-10-21. Yahoo had then posted the 2026-10-21 bar for only some tickers.
  - The newest cache file was dated 2026-10-21, so the log says "INCREMENTAL: Cache already covers 2026-10-21" and "Skipping network download".
  - `[FRESHNESS]` skipped 5,148 of the 5,605 cached tickers, which leaves about 457 with a 2026-10-21 close.
  - The Cross-Sectional screen selected 60 candidates from that fraction of the cross-section. Overall 153 tickers were scanned, 2 qualified, none issued.
  - `data_is_stale` used the same newest-date test, so `scan_log` said `success` (error_message: the split note). The 04:00 attempt (run 39754284001) therefore exited in 34 s.
  - The lifecycle safeguard skipped reconciliation ("48 < 50 tickers scanned").
- **Lifecycle:** OBE (scan 2026-10-16, filled 2026-10-19) was the only idea open on 2026-10-21. The 2026-10-22 nightly (run 39908280498) downloaded the overlap from 2026-10-14, which filled 2026-10-21 for every ticker. It replayed OBE's whole path: open, day 4 of 15, stop 11.04. No stop or target day was missed or misdated.
- **Nothing was issued on 2026-10-21.** The session is left out of forward-test counts, with no backfill.
- **Replay of 2026-10-21 (run 40188068848), report only:** the harness would have issued WOR / Trend Following. Candidates: live 2, harness 330.
- **`scan_log` correction (decision 2):**
  - the row was backed up to `backups/scan_log_20261021_20261025T111714Z/` (local);
  - the update to `stale_data` with the stale count was blocked by the session's permission rules and waits for the user to run or approve it. *Done on 2026-10-25* (decision 1 of the 2026-10-26 follow-up).
- **Fixes:**
  - #52: "cache already covers" is decided per ticker. Tickers without a close on the session download the overlap.
  - #53: more than 1% of tickers skipped as stale makes the run `stale_data`, withholds new ideas, and lets the 04:00 attempt rescan.
  - #54: the rebuild measures coverage on the session the saved cache claims, and drops it below 99%.

#### Saturday replay of 2026-10-23 (run 40107310542): an exception, not the parity rule

- `live_stage` crashed on a NaN rejection reason in step 5 (`--print-open`, so the harness ran without the open book) and in step 7, the comparison. *Corrected (2026-10-26 follow-up):* the pandas version did not cause it. pandas 3.0.6, used from mid-September, already loads a missing reason as NaN, and `live_stage` crashes the same way on 3.0.6 and 3.1.0. The trigger was the session: only issued ideas have no rejection reason, and 2026-10-23 was the first replayed session with issued ideas (2026-10-19 and 2026-10-20 issued none). The comparison had never run on such a session, and the tests before #51 mocked `load_live`, so none fed it rows as Supabase returns them.
- #51 fixes it: an idea without a rejection reason is issued, whatever its outcome since.
- Comparing the run's own harness file with the fixed code, and the clean rerun (run 40187907646, passed, open book OBE, RS, URI), give the same result:

  | | Live | Harness |
  |---|---|---|
  | Issued | NSC, OMC, UNP (Trend Following) | NSC, OMC, UNP |
  | Candidates | 459 | 458 |
  | Common candidates, stage or score differs | 0 of 457 (corrected from 456: 459 = 457 + 2, 458 = 457 + 1) | |
  | One side only (all below 65) | NWSA / Cross-Sectional 63.0, UVE / Cross-Sectional 61.6 | WSBC / Pullback 53.2 |

  No difference reaches 65, so nothing needs a class (a), (b) or (c).
  *Corrected (2026-10-26 follow-up):* there are no other candidates. "456" was an arithmetic error: 457 candidates are common, NWSA and UVE are live only, and WSBC is harness only. The comparison lists those three as one-sided differences and leaves them out of the common count because only one side scored them.

#### Replay proposal (for the user; the replay stays strict)

- Keep failing on any issued-set difference and on any 65+ difference with no known cause, class (c).
- Report, without failing, a 65+ difference only when its cause is recorded by the system itself:
  - **(a) failed closed:** the nightly saves the full lists of pending, split-flagged and stale tickers with the cache (today `scan_log` keeps only 15 of each). A 65+ candidate absent live and on one of those lists is (a).
  - **(b) provider data changed:** the replay restores the nightly's saved cache (cache key from the run) and compares that ticker's closes over the scan window with the harness download. A difference above 0.05% on any bar, or an SEC filing accepted between the nightly and the replay, is (b).
- Both classes would still be listed in the job summary with their evidence. Anything else stays (c) and fails the run.

### 2026-10-26 follow-up (PRs #56–#66)

#### Decisions

1. **The 2026-10-21 `scan_log` row is corrected** (on 2026-10-25; a user-approved write, the only Supabase write). Its backup is `backups/scan_log_20261021_20261025T111714Z/` (local).
   - `status`: `success` → `stale_data`.
   - `error_message`: the stale text, then "; ", then the old split note: "Stale bars: 5148 of 5605 cached tickers had no 2026-10-21 close (cache from rebuild run 39701680622, built at 20:46 ET before Yahoo posted most bars; nothing downloaded); status corrected from success to stale_data on 2026-10-25 (forward-test gap); Price data: 40 with a split Yahoo left unadjusted: AIM, …".
   - Nothing else changed.
2. **Replay: capture the data, keep the rule** (user decision).
   - The nightly saves its full pending, split-flagged and stale lists (#57).
   - The replay labels a one-sided 65+ candidate on one of those lists as class (a) in the job summary, as information only. Pass/fail is unchanged.
   - Class (b) waits until a replay fails on it. The user revisits after four Saturday replays.
3. **The environment is pinned for reproducibility** (user decision; #58).
   - `requirements.lock` holds 111 exact versions, taken from the evidence runs 39384088732 and 39451924637 and the first forward-test nightly 39377064887. Each run's final install wins: those runs installed peewee and websockets twice.
   - Every workflow runs on `ubuntu-24.04` with Python 3.11.17 and pip 26.2.1, and installs from the lock.
   - Nightlies and replays print the installed versions in their job summaries.
4. **The 5-for-4 minimum in the split guard (#49) is approved** (user decision in the 2026-10-26 follow-up; not a tested result).

#### Corrections

- The pandas version did not cause the 2026-10-23 replay crash, and the common-candidate count is 457. Both are corrected in place above.

#### Fixes

- #56:
  - replay steps run under `shell: bash` (pipefail);
  - an unreadable status or open list fails the run;
  - the Saturday run replays the latest session of the past week whose nightly succeeded, and fails if there is none.
- #57: class (a) data (decision 2).
- #58: the pinned environment (decision 3).
- #59, #60, #61 and #62: diagnostics in the price cache tools: a ticker's cached SEC events, each document's fetch time, and an acceptance-time audit per fetch hour, also of a backtest SEC cache.
- #63: SEC acceptance times (below).
- #64: the harness keeps a split Yahoo lists on a day without a bar (MSI, below).
- #66: follow-up to #63. A canary that matched neither convention left the provider unset, so each fetch downloaded AAPL's file again. That verdict is now final for the provider, and only a failed request is retried.

| PR | CI run (success) |
|---|---|
| #56 | 40193586305 |
| #57 | 40193977128 |
| #58 | 40194569895 |
| #59 | 40196926035 |
| #60 | 40198055756 |
| #61 | 40199384794 |
| #62 | 40200784442 |
| #63 | 40202237581 |
| #64 | 40208729153 |
| #66 | 40211271120 |

#### pandas 3.1.0 nights

- Two nightlies installed pandas 3.1.0 (unpinned `requirements.txt`): 39908280498 (session 2026-10-22) and 40066976698 (session 2026-10-23).
- The evidence runs and nightlies 39377064887, 39552049144 and 39730873219 installed 3.0.6, the version now in the lock.
- Replays of both sessions on the pinned set:
  - **2026-10-23** (run 40194768341): passed. NSC, OMC and UNP were issued on both sides, with no difference. The bump changed nothing on this session.
  - **2026-10-22** (run 40194759794): failed. RS and URI were issued on both sides, with two 65+ differences. Neither came from pandas:
    - **GTE / Trend Following 67.7:** live `earnings_full_hold` (estimate 2026-10-30), harness `earnings_blackout` (estimate 2026-10-29). Cause: SEC acceptance times (below), an input bug, class (c). Fixed by #63.
    - **MSI / Cross-Sectional 67.0:** live candidate (stop cap), harness rank 825 of 5,453 with cutoff 817. MSI's own 63-session return is the same on both sides (14.65%). The ranking universes differ:
      - Live drops its split-flagged tickers from the ranking (`jobs/generate_signals.py`), 31 that night. In the ranking rebuilt from the live cache (run 40197152989), 21 of the 30 named in the log rank above MSI on their unadjusted prices. Without them, MSI moves from 842 (cutoff 824) to 821 (cutoff 819).
      - The harness drops a ticker from its first unadjusted split on (`truncate_unadjusted_splits`), with the same check (`src/data/splits.py`). On the fix's replay (run 40202451597) it still ranked 12 of the 31, 9 of them above MSI: GTBP +1,604%, SKIN, DHY, BTOC, BURU, BRTX, REVB, MBRX and IGR.
      - A check of Yahoo with the harness's own call (2026-10-25) shows two causes:
        - GTBP, IGR, BRTX, BURU, SRTM and WCT have their split on a row with no prices (2026-09-08, a day Yahoo has no bar for them). `load_history` dropped the row with the event, while the live cache keeps every listed event. Fixed by #64.
        - DHY, BTOC, REVB and MBRX jump one session before Yahoo's listed split date, and SKIN two. The check only reads the listed session and the next one. Live caught them on its own cache's bars.
      - With #64, the harness drops 4 of the 9 (MSI 822, cutoff 817). Widening the check to the session before would drop 4 more (818, cutoff 816), and to two before, SKIN (817, cutoff 816). Even then, MSI misses the cutoff by one place: the last differences are universe and price data that the nightly does not record (it saves no ranking).
      - Replay on #64 (run 40208954667, failed on MSI only): the harness truncates 35 tickers (29 before), GTBP, IGR, BRTX and BURU among them. MSI ranks 822 with cutoff 817, as predicted. SKIN, DHY, BTOC, REVB and MBRX still rank above it.
      - MSI itself did not fail closed, so this is not class (a) as defined. It stays unclassified.
      - **Open decision (user):** whether the split check should also read the one or two sessions before Yahoo's listed date. That would change the guard live uses too, like the 5-for-4 minimum. A wider window can also flag an ordinary move near a small split, which excludes the ticker (fail closed) rather than issuing a wrong idea.

#### SEC acceptance times: EDGAR now gives true UTC (#63)

- **Finding.** `acceptance_et` assumed the convention checked on 2026-10-11: Eastern time plus twice the UTC offset, labelled `Z`. EDGAR now returns true UTC, so fresh parses were 4–5 h early, and an after-close report read as a same-session reaction.

  Header-verified raw values, read 2026-10-25:

  | Filing | Raw JSON | Header (ET) |
  |---|---|---|
  | AAPL 0000320193-26-000018 | 2026-07-30T20:30:28Z | 16:30:28 |
  | GTE 0001273441-25-000035 | 2025-10-30T21:53:18Z | 17:53:18 |
  | GTE 0001273441-26-000029 | 2026-08-05T01:05:15Z | 21:05:15 on 2026-08-04 |
  | TEVA 0001171843-26-000462 | 2026-01-28T12:20:32Z | 07:20:32 |

  All 30 large filers sampled are UTC now, including companies whose last filing was in August.
- **When.** EDGAR switched document by document. The audits counted cached documents with a filing outside EDGAR's 06:00–22:00 ET weekday hours, a lower bound on wrongly parsed documents: runs 40199601638 and 40199611261 on the live caches, and 40200961833 and 40200974806 on the backtest SEC caches.
  - Live caches: wrong documents from 2026-10-14. For example, the documents the session 2026-10-23 nightly fetched (run 40066976698, on 2026-10-24) include 66 of 550; documents without a fetch time have 2 of 69, which is the false-positive level.
  - Backtest SEC cache of 2026-10-20 (`Linux-sec-submissions-39451924637`, also used by 39384088732): **at least 2,104 of 5,067 documents** were parsed early. **Both evidence runs used partly wrong earnings reaction sessions.** That affects the earnings gate, PEAD and the Pullback earnings estimate. The rerun below measures the effect.
- **Fix (#63).**
  - Each provider reads the convention once from a canary (AAPL's 8-K of 2026-07-30, 16:30:28 ET). If neither convention matches, it fetches nothing (fail closed).
  - A response whose own times clearly fit the other convention better is not used.
  - `CACHE_FORMAT` `v3-tz` refetches every earlier cache file once.
  - The same functions serve live and backtest. It is an input fix, not a rule change.
- **Forward test.** The nightlies from about 2026-10-14 read a mix of correct and early times. On the fix:
  - the 2026-10-22 replay (run 40202451597) issues RS and URI on both sides, and GTE is resolved; MSI remains;
  - the 2026-10-23 replay (run 40202464506) passes;
  - the 2026-10-20 replay (run 40203476439) issues nothing on both sides. It fails on MTN 65.3 (entry gate) and TREX 68.9 (earnings full hold), both harness only. Those are the documented dividend-adjustment differences of run 39618808815, with identical scores and stages in both harness files; that run predates the strict rule (ce98da5).

  So no issued forward-test idea (RS, URI, NSC, OMC, UNP) changes. From the next nightly (session 2026-10-26), live reads correct times.
- **Evidence rerun, report only (not adopted):** run 40205392302 (success), the configuration of 39451924637 (`--variants allow_unknown_earnings`) on the fix.
  - It restored the evidence run's own price histories and SEC cache (`Linux-backtest-history-39451924637`, `Linux-sec-submissions-39451924637`) and refetched 5,106 SEC documents with the corrected parse.
  - The universe differs by a few tickers (SEC calendar 5,126 against 5,128 tickers; 2 histories downloaded). The split truncation is a no-op on histories stored before 2026-10-22.

  | | 39451924637 | 40205392302 |
  |---|---|---|
  | Issued ideas | 1,660 | 1,640 |
  | Trades | 1,651 | 1,631 |
  | Beta-adjusted, all | −0.773% (CI −1.374 to −0.227) | −0.793% (CI −1.393 to −0.224) |
  | Beta-adjusted, LATE | −0.949% (CI −2.061 to +0.070) | −0.987% (CI −2.108 to +0.027) |
  | Excess vs SPY, LATE | −1.023% (CI −2.191 to +0.024) | −1.067% (CI −2.216 to −0.043) |
  | Verdict vs SPY, LATE | `NO_EDGE_DETECTED_CI_INCLUDES_ZERO` | `NEGATIVE_EDGE` |
  | Placebo percentile | 88.5 | 85.5 |
  | `allow_unknown_earnings`, beta-adjusted | −0.561% (2,012 trades) | −0.575% (1,992 trades) |

  - 70 of about 1,650 trades differ (45 dropped, 25 added). Most are the same idea one session later, after an earnings report: BRBR 2024-02-05 → 02-06, MCY 07-30 → 07-31, WTS 07-31 → 08-01, EQIX 10-30 → 10-31, and BANR, UMBF and FR. An after-close report now gives the next session as the reaction, so the earnings rules move by a day.
  - Per-strategy evidence (`strategy_performance_production_universe.json`, every setup) moves by at most 0.002 percentage points per setup: Pullback 24,781 → 24,703 setups, PEAD 8,402 → 8,401, Cross-Sectional 23,113 → 23,105; Trend Following, Mean Reversion and Sector Rotation unchanged. The adopted file (run 39384088732) read the same SEC cache contents.
  - So the conclusions stand: the book loses to SPY after beta, and the LATE period now also loses to SPY. Whether to adopt the rerun is the user's decision. *Adopted for the cards: see the follow-up to the 2026-10-26 report.*

### Follow-up to the 2026-10-26 report (PRs #68–#72)

#### Decisions (user)

1. **Run 40205392302 replaces run 39451924637 for what the cards show** (#70).
   - Why: at least 2,104 of 5,067 SEC documents behind the old figures were parsed 4–5 h early, so a filing accepted after the 20:00 ET cutoff could read as known a session early (GTE's of 2026-08-04, 21:05 ET, read as 17:05). From session 2026-10-26 the live scan reads correct times, so the rerun is the evidence for the system as it now runs. It is a successful, non-smoke run with its trials in the registry (commit 357e909).
   - `frontend/src/lib/issued-evidence.json` is regenerated with `scripts/adopt_strategy_evidence.py --issued-only --run-id 40205392302`. Its 108 setup-level fields reproduce exactly, and the same tool reproduces the old file byte for byte from 39451924637's artifact.
   - Verdict line: "Backtest (run 40205392302): the book loses to SPY after beta, -0.79% an idea (95% CI -1.39 to -0.22, below zero)."
   - Shown on the cards: Trend Following 1,320 ideas in 41 months, −1.030%/idea beta-adjusted (CI −1.662 to −0.347); it was 1,342 and −1.022%. Still hidden: Cross-Sectional 44 and Sector Rotation 8 (too few ideas), Mean Reversion 156 in 3 months and PEAD 103 in 10 (too few months).
   - Issuance: 1,640 ideas, 33.5 a month (median 25); 0.78, 0.67 and 0.74 a session in March, April and October. It was 33.9 (median 26) and 0.77, 0.69, 0.78.
   - CI 40214894688; main 40215106194; Vercel production deployment 7316378649 `success` for `ca9d457`.
2. **The scoring evidence stays frozen** for the forward test: `config/strategy_performance.json`, run 39384088732, which feeds the live score.
   - **Known, bounded defect:** it was built on the same partly wrong SEC times (backtest SEC cache of 2026-10-20). The fix moves the per-strategy evidence by at most 0.002 pp per setup (rerun 40205392302 against 39451924637).
3. **The split check is widened, live and harness alike** (#68). It also reads the two sessions before Yahoo's listed date, where it flags only when |move − target| < 0.25 × |target| on a log scale. Today's rule stays on the listed date and the next session. An early jump is dated on the session it landed on, so the harness truncates from there.
4. **The nightly saves its Cross-Sectional ranking**, and the replay compares it with the harness's (#69).

#### Fixes

| PR | What | CI |
|---|---|---|
| #68 | Split check widened (decision 3); `--split-sweep` and mode `report` in the cache tools | 40213921343 |
| #69 | Ranking saved in `nightly_exclusions.json` (rows, number ranked, cutoff); replay ranking comparison | 40214153653 |
| #70 | Cards from run 40205392302 (decision 1) | 40214894688 |
| #71 | SEC refusals counted (`stats["refused"]`, within `failed`), refused pages logged, filings stats and convention in the nightly's Provider health line | 40215544489 |
| #72 | `--split-exposure` in the cache tools (report item 1) | 40215898543 |

- **Split-check tests** (`tests/test_unadjusted_splits.py`): DHY, BTOC, REVB and MBRX (one session early) and SKIN (two) are flagged, with Yahoo's own moves of 2026-10-25. An ordinary −12% day two sessions before a 5-for-4 is not; today's rule would take any fall of 10.6% or more there.
- **Live-cache sweep** (run 40213495199, `Linux-data-cache-v2-40079354903`): 626 tickers have recorded splits, and today's rule flags 26, the same as the 26 stored flags. The widened check newly flags 8:

  | Ticker | Split | Jump | Move (log) | Unadjusted | Miss |
  |---|---|---|---|---|---|
  | DHY | 1-for-10 | 1 session before the listed date | +2.303 | +2.303 | 0.0% |
  | BTOC | 1-for-16 | 1 before | +2.778 | +2.773 | 0.2% |
  | IZM | 1-for-5 | 1 before | +1.632 | +1.609 | 1.4% |
  | SKIN | 1-for-20 | 2 before | +2.949 | +2.996 | 1.6% |
  | REVB | 1-for-7 | 1 before | +1.912 | +1.946 | 1.7% |
  | MBRX | 1-for-20 | 1 before | +2.941 | +2.996 | 1.8% |
  | OPAD | 1-for-10 | 2 before | +2.121 | +2.303 | 7.9% |
  | AXNX | 1-for-2.5 | 2 before | +0.783 | +0.916 | 14.5% |

  - None looks like an ordinary move: each multiplies the price 2.2× to 19× in one session, and six of the eight land within 2% of the unadjusted move.
  - AXNX misses the most. Its bars also swing +0.77 and −1.00 a few sessions earlier, Yahoo's mixed adjustment as in SKIN, MBRX and REVB.
  - No small split is newly flagged, and none of the 8 is an open idea.

#### Report only

1. **The evidence never applied the split guard**: its stored histories predate split events. The exposure of rerun 40205392302 (run 40215842662, its stored histories `Linux-backtest-history-40205392302`) was checked against fresh Yahoo split events:
   - 1,631 trades in 1,015 tickers; 83 of those tickers have split events in five years.
   - None has a split left unadjusted in the stored closes by the widened check. No download failed.
   - So **no idea** had one before its entry or during its hold, and the book's −0.793%/idea is unchanged. No rerun on fresh histories is needed for the guard.
2. **SEC refusals by #63:**
   - 0 in the rerun (40205392302, 5,106 documents fetched) and 0 in the four replays on the fix (40202451597, 40202464506, 40203476439 and 40208954667, 5,105 each). Every process read `utc`.
   - Counted from the refusal warnings and the `failed` count, which bounds refused pages.
   - Limit: the check sees only times that become impossible. An old-convention response is caught by its evening filings (19:00 ET read as 23:00), and a UTC one read the old way by its pre-market filings. A response with daytime filings only fits both, and follows the canary.

#### Pending

- **Tuesday's nightly** (session 2026-10-26, cron 01:00 UTC on 2026-10-27): the first with #52, #53, #63, #66, #68, #69 and #71. It also makes a one-time SEC refetch (cache format `v3-tz`).
- **Saturday's replay** (2026-10-31), the first with a saved live ranking.

### SEC insider data-set path (2026-12-01; sleeve I data source)

- **Problem:** SEC moved the Insider Transactions Data Sets from 2026Q2 onward to `/files/datastandardsinnovation/data/insider-transactions-data-sets/`. 2026Q2 was published 2026-07-09 and 2026Q3 on 2026-10-07. The old `/files/structureddata/...` path returns 404 for those quarters.
  - So every live swing run logged them as missing (run 46127990151: `['2026q2:404', '2026q3:404', '2026q4:404']`), and sleeve I's purchase history ended with 2026Q1.
  - Current signals were unaffected: clusters use the last 30 days, which the daily Form 4s cover, and the 2026 routine test reads 2023–2025.
  - From January 2027, though, the routine test would have missed 2026's April–December purchases.
- **Fix:** `scripts/build_insider_history.py` reads 2026Q2 onward from the new path (`url_for`) and earlier quarters from the old one. No rule, threshold or parser changed.
- **Scope:** the live job downloads any quarter it has not cached, so the next swing run that reaches SEC adds 2026Q2 and Q3 to sleeve I's history for future runs. Past signals are not regenerated.
- **Unchanged:** the portfolio study reads only 2006–2022 quarters, from the old path.
- **Hang in the insider step (same day):** the next swing run (46691244064, on the fix) did not rebuild. The data-set download hit a 300 s read timeout from www.sec.gov before any quarter was read, as run 46684670099 had on the old code and run 46218128468 on 2026-11-29. The runs of 2026-11-28 and run 46215599553 were not affected.
  - Each time, it was the first www.sec.gov request after the roughly 20-minute SEC filings load. The new path itself downloads in seconds (checked locally).
  - Sleeve I failed closed on those runs and issued nothing. Its next complete run catches up the skipped session.
  - The likely cause is a pooled www.sec.gov connection from the run's start, dropped silently while idle and then reused. `jobs/generate_swing_signals.py` now closes the shared SEC session's pooled connections before the insider step, so it reconnects (#91). Connection handling only, no data or rule change.
- **Rebuild (swing run 46698960225, commit `cecfd45`):** sleeve I's history now holds 2026Q2 (6,821 code-P purchase rows, from original Form 4s) and 2026Q3 (6,805 rows).
  - Purchase rows went from 162,917 to 176,543 and issuer symbols from 9,113 to 9,616. Only 2026Q4 is missing; SEC has not published it.
  - The insider data was complete (41 of 41 daily Form 4 days).
  - Sleeves T, E, N and P had already scanned session 2026-11-30. Sleeve I ran its registered catch-up for that session, which runs 46684670099 and 46691244064 had skipped (2 SHADOW signals; counts only). No earlier signal was regenerated.

## Operations: stopped schedules and swing ledger integrity (2026-11-28)

The user's operations prompt of 2026-11-28 listed eight findings from a read-only review (public Actions pages and the `signals-ledger` branch) and decisions D1–D6. Each finding was checked against the Actions API, Supabase and the run logs. Nothing here changes a strategy rule, threshold, scoring input or evidence file: `config/strategy_performance.json` stays at run 39384088732, and the cards' issued evidence stays at run 40205392302. No forward-test return (Ideas or swing) was computed, printed or summarised. Only counts and integrity checks are reported.

### Pre-registration (finding 7)

- `docs/forward-test-reviews.md` holds the populations, measures, review dates R1–R4 and decision rules, with a pointer in CLAUDE.md's rules. It was merged first, in PR #74: merge commit `8e6400362a9b`, 2026-11-28 12:20:56 UTC, CI 46143999733. It never changes after results exist.
- The same PR replaced fixed dates in `scripts/test_earnings_infrastructure.py` that had expired and turned main's CI red.

### Finding 1, stopped schedules: refuted

- All 11 workflows were `active`, and every cron slot since 2026-10-15 produced exactly one run: nightly 33/33 and 28/28, swing 33/33, parity replay 5/5, price cache tools 5/5, earnings refresh 6/6. None of the 286 runs was stuck, queued or a startup failure.
- `nightly_scan.yml` has 49 scheduled runs after 40079354903 (#132 40459265711 to #180 46127475496). `scan_log` has a `success` row for each of the 24 sessions from 2026-10-26 to 2026-11-27.
- `parity_replay.yml` ran successfully on every Saturday after the failed run of 2026-10-24. The latest is 44937332331 (2026-11-21).
- `price_refresh_timing.yml` ran on each Sunday from 2026-10-25. Four of the five runs skip at "Monthly only" in 5–7 s. The first-Sunday run, 41333457607 (2026-11-01), rebuilt and saved the cache.
- The run ids in the finding are the latest as of 2026-10-25/26, the date CLAUDE.md's state still showed, so they most likely came from a stale snapshot.
- Consequences:
  - The forward test has no gap after 2026-10-21. REPLAY is empty (`data/forward_test/replay_ideas.jsonl`), so COMBINED equals LIVE.
  - No backfill ran (step 6). No `scan_log` gap rows were written (D3), and no workflow needed re-enabling (D1).
  - The replay-validation STOP rule never applied.
- A real risk found along the way: `refresh_earnings.yml` saved `data/cache` under the nightly cache prefix outside the `nightly-scan` concurrency group, on the same Sunday 12:00 UTC cron as the monthly rebuild. It now joins that group (#75), and `tests/test_cache_writers.py` keeps all three cache writers in it.

### Findings 2–5, swing ledger: causes (PR #77)

- **Finding 3, re-entry while a signal is open** (from 2026-11-02). Step 5 of `jobs/generate_swing_signals.py` set `busy = date.max` for open signals. The `recent_closed` loop then overwrote it with an expired cooldown date, and `run_book` treats only `date.max` as open. Effects:
  - 422 signals were issued while the pair's previous signal was open (T 397, P 25). The finding counted 325 T and 22 P BUYs in the jsonl.
  - 83 pairs held more than one open signal.
  - 100 more signals were issued inside a cooldown, because the loop kept the last row rather than the latest exit.
- **Finding 2, the Thanksgiving re-run.** There was no processed-session guard, so run 45975807493 re-scanned session 2026-11-25.
  - Its 45 duplicate BUYs (42 T, 3 P) came from the same re-entry bug. The jsonl and `swing_ledger` appended them a second time; `swing_signals` didn't, because its upsert is keyed by signal.
  - The 5 sleeve I BUYs (COHR, FISI, NPCE, SNDA, SNEX) are valid but late: run 45792796653 skipped sleeve I after an EDGAR timeout.
  - Point-in-time check: all 12 Form 4s behind them were accepted between 2026-11-03 and 2026-11-24 18:49 ET, before the 2026-11-25 20:00 ET cutoff. No look-ahead.
- **Finding 4, back-dated stops.** After a dividend, `update_live_prices` refetches the full history and Yahoo re-adjusts it downward. Reconcile then replayed each open signal against its stored, unrebased stop. 11 stop SELLs were logged 2–18 sessions late, and in 10 of them the raw low on the exit session was above the stop. The finding listed GSL twice; the second is DHT's signal of 2026-11-04.

  | Sleeve | Ticker | Signal | Exit session | Logged | Sessions late | Stored stop | Rebased stop | Ex-dividend | Raw low (exit) | Stop real | Correction |
  |---|---|---|---|---|---|---|---|---|---|---|---|
  | T | PSTL | 10-13 | 10-19 | 11-14 | 18 | 21.0950 | 20.8669 | 11-13 | 21.170 | no | reopened |
  | T | CARE | 10-13 | 11-05 | 11-10 | 2 | 28.2170 | 28.1186 | 11-09 | 28.270 | no | exit moved to a stop on 11-25 |
  | T | ECO | 10-19 | 11-05 | 11-21 | 10 | 75.4306 | 69.0705 | 11-20 | 80.965 | no | void (cooldown) |
  | T | GSL | 10-15 | 11-05 | 11-21 | 10 | 38.3584 | 37.7071 | 11-20 | 38.520 | no | void (cooldown) |
  | T | LFUS | 10-29 | 11-05 | 11-20 | 10 | 347.0269 | 346.3090 | 11-19 | 347.690 | no | exit moved to a stop on 11-25 |
  | T | COP | 10-13 | 11-10 | 11-17 | 4 | 131.0321 | 130.1756 | 11-16 | 131.120 | no | reopened |
  | T | DHT | 10-15 | 11-10 | 11-24 | 9 | 20.1950 | 18.8381 | 11-23 | 19.250 | yes | void (cooldown) |
  | T | DHT | 11-04 | 11-10 | 11-24 | 9 | 18.8107 | 17.5468 | 11-23 | 19.250 | no | void (cooldown) |
  | E | AVA | 11-05 | 11-19 | 11-25 | 3 | 38.5902 | 38.1163 | 11-24 | 39.060 | no | reopened |
  | T | FBP | 11-17 | 11-20 | 11-28 | 3 | 23.5375 | 23.2951 | 11-27 | 23.740 | no | void (cooldown) |
  | T | SB | 11-13 | 11-20 | 11-26 | 2 | 7.3418 | 7.2561 | 11-25 | 7.380 | no | void (re-entry while open) |

  "Stop real" means the raw (unadjusted) low on the exit session reached the stored stop. All dates are in 2026.
- **Finding 5, ledger gaps.**
  - Run #23 (41178793179) closed 5 signals in `swing_signals` and then failed, so neither ledger got their SELLs (dated 2026-10-30, logged 2026-11-03).
  - `swing_ledger` dated a SELL by the run's session, while the jsonl dates it by the exit session.
  - The push step had no `always()`, and it deduped with `sort -u` over lines that carry timestamps, which removed nothing.

### Fixes

| PR | What | CI |
|---|---|---|
| #74 | Pre-registration of the reviews; earnings-test dates made relative | 46143999733 |
| #75 | `refresh_earnings.yml` joins the `nightly-scan` concurrency group | 46146171999 |
| #76 | Workflow health check (`workflow_health.yml`, daily 14:07 UTC) | 46155645681 |
| #77 | Swing integrity: one open signal per pair, a processed-session guard, rebased exits, never-silent reconcile, late labels, idempotent ledgers, a consistency check, correction tooling, Signals tab (IST times, late label, void hidden) | 46155886018 |
| #78 | Forward-test review workflow, swing review section, app banner | 46158931611 |

- Main CI after #78: 46159190218. Vercel production deployment 8131422929 is `success` for `d9763d1`.

### Swing record corrections (D4)

- The plan was computed on GitHub with plan run 46156151999 (`--plan-corrections`, read only). Supabase was unchanged after the plan read: the latest writes were from the 09:24 UTC swing run.
- Backup before any write: `backups/swing_20261128T150843Z/` (local, never committed), holding `swing_signals` 1,488 rows, `swing_ledger` 2,186 and `swing_events` 0. Each table was read back before anything was written.

  | | Before | After |
  |---|---|---|
  | Open, T | 634 | 272 |
  | Open, E | 93 | 94 |
  | Open, I | 47 | 48 |
  | Open, N | 40 | 40 |
  | Open, P | 16 | 4 |
  | Pairs with more than one open signal | 83 | 0 |
  | Void | 0 | 466 (T 434, P 32) |

- Changes:
  - 466 voided: duplicates, re-entries while open and cooldown violations, keeping the earliest open signal.
  - 9 reopened and 16 exits changed, re-simulated on rebased levels: every changed exit is a later stop.
  - 71 labelled late.
  - 19 `swing_ledger` SELLs re-dated to their exit session.
- Ledgers:
  - The jsonl got 45 duplicate and 5 missing events fixed. It is append-only: 612 CORRECTION and backfill lines in commit `c28bf1f` on `signals-ledger`, 0 lines deleted.
  - `swing_ledger` got the same 612 rows.
- Consistency (`scripts/check_swing_ledger.py`): the jsonl and `swing_ledger` are both consistent, with 2,798 entries for 1,488 signals, 466 of them void. Before the correction it found 50 and 87 differences.
- Verified on GitHub by dispatched swing run 46158671623 (success) for the already-processed session 2026-11-27:
  - all five sleeves logged "already scanned session 2026-11-27: no new signals", and the run wrote no ledger entries;
  - its "Ledger consistency" step found both ledgers consistent (2,798 entries);
  - 87 open signals were replayed on rebased levels, and 1 (MSGS, no price data) was left unchecked with that reason.

### Finding 6, late starts (D6: measured only)

Run `created_at` minus the cron slot, for every scheduled run since 2026-10-14. The nightly's 01:00 and 04:00 slots are combined.

| Week of | Nightly runs | Median h | p90 h | Max h | Swing runs | Median h | p90 h | Max h |
|---|---|---|---|---|---|---|---|---|
| 2026-10-12 | 4 | 4.7 | 4.9 | 5.0 | 4 | 4.6 | 4.8 | 4.8 |
| 2026-10-19 | 9 | 4.9 | 5.3 | 5.3 | 5 | 4.7 | 4.8 | 4.8 |
| 2026-10-26 | 10 | 5.9 | 6.8 | 6.8 | 5 | 5.7 | 5.8 | 5.8 |
| 2026-11-02 | 10 | 6.9 | 8.0 | 8.0 | 5 | 6.6 | 6.6 | 6.6 |
| 2026-11-09 | 10 | 7.3 | 8.4 | 8.4 | 5 | 6.6 | 7.1 | 7.1 |
| 2026-11-16 | 10 | 8.2 | 8.8 | 8.9 | 5 | 7.2 | 7.7 | 7.9 |
| 2026-11-23 | 10 | 9.2 | 10.1 | 10.7 | 5 | 8.4 | 9.2 | 9.6 |
| All | 63 | 6.9 | 8.8 | 10.7 | 34 | 6.4 | 8.1 | 9.6 |

- The delay grows every week. The latest 04:00 retry slot started 10.7 h late, at 14:42 UTC, after the US open; the 01:00 run had already succeeded, so the retry exits at once. The median is over 2 hours, so the setup for an external trigger is written in `docs/operations.md`. None was added (D6).

### Finding 8, GitHub limits

- Inactivity: the merges of 2026-11-28 reset the 60-day clock. The health check also re-enables a workflow that GitHub disabled for inactivity (`disabled_inactivity`), and fails on one disabled by hand.
- Cache eviction: `Linux-data-cache-v2-40079354903` is gone, but every nightly saves its own cache (the latest is `Linux-data-cache-v2-46146543539`), so no rebuild was needed.

### Monitoring and reviews

- **Health check** (#76, `scripts/workflow_health.py`, 12 tests). First run 46157940140: no failures. It confirmed nightly session 2026-11-27 (run 46127475496) and the swing processed marker for 2026-11-27, and warned on three late starts (7.6–8.8 h). See `docs/operations.md`.
- **Review workflow** (#78, `forward_test_review.yml`, Saturdays 13:17 UTC). The first review is R1 on 2027-01-16.
  - The dry run on fixtures, 46159215427, ran only the fixture step: no live outcomes, no commit.
  - `tests/test_forward_test_review.py` checks that M1 on run 40205392302's 1,631 issued ideas reproduces its recorded −0.79%/idea (CI −1.39 to −0.22). Those ideas are copied to `data/forward_test/` because the run's artifact expires around 2027-01-23.
  - LIVE through 2026-11-27: 61 ideas from 27 successful sessions (counts only).

## Quality study, health-check fix and swing replay (2026-11-29)

The user's request of 2026-11-29 had three parts:
- fix the health check;
- run a pre-registered "quality" study of strict Ideas versions on 2008–2022;
- compare a swing replay with the corrected live book.

Its decisions were D1–D5. Nothing here changes the production Ideas configuration, a swing sleeve, the forward test, the review rules or a frozen evidence file. No forward-test return was computed or reported: the study uses signals before 2022-10-01, and the swing comparison lists signals and exits only.

### Health check: the session by deadline (#80)

- **Cause:** the 14:07 UTC check starts 7–10 hours late, often after the 21:15 UTC close. `latest_completed_session(now)` then named that day's session, whose nightly and swing hadn't run yet, so the check failed on weekdays for no reason.
- **Fix:** `deadline_session(now)` checks the latest NYSE session whose nightly and swing were due by 18:00 UTC the day after it.
  - The nightly check is unchanged.
  - The swing marker accepts that session or a later one, because an on-time check runs after the next session's swing.
  - Limit, in a `shortcut:` comment: `swing_sleeve_status` keeps only the latest session, so a session the job skipped entirely is caught only by a check that runs before the next session's swing.
  - The weekly checks are unchanged.
- Tests: on time, 9 h late and 12 h late, on a weekday and at the weekend. 15 health tests pass.
- CI 46212309683; merged 2026-11-29 01:51 UTC (`e12163d`), before Monday 30 November's scheduled check.

### Pre-registration (#81)

- `docs/quality-study.md` is the user's text verbatim (sha256 `b380e02f…`), with a pointer in CLAUDE.md's rules.
- Merge commit `9ea36b25e8a0`, 2026-11-29 01:54:39 UTC, CI 46213121652. No Ideas harness run on data before 2022-10-21 had started.

### Harness (#82, CI 46215267777)

`scripts/validate_backtest_pipeline.py --block B1|B2|B3` runs one block with an empty book, behind flags:

- **Data:** the long histories (`scripts/build_long_history.py`, built from 2006 by `--study-data`) from two years before the block's first signal to 120 days after its last. Holds are at most 25 sessions, so ideas open at the block's end exit on later bars.
- **Scoring:** the adopted `config/strategy_performance.json` (`adopted_from.run_id` must be 39384088732), as the live scan scores. The 2022–2026 harness scores with walk-forward evidence instead.
- **VIX override:** the live scan's VIX>40 override, with ^VIX closes. The harness never applied it ("No VIX history"). Here it forces the bear regime on the sessions it covers.
- **SEC:** filings and rights offerings from 2007 (8-K item 2.02 with acceptance times; checked for AAPL, JPM, CAKE and WMT before the build).
- **Liquidity on actual prices:** the $5 floor reads the traded close (`UNADJ_CLOSE`) and dollar volume the split-adjusted close (`NOMINAL_CLOSE`). The total-return close sits far below the traded price over 2008–2022 (AAPL in 2008: about $4 against about $150). Frames without these columns follow the old rule exactly (tested).
- **Versions:** Q1 `no_trend_following` and Q2 `pead_only` are setup filters, each in its own book. Q3 `best_idea_of_week` is built from Q0's issued ideas:
  - the highest score of the ISO week, ties broken by the earlier session and then by ticker;
  - entry at the open after the week's last session, with the original levels;
  - skipped when the earnings or event-lock check fails at that session, or when the open is at or below the stop or at or above T1;
  - the hold counts from the new fill.
- **Statistics:**
  - Per-idea placebo medians are kept for pooling.
  - The one-sided p comes from the same 2,000 month-block resamples as the CI (`block_bootstrap_stats`; the CI is unchanged, tested against the old code).
  - The mean at 20 bps per side is the 10 bps mean minus 0.20.
- **Pooling:** `scripts/quality_study.py combine` pools the three blocks and applies the five-part rule with Holm across Q1–Q3. It refuses smoke, partial or mixed runs.

### Runs

- **Smoke run 46215533679** (`limit` 150 stocks, block B3 only, placebo 20) is marked smoke in the registry (Q0-B3 to Q3-B3) and was never used for the decision. Its combine step answered "NO DECISION" by design.
- **Full run 46216103651** (commit `09e3e89`, code as #82–#84; success):
  - Data job: long histories for 5,570 stocks, 15 sector ETFs, SPY and ^VIX, plus SEC filings from 2007. 30 minutes.
  - Blocks ran in parallel: B1 33 minutes, B2 55, B3 59. No block came near the 6-hour limit, so none was split.
  - The combine step pooled the blocks and applied the rule.
  - The reference jobs ran alongside.
- **Reference check:** the harness changes leave the 2022–2026 results unchanged.
  - The data job downloaded run 40205392302's window: 2022-10-21 is bar 260 and the last bar is 2026-10-09, before the forward test; tickers Yahoo returned nothing for got empty files.
  - The harness then ran at `9ea36b2` (before the changes) and at `09e3e89`. Trades and statistics are identical (`base_equals_head`).
  - Head against run 40205392302: 1,598 of its 1,631 closed ideas match (98%), with a mean of −0.795 against −0.798.
  - Overall, head has 1,626 issued ideas against 1,640, and −0.815%/idea (CI −1.423 to −0.233) against −0.793 (CI −1.393 to −0.224).
  - The rest is data that changed upstream: today's security master has 5,570 stocks against 5,595 on 2026-10-25, and Yahoo has revised some prices. The run's own cached inputs were evicted.
- **Trials** (`config/research_trials.jsonl`, phase `quality`): Q0–Q3 for B1, B2 and B3 (run 46216103651), two reference records (`production`, base and head), and the four smoke records.

### Results (pre-registered measures; beta-adjusted % per closed idea at 10 bps per side)

| Version | Window | Ideas | Closed | Beta-adjusted %/idea (95% CI) | Placebo paired diff (95% CI) | Holm p | Mean at 20 bps | Rules 1 2 3 4 5 |
|---|---|---|---|---|---|---|---|---|
| Q0 | full | 4,666 | 4,666 | -0.220 (-0.487 to +0.059) | +0.288 (+0.022 to +0.576) | (raw 0.940) | -0.420 | reported only |
| Q0 | B1 | 934 | 934 | -0.306 (-0.654 to +0.026) | -0.108 (-0.462 to +0.280) | | | |
| Q0 | B2 | 2,098 | 2,098 | -0.200 (-0.526 to +0.142) | +0.317 (+0.009 to +0.645) | | | |
| Q0 | B3 | 1,634 | 1,634 | -0.195 (-0.800 to +0.474) | +0.478 (-0.108 to +1.108) | | | |
| Q1 | full | 211 | 211 | -0.438 (-1.274 to +0.452) | -0.261 (-1.080 to +0.592) | 1.000 | -0.638 | pass fail fail fail fail |
| Q1 | B1 | 54 | 54 | -0.048 (-1.351 to +1.341) | +0.159 (-1.209 to +1.626) | | | |
| Q1 | B2 | 66 | 66 | -0.293 (-1.780 to +1.204) | -0.206 (-1.771 to +1.414) | | | |
| Q1 | B3 | 91 | 91 | -0.774 (-2.068 to +0.843) | -0.551 (-1.711 to +0.927) | | | |
| Q2 | full | 5 | 5 | -0.959 (-1.659 to -0.063) | -0.461 (-1.599 to +0.635) | 1.000 | -1.159 | fail fail fail fail fail |
| Q2 | B1 | 3 | 3 | -0.629 (-1.774 to +0.821) | +0.092 (-1.352 to +1.449) | | | |
| Q2 | B2 | 2 | 2 | -1.453 (-1.843 to -1.063) | -1.292 (-2.275 to -0.309) | | | |
| Q2 | B3 | 0 | 0 | n/a | n/a | | | |
| Q3 | full | 478 | 478 | +0.097 (-0.812 to +1.397) | +0.509 (-0.390 to +1.800) | 1.000 | -0.103 | pass fail fail fail fail |
| Q3 | B1 | 126 | 126 | -0.186 (-0.847 to +0.493) | +0.079 (-0.533 to +0.755) | | | |
| Q3 | B2 | 200 | 200 | -0.513 (-1.134 to +0.106) | +0.094 (-0.541 to +0.709) | | | |
| Q3 | B3 | 152 | 152 | +1.135 (-1.349 to +5.375) | +1.413 (-1.123 to +5.648) | | | |

| Version | Ideas a month | Exits (stop / expiry) | 5th percentile, worst idea (%) | Break-even (bps per side) | One-sided p (raw) |
|---|---|---|---|---|---|
| Q0 | 26.362 | 1837 / 2829 | -7.891, -17.301 | -0.98 | 0.940 |
| Q1 | 1.192 | 87 / 124 | -9.098, -12.679 | -11.9 | 0.838 |
| Q2 | 0.028 | 0 / 5 | -1.829, -1.843 | -37.95 | 0.982 |
| Q3 | 2.701 | 196 / 282 | -7.556, -18.485 | 14.87 | 0.488 |

- Rules: 1, at least 100 closed ideas; 2, mean and CI lower bound above 0 with Holm p < 0.05; 3, placebo paired difference and its CI lower bound above 0; 4, every block above 0; 5, the mean above 0 at 20 bps per side.
- **Why the books are small:** setups are scored with the frozen evidence, as the live scan scores. Its expectancy scores are PEAD 28.5, Pullback Recovery 29.3, Cross-Sectional 27.2, Trend Following 32.5, Sector Rotation 37.8 and Mean Reversion 39.4. Mean Reversion runs only in sideways and bear regimes.
  - So Q0 is 95% Trend Following.
  - PEAD has 9,724–15,865 raw setups a block, but only 5–8 reach 65.
  - Mean Reversion and Pullback Recovery issue nothing.
  - The live forward test shows the same mix: its 61 LIVE ideas are 58 Trend Following and 3 Cross-Sectional (counts only).
- VIX>40 sessions forced bear: 138 in B1, 1 in B2, 35 in B3.

### Decision (D3)

**No version passes. Ideas profit research ends:** the engine stays a screener, with no further tuning for profit on US data. The forward test and its reviews continue unchanged.
- The decision rests on the full non-smoke run 46216103651, all three blocks, one commit.
- A pass would have been weak evidence anyway: survivorship flatters these results. 40% of S&P 500 member-days in 2008 and 9% in 2022 have no bar in today's universe.

### Data coverage by signal year

| Year | Stocks with prices | Stock setups | Setups with a known earnings date | Unknown-date rejections (unknown / SEC unavailable) | S&P 500 member-days with no bar |
|---|---|---|---|---|---|
| 2008 | 2,299 | 7,737 | 81.5% | 2 / 0 | 40.15% |
| 2009 | 2,342 | 30,200 | 80.43% | 175 / 19 | 37.62% |
| 2010 | 2,446 | 50,589 | 83.71% | 355 / 37 | 35.28% |
| 2011 | 2,503 | 42,450 | 83.87% | 264 / 25 | 34.25% |
| 2012 | 2,614 | 51,160 | 85.39% | 381 / 41 | 31.89% |
| 2013 | 2,726 | 77,835 | 87.35% | 538 / 61 | 29.76% |
| 2014 | 2,873 | 69,108 | 84.88% | 485 / 68 | 28.7% |
| 2015 | 3,003 | 49,411 | 88.65% | 196 / 27 | 26.93% |
| 2016 | 3,091 | 53,192 | 85.68% | 234 / 40 | 23.84% |
| 2017 | 3,222 | 79,624 | 86.2% | 528 / 53 | 20.86% |
| 2018 | 3,395 | 67,672 | 88.74% | 312 / 45 | 18.91% |
| 2019 | 3,552 | 69,191 | 88.57% | 295 / 43 | 16.38% |
| 2020 | 3,801 | 58,880 | 87.09% | 168 / 30 | 13.21% |
| 2021 | 4,265 | 107,577 | 86.58% | 411 / 49 | 11.32% |
| 2022 | 4,412 | 24,389 | 84.83% | 36 / 6 | 9.07% |

- Setups are the raw stock setups. A known earnings date means the production earnings gate had a date at the setup.
- SEC: each block refused 46 companies (about 1%) whose older pages don't fit the acceptance-time convention. The production rule fails closed on those and rejects their ideas as SEC-unavailable. Foreign filers without 8-K item 2.02 count as unknown.
- The gauge is the share of S&P 500 member-days with no bar in today's production universe (fja05680/sp500).

### Swing replay comparison (D5, report only: #83, #84)

- **Method:** `run_book` for each sleeve from an empty book over signals 2026-10-13 to 2026-11-27, on the live job's context and data rules, compared with the corrected live book (voided excluded). Nothing was voided or added.
- **Runs:** T, E, N and P come from run 46218128468. Sleeve I comes from run 46215599553: in 46218128468 the insider data was incomplete, so I was not replayed.
- **Corrected label:** run 46215599553 labelled session 2026-10-30 "no scheduled live run". Its run, 41178793179, failed at the job level and its log is gone; #84 corrected the label.
- **Causes, in short:**
  - Most differences are book cascades: one side held a pair open or cooling down because of an earlier difference.
  - Session 2026-10-30 was never scanned live (failed run).
  - Sleeve I skipped every night its insider data was incomplete.
  - Data changed since the night (first session 2026-10-13, Yahoo revisions).
  - Next-earnings dates known today (exits of E).

#### T (run 46218128468): live 515, replay 518, both 470, replay only 48, live only 45, exits differ 0
- Replay only, scanned that night; did not trigger on the night's data (23): BNY 10-13, CATY 10-13, CHMG 10-13, CSX 10-13, FULT 10-13, KO 10-13, MSGK 10-13, PEBO 10-13, WABC 10-13, BMO 10-14, DBX 10-15, WKC 10-15, IDT 10-29, ELV 11-05, INSW 11-06, MUSA 11-06, SN 11-06, CBRL 11-13, SCL 11-17, UNP 11-19, BEN 11-24, BWLP 11-24, LAMR 11-25
- Replay only, live book held the pair (14): CSWC 10-15, UFCS 10-15, GOOD 10-20, IPAR 10-20, TBBB 10-20, CSWC 11-03, MSGK 11-11, CSX 11-13, CATY 11-17, DHT 11-19, FRO 11-19, FULT 11-19, PEBO 11-19, LFST 11-25
- Replay only, live run of 2026-10-30 failed (41178793179) (11): DHT 10-30, FRO 10-30, GIC 10-30, GSL 10-30, HSHP 10-30, MSM 10-30, MTRN 10-30, NAT 10-30, OGE 10-30, PK 10-30, XHR 10-30
- Live only, replay book held the pair (34): BMO 10-15, WABC 10-15, BNY 10-16, CSX 10-16, KO 10-19, CATY 10-20, CHMG 10-20, FULT 10-20, WKC 10-23, PEBO 10-26, MSGK 10-27, DHT 11-02, FRO 11-02, GIC 11-02, HSHP 11-02, MSM 11-02, MTRN 11-02, NAT 11-02, PK 11-02, XHR 11-02, IDT 11-05, OGE 11-05, CSWC 11-09, ELV 11-09, GSL 11-10, MUSA 11-10, CBRL 11-16, SN 11-18, CATY 11-19, DHT 11-20, INSW 11-20, PK 11-23, UNP 11-23, BWLP 11-25
- Live only, no raw trigger on today's bars (9): MSGS 10-13, TBBB 10-13, UFCS 10-13, BKH 10-15, GOOD 10-16, KVUE 10-19, NWE 10-20, EWBC 11-19, LFST 11-24
- Live only, G0 on today's bars: Earnings within 5 sessions (earnings dates known today, including reports filed since the night) (2): CSWC 10-14, IPAR 10-19

#### E (run 46218128468): live 124, replay 134, both 121, replay only 13, live only 3, exits differ 5
- Replay only, live run of 2026-10-30 failed (41178793179) (13): BHC 10-30, CROX 10-30, CVNA 10-30, DFIN 10-30, EPAC 10-30, GKOS 10-30, HAPN 10-30, INSM 10-30, LKQ 10-30, MAX 10-30, MGM 10-30, TDOC 10-30, UPBD 10-30
- Live only, no raw trigger on today's bars (3): CRGY 10-19, WDFC 10-23, ZBH 11-05
- Exit differs, BETR 10-15: live closed 2026-11-13 next_earnings / replay closed 2026-11-11 next_earnings (next-earnings date known today)
- Exit differs, VSTM 10-15: live closed 2026-11-18 stop / replay closed 2026-11-05 next_earnings (next-earnings date known today)
- Exit differs, XNCR 10-27: live closed 2026-11-09 next_earnings / replay closed 2026-11-06 next_earnings (next-earnings date known today)
- Exit differs, REAL 11-02: live closed 2026-11-20 stop / replay closed 2026-11-12 next_earnings (next-earnings date known today)
- Exit differs, NVRI 11-06: live open   / replay closed 2026-11-18 next_earnings (next-earnings date known today)

#### N (run 46218128468): live 71, replay 75, both 70, replay only 5, live only 1, exits differ 0
- Replay only, live run of 2026-10-30 failed (41178793179) (5): CVEO 10-30, FMC 10-30, GDYN 10-30, MEOH 10-30, REGN 10-30
- Live only, the sleeve's rule fails on today's bars (1): RHI 10-23

#### P (run 46218128468): live 253, replay 253, both 246, replay only 7, live only 7, exits differ 0
- Replay only, scanned that night; did not trigger on the night's data (4): BNY 10-13, ADP 10-28, GM 11-16, WAB 11-16
- Replay only, live run of 2026-10-30 failed (41178793179) (3): ASST 10-30, MSFT 10-30, ZS 10-30
- Live only, replay book held the pair (4): MSFT 11-02, ZS 11-02, WAB 11-17, GM 11-18
- Live only, no raw trigger on today's bars (3): INCY 10-13, LSCC 10-13, ONTO 10-13

#### I (run 46215599553): live 59, replay 80, both 45, replay only 35, live only 14, exits differ 0
- Replay only, insider data incomplete on the night (33): RAPP 10-23, STC 10-27, THRM 10-27, KYN 11-09, MDGL 11-09, ALNY 11-13, COHR 11-13, DKNG 11-13, DOX 11-13, EGBN 11-13, ENOV 11-13, FLG 11-13, HPP 11-13, MP 11-13, STVN 11-13, CAT 11-16, CTRI 11-16, KGS 11-16, STWD 11-16, ATEC 11-18, BLX 11-18, ANAB 11-19, CGON 11-19, CRC 11-19, CRMD 11-19, OBK 11-19, BFH 11-23, BHRB 11-23, SEI 11-23, UPST 11-23, ECVT 11-24, GNL 11-24, HOS 11-24
- Replay only, live run of 2026-10-30 failed (41178793179) (1): HBAN 10-30
- Replay only, live book held the pair (1): PAM 11-06
- Live only, replay book held the pair (9): RAPP 10-26, STC 10-28, DOX 11-17, ENOV 11-17, MP 11-17, HPP 11-20, OBK 11-20, COHR 11-25, BHRB 11-27
- Live only, no insider cluster on today's data (3): FUL 10-20, PDI 10-28, PAM 11-05
- Live only, no raw trigger on today's bars (2): HEI 10-14, INBX 10-15

## Portfolio study (2026-11-29)

- **User decision D1 (2026-11-29):** research on US data reopens for a different product, a monthly portfolio. This follows the quality study, which ended Ideas profit research. The Ideas engine, the swing sleeves, the forward test, the review rules and every frozen evidence file are unchanged.
- **Pre-registration:** `docs/portfolio-study.md`, the user's text verbatim, before any study run, with a pointer in CLAUDE.md. It covers three designs on 2008–2022: P1 a ranked C6 portfolio, P1v a volatility-managed P1, and P2 opportunistic insiders. It fixes their measures, a five-part pass rule with Holm across the three, and the decision.
- **Merged (#86):** commit `4dc55731fa7b`, 2026-11-29 05:15:49 UTC (CI 46228188565 on the PR, 46228381789 on main), file sha256 `2fd608556853…`. No study run or study code existed before it.

### Data check and option (a)

- **STOP rule:** P2's classification at the 2008 month-ends needs each insider's open-market trades in 2005–2007. The SEC Insider Transactions Data Sets start at 2006Q1 (2005Q4 and earlier return 404), and 888 officer and director buyers in that year's S&P 500 companies made 2008 purchases. This was reported with three options: (a) take the 2005 Form 4s from EDGAR, (b) start P2 at 2009-01-31, (c) drop P2.
- **The user's reply:** the study request again, unchanged, with D2 ("run the study exactly as pre-registered"). Only (a) leaves the registered design unchanged, so the study takes (a).
  - The insiders who need 2005 are the 2008 buyers with trades in both 2006 and 2007.
  - For them, the study reads their own filing lists (data.sec.gov submissions) and each Form 4 filed in 2005: the full text, with the header acceptance time and the ownershipDocument XML. These are the filings the data sets are built from.
- **Cross-check, fixed before any run:** the same route on the U2 insiders' Form 4s filed in 2006–2007 must reproduce the data sets' (insider, year, month) cells with a P or S trade, with a Jaccard index of at least 0.98. Otherwise the insider job stops the study.
  - A local preview on 8 insiders (34 filings) matched exactly. It is a code check, not the check of record.

### Implementation (`scripts/portfolio_study.py`, `.github/workflows/portfolio_study.yml`)

Four jobs: ticker lists, long histories from 2004, Form 4 data (data sets 2006Q1–2022Q3, EDGAR 2005, the cross-check, acceptance times), and the study. Nothing shared was changed: C6, the membership, the price builder and the SEC providers are called as they are. Readings of points the text leaves open, fixed before any run:

- **U2 and U1**
  - U2 has no dollar-volume floor (the swing program's Liquid(t) adds ADV20 ≥ $5M).
  - U1 is, at each month-end, the 1,000 highest ADV20 among today's production-universe stocks passing the same three filters.
- **Trades and returns**
  - A stock without a bar at the entry open is not bought; the next name in rank order is.
  - A holding without a bar is valued at its last close.
  - Equal weights are restored at every rebalance. Costs are 10 bps per side of Σ|target − drifted weight|; the last positions are marked, not sold.
- **P1v:** the volatility comes from P1's daily open-to-open returns. Until P1 has 126 sessions, it comes from a warm-up P1 run from the 2007-06-29 signal, used for nothing else.
- **P2**
  - Each insider (reporting-owner CIK) is classified on original Form 4s, codes P and S, in any issuer, by transaction date.
  - Routine means one calendar month with a trade in each of the three prior years (Cohen, Malloy and Pomorski).
  - A purchase counts for the month-end of its filing month when accepted by 20:00 ET on that month's last session. Form 4s are dated on their acceptance day, so only filings dated on that session need the EDGAR header time.
  - Filings accepted after the cutoff, or on a later non-session day of the same month, count for no month (the text's "during that month").
  - History counts once its filing is known by the cutoff.
- **Statistics**
  - Cash at 0% (rf = 0); alpha is 12 × the monthly intercept; 12-month moving blocks.
  - Blocks go by return month.
  - The placebo draws eligible, tradable U2 names, at P1v's exposure for P1v. Months without holdings count as a zero difference.
- **Earnings share:** an 8-K item 2.02 reaction session after the entry open, up to and including the exit session.

Tests: `tests/test_portfolio_study.py`, 35 tests (36 after #88), registered in `scripts/run_all_regressions.py`.

### Runs

- **Smoke run 46247070189** (commit `d87a8b1`; 40 S&P 500 members and 40 U1 stocks):
  - All four jobs succeeded in 7 minutes. Its six trial records are marked smoke (commit `4a46a13`), and it decided nothing.
  - The cross-check on its 25 insiders matched exactly (Jaccard 1.0).
  - One EDGAR filing was lost to an HTTP 504 that outlasted five retries. #88 (CI 46247845899) therefore tries failed SEC fetches once more after 60 seconds. That is a fetch change only.
- **Full run 46248086437** (commit `4bdd472`; success):
  - Jobs: ticker lists 1 minute; Form 4 data 1 h 16 min; long histories 2 h 0 min, in parallel with the Form 4 data; study 8 minutes. No job came near the 6-hour limit, so nothing was split by block.
  - Verified 2026-12-01: every design finished in both universes, 176 months each. Between the smoke run and this one, the only code change was #88. The other commit in between holds only the smoke run's own trial records.
  - Trial records: six, commit `92ecc4a` (2026-11-29 11:43 UTC). The three U2 records decide; the three U1 records are report only.
- **Data:**
  - Prices: 5,878 tickers requested (5,570 U1 stocks, 862 S&P 500 members of 2007–2022, 12 ETFs with SPY and MTUM). 5,617 downloaded; 261 symbols returned nothing, mostly delisted. 5,605 stocks have prices, and the adjustment identities pass.
  - Data sets 2006Q1–2022Q3: 67 quarters, 3,835,178 P/S rows from original Form 4s. They give 250,075 candidate officer and director purchase rows in mapped U1 or S&P 500 stocks, from 26,358 insiders, whose P/S history is 1,016,321 rows.
- **EDGAR 2005:** 1,195 insiders needed their 2005 Form 4s. 14,049 filings were read (2005 for all of them, 2006–2007 for the 258 U2 insiders), giving 12,529 P/S rows from 2005 filings.
  - 9 filings failed after the retry: 7 had XML that does not parse, and 2 returned HTTP 502 or 504.
  - So 6 insiders' 2005 records are incomplete. Their 2008 purchases were classified "unknown" and left out: 3 U2 rows and 7 U1 rows.
- **Cross-check of record** (258 U2 insiders, Form 4s filed in 2006–2007): passed, Jaccard 0.9993 against the 0.98 threshold.
  - Filings: 2,613 by the EDGAR route against 2,614 in the data sets. Months: 1,408 in both, 0 only on the EDGAR route, 1 only in the data sets.
  - That one month, insider 1082878 in April 2006, belongs to the filing that returned HTTP 502 twice.
- **Acceptance times:** 4,501 filings dated on a month's last session; all 4,501 times read from EDGAR headers, none on a day other than the filing date.

### Results (U2 decides; net of 10 bps per side; alpha is CAPM against SPY, annualized)

| Design | Window | Months held | Alpha %/yr (95% CI) | Beta | p | Placebo diff %/month (95% CI) | Alpha at 20 bps |
|---|---|---|---|---|---|---|---|
| P1 | full | 176/176 | +0.93 (−2.84 to +4.39) | 0.70 | Holm 0.916 (raw 0.330) | −0.24 (−0.73 to +0.08) | +0.27 |
| P1 | B1 | 59/59 | −0.16 (−8.95 to +6.34) | 0.70 | raw 0.536 | −0.41 (−1.56 to +0.29) | −0.78 |
| P1 | B2 | 60/60 | +4.09 (−2.27 to +7.65) | 0.71 | raw 0.100 | −0.04 (−0.51 to +0.39) | +3.47 |
| P1 | B3 | 57/57 | −1.30 (−8.71 to +4.07) | 0.70 | raw 0.721 | −0.27 (−1.17 to +0.18) | −2.02 |
| P1v | full | 176/176 | +1.05 (−3.27 to +4.45) | 0.58 | Holm 0.916 (raw 0.305) | −0.12 (−0.48 to +0.15) | +0.45 |
| P1v | B1 | 59/59 | +1.05 (−5.20 to +4.85) | 0.53 | raw 0.360 | −0.12 (−0.78 to +0.44) | +0.52 |
| P1v | B2 | 60/60 | +4.16 (−2.19 to +7.58) | 0.69 | raw 0.101 | −0.07 (−0.55 to +0.35) | +3.54 |
| P1v | B3 | 57/57 | −3.79 (−14.51 to +3.38) | 0.61 | raw 0.847 | −0.17 (−0.92 to +0.23) | −4.45 |
| P2 | full | 166/176 | −4.50 (−11.66 to +5.26) | 1.09 | Holm 0.916 (raw 0.790) | −0.16 (−0.67 to +0.53) | −6.59 |
| P2 | B1 | 55/59 | −0.30 (−8.31 to +10.46) | 1.23 | raw 0.478 | +0.08 (−0.68 to +0.85) | −2.38 |
| P2 | B2 | 56/60 | −9.92 (−22.46 to +1.34) | 0.87 | raw 0.963 | −0.69 (−1.66 to +0.11) | −11.97 |
| P2 | B3 | 55/57 | +0.34 (−17.92 to +11.03) | 1.01 | raw 0.643 | +0.14 (−0.95 to +0.90) | −1.82 |

| Design | R1 60+ months | R2 alpha, CI and Holm p | R3 alpha > 0 in every block | R4 placebo diff and CI > 0 | R5 alpha > 0 at 20 bps | Verdict |
|---|---|---|---|---|---|---|
| P1 | pass | fail | fail (B1, B3) | fail | pass | FAIL |
| P1v | pass | fail | fail (B3) | fail | pass | FAIL |
| P2 | pass | fail | fail (B1, B2) | fail | fail | FAIL |

- Newey-West t of the full-window alpha: P1 0.51, P1v 0.53, P2 −1.17. Months are assigned to blocks by return month, February 2008 to September 2022.
- **Other measures (U2)**

  | Design | Traded weight a month | Max drawdown | Worst month | Against MTUM from 2013-05 (113 months) |
  |---|---|---|---|---|
  | P1 | 0.55 | −43.4% | −16.0% (2020-03) | −3.39%/yr (monthly −0.28%, CI −0.88% to +0.15%); cumulative +116% against +188% |
  | P1v | 0.51 | −30.9% | −16.0% (2020-03, exposure 1.0) | −5.24%/yr (monthly −0.44%, CI −1.29% to +0.08%); +84% against +188% |
  | P2 | 1.75 | −61.2% | −25.4% (2008-10) | not part of the design |

  - Traded weight is the two-sided total after the first month. P1v's exposure averaged 0.90 (minimum 0.37) and was below 1 in 41% of months.
  - P1 and P1v hold 25 stocks; P2 held 4.7 on average (at most 21).
- **P1's earnings-month share (report only):** 47.5% of P1's summed monthly gross return (0.607 of 1.276) came from holding-months whose stock had an 8-K item 2.02 reaction inside the holding period. Those were 1,475 of the 4,282 holding-months with SEC data. 118 holding-months (2.7%) had none: 10 of 353 tickers' SEC pages were refused by the acceptance-time convention check.
- **U1 (confirmation only, not part of the decision)**

  | Design | Alpha %/yr full (95% CI) | Beta | Holm p | Placebo diff %/month (95% CI) | 20 bps | B1, B2, B3 alpha | Max drawdown | Against MTUM |
  |---|---|---|---|---|---|---|---|---|
  | P1 | −0.50 (−5.03 to +4.08) | 0.72 | 1.000 | −0.26 (−0.86 to +0.18) | −1.47 | −0.48, +3.51, −4.36 | −45.9% | −5.53%/yr |
  | P1v | −0.36 (−4.92 to +4.01) | 0.59 | 1.000 | −0.08 (−0.49 to +0.27) | −1.24 | +0.96, +3.48, −6.98 | −33.1% | −7.49%/yr |
  | P2 | −8.52 (−13.77 to −2.75) | 1.20 | 1.000 | −0.41 (−0.76 to +0.01) | −10.73 | +0.12, −13.23, −9.31 | −54.1% | not part of the design |

  On U1 each design passes R1 only.

### Decision (registered Decision section, applied mechanically)

**No design passes.** P1, P1v and P2 each fail the five-part rule, so each is closed for good, with no re-tuning, and no forward shadow portfolio is built.
- The decision rests on the full non-smoke run 46248086437: all three blocks, one commit.
- As registered, a pass would have been weak evidence, because these results had been partly seen and survivorship flatters them. The fails are decisive.
- The Ideas engine, the swing sleeves, the forward test, its reviews and the frozen evidence files are unchanged.

### Data coverage by signal year (U2)

| Year | S&P 500 members (mean at month-ends) | With a bar | Eligible | Form 4 filings with P or S (all issuers) | U2 purchases classified | Opportunistic | Routine | Excluded (no 3-year history) | Unknown (2005) | P2 months held | P2 mean stocks | Member-days without a bar |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2008 | 497.9 | 303.6 | 293.7 | 77,256 | 926 | 116 | 112 | 695 | 3 | 12 | 7.00 | 39.1% |
| 2009 | 498.9 | 315.6 | 304.0 | 58,766 | 503 | 74 | 85 | 344 | 0 | 11 | 4.50 | 36.8% |
| 2010 | 498.1 | 326.6 | 322.4 | 63,784 | 462 | 47 | 87 | 328 | 0 | 12 | 3.58 | 34.5% |
| 2011 | 497.1 | 330.4 | 326.4 | 60,677 | 495 | 59 | 86 | 350 | 0 | 11 | 3.92 | 33.6% |
| 2012 | 497.1 | 340.8 | 337.0 | 61,644 | 446 | 43 | 125 | 278 | 0 | 10 | 3.08 | 31.5% |
| 2013 | 497.0 | 351.2 | 348.2 | 64,945 | 422 | 67 | 108 | 247 | 0 | 12 | 5.00 | 29.4% |
| 2014 | 498.2 | 357.3 | 355.4 | 62,716 | 396 | 46 | 101 | 249 | 0 | 10 | 3.42 | 28.3% |
| 2015 | 500.9 | 368.3 | 366.8 | 60,151 | 526 | 81 | 102 | 343 | 0 | 11 | 5.42 | 26.5% |
| 2016 | 505.6 | 387.3 | 384.2 | 53,518 | 593 | 72 | 185 | 336 | 0 | 12 | 4.33 | 23.4% |
| 2017 | 506.0 | 402.6 | 400.8 | 55,261 | 499 | 47 | 142 | 310 | 0 | 11 | 3.58 | 20.5% |
| 2018 | 505.6 | 411.3 | 410.5 | 55,692 | 622 | 75 | 174 | 373 | 0 | 12 | 5.67 | 18.7% |
| 2019 | 505.0 | 425.0 | 422.0 | 52,859 | 607 | 77 | 143 | 387 | 0 | 11 | 5.67 | 15.9% |
| 2020 | 505.0 | 440.6 | 437.4 | 57,076 | 698 | 92 | 127 | 479 | 0 | 11 | 6.50 | 12.8% |
| 2021 | 505.0 | 450.2 | 449.1 | 63,150 | 472 | 59 | 82 | 331 | 0 | 12 | 4.58 | 10.9% |
| 2022 | 504.0 | 460.2 | 458.9 | 36,946 | 432 | 42 | 110 | 280 | 0 | 8 | 4.62 | 8.3% |

- 2022 has signals through August and filings through Q3.
- Every eligible U2 stock resolved to an SEC CIK in every year.
- Purchases classified are (filing, insider, stock) rows known by the cutoff in an eligible stock. In total, 997 were opportunistic, 1,769 routine, 5,330 excluded and 3 unknown.
- 186 purchases, across all universes, were accepted after 20:00 ET on their month's last session, or later in that month, so they count for no month.
- Member-days without a bar are full calendar years: the survivorship the registration names (39% in 2008, 8% in 2022).

## Records close-out (2026-12-01)

- **`docs/research-summary.md`:** one table of every pre-registered study and swing sleeve so far, linked from CLAUDE.md.
- **Sleeve I's 2026 data sets** (open item corrected; no change to sleeve I's data or rules):
  - SEC's listing page names the data sets through 2026Q3. 2026Q4 is not published yet.
  - 2026Q2 (published 2026-07-09) and 2026Q3 (2026-10-07) sit under a new path, `/files/datastandardsinnovation/data/insider-transactions-data-sets/`. `scripts/build_insider_history.py` reads `/files/structureddata/data/...`, where they return 404, so the live job still logs them as missing (swing run 46127990151 of 2026-11-28: `['2026q2:404', '2026q3:404', '2026q4:404']`). Sleeve I's history therefore ends with 2026Q1.
  - The cluster test needs only the last 30 days, which the daily Form 4s cover.
  - The routine test reads the three prior calendar years, so from January 2027 it would miss 2026's April–December purchases. Reading the new path is a data change for sleeve I and needs the user's decision.
- **Health checks since 2026-11-30:** run 46576994440 is the Monday 2026-11-30 14:07 UTC slot. GitHub created it on Tuesday 2026-12-01 at 04:36 UTC, 14.5 h late. Result:
  - It succeeded with "OK" for session 2026-11-27, the latest due by 18:00 UTC the next day (nightly run 46127475496, swing marker processed).
  - It gave no late-start warnings, because no scheduled nightly or swing run fell in its 24-hour look-back.
  - The run before it, 46313342866 (Sunday 2026-11-29 slot, 7.5 h late), gave the same result.
- **Start delays** (`created_at` minus the cron slot; each day's runs paired with its slots in creation order, which reproduces the recorded week of 2026-11-23):
  - Week of 2026-11-23: nightly 10 runs, median 9.2 h (max 10.7); swing 5 runs, median 8.4 h (max 9.6).
  - Week of 2026-11-30: no median yet. By 14:47 UTC on Tuesday 2026-12-01, GitHub had not created a scheduled nightly or swing run for Tuesday's slots, 13.8 h after the 01:00 slot; Monday has none. That is already longer than any delay recorded before.
  - Today's 14:07 health-check slot had not started either. An external trigger stays documented but not set up (D6).

## Operations: external trigger, coverage audit and recorded gaps (2026-12-07)

The user's operations prompt of 2026-12-07 covered an external trigger (D6), recording missed sessions as gaps with no backfill and no retroactive signal (D7), and moving the app off its old GitHub token (D8). It was tooling, records and display only: no strategy rule, threshold, scoring input, evidence file or pre-registered file changed. No forward-test return was computed; Ideas are given as counts only.

### Coverage audit (scan dates 2026-10-19 to 2026-12-04; read only)

- Sources: `scan_log` (status, run id), the Actions API (every nightly and swing run, `created_at`), each swing run's log (which sleeves decided which session) and the `signals-ledger` branch.
- 34 sessions. Ideas: 32 `success` rows and 2 `stale_data` rows; every session has a `scan_log` row. Ideas issued (counts only): 62 in total, all on sessions up to 2026-11-30 (10-22 2, 10-23 3, 10-26 2, 10-27 1, 10-28 2, 10-29 9, 10-30 8, 11-02 3, 11-03 4, 11-04 7, 11-09 8, 11-10 5, 11-11 3, 11-12 4, 11-30 1; 0 on the others).
- Sessions with a missing decision:

  | Session | Ideas (`scan_log`) | Swing BUY decision | Recorded |
  |---|---|---|---|
  | 2026-10-19 | success | sleeve I skipped on run 39378050772 (SEC read timeout) | GAP (I) |
  | 2026-10-21 | `stale_data`: nightly 39730873219 scanned a stale cache | all sleeves (39732005177) | existing row |
  | 2026-10-23 | success | I skipped on 40068113460 (SEC read timeout) | GAP (I) |
  | 2026-10-27 | success | I skipped on 40646469286 (SEC read timeout) | GAP (I) |
  | 2026-10-30 | success | none: run 41178793179 failed at the job level; the next run processed 11-02 | GAP (all five) |
  | 2026-11-09 | success | I skipped on 42782536810 (daily Form 4s incomplete, 40 complete days) | GAP (I) |
  | 2026-11-12 | success | I skipped on 43389628619 (SEC read timeout) | GAP (I) |
  | 2026-11-13 | success | I skipped on 43571918970 (daily Form 4s incomplete, 39 complete days) | GAP (I) |
  | 2026-11-16, 11-18, 11-19, 11-23, 11-24 | success | I skipped on 44053653001, 44490821654, 44703519383, 45379363438, 45589404269 (SEC read timeout) | GAP (I) |
  | 2026-12-01 | `stale_data`: run 46759251697 was created at 22:23 UTC, 1.4 h after the close, before the day's bars existed; no later run came before 12-02's close | none: no swing run processed it (next run 46987928678 processed 12-02) | existing row; GAP (all five) |
  | 2026-12-03 | success (47271019589, the second slot's run; 47247460005 was stale) | none: the only run, 47248077397 (01:59 UTC 12-04), had stale data (SPY's latest bar 12-02); the next, 47502397221, processed 12-04 | GAP (all five) |

- Sleeve I decided two sessions late on a later run under the old catch-up: 2026-11-25 (Thanksgiving re-run 45975807493) and 2026-11-30 (46698960225). Both are recorded as SCAN lines with `catch_up: true`.
- The nightly's second (04:00 UTC) slot saved Ideas session 2026-12-03; the swing has one slot, so it lost that session.

### Start delays since 2026-12-01

- Scheduled nightly runs (slots 01:00 and 04:00 UTC, Tue–Sat): 46700596090 created 2026-12-01 17:13, 46759251697 12-01 22:23, 46986552488 12-02 22:35, 47028671357 12-03 03:34, 47247460005 12-04 01:54, 47271019589 12-04 05:03, 47501532356 12-05 08:55, 47523284792 12-05 13:07. Swing (01:20 UTC, Tue–Sat): 46702721972 12-01 17:24, 46987928678 12-02 22:44, 47248077397 12-04 01:59, 47502397221 12-05 09:05.
- Tuesday's and Wednesday's first runs were 16.2 h and 21.6 h late (swing 16.1 h and 21.4 h). From Thursday, some slots produced no run, so the slot of each later run cannot be told; the Thursday swing slot has no run at all.

### Records (D7)

- **Ideas:** backup `backups/scan_log_20261207T065502Z/` (39 rows; local, never committed), read back before any write. Both missed sessions already had a non-`success` row, so no row was written. Migration `supabase/migration_2026_12_07_scan_log_updated_at.sql` (applied 2026-12-07) adds `scan_log.updated_at`, which the nightly now sets on every write, so the health check can tell a late scan.
- **Swing:** ledger commit `69b7f8a` on `signals-ledger` appends 170 lines to 34 session files (26 GAP, 144 SCAN), 0 lines changed or deleted. A GAP line is `{"action": "GAP", "sleeve", "session_date", "reason", "run_id"}`. A SCAN line records a sleeve's BUY decision for a session (`run_id`, `decided_at`, `catch_up`). No `swing_signals` or `swing_ledger` row was written.
- Both are "no decision": the review workflow and the app read `swing_signals`, which these lines never touch, and the consistency check counts only BUY, SELL and CORRECTION lines. `scripts/check_swing_ledger.py` after the append: 1,570 signals, 466 void; jsonl consistent (3,103 entries), `swing_ledger` consistent (2,933).

### Fixes

| PR | What | CI |
|---|---|---|
| #93 | Swing: exits reconcile every session, BUYs for the latest session only, a GAP line per sleeve for each earlier session it never decided, a SCAN line per decision, a job-summary line. Nightly writes `scan_log.updated_at`. Health check over the last 10 sessions past their deadline (18:00 UTC the next day): an unrecorded miss fails, recorded gaps and late sessions warn, the token warns 14 days before its expiry; the processed-marker rule is gone | PR 47810269786; main 47811237524 |
| #94 | External trigger: `/cron/dispatch/<job>` (`frontend/src/lib/cron-dispatch.ts`), crons in `frontend/vercel.json`, nightly input `skip_if_done`. `actions.ts` reads `GH_DISPATCH_TOKEN` only; a run-status check that is refused (401/403 or another error) now shows "unknown" with the HTTP status instead of "queued". README, `docs/operations.md` | PR 47811188945 failed: the route sat under `frontend/src/app/api`, which `scripts/test_decommissioning_and_recommendation_isolation.py` forbids, so it moved to `frontend/src/app/cron/dispatch/[job]`; 47812023330 green; main 47812464254 |
| #95 | `harness_reference.yml`: base and head of the harness on run 40205392302's 2022–2026 window, compared | PR 47813327982; main 47813756433 |
| #96 | Replay parity: the live VIX override in `--replay-session` mode only (below) | PR 47813550342, 47813817614 |

- Vercel production deployments: 8346647975 (`0d14211`, #94) and 8346815599 (`875e890`, #95), both `success`.

### Replay parity: the VIX override (#96)

- **Finding:** the live nightly turns a session's regime to bear when the VIX closes above 40 (`apply_vix_override`, `VIX_EMERGENCY_THRESHOLD = 40.0`, strictly above). `scripts/validate_backtest_pipeline.py --replay-session` did not, so a replay of such a session could differ from the live scan.
- **Fix:** in `--replay-session` mode only, the replay reads that session's VIX close (`replay_vix_close`, None when missing) and applies the same rule (`vix_regime`). The replay output records `vix_close` and `regime`. Backtests and research runs are untouched. `tests/test_replay_vix.py` (2 tests) is registered in `scripts/run_all_regressions.py`.
- **Proof (reference run 47813810206, success):** the harness at base `0d14211` and at head `c5647b9` on run 40205392302's 2022–2026 window gave identical trades and statistics (`base_equals_head`, `trades_equal` and `stats_equal` all true). Against run 40205392302 itself (1,640 issued, 1,631 closed, −0.793%/idea beta-adjusted, CI −1.393 to −0.224), both base and head give 1,635 issued, 1,626 closed, −0.804%/idea (CI −1.419 to −0.232). 1,603 of the run's closed ideas (98.28%) match by ticker, signal date and strategy (mean −0.7928 vs −0.7962), 992 of them with identical returns. Because base shows the same differences, they come from today's data, not from the change. The run logged its two trials (main `cf9bf77`, `ab6c070`). The STOP rule did not apply.

### Trigger and token status (2026-12-07)

- **Not active yet.** The Vercel CLI here is not logged in, so `CRON_SECRET` could not be set and the route answers 503 (it checks the secret first). The check after deploy (the route with the secret for `job=health`, and GitHub's `GitHub-Authentication-Token-Expiration` header) is still to do: Vercel Authentication answers 302 on the deployment URLs. `docs/operations.md` has the steps.
- `GH_DISPATCH_TOKEN` expires 2027-03-07 according to the token's settings; GitHub's header has not been read yet.
- **Old `GITHUB_TOKEN`:** not identified and not deleted. Identifying it needs the CLI (`vercel env pull` to a file outside the repo, one call to `/rate_limit`). Nothing reads it any more: `actions.ts` was its only reader, and no other file reads `GITHUB_TOKEN`, `GH_TOKEN` or `GITHUB_PAT` at runtime.

### Trigger live (2026-12-07, later the same day; done by the owner in the Vercel and GitHub dashboards)

- **`CRON_SECRET`:** a random 64-hex value, generated in the browser and saved as a Vercel Secret, Production only. Nobody has the value.
- **Production redeploy:** `dpl_AEVD9U8zgX2EwSDpf9NnGGLh2FZm` ("Redeploy of sf9UJeDWR", source #97 `aae85f5`), the current production deployment.
- **Route check:** the health job, run by hand (Vercel, Schedules, Cron Jobs, Run) at 13:55:11 UTC, logged `[cron health] workflow_health.yml: HTTP 204; token expires 2027-03-06 18:30:00 UTC`. It dispatched "Workflow health #13", run 47835831387 (`workflow_dispatch`, `aae85f5`, success, "OK").
- **Token expiry:** GitHub's header gives 2027-03-06 18:30 UTC (00:00 IST on 03-07). The 2027-03-07 recorded earlier came from the token's settings page and was 5.5 hours late. CLAUDE.md now records GitHub's value, and `tests/test_workflow_health.py` checks that the health check reads 2027-03-06 from it.
- **Deployment Protection:** Vercel Authentication with Standard Protection protects everything except production domains. So the cron calls to production are not blocked, and the production domain is public.
- **Owner decisions (2026-12-07):**
  - `GITHUB_TOKEN` stays in Vercel for now. D8's deletion is on hold, and nothing reads the variable.
  - The app's access stays as it is, a known and accepted risk: a public production domain, and no login check on `removeRecommendationAction` (which marks an idea `manually_removed`) or on the Refresh action (which dispatches a workflow).
- **Vercel:** Cron Jobs are now labelled "legacy", to be migrated to Schedules later. Existing cron jobs keep running, so nothing changed.

### Insider step since #91 (swing runs from 2026-12-01)

| Run | Session | Stale | Insider data | Data sets |
|---|---|---|---|---|
| 46698960225 | 2026-11-30 | no | complete | 20 quarters, 176,543 purchase rows, 9,616 symbols; missing only 2026Q4 (404) |
| 46702721972 | 2026-11-30 (already scanned) | no | complete | same |
| 46987928678 | 2026-12-02 | no | complete | same |
| 47248077397 | latest bar 2026-12-02 | yes | complete | same |
| 47502397221 | 2026-12-04 | no | complete | same |

No run since #91 hung in the insider step.

## Operations: stale prices at 01:57 UTC, three attempts a session, nothing decided after the next open (2026-12-09)

The user's operations prompt of 2026-12-09: find out why the Vercel-triggered runs at 01:57 UTC found stale prices, then have each session decided by the first run with fresh data before its next open. Decisions D9 (several idempotent Vercel attempts a session; GitHub's crons the last fallback) and D10 (nothing is decided after a session's next open, 09:30 ET; a later run records a gap). Tooling, scheduling and records only: no strategy rule, threshold, scoring input, evidence file or pre-registered file changed, and no forward-test return was computed.

- **STOP check:** no pre-registered file defines how a decision after the next open is treated. `docs/forward-test-reviews.md` counts "Ideas issued by a successful nightly"; `docs/swing-program.md` sets "Fill = open of session t+1", which D10 follows.

### Diagnosis (read only, from the run logs)

Every run that fetched the session's bar since 2026-12-01. "Without the bar" means Yahoo answered without it; no run logged a 429, "Too Many Requests" or a yfinance rate-limit error. Swing counts (≈) come from the run's `fresh_pct` (recently trading U1 tickers). Runs marked * fetched only the tickers still lacking the bar; their counts are after the run.

| Run | Job | Start UTC | Start ET | Session | Tickers | Bar present | Without the bar | Rate limited | Other error or timeout | Fresh % | SPY | Result |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 46759251697 | nightly | 12-01 22:23 | 17:23 | 12-01 | 5,583 | 5,417 | 166 | 0 | 0 | 97.0 | stale (11-30) | `stale_data` |
| 46986552488 | nightly | 12-02 22:35 | 17:35 | 12-02 | 5,580 | 5,436 | 144 | 0 | 0 | 97.4 | stale (12-01) | `stale_data` |
| 46987928678 | swing | 12-02 22:44 | 17:44 | 12-02 | 5,579 | ≈5,435 | ≈143 | 0 | 1 | 97.41 | present | decided |
| 47028671357* | nightly | 12-03 03:34 | 22:34 | 12-02 | 5,580 | 5,578 | 2 | 0 | 0 | 100.0 | present | success |
| 47247460005 | nightly | 12-04 01:54 | 20:54 | 12-03 | 5,580 | 469 | 5,111 | 0 | 0 | 8.4 | stale (12-02) | `stale_data` |
| 47248077397 | swing | 12-04 01:59 | 20:59 | 12-03 | 5,579 | ≈438 | ≈5,141 | 0 | 0 | 7.85 | stale (12-02) | stale |
| 47271019589* | nightly | 12-04 05:03 | 00:03 | 12-03 | 5,580 | 5,575 | 5 | 0 | 0 | 99.9 | present | success |
| 47501532356 | nightly | 12-05 08:55 | 03:55 | 12-04 | about 5,580 | all but 2 | 2 | 0 | 0 | 100.0 | present | success |
| 47502397221 | swing | 12-05 09:05 | 04:05 | 12-04 | 5,578 | ≈5,577 | ≈1 | 0 | 0 | 99.98 | present | decided |
| 47966880435 | nightly | 12-08 01:57 | 20:57 | 12-07 | 5,578 | 464 | 5,114 | 0 | 0 | 8.3 | stale (12-04) | `stale_data` |
| 47966883096 | swing | 12-08 01:57 | 20:57 | 12-07 | 5,577 | ≈436 | ≈5,141 | 0 | 0 | 7.82 | stale (12-04) | stale |
| 48052974389* | nightly | 12-08 11:46 | 06:46 | 12-07 | 5,578 | 5,577 | 1 | 0 | 0 | 100.0 | present | success |
| 48053909918 | swing | 12-08 11:52 | 06:52 | 12-07 | 5,577 | 5,577 | 0 | 0 | 0 | 100.0 | present | decided |
| 48209133913 | nightly | 12-09 01:57 | 20:57 | 12-08 | 5,578 | 2,656 | 2,922 | 0 | 0 | 47.6 | present | `stale_data` |
| 48209136687 | swing | 12-09 01:57 | 20:57 | 12-08 | 5,577 | ≈2,639 | ≈2,938 | 0 | 0 | 47.32 | present | stale (below 95%) |
| 48302865990* | nightly | 12-09 12:33 | 07:33 | 12-08 | 5,575 | 5,574 | 0 | 0 | 1 | 100.0 | present | success |
| 48305167747 | swing | 12-09 12:46 | 07:46 | 12-08 | 5,574 | 5,574 | 0 | 0 | 16 | 100.0 | present | decided |

- 48305167747's 16 failed fetches (14 timeouts or failed time-zone lookups, among them SPY, after an "Invalid Crumb" 401; 2 with no rows) were all tickers whose 12-08 bar the 01:57 run had already cached.
- **Fetch windows** (yfinance 1.7.0 reads a date string as midnight in the exchange's time zone, New York, and a missing `end` as now). Nightly: `start` = last cached − 7 days, `end` = the session + 1 day, so 12-08 00:00 ET for session 12-07 at both 01:57 and 11:46 UTC. Swing: `start` = last bar − 7 days, no `end`: up to the moment of the request, after the close either way. The nightly's SPY check (`src/regime.py`): `end` = the runner's UTC date, 12-08 at both times. Every window covers the session's bar at 01:57 UTC as at 11:50 UTC.
- **Verdict: the data was not yet published; not throttling, not our date handling.**
  - Around 21:00 ET (20:54–20:59) Yahoo's bar for the session was missing for 92%, 92% and 52% of tickers on three sessions, in both jobs.
  - Not throttling: no run logged a rate-limit error, and the stale runs logged no error besides SVA's (a delisted ticker) "no price data". The fresh run 48305167747 hit timeouts and a 401 and still had every bar.
  - Not our dates: the windows were the same in the stale and fresh runs, and runs already on the next UTC day at 22:34 ET and 00:03 ET were complete.
  - About 1.5 hours after the close the bars were 97% there (the nightly's 1% rule made those runs `stale_data`; the swing's 95% rule decided). From 22:34 ET on they were complete.
  - Why Yahoo drops them around 21:00 ET is not visible from our side.

### 2026-12-07 and 2026-12-08

| Session | Ideas (`scan_log`) | Swing | After the next open? |
|---|---|---|---|
| 2026-12-07 (Mon) | `stale_data` at 02:07 UTC 12-08 (47966880435), then `success` at 11:53 UTC (48052974389, GitHub's late cron); 0 ideas. GitHub's next cron run (48091829790, 15:18 UTC) found the success and stopped. | stale at 01:57 (47966883096: reconcile only, nothing pushed); decided at 12:15 UTC by 48053909918 (GitHub's cron, 10.5 h late): SCAN lines for all five sleeves, 26 BUYs (T 17, E 2, I 4, P 3), 7 SELLs (ledger commit `f58deb2`) | No: decided before the 14:30 UTC open |
| 2026-12-08 (Tue) | `stale_data` at 02:04 UTC 12-09 (48209133913), then `success` at 12:39 UTC (48302865990, GitHub's cron); 0 ideas | stale at 01:57 (48209136687): 8 SELLs only (`d730f7b`); decided at 12:54 UTC by 48305167747 (GitHub's cron, not a manual run): SCAN lines for all five sleeves, 12 BUYs (T 9, P 3), 2 more SELLs (`98c71bf`) | No: decided before the 14:30 UTC open |

- Both sessions were saved by GitHub's late crons, not by the trigger.
- Earlier decisions after a session's next open (forward test from 2026-10-19; `scan_log` times and SCAN `decided_at`): only session 2026-11-30. The runs dispatched on 2026-12-01 decided it after that day's 14:30 UTC open: nightly 46684557920 at 16:01 UTC (1 idea issued), swing 46684670099 at 16:24 (T, E, N, P) and 46698960225 at 17:33 (I). D10 is not retroactive: it stays as recorded.

### Changes (D9, D10; PR #99)

- **Three attempts** (`frontend/vercel.json`): `daily-a` `5 23 * * 1-5`, `daily-b` `5 6 * * 2-6`, `daily-c` `5 10 * * 2-6`. Each dispatches what `daily` did: the nightly with `skip_if_done`, then the swing. These are the defaults. The diagnosis supports them: B and C fall in the window where every run so far had the bars, and A is a cheap early try that fails closed if the bars are missing. Separate paths per cron (`frontend/src/lib/cron-dispatch.ts`). Health moved to `10 15 * * *` (Vercel) and `7 15 * * *` (GitHub), after the latest session's deadline. Saturday and every GitHub cron are unchanged.
- **Swing early exit:** when every sleeve's `processed_session` (`swing_sleeve_status`) is the latest completed session, the job stops after that read, before the price and SEC loads, and the workflow skips saving the cache. Before, every swing run took about 10 to 26 minutes.
- **D10, swing** (`after_open_gaps`, checked at decision time): after the session's next open, each sleeve that has not decided it gets GAP lines for it and for any earlier undecided session, and no BUYs. Exits still reconcile. The sleeve's `processed_session` moves on to the session, so later runs stop early.
- **D10, nightly** (`past_next_open`, checked at the start): after the next open a whole-universe run scans nothing. A session without a `scan_log` row gets `missed` (counts 0, "No scan: this run started after the session's next open (... UTC). Forward-test gap; no backfill (D10)."). An existing row is kept: a `success` was decided, and a `stale_data` row already records the gap with its cause. Refresh (`--tickers`) is not affected.
- **Health check:** a session's deadline is its next open (`next_open_utc` in `src/utils/market_date.py`: NYSE holidays and DST; early closes never move an open), instead of 18:00 UTC the next day.
- Unchanged: the nightly's 1% and the swing's 95% freshness rules, every strategy rule and evidence file.
- **Observation (not changed, per the prompt):** on time, GitHub's fallback crons (nightly 01:00 and 04:00 UTC, swing 01:20 UTC) fall at 20:00–23:00 ET, around the window where Yahoo lacked the bars. They worked only because GitHub started them hours late.

## Operations: attempt A's first night, A at 04:05 UTC, the nightly's second D10 check, session 2026-11-30 (2026-12-10)

The user's operations prompt of 2026-12-10. Tooling, scheduling and records only: no strategy rule, threshold, scoring input, evidence file or pre-registered file changed. No forward-test return was computed or looked at, 11-30's included.

### Attempt A's first night (session 2026-12-09)

Vercel's `daily-a` (`5 23 * * 1-5`) fired at 23:31 UTC, 18:31 ET.
- **Nightly 48431325486** (23:31–23:40 UTC):
  - SPY's latest bar was 2026-12-08 at its start;
  - 158 of 5,575 tickers (2.8%) had no 2026-12-09 bar, over the 1% rule;
  - so `stale_data`, written at 23:39:00 UTC, with no ideas.
- **Swing 48431328980** (23:31–23:45 UTC): `fresh_pct` 97.18 and `stale` false, so it decided the session.
  - SCAN lines for all five sleeves, `decided_at` 23:41:03 UTC;
  - 20 BUYs (T 11, P 9) and 14 SELLs (T 13, I 1);
  - ledger commit `e03c98b`.
- **Attempt B** (`daily-b`, `5 6 * * 2-6`) fired at 06:35 UTC on 2026-12-10, 01:35 ET:
  - nightly 48488522448 (06:35–06:39 UTC) rescanned 2026-12-09 with 1 ticker short of its bar (`stale_tickers_skipped=1`), so `scan_log` 2026-12-09 is `success`, written at 06:38:32 UTC;
  - swing 48488524931 exited at once: "Every sleeve has decided session 2026-12-09: nothing to do."
  - GitHub's fallback crons had not created a run for the session by then.

The session's bar by a run's start time (ET), extending the table of 2026-12-09:

| Start, ET | Bars present | Runs |
|---|---|---|
| 17:23–17:44 | about 97% (97.0–97.41) | 46759251697, 46986552488, 46987928678 |
| 18:31 | about 97% (swing 97.18; the nightly missed 2.8%) | 48431325486, 48431328980 |
| 20:54–20:59 | 8–48% | 47247460005, 47248077397, 47966880435, 47966883096, 48209133913, 48209136687 |
| 22:34 onward | 99.9–100% | 47028671357, 47271019589, 47501532356, 47502397221, 48052974389, 48053909918, 48302865990, 48305167747, 48488522448 (01:35 ET, 1 missing) |

So at 18:31 ET the swing decides with about 3% of bars missing, while the Ideas scan waits for complete data.

### Changes (PR #100)
- **Attempt A** moves to `5 4 * * 2-6` (`frontend/vercel.json`): 23:05 ET, 00:05 in summer, inside the window where every observed run had complete bars. B (`5 6 * * 2-6`), C (`5 10 * * 2-6`), health, saturday and GitHub's crons are unchanged. So are the swing's 95% and the nightly's 1% rules.
- **The nightly's second D10 check** (`jobs/generate_signals.py`). #99 checked only at the start, and a full run takes 7.5–10.6 minutes. A whole-universe scan now checks again right before it writes the session's results.
  - If the next open has passed, it writes nothing for the session: no lifecycle, signals, `signals_history`, exclusions file or `scan_log` row.
  - It keeps an existing `scan_log` row, or else writes #99's `missed` row, and logs "This run crossed session ...'s next open".
  - Refresh (`--tickers`) is not affected.

### Session 2026-11-30: the evidence

All three runs were dispatched by hand on 2026-12-01, during that day's session, after its 14:30 UTC open:

| Job | Run | UTC | Commit | Decided |
|---|---|---|---|---|
| nightly | 46684557920 | 15:53–16:02 | 8ae4a4b | the session (`success`, 1 idea) |
| swing | 46684670099 | 15:54–16:24 | 8ae4a4b | sleeves T, E, N, P |
| swing | 46698960225 | 17:05–17:33 | cecfd45 | sleeve I |

**Nightly:**
- Ticker bars:
  - The refresh asked for `end` = 2026-12-01. yfinance reads that as 00:00 ET and excludes it; the log shows "1d 2026-11-20 -> 2026-12-01", and "2025-06-17 -> 2026-12-01" for full refetches.
  - The Cross-Sectional ranking ran on session 2026-11-30, the last date across the panel.
  - So no ticker had a 12-01 bar.
- SPY (regime): `end` was the runner's date, 12-01, which is excluded. The log shows "Date: 2026-11-30". The HMM path did not run.
- SEC filings: a report counts for session `as_of` only when accepted by 20:00 ET that day (`src/earnings_pit.py`), whatever the run's clock.
- **VIX: a 12-01 bar reached the decision.**
  - `apply_vix_override` reads `yf.Ticker("^VIX").history(period="1d")`, the latest bar, with no end. At 15:54 UTC on 12-01 that was 12-01's partial bar ("[VIX] VIX level: 19.9 (Normal)").
  - The override acts only above 40 (`VIX_EMERGENCY_THRESHOLD`), and ^VIX closed at 21.96 on 11-30 (Yahoo, read 2026-12-10). So the regime and the strategy set were the same as with the session's close: the bar reached the decision without changing it.
- Lifecycle: it reads the cache; the nightly reads no other intraday quote.

**Swing, both runs:**
- Prices: `update_live_prices` saves each ticker's bars only through `latest_completed_session()`, which was 2026-11-30 at both runs (`src/swing/live.py`, `save`). The decisions read the saved files, so Yahoo's partial 12-01 bars were dropped before use. Both runs logged "Latest completed NYSE session: 2026-11-30" and `latest_bar` 2026-11-30.
- Filings: the rules count 8-Ks accepted by 20:00 ET on t (`src/swing/events.py`, `src/swing/engine.py`; `tests/test_swing_pit.py`). The Form 4 days and EDGAR daily indexes run through the session.
- No 12-01 bar reached a swing decision.

### Session 2026-11-30: the outcome
- **Swing:** 11-30 stays as recorded. The review's swing section adds a secondary table without its signals, labelled "secondary: excludes 2026-11-30 (decided after its next open); not part of the pre-registered verdict" (`scripts/forward_test_review.py`). The swing report is report-only, and its primary tables are unchanged.
- **Ideas: stopped and asked, nothing changed.**
  - The prompt's treatment for a decision that a later bar reached is to record 11-30 as a gap and have the review handle it like the gap sessions.
  - The review's LIVE population is the ideas of `scan_log` successes, as `docs/forward-test-reviews.md` registers it: "LIVE: Ideas issued by a successful nightly from scan date 2026-10-20 on. Excluded: OBE (2026-10-16) and anything before 2026-10-20."
  - The 11-30 nightly succeeded and issued one idea. Excluding it would change that population, and the file says "Nothing in this file changes after results exist."
  - The Ideas treatment of 11-30 waits for the user's decision.
- **Not changed (out of scope), the VIX read:**
  - The live VIX check still reads the latest ^VIX bar, while the backtest's override uses the session's VIX close (`scripts/validate_backtest_pipeline.py`).
  - Under D10 every decision comes before the next open, so the latest bar is the session's, unless Yahoo posts a ^VIX bar for the next day before an attempt (C fires 05:00–07:00 ET). Whether it does was not checked.
