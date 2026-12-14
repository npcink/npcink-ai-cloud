'use client';

import { normalizeObservationWindow } from '@/features/admin/observability/window';
import React, { Suspense, useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { LoadingFallback } from '@/components/ui/LoadingFallback';
import { useLocale } from '@/contexts/LocaleContext';
import { cn, formatDate, formatNumber as formatInteger } from '@/lib/utils';
import {
  buildAdminOperatorWatchItems,
  operatorSeverityClasses,
  type OperatorWatchItemProjection,
} from '@/lib/admin-operator-signals';
import { createApiClient } from '@/lib/api-client';
import { resolveUiErrorMessage } from '@/lib/errors';
import {
  BackofficeDiagnosticNotice,
  BackofficeLayer,
  BackofficePageHeader,
  BackofficeSectionPanel,
} from '@/components/backoffice/BackofficeScaffold';
import { AdminWorkspacePage } from '@/components/admin/AdminWorkspace';
import { AdminRefreshButton } from '@/components/admin/AdminIcon';

const adminOverviewClient = createApiClient({ idempotencyPrefix: 'admin_overview' });

interface AdminOverview {
  generatedAt: string;
  runtimeTelemetry: {
    generatedAt: string;
    siteId: string;
    recentMinutes: number | null;
    summary: string;
    alerts: Array<{
      code: string;
      title: string;
      summary: string;
    }>;
  };
  operatorProjection: {
    status: 'error' | 'warning' | 'inactive' | 'ok';
    conclusionCode: string;
    readiness: {
      status: 'blocked' | 'unknown' | 'ready';
      checksFailed: number;
      failureScopes: string[];
    };
    primaryAction: {
      kind: 'readiness' | 'runtime_telemetry' | 'provider_budget' | 'coverage' | 'accounts';
      href: string;
    };
    watchItems: OperatorWatchItemProjection[];
  };
}

function overviewNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null;
}

function normalizeOverview(raw: any): AdminOverview {
  const runtimeTelemetry = raw?.runtime_telemetry ?? {};
  const rawOperatorProjection = raw?.operator_projection ?? {};
  const operatorProjection =
    rawOperatorProjection?.revision === 'admin-overview-operator-projection-v1'
      ? rawOperatorProjection
      : {};
  const operatorReadiness = operatorProjection?.readiness ?? {};
  const operatorPrimaryAction = operatorProjection?.primary_action ?? {};
  const operatorPrimaryActionKind: AdminOverview['operatorProjection']['primaryAction']['kind'] =
    operatorPrimaryAction.kind === 'readiness' ||
    operatorPrimaryAction.kind === 'runtime_telemetry' ||
    operatorPrimaryAction.kind === 'provider_budget' ||
    operatorPrimaryAction.kind === 'coverage' ||
    operatorPrimaryAction.kind === 'accounts'
      ? operatorPrimaryAction.kind
      : 'readiness';
  const operatorPrimaryActionFallbacks = {
    readiness: '/admin/troubleshooting',
    runtime_telemetry: '/admin/troubleshooting',
    provider_budget: '/admin/service-settings?tab=provider-budget',
    coverage: '/admin/coverage',
    accounts: '/admin/accounts',
  } as const;
  const operatorPrimaryActionCandidate = String(operatorPrimaryAction.href ?? '');
  const operatorPrimaryActionHref = operatorPrimaryActionCandidate.startsWith('/admin/')
    ? operatorPrimaryActionCandidate
    : operatorPrimaryActionFallbacks[operatorPrimaryActionKind];
  const runtimeTelemetryAlertSummary = runtimeTelemetry?.alert_summary ?? {};

  return {
    generatedAt: String(raw?.generated_at ?? ''),
    runtimeTelemetry: {
      generatedAt: typeof runtimeTelemetry.generated_at === 'string' ? runtimeTelemetry.generated_at : '',
      siteId: typeof runtimeTelemetry.filters?.site_id === 'string' ? runtimeTelemetry.filters.site_id.trim() : '',
      recentMinutes: overviewNumber(runtimeTelemetry.filters?.recent_minutes),
      summary: String(runtimeTelemetryAlertSummary.summary ?? ''),
      alerts: Array.isArray(runtimeTelemetryAlertSummary.alerts)
        ? runtimeTelemetryAlertSummary.alerts.map((item: any) => ({
            code: String(item?.code ?? ''),
            title: String(item?.title ?? ''),
            summary: String(item?.summary ?? ''),
          }))
        : [],
    },
    operatorProjection: {
      status:
        operatorProjection.status === 'error' ||
        operatorProjection.status === 'warning' ||
        operatorProjection.status === 'inactive' ||
        operatorProjection.status === 'ok'
          ? operatorProjection.status
          : 'warning',
      conclusionCode: String(operatorProjection.conclusion_code ?? 'operational_readiness_unknown'),
      readiness: {
        status:
          operatorReadiness.status === 'blocked' ||
          operatorReadiness.status === 'unknown' ||
          operatorReadiness.status === 'ready'
            ? operatorReadiness.status
            : 'unknown',
        checksFailed: Number(operatorReadiness.checks_failed ?? 0),
        failureScopes: Array.isArray(operatorReadiness.failure_scopes)
          ? operatorReadiness.failure_scopes.map(String)
          : [],
      },
      primaryAction: {
        kind: operatorPrimaryActionKind,
        href: operatorPrimaryActionHref,
      },
      watchItems: Array.isArray(operatorProjection.watch_items)
        ? operatorProjection.watch_items.map((item: any) => ({
            code: String(item?.code ?? ''),
            scope: String(item?.scope ?? ''),
            severity:
              item?.severity === 'action_needed' || item?.severity === 'warn' || item?.severity === 'watch'
                ? item.severity
                : 'watch',
            value:
              typeof item?.value === 'number' || typeof item?.value === 'string'
                ? item.value
                : null,
            detailCode: String(item?.detail_code ?? ''),
            detailArgs:
              item?.detail_args &&
              typeof item.detail_args === 'object' &&
              !Array.isArray(item.detail_args)
                ? item.detail_args
                : {},
          }))
        : [
            {
              code: 'operational_readiness_unknown',
              scope: 'runtime.operational_readiness',
              severity: 'warn',
              value: null,
              detailCode: 'operational_readiness_unknown',
              detailArgs: {},
            },
          ],
    },
  };
}

