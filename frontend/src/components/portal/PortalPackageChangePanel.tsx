'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { PortalStatusBadge } from '@/components/portal/PortalStatusBadge';
import type {
  Entitlements,
  PortalPlanComparisonRightKey,
  PortalPlanComparisonTier,
  PortalPlanOffer,
} from '@/lib/portal-client';
import {
  DEFAULT_PORTAL_CURRENCY,
  formatPortalCurrency,
  normalizePortalCurrency,
} from '@/lib/currency';
import type { Locale } from '@/lib/i18n';
import { portalFeedbackCopy } from '@/lib/portal-feedback-copy';
import { formatDateTime, formatNumber } from '@/lib/utils';

export type PortalPackageTier = 'free' | 'plus' | 'pro';

type TranslateFn = (key: string, params?: Record<string, string>, fallback?: string) => string;

type PortalPackageChangePanelProps = {
  t: TranslateFn;
  locale: Locale;
  currentPlanId: string;
  currentStatus: string;
  currentPeriodEnd?: string;
  currentQuota?: Entitlements['quota_summary'];
  comparisonTiers: PortalPlanComparisonTier[];
  plusOffer?: PortalPlanOffer;
  proOffer?: PortalPlanOffer;
  agencyOffer?: PortalPlanOffer;
  selectedTier: PortalPackageTier | null;
  showOnlyDifferences: boolean;
  pendingAction: string | null;
  error: string | null;
  onSelectTier: (tier: PortalPackageTier) => void;
  onShowOnlyDifferencesChange: (showOnlyDifferences: boolean) => void;
  onConfirm: () => void;
  onAgencyPurchase: (offer: PortalPlanOffer) => void;
};

type PackageChoice = {
  tier: PortalPackageTier;
  label: string;
  description: string;
  selectable: boolean;
  statusLabel?: string;
  statusTone?: string;
};

const tierRank: Record<string, number> = { free: 0, plus: 1, pro: 2, agency: 3 };
const requiredComparisonRights: PortalPlanComparisonRightKey[] = [
  'monthly_points',
  'site_limit',
  'knowledge_article_limit',
  'concurrency_limit',
  'batch_item_limit',
];

function formatOfferAmount(offer: PortalPlanOffer): string {
  return formatPortalCurrency(offer.amount, {
    from: normalizePortalCurrency(offer.currency),
    to: DEFAULT_PORTAL_CURRENCY,
  });
}

