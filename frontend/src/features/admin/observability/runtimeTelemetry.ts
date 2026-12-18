import type { SiteDisplay } from '@/lib/identity-display';
import { readRuntimeTelemetry } from './telemetry-evidence';

export type RuntimeTelemetrySummary = ReturnType<typeof normalizeRuntimeTelemetry>;

export type RuntimeRunEvidence = {
  run_id: string;
  site_id: string;
  ability_name: string;
  ability_family: string;
  profile_id: string;
  status: string;
  error_code: string | null;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  selected_provider_id?: string | null;
  selected_model_id?: string | null;
  provider_call_count: number;
  provider_evidence_state?: string;
  has_meter_event: boolean;
};

export function statusTone(status: string): 'success' | 'warning' | 'error' | 'pending' {
  const normalized = status.trim().toLowerCase();
  if (['ok', 'healthy', 'success', 'succeeded', 'ready'].includes(normalized)) return 'success';
  if (['error', 'critical', 'failed'].includes(normalized)) return 'error';
  if (['warning', 'degraded'].includes(normalized)) return 'warning';
  return 'pending';
}

function alertSortRank(severity: string): number {
  const tone = statusTone(severity);
  if (tone === 'error') return 3;
  if (tone === 'warning') return 2;
  if (tone === 'success') return 1;
  return 0;
}

export function normalizeRuntimeTelemetry(value: unknown, requestKey?: string) {
  const raw = readRuntimeTelemetry(value, requestKey), totals = raw.totals;
  const lastSeen = (code: string) => {
    const value = raw.issue_last_seen_at?.[code];
    if (!value) return null;
    const time = Date.parse(value);
    return time >= Date.parse(raw.window.since) && time <= Date.parse(raw.window.until) ? value : null;
  };
  return {
    issues: raw.issues,
    siteDisplay: raw.site_display,
    generatedAt: raw.generated_at,
    window: raw.window,
    sampleLimited: raw.evidence_limits.runs_truncated || raw.evidence_limits.provider_calls_truncated || raw.evidence_limits.meter_events_truncated,
    totals: {
      runs: totals.runs,
      providerEvidencePendingRuns: totals.provider_evidence_pending_runs,
      providerEvidenceRequiredRuns: totals.provider_evidence_required_runs,
      aiEvidenceRequiredRuns: totals.ai_evidence_required_runs,
    },
    alertSummary: {
      status: raw.alert_summary.status,
      alerts: raw.alert_summary.alerts.map(({ code, severity, title, count, capabilities }) => ({
        code, severity, title, count, capabilities, lastSeenAt: lastSeen(code),
      })).sort((a, b) =>
        alertSortRank(b.severity) - alertSortRank(a.severity) || b.count - a.count || a.code.localeCompare(b.code)),
    },
  };
}
