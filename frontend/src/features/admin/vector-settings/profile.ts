export type VectorProfile = {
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
    || !['development', 'test'].includes(String(runtime.environment)) || runtime.backend !== 'postgres_json')) throw new Error('Invalid article draft');
  return value as VectorProfile;
}
