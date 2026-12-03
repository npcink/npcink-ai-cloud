import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const vectorSource = readFileSync(fromFrontendRoot('src/app/admin/vector-observability/page.tsx'), 'utf8');
const vectorGuidanceSource = readFileSync(fromFrontendRoot('src/features/admin/observability/vector-guidance.ts'), 'utf8');
const mediaSource = readFileSync(fromFrontendRoot('src/app/admin/media-observability/page.tsx'), 'utf8');
const feedbackSource = readFileSync(fromFrontendRoot('src/app/admin/agent-feedback/page.tsx'), 'utf8');
const siteSource = readFileSync(fromFrontendRoot('src/app/admin/sites/[siteId]/page.tsx'), 'utf8');
const accountSource = readFileSync(fromFrontendRoot('src/app/admin/accounts/[accountId]/page.tsx'), 'utf8');
const guidanceSource = readFileSync(fromFrontendRoot('src/components/admin/AdminActionGuidance.tsx'), 'utf8');
const i18nSource = readFileSync(fromFrontendRoot('src/lib/i18n.ts'), 'utf8');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const supportSource = readFileSync(fromFrontendRoot('src/features/admin/support-requests/SupportRequestsWorkspace.tsx'), 'utf8');
const auditSource = readFileSync(fromFrontendRoot('src/features/admin/audit/AdminAuditWorkspace.tsx'), 'utf8');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');

