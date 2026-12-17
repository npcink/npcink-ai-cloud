import { expect, it } from 'vitest';
import { priceBody, priceSlot, savedRates, type PriceSlot } from '@/features/admin/ai-resources/text-price';

const slot: PriceSlot = {
  connection_id: 'connection-1', model_id: 'vendor/Model', instance_id: 'instance-1', endpoint_variant: 'responses',
  expected_connection_updated_at: '2026-12-17T10:00:00.123456+00:00', expected_model_revision: 'rev1',
  text_price_cny: { unit: 'per_million_tokens_cny', status: 'partial', rates: {
    price_input: 0, price_output: null, price_cache_read: 0.001, price_cache_write: null,
  } },
};
const find = (rows: PriceSlot[]) => priceSlot(rows, slot.connection_id, slot.model_id);
const draft = savedRates(slot);

it('requires a unique exact saved Responses target, not prior capability evidence', () => {
  expect(find([slot])).toBe(slot);
  expect(find([slot, slot])).toBeNull();
  for (const change of [{ connection_id: 'vendor' }, { model_id: 'Model' }, { model_id: 'vendor/model' },
    { instance_id: '' }, { endpoint_variant: 'chat_completions' }, { expected_connection_updated_at: '' },
    { expected_model_revision: ' ' }, { text_price_cny: { ...slot.text_price_cny, unit: 'usd' } }]) {
    expect(find([{ ...slot, ...change }])).toBeNull();
  }
});
it('keeps zero distinct from absent, sends only the versioned CNY fields and omits blank cache rates', () => {
  expect(draft).toEqual({ price_input: '0', price_output: '', price_cache_read: '0.001', price_cache_write: '' });
  expect(priceBody(slot, draft)).toBeNull();
  expect(priceBody(slot, { ...draft, price_output: '1000000' })).toEqual({
    model_id: slot.model_id, instance_id: slot.instance_id, endpoint_variant: 'responses',
    expected_connection_updated_at: slot.expected_connection_updated_at, expected_model_revision: 'rev1',
    unit: 'per_million_tokens_cny', price_input: 0, price_output: 1000000, price_cache_read: 0.001,
  });
});
it.each(['-1', '1e3', 'Infinity', '0.0001', '1000000.001', '1,000', 'NaN'])('rejects invalid rate %s without rounding', value => {
  expect(priceBody(slot, { ...draft, price_output: '0', price_cache_write: value })).toBeNull();
});
