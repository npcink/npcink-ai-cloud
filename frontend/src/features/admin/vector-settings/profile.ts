export type VectorProfile = {
  delivery?: Delivery;
  article_draft?: { endpoint: string; token_configured: boolean };
  runtime: { environment: string; provider_id: string; model_id: string; dimensions: number; backend: string };
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value);
}

export function readVectorProfile(value: unknown): VectorProfile {
  if (!isRecord(value) || !isRecord(value.runtime)) throw new Error('Missing runtime');
  const { runtime, article_draft: draft } = value;
  if (!['environment', 'provider_id', 'model_id', 'backend'].every(key => typeof runtime[key] === 'string' && runtime[key])
    || typeof runtime.dimensions !== 'number' || !Number.isSafeInteger(runtime.dimensions) || runtime.dimensions <= 0) throw new Error('Invalid runtime');
  if (draft !== undefined && (!isRecord(draft) || typeof draft.endpoint !== 'string' || typeof draft.token_configured !== 'boolean'
    || !['development', 'test'].includes(String(runtime.environment)) || !['postgres_json', 'zilliz_cloud'].includes(String(runtime.backend)))) throw new Error('Invalid article draft');
  if (value.delivery !== undefined) readDelivery(value.delivery);
  return value as VectorProfile;
}

type Policy = {
  revision: string; enabled: boolean; configured: boolean; blocked: string;
  native_search: boolean; search_managed: boolean;
  text_price: number | null; image_price: number | null;
};
export type Delivery = { model: string; blocked: string; article: Policy; media: Policy };

export function readDelivery(value: unknown): Delivery {
  if (!isRecord(value) || typeof value.model !== 'string' || !value.model || typeof value.blocked !== 'string') throw new Error('Missing delivery policy');
  for (const key of ['article', 'media']) {
    const row = value[key];
    if (!isRecord(row) || typeof row.revision !== 'string' || !/^[a-f0-9]{64}$/.test(row.revision)
      || typeof row.configured !== 'boolean' || typeof row.enabled !== 'boolean' || (row.enabled && !row.configured)
      || typeof row.native_search !== 'boolean' || typeof row.search_managed !== 'boolean'
      || (row.search_managed && !row.enabled)
      || typeof row.blocked !== 'string') throw new Error('Invalid delivery policy');
    for (const field of ['text_price', 'image_price']) {
      const price = row[field];
      if (price === null && (!row.enabled || row.blocked || (key === 'article' && field === 'image_price'))) continue;
      if (typeof price !== 'number' || !Number.isFinite(price) || price <= 0) throw new Error('Invalid rate');
    }
  }
  return value as Delivery;
}
