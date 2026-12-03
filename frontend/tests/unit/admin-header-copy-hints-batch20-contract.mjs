import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');
const i18nSource = readFileSync(fromFrontendRoot('src/lib/i18n.ts'), 'utf8');
const headerSource = readFileSync(fromFrontendRoot('src/components/backoffice/BackofficeScaffold.tsx'), 'utf8');
const drawerSource = readFileSync(fromFrontendRoot('src/components/admin/AdminContextDrawer.tsx'), 'utf8');
const subscriptionDetailSource = readFileSync(fromFrontendRoot('src/app/admin/subscriptions/[subscriptionId]/page.tsx'), 'utf8');
const accountSource = readFileSync(fromFrontendRoot('src/app/admin/accounts/[accountId]/page.tsx'), 'utf8');
const usageSource = readFileSync(fromFrontendRoot('src/app/admin/usage-statistics/page.tsx'), 'utf8');
const mediaSource = readFileSync(fromFrontendRoot('src/app/admin/media-observability/page.tsx'), 'utf8');
const pluginSource = readFileSync(fromFrontendRoot('src/app/admin/plugin-observability/page.tsx'), 'utf8');
const auditSource = readFileSync(fromFrontendRoot('src/features/admin/audit/AdminAuditWorkspace.tsx'), 'utf8');
const supplierSource = readFileSync(fromFrontendRoot('src/app/admin/ai-resources/page.tsx'), 'utf8');
const economicsSource = readFileSync(fromFrontendRoot('src/app/admin/economics/page.tsx'), 'utf8');
const settingsSource = readFileSync(fromFrontendRoot('src/app/admin/service-settings/page.tsx'), 'utf8');
const supportSource = readFileSync(fromFrontendRoot('src/features/admin/support-requests/SupportRequestsWorkspace.tsx'), 'utf8');
const subscriptionsSource = readFileSync(fromFrontendRoot('src/app/admin/subscriptions/page.tsx'), 'utf8');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const accessSource = readFileSync(fromFrontendRoot('src/features/admin/accounts/CustomerAccessPanel.tsx'), 'utf8');

