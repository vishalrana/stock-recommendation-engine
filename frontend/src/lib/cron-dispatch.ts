// External trigger (docs/operations.md, "External trigger"): Vercel cron (frontend/vercel.json) calls
// /cron/dispatch/<job>, which starts the engine's GitHub workflows on time with GH_DISPATCH_TOKEN.
// GitHub's own schedules stay as a fallback; their late runs skip a session that is already done.

export const REPO = 'vishalrana/stock-recommendation-engine';

export type Dispatch = { workflow: string; inputs: Record<string, string> };

// Inputs reproduce each workflow's scheduled behaviour.
const DAILY: Dispatch[] = [
  { workflow: 'nightly_scan.yml', inputs: { skip_if_done: 'true' } }, // never scans a session twice
  { workflow: 'swing_signals.yml', inputs: { dry_run: 'false' } },    // stops at once when every sleeve decided it
];

export const JOBS: Record<string, Dispatch[]> = {
  daily: DAILY,
  // Three attempts a session (D9, frontend/vercel.json): the first with fresh data decides it; the others exit
  // at once. Separate paths, one cron each.
  'daily-a': DAILY,
  'daily-b': DAILY,
  'daily-c': DAILY,
  health: [{ workflow: 'workflow_health.yml', inputs: {} }],
  saturday: [
    { workflow: 'parity_replay.yml', inputs: {} },                       // the week's latest successful session
    { workflow: 'forward_test_review.yml', inputs: { dry_run: 'false' } }, // a review only when one is due
  ],
};

export type DispatchResult = { workflow: string; status: number; tokenExpires: string | null; error?: string };

export type CronEnv = { CRON_SECRET?: string; GH_DISPATCH_TOKEN?: string };

/** Authorizes a Vercel cron call, then dispatches the job's workflows. Never logs or returns a secret. */
export async function runCronJob(
  job: string,
  authorization: string | null,
  env: CronEnv,
  fetchFn: typeof fetch = fetch,
  log: (line: string) => void = console.log,
): Promise<{ status: number; body: Record<string, unknown> }> {
  if (!env.CRON_SECRET) {
    log(`[cron ${job}] CRON_SECRET is not configured: nothing dispatched`);
    return { status: 503, body: { error: 'CRON_SECRET is not configured' } };
  }
  if (authorization !== `Bearer ${env.CRON_SECRET}`) {
    return { status: 401, body: { error: 'unauthorized' } };
  }
  const plan = JOBS[job];
  if (!plan) {
    return { status: 404, body: { error: `unknown job: ${job}` } };
  }
  if (!env.GH_DISPATCH_TOKEN) {
    log(`[cron ${job}] GH_DISPATCH_TOKEN is not configured: nothing dispatched`);
    return { status: 503, body: { error: 'GH_DISPATCH_TOKEN is not configured' } };
  }
  const results: DispatchResult[] = [];
  for (const d of plan) {
    const r: DispatchResult = { workflow: d.workflow, status: 0, tokenExpires: null };
    try {
      const res = await fetchFn(`https://api.github.com/repos/${REPO}/actions/workflows/${d.workflow}/dispatches`, {
        method: 'POST',
        headers: {
          Accept: 'application/vnd.github+json',
          Authorization: `Bearer ${env.GH_DISPATCH_TOKEN}`,
          'X-GitHub-Api-Version': '2022-11-28',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ ref: 'main', inputs: d.inputs }),
        cache: 'no-store',
      });
      r.status = res.status;
      r.tokenExpires = res.headers.get('github-authentication-token-expiration');
      if (res.status !== 204) r.error = (await res.text()).slice(0, 200);
    } catch (e: unknown) {
      r.error = e instanceof Error ? e.message : 'request failed';
    }
    log(`[cron ${job}] ${d.workflow}: HTTP ${r.status}${r.tokenExpires ? `; token expires ${r.tokenExpires}` : ''}${r.error ? `; ${r.error}` : ''}`);
    results.push(r);
  }
  const ok = results.every((r) => r.status === 204);
  return { status: ok ? 200 : 502, body: { job, ok, results } };
}
