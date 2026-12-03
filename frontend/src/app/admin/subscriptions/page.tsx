'use client';

import React, { FormEvent, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { customerLabel } from '@/features/admin/accounts/customer-label';
import { readSubscriptionQueue, subscriptionSnapshotCost, SubscriptionEvidenceError, type SubscriptionQueueItem } from '@/features/admin/subscriptions/evidence';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { BackofficeFilterPill } from '@/components/backoffice/BackofficeFilterPill';
import { BackofficeIdentifier } from '@/components/backoffice/BackofficeIdentifier';
import { BackofficeStatusBadge } from '@/components/backoffice/BackofficeStatusBadge';
import {
  BackofficeEmptyState,
  BackofficeInfoHint,
  BackofficePageHeader,
  BackofficePageStack,
  BackofficeSectionPanel,
} from '@/components/backoffice/BackofficeScaffold';
import { LoadingFallback } from '@/components/ui/LoadingFallback';
import { ListPagination } from '@/components/ui/ListPagination';
import { AdminInspectorDrawer } from '@/components/admin/AdminInspectorDrawer';
import { AdminQueueKeyboardHint } from '@/components/admin/AdminQueueKeyboardHint';
import { AdminHelpTip } from '@/components/admin/AdminHelpTip';
import { useLocale } from '@/contexts/LocaleContext';
import { createApiClient } from '@/lib/api-client';
import { resolveAdminPackageLabel } from '@/lib/admin-plan-copy';
import { formatAdminCurrency } from '@/lib/currency';
import { resolveUiErrorMessage } from '@/lib/errors';
import {
  ADMIN_QUEUE_PATHNAMES,
  buildAdminDetailHref,
  buildAdminQueueReturnTo,
} from '@/lib/admin-return-context';
import { useAdminQueueKeyboard } from '@/features/admin/useAdminQueueKeyboard';
import { cn, formatDate, formatNumber as formatInteger } from '@/lib/utils';
import { AdminRefreshButton } from '@/components/admin/AdminIcon';

interface Subscription {
  subscription_id: string;
  account_id: string;
  account_name?: string;
  site_count: number;
  covered_sites: Array<{
    site_id: string;
    name: string;
  }>;
  status: string;
  plan_id: string;
  plan_version_id: string;
  package_alias?: string;
  current_period_start: string;
  current_period_end: string;
  billing_summary?: {
    total_cost: number | null;
    latest_snapshot_id?: string;
  };
  billing_snapshot_status?: {
    status: string;
    summary?: string;
    fresh_site_count: number;
    stale_site_count: number;
    missing_site_count: number;
  };
  operator_risk: {
    level: RiskLevel;
    reason_code: string;
  };
}

type QueueSort = 'priority' | 'expiry' | 'customer';
type RiskLevel = 'critical' | 'warning' | 'monitor' | 'stable';
type RiskFilter = 'needs_action' | 'all' | RiskLevel;

const PAGE_SIZE = 10;
const ALLOWED_STATUSES = new Set(['', 'past_due', 'expired', 'trialing', 'active', 'suspended', 'canceled']);
const ALLOWED_SORTS = new Set<QueueSort>(['priority', 'expiry', 'customer']);
const ALLOWED_RISK_FILTERS = new Set<RiskFilter>(['needs_action', 'all', 'critical', 'warning', 'monitor', 'stable']);
const subscriptionsClient = createApiClient({ idempotencyPrefix: 'admin_subscriptions' });

function daysUntil(raw?: string): number | null {
  if (!raw) return null;
  const ms = new Date(raw).getTime() - Date.now();
  if (Number.isNaN(ms)) return null;
  return Math.ceil(ms / 86400000);
}

function normalizeSubscription(item: SubscriptionQueueItem): Subscription {
  const subscription = item.subscription;
  const account = item.account;
  const sites = item.covered_sites;
  const snapshots = item.latest_billing_snapshots;

  return {
    subscription_id: subscription.subscription_id,
    account_id: subscription.account_id,
    account_name: account ? customerLabel(account, '') : '',
    site_count: item.coverage.site_count,
    covered_sites: sites
      .map((site) => ({
        site_id: site.site_id,
        name: site.name || site.site_id,
      })),
    status: subscription.status,
    plan_id: subscription.plan_id,
    plan_version_id: subscription.plan_version_id,
    package_alias: item.coverage.package_alias,
    current_period_start: subscription.current_period_start_at || '',
    current_period_end: subscription.current_period_end_at || '',
    billing_summary: {
      total_cost: subscriptionSnapshotCost(item),
      latest_snapshot_id: snapshots[0]?.snapshot_id,
    },
    billing_snapshot_status: {
      status: item.billing_snapshot_status.status,
      summary: item.billing_snapshot_status.summary,
      fresh_site_count: item.billing_snapshot_status.fresh_site_count,
      stale_site_count: item.billing_snapshot_status.stale_site_count,
      missing_site_count: item.billing_snapshot_status.missing_site_count,
    },
    operator_risk: {
      level: item.operator_risk.level,
      reason_code: item.operator_risk.reason_code,
    },
  };
}

function normalizeRiskFilter(value: string | null): RiskFilter {
  return value && ALLOWED_RISK_FILTERS.has(value as RiskFilter) ? (value as RiskFilter) : 'needs_action';
}

function normalizeStatus(value: string | null): string {
  return value && ALLOWED_STATUSES.has(value) ? value : '';
}

function normalizeSort(value: string | null): QueueSort {
  return value && ALLOWED_SORTS.has(value as QueueSort) ? (value as QueueSort) : 'priority';
}

function normalizeOffset(value: string | null): number {
  const parsed = Number(value || 0);
  return Number.isInteger(parsed) && parsed >= 0 ? parsed : 0;
}

function customerDisplayName(
  name: string | undefined,
  accountId: string,
  unnamedLabel: string
): string {
  const normalizedName = name?.trim();
  if (!normalizedName || normalizedName === accountId || normalizedName.startsWith('acct_')) {
    return unnamedLabel;
  }
  return normalizedName;
}

function riskToneClassName(level: RiskLevel): string {
  if (level === 'critical') {
    return 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/25 dark:text-rose-200';
  }
  if (level === 'warning') {
    return 'border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900/60 dark:bg-amber-950/25 dark:text-amber-200';
  }
  if (level === 'stable') {
    return 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900/60 dark:bg-emerald-950/25 dark:text-emerald-200';
  }
  return 'border-blue-200 bg-blue-50 text-blue-700 dark:border-blue-900/60 dark:bg-blue-950/25 dark:text-blue-200';
}

function SubscriptionsContent() {
  const { t } = useLocale();
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const searchParamsKey = searchParams.toString();
  const appliedStatusGroup = searchParams.get('status_group') === 'active' ? 'active' : '';
  const appliedStatus = appliedStatusGroup ? '' : normalizeStatus(searchParams.get('status'));
  const appliedAccountId = searchParams.get('account_id') || '';
  const appliedCustomer = searchParams.get('customer') || '';
  const appliedPlanId = searchParams.get('plan_id') || '';
  const appliedExpiresBefore = searchParams.get('expires_before') || '';
  const appliedRisk = normalizeRiskFilter(searchParams.get('risk'));
  const sort = normalizeSort(searchParams.get('sort'));
  const offset = normalizeOffset(searchParams.get('offset'));
  const focusedSubscriptionId = searchParams.get('focus') || '';

  const [subscriptions, setSubscriptions] = useState<Subscription[]>([]);
  const [total, setTotal] = useState(0);
  const [summary, setSummary] = useState<Record<RiskLevel, number>>({
    critical: 0,
    warning: 0,
    monitor: 0,
    stable: 0,
  });
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [loadedAt, setLoadedAt] = useState<Date | null>(null);
  const [loadedRequestKey, setLoadedRequestKey] = useState('');
  const [draftFilters, setDraftFilters] = useState({
    customer: appliedCustomer || appliedAccountId,
    plan_id: appliedPlanId,
    expires_before: appliedExpiresBefore,
  });
  const mountedRef = useRef(false);
  const hasLoadedRef = useRef(false);
  const [hasLoaded, setHasLoaded] = useState(false);
  const activeRequestKeyRef = useRef('');
  const requestSequenceRef = useRef(0);

  const requestKey = useMemo(() => {
    const params = new URLSearchParams();
    if (appliedStatusGroup) params.set('status_group', appliedStatusGroup);
    if (appliedStatus) params.set('status', appliedStatus);
    if (appliedAccountId) params.set('account_id', appliedAccountId);
    if (appliedCustomer) params.set('customer', appliedCustomer);
    if (appliedPlanId) params.set('plan_id', appliedPlanId);
    if (appliedExpiresBefore) params.set('expires_before', appliedExpiresBefore);
    params.set('risk', appliedRisk);
    params.set('sort', sort);
    params.set('limit', String(PAGE_SIZE));
    if (offset > 0) params.set('offset', String(offset));
    return params.toString();
  }, [appliedAccountId, appliedCustomer, appliedExpiresBefore, appliedPlanId, appliedRisk, appliedStatus, appliedStatusGroup, offset, sort]);

  const currentRequestKeyRef = useRef(requestKey);
  useLayoutEffect(() => { currentRequestKeyRef.current = requestKey; }, [requestKey]);

  const updateQueueUrl = useCallback((patch: Record<string, string | null>) => {
    const nextParams = new URLSearchParams(searchParamsKey);
    Object.entries(patch).forEach(([key, value]) => {
      const isDefault =
        (key === 'risk' && value === 'needs_action') ||
        (key === 'sort' && value === 'priority') ||
        (key === 'offset' && value === '0');
      if (!value || isDefault) nextParams.delete(key);
      else nextParams.set(key, value);
    });
    const nextQuery = nextParams.toString();
    router.replace(nextQuery ? `${pathname}?${nextQuery}` : pathname, { scroll: false });
  }, [pathname, router, searchParamsKey]);

  const loadSubscriptions = useCallback(async (force = false) => {
    if (!force && activeRequestKeyRef.current === requestKey) return;

    const sequence = requestSequenceRef.current + 1;
    requestSequenceRef.current = sequence;
    activeRequestKeyRef.current = requestKey;
    setError('');
    if (force || hasLoadedRef.current) setIsRefreshing(true);
    else setIsLoading(true);

    try {
      const payload = (await subscriptionsClient.request<unknown>(
        `/api/admin/subscriptions?${requestKey}`
      )).data;
      const validated = readSubscriptionQueue(payload, requestKey);
      const nextItems = validated.items.map(normalizeSubscription);
      const nextTotal = validated.total;
      const nextSummary = validated.summary;
      if (mountedRef.current && currentRequestKeyRef.current === requestKey && requestSequenceRef.current === sequence) {
        setSubscriptions(nextItems);
        setTotal(nextTotal);
        setSummary(nextSummary);
        setLoadedAt(new Date());
        setLoadedRequestKey(requestKey);
        hasLoadedRef.current = true;
        setHasLoaded(true);
      }
    } catch (err) {
      if (mountedRef.current && currentRequestKeyRef.current === requestKey && requestSequenceRef.current === sequence) {
        setError(err instanceof SubscriptionEvidenceError
          ? t('admin.subscriptions.evidence_invalid', {}, 'Subscription evidence is incomplete or does not match this request. Retry the read.')
          : resolveUiErrorMessage(err, t('error.failed_load')));
      }
    } finally {
      if (requestSequenceRef.current === sequence) {
        activeRequestKeyRef.current = '';
        if (mountedRef.current) {
          setIsLoading(false);
          setIsRefreshing(false);
        }
      }
    }
  }, [requestKey, t]);

  useEffect(() => {
    mountedRef.current = true;
    void loadSubscriptions();
    return () => {
      mountedRef.current = false;
    };
  }, [loadSubscriptions]);

  useEffect(() => {
    setDraftFilters({
      customer: appliedCustomer || appliedAccountId,
      plan_id: appliedPlanId,
      expires_before: appliedExpiresBefore,
    });
  }, [appliedAccountId, appliedCustomer, appliedExpiresBefore, appliedPlanId]);

  // Quiet density: debounce text/date drafts into the URL; Enter still applies immediately.
  useEffect(() => {
    const nextCustomer = draftFilters.customer.trim();
    const nextPlanId = draftFilters.plan_id.trim();
    const nextExpiresBefore = draftFilters.expires_before;
    const currentCustomer = (appliedCustomer || appliedAccountId).trim();
    if (
      nextCustomer === currentCustomer &&
      nextPlanId === appliedPlanId.trim() &&
      nextExpiresBefore === appliedExpiresBefore
    ) {
      return;
    }
    const timer = window.setTimeout(() => {
      updateQueueUrl({
        customer: nextCustomer || null,
        account_id: null,
        plan_id: nextPlanId || null,
        expires_before: nextExpiresBefore || null,
        offset: null,
        focus: null,
      });
    }, 250);
    return () => window.clearTimeout(timer);
  }, [
    appliedAccountId,
    appliedCustomer,
    appliedExpiresBefore,
    appliedPlanId,
    draftFilters.customer,
    draftFilters.expires_before,
    draftFilters.plan_id,
    updateQueueUrl,
  ]);

  const queuedSubscriptions = subscriptions;

  const selectedSubscription = focusedSubscriptionId
    ? queuedSubscriptions.find((item) => item.subscription_id === focusedSubscriptionId) || null
    : null;
  const selectedSubscriptionIndex = selectedSubscription
    ? queuedSubscriptions.findIndex((item) => item.subscription_id === selectedSubscription.subscription_id)
    : -1;
  const previousSubscription = selectedSubscriptionIndex > 0
    ? queuedSubscriptions[selectedSubscriptionIndex - 1]
    : null;
  const nextSubscription =
    selectedSubscriptionIndex >= 0 && selectedSubscriptionIndex < queuedSubscriptions.length - 1
      ? queuedSubscriptions[selectedSubscriptionIndex + 1]
      : null;
  const currentQueueHref = buildAdminQueueReturnTo({
    pathname,
    searchParams: searchParamsKey,
    policy: {
      allowedPathnames: [ADMIN_QUEUE_PATHNAMES.subscriptions],
      fallback: ADMIN_QUEUE_PATHNAMES.subscriptions,
    },
  });
  const subscriptionDetailHref = (subscriptionId: string) =>
    buildAdminDetailHref({
      detailPathname: `/admin/subscriptions/${encodeURIComponent(subscriptionId)}`,
      returnTo: currentQueueHref,
      policy: {
        allowedPathnames: [ADMIN_QUEUE_PATHNAMES.subscriptions],
        fallback: ADMIN_QUEUE_PATHNAMES.subscriptions,
      },
    });

  const { keyboardFocus, inspect } = useAdminQueueKeyboard({
    itemIds: queuedSubscriptions.map((subscription) => subscription.subscription_id),
    focusedId: focusedSubscriptionId,
    onFocus: (subscriptionId) => updateQueueUrl({ focus: subscriptionId }),
    onOpen: (subscriptionId) => router.push(subscriptionDetailHref(subscriptionId)),
    onClose: () => updateQueueUrl({ focus: null }),
  });

  // Retained rows, summary and total belong to the last successful request.
  const loadedOffset = normalizeOffset(new URLSearchParams(loadedRequestKey).get('offset'));
  const loadedQuery = new URLSearchParams(loadedRequestKey);
  const requestedQuery = new URLSearchParams(requestKey);
  loadedQuery.delete('offset');
  requestedQuery.delete('offset');
  const isRetainingDifferentQuery = hasLoaded && loadedQuery.toString() !== requestedQuery.toString();
  const isOutOfRangePage = hasLoaded && total > 0 && loadedOffset >= total && !queuedSubscriptions.length;
  const changePage = (nextOffset: number) => {
    if (isRetainingDifferentQuery) return;
    if (nextOffset === offset) {
      updateQueueUrl({ focus: null });
      void loadSubscriptions(true);
    } else updateQueueUrl({ offset: String(nextOffset), focus: null });
  };

  const applyFilters = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    updateQueueUrl({
      customer: draftFilters.customer.trim() || null,
      account_id: null,
      plan_id: draftFilters.plan_id.trim() || null,
      expires_before: draftFilters.expires_before || null,
      offset: null,
      focus: null,
    });
  };

  const clearFilters = () => {
    setDraftFilters({ customer: '', plan_id: '', expires_before: '' });
    updateQueueUrl({
      status: null,
      status_group: null,
      risk: null,
      account_id: null,
      customer: null,
      plan_id: null,
      expires_before: null,
      sort: null,
      offset: null,
      focus: null,
    });
  };

  if (error && !hasLoaded) {
    return (
      <div className="flex min-h-[60vh] items-center justify-center">
        <div className="max-w-md text-center" role="alert">
          <h2 className="mb-4 text-2xl font-bold text-rose-600">{t('common.error')}</h2>
          <p className="mb-6 text-slate-600 dark:text-slate-400">{error}</p>
          <button type="button" onClick={() => void loadSubscriptions(true)} className="btn btn-primary">
            {t('common.retry')}
          </button>
        </div>
      </div>
    );
  }

  if (isLoading && !hasLoaded) return <LoadingFallback />;

  const primaryRiskFilters: RiskFilter[] = ['needs_action', 'critical', 'warning'];
  const moreRiskFilters: RiskFilter[] = ['all', 'monitor', 'stable'];
  const moreStatusFilters = ['past_due', 'expired', 'trialing', 'active'];
  const statusFilters = ['', ...moreStatusFilters];
  const moreRiskActive = moreRiskFilters.includes(appliedRisk);
  const moreStatusActive = Boolean(appliedStatus && moreStatusFilters.includes(appliedStatus));
  const hasMoreTextFilters = Boolean(
    appliedPlanId ||
    appliedExpiresBefore ||
    draftFilters.plan_id.trim() ||
    draftFilters.expires_before
  );
  const hasFilters = Boolean(
    appliedRisk !== 'needs_action' ||
    appliedStatusGroup ||
    appliedStatus ||
    appliedAccountId ||
    appliedCustomer ||
    appliedPlanId ||
    appliedExpiresBefore ||
    sort !== 'priority'
  );
  const hasDraftFilters = Boolean(
    draftFilters.customer.trim() || draftFilters.plan_id.trim() || draftFilters.expires_before
  );
  const isShowingRetainedResults = Boolean(error && hasLoaded);
  const riskReasonByCode: Record<string, { body: string; hint?: string }> = {
    past_due: { body: t('admin.subscriptions.reason_past_due', {}, 'Billing follow-up is already active and may affect service continuity.') },
    expired: { body: t('admin.subscriptions.reason_expired', {}, 'The subscription has ended and needs a renewal or closure decision.') },
    suspended: { body: t('admin.subscriptions.reason_suspended', {}, 'Service is suspended and requires an explicit operator decision.') },
    snapshot_stale: {
      body: t('admin.subscriptions.reason_snapshot_stale', {}, 'Usage statistics need refresh.'),
      hint: t('admin.subscriptions.reason_snapshot_stale_hint', {}, 'This does not establish payment failure or blocked access.'),
    },
    snapshot_missing: {
      body: t('admin.subscriptions.reason_snapshot_missing', {}, 'A current site is missing usage statistics.'),
      hint: t('admin.subscriptions.reason_snapshot_missing_hint', {}, 'This does not establish payment failure.'),
    },
    expiring: {
      body: t('admin.subscriptions.reason_expiring', {}, 'The service period ends soon. Check next-period coverage.'),
      hint: t('admin.subscriptions.reason_expiring_hint', {}, 'This reminder alone does not establish a payment obligation.'),
    },
    trialing: { body: t('admin.subscriptions.reason_trialing', {}, 'Trial coverage is still active and should be checked before converting or ending.') },
    canceled: { body: t('admin.subscriptions.reason_canceled', {}, 'The subscription is canceled and should remain visible until its service posture is closed.') },
    snapshot_unknown: { body: t('admin.subscriptions.reason_snapshot_unknown', {}, 'Billing statistics are not yet classifiable, so the subscription needs monitoring.') },
    stable: { body: t('admin.subscriptions.reason_active', {}, 'Service coverage is currently stable and remains here as lower-priority review context.') },
  };

  return (
    <BackofficePageStack className="space-y-5">
      <BackofficePageHeader
        density="compact"
        title={`${t('admin.coverage_workspace_subscriptions_title', {}, 'Subscription operations')}${hasLoaded ? ` · ${formatInteger(total)}` : ''}`}
        description={t(
          'admin.subscriptions.workspace_desc',
          {},
          'Review the current filtered subscription register by service risk, then open one bounded detail surface for evidence and follow-up.'
        )}
        secondaryAction={(
          <AdminRefreshButton
            label={t('admin.subscriptions.refresh_action', {}, 'Refresh subscriptions')}
            loadingLabel={t('common.loading', {}, 'Loading...')}
            loading={isRefreshing}
            disabled={isRefreshing}
            onClick={() => void loadSubscriptions(true)}
          />
        )}
        summaryItems={[
          ...(summary.critical > 0 ? [{
            label: t('admin.subscriptions.summary_critical_metric', {}, 'Critical'),
            value: formatInteger(summary.critical),
            toneClassName: 'text-rose-600 dark:text-rose-300',
          }] : []),
          ...(summary.warning > 0 ? [{
            label: t('admin.subscriptions.summary_warning_metric', {}, 'Warning'),
            value: formatInteger(summary.warning),
            toneClassName: 'text-amber-600 dark:text-amber-300',
          }] : []),
        ]}
      />

      {error ? (
        <div
          role="alert"
          className="flex flex-col gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/25 dark:text-rose-200 sm:flex-row sm:items-center sm:justify-between"
        >
          <span>
            {error}
            {isShowingRetainedResults ? (
              <span className="mt-1 block text-xs">
                {t(
                  'admin.subscriptions.retained_results_notice',
                  {},
                  'Showing the last successfully loaded results; refresh failed, so they may be stale or may not match the current filters.'
                )}
              </span>
            ) : null}
          </span>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => void loadSubscriptions(true)}>
            {t('common.retry')}
          </button>
        </div>
      ) : null}

      <>
        <BackofficeSectionPanel className="overflow-hidden !p-0">
          <div
            data-ui="subscription-filter-chrome"
            className="flex flex-wrap items-start justify-between gap-x-8 gap-y-3 border-b border-slate-200/80 px-4 py-4 dark:border-slate-800"
          >
            <h2 className="sr-only">
              {t('admin.subscriptions.queue_list_title', {}, 'Subscriptions needing follow-up')}
            </h2>
            <div data-ui="subscription-enumerated-filters" className="min-w-0 flex-1 space-y-2.5">
              <div role="group" aria-label={t('admin.subscriptions.risk_filter_label')} className="flex flex-wrap items-center gap-2">
                <span className="text-[11px] font-semibold tracking-wide text-slate-500 dark:text-slate-400">
                  {t('admin.subscriptions.risk_filter_label')}
                </span>
                {primaryRiskFilters.map((risk) => (
                  <BackofficeFilterPill
                    key={risk}
                    active={appliedRisk === risk}
                    aria-pressed={appliedRisk === risk}
                    onClick={() => updateQueueUrl({ risk, offset: null, focus: null })}
                  >
                    {t(`admin.subscriptions.risk_filter_${risk}`, undefined, risk)}
                  </BackofficeFilterPill>
                ))}
                <details
                  data-ui="subscription-more-risk-filters"
                  className="min-w-0 shrink-0 open:w-full open:basis-full"
                  {...(moreRiskActive ? { open: true } : {})}
                >
                  <summary className="inline-flex shrink-0 cursor-pointer list-none text-xs font-medium text-slate-500 underline-offset-2 hover:text-slate-800 hover:underline dark:text-slate-400 dark:hover:text-slate-200 [&::-webkit-details-marker]:hidden">
                    {t('admin.subscriptions.more_risk_filters', {}, 'More follow-up states')}
                  </summary>
                  <div className="mt-2 flex w-full flex-wrap items-center gap-2">
                    {moreRiskFilters.map((risk) => (
                      <BackofficeFilterPill
                        key={risk}
                        active={appliedRisk === risk}
                        aria-pressed={appliedRisk === risk}
                        onClick={() => updateQueueUrl({ risk, offset: null, focus: null })}
                      >
                        {t(`admin.subscriptions.risk_filter_${risk}`, undefined, risk)}
                      </BackofficeFilterPill>
                    ))}
                  </div>
                </details>
              </div>
              <div role="group" aria-label={t('admin.subscriptions.status_filter_label')} className="flex flex-wrap items-center gap-2">
                <span className="text-[11px] font-semibold tracking-wide text-slate-500 dark:text-slate-400">
                  {t('admin.subscriptions.status_filter_label')}
                </span>
                <BackofficeFilterPill
                  active={appliedStatusGroup === 'active'}
                  aria-pressed={appliedStatusGroup === 'active'}
                  onClick={() => updateQueueUrl({ status_group: 'active', status: null, offset: null, focus: null })}
                >
                  {t('admin.subscriptions.active_status_group')}
                </BackofficeFilterPill>
                <details
                  data-ui="subscription-more-status-filters"
                  className="min-w-0 shrink-0 open:w-full open:basis-full"
                  {...(moreStatusActive ? { open: true } : {})}
                >
                  <summary className="inline-flex shrink-0 cursor-pointer list-none text-xs font-medium text-slate-500 underline-offset-2 hover:text-slate-800 hover:underline dark:text-slate-400 dark:hover:text-slate-200 [&::-webkit-details-marker]:hidden">
                    {t('admin.subscriptions.more_status_filters', {}, 'More subscription states')}
                  </summary>
                  <div className="mt-2 flex w-full flex-wrap items-center gap-2">
                    <BackofficeFilterPill
                      active={!appliedStatusGroup && appliedStatus === ''}
                      aria-pressed={!appliedStatusGroup && appliedStatus === ''}
                      onClick={() => updateQueueUrl({ status: null, status_group: null, offset: null, focus: null })}
                    >
                      {t('admin.subscriptions.all_statuses')}
                    </BackofficeFilterPill>
                    {moreStatusFilters.map((status) => (
                      <BackofficeFilterPill
                        key={status}
                        active={!appliedStatusGroup && appliedStatus === status}
                        aria-pressed={!appliedStatusGroup && appliedStatus === status}
                        onClick={() => updateQueueUrl({ status: status || null, status_group: null, offset: null, focus: null })}
                      >
                        {t(`status.${status}`, undefined, status)}
                      </BackofficeFilterPill>
                    ))}
                  </div>
                </details>
                {appliedStatus && !statusFilters.includes(appliedStatus) ? (
                  <BackofficeStatusBadge status={appliedStatus} label={t(`status.${appliedStatus}`, undefined, appliedStatus)} />
                ) : null}
              </div>
              {appliedStatusGroup ? <p className="px-1 text-xs text-slate-600 dark:text-slate-300" data-ui="subscription-status-group-scope">{t('admin.subscriptions.active_status_group_scope')}</p> : null}
            </div>
            <div
              data-ui="subscription-filter-toolbar-cluster"
              className="flex w-full min-w-0 shrink-0 flex-col items-stretch gap-2 sm:w-auto sm:items-end"
            >
              <div className="flex flex-wrap items-center justify-end gap-x-3 gap-y-1">
                <p className="text-sm font-medium text-slate-500 dark:text-slate-400" role="status">
                  {t(
                    'admin.subscriptions.result_count',
                    { visible: formatInteger(queuedSubscriptions.length), total: formatInteger(total) },
                    `${formatInteger(queuedSubscriptions.length)} on this page · ${formatInteger(total)} total`
                  )}
                </p>
                <AdminHelpTip label={t('admin.queue_keyboard_label', {}, 'Keyboard shortcuts')}>
                  <p>
                  {t(
                    'admin.subscriptions.queue_list_desc_v2',
                    {},
                    'Filters, risk classification, and sorting are applied across all matching subscriptions by the service API.'
                  )}
                  </p>
                  <div className="mt-2"><AdminQueueKeyboardHint /></div>
                </AdminHelpTip>
              </div>
              <form
                data-ui="subscription-filter-toolbar"
                onSubmit={applyFilters}
                className="flex flex-col items-stretch gap-2 sm:items-end"
              >
                <div className="flex flex-wrap items-center justify-end gap-3">
                  <label className="min-w-0 w-56 shrink-0">
                    <span className="sr-only">
                      {t('admin.subscriptions.customer_filter_label', {}, 'Customer')}
                    </span>
                    <input
                      type="search"
                      className="input w-full"
                      value={draftFilters.customer}
                      placeholder={t('admin.subscriptions.customer_filter_placeholder', {}, 'Name, email, or Account ID')}
                      onChange={(event) => setDraftFilters((current) => ({ ...current, customer: event.target.value }))}
                    />
                  </label>
                  <label className="w-48 shrink-0">
                    <span className="sr-only">
                      {t('admin.subscriptions.sort_label', {}, 'Sort')}
                    </span>
                    <select
                      className="input w-full"
                      value={sort}
                      onChange={(event) => updateQueueUrl({ sort: normalizeSort(event.target.value), offset: null, focus: null })}
                    >
                      <option value="priority">{t('admin.subscriptions.sort_priority', {}, 'Highest risk')}</option>
                      <option value="expiry">{t('admin.subscriptions.sort_expiry', {}, 'Ending soon')}</option>
                      <option value="customer">{t('admin.subscriptions.sort_customer', {}, 'Customer name')}</option>
                    </select>
                  </label>
                  <button type="submit" className="sr-only">
                    {t('admin.subscriptions.apply_filters', {}, 'Apply')}
                  </button>
                  <div className="flex shrink-0 items-center whitespace-nowrap">
                    <button
                      type="button"
                      className="text-xs font-medium text-slate-500 underline-offset-2 transition hover:text-slate-800 hover:underline disabled:cursor-not-allowed disabled:opacity-40 disabled:no-underline dark:text-slate-400 dark:hover:text-slate-200"
                      disabled={!hasFilters && !hasDraftFilters}
                      onClick={clearFilters}
                    >
                      {t('common.clear_filters', {}, 'Clear filters')}
                    </button>
                  </div>
                </div>
                <details
                  data-ui="subscription-more-filters"
                  className="min-w-0"
                  {...(hasMoreTextFilters ? { open: true } : {})}
                >
                  <summary className="cursor-pointer list-none text-xs font-medium text-slate-500 underline-offset-2 hover:text-slate-800 hover:underline dark:text-slate-400 dark:hover:text-slate-200 [&::-webkit-details-marker]:hidden">
                    {t('admin.subscriptions.more_filters', {}, 'More filters')}
                  </summary>
                  <div className="mt-2 flex flex-wrap items-center justify-end gap-3">
                    <label className="min-w-0 w-40">
                      <span className="sr-only">
                        {t('common.plan', {}, 'Package')}
                      </span>
                      <input
                        type="search"
                        className="input w-full"
                        value={draftFilters.plan_id}
                        placeholder={t('admin.subscriptions.plan_filter_placeholder', {}, 'Plan ID')}
                        onChange={(event) => setDraftFilters((current) => ({ ...current, plan_id: event.target.value }))}
                      />
                    </label>
                    <label className="min-w-0 w-44">
                      <span className="sr-only">
                        {t('admin.expires_before')}
                      </span>
                      <input
                        type="date"
                        className="input w-full"
                        value={draftFilters.expires_before}
                        onChange={(event) => setDraftFilters((current) => ({ ...current, expires_before: event.target.value }))}
                      />
                    </label>
                  </div>
                </details>
              </form>
            </div>
          </div>

          {queuedSubscriptions.length ? (
            <div role="list" aria-label={t('admin.subscriptions.queue_region_label', {}, 'Subscription risk queue')}>
              {queuedSubscriptions.map((subscription) => {
                const riskLevel = subscription.operator_risk.level;
                const remaining = daysUntil(subscription.current_period_end);
                const snapshotStatus = subscription.billing_snapshot_status?.status || 'unknown';
                const isSelected = selectedSubscription?.subscription_id === subscription.subscription_id;
                const packageLabel = resolveAdminPackageLabel(t, {
                  planId: subscription.plan_id,
                  packageAlias: subscription.package_alias,
                  fallback: subscription.package_alias || subscription.plan_id,
                }) || t('common.unknown');
                const riskCopy =
                  riskReasonByCode[subscription.operator_risk.reason_code] ||
                  riskReasonByCode.snapshot_unknown;
                const customerLabel =
                  customerDisplayName(
                    subscription.account_name,
                    subscription.account_id,
                    t('admin.subscriptions.unnamed_customer', {}, 'Unnamed customer')
                  );

                return (
                  <article
                    key={subscription.subscription_id}
                    role="listitem"
                    data-ui="subscription-queue-item"
                    className={cn(
                      'grid gap-3 border-b border-slate-200/80 px-4 py-3 transition last:border-b-0 dark:border-slate-800 md:grid-cols-[minmax(10rem,0.85fr)_minmax(13rem,1.15fr)] md:items-center',
                      riskLevel === 'stable'
                        ? '2xl:grid-cols-[minmax(14rem,1.4fr)_minmax(9rem,0.8fr)_auto]'
                        : '2xl:grid-cols-[minmax(11rem,1fr)_minmax(13rem,1.35fr)_minmax(9rem,0.8fr)_auto]',
                      isSelected ? 'bg-blue-50/65 dark:bg-blue-950/15' : 'hover:bg-slate-50/70 dark:hover:bg-slate-950/35'
                    )}
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="break-words font-semibold text-slate-950 dark:text-white [overflow-wrap:anywhere]">
                          {customerLabel}
                        </h3>
                        <BackofficeStatusBadge
                          status={subscription.status}
                          label={t(`status.${subscription.status}`, undefined, subscription.status)}
                          className="normal-case tracking-normal whitespace-nowrap"
                        />
                      </div>
                      <p className="mt-1 flex min-w-0 flex-wrap items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
                        <span>{t('admin.account_id', {}, 'Account ID')}</span>
                        <BackofficeIdentifier
                          reveal="column"
                          label={t('admin.account_id', {}, 'Account ID')}
                          value={subscription.account_id}
                        />
                      </p>
                      <p className="mt-2 text-sm font-medium text-slate-700 dark:text-slate-200">{packageLabel}</p>
                    </div>

                    <div className={riskLevel === 'stable' ? 'hidden' : 'min-w-0'}>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className={cn('inline-flex rounded-full border px-2.5 py-1 text-xs font-semibold', riskToneClassName(riskLevel))}>
                          {subscription.operator_risk.reason_code.startsWith('snapshot_')
                            ? t('admin.customer_ops.statistics_maintenance', {}, 'Statistics maintenance')
                            : t(`admin.subscriptions.risk_${riskLevel}`, undefined, riskLevel)}
                        </span>
                        {riskCopy.hint ? (
                          <span data-ui="subscription-row-reason-hint">
                            <BackofficeInfoHint detail={riskCopy.hint} />
                          </span>
                        ) : null}
                      </div>
                      <p className="mt-2 text-sm leading-6 text-slate-700 dark:text-slate-200">{riskCopy.body}</p>
                    </div>

                    <p
                      data-ui="subscription-row-metrics"
                      className="flex flex-wrap items-baseline gap-x-1.5 gap-y-1 text-xs leading-5 text-slate-600 dark:text-slate-300"
                    >
                      <span>
                        {t('common.sites', {}, 'Sites')}{' '}
                        <span className="font-semibold tabular-nums text-slate-950 dark:text-white">{formatInteger(subscription.site_count)}</span>
                      </span>
                      <span aria-hidden="true" className="text-slate-300 dark:text-slate-600">·</span>
                      <span>
                        {t('admin.subscriptions.snapshot_status_metric', {}, 'Usage statistics')}{' '}
                        <span className="font-semibold text-slate-950 dark:text-white">
                          {t(`status.${snapshotStatus}`, undefined, snapshotStatus)}
                        </span>
                      </span>
                      <span aria-hidden="true" className="text-slate-300 dark:text-slate-600">·</span>
                      <span className="font-semibold tabular-nums text-slate-950 dark:text-white">
                        {remaining === null
                          ? t('common.unknown', {}, 'Unknown')
                          : remaining >= 0
                            ? t('admin.days_until_end', { days: String(remaining) })
                            : t('admin.subscriptions.days_past_end', { days: String(Math.abs(remaining)) }, `${Math.abs(remaining)} days past end`)}
                      </span>
                    </p>

                    <div className="flex flex-wrap gap-2 md:justify-end">
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        aria-pressed={isSelected}
                        aria-controls="subscription-inspector"
                        onClick={() => inspect(subscription.subscription_id)}
                      >
                        {t('admin.subscriptions.inspect_action', {}, 'Inspect')}
                      </button>
                      <Link href={subscriptionDetailHref(subscription.subscription_id)} className="btn btn-secondary btn-sm whitespace-nowrap">
                        {t('admin.coverage_open_subscription_detail_action', {}, 'Inspect detail')}
                      </Link>
                    </div>
                  </article>
                );
              })}
            </div>
          ) : (
            <BackofficeEmptyState
              className="m-5 md:m-6"
              title={total > 0 ? t('empty.no_data_title') : appliedRisk === 'needs_action' && !appliedStatus && !appliedAccountId && !appliedPlanId && !appliedExpiresBefore
                ? t('admin.subscriptions.no_follow_up_title', {}, 'No subscriptions need follow-up')
                : t('admin.subscriptions.no_match_title', {}, 'No subscriptions match these filters')}
              description={total > 0 ? t('empty.no_data_desc') : t(
                appliedRisk === 'needs_action' && !appliedStatus && !appliedAccountId && !appliedPlanId && !appliedExpiresBefore
                  ? 'admin.subscriptions.no_follow_up_desc'
                  : 'admin.subscriptions.no_match_desc',
                {},
                appliedRisk === 'needs_action' && !appliedStatus && !appliedAccountId && !appliedPlanId && !appliedExpiresBefore
                  ? 'Critical, warning, and monitoring queues are currently empty. Choose All to inspect normal subscriptions.'
                  : 'Clear or adjust the current status, customer, package, and expiry filters. No subscription record has been changed.'
              )}
              action={isOutOfRangePage ? (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={isRefreshing || isRetainingDifferentQuery}
                  onClick={() => changePage(Math.min(
                    Math.max(0, loadedOffset - PAGE_SIZE),
                    Math.floor((total - 1) / PAGE_SIZE) * PAGE_SIZE
                  ))}
                >
                  {t('common.previous')}
                </button>
              ) : hasFilters ? (
                <button type="button" className="btn btn-secondary btn-sm" onClick={clearFilters}>
                  {t('common.clear_filters', {}, 'Clear filters')}
                </button>
              ) : undefined}
            />
          )}

          {queuedSubscriptions.length && (total > PAGE_SIZE || loadedOffset > 0) ? (
            <ListPagination
              offset={loadedOffset}
              limit={PAGE_SIZE}
              total={total}
              isLoading={isRefreshing || isRetainingDifferentQuery}
              onOffsetChange={changePage}
              divider={false}
            />
          ) : hasLoaded ? (
            <p data-ui="subscription-queue-range" className="px-5 py-4 text-xs text-slate-500 dark:text-slate-400">
              {t('common.pagination_summary', {
                start: queuedSubscriptions.length ? String(loadedOffset + 1) : '0',
                end: queuedSubscriptions.length ? String(Math.min(loadedOffset + queuedSubscriptions.length, total)) : '0',
                total: String(total),
              })}
            </p>
          ) : null}
        </BackofficeSectionPanel>

        <AdminInspectorDrawer
          open={Boolean(selectedSubscription) && !keyboardFocus}
          title={t('admin.subscriptions.inspector_title', {}, 'Current subscription focus')}
          titleId="subscription-inspector-title"
          eyebrow={t('admin.subscriptions.inspector_eyebrow', {}, 'Inspector')}
          closeLabel={t('common.close', {}, 'Close')}
          onClose={() => updateQueueUrl({ focus: null })}
          headerAccessory={selectedSubscription ? (
            <>
              <span data-ui="subscription-inspector-boundary-hint">
                <AdminHelpTip label={t(
                  'admin.subscriptions.inspector_boundary',
                  {},
                  'This inspector opens existing subscription, customer, and site evidence only. It does not create checkout, payment, entitlement, or WordPress write controls.'
                )}>
                  {t(
                    'admin.subscriptions.inspector_boundary',
                    {},
                    'This inspector opens existing subscription, customer, and site evidence only. It does not create checkout, payment, entitlement, or WordPress write controls.'
                  )}
                </AdminHelpTip>
              </span>
              <span className={cn('inline-flex rounded-full border px-2.5 py-1 text-xs font-semibold', riskToneClassName(selectedSubscription.operator_risk.level))}>
                {t(`admin.subscriptions.risk_${selectedSubscription.operator_risk.level}`, undefined, selectedSubscription.operator_risk.level)}
              </span>
            </>
          ) : null}
          footer={selectedSubscription ? (
            <div className="flex items-center justify-between gap-3">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={!previousSubscription}
                onClick={() => previousSubscription && updateQueueUrl({ focus: previousSubscription.subscription_id })}
              >
                {t('admin.subscriptions.inspector_previous', {}, 'Previous item')}
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={!nextSubscription}
                onClick={() => nextSubscription && updateQueueUrl({ focus: nextSubscription.subscription_id })}
              >
                {t('admin.subscriptions.inspector_next', {}, 'Next item')}
              </button>
            </div>
          ) : null}
        >
          {selectedSubscription ? (
              <div className="space-y-5" id="subscription-inspector">
                <div>
                  <p className="text-base font-semibold text-slate-950 dark:text-white">
                    {customerDisplayName(
                      selectedSubscription.account_name,
                      selectedSubscription.account_id,
                      t('admin.subscriptions.unnamed_customer', {}, 'Unnamed customer')
                    )}
                  </p>
                  <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
                    {resolveAdminPackageLabel(t, {
                      planId: selectedSubscription.plan_id,
                      packageAlias: selectedSubscription.package_alias,
                      fallback: selectedSubscription.package_alias || selectedSubscription.plan_id,
                    }) || t('common.unknown')}
                  </p>
                </div>

                <dl className="grid gap-2 text-sm text-slate-600 dark:text-slate-300">
                  {[
                    [t('common.subscription', {}, 'Subscription'), t(`status.${selectedSubscription.status}`, undefined, selectedSubscription.status)],
                    [t('common.sites', {}, 'Sites'), formatInteger(selectedSubscription.site_count)],
                    [t('admin.subscriptions.snapshot_status_metric', {}, 'Usage statistics'), t(`status.${selectedSubscription.billing_snapshot_status?.status || 'unknown'}`, undefined, selectedSubscription.billing_snapshot_status?.status || 'unknown')],
                    [t('admin.period_start'), formatDate(selectedSubscription.current_period_start)],
                    [t('admin.period_end'), formatDate(selectedSubscription.current_period_end)],
                    [t('admin.usage_cost'), selectedSubscription.billing_summary?.total_cost == null ? t('common.unknown') : formatAdminCurrency(selectedSubscription.billing_summary.total_cost)],
                  ].map(([label, value]) => (
                    <div key={label} className="flex justify-between gap-4 border-b border-slate-200/70 pb-2 last:border-b-0 dark:border-slate-800">
                      <dt>{label}</dt>
                      <dd className="text-right font-semibold text-slate-950 dark:text-white">{value}</dd>
                    </div>
                  ))}
                </dl>

                <div className="flex flex-wrap gap-2">
                  <Link href={subscriptionDetailHref(selectedSubscription.subscription_id)} className="btn btn-primary btn-sm">
                    {t('admin.coverage_open_subscription_detail_action', {}, 'Inspect detail')}
                  </Link>
                  <Link href={`/admin/accounts/${selectedSubscription.account_id}`} className="btn btn-secondary btn-sm">
                    {t('admin.coverage_open_customer_action', {}, 'Open customer')}
                  </Link>
                </div>

                <details className="border-t border-slate-200/80 pt-4 text-sm dark:border-slate-800">
                  <summary className="cursor-pointer font-semibold text-slate-800 dark:text-slate-100">
                    {t('portal.support_information', {}, 'Support information')}
                  </summary>
                  <div className="mt-3 space-y-2 text-xs text-slate-500 dark:text-slate-400">
                    <BackofficeIdentifier value={selectedSubscription.subscription_id} full />
                    <BackofficeIdentifier value={selectedSubscription.account_id} full />
                    {selectedSubscription.plan_version_id ? <BackofficeIdentifier value={selectedSubscription.plan_version_id} full /> : null}
                    {selectedSubscription.billing_snapshot_status?.summary ? (
                      <p className="pt-1 leading-5">{selectedSubscription.billing_snapshot_status.summary}</p>
                    ) : null}
                  </div>
                </details>

                {selectedSubscription.covered_sites.length ? (
                  <details className="border-t border-slate-200/80 pt-4 text-sm dark:border-slate-800">
                    <summary className="cursor-pointer font-semibold text-slate-800 dark:text-slate-100">
                      {t('admin.subscriptions.covered_sites_title', {}, 'Covered sites')}
                    </summary>
                    <div className="mt-3 flex flex-col items-start gap-2">
                      {selectedSubscription.covered_sites.map((site) => (
                        <Link key={site.site_id} href={`/admin/sites/${site.site_id}`} className="text-blue-700 hover:underline dark:text-blue-300">
                          {site.name || site.site_id}
                        </Link>
                      ))}
                    </div>
                  </details>
                ) : null}

              </div>
          ) : null}
        </AdminInspectorDrawer>
      </>

      {loadedAt ? (
        <p className="text-xs text-slate-500 dark:text-slate-400">
          {t('common.updated_at', {}, 'Updated')} {formatDate(loadedAt.toISOString())}
        </p>
      ) : null}
    </BackofficePageStack>
  );
}

export default function AdminSubscriptionsPage() {
  return (
    <Suspense fallback={<LoadingFallback />}>
      <SubscriptionsContent />
    </Suspense>
  );
}
