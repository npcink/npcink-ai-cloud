import { formatNumber } from '@/lib/utils';
import { statusTone } from '@/features/admin/observability/runtimeTelemetry';

export type TranslationFn = (key: string, params?: Record<string, string>, fallback?: string) => string;

export function scopeLabel(capabilities: string[], t: TranslationFn): string {
  return capabilities.map((capability) => {
    const labels: Record<string, string> = {
      text: 'admin.troubleshooting.scope_text',
      search: 'admin.economics.family_search',
      knowledge: 'admin.troubleshooting.scope_knowledge',
      image: 'admin.troubleshooting.scope_image',
      vision: 'admin.troubleshooting.scope_vision',
      audio: 'admin.troubleshooting.scope_audio',
    };
    return labels[capability] ? t(labels[capability], {}, capability) : capability;
  }).join(', ') || t('admin.troubleshooting.runtime_scope', {}, 'Cloud runtime');
}

const issues = new Map<string, { title: string; impact: string; unit: 'calls' | 'runs' }>([
  ['hosted_model.unmetered_runs', { title: 'admin.troubleshooting.issue_meter_gap', impact: 'admin.troubleshooting.issue_meter_gap_desc', unit: 'runs' }],
  ['hosted_model.provider_errors', { title: 'admin.troubleshooting.issue_provider_errors', impact: 'admin.troubleshooting.issue_provider_errors_impact', unit: 'calls' }],
  ['hosted_model.failed_runs', { title: 'admin.troubleshooting.issue_runtime_failed', impact: 'admin.troubleshooting.issue_runtime_failed_impact', unit: 'runs' }],
  ['hosted_model.provider_call_gap', { title: 'admin.troubleshooting.issue_provider_gap', impact: 'admin.troubleshooting.issue_provider_gap_impact', unit: 'runs' }],
]);

export function issueTitle(issue: { code: string; title: string }, t: TranslationFn): string {
  const known = issues.get(issue.code);
  return known ? t(known.title) : issue.title || t('admin.troubleshooting.issue_other');
}

export function severityLabel(severity: string, t: TranslationFn): string {
  return statusTone(severity) === 'error'
    ? t('admin.troubleshooting.severity_error', {}, 'Error')
    : statusTone(severity) === 'warning'
      ? t('admin.troubleshooting.severity_warning', {}, 'Warning')
      : severity === 'notice' || severity === 'info' ? t('admin.troubleshooting.severity_notice') : t('common.unknown');
}

export function issueImpact(code: string, t: TranslationFn): string {
  return t(issues.get(code)?.impact ?? 'admin.troubleshooting.impact_unknown');
}

export function issueUnit(code: string) {
  return issues.get(code)?.unit ?? 'unknown';
}

export function issueCount(issue: { code: string; count: number }, t: TranslationFn): string {
  const keys = { calls: 'admin.troubleshooting.count_calls', runs: 'admin.troubleshooting.count_runs', unknown: 'admin.troubleshooting.count_unknown' };
  return t(keys[issueUnit(issue.code)], { count: formatNumber(issue.count) });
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
