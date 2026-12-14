export type PluginErrorLabel = { zh: string; en: string };

export const PLUGIN_ERROR_FALLBACK: PluginErrorLabel = {
  zh: '其他运行错误',
  en: 'Other runtime error',
};

/**
 * Human-readable labels for plugin observability error codes.
 * Shared by the problems table, inspector title, and attention copy so those
 * surfaces do not fall back to a raw or dotted code as the primary title.
 * Unknown codes use PLUGIN_ERROR_FALLBACK. Keep raw codes in evidence views.
 * Lookup is case-insensitive.
 */
export const PLUGIN_ERROR_LABELS: Record<string, PluginErrorLabel> = {
  runtimecanceled: { zh: '运行被取消', en: 'Run cancelled' },
  provider_timeout: { zh: '模型服务响应超时', en: 'Model service timed out' },
  timeout: { zh: '请求超时', en: 'Request timed out' },
  'abilities.callback_timeout': { zh: '能力回调超时', en: 'Ability callback timed out' },
  'abilities.callback_error': { zh: '能力回调出错', en: 'Ability callback error' },
  npcink_openclaw_adapter_core_read_authorization_required: { zh: '读取需授权', en: 'Read authorization required' },
  npcink_governance_core_proposal_not_approved: { zh: '提案尚未批准', en: 'Proposal not yet approved' },
  rest_invalid_param: { zh: '请求参数无效', en: 'Invalid request parameters' },
  magick_ai_core_proposal_not_approved: { zh: '提案尚未批准', en: 'Proposal not yet approved' },
  magick_ai_core_proposal_items_blocked: { zh: '提案项被阻止', en: 'Proposal items blocked' },
  magick_ai_core_commit_preflight_already_issued: { zh: '提交预检已发出', en: 'Commit preflight already issued' },
  'core.audit_failed': { zh: '审计记录失败', en: 'Audit recording failed' },
  'adapter.dispatch_failed': { zh: '适配器分发失败', en: 'Adapter dispatch failed' },
  'adapter.core_unavailable': { zh: '无法连接 Core', en: 'Core unavailable' },
  'addon.upload_failed': { zh: '监测批次上传失败', en: 'Monitoring batch upload failed' },
  'addon.auth_invalid': { zh: '插件凭据无效', en: 'Addon credentials rejected' },
  'observability.schema_invalid': { zh: '上报格式无效', en: 'Invalid event schema' },
};

export function isKnownPluginError(code: string): boolean {
  return Object.prototype.hasOwnProperty.call(PLUGIN_ERROR_LABELS, (code || '').trim().toLowerCase());
}

export function pluginErrorLabel(code: string, locale: string): string {
  return pluginErrorDisplay(code, locale).title;
}

export function pluginErrorDisplay(code: string, locale: string): {
  title: string;
  kind: string;
  known: boolean;
} {
  const kind = (code || '').trim();
  const entry = kind && PLUGIN_ERROR_LABELS[kind.toLowerCase()]
    ? PLUGIN_ERROR_LABELS[kind.toLowerCase()]
    : PLUGIN_ERROR_FALLBACK;
  return {
    title: locale === 'zh-CN' ? entry.zh : entry.en,
    kind,
    known: isKnownPluginError(kind),
  };
}
