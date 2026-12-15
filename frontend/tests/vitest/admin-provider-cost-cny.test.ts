import { describe, expect, it } from 'vitest';
import { readProviderCostCny } from '@/features/admin/provider-cost-cny';

const sample = { amount: 0.00182, status: 'complete', known_count: 1, unknown_count: 0,
  legacy_missing_snapshot_count: 0 };

describe('Admin recorded CNY evidence', () => {
  it.each([0, 0.00182, 0.001966, 4e-8, 1e-9])('keeps exact evidence for %s', (amount) => {
    const row = { ...sample, amount };
    expect(readProviderCostCny(row, 1)).toEqual(row);
  });

  it.each([
    [0, { amount: null, status: 'no_samples', known_count: 0, unknown_count: 0, legacy_missing_snapshot_count: 0 }],
    [1, { amount: null, status: 'unknown', known_count: 0, unknown_count: 1, legacy_missing_snapshot_count: 1 }],
    [6, { amount: 0.00378604, status: 'partial', known_count: 4, unknown_count: 2, legacy_missing_snapshot_count: 1 }],
    [2, { amount: 0, status: 'partial', known_count: 1, unknown_count: 1, legacy_missing_snapshot_count: 0 }],
  ])('keeps no calls, unknown, and a known subtotal distinct (%s calls)', (count, row) => {
    expect(readProviderCostCny(row, count)).toEqual(row);
  });

  it.each([
    undefined, [], { ...sample, amount: '0' }, { ...sample, amount: null },
    { ...sample, amount: NaN }, { ...sample, amount: -1 }, { ...sample, amount: 1e-10 },
    { ...sample, amount: 0, status: 'unknown' }, { ...sample, amount: 0, status: 'partial' },
    { ...sample, known_count: 0.5 }, { ...sample, known_count: 2 },
    { ...sample, legacy_missing_snapshot_count: 1 },
  ])('does not report missing, bad amounts, or contradictory counts as free: %j', (row) => {
    expect(readProviderCostCny(row, 1)).toBeNull();
  });

  it('does not infer an empty sample count from an old or malformed response', () => {
    expect(readProviderCostCny(sample, undefined)).toBeNull();
    expect(readProviderCostCny(sample, '1')).toBeNull();
  });
});
