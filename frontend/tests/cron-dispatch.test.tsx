import test from 'node:test';
import assert from 'node:assert';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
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

test('cron: vercel.json holds three daily attempts (D9), health after the open, and only known jobs', () => {
  const crons: { path: string; schedule: string }[] = JSON.parse(
    readFileSync(join(__dirname, '..', 'vercel.json'), 'utf-8'),
  ).crons;
  const byJob = Object.fromEntries(crons.map((c) => [c.path.replace('/cron/dispatch/', ''), c.schedule]));
  assert.deepStrictEqual(byJob, {
    'daily-a': '5 4 * * 2-6', // 23:05 ET (00:05 in summer): every run from 22:34 ET on had complete bars
    'daily-b': '5 6 * * 2-6',
    'daily-c': '5 10 * * 2-6', // at least 3.5 hours before the open (2.5 in summer)
    health: '10 15 * * *', // after the latest session's deadline, its next open (14:30 UTC, 13:30 in summer)
    saturday: '20 12 * * 6',
  });
  for (const job of Object.keys(byJob)) assert.ok(JOBS[job], job);
  for (const job of ['daily-a', 'daily-b', 'daily-c']) assert.strictEqual(JOBS[job], JOBS.daily);
});
