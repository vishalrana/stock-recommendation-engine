# Stock Recommendation Engine — Working Guide

This file holds the scope, the binding rules and the current state. Detailed records live in `docs/` (see "Where things live"); add history and results there, and change this file only for rules and state.

## What this is

A personal-use, quantitative research and recommendation engine for US equities. It scans a stock universe, applies the configured strategies, scores and ranks setups, calculates indicative entry, stop-loss, target and risk/reward levels and target-reach probabilities, and publishes recommendations. The user reviews the output and decides independently whether to trade.

## What this is not

- Not a trading bot: no order placement or brokerage execution.
- Not a portfolio manager: no position sizing, Kelly sizing, capital allocation or portfolio-state logic.
  - **Exception (adopted 2026-10-11, profitability program Phase 6):** display-only sizing guidance on the cards (hidden while Ideas are SHADOW, `frontend/src/lib/ideas-mode.ts`).
    - Shares are floor(account × risk % ÷ (entry − stop)), capped at the account size.
    - The account size and risk per idea are stored only in the viewer's browser (`localStorage`, `frontend/src/lib/sizing.ts`). They are never sent to the server, stored in Supabase, or read by the engine.
    - Nothing is ordered, allocated or tracked as a portfolio.
- Not a commercial or multi-tenant product.
- Not a security-hardening project: keep security proportionate to personal use.
- Not proof of profitability: passing tests or plausible-looking output does not establish a trading edge.

## Architecture

- **Python engine**: universe discovery, data processing, indicators, regime, strategies, scoring, risk and targets, recommendation generation.
- **GitHub Actions**: scheduled scans and automated checks.
- **Supabase**: stores recommendations and operational data.
- **Vercel app (`frontend/`)**: displays results only. It must never run the Python engine. Its one route, `/cron/dispatch/<job>` (Vercel cron), only dispatches GitHub workflows.
- **UX**: show ideas first, with deeper analysis on request. "Refresh" re-evaluates active tickers; it does not trigger a full-universe scan.

## Priority order

1. Mathematical and quantitative correctness.
2. Correct strategy qualification, scoring and ranking.
3. Recommendation lifecycle and history integrity.
4. Reliable data handling and scheduled execution.
5. Valid backtesting and evidence of a genuine edge.
6. A simple, useful personal interface.
7. Security and infrastructure, only where proportionate and necessary.

Get the maths and recommendation logic right first. Do not add complexity for its own sake.

## Rules

- **Analytics are not qualifiers.** Risk/reward, target-reach probabilities, targets and stop-losses are informational outputs. They must not qualify or reject a recommendation when qualification is meant to be score-based. A stock qualifies because it meets the defined strategy criteria. Flag any code where these metrics act as hidden gates.
  - **Exception (user decision 2026-10-11, not a tested result):** one explicit risk rule in `src/quant_config.py` (`src/trade_hygiene.py`), `STOP_CAP_ENABLED = True`, rejects a *new* idea if:
    - its stop sits further below the entry than min(3 × ATR14, 10% of entry).
    The R:R floor (`RR_FLOOR_ENABLED = False`, split from `RR_FLOOR_STOP_CAP_ENABLED`) was turned off on 2026-10-11 by user decision (this is a user decision, not a tested result; it affects only the Ideas product).
  - It acts only after the score has qualified the idea. Tiers stay score-based (`assign_tier`). It never closes or changes an open idea. Reach probabilities remain display-only. No other analytic may gate.
- **Check calculations rigorously**: RSI/ATR and other indicators (inputs, conventions, edge cases); scores, thresholds, ranking and filters; entry, stop, target and R:R; probabilities (validity, sample size, calibration); backtest execution; scale-outs and same-bar stop/target collisions; lifecycle transitions; timestamps, ticker identity and data provenance.
- **Present probabilities honestly**: they must be mathematically valid, calibrated and backed by enough data, and never presented as certainties.
- **Lifecycle integrity**: keep each recommendation's identity and status correct, preserve history, and never wrongly duplicate, replace or close a recommendation.
- **Backtests** must prevent look-ahead and survivorship bias, use realistic execution assumptions and trading costs, and validate out of sample.
- **Fail correctly**: on incomplete scans, stale or missing data, provider failures or thin samples, never silently publish misleading recommendations or corrupt existing records.
- **Strategy changes need evidence**: do not change the production strategy without backtest validation.