assert.match(
  specSource,
  /2026-11-30 操作者授权第二十批：.*§2\.23/,
  'admin UI spec status must record the twentieth-batch authorization'
);
assert.match(
  specSource,
  /## 2\.23 管理后台标题旁提示的通用文案密度/,
  'admin UI spec must add §2.23 for the page-wide header hint rule'
);
assert.match(specSource, /## 2\.22 运行诊断检查器标题与样本范围提示/, 'prior §2.22 stays in force; do not renumber it');
assert.match(specSource, /## 2\.21 登录标题与套餐徽章字号/, 'prior §2.21 stays in force; do not renumber it');

const specBatch = specSource.slice(specSource.indexOf('## 2.23'), specSource.indexOf('## 3.'));
assert.match(specBatch, /一个标题、一段描述/, '§2.23 states the one title + one description rule');
assert.match(specBatch, /请刷新本期用量统计/, '§2.23 keeps the subscription next-step visible');
assert.match(specBatch, /刷新本期账单统计/, '§2.23 keeps 刷新本期账单统计 visible');
assert.match(specBatch, /account-commercial-posture-hint/, '§2.23 names the commercial coverage hint');
assert.match(specBatch, /usage-source-note/, '§2.23 names the usage source note');
assert.match(specBatch, /media-history-scope/, '§2.23 names the media history scope');
assert.match(specBatch, /plugin_obs_no_errors/, '§2.23 names the plugin no-errors caveat');
assert.match(specBatch, /audit_workspace\.boundary/, '§2.23 moves the audit boundary out of scope');
assert.match(specBatch, /supplier_scope/, '§2.23 moves the supplier count qualifier out of scope');
assert.match(specBatch, /snapshot_note/, '§2.23 folds the economics snapshot note');
assert.match(specBatch, /provider-budget-runtime-state/, '§2.23 folds budget occupancy 口径');
assert.match(specBatch, /support_requests_inspector_boundary/, '§2.23 folds the support inspector boundary');
assert.match(specBatch, /subscriptions\.inspector_boundary/, '§2.23 folds the subscription inspector boundary');
assert.match(specBatch, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 20 must leave the commercial freeze hint untouched');
assert.match(specBatch, /本批不改登录页或套餐页字号/, 'batch 20 leaves login and plans typography alone');
assert.match(specBatch, /这不代表欠费或服务已受阻/, 'subscription queue row reasons stay on the row');

assert.match(
  standardSource,
  /### 2\.22 Admin Header Hint Copy Density/,
  'UI standard must record the page-wide header hint rule'
);
assert.match(
  standardSource,
  /### 2\.21 Troubleshooting Inspector Header and Sample-Scope Hints/,
  'prior English §2.21 stays in force; do not renumber it'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

assert.match(headerSource, /titleHint\?: string;/, 'shared page header accepts a title-adjacent caveat hint');
assert.match(headerSource, /hintDataUi\?: string;/, 'shared page header can mark a description hint');
assert.match(drawerSource, /headerAccessory\?: ReactNode;/, 'support drawer can place a title-adjacent hint');

assert.match(
  subscriptionDetailSource,
  /data-ui="subscription-conclusion-hint"[\s\S]*AdminHelpTip label=\{conclusionHint\}/,
  'subscription conclusion caveats live in the conclusion title hint'
);
assert.match(
  subscriptionDetailSource,
  /current_conclusion_snapshot_next/,
  'subscription snapshot follow-up keeps a next-step-only visible sentence'
);
assert.doesNotMatch(
  subscriptionDetailSource,
  /<p className="text-xs text-slate-500 dark:text-slate-400">\{t\('admin\.subscription_detail\.period_boundary'/,
  'period-end caveat must not remain an always-visible paragraph'
);
assert.match(
  subscriptionDetailSource,
  /snapshot_refresh_action/,
  '刷新本期账单统计 action remains in the subscription detail source'
);

assert.match(
  accountSource,
  /data-ui="account-commercial-posture-hint"[\s\S]{0,200}nextStepDescription/,
  'account commercial coverage folds nextStepDescription into a title-adjacent hint'
);
assert.doesNotMatch(
  accountSource.slice(accountSource.indexOf('id="coverage-actions"'), accountSource.indexOf('AccountPaymentOrders')),
  /<p className="mt-1 text-sm text-gray-600 dark:text-gray-300">\{nextStepDescription\}<\/p>/,
  'commercial coverage must not keep nextStepDescription as an always-visible paragraph'
);

assert.match(usageSource, /hintDataUi=\{qualityView \? undefined : 'usage-source-note'\}/, 'usage source 口径 is attached to the page-title hint');
assert.match(usageSource, /usageHeaderHint/, 'usage header hint combines intro, source, and sample-limit copy');
assert.doesNotMatch(usageSource, /<p data-ui="usage-source-note"/, 'usage source note must not remain a visible paragraph');
assert.doesNotMatch(usageSource, /possibly_truncated \? <span className="w-full text-xs font-semibold text-amber-700">/, 'truncated sample-limit must not remain a visible banner');
assert.match(usageSource, /usage-test-scope/, 'technical-validation scope links remain available');

assert.match(mediaSource, /hintDataUi="media-history-scope"/, 'media history scope is attached to the page-title hint');
assert.doesNotMatch(mediaSource, /<p data-ui="media-history-scope"/, 'media history scope must not remain a visible paragraph');
assert.match(
  mediaSource,
  /data-ui="media-delivery-limits"[\s\S]{0,900}targetFormat \? c\('当前格式仅统计关联衍生任务的交付/,
  'format-filter delivery caveat joins the delivery title hint'
);
assert.doesNotMatch(
  mediaSource,
  /targetFormat \? <p className="mt-1 text-xs text-slate-500">/,
  'format-filter delivery caveat must not remain a visible paragraph'
);

assert.match(
  pluginSource,
  /admin\.plugin_obs_no_errors/,
  'plugin no-errors caveat remains in the page source as hint copy'
);
assert.doesNotMatch(
  pluginSource,
  /data-ui="plugin-obs-header-disclaimer"[\s\S]{0,400}admin\.plugin_obs_no_errors/,
  'plugin no-errors caveat must not remain the visible disclaimer'
);
assert.match(
  pluginSource,
  /data-ui="plugin-recent-meta"[\s\S]{0,400}BackofficeInfoHint/,
  'recent-reports meta lives in the table title hint'
);
assert.doesNotMatch(
  pluginSource,
  /<p data-ui="plugin-recent-meta"/,
  'recent-reports meta must not remain a visible paragraph'
);

assert.doesNotMatch(
  auditSource,
  /scope=\{t\(\s*'admin\.audit_workspace\.boundary'/,
  'audit boundary must not occupy the visible scope slot'
);
assert.match(
  auditSource,
  /admin\.audit_workspace\.description[\s\S]{0,400}admin\.audit_workspace\.boundary/,
  'audit boundary is combined into the title hint with the page description'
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

assert.doesNotMatch(supplierSource, /scope=\{t\('admin\.hierarchy\.supplier_scope'\)\}/, 'supplier count qualifier must not occupy visible scope');
assert.match(supplierSource, /titleHint=\{t\('admin\.hierarchy\.supplier_scope'\)\}/, 'supplier count qualifier lives in the title hint');
assert.match(supplierSource, /action_add_model_supplier/, '添加模型供应商 stays a visible action');

assert.match(economicsSource, /titleHint=\{t\('admin\.economics\.snapshot_note'\)\}/, 'economics snapshot note lives in the title hint');
assert.doesNotMatch(economicsSource, /<p className="text-xs text-slate-500">\{t\('admin\.economics\.snapshot_note'\)\}<\/p>/, 'economics snapshot note must not remain a visible paragraph');
assert.match(economicsSource, /local_scope/, 'local-bills 仅本地估算 tip remains');

assert.match(
  settingsSource,
  /data-ui="provider-budget-runtime-hint"[\s\S]*provider_budget_runtime_desc/,
  'budget occupancy 口径 lives in the subsection title hint'
);
assert.doesNotMatch(
  settingsSource,
  /<p className="text-xs text-slate-500 dark:text-slate-400">\{t\('admin\.service_settings\.provider_budget_runtime_desc'/,
  'budget occupancy 口径 must not remain a visible paragraph'
);
assert.match(settingsSource, /provider_budget_runtime_empty_short/, 'empty occupancy keeps a short visible line');
assert.match(settingsSource, /保存估算预算|provider_budget_save|save_budget|保存估算/, 'save budget control remains in source');

assert.match(
  supportSource,
  /data-ui="support-inspector-boundary-hint"[\s\S]*support_requests_inspector_boundary/,
  'support inspector boundary lives in the drawer title hint'
);
assert.doesNotMatch(
  supportSource,
  /<p className="text-xs leading-5 text-slate-500 dark:text-slate-400">\{t\('admin\.support_requests_inspector_boundary'/,
  'support inspector boundary must not remain a footer paragraph'
);
assert.match(supportSource, /support_requests_open_conversation_action/, '打开会话 stays visible');
assert.match(supportSource, /support_requests_edit_action/, '编辑处理 stays visible');

assert.match(
  subscriptionsSource,
  /data-ui="subscription-inspector-boundary-hint"[\s\S]*admin\.subscriptions\.inspector_boundary/,
  'subscription inspector boundary lives in the drawer title hint'
);
assert.doesNotMatch(
  subscriptionsSource,
  /<p className="text-xs leading-5 text-slate-500 dark:text-slate-400">[\s\S]{0,80}admin\.subscriptions\.inspector_boundary/,
  'subscription inspector boundary must not remain a footer paragraph'
);
assert.match(
  subscriptionsSource,
  /reason_snapshot_|这不代表欠费|does not mean overdue|paymentNotFailure|不代表欠费/,
  'subscription queue row reasons remain in the list source'
);

assert.match(loginSource, /text-\[length:var\(--admin-font-title\)\]/, 'login typography stays on the batch 18 token');
assert.doesNotMatch(loginSource, /text-3xl/, 'login page title no longer uses text-3xl');
assert.match(i18nSource, /admin\.commercial_freeze_hint/, 'commercial freeze hint key remains in i18n and is not deleted');
assert.match(accessSource, /admin\.account_detail\.access_boundary/, 'access action boundary stays a visible playbook line');

console.log('admin header copy-hints batch 20 contract passed');
