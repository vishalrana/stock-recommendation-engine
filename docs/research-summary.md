# Research summary: every pre-registered study and swing sleeve

One row per pre-registered test, from the committed records: `docs/research-history.md`, `docs/swing-program.md`, `docs/quality-study.md`, `docs/portfolio-study.md` and `config/research_trials.jsonl`. Results come from the successful non-smoke GitHub runs listed. The table holds no forward-test returns. Updated 2026-12-01.

**Has any design passed its pre-registered test? No.**
- No study, variant or sleeve has passed a pre-registered test of returns, whether beta-adjusted or CAPM alpha.
- The only adoptions were:
  - the Phase 2 risk filters, adopted under R1 because they did not hurt;
  - the C6 ranking signal, under R3, which is an information-coefficient test, not a return test.
- The final production book then failed every EDGE CLAIM criterion.

| Study (pre-registered) | Date | Data window | Designs | Result | Verdict | Run ids |
|---|---|---|---|---|---|---|
| Profitability Phase 2: trade hygiene (R1) | 2026-10-11 | Oct 2022 – Oct 2026, production universe | `earnings_full_hold`, `event_lock`, `rr_floor_stop_cap`, `hygiene_all` | Paired diff vs production −0.05, +0.01, −0.11, +0.19 %/idea; every CI includes 0 | All four ADOPTED as risk rules (R1 adopts unless the CI is below 0). The R:R floor was later turned off by user decision | 38118783161 |
| Profitability Phase 3: signal IC (R3) | 2026-10-11 | 47 month-ends from Oct 2022 | MOM12_1, RESMOM, HI52, −FIP, −REV21, −RVOL252, C6 | Valid: HI52, −RVOL252 and C6 (IC 0.062, NW t 3.30) | C6 ADOPTED as the ranking signal (a ranking statistic, not a return) | 38119537011 |
| Profitability Phase 4: selection and structure (R2) | 2026-10-11 | Oct 2022 – Oct 2026 | `rank_select`, `cs_mom_12_1`, `momentum_rank_book`, `trail_after_t1`, `mr_liquid_only`, `no_rebound_entries` | No paired diff with a CI above 0; Holm p 0.94–1.00 | All six KILLED | 38122679781 |
| Profitability Phase 5: patterns (R4, R2) | 2026-10-11 | As Phases 3 and 4 | 7 pattern features; `hs_top_veto` | Only `hs_top_confirmed_20d` met R4 (t 3.04), with the opposite sign to a bearish pattern; the veto gave −0.02 (CI −0.07 to 0.00) | Veto KILLED; no feature used for ranking | 38119537011, 38122679781 |
| Profitability Phase 7: ML ranker (R5) | 2026-10-11 | 34 out-of-sample months | `lightgbm_ranker` | Out-of-sample IC 0.070 vs C6 0.065; paired +0.005 (CI −0.035 to +0.043) | KILLED | 38120977022 |
| Profitability EDGE CLAIM: final production book | 2026-10-11 | Oct 2022 – Oct 2026 | Production book, 127 ideas | −0.34%/idea beta-adjusted (CI −1.16 to +0.50); none of the four criteria met | FAIL: the cards say holding SPY did as well or better | 38122679781 |
| Swing sleeve T (trend) | 2026-10-11 | Holdout signals 2008-01-02 – 2022-09-30; U2 decides, U1 confirms | C6 top decile above a rising MA200 | U2: 5,669 signals, −0.15%/signal beta-adjusted (CI −0.43 to +0.12); Holm p 1.00 | SHADOW: fails P1, P2, P4, P5, P6, P8 (C6 IC t 1.65 in U2) and P3 | 38436737951 |
| Swing sleeve E (earnings reaction) | 2026-10-11 | As T | 8-K item 2.02 reaction with abnormal volume | U2: 1,144 signals, +0.17 (CI −0.70 to +1.11); Holm p 1.00 | SHADOW: fails P1, P2, P4, P5 | 38436737951 |
| Swing sleeve N (catalyst gap) | 2026-10-11 | As T | Gap session on an 8-K/6-K catalyst | U2: 411 signals, −0.71 (CI −1.74 to +0.29); Holm p 1.00 | SHADOW: fails P1, P2, P4, P5, P6, P3 | 38436737951 |
| Swing sleeve P (large-cap pullback) | 2026-10-11 | As T | RSI2 < 10 and below SMA5, above a rising MA200 | U2: 22,696 signals, −0.16 (CI −0.23 to −0.10); Holm p 1.00 | SHADOW: fails P1, P4, P5, P6, P3 | 38436737951 |
| Swing sleeve I (insider clusters) | 2026-10-11 | As T | Clusters of non-routine officer and director purchases | U2: 694 signals, +0.30 (CI −0.74 to +1.44); Holm p 1.00 | SHADOW: fails P1, P2, P4, P5, P3 | 38436737951 |
| Forward-test reviews | 2026-11-28 | Live Ideas from scan date 2026-10-19 | Reviews R1 onward (`docs/forward-test-reviews.md`) | Not yet due: R1 on 2027-01-16 | Pending | `forward_test_review.yml` (no review run yet) |
| Quality study | 2026-11-29 | Signals 2008-01-02 – 2022-09-30 | Q1 no Trend Following, Q2 earnings reaction only, Q3 best idea of the week (Q0 reference) | Beta-adjusted %/idea: Q1 −0.44 (CI −1.27 to +0.45), 211 ideas; Q2 −0.96 (−1.66 to −0.06), 5 ideas; Q3 +0.10 (−0.81 to +1.40), 478 ideas; Holm p 1.00 each | None passes; Ideas profit research ended (D3) | 46216103651 (smoke 46215533679) |
| Portfolio study | 2026-11-29 | Signals 2008-01-31 – 2022-08-31 | P1 ranked C6, P1v volatility-managed P1, P2 opportunistic insiders; U2 decides, U1 confirms | CAPM alpha %/yr: P1 +0.93 (CI −2.84 to +4.39), P1v +1.05 (−3.27 to +4.45), P2 −4.50 (−11.66 to +5.26); Holm p 0.92 each; every placebo diff below 0 | None passes; all three closed for good, with no re-tuning | 46248086437 (smoke 46247070189) |

Notes
- The swing overlays (G1, V1, X1) were not run: they apply only to LIVE sleeves. The earlier swing runs 38187747984 and 38189718125 (2026-10-12) wrote trial records but were not adopted.
- Backtests of the live Ideas configuration (runs 38500883442, 39384088732, 39451924637 and 40205392302) are evidence runs, not pre-registered tests. The latest, 40205392302, gives −0.79%/idea beta-adjusted (CI −1.39 to −0.22).
- Smoke runs decide nothing.
- Survivorship flatters every 2008–2022 result: 39% of S&P 500 member-days in 2008 and 8% in 2022 have no price bar.
