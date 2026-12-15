'use client';

import { useLocale } from '@/contexts/LocaleContext';
import type { MeterCostCny } from '@/features/admin/provider-cost-cny';
import { formatCnyCost } from '@/lib/currency';

export function AdminProviderCostCny({ cost }: { cost: MeterCostCny | null }) {
  const { t } = useLocale();
  const label = !cost || (cost.status === 'coverage_unavailable' && cost.amount === null) ? t('admin.provider_cost_cny.unavailable')
    : cost.status === 'no_samples' ? t('admin.provider_cost_cny.no_samples')
      : cost.status === 'unknown' ? t('admin.provider_cost_cny.unknown')
        : cost.status === 'partial' || cost.status === 'coverage_unavailable' ? t('admin.provider_cost_cny.subtotal', { amount: formatCnyCost(cost.amount) })
          : formatCnyCost(cost.amount);
  return <div data-ui="provider-cost-cny" className="tabular-nums">
    <span>{label}</span>
    {cost && (cost.status === 'coverage_unavailable' || cost.unknown_count > 0) ? (
      <span className="block text-xs text-slate-600 dark:text-slate-300">
        {cost.status !== 'coverage_unavailable' ? t('admin.provider_cost_cny.coverage', { known: String(cost.known_count), total: String(cost.known_count + cost.unknown_count) }) : null}
        {cost.legacy_missing_snapshot_count > 0 ? `${cost.status === 'coverage_unavailable' ? '' : ' · '}${t('admin.provider_cost_cny.legacy_gap', { count: String(cost.legacy_missing_snapshot_count) })}` : null}
      </span>
    ) : null}
  </div>;
}
