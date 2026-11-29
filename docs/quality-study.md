# Quality study: strict Ideas versions on 2008–2022 (pre-registered 2026-11-29)

Written before the Ideas engine was run on any data before 2022-10-21. The versions were chosen after the 2022–2026 backtest showed Trend Following negative, earnings-reaction ideas near zero, and the engine's ranking not separating its top ideas. So 2022–2026 is not evidence for them. The swing sleeves' 2008–2022 results were also known: earnings reaction near zero, trend negative. Nothing in this file changes after any 2008–2022 Ideas result exists.

## Data
- Signals 2008-01-02 to 2022-09-30, run as three blocks: B1 2008-01-02 to 2012-12-31, B2 2013-01-02 to 2017-12-29, B3 2018-01-02 to 2022-09-30.
- Each block starts with an empty book and enough earlier history to warm up every indicator. Ideas still open at a block's end exit by the normal engine on later bars; nothing is truncated.
- Universe: today's production universe, each stock with its own history. Delisted stocks are missing, which flatters every result; the survivorship gauge is reported.
- Everything else is the production Ideas configuration frozen for the forward test:
  - score without context, with scoring evidence frozen at run 39384088732;
  - point-in-time SEC earnings dates (8-K item 2.02, 20:00 ET cutoff), with unknown dates rejected;
  - full-hold earnings rule, event lock and stop cap on; R:R floor off;
  - fills at the next open; 10 bps per side.

## Versions
- Q0, the reference and not a candidate: the production configuration unchanged.
- Q1, no Trend Following: Q0 with Trend Following setups disabled, in its own book.
- Q2, earnings reaction only: Post-Earnings Drift setups only, in its own book.
- Q3, the best idea of the week:
  - After each week's last session, take the one idea Q0 issued that week with the highest score. Ties go to the earlier signal session, then ticker A–Z.
  - Enter at the next session's open with the idea's original stop and targets.
  - Skip it if that open is at or below the stop or at or above the first target, or if the harness's earnings or event-lock checks fail for the new entry.
  - The holding limit counts from the new fill. At most one new idea a week.

## Measures (the harness's functions)
- Beta-adjusted % per closed idea at 10 bps per side, with a 95% CI from 2,000 signal-month block-bootstrap resamples, for the full window and for each block.
- Placebo: the harness's random-stock placebo with the same plan (200 runs); the paired difference against the per-idea placebo median, with its CI.
- Also: ideas a month, exits by type, the left tail (5th percentile and worst idea), the break-even cost, and the full-window mean at 20 bps per side.

## Pass rule (applied mechanically to Q1, Q2 and Q3; Q0 is reported only)
A version passes only if all five hold:
1. At least 100 closed ideas in the full window.
2. The full-window mean is above 0 with the CI lower bound above 0, and its one-sided bootstrap p-value, Holm-adjusted across Q1, Q2 and Q3, is below 0.05.
3. The paired difference against the placebo median is above 0, with the CI lower bound above 0.
4. The mean is above 0 in each of B1, B2 and B3.
5. The full-window mean is still above 0 at 20 bps per side.

## Decision
- No version passes: Ideas profit research ends. The engine stays a screener, with no further tuning for profit on US data. The forward test and its reviews continue unchanged.
- One or more pass: the report names them, and nothing goes live. Any next step, such as a shadow track or trading, is the user's decision after reading the report. A pass is weak evidence, because survivorship flatters these results.
