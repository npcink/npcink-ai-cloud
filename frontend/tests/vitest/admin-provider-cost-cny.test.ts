import { describe, expect, it } from 'vitest';
import { readMeterCostCny, readProviderCostCny } from '@/features/admin/provider-cost-cny';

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


describe('Admin ledger CNY evidence', () => {
  it.each([
    [7.2, 1, 0, 0, 'complete', 7.2],
    [0, 0, 1, 1, 'unknown', null],
    [0.00182, 1, 0, 0, 'complete', 0.00182],
    [1e-9, 1, 0, 0, 'complete', 1e-9],
    [0, 1, 0, 0, 'complete', 0],
    [0, 0, 1, 0, 'unknown', null],
    [0.00182, 1, 1, 0, 'partial', 0.00182],
    [7.201820001, 3, 1, 1, 'partial', 7.201820001],
    [0, 0, 0, 0, 'no_samples', null],
    [0, 1, 1, 0, 'partial', 0],
  ])('reads subtotal %s with coverage %s known / %s unknown / %s missing legacy', (cost, known, unknown, missing, status, amount) => {
    const totals = { cost_cny: cost, cost_cny_known_count: known, cost_cny_unknown_count: unknown,
      cost_cny_snapshot_missing_count: missing, provider_calls: 99, cost: 78 };
    expect(readMeterCostCny(totals)).toEqual({ amount, status, known_count: known,
      unknown_count: unknown, legacy_missing_snapshot_count: missing });
  });

  it.each([[18.42, 18.42], [1e-9, 1e-9], [0, null], [1e-10, null]])(
    'keeps a legacy gap without inventing coverage or interpreting an old placeholder (%s)', (recorded, amount) => {
      expect(readMeterCostCny({ cost_cny: recorded, cost_cny_snapshot_missing_count: 2 })).toEqual({
        amount, status: 'coverage_unavailable', legacy_missing_snapshot_count: 2,
      });
    },
  );

  const noSamples = { cost_cny: 0, cost_cny_known_count: 0, cost_cny_unknown_count: 0, cost_cny_snapshot_missing_count: 0 };
  it.each([
    { cost_cny_known_count: undefined }, { cost_cny_unknown_count: undefined }, { cost_cny_snapshot_missing_count: undefined },
    { cost_cny_known_count: -1 }, { cost_cny_unknown_count: '0' }, { cost_cny_snapshot_missing_count: 1 },
    { cost_cny: 1 }, { cost_cny: null }, { cost_cny: NaN }, { cost_cny: undefined },
    { cost_cny: 1e-10, cost_cny_known_count: 1 },
    { cost_cny_known_count: Number.MAX_SAFE_INTEGER, cost_cny_unknown_count: 1 },
  ])('does not trust missing, damaged or contradictory ledger evidence: %j', (damage) => {
    expect(readMeterCostCny({ ...noSamples, ...damage })).toBeNull();
  });
});
