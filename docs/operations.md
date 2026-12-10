# Operations

Moved verbatim from CLAUDE.md on 2026-10-14; CLAUDE.md holds the binding rules and links here.

## Operations (GitHub Actions)

- The repo is public, so GitHub Actions minutes on standard runners are free; the free plan's minute quota applies only to private repos. The GitHub CLI is installed and logged in (`C:\Program Files\GitHub CLI\gh.exe`, scopes repo and workflow). Use it to dispatch workflows (`gh workflow run`), read logs (`gh run view --log`) and manage secrets (`gh secret set`).
- **Nightly scan timing (2026-10-10, about 8.4 min for the scan step):**

  | Part | Time |
  |---|---|
  | Price download (5,598 tickers) | 277 s |
  | Post-Earnings Drift scan | 110 s |
  | Indicators and Pullback scan | 47 s |
  | Scoring and context | 27 s |

  - Drift: the scan answers from the preloaded earnings calendar instead of making one Supabase query per ticker.
  - Download: it uses 200-ticker chunks with a 0.25 s pause instead of 100-ticker chunks with a 1 s sleep, and re-requests a 7-day overlap so a failed chunk heals the next night (same request count). yfinance throughput did not rise with more threads or concurrent chunks (tested), so those were not changed.
- **Per-ticker freshness gate:** a ticker whose latest cached bar is older than the market session is never evaluated. Provider health reports `stale_tickers_skipped`.
- **Refresh Current Ideas** restores the nightly's `data-cache-v2-*` cache and never saves one. It used its own nearly empty `v1` cache, so every idea was skipped for having too few bars and Refresh changed nothing. It now downloads its few tickers up to the market date. Its lifecycle safeguard requires current price data for every target, not strategy eligibility; before this, one open idea under the liquidity floor (AII) blocked updates for all of them. Verified 2026-10-10 in run 38056801266 (1 min 46 s): all 30 ideas reconciled, LILAK closed at its stop, GDDY reached T1, and SEC fundamentals were written for 29 of 29 open ideas.
- **Refresh button (site):**
  - It sends every active idea (the old cap of 30 is gone; the limit is now 200) and polls for up to 15 minutes, showing the queued or running state and the elapsed time.
  - Each outcome has its own message with a link to the run.
  - After success, the cards adopt the refreshed server data. They used to keep a `useState` copy seeded once, so the page showed the pre-refresh list until a full reload.
- If a GitHub run page keeps showing "in progress" after a run finished, check `gh run view <id>`. On 2026-10-10 a 46-second refresh run still showed as running in the browser after 9 minutes.

## Swing signals operations

