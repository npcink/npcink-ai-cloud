import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const troubleshootingSource = readFileSync(fromFrontendRoot('src/app/admin/troubleshooting/page.tsx'), 'utf8');
const guidanceSource = readFileSync(fromFrontendRoot('src/components/admin/AdminActionGuidance.tsx'), 'utf8');
const i18nSource = readFileSync(fromFrontendRoot('src/lib/i18n.ts'), 'utf8');
const cssSource = readFileSync(fromFrontendRoot('src/app/globals.css'), 'utf8');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const supportSource = readFileSync(fromFrontendRoot('src/features/admin/support-requests/SupportRequestsWorkspace.tsx'), 'utf8');
const auditSource = readFileSync(fromFrontendRoot('src/features/admin/audit/AdminAuditWorkspace.tsx'), 'utf8');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');

assert.match(
  specSource,
  /2026-11-30 操作者授权第十九批：.*§2\.22/,
  'admin UI spec status must record the nineteenth-batch authorization'
);
assert.match(
  specSource,
  /## 2\.22 运行诊断检查器标题与样本范围提示/,
  'admin UI spec must add §2.22 for inspector header and sample-scope hints'
);
assert.match(specSource, /## 2\.21 登录标题与套餐徽章字号/, 'prior §2.21 stays in force; do not renumber it');
assert.match(specSource, /## 2\.18 运行诊断检查器指引文案密度/, 'prior §2.18 stays in force; do not renumber it');
assert.match(specSource, /## 2\.17 运行诊断时段评估带与检查器布局/, 'prior §2.17 stays in force; do not renumber it');

const specBatch = specSource.slice(specSource.indexOf('## 2.22'), specSource.indexOf('## 3.'));
assert.match(specBatch, /一个标题、一段描述/, '§2.22 states the one title + one description rule');
assert.match(specBatch, /恢复待验证/, '§2.22 names 恢复待验证');
assert.match(specBatch, /不得再作为检查器问题标题行上的可见文本/, '§2.22 forbids the title-row recovery status');
assert.match(specBatch, /failure_recovery_unverified/, '§2.22 keeps unverified-recovery meaning in the title hint');
assert.match(specBatch, /sample_action_scope/, '§2.22 names the sample-scope key');
assert.match(specBatch, /不得再作为指引块内始终可见的正文或副标题段落/, '§2.22 forbids the sample-scope body paragraph');
assert.match(specBatch, /从现在开始复核/, '§2.22 keeps 从现在开始复核 visible in the period band');
assert.match(specBatch, /查看失败记录/, '§2.22 keeps 查看失败记录 visible');
assert.match(specBatch, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 19 must leave the commercial freeze hint untouched');
assert.match(specBatch, /本批不改登录页或套餐页/, 'batch 19 leaves login and plans typography alone');

assert.match(
  standardSource,
  /### 2\.21 Troubleshooting Inspector Header and Sample-Scope Hints/,
  'UI standard must record the inspector header and sample-scope rules'
);
assert.match(
  standardSource,
  /### 2\.20 Login Title and Plan Badge Type Scale/,
  'prior English §2.20 stays in force; do not renumber it'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

assert.doesNotMatch(
  troubleshootingSource,
  /t\('admin\.troubleshooting\.recovery_pending'\)/,
  '恢复待验证 must not remain a visible title-row label'
);
assert.doesNotMatch(
  troubleshootingSource,
  /data-ui="provider-recovery-status" className="shrink-0 text-xs text-amber-700/,
  'the inspector title row must not keep an amber recovery-status chip'
);
assert.match(
  troubleshootingSource,
  /data-ui="provider-recovery-status">[\s\S]*AdminHelpTip label=\{issueHeaderHint\}/,
  'unverified-recovery meaning lives in the issue-title hint for provider errors'
);
assert.match(
  troubleshootingSource,
  /failure_recovery_unverified/,
  'the longer unverified-recovery copy remains available as hint text'
);
assert.doesNotMatch(
  troubleshootingSource,
  /limitation=\{firstFailure \? t\('admin\.troubleshooting\.sample_action_scope'\)/,
  'sample-scope must not be passed as a visible limitation paragraph'
);
assert.match(
  troubleshootingSource,
  /data-ui=\{firstFailure \? 'runtime-sample-action-scope'/,
  'sample-scope is marked on the latest-failure title-adjacent hint'
);
assert.match(
  troubleshootingSource,
  /firstFailure \? t\('admin\.troubleshooting\.sample_action_scope'\)/,
  'sample-scope copy remains in the latest-failure hint cluster'
);
assert.match(
  troubleshootingSource,
  /titleHint=\{investigationHintText \? <span data-ui=\{showInvestigationLimitsHint \? 'runtime-verification-guidance'/,
  'recovery and WordPress caveats stay in a title-adjacent hint when applicable'
);
assert.match(
  troubleshootingSource,
  /data-ui=\{showInvestigationLimitsHint \? 'runtime-recovery-limits'/,
  'combined outcome and WordPress caveats remain available as hint text'
);

assert.match(
  troubleshootingSource,
  /providerFailureAction\(firstFailure\.reason, t\)/,
  'the one-line next-step instruction remains visible'
);
assert.match(
  troubleshootingSource,
  /t\('admin\.troubleshooting\.inspect_failures'\)/,
  '查看失败记录 stays a visible labeled action'
);
assert.match(
  troubleshootingSource,
  /t\('admin\.troubleshooting\.view_suppliers'\)/,
  '查看供应商连接 stays a visible labeled action'
);
assert.match(
  troubleshootingSource,
  /t\('admin\.troubleshooting\.view_runtime_profiles'\)/,
  '查看运行配置 stays a visible labeled action'
);
assert.match(
  troubleshootingSource,
  /t\('admin\.troubleshooting\.failure_export'\)/,
  '下载排查资料 stays a visible labeled action'
);
assert.doesNotMatch(
  troubleshootingSource,
  /inspect_failures[\s\S]{0,80}sr-only|sr-only[\s\S]{0,80}inspect_failures/,
  '查看失败记录 must not become sr-only'
);

assert.match(
  troubleshootingSource,
  /t\('admin\.troubleshooting\.start_review'\)/,
  '从现在开始复核 stays a visible labeled text action'
);
assert.doesNotMatch(
  troubleshootingSource,
  /start_review[\s\S]{0,80}sr-only|sr-only[\s\S]{0,80}start_review/,
  '从现在开始复核 must not become sr-only'
);

assert.match(
  i18nSource,
  /'admin\.troubleshooting\.failure_recovery_unverified': "恢复待验证：其他功能成功或近期没有错误，都不能证明这个任务已恢复。"/,
  'Chinese unverified-recovery meaning remains in i18n'
);
assert.match(
  i18nSource,
  /'admin\.troubleshooting\.sample_action_scope': '仅针对最近返回的失败样本；其他失败请逐条核查。'/,
  'Chinese sample-scope meaning remains in i18n'
);
assert.match(
  i18nSource,
  /'admin\.troubleshooting\.failure_step_unknown': "通过运行记录详情中的请求编号和发生时间检查服务日志，先定位原因。"/,
  'Chinese next-step instruction remains in i18n'
);

assert.match(
  guidanceSource,
  /titleHint \? <span className="inline-flex items-center">\{title\}\{titleHint\}<\/span> : title/,
  'the title hint is page-opt-in and does not change callers that omit it'
);

assert.match(
  troubleshootingSource,
  /data-ui="runtime-period-assessment" className="flex flex-wrap items-start gap-x-4 gap-y-2/,
  'batch 15 packed period-assessment band stays in force'
);
assert.match(
  cssSource,
  /@media \(min-width: 1280px\) \{\s*\[data-ui="runtime-diagnostic-overview-grid"\] \{\s*grid-template-columns: minmax\(0, 36rem\) max-content;/,
  'batch 15 two-column overview stays in force'
);

assert.match(loginSource, /text-\[length:var\(--admin-font-title\)\]/, 'login page title stays on the default admin title token');
assert.doesNotMatch(loginSource, /text-3xl/, 'login page title is not retouched back to text-3xl');
assert.match(
  supportSource,
  /view-pill|data-ui="support-view"|admin.support_requests_view/,
  'support workspace file still exists for the view-pill contract to stay out of this batch'
);
assert.match(
  auditSource,
  /<button type="submit" className="btn btn-primary">\s*\{t\('admin\.audit_workspace\.apply_filters'/,
  'audit Apply filters stays a visible labeled control'
);
assert.match(
  auditSource,
  /<Link href=\{pathname\} className="btn btn-secondary">\s*\{t\('admin\.audit_workspace\.clear_filters'/,
  'audit 清除筛选 stays a Link'
);

console.log('admin troubleshooting inspector hints batch 19 contract passed');
