# Portfolio study: ranked and insider portfolios on US stocks, 2008–2022 (pre-registered 2026-11-29)

User decision (2026-11-29): research on US data reopens for a different product, a monthly portfolio, after the quality study ended Ideas profit research. The Ideas engine, its forward test and its reviews are unchanged.

## Known before registration
The following results on this window had already been seen. So a pass here is weak evidence that earns only a forward test, while a fail is decisive.
- Signal ICs on 2008–2022 (config/swing/replication.json):
  - C6: +0.031 (NW t 2.85) in U1 and +0.022 (t 1.65) in U2;
  - MOM12_1: about 0 in both;
  - RVOL252: +0.058 and +0.055.
- The swing sleeves' holdout results, including sleeve I (insider clusters) near zero.
- The quality study: Ideas Q0–Q3 on 2008–2022.
- The live records of US momentum, quality and minimum-volatility factor ETFs since 2013.

Survivorship flatters every result: 39% of S&P 500 member-days in 2008 and 8% in 2022 have no bar.

## Data
- Signals at month-ends from 2008-01-31 to 2022-08-31, with returns through 2022-09-30.
- Universe U2: stocks that were S&P 500 members at each month-end and have prices (the swing program's point-in-time membership), with at least 252 sessions of history and a traded close of at least $5. U1 (today's production universe, the top 1,000 by ADV20) is reported for confirmation only.
- Trades at the open of the session after each month-end. Each period's return runs from that open to the open after the next month-end, on total-return prices, at 10 bps per side of traded weight.

## Designs
- P1, ranked portfolio:
  - At each month-end, rank U2 by C6, with its definition and code unchanged from the profitability program.
  - Buy the top 25 at equal weight. Keep a holding while its rank is 50 or better, and replace sold names with the best-ranked stocks not held.
  - No stop-losses and no earnings filter.
- P1v, volatility-managed P1: P1's holdings at an exposure of min(1, 15% ÷ P1's annualized realized volatility over the prior 126 sessions), with the rest in cash at 0%.
- P2, opportunistic insiders:
  - At each month-end, hold at equal weight every U2 stock with at least one opportunistic open-market purchase (SEC Form 4, code P, by an officer or director) accepted during that month by 20:00 ET on its last session. Hold it for one month; hold cash if there are none.
  - Routine and opportunistic follow Cohen, Malloy and Pomorski (2012):
    - an insider with an open-market trade in the same calendar month in each of the three prior calendar years is routine;
    - any other insider with open-market trades in each of the three prior years is opportunistic;
    - insiders without three years of history are excluded.

## Measures
- Monthly net returns, with annualized CAPM alpha and beta against SPY. The 95% CI and one-sided p come from 2,000 bootstrap resamples of 12-month blocks; the Newey-West t is also reported.
- The same for each block: B1 2008–2012, B2 2013–2017 and B3 2018–2022.
- Placebo: 200 runs that each month draw as many random U2 stocks as the design holds. Report the paired monthly difference against the placebo median, before costs, with its CI.
- Also:
  - turnover, maximum drawdown, worst month, and alpha at 20 bps per side;
  - for P1 and P1v, the difference against MTUM from 2013-05 (report only);
  - for P1, the share of its return earned in stocks' earnings-announcement months (report only).

## Pass rule (P1, P1v and P2; Holm across the three)
A design passes only if all five hold:
1. At least 60 months with holdings.
2. Full-window alpha is above 0, with the CI lower bound above 0 and a Holm-adjusted one-sided p below 0.05.
3. Alpha is above 0 in each of B1, B2 and B3.
4. The paired difference against the placebo median is above 0, with the CI lower bound above 0.
5. Alpha is still above 0 at 20 bps per side.

## Decision
- A design that fails is closed for good, with no re-tuning.
- A design that passes becomes a candidate for a forward shadow portfolio. Nothing is built or traded until the user has read the report. If one is built:
  - it is marked daily against SPY and, for P1 and P1v, against MTUM;
  - it stops if its cumulative alpha falls below the 1st percentile of the backtest's bootstrap paths with the same number of months;
  - nothing is called working before 36 months of forward results.
