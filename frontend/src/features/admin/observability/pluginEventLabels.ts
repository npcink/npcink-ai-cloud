export type PluginEventLabel = { zh: string; en: string };

export const PLUGIN_EVENT_FALLBACK: PluginEventLabel = {
  zh: '其他运行记录',
  en: 'Other runtime record',
};

/**
 * Human-readable labels for known plugin observability event kinds.
 * Shared by the plugin observability recent list and PluginHistory so the
 * two surfaces do not drift. Unknown kinds use PLUGIN_EVENT_FALLBACK as the
 * primary title; callers should keep the raw event kind as secondary meta.
 */
export const PLUGIN_EVENT_LABELS: Record<string, PluginEventLabel> = {
  'addon.monitoring.state_projected': { zh: '插件状态同步', en: 'Plugin state sync' },
  'addon.monitoring.health_reported': { zh: '插件健康上报', en: 'Plugin health report' },
  'addon.monitoring.disabled': { zh: '监测已停用', en: 'Monitoring disabled' },
  'validation.technical_monitoring_only': { zh: '技术验证', en: 'Technical validation' },
  'abilities.catalog.changed': { zh: '能力目录已更新', en: 'Ability catalog changed' },
  'abilities.callback.completed': { zh: '能力回调完成', en: 'Ability callback completed' },
  'abilities.callback.failed': { zh: '能力回调失败', en: 'Ability callback failed' },
  'core.proposal.create': { zh: '创建操作提案', en: 'Proposal created' },
  'core.proposal.plan_ingest': { zh: '方案收录', en: 'Proposal plan ingested' },
  'core.proposal.approve': { zh: '提案已批准', en: 'Proposal approved' },
  'core.proposal.reject': { zh: '提案已拒绝', en: 'Proposal rejected' },
  'core.commit.preflight': { zh: '提交预检', en: 'Commit preflight' },
  'adapter.openclaw.dispatch.completed': { zh: 'OpenClaw 分发完成', en: 'OpenClaw dispatch completed' },
  'adapter.openclaw.dispatch.failed': { zh: 'OpenClaw 分发失败', en: 'OpenClaw dispatch failed' },
  'adapter.ability.run_read': { zh: '读取能力数据', en: 'Read via ability' },
  'adapter.proposal.execute': { zh: '执行提案', en: 'Execute proposal' },
  'adapter.core.request': { zh: '请求治理服务', en: 'Governance service request' },
  'adapter.core.request.completed': { zh: '适配器请求完成', en: 'Adapter request completed' },
  'adapter.core.request.failed': { zh: '适配器请求失败', en: 'Adapter request failed' },
  'addon.batch.uploaded': { zh: '监测批次已上传', en: 'Monitoring batch uploaded' },
  'addon.batch.failed': { zh: '监测批次上传失败', en: 'Monitoring batch upload failed' },
  'addon.editor_assist.generation.presented': { zh: '编辑辅助结果已呈现', en: 'Editorial generation presented' },
  'addon.editor_assist.generation.superseded': { zh: '编辑辅助结果已被新结果替代', en: 'Editorial generation superseded' },
  'addon.editor_assist.generation.repeated': { zh: '编辑辅助结果再次生成', en: 'Editorial generation repeated' },
  'addon.editor_assist.outcome.observed': { zh: '编辑结果已观测', en: 'Editorial outcome observed' },
  'addon.editor_assist.outcome.expired': { zh: '编辑结果观测过期', en: 'Editorial observation expired' },
  'addon.media_recognition.completed': { zh: '媒体识别完成', en: 'Media recognition completed' },
  'addon.media_recognition.failed': { zh: '媒体识别失败', en: 'Media recognition failed' },
  runtime_request: { zh: '运行请求', en: 'Runtime request' },
};

export function isKnownPluginEvent(code: string): boolean {
  return Object.prototype.hasOwnProperty.call(PLUGIN_EVENT_LABELS, (code || '').trim());
}

export function pluginEventLabel(code: string, locale: string): string {
  const key = (code || '').trim();
  const entry = key && PLUGIN_EVENT_LABELS[key] ? PLUGIN_EVENT_LABELS[key] : PLUGIN_EVENT_FALLBACK;
  return locale === 'zh-CN' ? entry.zh : entry.en;
}

export function pluginEventDisplay(code: string, locale: string): {
  title: string;
  kind: string;
  known: boolean;
} {
  const kind = (code || '').trim();
  return {
    title: pluginEventLabel(kind, locale),
    kind,
    known: isKnownPluginEvent(kind),
  };
}
