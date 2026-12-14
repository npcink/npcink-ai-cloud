import { formatNumber } from '@/lib/utils';
import { statusTone } from '@/features/admin/observability/runtimeTelemetry';

export type TranslationFn = (key: string, params?: Record<string, string>, fallback?: string) => string;

export function scopeLabel(capabilities: string[], t: TranslationFn): string {
  return capabilities.map((capability) => {
    const labels: Record<string, string> = {
      text: 'admin.troubleshooting.scope_text',
      knowledge: 'admin.troubleshooting.scope_knowledge',
      image: 'admin.troubleshooting.scope_image',
      vision: 'admin.troubleshooting.scope_vision',
      audio: 'admin.troubleshooting.scope_audio',
    };
    return labels[capability] ? t(labels[capability], {}, capability) : capability;
  }).join(', ') || t('admin.troubleshooting.runtime_scope', {}, 'Cloud runtime');
}

export function issueTitle(issue: { code: string; title: string }, t: TranslationFn): string {
  const knownTitles: Record<string, [string, string]> = {
    'hosted_model.unmetered_runs': ['admin.troubleshooting.issue_meter_gap', 'Usage records missing'],
    'hosted_model.provider_errors': ['admin.troubleshooting.issue_provider_errors', 'Provider call errors'],
    'hosted_model.failed_runs': ['admin.troubleshooting.issue_runtime_failed', 'Runtime runs failed'],
    'hosted_model.provider_call_gap': ['admin.troubleshooting.issue_provider_gap', 'Provider call coverage gap'],
  };
  const known = knownTitles[issue.code];
  return known ? t(known[0], {}, known[1]) : issue.title || t('admin.troubleshooting.issue_other');
}

export function severityLabel(severity: string, t: TranslationFn): string {
  return statusTone(severity) === 'error'
    ? t('admin.troubleshooting.severity_error', {}, 'Error')
    : statusTone(severity) === 'warning'
      ? t('admin.troubleshooting.severity_warning', {}, 'Warning')
      : t('admin.troubleshooting.severity_notice', {}, 'Notice');
}

export function issueCount(issue: { code: string; count: number }, t: TranslationFn): string {
  return t(issue.code === 'hosted_model.provider_errors'
    ? 'admin.troubleshooting.count_calls'
    : 'admin.troubleshooting.count_runs', { count: formatNumber(issue.count) });
}

export function runStatusLabel(status: string, t: TranslationFn): string {
  if (status.toLowerCase() === 'succeeded') return t('admin.troubleshooting.run_succeeded');
  if (status.toLowerCase() === 'failed') return t('admin.troubleshooting.run_failed');
  return status;
}

export function providerEvidenceLabel(state: string | undefined, t: TranslationFn): string {
  const labels: Record<string, string> = {
    recorded: 'admin.troubleshooting.evidence_recorded',
    pending: 'admin.troubleshooting.evidence_pending',
    failed_without_call: 'admin.troubleshooting.evidence_failed_without_call',
    canceled_without_call: 'admin.troubleshooting.evidence_canceled_without_call',
    missing: 'admin.troubleshooting.evidence_missing',
    not_required: 'admin.troubleshooting.evidence_not_required',
  };
  return t(labels[state || ''] || 'admin.troubleshooting.evidence_unverified');
}
