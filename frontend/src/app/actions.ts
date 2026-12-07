'use server';

import { revalidatePath } from 'next/cache';
import { getSupabase } from '../lib/supabase';


interface WorkflowRun {
  id: number;
  status: string;
  conclusion: string | null;
  html_url: string;
  created_at: string;
  head_branch?: string | null;
}

function errorMessage(e: unknown, fallback: string): string {
  return e instanceof Error && e.message ? e.message : fallback;
}

function fetchFailure(e: unknown): string {
  const err = e as { name?: string; message?: string } | null;
  return err?.name === 'TimeoutError' ? 'timeout' : (err?.message || 'fetch_error');
}

// Module-level debounce timer for server action dispatch optimization
let lastLocalDispatchTimestamp = 0;

export interface RemoveRecommendationParams {
  ticker: string;
  id?: string;
  scanDate?: string;
  reason: string;
  note?: string;
}

export async function removeRecommendationAction({
  ticker,
  id,
  reason,
  note,
}: RemoveRecommendationParams) {
  try {
    const supabase = getSupabase();
    const tickerClean = ticker.trim().toUpperCase();
    const today = new Date().toISOString().split('T')[0];
    const nowIso = new Date().toISOString();
    const sellReason = note && note.trim() ? `${reason}: ${note.trim()}` : reason;

    // 1. Update signals table
    const updateSignalsData = {
      status: 'manually_removed',
      sell_signal: true,
      sell_signal_reason: sellReason,
      exit_date: today,
      removal_reason: reason,
      removal_note: note?.trim() || null,
      removed_at: nowIso,
    };

    // Strict safeguard: manual removal requires an exact recommendation instance identifier (id / signal_id)
    if (!id) {
      return {
        success: false,
        error: 'Exact recommendation instance identifier (id / signal_id) is required for manual removal. Ticker-only and scan_date-only removals are strictly prohibited.',
      };
    }

    const { error: sigError } = await supabase.from('signals').update(updateSignalsData).eq('id', id);
    if (sigError) throw sigError;

    // 2. Update signals_history table for the EXACT recommendation instance
    const updateHistoryData = {
      outcome: 'manually_removed',
      outcome_date: today,
      sell_signal_reason: sellReason,
      removal_reason: reason,
      removal_note: note?.trim() || null,
      removed_at: nowIso,
    };

    const isNumericId = /^\d+$/.test(id);
    const { error: histError } = isNumericId
      ? await supabase.from('signals_history').update(updateHistoryData).eq('id', Number(id))
      : await supabase.from('signals_history').update(updateHistoryData).eq('signal_id', id);

    if (histError) throw histError;

    // 3. Revalidate path to refresh server components
    revalidatePath('/');

    return { success: true, ticker: tickerClean };
  } catch (error: unknown) {
    console.error('Failed to remove recommendation:', error);
    return { success: false, error: errorMessage(error, 'Failed to remove recommendation') };
  }
}

export interface LiveQuoteResult {
  price?: number;
  error?: string;
}

/**
 * Lightweight server action to fetch live market quotes for active stock ideas.
 * - Credentials remain strictly server-side
 * - Zero database writes or schema interaction
 * - No historical data, indicator, or strategy calculation
 * - Handles partial failure gracefully per ticker
 */
