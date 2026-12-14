'use client';

import Link from 'next/link';
import { usePathname, useSearchParams } from 'next/navigation';
import { useEffect, useState } from 'react';
import { AdminRefreshButton } from '@/components/admin/AdminIcon';
import { AdminObservationWindow } from '@/components/admin/AdminObservationWindow';
import { BackofficeFilterPill } from '@/components/backoffice/BackofficeFilterPill';
import { BackofficePageHeader, BackofficePageStack } from '@/components/backoffice/BackofficeScaffold';
import { ExactRuntimeRun } from '@/features/admin/observability/ExactRuntimeRun';
import { RuntimeAnomalyTable } from '@/features/admin/observability/RuntimeAnomalyTable';
import { scopeLabel } from '@/features/admin/observability/runtimeIssueCatalog';
import { normalizeRuntimeTelemetry, type RuntimeTelemetrySummary } from '@/features/admin/observability/runtimeTelemetry';
import { normalizeObservationWindow } from '@/features/admin/observability/window';
import { useLocale } from '@/contexts/LocaleContext';
import { createApiClient } from '@/lib/api-client';
import { siteIdentity } from '@/lib/identity-display';
import { formatDate } from '@/lib/utils';

const client = createApiClient({ idempotencyPrefix: 'runtime_telemetry' });

export default function AdminTroubleshootingPage() {
  const { t } = useLocale();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const windowHours = normalizeObservationWindow(searchParams.get('window'), 336);
  const site = searchParams.get('site') || '';
  const capability = searchParams.get('function') || '';
  const since = searchParams.get('since') || '';
  const focus = searchParams.get('focus') || '';
  const runId = searchParams.get('run_id') || '';
  const comparison = searchParams.get('evidence') === 'context' && focus === 'hosted_model.provider_call_gap';
  const [refreshSignal, setRefreshSignal] = useState(0);
  const [snapshot, setSnapshot] = useState<{ scope: string; data: RuntimeTelemetrySummary } | null>(null);
  const [completed, setCompleted] = useState<{ key: string; failed: boolean } | null>(null);
  const query = new URLSearchParams({ recent_minutes: String(windowHours * 60), limit: '25' });
  if (site) query.set('site_id', site);
  if (capability) query.set('capability', capability);
  if (since) query.set('since', since);
  const scope = query.toString();
  const requestKey = JSON.stringify([scope, refreshSignal]);
  // Retain a previous snapshot only for the identical scope; never render it under different filters.
  const data = snapshot?.scope === scope ? snapshot.data : null;
  const loading = completed?.key !== requestKey;
  const failed = !loading && completed.failed;

  useEffect(() => {
    const controller = new AbortController();
    void (async () => {
      try {
        const response = await client.request<unknown>(`/api/admin/runtime-telemetry?${scope}`, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setSnapshot({ scope, data: normalizeRuntimeTelemetry(response.data, scope) });
        setCompleted({ key: requestKey, failed: false });
      } catch {
        if (!controller.signal.aborted) setCompleted({ key: requestKey, failed: true });
      }
    })();
    return () => controller.abort();
  }, [scope, requestKey]);

  const clearParam = (key: 'site' | 'function' | 'focus' | 'run_id') => {
    const next = new URLSearchParams(searchParams.toString());
    next.delete(key);
    // Do not reinterpret a site-bound exact-run link as a lookup in another site.
    if (key === 'site') next.delete('run_id');
    if (key === 'focus') next.delete('evidence');
    window.history.replaceState(null, '', next.size ? `${pathname}?${next}` : pathname);
  };
  const usageParams = new URLSearchParams({ window: String(windowHours), from: 'troubleshooting' });
  if (since) usageParams.set('since', since);
  if (site) { usageParams.set('group', 'sites'); usageParams.set('site', site); }
  if (capability) { if (!site) usageParams.set('group', 'functions'); usageParams.set('function', capability); }

  return (
    <BackofficePageStack spacing="compact">
      <BackofficePageHeader
        density="compact"
        title={t('admin.troubleshooting.title')}
        freshness={data?.generatedAt ? t('admin.troubleshooting.runtime_updated_at', { time: formatDate(data.generatedAt) }) : undefined}
        scope={<div className="flex flex-wrap items-center gap-2 text-xs text-slate-500" data-ui="runtime-diagnostic-scope-filters">
          {site ? <BackofficeFilterPill active tone="info" aria-label={t('admin.troubleshooting.clear_site_filter')} onClick={() => clearParam('site')}>
            {t('admin.troubleshooting.site_filter')}: {siteIdentity(data?.siteDisplay[site]?.name, data?.siteDisplay[site]?.url, site, t('admin.readability.unnamed_site'))}<span aria-hidden="true"> ×</span>
          </BackofficeFilterPill> : <span>{t('admin.troubleshooting.scope_all_sites')}</span>}
          {capability ? <BackofficeFilterPill active tone="info" aria-label={t('admin.troubleshooting.clear_function_filter')} onClick={() => clearParam('function')}>
            {t('admin.troubleshooting.function_filter')}: {scopeLabel([capability], t)}<span aria-hidden="true"> ×</span>
          </BackofficeFilterPill> : <span>{t('admin.troubleshooting.scope_all_functions')}</span>}
        </div>}
        toolbarControls={<AdminObservationWindow defaultHours={336} />}
        secondaryAction={<div className="flex items-center gap-3">
          <Link className="text-xs font-medium text-blue-700 hover:underline dark:text-blue-300" href={`/admin/usage-statistics?${usageParams}`}>{t('admin.troubleshooting.back_to_usage')}</Link>
          <AdminRefreshButton label={t('admin.troubleshooting.refresh')} loadingLabel={t('admin.troubleshooting.refreshing')} loading={loading} disabled={loading} onClick={() => setRefreshSignal(current => current + 1)} />
        </div>}
      />
      {runId ? <ExactRuntimeRun key={JSON.stringify([runId, site, windowHours, since])} runId={runId} site={site} windowHours={windowHours} since={since} refreshSignal={refreshSignal} onClear={() => clearParam('run_id')} /> : null}
      <RuntimeAnomalyTable key={scope} data={data} failed={failed} focus={focus} comparison={comparison} onClearFocus={() => clearParam('focus')}
        windowHours={windowHours} site={site} capability={capability} since={since} />
    </BackofficePageStack>
  );
}
