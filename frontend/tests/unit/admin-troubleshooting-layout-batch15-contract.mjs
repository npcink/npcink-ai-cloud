import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const troubleshootingSource = readFileSync(fromFrontendRoot('src/app/admin/troubleshooting/page.tsx'), 'utf8');
const cssSource = readFileSync(fromFrontendRoot('src/app/globals.css'), 'utf8');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const supportSource = readFileSync(fromFrontendRoot('src/features/admin/support-requests/SupportRequestsWorkspace.tsx'), 'utf8');
const auditSource = readFileSync(fromFrontendRoot('src/features/admin/audit/AdminAuditWorkspace.tsx'), 'utf8');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');

assert.match(
  specSource,
  /2026-11-28 操作者授权第十五批：.*§2\.17/,
  'admin UI spec status must record the fifteenth-batch authorization'
);
assert.match(
  specSource,
  /## 2\.17 运行诊断时段评估带与检查器布局/,
  'admin UI spec must add §2.17 for the troubleshooting layout rules'
);
const specBatch = specSource.slice(specSource.indexOf('## 2.17'), specSource.indexOf('## 3.'));
assert.match(specBatch, /runtime-period-assessment/, 'spec §2.17 names the period-assessment band');
assert.match(specBatch, /从现在开始复核/, 'spec §2.17 keeps 从现在开始复核 visible');
assert.match(specBatch, /history_not_recovery/, 'spec §2.17 moves the history caveat into a hint');
assert.match(specBatch, /不得再作为始终可见的整行主文本/, 'spec §2.17 forbids a solo always-visible caveat line');
assert.match(specBatch, /标题、次数与严重程度放在同一行/, 'spec §2.17 requires compact issue rows');
assert.match(specBatch, /按功能拆分/, 'spec §2.17 places 按功能拆分 to the right of guidance');
assert.match(specBatch, /不得为填满面板而拉伸拆分表或指引正文/, 'spec §2.17 forbids stretching the table or guidance to fill space');
assert.match(specBatch, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 15 must leave the commercial freeze hint untouched');
assert.match(specSource, /## 2\.16 观测页可读操作名与错误名及媒体失败紧凑表/, 'prior §2.16 stays in force');
assert.match(specSource, /## 2\.15 插件观测近期上报可读事件名与紧凑表格/, 'prior §2.15 stays in force');

assert.match(
  standardSource,
  /### 2\.16 Troubleshooting Period-Assessment Band and Inspector Layout/,
  'UI standard must record the troubleshooting layout rules'
);
assert.match(
  standardSource,
  /### 2\.15 Observability Readable Operation and Error Names, and the Media Failure Compact Table/,
  'prior English §2.15 stays in force; do not renumber it'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

assert.match(
  troubleshootingSource,
  /data-ui="runtime-period-assessment" className="flex flex-wrap items-start gap-x-4 gap-y-2/,
  'period assessment uses a compact wrapping cluster'
);
assert.doesNotMatch(
  troubleshootingSource,
  /data-ui="runtime-period-assessment"[^>]*min-\[1280px\]:grid-cols-\[minmax\(0,1fr\)_minmax\(24rem,0\.85fr\)\]/,
  'period assessment must not use the mid-gap 1fr / 0.85fr split'
);
assert.doesNotMatch(
  troubleshootingSource,
  /data-ui="runtime-period-assessment"[^>]*justify-between/,
  'period assessment must not stretch with justify-between'
);

const periodBlock = troubleshootingSource.match(
  /data-ui="runtime-period-assessment"[\s\S]*?<\/section>/
)?.[0] ?? '';
assert.match(periodBlock, /data-ui="runtime-history-caveat-hint"/, 'history caveat lives in a hint beside the conclusion');
assert.match(
  periodBlock,
  /data-ui="runtime-diagnostic-conclusion"[\s\S]*runtime-history-caveat-hint[\s\S]*AdminHelpTip[\s\S]*history_not_recovery/,
  'the history caveat hint sits beside the conclusion'
);
const recoveryBlock = periodBlock.match(
  /data-ui="runtime-recovery-review"[\s\S]*?<\/div>/
)?.[0] ?? '';
assert.doesNotMatch(
  recoveryBlock,
  /history_not_recovery/,
  'recovery-review must not keep history_not_recovery as a solo visible line'
);
assert.match(
  recoveryBlock,
  /t\('admin\.troubleshooting\.start_review'\)/,
  '从现在开始复核 stays a visible labeled text action'
);
assert.doesNotMatch(
  recoveryBlock,
  /start_review[\s\S]{0,80}sr-only|sr-only[\s\S]{0,80}start_review/,
  '从现在开始复核 must not become sr-only'
);
assert.match(
  periodBlock,
  /data-ui="runtime-diagnostic-metrics"[\s\S]*flex flex-wrap items-baseline/,
  'packed run-count and completeness metrics stay a compact wrapping row'
);

assert.match(
  troubleshootingSource,
  /data-ui="runtime-diagnostic-issue-title"/,
  'issue rows expose a title hook'
);
assert.match(
  troubleshootingSource,
  /data-ui="runtime-diagnostic-issue-count"/,
  'issue rows keep the count on the title line'
);
assert.match(
  troubleshootingSource,
  /data-ui="runtime-diagnostic-issue-meta"/,
  'issue rows keep capabilities as a following meta line'
);
assert.match(
  troubleshootingSource,
  /flex items-center gap-2[\s\S]*runtime-diagnostic-issue-title[\s\S]*runtime-diagnostic-issue-count[\s\S]*BackofficeStatusBadge/,
  'title, count, and severity share one issue-row line'
);
assert.match(
  troubleshootingSource,
  /border-l-2 px-3 py-2 text-left/,
  'issue rows use tightened vertical padding'
);
assert.doesNotMatch(
  troubleshootingSource,
  /border-l-2 px-3 py-3 text-left/,
  'issue rows must not keep the taller py-3 stacked card padding'
);
assert.match(
  troubleshootingSource,
  /data-ui="runtime-diagnostic-issue"/,
  'issue buttons keep the existing item hook'
);

assert.match(
  troubleshootingSource,
  /data-ui="runtime-diagnostic-overview-grid"/,
  'inspector overview keeps its grid hook'
);
assert.match(
  troubleshootingSource,
  /data-ui="runtime-investigation-cluster"/,
  'guidance stays in a cluster so the overview grid has two wide-frame columns'
);
assert.match(
  cssSource,
  /\[data-ui="runtime-diagnostic-overview-grid"\][\s\S]*@media \(min-width: 1280px\) \{[\s\S]*grid-template-columns: minmax\(0, 36rem\) max-content;/,
  'wide frames place 按功能拆分 in a max-content column beside a capped guidance column'
);
assert.doesNotMatch(
  cssSource.match(
    /@media \(min-width: 1280px\) \{\s*\[data-ui="runtime-diagnostic-overview-grid"\] \{[\s\S]*?\}\s*\}/
  )?.[0] ?? '',
  /1fr\) 1fr|1fr 1fr|justify-between/,
  'the wide overview grid must not stretch both columns to fill the panel'
);
assert.match(
  troubleshootingSource,
  /data-ui="runtime-issue-impact" className="max-w-\[100ch\]/,
  'impact copy keeps its max-w-[100ch] restraint'
);
assert.match(
  troubleshootingSource,
  /data-ui="runtime-issue-evidence"[\s\S]*table className="w-auto/,
  'the 按功能拆分 table stays w-auto and is not stretched to full width'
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

console.log('admin troubleshooting layout batch 15 contract passed');
