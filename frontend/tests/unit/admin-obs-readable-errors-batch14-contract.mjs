import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const pluginSource = readFileSync(fromFrontendRoot('src/app/admin/plugin-observability/page.tsx'), 'utf8');
const mediaSource = readFileSync(fromFrontendRoot('src/app/admin/media-observability/page.tsx'), 'utf8');
const vectorSource = readFileSync(fromFrontendRoot('src/app/admin/vector-observability/page.tsx'), 'utf8');
const pluginErrorSource = readFileSync(fromFrontendRoot('src/features/admin/observability/pluginErrorLabels.ts'), 'utf8');
const mediaLabelSource = readFileSync(fromFrontendRoot('src/features/admin/observability/mediaObservabilityLabels.ts'), 'utf8');
const vectorLabelSource = readFileSync(fromFrontendRoot('src/features/admin/observability/vectorErrorLabels.ts'), 'utf8');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const supportSource = readFileSync(fromFrontendRoot('src/features/admin/support-requests/SupportRequestsWorkspace.tsx'), 'utf8');
const auditSource = readFileSync(fromFrontendRoot('src/features/admin/audit/AdminAuditWorkspace.tsx'), 'utf8');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');

assert.match(
  specSource,
  /2026-11-28 操作者授权第十四批：.*§2\.16/,
  'admin UI spec status must record the fourteenth-batch authorization'
);
assert.match(
  specSource,
  /## 2\.16 观测页可读操作名与错误名及媒体失败紧凑表/,
  'admin UI spec must add §2.16 for readable operation/error names and the media failure table'
);
const specBatch = specSource.slice(specSource.indexOf('## 2.16'), specSource.indexOf('## 3.'));
assert.match(specBatch, /图片编辑/, 'spec §2.16 names 图片编辑');
assert.match(specBatch, /图片生成/, 'spec §2.16 names 图片生成');
assert.match(specBatch, /其他媒体操作/, 'spec §2.16 requires the short unknown-operation fallback');
assert.match(specBatch, /其他媒体错误/, 'spec §2.16 requires the short unknown media-error fallback');
assert.match(specBatch, /其他向量错误/, 'spec §2.16 requires the short unknown vector-error fallback');
assert.match(specBatch, /其他运行错误/, 'spec §2.16 requires the short unknown plugin-error fallback');
assert.match(specBatch, /错误 \/ 格式 \/ 站点 \/ 大小 \/ 时间 \/ 操作/, 'spec §2.16 lists the media failure table columns');
assert.match(specBatch, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 14 must leave the commercial freeze hint untouched');
assert.match(specSource, /## 2\.15 插件观测近期上报可读事件名与紧凑表格/, 'prior §2.15 stays in force');
assert.match(specSource, /## 2\.14 审计主筛选同行标签与媒体空状态文案/, 'prior §2.14 stays in force');

assert.match(
  standardSource,
  /### 2\.15 Observability Readable Operation and Error Names, and the Media Failure Compact Table/,
  'UI standard must record the readable operation/error and media failure table rules'
);
assert.match(
  standardSource,
  /### 2\.14 Plugin Observability Recent Reports: Readable Event Names and Compact Table/,
  'prior English §2.14 stays in force; do not renumber it'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

assert.match(
  mediaLabelSource,
  /'image\.edit\.v1': \{ zh: '图片编辑', en: 'Image edit' \}/,
  'shared helper labels image.edit.v1'
);
assert.match(
  mediaLabelSource,
  /'image\.generate\.v1': \{ zh: '图片生成', en: 'Image generation' \}/,
  'shared helper labels image.generate.v1'
);
assert.match(
  mediaLabelSource,
  /'media_derivative\.source_decode_failed': \{ zh: '源图片无法解码', en: 'Source image could not be decoded' \}/,
  'media error labels align with the domain catalog for source_decode_failed'
);
assert.match(
  mediaLabelSource,
  /MEDIA_OPERATION_FALLBACK: MediaObservabilityLabel = \{\s*zh: '其他媒体操作',\s*en: 'Other media operation',/,
  'unknown media operations use the short 其他媒体操作 fallback'
);
assert.match(
  mediaLabelSource,
  /MEDIA_ERROR_FALLBACK: MediaObservabilityLabel = \{\s*zh: '其他媒体错误',\s*en: 'Other media error',/,
  'unknown media errors use the short 其他媒体错误 fallback'
);

assert.match(mediaSource, /mediaErrorDisplay, mediaOperationDisplay/, 'media page imports the shared display helpers');
assert.match(mediaSource, /data-ui="media-delivery-operation-title"/, 'delivery table uses a human title hook');
assert.match(mediaSource, /data-ui="media-delivery-operation-kind"/, 'delivery table keeps the raw operation code secondary');
assert.doesNotMatch(
  mediaSource,
  /<th scope="row" className="font-mono font-normal break-all">\{item\.operation\}<\/th>/,
  'delivery table must not use the raw operation code as the primary row title'
);
assert.match(mediaSource, /data-ui="media-failure-table"/, 'recent failures use a compact table');
assert.match(mediaSource, /\{c\('问题', 'Issue'\)\}/, 'failure table has an Issue column');
assert.match(mediaSource, /\{c\('格式', 'Format'\)\}/, 'failure table has a Format column');
assert.match(mediaSource, /\{c\('站点', 'Site'\)\}/, 'failure table has a Site column');
assert.match(mediaSource, /\{c\('样本数', 'Samples'\)\}/, 'failure table counts displayed samples');
assert.match(mediaSource, /\{c\('时间', 'Time'\)\}/, 'failure table has a Time column');
assert.match(mediaSource, /\{c\('操作', 'Action'\)\}/, 'failure table has an Action column');
assert.match(mediaSource, /data-ui="media-failure-error-title"/, 'failure rows use a human error title hook');
assert.match(mediaSource, /id="media-failure-inspector"[\s\S]*data-ui="media-failure-error-kind"/, 'the requested record keeps its raw error code in the inspector');
assert.doesNotMatch(mediaSource.match(/<table[^>]*data-ui="media-failure-table"[\s\S]*?<\/table>/)?.[0] ?? '', /media-failure-error-kind/, 'failure rows omit raw error codes');
assert.doesNotMatch(
  mediaSource,
  /<span className="font-semibold text-slate-950 dark:text-white">\{item\.errorCode\}<\/span>/,
  'failure rows must not use errorCode as the semibold title'
);
assert.doesNotMatch(
  mediaSource,
  /item\.siteId\} · \{formatBytes\(item\.sourceBytes\)\} · \{item\.finishedAt/,
  'failure rows must not pack site · size · time on one mid-dot line'
);
assert.match(mediaSource, /data-ui="media-failure-inspector-title"/, 'failure inspector uses a human title');
assert.doesNotMatch(
  mediaSource,
  /<h3 className="mt-2 admin-section-title text-slate-950 dark:text-white">\{selectedFailure\.errorCode\}<\/h3>/,
  'inspector h3 must not use the raw error code as the title'
);
assert.match(mediaSource, /data-ui="media-error-rank-title"/, 'advanced error ranking uses a human title');
assert.match(mediaSource, /data-ui="media-error-rank-kind"/, 'advanced error ranking keeps the raw code secondary');
assert.doesNotMatch(
  mediaSource,
  /<p className="truncate font-mono text-sm font-semibold text-slate-950 dark:text-white">\{item\.errorCode\}<\/p>/,
  'advanced ranking must not use mono font-semibold codes as titles'
);
assert.match(mediaSource, /data-ui="media-failure-item"/, 'failure rows keep the existing item hook for e2e');

assert.match(
  vectorLabelSource,
  /'site_knowledge\.embedding_provider_missing': \{ zh: '嵌入服务未配置', en: 'Embedding provider missing' \}/,
  'vector helper labels embedding_provider_missing'
);
assert.match(
  vectorLabelSource,
  /vector_search_timeout: \{ zh: '检索或嵌入超时', en: 'Search or embedding timed out' \}/,
  'vector helper labels vector_search_timeout'
);
assert.match(
  vectorLabelSource,
  /VECTOR_ERROR_FALLBACK: VectorErrorLabel = \{\s*zh: '其他向量错误',\s*en: 'Other vector error',/,
  'unknown vector errors use the short 其他向量错误 fallback'
);
assert.match(
  vectorLabelSource,
  /VECTOR_ERROR_EMPTY: VectorErrorLabel = \{\s*zh: '未提供错误码',\s*en: 'No error code provided',/,
  'missing vector error codes keep 未提供错误码'
);

assert.match(vectorSource, /import \{ vectorErrorDisplay \}/, 'vector page imports the shared display helper');
assert.match(vectorSource, /data-ui="vector-error-table"/, 'vector error queue uses a compact table');
assert.match(vectorSource, /data-ui="vector-error-title"/, 'vector queue uses a human title hook');
assert.match(vectorSource, /id="vector-error-inspector"[\s\S]*data-ui="vector-error-kind"/, 'vector inspector retains the raw error code');
assert.doesNotMatch(vectorSource.match(/<table[^>]*data-ui="vector-error-table"[\s\S]*?<\/table>/)?.[0] ?? '', /vector-error-kind/, 'vector queue omits raw codes');
assert.match(vectorSource, /\{c\('类型', 'Kind'\)\}/, 'vector queue keeps kind as its own column');
assert.match(vectorSource, /\{c\('次数', 'Count'\)\}/, 'vector queue keeps count as its own column');
assert.match(vectorSource, /\{c\('最后发生', 'Last seen'\)\}/, 'vector queue keeps last seen as its own column');
assert.doesNotMatch(
  vectorSource,
  /failureKind\(item\.kind\)\} · \{failureLabel\(item\.errorCode\)\}/,
  'vector queue must not pack kind · raw code into the title'
);
assert.doesNotMatch(vectorSource, /const failureLabel = /, 'vector page must not keep a raw-code failureLabel fallback');
assert.match(vectorSource, /data-ui="vector-error-inspector-title"/, 'vector inspector uses a human title');
assert.match(vectorSource, /data-ui="vector-error-item"/, 'vector rows keep the existing item hook for e2e');

assert.match(
  pluginErrorSource,
  /runtimecanceled: \{ zh: '运行被取消', en: 'Run cancelled' \}/,
  'plugin error helper keeps 运行被取消'
);
assert.match(
  pluginErrorSource,
  /'abilities\.callback_timeout': \{ zh: '能力回调超时', en: 'Ability callback timed out' \}/,
  'plugin error helper labels abilities.callback_timeout'
);
assert.match(
  pluginErrorSource,
  /PLUGIN_ERROR_FALLBACK: PluginErrorLabel = \{\s*zh: '其他运行错误',\s*en: 'Other runtime error',/,
  'unknown plugin errors use the short 其他运行错误 fallback'
);

assert.match(pluginSource, /import \{[^}]*\bpluginErrorLabel\b[^}]*\} from/, 'plugin page imports the shared error label');
assert.match(
  pluginSource,
  /function errorLabel\(locale: string, code: string\) \{\s*return pluginErrorLabel\(code, locale\);/,
  'plugin errorLabel delegates to the shared helper'
);
assert.doesNotMatch(
  pluginSource,
  /known\[code\.toLowerCase\(\)\] \? t\(known\[code\.toLowerCase\(\)\]\) : code/,
  'plugin errorLabel must not fall back to the raw errorCode as the title'
);
assert.match(pluginSource, /data-ui="plugin-problem-error-title"/, 'problems table uses a human error title hook');
const issueRows = pluginSource.match(/data-ui="plugin-error-group"[\s\S]*?<\/tr>/)?.[0] ?? '';
assert.ok(issueRows, 'the problems table has identifiable issue rows');
assert.doesNotMatch(issueRows, /<code|item\.(?:errorCode|eventKind)/, 'problems table never exposes raw error or event identifiers');
assert.match(pluginSource, /<code>\{selectedIssue\.errorCode\}<\/code>[\s\S]*?<code>\{selectedIssue\.eventKind\}<\/code>/, 'the inspector retains both exact identifiers');
assert.match(
  pluginSource,
  /title=\{selectedSummary \? summaryTitle\(selectedSummary\) : siteName\(inspectedSite\)\}/,
  'inspector uses the same readable issue title as the table'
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

console.log('admin observability readable errors batch 14 contract passed');
