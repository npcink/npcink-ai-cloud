export type VectorErrorLabel = { zh: string; en: string };

export const VECTOR_ERROR_FALLBACK: VectorErrorLabel = {
  zh: '其他向量错误',
  en: 'Other vector error',
};

export const VECTOR_ERROR_EMPTY: VectorErrorLabel = {
  zh: '未提供错误码',
  en: 'No error code provided',
};

/**
 * Short UI labels for vector error-queue codes. Titles stay aligned with
 * getVectorFailureGuidance() and the site-knowledge backend catalog without
 * packing kind into the title. Unknown codes use VECTOR_ERROR_FALLBACK;
 * a missing code uses VECTOR_ERROR_EMPTY.
 */
export const VECTOR_ERROR_LABELS: Record<string, VectorErrorLabel> = {
  'site_knowledge.embedding_provider_missing': { zh: '嵌入服务未配置', en: 'Embedding provider missing' },
  'site_knowledge.zilliz_config_missing': { zh: 'Zilliz 配置缺失', en: 'Zilliz configuration missing' },
  'site_knowledge.vector_backend_unsupported': { zh: '向量后端不受支持', en: 'Vector backend unsupported' },
  'site_knowledge.zilliz_sdk_missing': { zh: 'Zilliz SDK 缺失', en: 'Zilliz SDK missing' },
  'site_knowledge.embedding_dimension_mismatch': { zh: '向量维度不兼容', en: 'Embedding dimension mismatch' },
  'site_knowledge.zilliz_schema_incompatible': { zh: '集合结构不兼容', en: 'Collection schema incompatible' },
  vector_search_timeout: { zh: '检索或嵌入超时', en: 'Search or embedding timed out' },
  'search.timeout': { zh: '检索或嵌入超时', en: 'Search or embedding timed out' },
  'site_knowledge.zilliz_connection_failed': { zh: 'Zilliz 连接失败', en: 'Zilliz connection failed' },
  'site_knowledge.zilliz_probe_failed': { zh: 'Zilliz 探测失败', en: 'Zilliz probe failed' },
  'site_knowledge.zilliz_upsert_failed': { zh: 'Zilliz 写入失败', en: 'Zilliz upsert failed' },
  'site_knowledge.zilliz_search_failed': { zh: 'Zilliz 检索失败', en: 'Zilliz search failed' },
  'site_knowledge.zilliz_collection_failed': { zh: 'Zilliz 集合操作失败', en: 'Zilliz collection operation failed' },
  'site_knowledge.zilliz_delete_failed': { zh: 'Zilliz 删除失败', en: 'Zilliz delete failed' },
  'site_knowledge.zilliz_roundtrip_failed': { zh: 'Zilliz 往返校验失败', en: 'Zilliz round-trip check failed' },
  'site_knowledge.embedding_invalid': { zh: '嵌入结果无效', en: 'Embedding result invalid' },
  'site_knowledge.jina_rerank_config_missing': { zh: 'Jina 重排序配置缺失', en: 'Jina rerank configuration missing' },
  'site_knowledge.jina_rerank_failed': { zh: 'Jina 重排序失败', en: 'Jina rerank failed' },
  'site_knowledge.jina_rerank_invalid_response': { zh: 'Jina 重排序响应无效', en: 'Jina rerank response invalid' },
  'site_knowledge.jina_rerank_overloaded': { zh: 'Jina 重排序过载', en: 'Jina rerank overloaded' },
  'site_knowledge.rerank_provider_unsupported': { zh: '重排序服务不受支持', en: 'Rerank provider unsupported' },
};

function labelFor(entry: VectorErrorLabel, locale: string): string {
  return locale === 'zh-CN' ? entry.zh : entry.en;
}

export function isTimeoutVectorError(code: string): boolean {
  const key = (code || '').trim();
  return key === 'vector_search_timeout' || key === 'search.timeout' || key.endsWith('.embedding_timeout');
}

export function vectorErrorDisplay(code: string, locale: string): {
  title: string;
  kind: string;
  known: boolean;
} {
  const kind = (code || '').trim();
  if (!kind) {
    return { title: labelFor(VECTOR_ERROR_EMPTY, locale), kind: '', known: false };
  }
  if (VECTOR_ERROR_LABELS[kind]) {
    return { title: labelFor(VECTOR_ERROR_LABELS[kind], locale), kind, known: true };
  }
  if (isTimeoutVectorError(kind)) {
    return { title: labelFor(VECTOR_ERROR_LABELS.vector_search_timeout, locale), kind, known: true };
  }
  return { title: labelFor(VECTOR_ERROR_FALLBACK, locale), kind, known: false };
}
