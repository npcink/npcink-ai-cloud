export const rateKeys = ['price_input', 'price_output', 'price_cache_read', 'price_cache_write'] as const;
type RateKey = typeof rateKeys[number];
export type PriceDraft = Record<RateKey, string>;
const unit = 'per_million_tokens_cny';
export type PriceSlot = {
  connection_id: string;
  model_id: string;
  instance_id: string;
  endpoint_variant: string;
  expected_connection_updated_at: string;
  expected_model_revision: string;
  text_price_cny: {
    unit: string;
    status: 'ready' | 'missing' | 'invalid' | 'partial';
    rates: Record<RateKey, number | null>;
  };
};

export function priceSlot(rows: PriceSlot[], connectionId: string, modelId: string) {
  const matches = rows.filter(row => row.connection_id === connectionId && row.model_id === modelId);
  if (matches.length !== 1) return null;
  const row = matches[0];
  const view = row.text_price_cny;
  if (row.endpoint_variant !== 'responses' || view?.unit !== unit || !view.rates
    || !['ready', 'missing', 'invalid', 'partial'].includes(view.status)
    || ![connectionId, modelId, row.instance_id, row.expected_connection_updated_at, row.expected_model_revision]
      .every(value => typeof value === 'string' && value.trim())) return null;
  return row;
}

export function savedRates(slot: PriceSlot): PriceDraft {
  return Object.fromEntries(rateKeys.map(key => [key, String(slot.text_price_cny.rates[key] ?? '')])) as PriceDraft;
}

export function priceBody(slot: PriceSlot, draft: PriceDraft) {
  const rates: Partial<Record<RateKey, number>> = {};
  for (const key of rateKeys) {
    const value = draft[key].trim();
    if (!value && (key === 'price_cache_read' || key === 'price_cache_write')) continue;
    if (!/^\d+(?:\.\d{1,3})?$/.test(value) || Number(value) > 1_000_000) return null;
    rates[key] = Number(value);
  }
  const { model_id, instance_id, endpoint_variant, expected_connection_updated_at, expected_model_revision } = slot;
  return { model_id, instance_id, endpoint_variant, expected_connection_updated_at, expected_model_revision, unit, ...rates };
}
