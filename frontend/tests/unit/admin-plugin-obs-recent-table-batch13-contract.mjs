import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const pluginSource = readFileSync(fromFrontendRoot('src/app/admin/plugin-observability/page.tsx'), 'utf8');
const historySource = readFileSync(fromFrontendRoot('src/features/admin/observability/PluginHistory.tsx'), 'utf8');
const labelsSource = readFileSync(fromFrontendRoot('src/features/admin/observability/pluginEventLabels.ts'), 'utf8');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const supportSource = readFileSync(fromFrontendRoot('src/features/admin/support-requests/SupportRequestsWorkspace.tsx'), 'utf8');
const auditSource = readFileSync(fromFrontendRoot('src/features/admin/audit/AdminAuditWorkspace.tsx'), 'utf8');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');

assert.match(
  specSource,
  /2026-11-28 操作者授权第十三批：.*§2\.15/,
  'admin UI spec status must record the thirteenth-batch authorization'
);
assert.match(
  specSource,
  /## 2\.15 插件观测近期上报可读事件名与紧凑表格/,
  'admin UI spec must add §2.15 for recent-reports readable names and table'
);
const specBatch = specSource.slice(specSource.indexOf('## 2.15'), specSource.indexOf('## 3.'));
assert.match(specBatch, /能力回调完成/, 'spec §2.15 names 能力回调完成');
assert.match(specBatch, /插件状态同步/, 'spec §2.15 names 插件状态同步');
assert.match(specBatch, /其他运行记录/, 'spec §2.15 requires the short unknown-kind fallback');
assert.match(specBatch, /结果 \/ 事件 \/ 插件 \/ 站点 \/ 收到上报/, 'spec §2.15 lists the compact table columns');
assert.match(specBatch, /不得再塞进标题行/, 'spec §2.15 keeps linked-run out of the title line');
assert.match(specBatch, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 13 must leave the commercial freeze hint untouched');
assert.match(specSource, /## 2\.14 审计主筛选同行标签与媒体空状态文案/, 'prior §2.14 stays in force');
assert.match(specSource, /## 2\.13 插件观测筛选行与文案密度/, 'prior §2.13 stays in force');

assert.match(
  standardSource,
  /### 2\.14 Plugin Observability Recent Reports: Readable Event Names and Compact Table/,
  'UI standard must record the recent-reports readable-name and table rules'
);
assert.match(
  standardSource,
  /### 2\.13 Audit Filter Inline Labels and Media Empty-State Copy/,
  'prior English §2.13 stays in force; do not renumber it'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

assert.match(
  labelsSource,
  /'abilities\.callback\.completed': \{ zh: '能力回调完成', en: 'Ability callback completed' \}/,
  'shared helper labels abilities.callback.completed'
);
assert.match(
  labelsSource,
  /'addon\.monitoring\.state_projected': \{ zh: '插件状态同步', en: 'Plugin state sync' \}/,
  'shared helper labels addon.monitoring.state_projected'
);
for (const kind of [
  'addon.monitoring.health_reported',
  'abilities.callback.failed',
  'core.proposal.create',
  'validation.technical_monitoring_only',
  'addon.editor_assist.generation.presented',
  'addon.media_recognition.completed',
  'runtime_request',
  'abilities.catalog.changed',
  'core.commit.preflight',
]) {
  const needle = kind === 'runtime_request' ? 'runtime_request:' : `'${kind}'`;
  assert.match(labelsSource, new RegExp(needle.replaceAll('.', '\\.')), `shared helper covers ${kind}`);
}
assert.match(
  labelsSource,
  /PLUGIN_EVENT_FALLBACK: PluginEventLabel = \{\s*zh: '其他运行记录',\s*en: 'Other runtime record',/,
  'unknown kinds use the short 其他运行记录 fallback'
);
assert.match(
  labelsSource,
  /export function pluginEventLabel/,
  'shared helper exports pluginEventLabel'
);
assert.match(
  pluginSource,
  /from '@\/features\/admin\/observability\/pluginEventLabels'/,
  'plugin observability page uses the shared helper'
);
assert.match(
  historySource,
  /from '@\/features\/admin\/observability\/pluginEventLabels'/,
  'PluginHistory uses the shared helper'
);
assert.doesNotMatch(
  historySource,
  /'abilities\.callback\.completed': c\('能力回调完成'/,
  'PluginHistory must not keep a drifting local names map for known kinds'
);

const recentFrame = pluginSource.match(
  /dataUi="plugin-recent-activity"[\s\S]*?<\/AdminDataTableFrame>/
)?.[0] ?? '';
assert.match(pluginSource, /<details data-ui="plugin-recent-sample"[\s\S]*dataUi="plugin-recent-activity"/, 'the recent sample with unique linked-run metadata is opt-in');
assert.match(recentFrame, /data-ui="plugin-recent-table"/, 'recent reports use a compact table');
assert.match(recentFrame, /c\('结果', 'Result'\)/, 'table has 结果 column');
assert.match(recentFrame, /c\('事件', 'Event'\)/, 'table has 事件 column');
assert.match(recentFrame, /c\('插件', 'Plugin'\)/, 'table has 插件 column');
assert.match(recentFrame, /c\('站点', 'Site'\)/, 'table has 站点 column');
assert.match(recentFrame, /c\('收到上报', 'Report received'\)/, 'table has 收到上报 column');
assert.match(
  recentFrame,
  /data-ui="plugin-recent-event-title"\>\{event\.title\}/,
  'event primary text is the human-readable title'
);
assert.match(
  recentFrame,
  /data-ui="plugin-recent-event-kind"\>\{event\.kind\}/,
  'raw event kind is secondary under the title'
);
assert.match(recentFrame, /font-mono text-xs/, 'raw event kind is secondary mono/meta');
assert.doesNotMatch(
  recentFrame,
  /activityStatus\(item\.status\)\} · \{eventLabel|activityStatus\(item\.status\)\} · \{event\.title/,
  'recent reports must not keep the mid-dot packed title line'
);
assert.doesNotMatch(
  recentFrame,
  /data-ui="plugin-recent-event-title"\>\{item\.eventKind\}/,
  'raw event kind must not be the primary event title'
);
assert.match(
  recentFrame,
  /pluginEventDisplay\(item\.eventKind, locale\)/,
  'recent rows resolve labels through the shared helper'
);
assert.match(
  recentFrame,
  /data-ui="linked-run"/,
  'linked-run remains a row action when a run is linked'
);
assert.match(
  recentFrame,
  /c\('查看此运行', 'Inspect this run'\)/,
  '查看此运行 stays a visible row action'
);
assert.doesNotMatch(
  recentFrame,
  /data-ui="plugin-recent-event-title"[\s\S]{0,80}查看此运行/,
  '查看此运行 must not be jammed into the event title'
);
assert.match(
  recentFrame,
  /展开本次返回的全部记录/,
  'expand/collapse control remains'
);
assert.match(
  recentFrame,
  /近期事件类别/,
  'category filter remains in the recent frame'
);
assert.match(
  recentFrame,
  /data-ui="plugin-recent-meta"/,
  'receipt-time meta remains'
);
assert.match(
  recentFrame,
  /上报时间说明/,
  '上报时间说明 disclosure remains'
);
assert.doesNotMatch(
  recentFrame,
  /<\/div> : <p className="text-xs text-slate-500">\{c\('未关联运行', 'No linked run'\)\}<\/p>\}/,
  'rows must not repeat the unlinked-run caveat'
);

assert.match(loginSource, /text-\[length:var\(--admin-font-title\)\]/, 'login page title uses the default admin title token (unparked in batch 18)');
assert.doesNotMatch(loginSource, /text-3xl/, 'login page title no longer uses text-3xl');
assert.match(
  supportSource,
  /view-pill|data-ui="support-view"|admin.support_requests_view/,
  'support workspace file still exists for the view-pill contract to stay out of this batch'
);
assert.match(
  auditSource,
  /<button\b[^>]*type="submit"[^>]*>\s*\{t\('admin\.audit_workspace\.apply_filters'/,
  'audit Apply filters stays a visible labeled control'
);
assert.match(
  auditSource,
  /<Link\b[^>]*href=\{pathname\}[^>]*>\s*\{t\('admin\.audit_workspace\.clear_filters'/,
  'audit 清除筛选 stays a Link'
);

console.log('admin plugin observability recent table batch 13 contract passed');