- **No look-ahead**: a decision at session t uses only bars through the close of t and filings accepted by the cutoff. Research and live share the same functions (`src/swing/`, `src/pipeline_steps.py`); keep the truncation and placeholder tests (`tests/test_swing_pit.py`, `scripts/test_no_lookahead.py`) passing.
- **Fail closed**: stale bars (latest bar older than the latest completed NYSE session), missing data or incomplete research inputs mean no new ideas or signals. Exits and lifecycle still reconcile. Never substitute constants for missing inputs.
- **Pre-registration**: research programs are pre-registered before any run. Their definitions and keep/kill rules are applied mechanically, every trial is logged in `config/research_trials.jsonl` (committed; each research workflow pushes its run's records with `scripts/persist_trials.py`), and parameters never change after results exist. Swing: `docs/swing-program.md`. Profitability program: `docs/research-history.md`.
- **Forward-test reviews**: pre-registered 2026-11-28 in `docs/forward-test-reviews.md`; never changed after results exist.
- **Quality study**: pre-registered 2026-11-29 in `docs/quality-study.md`; never changed after results exist.
- **Portfolio study**: pre-registered 2026-11-29 in `docs/portfolio-study.md`; never changed after results exist.
- **Results come from GitHub runs**: adopt research or evidence files only from a successful, non-smoke GitHub Actions run, with the run id recorded in the file. Never report anything as passed or verified without a GitHub Actions run id showing success.
- **Never write "edge" or "profitable"** unless the pre-registered edge criteria pass.
- **Pinned environment** (user decision, 2026-10-26 follow-up): every workflow runs on `ubuntu-24.04` with Python 3.11.17 and pip 26.2.1 and installs `requirements.lock` (the evidence runs' exact versions). A version change is its own PR. Nightlies and replays print the installed set in their job summaries.
- **Live = backtest (parity, since 2026-10-20)**: the nightly Ideas scan and the backtest harness apply the same rules through the same functions, and a rule change goes into both. Context (analyst, news) is display-only; every earnings date comes from SEC 8-K item 2.02 filings known at the decision (`src/earnings_pit.py`, `trade_hygiene.earnings_gate`); unknown dates are rejected. Check with `parity_replay.yml`.
- **Secrets and backups**: the repo is public. Never commit `.env`, keys, `backups/` or the SEC contact email; secrets live in `.env` and GitHub secrets only.

## Current state (2026-12-10)

- **Ideas profit research has ended; the engine is a screener** (user decision D3, 2026-11-29). The pre-registered quality study (`docs/quality-study.md`; run 46216103651, all three 2008–2022 blocks) tested three strict Ideas versions: no Trend Following, earnings reaction only, and the best idea of the week. None passed its five-part rule. There is no further tuning for profit on US data. The forward test and its reviews continue unchanged. Details: `docs/research-history.md`.
- **Portfolio study: no design passed, all three are closed** (run 46248086437, commit 4bdd472, all three blocks; smoke run 46247070189 decided nothing). Portfolio research reopened on US data by user decision D1 (2026-11-29), for a monthly portfolio and as research only. The pre-registered study, `docs/portfolio-study.md`, tested P1 a ranked C6 portfolio, P1v a volatility-managed P1, and P2 opportunistic insiders on 2008–2022. None met its five-part rule: every full-window alpha CI includes zero (Holm p 0.92 for each) and every placebo difference is below zero. Per the registered decision, each is closed for good, with no re-tuning, and nothing is built. The Ideas engine, its forward test and its reviews are unchanged. Every pre-registered study and swing sleeve so far: `docs/research-summary.md` (none has passed).

- **Ideas** (nightly scan, `nightly_scan.yml`): **SHADOW** since 2026-10-20 (user decision). Still scanned and logged every night on the parity configuration (score without context; point-in-time SEC earnings dates with unknown dates rejected; full-hold earnings rule, event lock, stop cap; R:R floor off), shown under "Not validated - do not trade", never alerted (the Ideas scan has no alert path). Backtest of exactly this configuration with correct SEC acceptance times (run 40205392302; user decision: it replaces run 39451924637, whose SEC times were partly wrong): 1,640 ideas, about 33.5 a month (strongly seasonal: 0.7–0.8 a session in March, April and October), −0.79%/idea beta-adjusted (CI −1.39 to −0.22, below zero: the book loses to SPY after beta), LATE −0.99 (CI −2.11 to +0.03), LATE vs SPY −1.07 (CI −2.22 to −0.04). The cards' issued-idea figures and verdict line come from run 40205392302. Scoring evidence (`config/strategy_performance.json`) stays frozen at run 39384088732 for the forward test (user decision): a known, bounded defect, since it was built on the same partly wrong SEC times and the fix moves it by at most 0.002 pp per setup.
- **Forward test**: starts with scan date 2026-10-19 (nightly run 39377064887, the first on the parity configuration); the configuration is final from scan date 2026-10-20. The 2026-10-19 scan ran the Cross-Sectional screen from before PR #20 and issued nothing, so no forward-test data is affected. Ideas issued before it (OBE, 2026-10-16) stay tracked but are excluded from forward-test evaluation. Scan date 2026-10-21 is a gap (the nightly scanned a stale cache and issued nothing; no backfill) and is left out of forward-test counts. Data-handling changes made after the start (price refetch after dividends and splits, stored levels rebased before replays, SEC acceptance times, the split check's two earlier sessions) are logged in `docs/research-history.md`. Gaps (D7: recorded, no backfill): 2026-10-21 and 2026-12-01, both `stale_data`. 12-01's only run started an hour after its close, and the next night's runs scanned 12-02. REPLAY (the 2026-10-26 outage window only) is empty, so COMBINED equals LIVE. Coverage audit of 2026-12-07: `docs/research-history.md`. Reviews follow `docs/forward-test-reviews.md`, run by `forward_test_review.yml` (Saturdays 13:17 UTC; R1 on 2027-01-16). A STOP or END writes `config/forward_test_status.json`, which the app shows as a banner.
- **Swing signals** (`swing_signals.yml`, started by the trigger's attempts; GitHub's 01:20 UTC Tue–Sat cron is a fallback): all five sleeves T, E, N, P and I are **SHADOW**. The pre-registered 2008–2022 holdout (run 38436737951) failed P1 for every sleeve, so they are shown under "Not validated - do not trade" and never alerted. The records were corrected on 2026-11-28: 466 duplicates and re-entries voided, 9 reopened and 16 exits changed on rebased levels (plan run 46156151999; backup `backups/swing_20261128T150843Z/`; append-only CORRECTION lines in the ledger). Every run ends with a ledger consistency check. A replay of signals from 2026-10-13 to 2026-11-27 (runs 46218128468 and 46215599553; report only) differs from the corrected live book in three ways: book cascades, the failed run of session 2026-10-30 (41178793179), and sleeve I's nights with incomplete insider data. BUYs are decided for the latest session only. Each sleeve's decision is a SCAN line in that session's ledger file, and every session it never decided gets a GAP line (#93, D7). These are recorded back to 2026-10-19 (ledger commit `69b7f8a`): no decisions on 2026-10-30, 12-01 and 12-03 (all sleeves), nor for sleeve I on 11 sessions (9 SEC read-timeout hangs, fixed by #91; 2 incomplete Form 4 days).
- **Monitoring and the external trigger**:
  - GitHub creates scheduled runs late and drops some: 16–21+ h late from 2026-12-01 (median 9.2 h in the week of 2026-11-23). Sessions 2026-12-01 and 2026-12-03 lost their swing BUY decisions, and 2026-12-01 its Ideas scan.
  - External trigger (user decision D6, #94), **live since 2026-12-07**: Vercel cron calls `/cron/dispatch/<job>` (`frontend/vercel.json`, UTC, fired anywhere in the hour):
    - three attempts a session (D9, 2026-12-09), each the nightly with `skip_if_done`, then the swing: `daily-a` `5 4 * * 2-6` (23:05 ET, 00:05 in summer; moved on 2026-12-10 from `5 23 * * 1-5`, whose first night, 18:31 ET on 2026-12-09, found 2.8% of the bars missing), `daily-b` `5 6 * * 2-6`, `daily-c` `5 10 * * 2-6` (at least 3.5 h before the open; 2.5 h in summer). The first attempt with fresh data decides the session; later ones exit at once (the swing before any download);
    - health `10 15 * * *`;
    - saturday `20 12 * * 6`: the parity replay and the forward-test review.
  - Why three attempts: the single 01:57 UTC attempt (about 21:00 ET) found Yahoo's bar for the session missing for 92%, 92% and 52% of tickers on 2026-12-03, 12-07 and 12-08. Nothing was throttled and the request windows were the same as those of the runs that later succeeded, so Yahoo had not published the bars yet; runs from 22:34 ET on had them. Diagnosis: `docs/research-history.md`.
  - GitHub's crons stay as the last fallback.
  - D10 (2026-12-09): nothing is decided after a session's next open (09:30 ET), when its fills had passed. A later run records a gap instead: swing GAP lines for each undecided sleeve, and a `missed` `scan_log` row when the session has none. The nightly checks at its start and again right before it writes the session's results (2026-12-10): a scan that crosses the open writes nothing. Before D10, only session 2026-11-30 was decided after its next open (by the runs dispatched on 2026-12-01). No bar after 11-30 reached the swing's decisions, so they stay as recorded and the review adds a secondary swing table without 11-30. The nightly's VIX check read 12-01's intraday ^VIX (19.9; the override needs above 40, and 11-30's close was 21.96), so its 11-30 treatment awaits the user (Open items).
  - `CRON_SECRET` is a Vercel Secret (Production). Production was redeployed with it (`dpl_AEVD9U8zgX2EwSDpf9NnGGLh2FZm`, source `aae85f5`). The health job, run by hand at 13:55 UTC, dispatched run 47835831387 (success, OK).
  - The trigger and the app's Refresh button use `GH_DISPATCH_TOKEN` (fine-grained `engine-dispatch`: this repo only, Actions read and write, a Vercel Secret, Production) only, and it expires 2027-03-06 18:30 UTC (GitHub's expiry header, read 2026-12-07).
  - `workflow_health.yml` (15:07 UTC, and the trigger's 15:10) checks the last 10 sessions past their deadline, the next open (D10; 18:00 UTC the next day before 2026-12-09):
    - an unrecorded miss fails;
    - recorded gaps and late sessions warn;
    - the token warns 14 days before its expiry.
  - `docs/operations.md` says what to do when it fails.
- **Data**: Supabase was reset on 2026-10-14 (backup `backups/supabase_20261013T230522Z/`, local only). Duplicate `signals_history` rows of 2026-10-12 and 2026-10-13 were removed on 2026-10-20 (backup `backups/supabase_20261020T064853Z/`). Details: `docs/research-history.md`.
- **SEC acceptance times** (#63, 2026-10-25): EDGAR switched `acceptanceDateTime` to true UTC, document by document from about 2026-10-14. The parser assumed the old convention, so the earlier evidence runs and the nightlies up to session 2026-10-23 read some earnings reaction sessions a day early. No issued forward-test idea changes. Details: `docs/research-history.md`.
- **Open items**:
  - There is no `APPRISE_URLS` secret.
  - Session 2026-11-30, Ideas (2026-12-10): a 12-01 bar (^VIX, intraday) reached the nightly's decision without changing it. Recording 11-30 as an Ideas gap would drop an idea issued by a successful nightly from the pre-registered LIVE population (`docs/forward-test-reviews.md`), so it waits for the user's decision. The live VIX check still reads the latest ^VIX bar (`period="1d"`), not the session's close as the backtest does.
  - `GITHUB_TOKEN` stays in Vercel for now (owner decision 2026-12-07; D8's deletion is on hold). Nothing reads it (#94). Its type is unknown.
  - **Known, accepted risk** (owner decision 2026-12-07): the production domain is public, because Standard Protection covers everything except production domains. The app has no login, so anyone with the URL can mark an idea `manually_removed` (`removeRecommendationAction`) or dispatch a Refresh. Access stays as it is.
  - Sleeve I's insider data sets: SEC moved 2026Q2 onward to a new path. `scripts/build_insider_history.py` reads it (#90), and the swing job reconnects to SEC before the insider step (#91); both are data-source fixes with no rule change. Swing run 46698960225 added 2026Q2 (6,821 rows) and 2026Q3 (6,805). 2026Q4 follows once SEC publishes it. Details: `docs/research-history.md`, data handling.

## Tests

- Python: `python scripts/run_all_regressions.py` (every suite; new tests must be registered there).
- Frontend (`frontend/`): `npm run lint`, `npm test`, `npm run build`.
- CI (`.github/workflows/ci.yml`) runs both on every push and PR. Merge nothing while CI is red.

## Where things live

| Topic | File |
|---|---|
| Data, lifecycle and strategy conventions | `docs/data-conventions.md` |
| Backtest harness and backtest results | `docs/backtest-results.md` |
| Research findings, profitability program, decision history, status log | `docs/research-history.md` |
| Every pre-registered study and swing sleeve: windows, results, verdicts, run ids | `docs/research-summary.md` |
| Swing program definitions, sleeves, P-rules, limitations | `docs/swing-program.md` |
| GitHub Actions, scan timing, Refresh, swing operations | `docs/operations.md` |
| Older reports and audits | `docs/*.md`, root `*_AUDIT.md` / `*_VALIDATION.md` / `*_REFACTOR.md`, `ROADMAP.md`, `RESEARCH_LOG.md` (historical; this file wins on conflict) |

Project skills (loaded on demand): `backtest-and-research`, `database-maintenance`, `release-and-deploy` in `.claude/skills/`.

# Compact instructions

When compacting, keep: test results (suite counts, pass/fail, failing output), every file path changed, every GitHub run id with its status, PR numbers, and open decisions or questions for the user.
