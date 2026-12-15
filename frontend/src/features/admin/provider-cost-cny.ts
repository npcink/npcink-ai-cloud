export type ProviderCostCny = {
  amount: number | null;
  status: 'complete' | 'partial' | 'unknown' | 'no_samples';
  known_count: number;
  unknown_count: number;
  legacy_missing_snapshot_count: number;
};

export type MeterCostCny = ProviderCostCny | {
  amount: number | null;
  status: 'coverage_unavailable';
  legacy_missing_snapshot_count: number;
};

const isCount = (value: unknown): value is number =>
  typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;

// Values below the evidence grid must not round into an apparent recorded zero.
const isRecordedAmount = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value) && (value === 0 || value >= 1e-9);

function readRecordedCost(
  amount: unknown, known_count: unknown, unknown_count: unknown, legacy_missing_snapshot_count: unknown,
): ProviderCostCny | null {
  if (!isCount(known_count) || !isCount(unknown_count) || !isCount(legacy_missing_snapshot_count)
    || !isCount(known_count + unknown_count) || legacy_missing_snapshot_count > unknown_count) return null;
  const status = known_count + unknown_count === 0 ? 'no_samples'
    : known_count === 0 ? 'unknown'
      : unknown_count === 0 ? 'complete' : 'partial';
  let recordedAmount: number | null = null;
  if (known_count === 0) {
    if (amount !== null) return null;
  } else if (!isRecordedAmount(amount)) {
    return null;
  } else {
    recordedAmount = amount === 0 ? 0 : amount;
  }
  return { amount: recordedAmount, status, known_count, unknown_count, legacy_missing_snapshot_count };
}

/** Read recorded CNY evidence, never today's pricing, FX, or the legacy USD field. */
export function readProviderCostCny(value: unknown, callCount: unknown): ProviderCostCny | null {
  if (!value || typeof value !== 'object' || Array.isArray(value) || !isCount(callCount)) return null;
  const { amount, status, known_count, unknown_count, legacy_missing_snapshot_count } = value as Record<string, unknown>;
  const cost = readRecordedCost(amount, known_count, unknown_count, legacy_missing_snapshot_count);
  return cost && cost.status === status && cost.known_count + cost.unknown_count === callCount ? cost : null;
}

/** Ledger coverage includes orphaned meter evidence, so provider_calls is not its denominator. */
export function readMeterCostCny(totals: {
  cost_cny?: unknown;
  cost_cny_known_count?: unknown;
  cost_cny_unknown_count?: unknown;
  cost_cny_snapshot_missing_count?: unknown;
}): MeterCostCny | null {
  const { cost_cny, cost_cny_known_count, cost_cny_unknown_count, cost_cny_snapshot_missing_count } = totals;
  // Older ledger replies can confirm a legacy gap but not how many calls were priced.
  // In that shape only a positive recorded amount supports a known subtotal.
  if (cost_cny_known_count === undefined && cost_cny_unknown_count === undefined
    && isCount(cost_cny_snapshot_missing_count) && cost_cny_snapshot_missing_count > 0) {
    return { status: 'coverage_unavailable', legacy_missing_snapshot_count: cost_cny_snapshot_missing_count,
      amount: isRecordedAmount(cost_cny) && cost_cny > 0 ? cost_cny : null };
  }
  // The ledger's numeric zero without known evidence is a placeholder, not a price.
  if (cost_cny_known_count === 0 && cost_cny !== 0) return null;
  return readRecordedCost(cost_cny_known_count === 0 ? null : cost_cny,
    cost_cny_known_count, cost_cny_unknown_count, cost_cny_snapshot_missing_count);
}
