const configurationErrors = new Set([
  'site_knowledge.embedding_provider_missing',
  'site_knowledge.zilliz_config_missing',
  'site_knowledge.vector_backend_unsupported',
  'site_knowledge.zilliz_sdk_missing',
  'site_knowledge.embedding_dimension_mismatch',
  'site_knowledge.zilliz_schema_incompatible',
]);

export function hasVectorSettingsLink(code: string): boolean {
  return configurationErrors.has(code);
}

export function vectorCount(value: unknown): number | null {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0 ? value : null;
}
