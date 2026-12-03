'use client';
import { siteIdentity } from '@/lib/identity-display';

import React, { useState, useEffect, useRef, Suspense } from 'react';
import Link from 'next/link';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import {
  BackofficeDiagnosticNotice,
  BackofficeDisclosure,
  BackofficeLayer,
  BackofficeMetricStrip,
  BackofficePageHeader,
  BackofficePageStack,
  BackofficePrimaryPanel,
  BackofficeSectionPanel,
  BackofficeStackCard,
} from '@/components/backoffice/BackofficeScaffold';
import { AdminHelpTip } from '@/components/admin/AdminHelpTip';
import { BackofficeIdentifier } from '@/components/backoffice/BackofficeIdentifier';
import { BackofficeStatusBadge } from '@/components/backoffice/BackofficeStatusBadge';
import { AdminAuditSummaryPanel } from '@/components/admin/AdminAuditSummaryPanel';
import { AdminRouteSkeleton } from '@/components/admin/AdminRouteSkeleton';
import { LoadingFallback } from '@/components/ui/LoadingFallback';
import { ConfirmModal, Modal } from '@/components/ui/Modal';
import { useToast } from '@/components/ui/Toast';
import { useLocale } from '@/contexts/LocaleContext';
import { createApiClient } from '@/lib/api-client';
import { requireSiteDetail, type SiteOperationResult } from '@/features/admin/sites/site-operation-model';
import { useSiteOperations } from '@/features/admin/sites/site-operations';
import { SiteOperationRecovery } from '@/features/admin/sites/SiteOperationRecovery';
import { resolveAdminPackageLabel } from '@/lib/admin-plan-copy';
import { localizeAdminCommercialCopy } from '@/lib/admin-commercial-copy';
import { translateStatusLabel } from '@/lib/status-display';
import { resolveUiErrorMessage } from '@/lib/errors';
import { useAdminNavigationGuard } from '@/hooks/useAdminNavigationGuard';
import { formatAdminCurrency } from '@/lib/currency';
import {
  cn,
  formatDate,
  formatCurrency,
  formatNumber as formatInteger,
} from '@/lib/utils';
import {
  ADMIN_QUEUE_PATHNAMES,
  ADMIN_RETURN_TO_PARAM,
  buildAdminAccountDetailPathname,
  normalizeAdminAccountSiteReturnTo,
} from '@/lib/admin-return-context';

interface SiteDetail {
  site_id: string;
  account_id: string;
  site_name: string;
  site_url?: string;
  status: string;
  created_at: string;
  key_count: number;
  subscription?: {
    subscription_id: string;
    status: string;
    plan_id: string;
    plan_version_id?: string;
    current_period_start: string;
    current_period_end: string;
  };
  usage_summary?: {
    requests_total: number;
    tokens_total: number;
    cost_estimate: number;
    cost_usd: number;
    accounting_fx?: {
      usd_cny_rate?: string;
      rate_version?: string;
    };
  };
  billing_summary?: {
    total_snapshots: number;
    latest_snapshot?: {
      snapshot_id: string;
      status: string;
      cost: number;
    };
  };
  runtime_summary?: {
    total_runs: number;
    failed_runs: number;
    last_run_at?: string;
  };
  commercial_policy?: Record<string, unknown>;
  budget_state?: Record<
    string,
    {
      current_total?: number;
      limit?: number;
      grace_requests?: number;
      used_grace_requests?: number;
      remaining_grace_requests?: number;
      downgrade_policy?: Record<string, unknown>;
      over_limit?: boolean;
    }
  >;
  subscription_grace?: {
    active?: boolean;
    subscription_status?: string;
    grace_period_days?: number;
    grace_until_at?: string;
    runtime_policy_overrides?: Record<string, unknown>;
  };
  billing_reconciliation?: {
    in_sync?: boolean;
    delta_cost?: number;
  };
  related_surfaces?: {
    account_href?: string;
    subscription_href?: string;
    audit_href?: string;
  };
  commercial_follow_up?: {
    entitlement_summary?: string;
    budget_headroom_summary?: string;
    runtime_gating_summary?: string;
    next_operator_follow_up?: string;
  };
  runtime_operator_explanations?: Array<{
    state?: string;
    explain_text?: string;
    next_step_kind?: string;
    next_step_ref?: string;
  }>;
  site_relink_policy?: {
    enabled?: boolean;
    default_cooldown_days?: number;
    ownership_released_at?: string;
    cooldown_until?: string;
    cross_account_relink_ready?: boolean;
  };
}

interface SiteDetailApiPayload {
  site?: Record<string, unknown>;
  account?: Record<string, unknown>;
  site_keys?: Array<{ status?: string }>;
  subscription?: Record<string, unknown> | null;
  commercial_policy?: {
    budget_state?: SiteDetail['budget_state'];
    subscription_grace?: SiteDetail['subscription_grace'];
    policy?: Record<string, unknown>;
  };
  billing_reconciliation?: {
    reconciliation?: {
      in_sync?: boolean;
      deltas?: { cost?: number; cost_cny?: number };
    };
    snapshot?: Record<string, unknown> | null;
  };
  usage_meter?: {
    totals?: {
      requests?: number;
      tokens?: number;
      cost_usd?: number;
      cost_cny?: number;
    };
    accounting_fx?: {
      usd_cny_rate?: string;
      rate_version?: string;
    };
  };
  billing_snapshots?: { items?: Array<Record<string, unknown>> };
  runtime_diagnostics?: {
    queue?: { queued_runs?: number; latest_run_at?: string };
    callback?: { failed?: number };
  };
  related_surfaces?: SiteDetail['related_surfaces'];
  commercial_follow_up?: SiteDetail['commercial_follow_up'];
  runtime_operator_explanations?: SiteDetail['runtime_operator_explanations'];
  site_relink_policy?: SiteDetail['site_relink_policy'];
}

const siteDetailClient = createApiClient({ idempotencyPrefix: 'admin_site_detail' });

