import test from 'node:test';
import assert from 'node:assert';
import { JOBS, runCronJob } from '../src/lib/cron-dispatch';

function fakeFetch(status = 204) {
  const calls: { url: string; body: unknown; auth: string }[] = [];
  const fn = (async (url: string, init: RequestInit) => {
    calls.push({ url, body: JSON.parse(String(init.body)), auth: (init.headers as Record<string, string>).Authorization });
    return new Response(status === 204 ? null : 'Bad credentials', {
      status,
      headers: { 'github-authentication-token-expiration': '2027-03-07 00:00:00 UTC' },
    });
  }) as unknown as typeof fetch;
  return { fn, calls };
}

const env = { CRON_SECRET: 's3cret', GH_DISPATCH_TOKEN: 'tok' };

test('cron: only a Vercel cron call with the secret dispatches anything', async () => {
  const { fn, calls } = fakeFetch();
  assert.strictEqual((await runCronJob('daily', null, env, fn, () => {})).status, 401);
  assert.strictEqual((await runCronJob('daily', 'Bearer wrong', env, fn, () => {})).status, 401);
  assert.strictEqual((await runCronJob('daily', 'Bearer s3cret', { GH_DISPATCH_TOKEN: 'tok' }, fn, () => {})).status, 503);
  assert.strictEqual((await runCronJob('nope', 'Bearer s3cret', env, fn, () => {})).status, 404);
  assert.strictEqual(calls.length, 0);
});

test('cron: daily dispatches the nightly (skip_if_done) and the swing job; logs statuses, never the token', async () => {
  const { fn, calls } = fakeFetch();
  const lines: string[] = [];
  const out = await runCronJob('daily', 'Bearer s3cret', env, fn, (l) => lines.push(l));
  assert.strictEqual(out.status, 200);
  assert.deepStrictEqual(calls.map((c) => c.url.split('/workflows/')[1]), ['nightly_scan.yml/dispatches', 'swing_signals.yml/dispatches']);
  assert.deepStrictEqual(calls[0].body, { ref: 'main', inputs: { skip_if_done: 'true' } });
  assert.deepStrictEqual(calls[1].body, { ref: 'main', inputs: { dry_run: 'false' } });
  assert.strictEqual(calls[0].auth, 'Bearer tok');
  assert.ok(lines.every((l) => !l.includes('tok') || l.includes('token expires')) && !lines.join().includes('Bearer'));
  assert.match(lines[0], /nightly_scan\.yml: HTTP 204; token expires 2027-03-07/);
});

test('cron: a failed dispatch is reported as 502, and health and saturday name their workflows', async () => {
  const { fn } = fakeFetch(401);
  const out = await runCronJob('health', 'Bearer s3cret', env, fn, () => {});
  assert.strictEqual(out.status, 502);
  assert.deepStrictEqual(JOBS.saturday.map((d) => d.workflow), ['parity_replay.yml', 'forward_test_review.yml']);
  assert.deepStrictEqual(JOBS.health.map((d) => d.workflow), ['workflow_health.yml']);
});
