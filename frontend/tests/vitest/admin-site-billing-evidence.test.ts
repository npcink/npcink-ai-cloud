import { describe, expect, it } from 'vitest';
import { readSiteBillingEvidence } from '@/features/admin/sites/site-billing-evidence';

const siteId = 'site_alpha';
const scope = { site_id: siteId, subscription_id: 'sub_a', period_start_at: '2026-12-01T00:00:00.123451+00:00',
  period_end_at: '2027-01-01T00:00:00Z' };
const totals = { runs: 1, tokens_total: 4400, requests: 999, tokens: 999, cost: 50, cost_cny: 7.201820001,
  cost_cny_known_count: 3, cost_cny_unknown_count: 1, cost_cny_snapshot_missing_count: 1 };
const fixture = () => {
  const snapshot = { ...scope, snapshot_id: 'current', currency: 'CNY', totals: { cost_cny: 7.19901 } };
  return {
    subscription: { subscription_id: 'sub_a', current_period_start_at: '2026-12-01T00:00:00.123451Z', current_period_end_at: scope.period_end_at },
    usage_meter: { ...scope, totals: { ...totals } },
    billing_snapshots: { site_id: siteId, items: [{ ...snapshot, subscription_id: 'sub_old', snapshot_id: 'older' }, snapshot] },
    billing_reconciliation: { ...scope, snapshot, reconciliation: { in_sync: false, snapshot_present: true,
      deltas: { cost: 2, cost_cny: 0.00281 } } },
  };
};

describe('Admin site billing evidence', () => {
  it('uses the single scoped ledger; latest history is not the current snapshot', () => {
    expect(readSiteBillingEvidence(siteId, fixture())).toEqual({
      cost: { amount: 7.201820001, status: 'partial', known_count: 3, unknown_count: 1, legacy_missing_snapshot_count: 1 },
      runs: 1, tokens: 4400, snapshotCount: 2, latestSnapshotScope: 'historical', state: 'mismatch', deltaCny: 0.00281,
    });
  });

  it.each([{ site_id: 'other' }, { subscription_id: 'old' }, { period_start_at: '2026-12-01T00:00:00.123452Z' },
    { period_end_at: 'bad' }, { period_start_at: undefined }])('does not trust meter from a different or unknown window: %j', patch => {
    const value = fixture(); Object.assign(value.usage_meter, patch);
    expect(readSiteBillingEvidence(siteId, value)).toMatchObject({ cost: null, runs: null, tokens: null, deltaCny: null });
  });

  it('keeps a valid site rolling window without inventing a subscription or a snapshot comparison', () => {
    const value = fixture();
    expect(readSiteBillingEvidence(siteId, { usage_meter: { ...value.usage_meter, subscription_id: '' } })).toMatchObject({
      cost: { amount: 7.201820001 }, runs: 1, tokens: 4400, state: 'unavailable', deltaCny: null,
    });
    expect(readSiteBillingEvidence(siteId, { usage_meter: { ...value.usage_meter, subscription_id: '', totals: { requests: 5, tokens: 8 } } })).toMatchObject({
      cost: null, runs: 0, tokens: 0,
    });
  });

  it.each([[true, false], [false, true], [true, true]])('uses the scoped effective server period with nullable subscription endpoints (%s / %s)', (missingStart, missingEnd) => {
    const value = fixture();
    const subscription = { ...value.subscription,
      current_period_start_at: missingStart ? null : value.subscription.current_period_start_at,
      current_period_end_at: missingEnd ? null : value.subscription.current_period_end_at };
    value.billing_snapshots.items.reverse();
    value.billing_reconciliation.reconciliation.in_sync = true;
    expect(readSiteBillingEvidence(siteId, { ...value, subscription })).toMatchObject({
      cost: { amount: 7.201820001 }, runs: 1, tokens: 4400, state: 'matched', latestSnapshotScope: 'current',
    });
    value.usage_meter.period_end_at = '2027-01-02T00:00:00Z';
    expect(readSiteBillingEvidence(siteId, { ...value, subscription: { ...subscription, current_period_end_at: scope.period_end_at } }))
      .toMatchObject({ cost: null, runs: null, tokens: null });
  });

  it('does not classify a same-subscription snapshot as historical when the effective period is unproven', () => {
    const value = fixture(); value.billing_snapshots.items.reverse();
    expect(readSiteBillingEvidence(siteId, { ...value, usage_meter: null,
      subscription: { ...value.subscription, current_period_start_at: null } })).toMatchObject({
      cost: null, latestSnapshotScope: null, state: 'unavailable',
    });
    expect(readSiteBillingEvidence(siteId, { ...value, usage_meter: { ...value.usage_meter, totals: { runs: null, tokens_total: '0' } } }))
      .toMatchObject({ runs: null, tokens: null });
  });

  it.each([undefined, 0, '0.00281', NaN])('does not borrow USD or lose a non-monetary mismatch (%s)', cost_cny => {
    const value = fixture();
    const result = value.billing_reconciliation.reconciliation;
    Object.assign(result.deltas, { cost_cny, tokens_total: 900 });
    expect(readSiteBillingEvidence(siteId, value)).toMatchObject({ state: 'mismatch', deltaCny: null });
  });

  it.each([{}, { cost_cny: 0 }])('does not use a sparse or placeholder historical amount as a priced operand (%j)', snapshotTotals => {
    const value = fixture(); Object.assign(value.billing_reconciliation.snapshot, { totals: snapshotTotals });
    expect(readSiteBillingEvidence(siteId, value)).toMatchObject({ state: 'mismatch', deltaCny: null });
  });

  it('distinguishes confirmed, missing, and unusable current reconciliation without displaying snapshot money', () => {
    const value = fixture();
    value.billing_reconciliation.reconciliation.in_sync = true;
    expect(readSiteBillingEvidence(siteId, value)).toMatchObject({ state: 'matched', deltaCny: null });
    expect(readSiteBillingEvidence(siteId, { ...value, billing_reconciliation: { ...value.billing_reconciliation, site_id: 'other' } })).toMatchObject({ state: 'unavailable' });
    expect(readSiteBillingEvidence(siteId, { ...value, billing_reconciliation: { ...value.billing_reconciliation,
      snapshot: { ...value.billing_reconciliation.snapshot, subscription_id: 'old' } } })).toMatchObject({ state: 'unavailable' });
    expect(readSiteBillingEvidence(siteId, { ...value, billing_reconciliation: { ...value.billing_reconciliation, snapshot: null,
      reconciliation: { snapshot_present: false, in_sync: false, deltas: { cost_cny: 7.2 } } } })).toMatchObject({ state: 'missing', deltaCny: null });
  });
});