function siteRuntimeExplanationText(
  value: string,
  t: (key: string, params?: Record<string, string>, fallback?: string) => string
): string {
  const known: Record<string, [string, string]> = {
    'Current runtime summary does not surface an immediate operator-critical blocker.': ['admin.site_detail.runtime_explanation_ok', 'Current runtime summary does not surface an immediate operator-critical blocker.'],
    'Queued or backlogged runs are accumulating.': ['admin.site_detail.runtime_explanation_queued_short', 'Queued or backlogged runs are accumulating.'],
  };
  const copy = known[value];
  if (copy) return t(copy[0], {}, copy[1]);
  if (value.startsWith('Callback delivery is already degraded.')) {
    return t('admin.site_detail.runtime_explanation_callback', {}, 'Callback delivery is degraded. Start from site runtime posture before widening provider or customer support work.');
  }
  if (value.startsWith('Queued or backlogged runs are accumulating.')) {
    return t('admin.site_detail.runtime_explanation_queued', {}, 'Queued or backlogged runs are accumulating. Confirm the affected site before widening provider or model checks.');
  }
  if (value.startsWith('Recent guard events suggest')) {
    return t('admin.site_detail.runtime_explanation_guard', {}, 'Recent guard events indicate policy or throttling pressure. Check commercial entitlement and support visibility before treating this as a pure runtime failure.');
  }
  return value;
}

