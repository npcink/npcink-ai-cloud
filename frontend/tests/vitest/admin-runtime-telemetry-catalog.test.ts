import { translate } from '@/lib/i18n';
import serializers from '../fixtures/admin-diagnostic-serializers.json';
import { describe, expect, it } from 'vitest';
import {
  normalizeRuntimeTelemetry,
  statusTone,
} from '@/features/admin/observability/runtimeTelemetry';
import {
  issueCount,
  issueTitle,
  providerEvidenceLabel,
  scopeLabel,
  runStatusLabel,
  severityLabel,
} from '@/features/admin/observability/runtimeIssueCatalog';

const identityT = (key: string, params?: Record<string, string>, fallback?: string) => {
  let value = fallback ?? key;
  if (params) {
    for (const [name, param] of Object.entries(params)) {
      value = value.replaceAll(`{{${name}}}`, param);
    }
  }
  return value;
};

function alert(code: string, severity: string, count: number) {
  return { code, severity, title: '', summary: '', count, capabilities: [], suggested_action: '', href: '', daily_counts: [] };
}

describe('normalizeRuntimeTelemetry alert ordering', () => {
  it('ranks severity first, then count, then code for stability', () => {
    const summary = normalizeRuntimeTelemetry({
      ...serializers.telemetry,
      alert_summary: {
        ...serializers.telemetry.alert_summary, status: 'warning', alert_count: 4,
        alerts: [
          alert('hosted_model.provider_errors', 'warning', 4),
          alert('hosted_model.failed_runs', 'warning', 9),
          alert('hosted_model.unmetered_runs', 'error', 1),
          alert('hosted_model.provider_call_gap', 'warning', 9),
        ],
      },
    });
    expect(summary.alertSummary.alerts.map((item) => item.code)).toEqual([
      'hosted_model.unmetered_runs',
      'hosted_model.failed_runs',
      'hosted_model.provider_call_gap',
      'hosted_model.provider_errors',
    ]);
  });

  it('rejects missing evidence and accepts an actual empty serializer', () => {
    expect(() => normalizeRuntimeTelemetry({})).toThrow();
    const summary = normalizeRuntimeTelemetry(serializers.telemetryEmpty);
    expect(summary.alertSummary.alerts).toEqual([]);
    expect(summary.alertSummary.status).toBe('inactive');
    expect(summary.totals.runs).toBe(0);
  });

  it('accepts omitted optional gaps without projecting unused detail and discloses capped evidence', () => {
    const value = structuredClone(serializers.telemetry);
    delete (value.capability_groups[0] as { provider_call_gap_runs?: number }).provider_call_gap_runs;
    const summary = normalizeRuntimeTelemetry(value);
    expect(summary.issues).toEqual([]);
    for (const field of ['capabilityGroups', 'usageTimeline', 'providerFailures', 'governanceGaps']) {
      expect(summary).not.toHaveProperty(field);
    }
    value.evidence_limits.provider_calls_truncated = true;
    expect(normalizeRuntimeTelemetry(value).sampleLimited).toBe(true);
    expect(normalizeRuntimeTelemetry(serializers.telemetryEmpty).totals.providerEvidenceRequiredRuns).toBe(0);
  });

});

describe('runtime issue catalog copy mappings', () => {
  const en = (key: string) => translate('en', key);
  const zh = (key: string) => translate('zh-CN', key);
  it('maps known codes to localized titles and falls back to the server title', () => {
    expect(issueTitle({ code: 'hosted_model.unmetered_runs', title: '' }, en)).toBe('Usage records missing');
    expect(issueTitle({ code: 'hosted_model.unmetered_runs', title: '' }, zh)).toBe('计量记录缺失');
    expect(issueTitle({ code: 'future.code', title: 'Server title' }, identityT)).toBe('Server title');
    expect(issueTitle({ code: 'future.code', title: '' }, identityT)).toBe('admin.troubleshooting.issue_other');
  });

  it('distinguishes call counts from run counts and run statuses', () => {
    // These catalog calls intentionally omit an inline fallback, so the
    // identity stub surfaces the dictionary key they resolve through.
    expect(issueCount({ code: 'hosted_model.provider_errors', count: 3 }, identityT)).toBe('admin.troubleshooting.count_calls');
    expect(issueCount({ code: 'hosted_model.failed_runs', count: 2 }, identityT)).toBe('admin.troubleshooting.count_runs');
    expect(runStatusLabel('SUCCEEDED', identityT)).toBe('admin.troubleshooting.run_succeeded');
    expect(runStatusLabel('FAILED', identityT)).toBe('admin.troubleshooting.run_failed');
    expect(runStatusLabel('RUNNING', identityT)).toBe('RUNNING');
  });

  it('keeps severity labels textual', () => {
    expect(severityLabel('critical', identityT)).toBe('Error');
    expect(severityLabel('warning', identityT)).toBe('Warning');
    expect(severityLabel('info', en)).toBe('Notice');
    expect(severityLabel('notice', zh)).toBe('提示');
    expect(severityLabel('future', zh)).toBe('未知');
    expect(statusTone('Succeeded')).toBe('success');
  });
});


describe('runtime scope and provider evidence remain independent of run outcomes', () => {
  const zh = (key: string) => translate('zh-CN', key);
  it('labels scope without treating missing scope as a specific capability', () => {
    expect(scopeLabel(['text', 'custom'], identityT)).toBe('text, custom');
    expect(scopeLabel([], identityT)).toBe('Cloud runtime');
  });

  it('distinguishes missing, pending and unverified evidence from successful completion', () => {
    expect(runStatusLabel('succeeded', zh)).toBe(zh('admin.troubleshooting.run_succeeded'));
    for (const [state, key] of [
      ['recorded', 'recorded'], ['pending', 'pending'], ['missing', 'missing'],
      ['not_required', 'not_required'], ['failed_without_call', 'failed_without_call'],
      ['canceled_without_call', 'canceled_without_call'], ['unknown', 'unverified'],
      [undefined, 'unverified'],
    ] as const) {
      expect(providerEvidenceLabel(state, zh)).toBe(zh(`admin.troubleshooting.evidence_${key}`));
    }
  });
});