assert.match(
  specSource,
  /2026-11-30 操作者授权第十七批：.*§2\.19–§2\.20/,
  'admin UI spec status must record the seventeenth-batch authorization'
);
assert.match(
  specSource,
  /## 2\.19 观测页历史与样本限制文案密度/,
  'admin UI spec must add §2.19 for observability copy density'
);
assert.match(
  specSource,
  /## 2\.20 站点详情与客户概况指标簇/,
  'admin UI spec must add §2.20 for packed stat clusters'
);
assert.match(specSource, /## 2\.18 运行诊断检查器指引文案密度/, 'prior §2.18 stays in force; do not renumber it');
assert.match(specSource, /## 2\.17 运行诊断时段评估带与检查器布局/, 'prior §2.17 stays in force; do not renumber it');

const specCopy = specSource.slice(specSource.indexOf('## 2.19'), specSource.indexOf('## 2.20'));
assert.match(specCopy, /不得再作为始终可见的单独正文/, '§2.19 forbids the vector history caveat as a solo body line');
assert.match(specCopy, /查看运行诊断/, '§2.19 keeps 查看运行诊断 visible');
assert.match(specCopy, /不得在检查器（`data-ui="vector-failure-guidance"`）再重复同一说明/, '§2.19 forbids inspector duplication of the same caveat');
assert.match(specCopy, /不证明 WordPress 保存或采纳/, '§2.19 retains the media WordPress-adoption meaning');
assert.match(specCopy, /图片衍生处理为只读历史/, '§2.19 keeps the media pause/scope line once');
assert.match(specCopy, /不得再把接受动作\/证据偏弱\/步骤错误的计数作为始终可见正文/, '§2.19 forbids restating MetricStrip counts');
assert.match(specCopy, /10\.88px \/ 0\.18em/, '§2.19 parks the MetricStrip typography');
assert.match(specCopy, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 17 must leave the commercial freeze hint untouched');

const specCluster = specSource.slice(specSource.indexOf('## 2.20'), specSource.indexOf('## 3.'));
assert.match(specCluster, /不得再用 `md:grid-cols-3`、`justify-between` 或 `1fr`/, '§2.20 forbids mid-gap stat stretch on site detail');
assert.match(specCluster, /打开覆盖/, '§2.20 keeps 打开覆盖 visible');
assert.match(specCluster, /改为标题旁提示，含义不得删除/, '§2.20 folds repeated account copy into a hint');
assert.match(specCluster, /客户访问状态 \/ 套餐 \/ 覆盖状态/, '§2.20 packs the account overview stats');

assert.match(
  standardSource,
  /### 2\.18 Observability History and Sample-Limit Copy Density/,
  'UI standard must record the observability copy-density rules'
);
assert.match(
  standardSource,
  /### 2\.19 Site Detail and Account Overview Packed Stat Clusters/,
  'UI standard must record the packed stat-cluster rules'
);
assert.match(
  standardSource,
  /### 2\.17 Troubleshooting Inspector Guidance Copy Density/,
  'prior English §2.17 stays in force; do not renumber it'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

// 1) Vector history caveat is a hint, not a solo always-visible body line.
assert.doesNotMatch(
  vectorSource,
  /<p data-ui="vector-signal-scope"/,
  'vector history caveat must not be a solo always-visible paragraph'
);
assert.match(
  vectorSource,
  /data-ui="vector-signal-scope"[\s\S]{0,400}AdminHelpTip[\s\S]{0,200}未核实当前恢复状态/,
  'vector history caveat lives in a title-adjacent hint beside 所选时段信号'
);
assert.match(
  vectorSource,
  /<Link className="text-blue-700 underline dark:text-blue-300" href=\{diagnosticHref\}>\{c\('查看运行诊断', 'View runtime diagnostics'\)\}<\/Link>/,
  '查看运行诊断 remains a visible labeled action'
);
assert.doesNotMatch(
  vectorSource,
  /explanation=\{c\(\.\.\.guidance\.meaning\)\}/,
  'vector handling guidance must not stack meaning as an always-visible explanation paragraph'
);
assert.match(
  vectorSource,
  /titleHint=\{\([\s\S]*data-ui="vector-handling-limits"[\s\S]*guidance\.hint \?\? guidance\.meaning/,
  'vector handling meaning and recovery limits sit in a title-adjacent hint'
);
assert.match(
  vectorSource,
  /nextStep=\{<>\{c\('下一步：', 'Next: '\)\}\{c\(\.\.\.guidance\.next\)\}<\/>\}/,
  'vector handling guidance keeps one visible next-step line'
);
assert.match(
  vectorGuidanceSource,
  /处理后用新的正常业务结果核实，刷新只重读记录。/,
  'vector recovery caveat meaning remains in guidance copy'
);
assert.match(
  vectorGuidanceSource,
  /也不能说明当前仍不可用。/,
  'vector current-availability caveat remains in failure guidance copy'
);
assert.match(
  vectorSource,
  /data-ui="vector-failure-limits"[\s\S]{0,200}selectedFailureGuidance\.meaning/,
  'selected-error meaning is a hint, not a stacked inspector paragraph'
);
assert.doesNotMatch(
  vectorSource,
  /<p className="text-slate-600 dark:text-slate-300">\{c\(\.\.\.selectedFailureGuidance\.meaning\)\}<\/p>/,
  'inspector must not restack failure meaning as an always-visible paragraph'
);
assert.match(
  vectorSource,
  /\{c\('下一步：', 'Next: '\)\}\{c\(\.\.\.selectedFailureGuidance\.next\)\}/,
  'inspector keeps one error-specific next-step line'
);
assert.match(
  vectorSource,
  /selectedFailureGuidance\.settings \? <Link className="text-blue-700 underline dark:text-blue-300" href="\/admin\/vector-settings">\{c\('核对向量配置', 'Check vector configuration'\)\}<\/Link>/,
  '核对向量配置 remains a visible labeled action when shown'
);
assert.match(
  guidanceSource,
  /titleHint\?: ReactNode;/,
  'AdminActionGuidance titleHint stays optional and page-opt-in'
);

// 2) Media 口径/WordPress is a hint; pause/scope still present once; table unstretched.
assert.match(
  mediaSource,
  /hintDataUi="media-history-scope"/,
  'media pause/scope line is attached to the page-title hint'
);
assert.match(
  mediaSource,
  /图片衍生处理为只读历史；新衍生及优化任务已暂停/,
  'media pause/scope meaning remains present once'
);
assert.doesNotMatch(
  mediaSource,
  /<p data-ui="media-history-scope"/,
  'media pause/scope must not remain an always-visible paragraph'
);
assert.match(
  mediaSource,
  /data-ui="media-delivery-limits"[\s\S]{0,500}不证明 WordPress 保存或采纳/,
  'media delivery 口径 and WordPress-adoption meaning live in a title-adjacent hint'
);
assert.doesNotMatch(
  mediaSource,
  /<p className="mt-1 text-xs text-slate-500">\{targetFormat \? c\('当前格式仅统计关联衍生任务的交付/,
  'media must not keep the long 口径 + WordPress paragraph always visible under the heading'
);
assert.match(
  mediaSource,
  /data-ui="media-delivery-comparison" className="w-auto/,
  'media delivery table stays w-auto and is not stretched'
);

// 3) Agent feedback: no redundant basis line; sample-limit/WP meaning as a hint.
assert.doesNotMatch(
  feedbackSource,
  /data-ui="feedback-quality-basis"/,
  'feedback quality basis must not remain an always-visible restatement of the MetricStrip'
);
assert.doesNotMatch(
  feedbackSource,
  /admin\.agent_feedback\.quality_basis/,
  'feedback page must not render the count-restating quality_basis line'
);
assert.match(
  feedbackSource,
  /descriptionDisplay="hint"/,
  'sample-limit and WordPress-boundary meaning sit in a title-adjacent header hint'
);
assert.match(
  i18nSource,
  /'admin\.agent_feedback\.desc': '来自本地运营反馈的只读质量信号。这些比例仅描述样本，不代表保存采纳率或质量通过。Cloud 只汇总反馈用于评估；WordPress 审批、预检和最终写入仍留在本地。'/,
  'Chinese feedback hint preserves sample-limit and WordPress-boundary meanings'
);
assert.match(
  i18nSource,
  /'admin\.agent_feedback\.desc': 'Read-only quality signals from local operator feedback\. These ratios describe the sample only; they do not represent saved adoption or a quality pass\. Cloud summarizes feedback for evaluation; WordPress approval, preflight, and final writes stay local\.'/,
  'English feedback hint preserves sample-limit and WordPress-boundary meanings'
);
assert.doesNotMatch(
  feedbackSource,
  /admin\.agent_feedback\.no_quality_sample/,
  'empty-queue sample caveat is not a second always-visible sentence'
);
assert.doesNotMatch(
  feedbackSource,
  /rounded-xl bg-slate-50[\s\S]{0,160}admin\.agent_feedback\.issue_boundary/,
  'inspector must not restack the WordPress-boundary caveat as a boxed paragraph'
);
assert.match(
  feedbackSource,
  /summaryItems=\{data \? \[/,
  'header MetricStrip cluster remains the place for the counts'
);
assert.doesNotMatch(
  feedbackSource,
  /10\.88px|0\.18em|tracking-\[0\.18em\]/,
  'this batch must not restyle parked MetricStrip typography in the feedback page'
);

// 4) Site-detail packed cluster; keep coverage and cooldown actions.
const siteWatch = siteSource.match(/data-ui="site-commercial-watch"[\s\S]{0,280}/);
assert.ok(siteWatch, 'site detail exposes a packed commercial-watch cluster');
assert.match(siteWatch[0], /flex flex-wrap items-start gap-x-6/, 'site commercial watch is a packed flex-wrap cluster');
assert.doesNotMatch(siteWatch[0], /md:grid-cols-3|justify-between|grid-cols-\[|1fr/, 'site commercial watch must not use a mid-gap 1fr / justify-between / 3-col split');
assert.match(
  siteSource,
  /data-ui="site-relink-policy"/,
  'site relink / cooldown disclosure stays in place'
);
assert.match(
  siteSource,
  /btn btn-primary[\s\S]{0,80}nextStep\.label/,
  '打开覆盖 / next-step action stays a visible labeled control'
);

// 5) Account overview packed cluster and title-adjacent hint.
assert.match(
  accountSource,
  /data-ui="account-overview-posture-hint"[\s\S]{0,280}postureDescription[\s\S]{0,80}nextStepDescription/,
  'account overview folds the repeated title and next-step copy into a title-adjacent hint'
);
assert.doesNotMatch(
  accountSource.slice(
    accountSource.indexOf('data-ui="account-overview-posture"'),
    accountSource.indexOf('AccountOperatorProfileEditor')
  ),
  /<p className="text-sm text-slate-600 dark:text-slate-300">\{postureDescription\}<\/p>/,
  'account overview must not keep the repeating posture description as an always-visible paragraph'
);
assert.doesNotMatch(
  accountSource.slice(
    accountSource.indexOf('data-ui="account-overview-posture"'),
    accountSource.indexOf('AccountOperatorProfileEditor')
  ),
  /<p className="text-sm text-slate-600 dark:text-slate-300">\{nextStepDescription\}<\/p>/,
  'account overview must not keep the go-look-at-other-tabs line as an always-visible paragraph'
);
const accountStats = accountSource.match(/data-ui="account-overview-stats"[\s\S]{0,280}/);
assert.ok(accountStats, 'account overview exposes a packed stats cluster');
assert.match(accountStats[0], /flex flex-wrap items-start gap-x-6/, 'account overview stats are a packed flex-wrap cluster');
assert.doesNotMatch(accountStats[0], /md:grid-cols-3|justify-between|grid-cols-\[|1fr/, 'account overview stats must not use a mid-gap 1fr / justify-between / 3-col split');

// MUST NOTs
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
assert.match(
  i18nSource,
  /admin\.commercial_freeze_hint/,
  'commercial freeze hint key remains in i18n and is not deleted'
);

console.log('admin copy-density and packed-stats batch 17 contract passed');
