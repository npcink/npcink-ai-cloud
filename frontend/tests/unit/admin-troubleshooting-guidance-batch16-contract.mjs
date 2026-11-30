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
  /2026-11-30 操作者授权第十六批：.*§2\.18/,
  'admin UI spec status must record the sixteenth-batch authorization'
);
assert.match(
  specSource,
  /## 2\.18 运行诊断检查器指引文案密度/,
  'admin UI spec must add §2.18 for inspector guidance copy density'
);
const specBatch = specSource.slice(specSource.indexOf('## 2.18'), specSource.indexOf('## 3.'));
assert.match(specBatch, /查看失败记录/, 'spec §2.18 keeps 查看失败记录 visible');
assert.match(specBatch, /从现在开始复核/, 'spec §2.18 keeps 从现在开始复核 visible');
assert.match(specBatch, /不得再作为检查器内始终可见的单独段落/, 'spec §2.18 forbids the recovery how-to as a solo visible paragraph');
assert.match(specBatch, /不得再作为两条或三条始终可见的正文段落/, 'spec §2.18 forbids stacked caveat paragraphs');
assert.match(specBatch, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 16 must leave the commercial freeze hint untouched');
assert.match(specSource, /## 2\.17 运行诊断时段评估带与检查器布局/, 'prior §2.17 stays in force');

assert.match(
  standardSource,
  /### 2\.17 Troubleshooting Inspector Guidance Copy Density/,
  'UI standard must record the guidance copy-density rules'
);
assert.match(
  standardSource,
  /### 2\.16 Troubleshooting Period-Assessment Band and Inspector Layout/,
  'prior English §2.16 stays in force; do not renumber it'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

assert.match(
  troubleshootingSource,
  /t\('admin\.troubleshooting\.start_review'\)/,
  '从现在开始复核 stays a visible labeled text action'
);
assert.match(
  troubleshootingSource,
  /data-ui="runtime-recovery-howto-hint"[\s\S]*issueVerification/,
  'recovery how-to lives in a hint beside 从现在开始复核'
);
assert.doesNotMatch(
  troubleshootingSource,
  /data-ui="runtime-verification-guidance" className="space-y-1 pt-1"/,
  'inspector guidance must not stack verification as always-visible paragraphs'
);
assert.doesNotMatch(
  troubleshootingSource,
  /<p><span className="font-semibold">\{t\('admin\.troubleshooting\.verify_title'\)\}/,
  '恢复核验 must not remain a semibold always-visible paragraph in the inspector'
);
assert.match(
  troubleshootingSource,
  /titleHint=\{investigationHintText \? <span data-ui=\{showInvestigationLimitsHint \? 'runtime-verification-guidance'/,
  'recovery and WordPress caveats sit in a title-adjacent hint'
);
assert.match(
  troubleshootingSource,
  /data-ui=\{showInvestigationLimitsHint \? 'runtime-recovery-limits'/,
  'combined outcome and WordPress caveats remain available as hint text'
);
assert.match(
  troubleshootingSource,
  /t\('admin\.troubleshooting\.verify_limits_combined'\)/,
  'combined outcome and WordPress caveats remain in the inspector hint copy'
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
  /providerFailureAction\(firstFailure\.reason, t\)/,
  'the one-line next-step instruction remains visible'
);
assert.doesNotMatch(
  troubleshootingSource,
  /limitation=\{firstFailure \? t\('admin\.troubleshooting\.sample_action_scope'\)/,
  'the sample-scope line must not remain a visible limitation paragraph'
);
assert.match(
  troubleshootingSource,
  /data-ui=\{firstFailure \? 'runtime-sample-action-scope'/,
  'the sample-scope meaning stays in the latest-failure title-adjacent hint'
);
assert.match(
  troubleshootingSource,
  /firstFailure \? t\('admin\.troubleshooting\.sample_action_scope'\)/,
  'the sample-scope i18n key remains in the inspector guidance'
);

assert.match(
  i18nSource,
  /'admin\.troubleshooting\.verify_limits_combined': '无新样本、仅其他功能成功或近期无错误（含旧错误移出窗口），均不能证明已恢复。WordPress 是否收到或采用，仍需站点侧确认。'/,
  'Chinese combined caveat preserves both limit meanings'
);
assert.match(
  i18nSource,
  /'admin\.troubleshooting\.verify_limits_combined': 'No new sample, success elsewhere, or no recent errors \(including errors leaving the window\) does not establish recovery\. Confirm WordPress receipt or adoption at the site\.'/,
  'English combined caveat preserves both limit meanings'
);
assert.match(
  i18nSource,
  /'admin\.troubleshooting\.verify_outcome': '处理后点“从现在开始复核”，下一次同类自然业务运行后刷新，核对终态与调用证据。'/,
  'Chinese recovery how-to meaning remains in i18n'
);
assert.match(
  i18nSource,
  /'admin\.troubleshooting\.failure_step_unknown': "通过运行记录详情中的请求编号和发生时间检查服务日志，先定位原因。"/,
  'Chinese next-step instruction remains in i18n'
);

assert.match(
  guidanceSource,
  /titleHint\?: ReactNode;/,
  'AdminActionGuidance accepts an optional title-adjacent hint without requiring it'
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
assert.match(
  troubleshootingSource,
  /data-ui="runtime-issue-evidence"[\s\S]*table className="w-auto/,
  'the 按功能拆分 table stays w-auto'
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
  /<button type="submit" className="btn btn-primary">\s*\{t\('admin\.audit_workspace\.apply_filters'/,
  'audit Apply filters stays a visible labeled control'
);
assert.match(
  auditSource,
  /<Link href=\{pathname\} className="btn btn-secondary">\s*\{t\('admin\.audit_workspace\.clear_filters'/,
  'audit 清除筛选 stays a Link'
);

console.log('admin troubleshooting guidance batch 16 contract passed');