function buildAdminLookupHref(path: string, query: string): string {
  const trimmed = query.trim();
  if (!trimmed) {
    return path;
  }
  const params = new URLSearchParams({ q: trimmed });
  return `${path}?${params.toString()}`;
}

function overviewActionHref(scope: string, diagnosticHref?: string): string {
  if (scope === 'runtime.provider_budget') {
    return '/admin/service-settings?tab=provider-budget';
  }
  if (scope.startsWith('commercial.')) {
    return '/admin/coverage';
  }
  return diagnosticHref || '/admin/troubleshooting';
}

function overviewRuntimeAlertTitle(
  alert: AdminOverview['runtimeTelemetry']['alerts'][number] | undefined,
  t: (key: string, vars?: Record<string, string>, fallback?: string) => string
): string {
  if (!alert) return '';
  const known: Record<string, [string, string]> = {
    'hosted_model.provider_errors': ['admin.troubleshooting.issue_provider_errors', 'Provider call errors'],
    'hosted_model.failed_runs': ['admin.troubleshooting.issue_runtime_failed', 'Runtime runs failed'],
    'hosted_model.provider_call_gap': ['admin.troubleshooting.issue_provider_gap', 'Provider call coverage gap'],
  };
  const copy = known[alert.code];
  return copy ? t(copy[0], {}, copy[1]) : alert.title || alert.code;
}

function overviewRuntimeAlertSummary(
  alert: AdminOverview['runtimeTelemetry']['alerts'][number] | undefined,
  t: (key: string, vars?: Record<string, string>, fallback?: string) => string
): string {
  if (!alert) return '';
  const known: Record<string, [string, string]> = {
    'hosted_model.provider_errors': ['admin.troubleshooting.issue_provider_errors_desc', 'Provider calls are returning errors in the current telemetry window.'],
    'hosted_model.failed_runs': ['admin.troubleshooting.issue_runtime_failed_desc', 'Runtime runs are failing before or during provider execution.'],
    'hosted_model.provider_call_gap': ['admin.troubleshooting.issue_provider_gap_desc', 'Some runtime runs do not have matching provider-call telemetry.'],
  };
  const copy = known[alert.code];
  return copy ? t(copy[0], {}, copy[1]) : alert.summary;
}

