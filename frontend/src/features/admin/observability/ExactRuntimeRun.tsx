'use client';

import { useLocale } from '@/contexts/LocaleContext';
import { BackofficeIdentifier } from '@/components/backoffice/BackofficeIdentifier';
import { BackofficeStatusBadge } from '@/components/backoffice/BackofficeStatusBadge';
import { DiagnosticAiCopy } from './DiagnosticAiCopy';
import { useRuntimeRunEvidence } from './useRuntimeRunEvidence';
import { providerEvidenceLabel, runStatusLabel } from './runtimeIssueCatalog';
import { statusTone } from './runtimeTelemetry';
import { formatDate } from '@/lib/utils';

export function ExactRuntimeRun({ runId, site, windowHours, since, refreshSignal, onClear }: {
  runId: string; site: string; windowHours: number; since: string; refreshSignal: number; onClear: () => void;
}) {
  const { t } = useLocale();
  const evidence = useRuntimeRunEvidence({ runId, site, windowHours, since, refreshSignal });
  const run = evidence.run;
  return <section data-ui="runtime-exact-run" className="space-y-1 border-b border-slate-200 pb-2 dark:border-slate-800">
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
      <h2 className="font-semibold">{t('admin.troubleshooting.exact_run_title')}</h2>
      <BackofficeIdentifier value={runId} />
      {run ? <>
        <BackofficeStatusBadge label={runStatusLabel(run.status, t)} status={statusTone(run.status)} />
        <span className="break-all">{run.ability_name}</span>
        {run.started_at ? <span>{formatDate(run.started_at)}</span> : null}
        <span className="text-slate-500">{providerEvidenceLabel(run.provider_evidence_state, t)}</span>
        <DiagnosticAiCopy exact query={{ run_id: run.run_id, site_id: run.site_id, started_at: run.started_at || undefined,
          recent_minutes: windowHours * 60, since: since || undefined }} />
      </> : null}
      <button type="button" className="text-blue-700 hover:underline dark:text-blue-300" onClick={onClear}>{t('admin.troubleshooting.exact_run_clear')}</button>
    </div>
    {!site ? <p role="status" className="text-xs">{t('admin.troubleshooting.exact_run_requires_site')}</p>
      : evidence.loading ? <p role="status" className="text-xs">{t('common.loading')}</p>
      : evidence.invalid || evidence.failed ? <div role="alert" data-ui={evidence.invalid ? 'runtime-exact-evidence-issues' : 'runtime-exact-source-error'} className="flex flex-wrap items-center gap-2 text-xs text-amber-700 dark:text-amber-300">
        <span>{t(evidence.invalid ? 'admin.evidence.invalid_scope' : 'admin.troubleshooting.exact_run_error')}</span>
        <button type="button" onClick={evidence.retry} className="text-blue-700 hover:underline dark:text-blue-300">{t('common.retry')}</button>
      </div> : !run ? <p role="status" className="text-xs">{t('admin.troubleshooting.exact_run_absent')}</p> : null}
  </section>;
}