export async function fetchLiveQuotesAction(
  tickers: string[]
): Promise<Record<string, LiveQuoteResult>> {
  const results: Record<string, LiveQuoteResult> = {};
  if (!Array.isArray(tickers) || tickers.length === 0) {
    return results;
  }

  const uniqueTickers = Array.from(
    new Set(tickers.map((t) => t.trim().toUpperCase()).filter(Boolean))
  ).slice(0, 30);

  const tiingoKey = process.env.TIINGO_API_KEY;
  const finnhubKey = process.env.FINNHUB_API_KEY;

  await Promise.all(
    uniqueTickers.map(async (symbol) => {
      const diag: {
        symbol: string;
        tiingo?: { attempted: boolean; status?: number; price?: number; failure?: string };
        finnhub?: { attempted: boolean; status?: number; price?: number; failure?: string };
        yahoo?: { attempted: boolean; status?: number; price?: number; failure?: string };
      } = { symbol };

      // 1. Tiingo IEX quote (primary provider — live real-time trades only)
      if (tiingoKey && tiingoKey.trim().length > 0) {
        diag.tiingo = { attempted: true };
        try {
          const res = await fetch(
            `https://api.tiingo.com/iex/${encodeURIComponent(symbol)}?token=${tiingoKey.trim()}`,
            { cache: 'no-store', signal: AbortSignal.timeout(6000) }
          );
          diag.tiingo.status = res.status;
          if (res.status === 200) {
            const data = await res.json();
            if (Array.isArray(data) && data.length > 0) {
              const row = data[0];
              // Strictly require live traded quote: last or tngoLast (NEVER prevClose or previous close)
              const price = row.last ?? row.tngoLast;
              if (price !== undefined && price !== null && Number(price) > 0) {
                const finalPrice = Math.round(Number(price) * 100) / 100;
                diag.tiingo.price = finalPrice;
                console.info(`[Live Quote] ${symbol} retrieved via Tiingo: $${finalPrice}`);
                results[symbol] = { price: finalPrice };
                return;
              } else {
                diag.tiingo.failure = 'no_last_or_tngoLast_price';
              }
            } else {
              diag.tiingo.failure = 'empty_response_array';
            }
          } else {
            diag.tiingo.failure = `http_${res.status}`;
          }
        } catch (err: unknown) {
          diag.tiingo.failure = fetchFailure(err);
          console.warn(`[Live Quote] Tiingo error for ${symbol}: ${diag.tiingo.failure}`);
        }
      } else {
        diag.tiingo = { attempted: false, failure: 'missing_tiingo_api_key' };
      }

      // 2. Finnhub quote (secondary provider)
      if (finnhubKey && finnhubKey.trim().length > 0) {
        diag.finnhub = { attempted: true };
        try {
          const res = await fetch(
            `https://finnhub.io/api/v1/quote?symbol=${encodeURIComponent(symbol)}&token=${finnhubKey.trim()}`,
            { cache: 'no-store', signal: AbortSignal.timeout(6000) }
          );
          diag.finnhub.status = res.status;
          if (res.status === 200) {
            const data = await res.json();
            if (data && typeof data.c === 'number' && data.c > 0) {
              const finalPrice = Math.round(Number(data.c) * 100) / 100;
              diag.finnhub.price = finalPrice;
              console.info(`[Live Quote] ${symbol} retrieved via Finnhub: $${finalPrice}`);
              results[symbol] = { price: finalPrice };
              return;
            } else {
              diag.finnhub.failure = 'c_price_missing_or_zero';
            }
          } else {
            diag.finnhub.failure = `http_${res.status}`;
          }
        } catch (err: unknown) {
          diag.finnhub.failure = fetchFailure(err);
          console.warn(`[Live Quote] Finnhub error for ${symbol}: ${diag.finnhub.failure}`);
        }
      } else {
        diag.finnhub = { attempted: false, failure: 'missing_finnhub_api_key' };
      }

      // 3. Yahoo Finance v8 chart fallback (resilient query1/query2 with origin/referer headers, strictly regularMarketPrice only)
      diag.yahoo = { attempted: true };
      const yahooHosts = [
        'https://query1.finance.yahoo.com',
        'https://query2.finance.yahoo.com',
      ];
      const yahooHeaders = {
        'User-Agent':
          'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
        'Origin': 'https://finance.yahoo.com',
        'Referer': 'https://finance.yahoo.com/',
        'Accept': 'application/json',
      };

      for (const host of yahooHosts) {
        try {
          const res = await fetch(
            `${host}/v8/finance/chart/${encodeURIComponent(symbol)}?range=1d&interval=1m`,
            {
              cache: 'no-store',
              signal: AbortSignal.timeout(6000),
              headers: yahooHeaders,
            }
          );
          diag.yahoo.status = res.status;
          if (res.status === 200) {
            const data = await res.json();
            const meta = data?.chart?.result?.[0]?.meta;
            // NEVER accept previousClose or chartPreviousClose as live quotes
            const rawPrice = meta?.regularMarketPrice;
            if (typeof rawPrice === 'number' && !isNaN(rawPrice) && rawPrice > 0) {
              const finalPrice = Math.round(rawPrice * 100) / 100;
              diag.yahoo.price = finalPrice;
              console.info(`[Live Quote] ${symbol} retrieved via Yahoo (${host}): $${finalPrice}`);
              results[symbol] = { price: finalPrice };
              return;
            } else {
              diag.yahoo.failure = 'regularMarketPrice_missing_or_invalid';
            }
          } else if (res.status === 403) {
            diag.yahoo.failure = 'forbidden_403_ip_blocked';
          } else if (res.status === 429) {
            diag.yahoo.failure = 'rate_limit_429';
          } else {
            diag.yahoo.failure = `http_${res.status}`;
          }
        } catch (err: unknown) {
          diag.yahoo.failure = fetchFailure(err);
          console.warn(`[Live Quote] Yahoo error for ${symbol} via ${host}: ${diag.yahoo.failure}`);
        }
      }

      // All providers failed: log complete diagnostic breakdown safely
      console.warn(`[Live Quote All Providers Failed] ${symbol}:`, JSON.stringify(diag));
      results[symbol] = { error: 'Quote unavailable' };
    })
  );

  return results;
}

