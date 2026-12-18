'use client';

import { AdminDataTableFrame } from '@/components/admin/AdminDataTableFrame';
import { BackofficeStatusBadge } from '@/components/backoffice/BackofficeStatusBadge';
import { useLocale } from '@/contexts/LocaleContext';
import { formatDate } from '@/lib/utils';
import { DiagnosticAiCopy } from './DiagnosticAiCopy';
import { issueCount, issueImpact, issueTitle, issueUnit, scopeLabel, severityLabel } from './runtimeIssueCatalog';
import { statusTone, type RuntimeTelemetrySummary } from './runtimeTelemetry';

const heading = 'px-3 py-2 text-left text-xs font-medium text-slate-500 dark:text-slate-400';
const cell = 'px-3 py-2 align-middle';

export function RuntimeAnomalyTable({ data, failed, focus, comparison, onClearFocus, windowHours, site, capability, since }: {
  data: RuntimeTelemetrySummary | null;
  failed: boolean;
  focus: string;
  comparison: boolean;
  onClearFocus: () => void;
  windowHours: number;
  site: string;
  capability: string;
  since: string;
}) {
  const { t } = useLocale();
  const issues = data?.alertSummary.alerts ?? [];
  const issue = focus ? issues.find(row => row.code === focus) : undefined;
  const unavailable = !data || failed || data.issues.length > 0 || data.totals.runs === 0 || data.sampleLimited;
  const tone = unavailable ? 'pending' : statusTone(data.alertSummary.status);
  const status = t(tone === 'error' ? 'admin.troubleshooting.status_critical' : tone === 'warning' ? 'admin.troubleshooting.status_warning' : 'admin.troubleshooting.status_unknown');
  const review = since && data ? t('admin.troubleshooting.review_since', { time: formatDate(data.window.since) }) : '';

  return <section className="min-w-0 space-y-2" data-ui="runtime-anomaly-workspace">
    {failed ? <p role="alert" data-ui="runtime-diagnostic-source-error" className="text-xs text-amber-700 dark:text-amber-300">
      {t(data ? 'admin.troubleshooting.compact_stale' : 'admin.troubleshooting.unavailable_error_summary')}
    </p> : null}
    {data?.issues.length ? <p role="alert" data-ui="runtime-diagnostic-evidence-issues" className="text-xs text-amber-700 dark:text-amber-300">{t('admin.troubleshooting.compact_telemetry_incomplete')}</p> : null}
    {data ? <div data-ui="runtime-diagnostic-conclusion" className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-600 dark:text-slate-400">
      {tone !== 'success' ? <BackofficeStatusBadge status={tone} label={status} /> : null}
      <span>{t('admin.troubleshooting.compact_run_total', { count: String(data.totals.runs) })}</span>
      {data.totals.runs === 0 && !failed ? <span>{t('admin.troubleshooting.no_requests')}</span> : null}
      {data.sampleLimited ? <span>{t('admin.troubleshooting.sample_limited')}</span> : null}
      {data.totals.providerEvidencePendingRuns ? <span>{t('admin.troubleshooting.pending_evidence_note', { count: String(data.totals.providerEvidencePendingRuns) })}</span> : null}
      {review ? <span>{review} · {t('admin.troubleshooting.compact_not_verified')}</span> : issues.length ? <span>{t('admin.troubleshooting.compact_history')}</span> : null}
    </div> : !failed ? <p role="status" className="text-xs text-slate-500">{t('admin.troubleshooting.loading')}</p> : null}
    {focus && data ? <div className="flex flex-wrap items-center gap-2 text-xs" data-ui={issue ? 'runtime-focus-selected' : 'runtime-focus-absent'}>
      <span>{issue ? t(comparison ? 'admin.troubleshooting.compact_context_scope' : 'admin.troubleshooting.focus_selected', { issue: issueTitle(issue, t) }) : t('admin.troubleshooting.focus_absent')}</span>
      <button type="button" className="text-blue-700 hover:underline dark:text-blue-300" onClick={onClearFocus}>{t('admin.troubleshooting.clear_issue_focus')}</button>
    </div> : null}
    {data ? <AdminDataTableFrame title={t('admin.troubleshooting.compact_tab_issues')} dataUi="runtime-anomaly-table" density="compact" placement="adjacent" headerVisibility="sr-only" bodyClassName="overflow-x-auto">
      <table className="w-full text-sm" aria-label={t('admin.troubleshooting.compact_tab_issues')}>
        <thead className="border-b border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-900/50"><tr>
          <th scope="col" className={heading}>{t('admin.troubleshooting.compact_col_issue')}</th>
          <th scope="col" className={heading}>{t('admin.troubleshooting.compact_col_scope')}</th>
          <th scope="col" className={heading}>{t('admin.troubleshooting.compact_col_count')}</th>
          <th scope="col" className={heading}>{t('admin.troubleshooting.compact_col_status')}</th>
          <th scope="col" className={heading}>{t('admin.troubleshooting.last_seen')}</th>
          <th scope="col" className={heading}><span className="sr-only">{t('admin.troubleshooting.compact_copy')}</span></th>
        </tr></thead>
        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
          {issues.map(row => <tr key={row.code} data-ui="runtime-anomaly-row" aria-current={row.code === focus || undefined}>
            <th scope="row" className={`${cell} text-left font-semibold`}>{issueTitle(row, t)}
              <span className="block text-xs font-normal text-slate-600 dark:text-slate-400">{issueImpact(row.code, t)}</span>
            </th>
            <td className={cell}>{scopeLabel(row.capabilities, t)}</td>
            <td className={`${cell} whitespace-nowrap tabular-nums`}>{issueCount(row, t)}</td>
            <td className={cell}><BackofficeStatusBadge label={severityLabel(row.severity, t)} status={statusTone(row.severity)} /></td>
            <td className={`${cell} whitespace-nowrap text-xs tabular-nums`}>{row.lastSeenAt
              ? <time dateTime={row.lastSeenAt}>{formatDate(row.lastSeenAt)}</time>
              : t('common.unknown')}</td>
            <td className={cell}><DiagnosticAiCopy query={{
              issue_code: row.code,
              observed_count: row.count,
              count_unit: issueUnit(row.code),
              last_seen_at: row.lastSeenAt,
              severity: row.severity,
              sample_limited: data.sampleLimited,
              pending_evidence_runs: data.totals.providerEvidencePendingRuns,
              site_id: site || undefined,
              capability: capability || undefined,
              evidence_scope: comparison && row.code === focus ? 'context' : undefined,
              recent_minutes: windowHours * 60,
              since: since || undefined,
              observed_from: data.window.since,
              snapshot_at: data.generatedAt,
              snapshot_state: failed ? 'stale' : unavailable ? 'incomplete' : undefined,
            }} /></td>
          </tr>)}
          {!issues.length ? <tr><td colSpan={6} className={`${cell} text-slate-500`}>{t(tone === 'success' ? 'admin.troubleshooting.compact_no_issue_rows' : 'admin.troubleshooting.compact_no_issue_assessment')}</td></tr> : null}
        </tbody>
      </table>
    </AdminDataTableFrame> : null}
  </section>;
}