#### Operations
- Nightly workflow: `.github/workflows/swing_signals.yml`, schedule `20 1 * * 2-6` (01:20 UTC, Tuesday–Saturday, after each US session).
- Ledger: daily events go to `ledger/YYYY-MM-DD.jsonl` on the orphan branch `signals-ledger`.
- Research: `.github/workflows/swing_research.yml`, which has data, replication, a per-sleeve matrix and decide jobs. The first full run takes about 1 h with a warm cache and about 5–6 h cold.
- Optional secrets: `APPRISE_URLS` (alerts; LIVE sleeves only), `GROQ_API_KEY` / `GEMINI_API_KEY` (shadow LLM labels), `FINNHUB_API_KEY` / `FMP_API_KEY` (analyst archive). Missing secrets degrade to unavailable. As of 2026-10-14 only `SEC_USER_AGENT`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY` and `TIINGO_API_KEY` are set.

## Database reset (2026-10-14)

- See `docs/research-history.md`, Status log, entry 2026-10-14, for the reason, the backup and the row counts.

## Parity tooling and the nightly schedule (2026-10-20)

- `parity_replay.yml` (manual, input `session`; and every Saturday 12:00 UTC for the latest session of the past week whose nightly succeeded, usually Friday's): replays one live Ideas session through the harness and compares the decisions (`scripts/parity_replay.py`); about 25 minutes (prices and SEC filings re-downloaded; run 39384095078 took 23). A session whose nightly status is not `success` is not replayed (a warning in the run).
- `scripts/dedupe_signals_history.py <dates>`: dry run by default; `--yes` backs up `signals_history` and removes earlier runs' rejected rows for those scan dates.
- The nightly cron is 01:00 UTC Tuesday–Saturday, but GitHub starts scheduled runs hours late: a median of 4.7 h in mid-October and 9.2 h in the week of 2026-11-23 (see "Late starts" below). A run whose bars stop before the latest completed session is `stale_data` and publishes nothing.
- Second attempt (2026-10-20, user decision): cron `0 4 * * 2-6`. A scheduled run exits before any download when `scan_log` already has a `success` row for the latest completed session (`generate_signals.session_already_succeeded`, `SKIP_IF_SESSION_DONE`); any other status (`stale_data`, `degraded_sec`, ...) or an unreadable `scan_log` scans again. The two runs share the `nightly-scan` concurrency group, so they never overlap; `validate-outcomes` is skipped when the scan was. Manual dispatches always scan.
- Weekly full refresh: added 2026-10-20 (Saturday `--cache-mode force`) and reverted 2026-10-21 before its first run: it wiped the cache inside the job that scans Friday's session, nothing checked completeness, and a partial download would have been restored all week. Every nightly is incremental. Re-adjusted history is handled outside the scan (see the status log, "Data handling after the forward-test start"). `CACHE_MODE` in the environment is never read; the mode is passed on the command line, and `--force-refresh` wins over the default.
- `price_refresh_timing.yml` ("Price cache tools", no Supabase): `time` restores the nightly cache and times `refresh_with_actions` (not saved; `--actions-since` for a heavier night; `--screen` for the live Cross-Sectional ranks on a session); `rebuild` downloads the full adjusted history into a fresh directory and saves it as the newest nightly cache only if coverage, history length and the last bar pass. Every writer of the nightly cache (the nightly, this workflow and `refresh_earnings.yml`, since #75) is in the `nightly-scan` concurrency group, so none overlaps another and the newest saved cache is the one restored. Rebuilt once on 2026-10-21 (run 39634873548). Since 2026-10-22: the cron fires every Sunday at 12:00 UTC and the job skips at "Monthly only" except on the first Sunday of the month, when it rebuilds (mode `rebuild`, first scheduled rebuild 41333457607 on 2026-11-01), with a drift report in the job summary; input `cache_key` restores an exact saved cache for diagnostics; `--screen` writes the live ranking (artifact `price-cache-tools`). `parity_replay.yml` exits 1 when the issued sets differ or a 65+ candidate's stage differs, and writes the difference table to the job summary.

## Workflow health check (2026-11-28; ten sessions since 2026-12-07)

`workflow_health.yml` runs `scripts/workflow_health.py` daily: from GitHub's cron (15:07 UTC) and from the external trigger's health job (fires 15:00-15:59 UTC, see "External trigger"), and on dispatch. Both come after the latest session's deadline (14:30 UTC, 13:30 UTC in summer). It needs `actions: write` only to re-enable a workflow. A failure makes GitHub email the owner. With `APPRISE_URLS` set, the same text also goes out through Apprise; that secret isn't set yet.

Each run checks the last 10 sessions whose deadline has passed. A session's nightly and swing are due by its next open: 09:30 ET on the next NYSE session (D10, 2026-12-09; it was 18:00 UTC the next day before). Nothing is decided after that open, so a late decision is now a recorded gap rather than a late one.

| Check | Fails when (or warns, where marked) |
|---|---|
| Workflow states | A workflow with a cron isn't `active`. One disabled for inactivity (`disabled_inactivity`) is re-enabled through the API and still reported. One disabled by hand is reported and left as it is. |
| Ideas, per session | No `scan_log` row at all: an unrecorded miss. A non-success row (`stale_data`, `missed`, ...) is a recorded gap: warning. |
| Swing, per session and sleeve | Neither a BUY decision (a `SCAN` line, or a `BUY` line, in `ledger/<session>.jsonl` on `signals-ledger`) nor a `GAP` line: an unrecorded miss. A `GAP` line is a recorded gap: warning. A later session's processing never counts for an earlier one. |
| Deadline (warning) | A session's nightly success (`scan_log.updated_at`, else `created_at`) or a sleeve's decision (`SCAN` `decided_at`) came after its deadline, whatever triggered the run. |
| Token (warning) | From 14 days before the `GH_DISPATCH_TOKEN` expiry recorded in CLAUDE.md. |
| Weekly runs | One of these has no non-cancelled run since its slot, checked the next day: Saturday's parity replay and forward-test review, Sunday's earnings refresh and cache tools. On a month's first Sunday, the cache rebuild must also have run and passed. |

When it fails:
- **A workflow isn't active.** For `disabled_inactivity`, nothing to do: it was re-enabled, and the next slot fires. For `disabled_manually`, look for the reason in the repo and the Actions UI. Re-enable it (`gh workflow enable <file>`) only if nothing records a reason.
- **An Ideas session has no `scan_log` row.**
  - If the session's next open has not passed, dispatch `gh workflow run nightly_scan.yml`.
  - Otherwise it is a gap (D7: no backfill; D10). Any nightly run before the next session's close writes the row itself: `status` `missed`, counts at 0, `error_message` "No scan: this run started after the session's next open (... UTC). Forward-test gap; no backfill (D10)." After that close, back up `scan_log` and add the same row by hand.The app, the parity replay and the forward-test review treat every non-success status alike: shown as a note, never replayed, left out of the review.
- **A swing sleeve has no decision for a session.**
  - If the session's next open has not passed, dispatch `gh workflow run swing_signals.yml`. A run for a session every sleeve has decided stops at once.
  - Otherwise the next run writes the `GAP` lines itself: after the open, for the session (D10); later, for every session between a sleeve's last decision and the latest. If a session stays unrecorded, append one line per sleeve to its file on `signals-ledger` by hand, without touching existing lines: `{"action": "GAP", "sleeve": ..., "session_date": ..., "reason": ..., "run_id": ...}`.
  - The run's "Ledger consistency" step must pass. `GAP` and `SCAN` lines are never signals; the check counts BUY, SELL and CORRECTION lines only.
- **A weekly run is missing.** Dispatch it (`gh workflow run <file>`). For a failed first-Sunday rebuild, dispatch `price_refresh_timing.yml` with mode `rebuild`, outside the nightly's hours.
- **The check itself couldn't run** (an API error, Supabase unreachable, the ledger branch unreadable). It fails closed. Rerun it with `gh run rerun <id>`.

## Forward-test reviews (2026-11-28)

- `forward_test_review.yml` runs `scripts/forward_test_review.py` on Saturdays at 13:17 UTC.
  - It reviews only when a date in `docs/forward-test-reviews.md` (R1 2027-01-16, R2 2027-04-17, R3 2027-10-16, R4 2028-10-14) has passed and `docs/forward-test-reviews/<date>.md` doesn't exist yet. Otherwise it says no review is due and stops.
  - A review first runs the swing job read-only (`--dry-run --review-report`, swing cache restored, never saved), then the Ideas review.
  - It commits the report, with its run id, to main.
  - On STOP or END it also commits `config/forward_test_status.json` and `frontend/src/lib/forward-test-status.json`, and the app shows the banner after the Vercel deploy.
- Dispatch inputs:
  - `dry_run`: fixtures only, no live outcomes, no commit. Dry run 46159215427.
  - `as_of`: run as of a date.
- Inputs: `data/forward_test/backtest_40205392302_trades.csv` (for the STOP paths; sha256 in that folder's README) and `replay_ideas.jsonl`, which is empty because the forward test has no gap after 2026-10-21.

## Swing ledger consistency and corrections (2026-11-28)

- Every swing run ends with `scripts/check_swing_ledger.py --ref origin/signals-ledger`. The check requires:
  - every `swing_signals` row has exactly one BUY in the jsonl and in `swing_ledger`;
  - every closed row has exactly one SELL, dated by its exit session;
  - `void` rows are excluded.

  It runs even when the engine step fails, but not on dry runs.
- Corrections are never edits.
  - `gh workflow run swing_signals.yml -f plan_corrections=true` writes the plan as the artifact `swing-corrections-plan`. It reads Supabase and writes nothing.
  - `python scripts/correct_swing_records.py <plan> --apply --ledger-dir <signals-ledger worktree>/ledger` first backs up `swing_signals`, `swing_ledger` and `swing_events` to `backups/swing_<UTC>/` (local) and checks the read-back. It then updates Supabase and appends CORRECTION lines to the jsonl. Commit and push those lines to `signals-ledger`.
  - The first correction: plan 46156151999, backup `backups/swing_20261128T150843Z/`, ledger commit `c28bf1f`. See `docs/research-history.md`.

## External trigger (D6, 2026-12-07)

GitHub starts scheduled runs late, and the delay kept growing: a median of 9.2 h in the week of 2026-11-23, then 16 to 21+ h, with some runs never started. That cost the BUY decisions of whole sessions (`docs/research-history.md`, "Operations: external trigger, coverage audit and gaps"). So Vercel's cron now starts the runs, and GitHub's own schedules stay as a fallback.

**Status:** live since 2026-12-07. Production was redeployed with `CRON_SECRET` (`dpl_AEVD9U8zgX2EwSDpf9NnGGLh2FZm`, source `aae85f5`). The health job, run by hand at 13:55:11 UTC, logged `[cron health] workflow_health.yml: HTTP 204; token expires 2027-03-06 18:30:00 UTC` and dispatched run 47835831387 (success, OK).

**Route.** `GET /cron/dispatch/<job>` on the Vercel app (`frontend/src/app/cron/dispatch/[job]/route.ts`; logic and tests in `frontend/src/lib/cron-dispatch.ts`, `frontend/tests/cron-dispatch.test.tsx`). It is not under `app/api`: `scripts/test_decommissioning_and_recommendation_isolation.py` keeps that folder, where the old unauthenticated routes lived, empty.
- It accepts only Vercel's cron calls, which send `Authorization: Bearer <CRON_SECRET>`. Anything else gets 401. Without `CRON_SECRET` or `GH_DISPATCH_TOKEN` it dispatches nothing and answers 503.
- It calls GitHub's `workflow_dispatch` with `GH_DISPATCH_TOKEN`, then logs each dispatch's HTTP status and the token's expiry header (`GitHub-Authentication-Token-Expiration`). It never logs the token.

**Schedules** (`frontend/vercel.json`, in UTC). On the Hobby plan a cron fires anywhere in its hour (seen: 01:57 for `5 1`, 23:31 for `5 23`). ET is UTC-5 in winter and UTC-4 in summer; IST is UTC+5:30 all year.

| Job | Schedule (UTC) | Fires, UTC | Fires, ET (winter / summer) | Fires, IST | Dispatches |
|---|---|---|---|---|---|
| `daily-a` | `5 4 * * 2-6` | 04:00-05:00 Tue-Sat | 23:00-00:00 Mon-Fri, the session's night / 00:00-01:00 Tue-Sat | 09:30-10:30 Tue-Sat | `nightly_scan.yml` with `skip_if_done=true`, then `swing_signals.yml` with `dry_run=false` |
| `daily-b` | `5 6 * * 2-6` | 06:00-07:00 Tue-Sat | 01:00-02:00 / 02:00-03:00 | 11:30-12:30 | the same |
| `daily-c` | `5 10 * * 2-6` | 10:00-11:00 Tue-Sat | 05:00-06:00 / 06:00-07:00, at least 3.5 hours before the open (2.5 in summer) | 15:30-16:30 | the same |
| `health` | `10 15 * * *` | 15:00-16:00 daily | 10:00-11:00 / 11:00-12:00, after the open | 20:30-21:30 | `workflow_health.yml` |
| `saturday` | `20 12 * * 6` | 12:00-13:00 Sat | 07:00-08:00 / 08:00-09:00 | 17:30-18:30 | `parity_replay.yml` (the week's latest successful session) and `forward_test_review.yml` (a review only when one is due) |

`daily-a` ran at `5 23 * * 1-5` (18:00-19:00 ET) until 2026-12-10. On its first night (2026-12-09, 18:31 ET) 2.8% of the bars were still missing: the nightly wrote `stale_data` and the swing decided at 97%. Every run from 22:34 ET on had complete bars. It now shares its hour with GitHub's fallback nightly cron (`0 4 * * 2-6`); the concurrency group queues them, and the later one skips a session that succeeded.

**How a session gets decided** (D9 and D10, 2026-12-09):
1. The first attempt that finds fresh data decides it: the nightly with at most 1% of tickers lacking the session's bar (`MAX_STALE_TICKER_SHARE`), the swing with SPY's bar and at least 95% of tickers (`MIN_FRESH_PCT`). An attempt with stale data publishes nothing and fails closed: the nightly writes `stale_data`, the swing reconciles exits only.
2. If all three attempts find stale data, GitHub's late crons are the last fallback.
3. At the session's next open (09:30 ET) the window closes. A run after it decides nothing: the swing writes `GAP` lines for each sleeve that has not decided the session, and the nightly writes a `missed` row if the session has no `scan_log` row (an existing `stale_data` row already records the gap and its cause). The swing checks when it reaches its decision. The nightly checks at its start and again right before it writes the session's results, so a scan that crosses the open writes nothing (2026-12-10).
4. Why several attempts: around 21:00 ET Yahoo's daily bar for the session was missing for most tickers on three sessions, while runs from 22:34 ET on had it (`docs/research-history.md`, diagnosis of 2026-12-09). Attempts hours apart, with no retry loop against Yahoo.

**Safe to re-run.** Every attempt, and any manual run, is idempotent. The nightly skips a session `scan_log` holds as `success` (`skip_if_done`) and rescans a stale one. The swing stops before any download when every sleeve has decided the latest session (`processed_session` in `swing_sleeve_status`, which a D10 gap also moves on), and never issues a BUY twice. GitHub's late crons do the same. The workflows' concurrency groups keep runs from overlapping.

**Secrets** (Vercel, project `stock-recommendation-engine`, type Secret, Production only). A deployment captures them when it builds: redeploy after changing either.
- `GH_DISPATCH_TOKEN`: the fine-grained GitHub token `engine-dispatch`. It has access to this repository only, with Actions read and write and Metadata read. Its expiry is recorded in CLAUDE.md, and the health check warns 14 days before it. The app's Refresh button and its run-status check use it too (`frontend/src/app/actions.ts`).
- `CRON_SECRET`: a random 64-hex value, generated in the browser and saved as a Secret (Production only). Nobody has the value, and nothing needs it besides Vercel's cron.

**Run a job by hand:** Vercel, Schedules, Cron Jobs, the job's menu, Run. It calls the production route with the secret, so it dispatches real runs: `daily-a`, `-b` or `-c` the nightly (skipped if the session is already `success`) and the swing (stops at once if every sleeve decided the session), `saturday` the parity replay and the review. `health` is the safe one to test with.

**Rotate `CRON_SECRET`** (if it may have leaked): replace the value in Vercel (Production, Secret) with a new random one, then redeploy. A deployment keeps the copy it was built with, so the old value works until the new deployment is live. Then run `health` by hand and check for `HTTP 204` in the function log.

**Rotate the token** (before its expiry, or at once if it leaks):
1. GitHub, Settings, Developer settings, Fine-grained tokens: generate a new token with the same settings (this repository only; Actions read and write; Metadata read).
2. Vercel: replace `GH_DISPATCH_TOKEN` (Production, Secret) and redeploy.
3. Check the next dispatch: the function log shows `HTTP 204` and the new expiry. A run-status check from the app also works, and is read-only.
4. Record the new expiry in CLAUDE.md from the function log (GitHub's header), as "expires YYYY-MM-DD HH:MM UTC" on the `GH_DISPATCH_TOKEN` line: the health check reads the date right after "expires" (`TOKEN_EXPIRY`). Revoke the old token in GitHub.

**Deployment Protection.** The project uses Vercel Authentication with Standard Protection, which protects everything except production domains. So Vercel's cron calls to production are not blocked, and the production domain is public. Deployment URLs and previews answer 302 to Vercel's login. The app has no login of its own: anyone with the production URL can mark an idea removed or dispatch a Refresh. The owner accepted this on 2026-12-07 (CLAUDE.md, open items).

**Vercel "legacy" label.** Vercel now labels Cron Jobs "legacy", to be migrated to Schedules later. Existing cron jobs keep running, so nothing changes now. After a migration, check that the three jobs and their schedules are still there and that a hand-run `health` still logs `HTTP 204`.

**Turn the trigger off:** remove the `crons` entries from `frontend/vercel.json`, or disable them in the Vercel project's Cron Jobs settings, and redeploy. GitHub's crons keep running. If the trigger goes for good, revoke `GH_DISPATCH_TOKEN` and move the app's Refresh button to another token first.

**Check it works:** in Actions, `workflow_dispatch` runs of `nightly_scan.yml` and `swing_signals.yml` appear three times a session: 04:00-05:00, 06:00-07:00 and 10:00-11:00 UTC, Tuesday to Saturday. After the first fresh attempt, the later swing runs take about a minute and the nightly's skip.