function AdminOverviewContent() {
  const { t } = useLocale();
  const router = useRouter();
  const translationRef = useRef(t);
  useEffect(() => { translationRef.current = t; }, [t]);
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [supportQuery, setSupportQuery] = useState('');
  const requestControllerRef = useRef<AbortController | null>(null);
  const requestSequenceRef = useRef(0);

  const loadOverview = useCallback(async () => {
    requestControllerRef.current?.abort();
    const controller = new AbortController();
    requestControllerRef.current = controller;
    const sequence = ++requestSequenceRef.current;
    setIsLoading(true);
    setError(null);
    const timeout = globalThis.setTimeout(() => controller.abort(), 12000);

    try {
      const overviewResponse = await adminOverviewClient.request<unknown>('/api/admin/overview', {
        signal: controller.signal,
      });
      if (sequence === requestSequenceRef.current) {
        setOverview(normalizeOverview(overviewResponse.data));
      }
    } catch (err) {
      if (sequence === requestSequenceRef.current) {
        setError(resolveUiErrorMessage(err, translationRef.current('error.failed_load')));
      }
    } finally {
      globalThis.clearTimeout(timeout);
      if (sequence === requestSequenceRef.current) {
        requestControllerRef.current = null;
        setIsLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadOverview();
    return () => { requestSequenceRef.current += 1; requestControllerRef.current?.abort(); };
  }, [loadOverview]);

  if (isLoading && !overview) {
    return (
      <AdminWorkspacePage>
        <BackofficeLayer
          eyebrow={t('admin.operator_surface', {}, 'Operator surface')}
          title={t('admin.home_title', {}, 'Platform state comes first')}
          description={t('admin.home_loading_desc', {}, 'Loading the current platform conclusion and operator queues.')}
        />
        <LoadingFallback />
      </AdminWorkspacePage>
    );
  }

  if (error && !overview) {
    return (
      <AdminWorkspacePage>
        <BackofficeLayer
          eyebrow={t('admin.operator_surface', {}, 'Operator surface')}
          title={t('admin.home_title', {}, 'Platform state comes first')}
          description={t('admin.home_error_desc', {}, 'The platform overview could not be loaded. No operator action has been performed.')}
        />
        <BackofficeDiagnosticNotice message={error} retryLabel={t('common.retry')} onRetry={() => void loadOverview()} />
      </AdminWorkspacePage>
    );
  }

  if (!overview) {
    return null;
  }

  const readinessStatus = overview.operatorProjection.readiness.status;
  const readinessScopeLabels = overview.operatorProjection.readiness.failureScopes.map((scope) =>
    t(`admin.home_readiness_scope_${scope}`, {}, scope)
  );
  const readinessScopeText = readinessScopeLabels.join(', ') || t('common.unknown');
  const conclusionCode = overview.operatorProjection.conclusionCode;
  const operatorWatchItems = buildAdminOperatorWatchItems({
    items: overview.operatorProjection.watchItems,
    formatValue: formatInteger,
    localize: (item) => {
      switch (item.code) {
        case 'operational_readiness_blocked':
          return {
            title: t('admin.home_readiness_blocked', {}, 'Not operationally ready'),
            reason: conclusionCode === item.code ? '' : t(
              'admin.home_readiness_watch_reason',
              { scopes: readinessScopeText },
              `Formal readiness is blocked in: ${readinessScopeText}.`
            ),
          };
        case 'operational_readiness_unknown':
          return {
            title: t('admin.home_readiness_unknown', {}, 'Readiness unknown'),
            reason: conclusionCode === item.code ? '' : t(
              'admin.home_readiness_unknown_watch_reason',
              {},
              'The overview response did not include a current formal readiness result.'
            ),
          };
        case 'runtime_callback_failed':
          return {
            title: t('admin.watch_callback_title'),
            reason: t('admin.watch_callback_reason'),
          };
        case 'request_guard_events':
          return {
            title: t('admin.watch_guard_title'),
            reason: t('admin.watch_guard_reason'),
          };
        case 'commercial_subscription_expiring':
          return {
            title: t('admin.watch_expiry_title'),
            reason: t('admin.watch_expiry_reason'),
          };
        case 'commercial_subscription_attention':
          return {
            title: t('admin.watch_attention_title'),
            reason:
              String(item.detailArgs.reason ?? '') || t('admin.watch_attention_reason'),
          };
        case 'runtime_telemetry': {
          const alertCode = String(item.detailArgs.alert_code ?? '');
          const alert = alertCode
            ? overview.runtimeTelemetry.alerts.find((candidate) => candidate.code === alertCode)
            : overview.runtimeTelemetry.alerts[0];
          return {
            title:
              overviewRuntimeAlertTitle(alert, t) ||
              t('admin.watch_runtime_telemetry_title', {}, 'Runtime telemetry needs review'),
            reason:
              overviewRuntimeAlertSummary(alert, t) ||
              overview.runtimeTelemetry.summary ||
              t(
                'admin.watch_runtime_telemetry_reason',
                {},
                'Runtime telemetry coverage needs review before traffic expands.'
              ),
          };
        }
        case 'provider_budget_pressure':
          return {
            title: t('admin.watch_provider_budget_title', {}, 'Provider budget needs review'),
            reason: t(
              item.detailCode === 'provider_budget_exceeded'
                ? 'admin.watch_provider_budget_exceeded_reason'
                : 'admin.watch_provider_budget_warning_reason',
              {},
              item.detailCode === 'provider_budget_exceeded'
                ? 'A provider account spend limit has been reached; new dispatches are fail-closed.'
                : 'A provider account spend budget is near its warning threshold.'
            ),
          };
        default:
          return {
            title: item.code || t('common.unknown'),
            reason: item.detailCode || t('common.unknown'),
          };
      }
    },
  });

  const readinessLabel = readinessStatus === 'blocked'
    ? t('admin.home_readiness_blocked', {}, 'Not operationally ready')
    : readinessStatus === 'unknown'
      ? t('admin.home_readiness_unknown', {}, 'Readiness unknown')
      : t('admin.home_readiness_ready', {}, 'Operationally ready');
  const readinessClasses = readinessStatus === 'blocked'
    ? 'border-red-200 bg-red-50 text-red-700 dark:border-red-900/50 dark:bg-red-950/20 dark:text-red-200'
    : readinessStatus === 'unknown'
      ? 'border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900/50 dark:bg-amber-950/20 dark:text-amber-200'
      : 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900/50 dark:bg-emerald-950/20 dark:text-emerald-200';
  const platformConclusion = (() => {
    switch (conclusionCode) {
      case 'operational_readiness_blocked':
        return t(
          'admin.home_readiness_blocked_desc',
          {
            count: formatInteger(overview.operatorProjection.readiness.checksFailed),
            scopes: readinessScopeText,
          },
          `${formatInteger(overview.operatorProjection.readiness.checksFailed)} formal readiness checks failed across ${readinessScopeText}. Inspect the failing runtime evidence before continuing operations.`
        );
      case 'operational_readiness_unknown':
        return t(
          'admin.home_readiness_unknown_desc',
          {},
          'Formal operational readiness evidence is unavailable. Do not treat recent traffic as proof that the platform is ready.'
        );
      case 'runtime_error':
        return t(
          'admin.home_status_error',
          {},
          'Platform callbacks are failing and need operator intervention now.'
        );
      case 'warning':
        return t(
          'admin.home_status_warning',
          {},
          'Platform is serving traffic, but subscriptions or runtime signals need review before they widen.'
        );
      case 'inactive':
        return t(
          'admin.home_status_inactive',
          {},
          'No active sites are currently provisioned. Confirm whether this is intentional before further operator work.'
        );
      case 'ok':
        if (readinessStatus !== 'ready') return t('admin.home_readiness_unknown_desc');
        return t(
          'admin.home_status_ok',
          {},
          'Platform status is normal.'
        );
      default:
        return t('admin.home_triage_status_unknown');
    }
  })();
  const runtimeDiagnosticHref = (code: unknown) => {
    const telemetry = overview.runtimeTelemetry;
    const hours = telemetry.recentMinutes == null ? '' : String(telemetry.recentMinutes / 60);
    const params = new URLSearchParams({ window: String(normalizeObservationWindow(hours, 336)) });
    if (telemetry.siteId) params.set('site', telemetry.siteId);
    const generated = Date.parse(telemetry.generatedAt);
    const start = generated - (telemetry.recentMinutes ?? 0) * 60_000;
    // Preserve the source start when overview uses a shorter period than diagnostics.
    // The destination reads fresh evidence; it does not replay the overview snapshot.
    if (telemetry.recentMinutes && Number.isFinite(generated) && Number.isFinite(start) && Math.abs(start) <= 8.64e15) params.set('since', new Date(start).toISOString());
    if (typeof code === 'string' && code.trim()) params.set('focus', code.trim());
    return `/admin/troubleshooting?${params}`;
  };
  const actionItems = operatorWatchItems.map((item, index) => {
    const source = overview.operatorProjection.watchItems[index];
    return { ...item, href: overviewActionHref(item.scope, source?.code === 'runtime_telemetry' ? runtimeDiagnosticHref(source.detailArgs.alert_code) : undefined) };
  });
  const severityLabel = (severity: 'watch' | 'warn' | 'action-needed') =>
    severity === 'action-needed'
      ? t('admin.severity_action_needed', {}, 'Action needed')
      : severity === 'warn'
        ? t('admin.severity_warn', {}, 'Warn')
        : t('admin.severity_watch', {}, 'Watch');
  const primaryRuntimeItem = overview.operatorProjection.watchItems.find(item => item.code === 'runtime_telemetry');
  const primaryActionHref = overview.operatorProjection.primaryAction.kind === 'runtime_telemetry' && primaryRuntimeItem
    ? runtimeDiagnosticHref(primaryRuntimeItem.detailArgs.alert_code)
    : overview.operatorProjection.primaryAction.href;
  const primaryActionLabel =
    overview.operatorProjection.primaryAction.kind === 'readiness'
      ? t('admin.home_primary_action_readiness', {}, 'Inspect readiness failures')
    : overview.operatorProjection.primaryAction.kind === 'runtime_telemetry'
      ? t('admin.home_primary_action_runtime_telemetry', {}, 'Inspect runtime telemetry')
      : overview.operatorProjection.primaryAction.kind === 'provider_budget'
      ? t('admin.home_primary_action_provider_budget', {}, 'Review provider budget')
      : overview.operatorProjection.primaryAction.kind === 'coverage'
      ? t('admin.home_primary_action_coverage', {}, 'Review service status')
      : t('admin.home_primary_action_accounts', {}, 'Review customers');
  const supportLookupAccountHref = buildAdminLookupHref('/admin/accounts', supportQuery);
  const quickLinks = [
    { href: '/admin/troubleshooting', label: t('admin.home_quick_runtime_diagnostics'), id: 'runtime-attention' },
    { href: '/admin/usage-statistics', label: t('admin.home_triage_observation') },
    { href: '/admin/audit', label: t('admin.audit_workspace.title') },
    { href: '/admin/coverage', label: t('admin.home_quick_service_status') },
    { href: '/admin/support-requests', label: t('admin.home_quick_tickets') },
  ];
  const primaryRow = actionItems.findIndex(item => item.href === primaryActionHref);
  const needsStandaloneAction = primaryRow < 0 && primaryActionHref !== '/admin/accounts';
  const generatedAt = Date.parse(overview.generatedAt);

  return (
    <AdminWorkspacePage className="space-y-3">
      <BackofficePageHeader
        density="compact"
        title={t('admin.home_title', {}, 'Platform state comes first')}
        secondaryAction={<AdminRefreshButton label={t('common.refresh')} disabled={isLoading} onClick={() => void loadOverview()} />}
        scope={(
          <div role="status" className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span data-ui="admin-overview-readiness" className={cn('whitespace-nowrap rounded-full border px-2 py-0.5 font-semibold', readinessClasses)}>{readinessLabel}</span>
            <span data-ui="admin-overview-conclusion" className="text-sm leading-5 text-slate-700 dark:text-slate-200">{platformConclusion}</span>
            {needsStandaloneAction ? <Link href={primaryActionHref} className="text-sm font-medium underline underline-offset-2">{primaryActionLabel}</Link> : null}
          </div>
        )}
        freshness={Number.isFinite(generatedAt) ? `${t('common.updated_at')}: ${formatDate(overview.generatedAt)}` : undefined}
      />
      {error ? <BackofficeDiagnosticNotice message={`${t('admin.overview_stale_notice', {}, 'Refresh failed. Showing the previous snapshot.')} ${error}`} retryLabel={t('common.retry')} onRetry={() => void loadOverview()} /> : null}
      <BackofficeSectionPanel className="space-y-0 overflow-hidden p-0 md:p-0" data-ui="admin-overview-attention">
        <div className="flex flex-wrap items-center gap-2 px-4 py-3">
          <h2 id="overview-attention-title" className="text-sm font-semibold">{t('admin.home_actions_title')}</h2>
          {actionItems.length ? <span data-ui="admin-overview-action-count" className="text-xs text-slate-600 dark:text-slate-300">
            {t('admin.home_actions_count', { count: formatInteger(actionItems.length) })}
          </span> : null}
        </div>
        <div className="overflow-x-auto">
          <table aria-labelledby="overview-attention-title" className="w-full border-t border-slate-200 text-left text-sm dark:border-slate-800">
            <thead className="bg-slate-50 text-xs dark:bg-slate-900">
              <tr>
                <th scope="col" className="whitespace-nowrap px-4 py-2">{t('admin.home_triage_severity')}</th>
                <th scope="col" className="w-full px-4 py-2">{t('admin.home_triage_item')}</th>
                <th scope="col" className="whitespace-nowrap px-4 py-2 text-right">{t('admin.home_triage_count')}</th>
                <th scope="col" className="min-w-36 whitespace-nowrap px-4 py-2">{t('admin.home_triage_next')}</th>
              </tr>
            </thead>
            <tbody data-ui="admin-overview-action-list" className="divide-y divide-slate-200 dark:divide-slate-800">
              {actionItems.map((item, index) => (
                <tr key={`${item.scope}-${index}`} data-ui="admin-overview-action">
                  <td className="px-4 py-2 align-top"><span className={cn('inline-block whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-medium', operatorSeverityClasses(item.severity))}>{severityLabel(item.severity)}</span></td>
                  <th scope="row" className="px-4 py-2 align-top font-medium [overflow-wrap:anywhere]">
                    <span>{item.title}</span>
                    {item.reason ? <p className="mt-0.5 text-xs font-normal text-slate-600 dark:text-slate-300">{item.reason}</p> : null}
                  </th>
                  <td className="whitespace-nowrap px-4 py-2 text-right align-top tabular-nums">{item.value}</td>
                  <td className="px-4 py-2 align-top">
                    <Link href={item.href} className="font-medium text-blue-700 underline-offset-2 hover:underline dark:text-blue-300">
                      {item.scope.startsWith('commercial.') ? t('admin.home_open_service_status') : index === primaryRow ? primaryActionLabel : t('admin.home_action_open')}
                    </Link>
                  </td>
                </tr>
              ))}
              {!actionItems.length ? <tr><td colSpan={4} className="px-4 py-3 text-slate-600 dark:text-slate-300">{t(readinessStatus !== 'ready' ? 'admin.home_triage_watch_unknown' : overview.operatorProjection.status === 'warning' || overview.operatorProjection.status === 'error' ? 'admin.home_triage_no_items' : 'admin.home_attention_clear')}</td></tr> : null}
            </tbody>
          </table>
        </div>
        <nav aria-label={t('admin.home_quick_destinations_label')} className="flex flex-wrap gap-x-4 gap-y-1 border-t border-slate-200 px-4 py-3 text-sm dark:border-slate-800" data-ui="admin-overview-destinations">
          {quickLinks.map(({ href, label, id }) => (
            <Link key={href} href={href} id={id} data-ui="admin-overview-destination" className="font-medium text-slate-600 underline-offset-2 hover:underline dark:text-slate-300">{label}</Link>
          ))}
        </nav>
      </BackofficeSectionPanel>

      <form data-ui="admin-overview-support-lookup" data-admin-support-lookup className="flex flex-wrap items-center gap-2" onSubmit={(event) => {
        event.preventDefault();
        router.push(supportLookupAccountHref);
      }}>
        <label htmlFor="admin-support-lookup-query" className="text-sm font-medium">{t('admin.home_support_lookup_label')}</label>
        <input id="admin-support-lookup-query" type="search" value={supportQuery} onChange={(event) => setSupportQuery(event.target.value)}
          placeholder={t('admin.home_support_lookup_placeholder')} className="input input-sm w-64 max-w-full" />
        <button type="submit" className="btn btn-secondary btn-sm">{t('admin.home_support_lookup_accounts')}</button>
      </form>
    </AdminWorkspacePage>
  );
}

export default function AdminOverviewPage() {
  return (
    <Suspense fallback={<LoadingFallback />}>
      <AdminOverviewContent />
    </Suspense>
  );
}