function SiteDetailContent() {
  const params = useParams();
  const router = useRouter();
  const searchParams = useSearchParams();
  const { t, locale } = useLocale();
  const c = (zh: string, en: string) => locale === 'zh-CN' ? zh : en;
  const toast = useToast();
  const { siteId } = params as { siteId: string };
  
  const [site, setSite] = useState<SiteDetail | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [confirmRelinkClearOpen, setConfirmRelinkClearOpen] = useState(false);
  const [pendingNavigationHref, setPendingNavigationHref] = useState('');

  const readSequenceRef = useRef(0);
  const confirmedProjectionRef = useRef<{ sequence: number; result: SiteOperationResult } | null>(null);
  const operations = useSiteOperations({
    siteId, site: site?.site_id === siteId && !error && !isLoading ? site : null,
    writeFailure: t('admin.site_confirmation.write_failed'),
    readFailure: t('admin.customer_confirmation.read_failed'),
    invalidTime: t('admin.site_confirmation.invalid_time'),
    onConfirmed: (result, action) => {
      // Only fields verified by the narrow read/write receipt change here.
      // Billing, diagnostics and other evidence retain their existing snapshot.
      confirmedProjectionRef.current = { sequence: readSequenceRef.current, result };
      setSite(current => current && current.site_id === result.site.site_id ? {
        ...current,
        status: String(result.site.status),
        ...(typeof result.site.name === 'string' ? { site_name: result.site.name || current.site_id } : {}),
        ...(result.policy ? { site_relink_policy: result.policy } : {}),
      } : current);
      toast.success(t(action === 'activate' ? 'admin.site_confirmation.active_now' : 'admin.site_detail.relink_cooldown_update_success'));
    },
  });
  const isActivatingSite = operations.busy && operations.intent?.action === 'activate';
  const isUpdatingRelinkCooldown = operations.busy && operations.intent?.action !== 'activate';
  const relinkCooldownInput = operations.input;
  const handleActivateSite = () => operations.submit('activate');
  const handleRelinkCooldownUpdate = (action: 'clear' | 'set' | 'reset') => operations.submit(action);
  const { confirmNavigation, cancelNavigation } = useAdminNavigationGuard(
    operations.inputDirty,
    (href) => setPendingNavigationHref(href),
    (href) => router.push(href),
  );

  useEffect(() => {
    const sequence = ++readSequenceRef.current;
    const loadSite = async () => {
      setIsLoading(true);
      setError(null);
      
      try {
        const payload = (await siteDetailClient.request<SiteDetailApiPayload>(
          `/api/admin/sites/${siteId}`
        )).data;
        if (sequence !== readSequenceRef.current) return;
        const rawSite = requireSiteDetail(payload, siteId);
        const siteKeys = Array.isArray(payload.site_keys) ? payload.site_keys : [];
        const rawSubscription = payload.subscription || null;
        const commercialPolicy = payload.commercial_policy || {};
        const policyBudgetState = commercialPolicy.budget_state || {};
        const subscriptionGrace = commercialPolicy.subscription_grace || {};
        const billingReconciliation = payload.billing_reconciliation || {};
        const usageTotals = payload.usage_meter?.totals || {};
        const billingItems = Array.isArray(payload.billing_snapshots?.items)
          ? payload.billing_snapshots.items
          : [];
        const latestSnapshot = billingItems[0] || payload.billing_reconciliation?.snapshot || null;
        const latestSnapshotTotals =
          latestSnapshot?.totals && typeof latestSnapshot.totals === 'object'
            ? (latestSnapshot.totals as Record<string, unknown>)
            : {};
        const normalizedSite: SiteDetail = {
          site_id: String(rawSite.site_id),
          account_id: String(rawSite.account_id || ''),
          site_name: String(rawSite.name || ''),
          site_url: typeof rawSite.site_url === 'string' ? rawSite.site_url : '',
          status: String(rawSite.status),
          created_at: String(rawSite.created_at || ''),
          key_count: siteKeys.length,
          subscription: rawSubscription
            ? {
                subscription_id: String(rawSubscription.subscription_id || ''),
                status: String(rawSubscription.status || 'unknown'),
                plan_id: String(rawSubscription.plan_id || ''),
                plan_version_id: String(rawSubscription.plan_version_id || ''),
                current_period_start: String(rawSubscription.current_period_start_at || ''),
                current_period_end: String(rawSubscription.current_period_end_at || ''),
              }
            : undefined,
          usage_summary: {
            requests_total: Number(usageTotals.requests || 0),
            tokens_total: Number(usageTotals.tokens || 0),
            cost_estimate: Number(usageTotals.cost_cny || 0),
            cost_usd: Number(usageTotals.cost_usd || 0),
            accounting_fx: payload.usage_meter?.accounting_fx,
          },
          billing_summary: {
            total_snapshots: billingItems.length,
            latest_snapshot: latestSnapshot
              ? {
                  snapshot_id: String(latestSnapshot.snapshot_id || ''),
                  status: String(latestSnapshot.status || 'unknown'),
                  cost: Number(latestSnapshotTotals.cost_cny || 0),
                }
              : undefined,
          },
          runtime_summary: {
            total_runs: Number(payload.runtime_diagnostics?.queue?.queued_runs || 0),
            failed_runs: Number(payload.runtime_diagnostics?.callback?.failed || 0),
            last_run_at: String(payload.runtime_diagnostics?.queue?.latest_run_at || ''),
          },
          commercial_policy:
            commercialPolicy && typeof commercialPolicy === 'object'
              ? commercialPolicy.policy || {}
              : {},
          budget_state:
            policyBudgetState && typeof policyBudgetState === 'object' ? policyBudgetState : {},
          subscription_grace:
            subscriptionGrace && typeof subscriptionGrace === 'object' ? subscriptionGrace : {},
          billing_reconciliation: {
            in_sync: Boolean(billingReconciliation?.reconciliation?.in_sync),
            delta_cost: Number(
              billingReconciliation?.reconciliation?.deltas?.cost_cny ||
                billingReconciliation?.reconciliation?.deltas?.cost ||
                0
            ),
          },
          related_surfaces:
            payload.related_surfaces && typeof payload.related_surfaces === 'object'
              ? payload.related_surfaces
              : {},
          commercial_follow_up:
            payload.commercial_follow_up && typeof payload.commercial_follow_up === 'object'
              ? payload.commercial_follow_up
              : {},
          runtime_operator_explanations: Array.isArray(payload.runtime_operator_explanations)
            ? payload.runtime_operator_explanations
            : [],
          site_relink_policy:
            payload.site_relink_policy && typeof payload.site_relink_policy === 'object'
              ? payload.site_relink_policy
              : {},
        };
        const confirmed = confirmedProjectionRef.current;
        if (confirmed?.sequence === sequence && confirmed.result.site.site_id === siteId) {
          normalizedSite.status = String(confirmed.result.site.status);
          if (typeof confirmed.result.site.name === 'string') normalizedSite.site_name = confirmed.result.site.name || siteId;
          if (confirmed.result.policy) normalizedSite.site_relink_policy = confirmed.result.policy;
        }
        setSite(normalizedSite);
      } catch (err) {
        if (sequence !== readSequenceRef.current) return;
        setSite(null);
        setError(resolveUiErrorMessage(err, t('error.failed_load')));
      } finally {
        if (sequence === readSequenceRef.current) setIsLoading(false);
      }
    };

    void loadSite();
    return () => { readSequenceRef.current += 1; };
  }, [reloadKey, siteId, t]);

  if (isLoading) {
    return <AdminRouteSkeleton />;
  }

  if (error) {
    return (
      <BackofficePageStack>
        <SiteOperationRecovery controller={operations} siteLabel={site?.site_name || siteId} />
        <BackofficePrimaryPanel
          eyebrow={t('admin.site_health')}
          title={t('admin.site_detail.load_error_title', undefined, 'Site detail is temporarily unavailable')}
          description={t('admin.site_detail.load_error_desc', undefined, 'Retry this bounded site read without leaving the current operator route.')}
        >
          <BackofficeDiagnosticNotice
            message={error}
            retryLabel={t('common.retry')}
            onRetry={() => setReloadKey((value) => value + 1)}
          />
        </BackofficePrimaryPanel>
      </BackofficePageStack>
    );
  }

  if (!site) {
    return (
      <div className="flex min-h-[60vh] items-center justify-center">
        <div className="text-center">
          <h2 className="text-2xl font-bold mb-4">{t('admin.site_not_found')}</h2>
          <Link href="/admin/accounts" className="text-blue-600 hover:underline">
            ← {t('common.accounts', {}, 'Accounts')}
          </Link>
        </div>
      </div>
    );
  }

  let parentAccountPathname = null;
  try {
    parentAccountPathname = buildAdminAccountDetailPathname(site.account_id);
  } catch {
    parentAccountPathname = null;
  }
  const returnTo = parentAccountPathname
    ? normalizeAdminAccountSiteReturnTo(
        searchParams.get(ADMIN_RETURN_TO_PARAM),
        {
          parentPathname: parentAccountPathname,
          fallback: ADMIN_QUEUE_PATHNAMES.accounts,
        }
      )
    : ADMIN_QUEUE_PATHNAMES.accounts;

  const subscriptionStatus = site.subscription?.status || 'inactive';
  const graceActive = Boolean(site.subscription_grace?.active);
  const runBudget = site.budget_state?.runs || {};
  const tokenBudget = site.budget_state?.tokens || {};
  const costBudget = site.budget_state?.cost || {};
  const overBudget = [runBudget, tokenBudget, costBudget].some((item) => Boolean(item.over_limit));
  const billingMismatch = Math.abs(Number(site.billing_reconciliation?.delta_cost || 0)) > 0;
  const failedRuns = site.runtime_summary?.failed_runs || 0;
  const totalRuns = site.runtime_summary?.total_runs || 0;
  const hasRuntimeRisk = failedRuns > 0;
  const hasKeyCoverageGap = site.key_count === 0;
  const hasCommercialRisk = Boolean(
    !site.subscription ||
      !['active', 'trialing'].includes(site.subscription.status) ||
      overBudget ||
      graceActive ||
      billingMismatch
  );
  const commercialReasons = [
    !site.subscription ? t('admin.site_detail.subscription_missing_desc') : !['active', 'trialing'].includes(subscriptionStatus) ? `${c('订阅', 'Subscription')}: ${translateStatusLabel(subscriptionStatus, t)}` : '',
    overBudget ? c('预算超限', 'Budget exceeded') : '',
    graceActive ? c('处于宽限期', 'Grace period active') : '',
    billingMismatch ? `${c('账单差额', 'Billing delta')}: ${formatAdminCurrency(Number(site.billing_reconciliation?.delta_cost || 0))}` : '',
  ].filter(Boolean).join(' · ');
  const isProvisioning = site.status === 'provisioning';
  const postureTone =
    site.status === 'suspended' || hasCommercialRisk || hasRuntimeRisk
      ? 'error'
      : isProvisioning || hasKeyCoverageGap
        ? 'warning'
        : 'ok';
  const postureTitle =
    site.status === 'suspended'
      ? t('admin.site_detail.suspended_title', undefined, 'Site access is suspended')
      : hasCommercialRisk
        ? t('admin.site_detail.commercial_risk_title', undefined, 'Commercial coverage needs follow-up')
        : hasRuntimeRisk
          ? t('admin.site_detail.runtime_risk_title', undefined, 'Runtime failures need follow-up')
          : isProvisioning
            ? t('admin.site_detail.provisioning_title', undefined, 'Site is provisioned but not yet active')
            : hasKeyCoverageGap
              ? t('admin.site_detail.key_gap_title', undefined, 'Site is missing active key coverage')
              : t('admin.site_detail.healthy_title', undefined, 'Site posture is stable');
  const postureDescription =
    site.status === 'suspended'
      ? t('admin.site_detail.suspended_desc', undefined, 'Commercial or support review should happen before traffic resumes for this site.')
      : hasCommercialRisk
        ? t('admin.site_detail.commercial_risk_desc', undefined, 'Commercial coverage is now the leading blocker. Confirm subscription state, budget pressure, grace, and reconciliation before treating runtime noise as primary.')
        : hasRuntimeRisk
          ? t('admin.site_detail.runtime_risk_desc', undefined, 'The site is receiving runtime traffic, but recent failures mean operator attention should start with execution diagnostics.')
          : isProvisioning
            ? t('admin.site_detail.provisioning_desc', undefined, 'The site record exists, but hosted runtime remains blocked until activation completes.')
            : hasKeyCoverageGap
              ? t('admin.site_detail.key_gap_desc', undefined, 'Traffic can only proceed after at least one active site key is issued or restored.')
              : t('admin.site_detail.healthy_desc', undefined, 'Commercial coverage, runtime signal, and key inventory are all readable from this surface.');
  const nextStep = site.status === 'suspended'
    ? {
        href: returnTo,
        label: t('admin.site_detail.open_account_action', undefined, 'Open account follow-up'),
        description: t('admin.site_detail.open_account_desc', undefined, 'Inspect the parent account before changing traffic or support posture for this site.'),
      }
      : hasCommercialRisk && site.subscription?.subscription_id
        ? {
          href: `/admin/subscriptions`,
          label: t('admin.open_coverage_action', undefined, 'Open coverage'),
          description: t('admin.site_detail.open_coverage_desc', undefined, 'Commercial status is the current blocker; keep the next step on the customer coverage surface before opening deeper subscription detail.'),
        }
      : hasRuntimeRisk
        ? {
            href: `/admin/sites/${site.site_id}`,
            label: t('admin.site_detail.inspect_site_runtime_action', undefined, 'Inspect site runtime'),
            description: t('admin.site_detail.inspect_site_runtime_desc', undefined, 'Keep the next step on the site surface first so runtime signals stay tied to the affected asset.'),
          }
        : hasKeyCoverageGap
          ? {
              href: returnTo,
              label: t('admin.site_detail.review_account_access_action', undefined, 'Review account access'),
              description: t('admin.site_detail.review_account_access_desc', undefined, 'Use the account surface to confirm support posture and site access before rotating keys.'),
            }
          : {
              href: returnTo,
              label: t('admin.site_detail.review_parent_account_action', undefined, 'Review parent account'),
              description: t('admin.site_detail.review_parent_account_desc', undefined, 'The site is stable; move up one level only if you need broader account coverage or support context.'),
            };
  const watchItems = [
    {
      label: t('admin.subscription_posture'),
      value: site.subscription
        ? translateStatusLabel(subscriptionStatus, t)
        : t('common.not_found'),
      detail: site.subscription
        ? resolveAdminPackageLabel(t, {
            planId: site.subscription.plan_id,
            fallback: site.subscription.plan_id || t('common.plan'),
          })
        : t('admin.site_detail.subscription_missing_desc', undefined, 'No active customer subscription is covering this site yet.'),
      toneClassName: !site.subscription || !['active', 'trialing'].includes(subscriptionStatus) ? 'text-red-600 dark:text-red-400' : undefined,
    },
    {
      label: t('admin.site_detail.coverage_state_label', undefined, 'Coverage state'),
      value: hasCommercialRisk
        ? t('admin.site_detail.coverage_state_commercial', undefined, 'Commercial blocker')
        : hasRuntimeRisk
          ? t('admin.site_detail.coverage_state_runtime', undefined, 'Runtime blocker')
          : hasKeyCoverageGap
            ? t('admin.site_detail.coverage_state_keys', undefined, 'Key coverage blocker')
            : t('admin.site_detail.coverage_state_ok', undefined, 'Coverage aligned'),
      detail: hasCommercialRisk
        ? site.status === 'suspended' ? commercialReasons : ''
        : hasRuntimeRisk
          ? t('admin.site_detail.coverage_state_runtime_desc', undefined, 'Commercial coverage is readable; runtime diagnostics should lead the next action.')
          : hasKeyCoverageGap
            ? t('admin.site_detail.coverage_state_keys_desc', undefined, 'Commercial and runtime coverage are readable, but no active key is available.')
            : t('admin.site_detail.coverage_state_ok_desc', undefined, 'Commercial, runtime, and key coverage are all readable from this site surface.'),
      toneClassName: hasCommercialRisk
        ? 'text-red-600 dark:text-red-400'
        : hasRuntimeRisk || hasKeyCoverageGap
          ? 'text-amber-700 dark:text-amber-300'
          : undefined,
    },
    {
      label: t('common.cost'),
      value: formatAdminCurrency(Number(costBudget.current_total || site.usage_summary?.cost_estimate || 0)),
      detail: [
        site.usage_summary?.cost_usd ? formatCurrency(site.usage_summary.cost_usd, 'USD') : '',
        billingMismatch ? t('admin.site_detail.billing_delta_desc') : '',
      ].filter(Boolean).join(' · '),
      toneClassName: billingMismatch ? 'text-amber-700 dark:text-amber-300' : undefined,
    },
  ];
  const entitlementSummary = localizeAdminCommercialCopy(site.commercial_follow_up?.entitlement_summary, t);
  const budgetHeadroomSummary = localizeAdminCommercialCopy(site.commercial_follow_up?.budget_headroom_summary, t);
  const runtimeGatingSummary = localizeAdminCommercialCopy(site.commercial_follow_up?.runtime_gating_summary, t);
  const formatUsageAgainstLimit = (
    current: number,
    limit: number,
    formatter: (value: number) => string
  ) => limit > 0
    ? `${formatter(current)} / ${formatter(limit)}`
    : t(
        'admin.site_detail.usage_without_limit',
        { used: formatter(current) },
        `Used ${formatter(current)} · limit not configured`
      );

  return (
    <BackofficePageStack>
      <BackofficePageHeader
        title={siteIdentity(site.site_name, site.site_url, site.site_id, t('admin.readability.unnamed_site'))}
        scope={site.site_url || undefined}
        description={c('查看站点覆盖、运行与归属证据。', 'Inspect site coverage, runtime and ownership evidence.')}
        primaryAction={site.status === 'provisioning' ? (
              <button
                type="button"
                onClick={handleActivateSite}
                className={cn('btn btn-primary', isActivatingSite && 'pointer-events-none opacity-50')}
                disabled={operations.locked}
              >
                {isActivatingSite
                  ? t('common.saving')
                  : t('admin.site_detail.activate_action', undefined, 'Activate site')}
              </button>
            ) : undefined}
        secondaryAction={(
          <Link href={returnTo} className="btn btn-secondary">
            {t('common.back', {}, 'Back')}
          </Link>
        )}
        summaryItems={[
          { label: t('common.keys'), value: formatInteger(site.key_count) },
          {
            label: t('admin.failed_runs'),
            value: formatInteger(failedRuns),
            toneClassName: hasRuntimeRisk ? 'text-red-600 dark:text-red-400' : undefined,
          },
          {
            label: t('admin.period_end'),
            value: site.subscription?.current_period_end
              ? formatDate(site.subscription.current_period_end)
              : t('common.not_found'),
          },
        ]}
        summaryAside={(
          <div className="flex flex-wrap items-center gap-2">
            <span data-ui="site-detail-id" className="inline-flex min-w-0 max-w-full items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400">
              <span className="shrink-0">{t('admin.site_detail.site_id_label', {}, 'Site ID')}</span>
              <BackofficeIdentifier
                value={site.site_id}
                reveal="column"
                label={t('admin.site_detail.site_id_label', {}, 'Site ID')}
              />
            </span>
            <BackofficeStatusBadge status={postureTone} label={`${c('整体', 'Overall')}: ${postureTone === 'ok' ? translateStatusLabel('ok', t) : c('需跟进', 'Needs follow-up')}`} />
            <BackofficeStatusBadge status={site.status} label={`${t('common.site')}: ${translateStatusLabel(site.status, t)}`} />
            {site.subscription ? (
              <BackofficeStatusBadge
                status={site.subscription.status}
                label={`${c('订阅', 'Subscription')}: ${translateStatusLabel(site.subscription.status, t)}`}
              />
            ) : null}
          </div>
        )}
      />
      <SiteOperationRecovery controller={operations} siteLabel={site?.site_name || siteId} />
      <BackofficeSectionPanel className="space-y-4" data-ui="site-primary-workspace">
        {site.status === 'provisioning' ? (
          <p className="rounded-2xl border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200">
            {t(
              'admin.site_detail.provisioning_warning',
              undefined,
              'This site record exists, but hosted runtime is still blocked until the site is activated.'
            )}
          </p>
        ) : null}
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <h2 className="text-lg font-semibold text-slate-950 dark:text-white">{postureTitle}</h2>
            <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">{site.status !== 'suspended' && hasCommercialRisk ? commercialReasons : postureDescription}</p>
          </div>
          <Link href={nextStep.href} className="btn btn-primary" title={nextStep.description}>{nextStep.label}</Link>
        </div>
        <dl data-ui="site-commercial-watch" className="flex flex-wrap items-start gap-x-6 gap-y-2 border-t border-slate-200 pt-4 dark:border-slate-800">
          {watchItems.map(item => <div key={item.label} className="min-w-0">
            <dt className="text-xs text-slate-500 dark:text-slate-400">{item.label}</dt>
            <dd className={cn('mt-1 text-sm font-semibold text-slate-950 dark:text-white', item.toneClassName)}>{item.value}</dd>
            {item.detail ? <dd className="mt-1 text-xs text-slate-500 dark:text-slate-400">{item.detail}</dd> : null}
          </div>)}
        </dl>
        <div className="flex flex-wrap items-center gap-3 text-sm" aria-label={t('admin.related_surfaces')}>
          {site.related_surfaces?.account_href ? <Link href={returnTo} className="text-slate-600 underline underline-offset-4 dark:text-slate-300">{t('common.account', {}, 'Customer')}</Link> : null}
          {site.related_surfaces?.subscription_href ? <Link href={site.related_surfaces.subscription_href} className="text-slate-600 underline underline-offset-4 dark:text-slate-300">{t('admin.inspect_subscription_detail', {}, 'Inspect subscription detail')}</Link> : null}
        </div>
        <div className="space-y-2 border-t border-slate-200 pt-3 dark:border-slate-800" data-ui="site-runtime-status">
          <h3 className="text-xs font-medium text-slate-500 dark:text-slate-400">{t('admin.runtime_explainability')}</h3>
          {(site.runtime_operator_explanations || []).slice(0, 3).map((item, index) => <p key={`${item.state || 'runtime'}-${index}`} className={cn('text-sm', item.state && item.state !== 'ok' ? 'text-amber-800 dark:text-amber-200' : 'text-slate-600 dark:text-slate-300')}>
            <span className="font-medium">{translateStatusLabel(item.state || 'ok', t)}</span> · {item.explain_text ? siteRuntimeExplanationText(item.explain_text, t) : t('common.not_available', {}, 'N/A')}
          </p>)}
        </div>

        <BackofficeDisclosure
          data-ui="site-relink-policy"
          open={site.status === 'archived'}
          summary={
            <span className="inline-flex min-w-0 flex-wrap items-center gap-1.5">
              <span>
                {t('admin.site_detail.relink_policy_title')}
                {' · '}
                {site.site_relink_policy?.cross_account_relink_ready
                  ? t('admin.site_detail.relink_ready')
                  : site.status === 'archived'
                    ? t('admin.site_detail.relink_cooling')
                    : t('admin.site_detail.relink_bound')}
              </span>
              <span
                data-ui="site-relink-cooldown-help"
                className="inline-flex items-center"
                onClick={(event) => {
                  event.preventDefault();
                  event.stopPropagation();
                }}
                onPointerDown={(event) => event.stopPropagation()}
              >
                <AdminHelpTip label={t('admin.site_detail.relink_policy_help_label', {}, 'About cross-account relink cooldown')}>
                  {t(
                    'admin.site_detail.relink_policy_released_desc',
                    undefined,
                    'This site has been released by its current account. Same-account reconnect remains immediate; another account can connect only after the stored cooldown expires.'
                  )}
                  <span className="mt-2 block">
                    {t(
                      'admin.site_detail.relink_policy_bound_desc',
                      undefined,
                      'This site is still bound to its current account. Elapsed time alone never permits another account to take it over.'
                    )}
                  </span>
                  <span className="mt-2 block">
                    {t(
                      'admin.site_detail.relink_unlock_at',
                      undefined,
                      'Cross-account unlock time'
                    )}
                    {': '}
                    {t(
                      'admin.site_detail.relink_unlock_hint',
                      undefined,
                      'Changing this date affects only this released site. It never changes Free entitlement or allows transfer without a verified Addon exchange.'
                    )}
                  </span>
                </AdminHelpTip>
              </span>
            </span>
          }
        >
          <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
            <div className="flex flex-wrap gap-2">
              <BackofficeStatusBadge
                status={
                  site.site_relink_policy?.cross_account_relink_ready
                    ? 'ok'
                    : site.status === 'archived'
                      ? 'pending'
                      : 'inactive'
                }
                label={
                  site.site_relink_policy?.cross_account_relink_ready
                    ? t(
                        'admin.site_detail.relink_ready',
                        undefined,
                        'Cross-account ready'
                      )
                    : site.status === 'archived'
                      ? t(
                          'admin.site_detail.relink_cooling',
                          undefined,
                          'Cooling down'
                        )
                      : t(
                          'admin.site_detail.relink_bound',
                          undefined,
                          'Bound'
                        )
                }
              />
              <BackofficeStatusBadge
                status={site.site_relink_policy?.enabled ? 'ok' : 'inactive'}
                label={
                  site.site_relink_policy?.enabled
                    ? `${site.site_relink_policy.default_cooldown_days || 90} ${t('common.days', {}, 'days')}`
                    : t(
                        'admin.site_detail.relink_disabled',
                        undefined,
                        'Cross-account disabled'
                      )
                }
              />
            </div>
          </div>
          {site.status === 'archived' &&
          site.site_relink_policy?.ownership_released_at ? (
            <div className="mt-5 grid gap-4 lg:grid-cols-[minmax(0,1fr)_auto]">
              <label className="text-sm font-medium text-gray-700 dark:text-gray-200">
                {t(
                  'admin.site_detail.relink_unlock_at',
                  undefined,
                  'Cross-account unlock time'
                )}
                <input
                  type="datetime-local"
                  className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm outline-none transition focus:border-blue-400 focus:ring-2 focus:ring-blue-100 dark:border-slate-700 dark:bg-slate-950 dark:text-white dark:focus:border-blue-500 dark:focus:ring-blue-950"
                  value={relinkCooldownInput}
                  onChange={(event) => operations.setInput(event.target.value)}
                  disabled={operations.locked}
                />
              </label>
              <div className="flex flex-wrap items-end justify-end gap-2">
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={operations.locked}
                  onClick={() => void handleRelinkCooldownUpdate('reset')}
                >
                  {t(
                    'admin.site_detail.relink_reset_default',
                    undefined,
                    'Restore default'
                  )}
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={operations.locked}
                  onClick={() => setConfirmRelinkClearOpen(true)}
                >
                  {t(
                    'admin.site_detail.relink_clear_now',
                    undefined,
                    'Allow now'
                  )}
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={operations.locked || !relinkCooldownInput}
                  onClick={() => void handleRelinkCooldownUpdate('set')}
                >
                  {isUpdatingRelinkCooldown
                    ? t('common.saving')
                    : t(
                        'admin.site_detail.relink_save_date',
                        undefined,
                        'Save unlock time'
                      )}
                </button>
              </div>
            </div>
          ) : null}
        </BackofficeDisclosure>

        <details className="border-t border-slate-200 pt-4 dark:border-slate-800">
          <summary className="cursor-pointer list-none text-sm font-medium text-slate-700 dark:text-slate-300">
            {t('admin.site_detail.audit_reveal', {}, 'Inspect audit follow-up')}
          </summary>
          <div className="mt-4">
            <AdminAuditSummaryPanel
              title={t('admin.audit_summary.site_title', {}, 'Recent audit summary for this site')}
              siteId={site.site_id}
              accountId={site.account_id}
              trailHref={site.related_surfaces?.audit_href}
            />
          </div>
        </details>
      </BackofficeSectionPanel>

      <BackofficeDisclosure
        summary={t('admin.site_detail.advanced_operational_evidence', undefined, 'Advanced site operational evidence')}
        contentClassName="space-y-6"
      >
      <BackofficeLayer
        eyebrow={t('admin.site_detail.operational_detail_eyebrow', undefined, 'Operational detail')}
        title={t('admin.site_detail.operational_detail_title', undefined, 'Inspect linked records before deeper support actions')}
        description={t('admin.site_detail.operational_detail_desc', undefined, 'Keep account subscription coverage, runtime signal, usage, and billing in separate operator sections so the next action stays explicit.')}
      />
      <div className="grid gap-6 xl:grid-cols-2">
        <BackofficeSectionPanel className="space-y-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-gray-500 dark:text-gray-400">
              {t('admin.site_detail.commercial_boundary_title', undefined, 'Coverage state')}
            </p>
            <h2 className="mt-2 text-xl font-semibold text-gray-950 dark:text-white">
              {t('admin.site_detail.coverage_panel_title', undefined, 'Commercial coverage')}
            </h2>
            <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">
              {t(
                'admin.site_detail.commercial_boundary_desc',
                undefined,
                'Use the linked account subscription truth to decide whether this site is blocked by coverage, budget pressure, grace, or billing reconciliation before taking runtime action.'
              )}
            </p>
          </div>
          {site.subscription ? (
            <>
              <BackofficeMetricStrip
                columnsClassName="md:grid-cols-3 xl:grid-cols-3"
                items={[
                  {
                    label: t('common.status'),
                    value: translateStatusLabel(site.subscription.status, t),
                    toneClassName: site.subscription.status === 'active' ? 'text-emerald-600 dark:text-emerald-300' : undefined,
                  },
                  {
                    label: t('common.plan'),
                    value: resolveAdminPackageLabel(t, {
                      planId: site.subscription.plan_id,
                      fallback: site.subscription.plan_id,
                    }),
                  },
                  {
                    label: t('admin.site_detail.coverage_reconciliation', undefined, 'Reconciliation'),
                    value: site.billing_reconciliation?.in_sync
                      ? translateStatusLabel('ok', t)
                      : translateStatusLabel('warning', t),
                    detail: site.billing_reconciliation?.delta_cost
                      ? formatAdminCurrency(Math.abs(Number(site.billing_reconciliation.delta_cost || 0)))
                      : undefined,
                  },
                ]}
              />
              <BackofficeStackCard>
                <div className="grid gap-3 md:grid-cols-3">
                  <CoverageMetric
                    label={t('billing.runs', {}, 'Runs')}
                    value={formatUsageAgainstLimit(
                      Number(runBudget.current_total || 0),
                      Number(runBudget.limit || 0),
                      formatInteger
                    )}
                  />
                  <CoverageMetric
                    label={t('common.tokens')}
                    value={formatUsageAgainstLimit(
                      Number(tokenBudget.current_total || 0),
                      Number(tokenBudget.limit || 0),
                      formatInteger
                    )}
                  />
                  <CoverageMetric
                    label={t('common.cost')}
                    value={formatUsageAgainstLimit(
                      Number(costBudget.current_total || 0),
                      Number(costBudget.limit || 0),
                      formatAdminCurrency
                    )}
                  />
                </div>
                <div className="mt-4 space-y-2 text-sm text-gray-600 dark:text-gray-300">
                  <p>
                    {graceActive
                      ? t('admin.site_detail.grace_active_desc', undefined, 'Grace is active for the current account subscription and should be treated as part of current site coverage.')
                      : t('admin.site_detail.grace_inactive_desc', undefined, 'Grace is not active for the current account subscription right now.')}
                  </p>
                  {site.subscription_grace?.grace_until_at ? (
                    <p>
                      {t('portal.usage.grace_until', {}, 'Grace until')}: {formatDate(site.subscription_grace.grace_until_at)}
                    </p>
                  ) : null}
                </div>
              </BackofficeStackCard>
              <BackofficeStackCard>
                <p className="text-sm font-medium text-gray-950 dark:text-white">
                  {t(
                    'admin.site_detail.subscription_shortcut_title',
                    undefined,
                    'Commercial follow-up stays on the current account subscription record.'
                  )}
                </p>
                <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">
                  {t(
                    'admin.site_detail.subscription_shortcut_desc',
                    undefined,
                    'Use the current follow-up action above when this site is commercially blocked. Keep this section focused on explaining why the account subscription boundary owns the next move.'
                  )}
                </p>
                <div className="mt-4 space-y-2 text-sm text-gray-600 dark:text-gray-300">
                  <p>{entitlementSummary}</p>
                  <p>{budgetHeadroomSummary}</p>
                  <p>{runtimeGatingSummary}</p>
                </div>
              </BackofficeStackCard>
            </>
          ) : (
            <BackofficeStackCard>{t('site_details.no_subscription')}</BackofficeStackCard>
          )}
        </BackofficeSectionPanel>

        <BackofficeSectionPanel className="space-y-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-gray-500 dark:text-gray-400">
              {t('admin.runtime_signal')}
            </p>
            <h2 className="mt-2 text-xl font-semibold text-gray-950 dark:text-white">
              {t('admin.site_detail.runtime_inspector_title', undefined, 'Runtime inspector')}
            </h2>
            <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">
              {t('admin.site_detail.runtime_inspector_desc', undefined, 'Keep callback failures, queued traffic, and last activity visible before moving into provider-level debugging.')
              }
            </p>
          </div>
          <BackofficeMetricStrip
            columnsClassName="md:grid-cols-3 xl:grid-cols-3"
            items={[
              { label: t('admin.total_runs'), value: formatInteger(site.runtime_summary?.total_runs || 0) },
              {
                label: t('admin.failed_runs'),
                value: formatInteger(site.runtime_summary?.failed_runs || 0),
                toneClassName: (site.runtime_summary?.failed_runs || 0) > 0 ? 'text-red-600 dark:text-red-400' : undefined,
              },
              {
                label: t('admin.last_run'),
                value: site.runtime_summary?.last_run_at ? formatDate(site.runtime_summary.last_run_at) : t('common.never'),
              },
            ]}
          />
        </BackofficeSectionPanel>

        <BackofficeSectionPanel className="space-y-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-gray-500 dark:text-gray-400">
              {t('admin.recent_usage')}
            </p>
            <h2 className="mt-2 text-xl font-semibold text-gray-950 dark:text-white">
              {t('admin.site_detail.usage_window_title', undefined, 'Usage window')}
            </h2>
            <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">
              {t('admin.site_detail.usage_window_desc', undefined, 'Check current request volume and estimated cost before deciding whether a runtime issue is isolated or systemic.')
              }
            </p>
          </div>
          <BackofficeMetricStrip
            columnsClassName="md:grid-cols-3 xl:grid-cols-3"
            items={[
              { label: t('common.requests'), value: formatInteger(site.usage_summary?.requests_total || 0) },
              { label: t('common.tokens'), value: formatInteger(site.usage_summary?.tokens_total || 0) },
              {
                label: t('admin.est_cost'),
                value: formatAdminCurrency(site.usage_summary?.cost_estimate || 0),
                detail: site.usage_summary?.cost_usd
                  ? `${formatCurrency(site.usage_summary.cost_usd, 'USD')} × ${
                      site.usage_summary.accounting_fx?.usd_cny_rate || '—'
                    } · ${site.usage_summary.accounting_fx?.rate_version || '—'}`
                  : undefined,
              },
            ]}
          />
        </BackofficeSectionPanel>

        <BackofficeSectionPanel className="space-y-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-gray-500 dark:text-gray-400">
              {t('admin.billing_summary')}
            </p>
            <h2 className="mt-2 text-xl font-semibold text-gray-950 dark:text-white">
              {t('admin.site_detail.billing_window_title', undefined, 'Billing window')}
            </h2>
            <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">
              {t('admin.site_detail.billing_window_desc', undefined, 'Billing snapshots stay secondary here; inspect them only when a commercial or reconciliation question is already explicit.')
              }
            </p>
          </div>
          <BackofficeMetricStrip
            columnsClassName="md:grid-cols-2 xl:grid-cols-2"
            items={[
              { label: t('billing.total_snapshots'), value: formatInteger(site.billing_summary?.total_snapshots || 0) },
              {
                label: t('billing.latest_snapshot'),
                value: site.billing_summary?.latest_snapshot
                  ? formatAdminCurrency(site.billing_summary.latest_snapshot.cost)
                  : t('common.not_found'),
                detail: site.billing_summary?.latest_snapshot
                  ? translateStatusLabel(site.billing_summary.latest_snapshot.status, t)
                  : undefined,
              },
            ]}
          />
        </BackofficeSectionPanel>
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        <BackofficeSectionPanel>
          <div className="border-b border-gray-200 px-6 py-5 dark:border-gray-800">
            <p className="text-xs font-medium uppercase tracking-[0.18em] text-gray-500 dark:text-gray-400">
              {t('admin.user_site_workspace_eyebrow', undefined, 'User site workspace')}
            </p>
            <h2 className="mt-2 text-xl font-semibold text-gray-950 dark:text-white">
              {t('admin.user_site_workspace_title', undefined, 'Workspace access')}
            </h2>
            <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">
              {t(
                'admin.user_site_workspace_desc',
                undefined,
                'Users access only Cloud site workspaces explicitly bound to their identity. Each binding is audited through the service API.'
              )}
            </p>
          </div>
          <div className="px-6 py-5">
            <BackofficeMetricStrip
              columnsClassName="md:grid-cols-2"
              items={[
                {
                  label: t('admin.user_site_access_scope', undefined, 'Access scope'),
                  value: t('admin.user_site_access_scope_site', undefined, 'This site'),
                },
                {
                  label: t('common.status'),
                  value: t('common.enabled', undefined, 'Enabled'),
                },
              ]}
            />
          </div>
        </BackofficeSectionPanel>
      </div>
      </BackofficeDisclosure>
      <ConfirmModal
        isOpen={Boolean(pendingNavigationHref)}
        title={t('admin.site_detail.unsaved_leave_title', undefined, 'Leave with an unsaved unlock time?')}
        message={t('admin.site_detail.unsaved_leave_desc', undefined, 'Leaving will discard this ordinary site datetime draft. A separate pending operation, if any, remains recoverable in this tab.')}
        confirmLabel={t('admin.site_detail.discard_and_leave', undefined, 'Discard and leave')}
        cancelLabel={t('common.cancel', {}, 'Cancel')}
        variant="danger"
        onClose={cancelNavigation}
        onConfirm={() => {
          const href = pendingNavigationHref;
          setPendingNavigationHref('');
          confirmNavigation(href);
        }}
      />

      <Modal
        isOpen={confirmRelinkClearOpen}
        size="xl"
        title={t('admin.site_detail.relink_clear_confirm_title')}
        closeLabel={t('common.close')}
        onClose={() => setConfirmRelinkClearOpen(false)}
        footer={(
          <>
            <button type="button" className="btn btn-secondary" onClick={() => setConfirmRelinkClearOpen(false)}>{t('common.cancel')}</button>
            <button type="button" className="btn btn-danger" onClick={() => {
              void handleRelinkCooldownUpdate('clear');
              setConfirmRelinkClearOpen(false);
            }}>{t('admin.site_detail.relink_clear_confirm_action')}</button>
          </>
        )}
      >
        <div className="space-y-4 text-sm leading-6 text-slate-600 dark:text-slate-300">
          <section className="space-y-2">
            <h3 className="font-semibold text-slate-950 dark:text-white">{t('admin.site_detail.relink_target_title')}</h3>
            <p className="break-words font-medium text-slate-950 dark:text-white">{siteIdentity(site.site_name, site.site_url, site.site_id, t('admin.readability.unnamed_site'))}</p>
            {site.site_url ? <p className="break-all">{site.site_url}</p> : null}
          </section>
          <section className="space-y-2">
            <h3 className="font-semibold text-slate-950 dark:text-white">{t('admin.site_detail.relink_effects_title')}</h3>
            <ul className="list-disc space-y-1 pl-5">
              <li>{t('admin.site_detail.relink_clear_confirm_desc')}</li>
              <li>{t('admin.site_detail.relink_clear_exchange')}</li>
            </ul>
          </section>
        </div>
      </Modal>
    </BackofficePageStack>
  );
}

function CoverageMetric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-2xl border border-slate-200/80 px-4 py-3 dark:border-slate-800">
      <p className="text-xs uppercase tracking-[0.18em] text-slate-500 dark:text-slate-400">
        {label}
      </p>
      <p className="mt-2 text-sm font-semibold text-slate-950 dark:text-white">{value}</p>
    </div>
  );
}

export default function AdminSiteDetailPage() {
  return (
    <Suspense fallback={<LoadingFallback />}>
      <SiteDetailContent />
    </Suspense>
  );
}
