'use client';

import { useEffect, useState } from 'react';
import { createApiClient } from '@/lib/api-client';
import { readRuntimeRuns } from './run-evidence';
import type { RuntimeRunEvidence } from './runtimeTelemetry';

const client = createApiClient({ idempotencyPrefix: 'runtime_run_evidence' });

export function useRuntimeRunEvidence({ runId, site, windowHours, refreshSignal, since }: {
  runId: string; site: string; windowHours: number; refreshSignal: number; since: string;
}) {
  const params = new URLSearchParams({ run_id: runId, site_id: site, recent_minutes: String(windowHours * 60), limit: '1' });
  if (since) params.set('since', since);
  const query = params.toString();
  const [attempt, setAttempt] = useState(0);
  const key = JSON.stringify([query, refreshSignal, attempt]);
  const [snapshot, setSnapshot] = useState<{ key: string; run: RuntimeRunEvidence | null; invalid?: boolean; failed?: boolean } | null>(null);

  useEffect(() => {
    if (!site || !runId) return;
    const controller = new AbortController();
    void (async () => {
      try {
        const response = await client.request<unknown>(`/api/admin/runtime-telemetry/runs?${query}`, { signal: controller.signal });
        if (controller.signal.aborted) return;
        const parsed = readRuntimeRuns(response.data, { site, capability: '', runId });
        const invalid = parsed.issues.length > 0 || parsed.sampled || parsed.truncated;
        setSnapshot({ key, run: invalid ? null : parsed.items[0] ?? null, invalid });
      } catch {
        if (!controller.signal.aborted) setSnapshot({ key, run: null, failed: true });
      }
    })();
    return () => controller.abort();
  }, [key, query, runId, site]);

  const current = snapshot?.key === key ? snapshot : null;
  return { ...current, loading: Boolean(site && runId && !current), retry: () => setAttempt(value => value + 1) };
}
