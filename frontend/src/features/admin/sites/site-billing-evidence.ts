import { readMeterCostCny } from '@/features/admin/provider-cost-cny';
import { isSiteRecord, normalizeSiteUtc } from './site-operation-model';

const record = (value: unknown) => isSiteRecord(value) ? value : null;
const count = (value: unknown) => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0 ? value : null;

function utc(value: unknown) {
  try { return normalizeSiteUtc(value); } catch { return null; }
}

function period(start: unknown, end: unknown) {
  const from = utc(start);
  const to = utc(end);
  return from && to && from < to ? { from, to } : null;
}

function subscriptionWindow(sub: Record<string, unknown>, meter: Record<string, unknown> | null) {
  const start = sub.current_period_start_at;
  const end = sub.current_period_end_at;
  if (start != null && end != null) return period(start, end);
  // Use the effective server window, not a local date/default calculation.
  const resolved = period(meter?.period_start_at, meter?.period_end_at);
  return resolved && (start == null || utc(start) === resolved.from) && (end == null || utc(end) === resolved.to)
    ? resolved : null;
}

/** A single site response has three distinct projections: a ledger window, snapshot history and current reconciliation. */
export function readSiteBillingEvidence(siteId: string, payload: {
  subscription?: unknown;
  usage_meter?: unknown;
  billing_snapshots?: unknown;
  billing_reconciliation?: unknown;
}) {
  const sub = record(payload.subscription);
  const subscriptionId = sub?.subscription_id;
  const meter = record(payload.usage_meter);
  const belongsToSubscription = (item: Record<string, unknown> | null) => item?.site_id === siteId
    && typeof subscriptionId === 'string' && subscriptionId !== '' && item.subscription_id === subscriptionId;
  const subscriptionPeriod = sub ? subscriptionWindow(sub, belongsToSubscription(meter) ? meter : null) : null;
  const matchesCurrentPeriod = (item: Record<string, unknown> | null) => {
    if (!subscriptionPeriod || !belongsToSubscription(item)) return false;
    return utc(item?.period_start_at) === subscriptionPeriod.from && utc(item?.period_end_at) === subscriptionPeriod.to;
  };
  const hasMeterScope = sub ? matchesCurrentPeriod(meter) : meter?.site_id === siteId
    && meter.subscription_id === '' && period(meter.period_start_at, meter.period_end_at) !== null;
  const totals = hasMeterScope ? record(meter?.totals) : null;
  const cost = readMeterCostCny(totals);

  const history = record(payload.billing_snapshots);
  const items = history?.site_id === siteId && Array.isArray(history.items)
    && history.items.every(item => record(item)?.site_id === siteId) ? history.items : null;
  const latest = record(items?.[0]);
  const latestSubscription = latest?.subscription_id;
  const latestSnapshotScope = matchesCurrentPeriod(latest) ? 'current'
    : typeof latestSubscription === 'string' && latestSubscription !== ''
      && (!sub || (typeof subscriptionId === 'string' && subscriptionId !== '' && latestSubscription !== subscriptionId)
        || (subscriptionPeriod && period(latest?.period_start_at, latest?.period_end_at))) ? 'historical' : null;

  const reconciliation = record(payload.billing_reconciliation);
  const result = matchesCurrentPeriod(reconciliation) ? record(reconciliation?.reconciliation) : null;
  const snapshot = record(reconciliation?.snapshot);
  const hasSnapshot = result?.snapshot_present === true && matchesCurrentPeriod(snapshot)
    && typeof snapshot?.snapshot_id === 'string' && snapshot.snapshot_id.length > 0;
  const state = result?.snapshot_present === false && snapshot === null && result.in_sync === false ? 'missing'
    : result?.in_sync === false ? 'mismatch'
      : result?.in_sync === true && hasSnapshot ? 'matched' : 'unavailable';

  // Deltas are the server's stored-totals comparison (six decimals), not a new estimate.
  // Its numeric zeros can stand in for absent amounts; require a recorded CNY amount on each side.
  const snapshotTotals = record(snapshot?.totals);
  const storedAmount = snapshotTotals?.cost_cny;
  const snapshotHasCost = snapshot?.currency === 'CNY' && (
    (typeof storedAmount === 'number' && Number.isFinite(storedAmount) && storedAmount > 0)
    || readMeterCostCny(snapshotTotals)?.amount === 0
  );
  const delta = record(result?.deltas)?.cost_cny;
  const deltaCny = state === 'mismatch' && hasSnapshot && snapshotHasCost && cost?.amount != null
    && typeof delta === 'number' && Number.isFinite(delta) && delta >= 1e-9 ? delta : null;

  return {
    cost, runs: totals ? ('runs' in totals ? count(totals.runs) : 0) : null,
    tokens: totals ? ('tokens_total' in totals ? count(totals.tokens_total) : 0) : null,
    snapshotCount: items?.length ?? null,
    latestSnapshotScope, state, deltaCny,
  };
}