export function PortalPackageChangePanel({
  t,
  locale,
  currentPlanId,
  currentStatus,
  currentPeriodEnd,
  currentQuota,
  comparisonTiers,
  plusOffer,
  proOffer,
  agencyOffer,
  selectedTier,
  showOnlyDifferences,
  pendingAction,
  error,
  onSelectTier,
  onShowOnlyDifferencesChange,
  onConfirm,
  onAgencyPurchase,
}: PortalPackageChangePanelProps) {
  const [openedAt] = useState(() => Date.now());
  const currentRank = tierRank[currentPlanId] ?? 0;
  const comparisonByTier = new Map(
    comparisonTiers.map((tier) => [tier.tier_id, tier] as const)
  );
  const tierRightsArePublished = (tierId: PortalPackageTier) => {
    const tier = comparisonByTier.get(tierId);
    if (!tier) return false;
    const rights = tier.comparison_rights;
    return requiredComparisonRights.every((key) => {
      const right = rights[key];
      return Boolean(right && right.state !== 'unconfigured');
    });
  };
  const plusRightsArePublished = tierRightsArePublished('plus');
  const proRightsArePublished = tierRightsArePublished('pro');
  const packageChoices: PackageChoice[] = [
    {
      tier: 'free',
      label: t('portal.package.free_title', {}, 'Free'),
      description: t('portal.billing.package_included_price', {}, 'Included with the account'),
      selectable: currentRank > 0,
      statusLabel: currentPlanId === 'free'
        ? t('common.current', {}, 'Current')
        : t('common.available', {}, 'Available'),
      statusTone: currentPlanId === 'free' ? 'ok' : 'neutral',
    },
    {
      tier: 'plus',
      label: t('portal.package.plus_title', {}, 'Plus'),
      description: plusOffer && plusRightsArePublished
        ? t(
            'portal.package.paid_offer_desc',
            { amount: formatOfferAmount(plusOffer) },
            `${formatOfferAmount(plusOffer)}/month`
          )
        : t('portal.package.offer_unavailable_desc', {}, 'This package is not currently available for purchase.'),
      selectable: Boolean(plusOffer && plusRightsArePublished),
      statusLabel: currentPlanId === 'plus'
        ? currentStatus === 'trialing'
          ? t('portal.package.pro_trial_active', {}, 'Trial active')
          : t('common.current', {}, 'Current')
        : !plusOffer
          ? t('portal.package.offer_unavailable', {}, 'Unavailable')
          : !plusRightsArePublished
            ? t('portal.billing.compare_unconfigured', {}, 'To confirm')
          : undefined,
      statusTone: currentPlanId === 'plus' ? 'ok' : 'warning',
    },
    {
      tier: 'pro',
      label: t('portal.package.pro_title', {}, 'Pro'),
      description: proOffer && proRightsArePublished
        ? t(
            'portal.package.paid_offer_desc',
            { amount: formatOfferAmount(proOffer) },
            `${formatOfferAmount(proOffer)}/month`
          )
        : t('portal.package.offer_unavailable_desc', {}, 'This package is not currently available for purchase.'),
      selectable: Boolean(proOffer && proRightsArePublished),
      statusLabel: currentPlanId === 'pro'
        ? currentStatus === 'trialing'
          ? t('portal.package.pro_trial_active', {}, 'Trial active')
          : t('common.current', {}, 'Current')
        : !proOffer
          ? t('portal.package.offer_unavailable', {}, 'Unavailable')
          : !proRightsArePublished
            ? t('portal.billing.compare_unconfigured', {}, 'To confirm')
          : undefined,
      statusTone: currentPlanId === 'pro' ? 'ok' : 'warning',
    },
  ];
  const selectedChoice = packageChoices.find((choice) => choice.tier === selectedTier) || null;
  const selectedComparison = selectedTier ? comparisonByTier.get(selectedTier) || null : null;
  const currentComparison = comparisonByTier.get(currentPlanId as PortalPackageTier) || null;
  const currentChoiceLabel = currentComparison?.label
    || (currentPlanId ? `${currentPlanId.charAt(0).toUpperCase()}${currentPlanId.slice(1)}` : '')
    || t('portal.home.package_pending_label', {}, 'To confirm');
  const comparisonRows = [
    { key: 'monthly_points', label: t('portal.billing.compare_monthly_points', {}, 'Monthly package AI credits') },
    { key: 'site_limit', label: t('portal.billing.compare_site_limit', {}, 'Active sites') },
    { key: 'knowledge_article_limit', label: t('portal.billing.compare_knowledge_limit', {}, 'Text knowledge capacity') },
    { key: 'concurrency_limit', label: t('portal.billing.compare_concurrency_limit', {}, 'Active runs') },
    { key: 'batch_item_limit', label: t('portal.billing.compare_batch_limit', {}, 'Batch size') },
  ] as const;
  const comparisonRightSignature = (
    tier: PortalPlanComparisonTier,
    key: PortalPlanComparisonRightKey,
  ) => {
    const right = tier.comparison_rights[key];
    return `${right.state}:${right.value ?? ''}`;
  };
  const hasIdenticalComparisonRows = comparisonTiers.length >= 2 && comparisonRows.some((row) => (
    new Set(comparisonTiers.map((tier) => comparisonRightSignature(tier, row.key))).size === 1
  ));
  const effectiveShowOnlyDifferences = showOnlyDifferences && hasIdenticalComparisonRows;
  useEffect(() => {
    if (showOnlyDifferences && !hasIdenticalComparisonRows) {
      onShowOnlyDifferencesChange(false);
    }
  }, [hasIdenticalComparisonRows, onShowOnlyDifferencesChange, showOnlyDifferences]);
  const visibleComparisonRows = effectiveShowOnlyDifferences
    ? comparisonRows.filter((row) => (
        new Set(comparisonTiers.map((tier) => comparisonRightSignature(tier, row.key))).size > 1
      ))
    : comparisonRows;
  const formatComparisonRight = (
    tier: PortalPlanComparisonTier,
    key: PortalPlanComparisonRightKey,
  ) => {
    const right = tier.comparison_rights[key];
    if (right.state === 'unlimited') {
      return { label: t('common.unlimited', {}, 'Unlimited'), state: right.state };
    }
    if (right.state === 'not_included') {
      return { label: t('portal.billing.compare_not_included', {}, 'Not included'), state: right.state };
    }
    if (right.state === 'unconfigured') {
      return { label: t('portal.billing.compare_unconfigured', {}, 'To confirm'), state: right.state };
    }
    return { label: formatNumber(right.value || 0), state: right.state };
  };
  const isAgency = currentPlanId === 'agency';
  const activeSitesQuota = currentQuota?.resource_limits?.find((metric) => metric.key === 'active_sites');
  const formatCurrentLimit = (limit: number | undefined, unlimited = false) => {
    if (unlimited) return t('common.unlimited', {}, 'Unlimited');
    return typeof limit === 'number' && Number.isFinite(limit) && limit >= 0
      ? formatNumber(limit)
      : t('portal.billing.compare_unconfigured', {}, 'To confirm');
  };
  const agencyLimits = [
    { ...comparisonRows[0], current: formatCurrentLimit(currentQuota?.ai_credits?.package_limit, currentQuota?.ai_credits?.unlimited) },
    { ...comparisonRows[1], current: formatCurrentLimit(activeSitesQuota?.limit, activeSitesQuota?.unlimited) },
  ];
  const agencyDowngradeDate = isAgency && selectedTier && currentPeriodEnd && Date.parse(currentPeriodEnd) > openedAt
    ? formatDateTime(currentPeriodEnd, locale)
    : '';
  const hasUnconfiguredRights = comparisonTiers.some((tier) => (
    Object.values(tier.comparison_rights).some((right) => right.state === 'unconfigured')
  ));
  const selectedOffer = selectedTier === 'plus' ? plusOffer : selectedTier === 'pro' ? proOffer : null;
  const selectedTierRightsArePublished = selectedTier
    ? tierRightsArePublished(selectedTier)
    : false;
  const selectedAmount = selectedOffer ? formatOfferAmount(selectedOffer) : '';
  const actionLabel = selectedTier === 'free'
    ? t('portal.package.schedule_free_downgrade', {}, 'Switch to Free at period end')
    : selectedTier === 'plus' || selectedTier === 'pro'
      ? currentPlanId === selectedTier
        ? t('portal.billing.package_renew_price_action', { amount: selectedAmount }, `Renew ${selectedAmount}`)
        : currentRank > tierRank[selectedTier]
          ? t('portal.package.schedule_paid_downgrade', {}, 'Use next period')
          : t('portal.billing.package_pay_price_action', { amount: selectedAmount }, `Pay ${selectedAmount}`)
      : t('portal.billing.package_select_action', {}, 'Select a package');
  const changeDetail = !selectedTier
    ? ''
    : selectedTier === currentPlanId
      ? t('portal.billing.package_renew_effective', {}, 'Adds another 30-day package period after payment confirmation.')
      : currentRank > tierRank[selectedTier]
        ? t('portal.billing.package_downgrade_effective', {}, 'The lower package takes effect after the current period ends.')
        : t('portal.billing.package_upgrade_effective', {}, 'The new 30-day package takes effect after payment confirmation.');
  const selectionDisabled = pendingAction !== null
    || !selectedChoice
    || !selectedChoice.selectable
    || (selectedTier !== 'free' && (!selectedOffer || !selectedTierRightsArePublished));

  return (
    <>
      {isAgency ? (
        <section className="mb-4 rounded-xl border border-slate-200 px-4 py-3 text-sm dark:border-slate-800" data-portal-package="current-agency">
          <p className="font-semibold text-slate-950 dark:text-white">
            {t('portal.current_subscription_label', {}, 'Current package')}: {currentChoiceLabel}
          </p>
          <dl className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-slate-600 dark:text-slate-300">
            {agencyLimits.map(({ key, label, current }) => (
              <div key={key} className="flex gap-1"><dt>{label}:</dt><dd className="font-medium">{current}</dd></div>
            ))}
          </dl>
          <p className="mt-2 text-slate-600 dark:text-slate-300">
            {t('portal.billing.package_downgrade_effective', {}, 'The lower package takes effect after the current period ends.')}
          </p>
        </section>
      ) : null}
      <div
        className="grid gap-2.5 sm:grid-cols-3"
        role="radiogroup"
        aria-label={t('portal.billing.package_dialog_title', {}, 'Choose a package')}
      >
        {packageChoices.map((choice) => {
          const selected = selectedTier === choice.tier;
          const isCurrent = currentPlanId === choice.tier;
          const selectLabel = t(
            'portal.billing.package_select_tier',
            { tier: choice.label },
            `Select ${choice.label}`
          );
          return (
            <div
              key={choice.tier}
              className={`flex min-h-32 flex-col rounded-[18px] border-2 bg-white p-1 transition-colors dark:bg-slate-950 ${
                selected
                  ? 'border-[#0071e3] dark:border-[#2997ff]'
                  : 'border-slate-200 dark:border-slate-800'
              }`}
            >
              <button
                type="button"
                role="radio"
                aria-checked={selected}
                disabled={!choice.selectable || pendingAction !== null}
                className="flex flex-1 flex-col items-start rounded-[14px] px-3 py-2.5 text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-[#0071e3] focus-visible:ring-offset-2 disabled:cursor-default disabled:opacity-100 dark:focus-visible:ring-[#2997ff] dark:focus-visible:ring-offset-slate-950"
                onClick={() => onSelectTier(choice.tier)}
                data-portal-package-card={choice.tier}
              >
                <span className="text-base font-semibold text-slate-950 dark:text-white">{choice.label}</span>
                <span className="mt-2 text-sm leading-6 text-slate-600 dark:text-slate-300">{choice.description}</span>
                {choice.statusLabel && !(isAgency && choice.selectable) ? (
                  <PortalStatusBadge
                    status={choice.statusTone || 'neutral'}
                    label={choice.statusLabel}
                    className="mt-4 normal-case tracking-normal"
                  />
                ) : null}
                <span className="mt-auto flex w-full pt-3">
                  {choice.selectable ? (
                    <span
                      className={`inline-flex min-h-9 w-full items-center justify-center rounded-full border px-3 text-sm font-semibold transition-colors ${
                        selected
                          ? 'border-[#0071e3] bg-[#0071e3] text-white dark:border-[#2997ff] dark:bg-[#2997ff]'
                          : 'border-slate-200 bg-slate-50 text-slate-600 hover:border-slate-300 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 dark:hover:border-slate-600'
                      }`}
                      data-portal-package-select={choice.tier}
                    >
                      {selected
                        ? t('portal.billing.selected_target_package', {}, 'Selected')
                        : isAgency
                          ? portalFeedbackCopy[locale].agencyDowngrade
                          : selectLabel}
                    </span>
                  ) : isCurrent ? (
                    <span
                      className="inline-flex min-h-9 w-full items-center justify-center rounded-full border border-transparent bg-transparent text-sm font-medium text-slate-400 dark:text-slate-500"
                      data-portal-package-select="current"
                    >
                      {t('common.current', {}, 'Current')}
                    </span>
                  ) : (
                    <span
                      className="inline-flex min-h-9 w-full items-center justify-center rounded-full border border-dashed border-slate-200 text-sm font-medium text-slate-400 dark:border-slate-700 dark:text-slate-500"
                      data-portal-package-select="unavailable"
                    >
                      {choice.statusLabel || t('portal.package.offer_unavailable', {}, 'Unavailable')}
                    </span>
                  )}
                </span>
              </button>
            </div>
          );
        })}
      </div>

      <section className="mt-4" aria-labelledby="portal-package-comparison-title">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h3 id="portal-package-comparison-title" className="text-base font-semibold text-slate-950 dark:text-white">
              {t('portal.billing.package_comparison_title', {}, 'Compare package rights')}
            </h3>
            <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
              {t('portal.billing.package_comparison_desc', {}, 'Compare the customer-visible limits that change between packages.')}
            </p>
          </div>
          {hasIdenticalComparisonRows ? (
            <label className="inline-flex min-h-11 items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
              <input
                type="checkbox"
                checked={effectiveShowOnlyDifferences}
                onChange={(event) => onShowOnlyDifferencesChange(event.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-[#0066cc] focus:ring-[#0071e3]"
                data-portal-package="only-differences"
              />
              {t('portal.billing.package_only_differences', {}, 'Only show differences')}
            </label>
          ) : null}
        </div>
        {comparisonTiers.length > 0 ? (
          <div className="mt-3 rounded-[18px] border border-slate-200 dark:border-slate-800" data-portal-billing="package-comparison-table">
            <table className="w-full table-fixed border-collapse text-sm">
              <thead className="bg-[#f5f5f7] dark:bg-slate-900/70">
                <tr>
                  <th scope="col" className="px-2.5 py-2.5 text-left font-semibold text-slate-600 break-words dark:text-slate-300">
                    {t('portal.billing.package_comparison_right_label', {}, 'Right')}
                  </th>
                  {comparisonTiers.map((tier) => (
                    <th
                      key={tier.tier_id}
                      scope="col"
                      className={`px-2.5 py-2.5 text-right font-semibold break-words ${
                        selectedTier === tier.tier_id
                          ? 'bg-blue-50 text-[#0066cc] dark:bg-blue-950/25 dark:text-[#2997ff]'
                          : 'text-slate-950 dark:text-white'
                      }`}
                    >
                      <span>{tier.label}</span>
                      {currentPlanId === tier.tier_id ? (
                        <span className="ml-2 text-xs font-medium text-slate-500 dark:text-slate-400">
                          {t('common.current', {}, 'Current')}
                        </span>
                      ) : null}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 bg-white dark:divide-slate-800 dark:bg-slate-950">
                {visibleComparisonRows.map((row) => (
                  <tr key={row.key}>
                    <th scope="row" className="px-2.5 py-2.5 text-left font-medium text-slate-600 break-words dark:text-slate-300">
                      {row.label}
                    </th>
                    {comparisonTiers.map((tier) => {
                      const right = formatComparisonRight(tier, row.key);
                      return (
                        <td
                          key={tier.tier_id}
                          data-comparison-state={right.state}
                          className={`px-2.5 py-2.5 text-right font-semibold break-words ${
                          selectedTier === tier.tier_id
                            ? 'bg-blue-50/70 text-slate-950 dark:bg-blue-950/20 dark:text-white'
                            : right.state === 'unconfigured'
                              ? 'text-amber-700 dark:text-amber-300'
                              : 'text-slate-700 dark:text-slate-200'
                          }`}
                        >
                          {right.label}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
            {hasUnconfiguredRights ? (
              <p className="border-t border-amber-200 bg-amber-50 px-4 py-3 text-xs leading-5 text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/20 dark:text-amber-200">
                {t(
                  'portal.billing.compare_unconfigured_desc',
                  {},
                  'To confirm means the published package does not currently define this right. Confirm it before purchase.'
                )}
              </p>
            ) : null}
          </div>
        ) : (
          <div className="mt-3 rounded-xl border border-slate-200 px-4 py-4 text-sm text-slate-600 dark:border-slate-800 dark:text-slate-300">
            {t('portal.billing.package_comparison_unavailable', {}, 'Package rights comparison is temporarily unavailable.')}
          </div>
        )}
      </section>
      <div
        className={`mt-4 flex flex-col gap-4 rounded-[18px] border p-4 sm:flex-row sm:items-center sm:justify-between ${
          selectedChoice
            ? 'border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-950'
            : 'border-slate-200/80 bg-slate-50/70 dark:border-slate-800 dark:bg-slate-900/40'
        }`}
        data-portal-package="confirm-bar"
        data-portal-package-confirm={selectedChoice ? 'ready' : 'idle'}
      >
        <div>
          <p className={`text-sm ${selectedChoice ? 'font-semibold text-slate-950 dark:text-white' : 'font-medium text-slate-500 dark:text-slate-400'}`}>
            {selectedChoice
              ? t(
                  'portal.billing.package_change_path',
                  { from: currentChoiceLabel, to: selectedChoice.label },
                  `${currentChoiceLabel} to ${selectedChoice.label}`
                )
              : t('portal.billing.package_select_hint', {}, 'Select a package above to continue.')}
          </p>
          {selectedComparison || (isAgency && selectedChoice) ? (
            <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
              {changeDetail}{agencyDowngradeDate ? ` (${agencyDowngradeDate})` : ''}
            </p>
          ) : null}
          {isAgency && selectedComparison ? (
            <dl className="mt-2 space-y-0.5 text-sm text-slate-600 dark:text-slate-300" data-portal-package="agency-limit-changes">
              {agencyLimits.map(({ key, label, current }) => (
                <div key={key} className="flex flex-wrap gap-x-1">
                  <dt>{label}:</dt>
                  <dd>{current} → <strong>{formatComparisonRight(selectedComparison, key).label}</strong></dd>
                </div>
              ))}
            </dl>
          ) : null}
        </div>
        <button
          type="button"
          className="btn btn-primary shrink-0 whitespace-nowrap"
          disabled={selectionDisabled}
          onClick={onConfirm}
          data-portal-package="confirm"
        >
          {pendingAction
            ? t('common.saving', {}, 'Saving...')
            : selectedChoice
              ? actionLabel
              : t('portal.billing.package_confirm_continue', {}, 'Confirm and continue')}
        </button>
      </div>
      <div className="mt-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs leading-5 text-slate-600 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-300">
        <p>
          {t(
            'portal.billing.purchase_readiness_notice',
            {},
            'Payment is available only for a currently published offer. Package access changes only after payment confirmation.'
          )}
        </p>
        <p className="mt-2 flex flex-wrap gap-x-3 gap-y-1">
          <Link href="/terms" className="font-semibold text-[#0066cc] hover:underline dark:text-[#2997ff]">
            {t('auth.terms_link', {}, 'Terms')}
          </Link>
          <Link href="/privacy" className="font-semibold text-[#0066cc] hover:underline dark:text-[#2997ff]">
            {t('auth.privacy_link', {}, 'Privacy')}
          </Link>
        </p>
      </div>

      <details
        className="mt-5 rounded-[18px] border border-slate-200 bg-white open:bg-white dark:border-slate-800 dark:bg-slate-950"
        data-portal-package="agency-quote"
      >
        <summary className="cursor-pointer list-none px-4 py-3 text-sm font-medium text-slate-600 marker:content-none dark:text-slate-300 [&::-webkit-details-marker]:hidden">
          <span className="inline-flex items-center gap-2">
            <span aria-hidden="true" className="text-slate-400">▸</span>
            {isAgency
              ? t('portal.package.agency_title', {}, 'Agency')
              : t('portal.billing.agency_separate_title', {}, 'Need more capacity?')}
          </span>
        </summary>
        <div className="flex flex-col gap-4 border-t border-slate-200 px-4 py-4 dark:border-slate-800 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm leading-6 text-slate-600 dark:text-slate-300">
            {agencyOffer
              ? t(
                  'portal.billing.agency_quote_ready_desc',
                  { amount: formatOfferAmount(agencyOffer) },
                  `Your Agency quote is ready at ${formatOfferAmount(agencyOffer)}/month.`
                )
              : t('portal.package.agency_desc', {}, 'Custom high-volume coverage. Submit a request for a time-limited quote and approved trial.')}
          </p>
          {agencyOffer ? (
            <button
              type="button"
              className="btn btn-secondary shrink-0 whitespace-nowrap"
              disabled={pendingAction !== null}
              onClick={() => onAgencyPurchase(agencyOffer)}
            >
              {pendingAction === 'order:agency'
                ? t('common.saving', {}, 'Saving...')
                : t('portal.package.buy_agency_quote', {}, 'Pay Agency quote')}
            </button>
          ) : (
            <Link href="/portal/support?new=1&topic=billing" className="btn btn-secondary shrink-0 whitespace-nowrap">
              {t('portal.package.request_agency_quote', {}, 'Request Agency quote')}
            </Link>
          )}
        </div>
      </details>

      {error ? (
        <div className="mt-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700 dark:border-red-900/60 dark:bg-red-950/25 dark:text-red-200">
          {error}
        </div>
      ) : null}
    </>
  );
}