export interface TriggerRefreshIdeasResult {
  success: boolean;
  message?: string;
  error?: string;
  runId?: number;
  tickers?: string[];
  dispatchedAt?: number;
}

export interface WorkflowRunStatusResult {
  status: 'queued' | 'in_progress' | 'completed' | 'unknown';
  conclusion: 'success' | 'failure' | 'cancelled' | 'timed_out' | null;
  runId?: number;
  runUrl?: string;
  error?: string;
}

// Every active idea is refreshed (the old cap of 30 silently skipped the rest). The workflow
// spends ~2 s per idea, well inside its job timeout even at this limit.
const MAX_REFRESH_TICKERS = 200;

/**
 * Server action to trigger GitHub Actions workflow for targeted current-idea refresh.
 * - Runs securely in Vercel Server Environment
 * - Zero Python execution in Vercel runtime (delegated to GitHub Actions)
 * - GitHub token is strictly server-side (process.env.GH_DISPATCH_TOKEN: fine-grained, Actions read and write on this repo only)
 * - Tickers are strictly validated and sanitized against shell injection
 * - Dispatches .github/workflows/refresh_current_ideas.yml with tickers input
 */
export async function triggerRefreshCurrentIdeasAction(
  activeTickers?: string[]
): Promise<TriggerRefreshIdeasResult> {
  try {
    const supabase = getSupabase();
    let tickersToRefresh = activeTickers;

    if (!tickersToRefresh || tickersToRefresh.length === 0) {
      const { data: rows, error: fetchErr } = await supabase
        .from('signals')
        .select('ticker')
        .in('status', ['open', 'pending']);

      if (fetchErr) {
        throw new Error(`Failed to query active recommendations: ${fetchErr.message}`);
      }

      tickersToRefresh = (rows || []).map((r: { ticker?: string | null }) => r.ticker).filter((t): t is string => Boolean(t));
    }

    // Strict validation and sanitization: only alphanumeric, dot, hyphen tickers
    const sanitizedTickers = Array.from(
      new Set(
        tickersToRefresh
          .map((t) => (typeof t === 'string' ? t.trim().toUpperCase() : ''))
          .filter((t) => /^[A-Z0-9.\-_]{1,10}$/.test(t))
      )
    ).slice(0, MAX_REFRESH_TICKERS);

    if (sanitizedTickers.length === 0) {
      return {
        success: true,
        message: 'No active stock ideas to refresh.',
        tickers: [],
      };
    }

    const token = process.env.GH_DISPATCH_TOKEN;

    if (!token) {
      return {
        success: false,
        error:
          'GH_DISPATCH_TOKEN is not configured on the server. Set it in the Vercel project settings (Production).',
      };
    }

    const repo =
      process.env.GITHUB_REPOSITORY ||
      `${process.env.GITHUB_REPO_OWNER || 'vishalrana'}/${
        process.env.GITHUB_REPO_NAME || 'stock-recommendation-engine'
      }`;
    const branch = process.env.GITHUB_BRANCH || 'main';

    // Local 15-second debounce optimization
    const now = Date.now();
    if (now - lastLocalDispatchTimestamp < 15000) {
      return {
        success: false,
        error: 'A refresh was dispatched moments ago. Please wait for it to complete.',
      };
    }

    // Authoritative protection: query GitHub Actions for any existing queued or in_progress run (FAIL CLOSED)
    let activeRunsData: { workflow_runs?: WorkflowRun[] } | null = null;
    try {
      const activeRunsUrl = `https://api.github.com/repos/${repo}/actions/workflows/refresh_current_ideas.yml/runs?event=workflow_dispatch&per_page=5`;
      const activeRes = await fetch(activeRunsUrl, {
        headers: {
          Accept: 'application/vnd.github+json',
          Authorization: `Bearer ${token}`,
          'X-GitHub-Api-Version': '2022-11-28',
        },
        cache: 'no-store',
      });
      if (activeRes.status !== 200) {
        return {
          success: false,
          error: `Unable to verify whether a refresh is already running: GitHub answered HTTP ${activeRes.status}${
            activeRes.status === 401 || activeRes.status === 403 ? ' (check GH_DISPATCH_TOKEN)' : ''
          }.`,
        };
      }
      activeRunsData = await activeRes.json();
    } catch {
      return {
        success: false,
        error: 'Unable to verify whether a refresh is already running. Please try again.',
      };
    }

    const runs = (activeRunsData?.workflow_runs || []) as WorkflowRun[];
    const existingRun = runs.find((r) => {
      const isMatchingBranch = !r.head_branch || r.head_branch === branch;
      const isActive = r.status === 'queued' || r.status === 'in_progress';
      return isMatchingBranch && isActive;
    });
    if (existingRun) {
      return {
        success: false,
        runId: existingRun.id,
        error: `A refresh workflow run (#${existingRun.id}) is already ${existingRun.status}. Please wait for it to complete.`,
      };
    }

    lastLocalDispatchTimestamp = Date.now();

    // Record timestamp threshold before dispatch (allowing 3s margin for runner clock skew)
    const dispatchedAt = Date.now() - 3000;

    const dispatchUrl = `https://api.github.com/repos/${repo}/actions/workflows/refresh_current_ideas.yml/dispatches`;

    const dispatchRes = await fetch(dispatchUrl, {
      method: 'POST',
      headers: {
        Accept: 'application/vnd.github+json',
        Authorization: `Bearer ${token}`,
        'X-GitHub-Api-Version': '2022-11-28',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        ref: branch,
        inputs: {
          tickers: sanitizedTickers.join(','),
        },
      }),
      cache: 'no-store',
    });

    if (dispatchRes.status !== 204) {
      const errText = await dispatchRes.text();
      throw new Error(
        `Failed to trigger GitHub workflow (${dispatchRes.status}): ${errText || dispatchRes.statusText}`
      );
    }

    // Attempt to locate newly created run matching our dispatch timestamp
    let runId: number | undefined;
    try {
      await new Promise((resolve) => setTimeout(resolve, 2000));
      const runsUrl = `https://api.github.com/repos/${repo}/actions/workflows/refresh_current_ideas.yml/runs?event=workflow_dispatch&per_page=5`;
      const runsRes = await fetch(runsUrl, {
        headers: {
          Accept: 'application/vnd.github+json',
          Authorization: `Bearer ${token}`,
          'X-GitHub-Api-Version': '2022-11-28',
        },
        cache: 'no-store',
      });
      if (runsRes.status === 200) {
        const runsData = await runsRes.json();
        const runs = (runsData?.workflow_runs || []) as WorkflowRun[];
        // STRICT CORRELATION: Run MUST have been created at or after dispatchedAt
        const matchingRun = runs.find((r) => {
          const runCreatedAt = new Date(r.created_at).getTime();
          return runCreatedAt >= dispatchedAt && (!r.head_branch || r.head_branch === branch);
        });
        if (matchingRun) {
          runId = matchingRun.id;
        }
      }
    } catch {
      // Non-fatal: status polling will search using dispatchedAt filter
    }

    return {
      success: true,
      runId,
      dispatchedAt,
      tickers: sanitizedTickers,
      message: `Workflow dispatched for ${sanitizedTickers.join(', ')}`,
    };
  } catch (error: unknown) {
    console.error('Failed to trigger refresh workflow:', error);
    return {
      success: false,
      error: errorMessage(error, 'Failed to trigger refresh workflow'),
    };
  }
}

