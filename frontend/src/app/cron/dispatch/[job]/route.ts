import type { NextRequest } from 'next/server';
import { runCronJob } from '@/lib/cron-dispatch';

// Vercel cron entry point (frontend/vercel.json): Authorization: Bearer ${CRON_SECRET}.
export async function GET(request: NextRequest, ctx: { params: Promise<{ job: string }> }) {
  const { job } = await ctx.params;
  const { status, body } = await runCronJob(job, request.headers.get('authorization'), {
    CRON_SECRET: process.env.CRON_SECRET,
    GH_DISPATCH_TOKEN: process.env.GH_DISPATCH_TOKEN,
  });
  return Response.json(body, { status });
}
