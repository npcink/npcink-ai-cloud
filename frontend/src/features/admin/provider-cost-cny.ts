export type ProviderCostCny = {
  amount: number | null;
  status: 'complete' | 'partial' | 'unknown' | 'no_samples';
  known_count: number;
  unknown_count: number;
  legacy_missing_snapshot_count: number;
};

const isCount = (value: unknown): value is number =>
  typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;

/** Read recorded CNY evidence, never today's pricing, FX, or the legacy USD field. */
export function readProviderCostCny(value: unknown, callCount: unknown): ProviderCostCny | null {
  if (!value || typeof value !== 'object' || Array.isArray(value) || !isCount(callCount)) return null;
  const { amount, status, known_count, unknown_count, legacy_missing_snapshot_count } = value as Record<string, unknown>;
  if (!isCount(known_count) || !isCount(unknown_count) || !isCount(legacy_missing_snapshot_count)
    || known_count + unknown_count !== callCount || legacy_missing_snapshot_count > unknown_count) return null;
  const expected = callCount === 0 ? 'no_samples'
    : known_count === 0 ? 'unknown'
      : unknown_count === 0 ? 'complete' : 'partial';
  if (status !== expected) return null;
  let recordedAmount: number | null = null;
  if (known_count === 0) {
    if (amount !== null) return null;
  } else if (typeof amount !== 'number' || !Number.isFinite(amount) || (amount !== 0 && amount < 1e-9)) {
    // Values below the evidence grid must not round into an apparent recorded zero.
    return null;
  } else {
    recordedAmount = amount === 0 ? 0 : amount;
  }
  return { amount: recordedAmount, status: expected, known_count, unknown_count, legacy_missing_snapshot_count };
}
