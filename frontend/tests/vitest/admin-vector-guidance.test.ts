import { describe, expect, it } from 'vitest';
import { hasVectorSettingsLink, vectorCount } from '@/features/admin/observability/vector-guidance';

describe('vector evidence and manual actions', () => {
  it('distinguishes absent or invalid counts from zero and positive counts', () => {
    for (const value of [undefined, null, '0', false, -1, 0.5, NaN, Infinity, Number.MAX_SAFE_INTEGER + 1]) {
      expect(vectorCount(value)).toBeNull();
    }
    expect(vectorCount(0)).toBe(0);
    expect(vectorCount(42)).toBe(42);
  });

  it.each([
    'embedding_provider_missing', 'zilliz_config_missing', 'vector_backend_unsupported',
    'zilliz_sdk_missing', 'embedding_dimension_mismatch', 'zilliz_schema_incompatible',
  ])('keeps the settings link for site_knowledge.%s', code => {
    expect(hasVectorSettingsLink(`site_knowledge.${code}`)).toBe(true);
  });

  it.each(['', 'future_error', 'vector_search_timeout', 'search.timeout', 'other.embedding_timeout'])(
    'does not infer configuration trouble from %s', code => expect(hasVectorSettingsLink(code)).toBe(false)
  );
});
