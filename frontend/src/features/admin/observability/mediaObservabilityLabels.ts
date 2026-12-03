export type MediaObservabilityLabel = { zh: string; en: string };

export const MEDIA_OPERATION_FALLBACK: MediaObservabilityLabel = {
  zh: '其他媒体操作',
  en: 'Other media operation',
};

export const MEDIA_ERROR_FALLBACK: MediaObservabilityLabel = {
  zh: '其他媒体错误',
  en: 'Other media error',
};

/**
 * Short UI labels for media delivery operations. Raw operation codes stay
 * secondary. Unknown operations use MEDIA_OPERATION_FALLBACK.
 */
export const MEDIA_OPERATION_LABELS: Record<string, MediaObservabilityLabel> = {
  'image.edit.v1': { zh: '图片编辑', en: 'Image edit' },
  'image.generate.v1': { zh: '图片生成', en: 'Image generation' },
  'image.transform.v1': { zh: '图片衍生处理', en: 'Image derivative processing' },
  'image.upload.v1': { zh: '图片上传', en: 'Image upload' },
};

/**
 * Short UI labels aligned with app/domain/media_derivatives/errors.py.
 * Do not invent meanings that contradict that catalog. Parameterized
 * media_job.{role}_artifact_* codes share the role-agnostic titles below.
 */
export const MEDIA_ERROR_LABELS: Record<string, MediaObservabilityLabel> = {
  'media_derivative.format_unavailable': { zh: '目标格式当前环境不可用', en: 'Target format unavailable in this environment' },
  'media_upload.upload_too_large': { zh: '上传文件超过大小限制', en: 'Uploaded file exceeds the size limit' },
  'media_upload.content_type_mismatch': { zh: '声明的内容类型与检测结果不符', en: 'Declared content type does not match the detected type' },
  'media_upload.format_unavailable': { zh: '上传的图片格式不受支持', en: 'Uploaded image format is not supported' },
  'media_upload.replay_unavailable': { zh: '幂等上传证据存在但工件不可用', en: 'Upload evidence exists but the artifact is unavailable' },
  'media_derivative.site_queue_full': { zh: '站点衍生队列已满，请稍后重试', en: 'Site derivative queue is full; retry later' },
  'media_governance_canary.stale_source': { zh: '源工件校验与已审核候选不一致', en: 'Source artifact checksum no longer matches the audited candidate' },
  'media_derivative.source_decode_failed': { zh: '源图片无法解码', en: 'Source image could not be decoded' },
  'media_derivative.source_too_large': { zh: '源图片超过像素安全上限', en: 'Source image exceeds the pixel-count safety limit' },
  'media_derivative.output_too_large': { zh: '生成的衍生件超过可交付大小限制', en: 'Generated derivative exceeds the deliverable size limit' },
  'media_derivative.animated_source_unavailable': { zh: '不支持动画图片输入', en: 'Animated image input is not supported' },
  'media_derivative.processing_failed': { zh: '媒体衍生处理失败', en: 'Media derivative processing failed' },
  'media_derivative.artifact_expired': { zh: '工件已过期，不再可用', en: 'Artifact has expired and is no longer available' },
};

const MEDIA_ERROR_PATTERNS: Array<{ test: (key: string) => boolean; label: MediaObservabilityLabel }> = [
  { test: (key) => key.endsWith('_artifact_not_found'), label: { zh: '引用的工件未找到', en: 'Referenced artifact was not found' } },
  { test: (key) => key.endsWith('_artifact_expired'), label: { zh: '引用的工件已过期', en: 'Referenced artifact has expired' } },
  { test: (key) => key.endsWith('_artifact_unavailable'), label: { zh: '引用的工件内容不可用', en: 'Referenced artifact bytes are unavailable' } },
];

function labelFor(entry: MediaObservabilityLabel, locale: string): string {
  return locale === 'zh-CN' ? entry.zh : entry.en;
}

export function mediaOperationDisplay(code: string, locale: string): {
  title: string;
  kind: string;
  known: boolean;
} {
  const kind = (code || '').trim();
  const entry = kind && MEDIA_OPERATION_LABELS[kind] ? MEDIA_OPERATION_LABELS[kind] : MEDIA_OPERATION_FALLBACK;
  return {
    title: labelFor(entry, locale),
    kind,
    known: Boolean(kind && MEDIA_OPERATION_LABELS[kind]),
  };
}

export function mediaErrorDisplay(code: string, locale: string): {
  title: string;
  kind: string;
  known: boolean;
} {
  const kind = (code || '').trim();
  if (kind && MEDIA_ERROR_LABELS[kind]) {
    return { title: labelFor(MEDIA_ERROR_LABELS[kind], locale), kind, known: true };
  }
  const patterned = MEDIA_ERROR_PATTERNS.find((item) => item.test(kind));
  if (kind && patterned) {
    return { title: labelFor(patterned.label, locale), kind, known: true };
  }
  return { title: labelFor(MEDIA_ERROR_FALLBACK, locale), kind, known: false };
}