/**
 * Checks the status of the GitHub Actions workflow run with strict timestamp correlation.
 */
export async function checkRefreshCurrentIdeasStatusAction(
  runId?: number,
  dispatchedAt?: number
): Promise<WorkflowRunStatusResult> {
  try {
    const token = process.env.GH_DISPATCH_TOKEN;

    if (!token) {
      return { status: 'unknown', conclusion: null, error: 'GH_DISPATCH_TOKEN is not configured on the server' };
    }

    const repo =
      process.env.GITHUB_REPOSITORY ||
      `${process.env.GITHUB_REPO_OWNER || 'vishalrana'}/${
        process.env.GITHUB_REPO_NAME || 'stock-recommendation-engine'
      }`;
    const branch = process.env.GITHUB_BRANCH || 'main';

    let targetRun: WorkflowRun | null = null;

    if (runId) {
      const runUrl = `https://api.github.com/repos/${repo}/actions/runs/${runId}`;
      const res = await fetch(runUrl, {
        headers: {
          Accept: 'application/vnd.github+json',
          Authorization: `Bearer ${token}`,
          'X-GitHub-Api-Version': '2022-11-28',
        },
        cache: 'no-store',
      });
      if (res.status === 401 || res.status === 403) {
        return { status: 'unknown', conclusion: null, error: `GitHub refused the run lookup (HTTP ${res.status}): check GH_DISPATCH_TOKEN` };
      }
      if (res.status === 200) {
        const candidate = await res.json();
        // Strict correlation check: candidate run MUST be created at or after dispatchedAt
        if (!dispatchedAt || new Date(candidate.created_at).getTime() >= dispatchedAt) {
          targetRun = candidate;
        }
      }
    }

    // Fallback: query recent runs and find the run created at or after dispatchedAt
    if (!targetRun) {
      const runsUrl = `https://api.github.com/repos/${repo}/actions/workflows/refresh_current_ideas.yml/runs?event=workflow_dispatch&per_page=5`;
      const res = await fetch(runsUrl, {
        headers: {
          Accept: 'application/vnd.github+json',
          Authorization: `Bearer ${token}`,
          'X-GitHub-Api-Version': '2022-11-28',
        },
        cache: 'no-store',
      });
      if (res.status !== 200) {
        return { status: 'unknown', conclusion: null, error: `GitHub run lookup failed (HTTP ${res.status})${
          res.status === 401 || res.status === 403 ? ': check GH_DISPATCH_TOKEN' : ''}` };
      }
      const data = await res.json();
      const runs = (data?.workflow_runs || []) as WorkflowRun[];
      targetRun = runs.find((r) => {
        const runCreatedAt = new Date(r.created_at).getTime();
        const matchTime = !dispatchedAt || runCreatedAt >= dispatchedAt;
        const matchBranch = !r.head_branch || r.head_branch === branch;
        return matchTime && matchBranch;
      }) ?? null;
    }

    // If no run created after dispatchedAt is found yet, GitHub Actions is still queueing
    // NEVER mistake an older historical run for the new run
    if (!targetRun) {
      return { status: 'queued', conclusion: null };
    }

    const status = targetRun.status as 'queued' | 'in_progress' | 'completed';
    const conclusion = targetRun.conclusion as 'success' | 'failure' | 'cancelled' | 'timed_out' | null;

    return {
      status: status || 'in_progress',
      conclusion,
      runId: targetRun.id,
      runUrl: targetRun.html_url,
    };
  } catch (error: unknown) {
    console.error('Error checking workflow status:', error);
    return { status: 'unknown', conclusion: null, error: errorMessage(error, 'unknown error') };
  }
}

/**
 * Finalizes current ideas refresh by revalidating Server Components.
 */
export async function completeRefreshCurrentIdeasAction(): Promise<{ success: boolean }> {
  try {
    revalidatePath('/');
    return { success: true };
  } catch {
    return { success: false };
  }
}

