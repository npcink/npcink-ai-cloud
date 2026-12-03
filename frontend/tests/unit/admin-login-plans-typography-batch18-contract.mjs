import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const plansSource = readFileSync(fromFrontendRoot('src/app/admin/plans/page.tsx'), 'utf8');
const headerSource = readFileSync(fromFrontendRoot('src/components/backoffice/BackofficeScaffold.tsx'), 'utf8');
const cssSource = readFileSync(fromFrontendRoot('src/app/globals.css'), 'utf8');
const supportSource = readFileSync(fromFrontendRoot('src/features/admin/support-requests/SupportRequestsWorkspace.tsx'), 'utf8');
const auditSource = readFileSync(fromFrontendRoot('src/features/admin/audit/AdminAuditWorkspace.tsx'), 'utf8');
const i18nSource = readFileSync(fromFrontendRoot('src/lib/i18n.ts'), 'utf8');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');

assert.match(
  specSource,
  /2026-11-30 操作者授权第十八批：.*§2\.21/,
  'admin UI spec status must record the eighteenth-batch authorization'
);
assert.match(
  specSource,
  /## 2\.21 登录标题与套餐徽章字号/,
  'admin UI spec must add §2.21 for login title and plan badge typography'
);
assert.match(specSource, /## 2\.20 站点详情与客户概况指标簇/, 'prior §2.20 stays in force; do not renumber it');
assert.match(specSource, /## 2\.19 观测页历史与样本限制文案密度/, 'prior §2.19 stays in force; do not renumber it');

const specBatch = specSource.slice(specSource.indexOf('## 2.21'), specSource.indexOf('## 3.'));
assert.match(specBatch, /不得再使用 `text-3xl`/, '§2.21 forbids the oversized login text-3xl title');
assert.match(specBatch, /`--admin-font-title`/, '§2.21 uses the default page-title token');
assert.match(specBatch, /不得再使用 `text-\[0\.68rem\]`/, '§2.21 forbids 0.68rem plan status chips');
assert.match(specBatch, /MetricInline/, '§2.21 covers MetricInline labels');
assert.match(specBatch, /不得再使用 `text-\[0\.65rem\] uppercase tracking-\[0\.18em\]`/, '§2.21 drops leftover kicker tracking on MetricInline labels');
assert.match(specBatch, /不重挂或删除 `admin\.commercial_freeze_hint`|以及 `admin\.commercial_freeze_hint`/, 'batch 18 leaves the commercial freeze hint untouched');
assert.match(specBatch, /刷新本期账单统计/, 'batch 18 leaves the subscription billing CTA parked');

assert.match(
  standardSource,
  /### 2\.20 Login Title and Plan Badge Type Scale/,
  'UI standard must record the login and plan typography rules'
);
assert.match(
  standardSource,
  /### 2\.19 Site Detail and Account Overview Packed Stat Clusters/,
  'prior English §2.19 stays in force; do not renumber it'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

assert.match(
  cssSource,
  /--admin-font-title:\s*1\.375rem;/,
  'the default admin title token remains 1.375rem / 22px'
);
assert.match(
  cssSource,
  /--admin-font-meta:\s*0\.75rem;/,
  'the admin meta token remains 0.75rem / 12px'
);
assert.match(
  cssSource,
  /--admin-font-meta-leading:\s*1\.25rem;/,
  'the admin meta leading token remains 1.25rem / leading-5'
);
assert.match(
  headerSource,
  /text-\[length:var\(--admin-font-title\)\]/,
  'default Backoffice page titles already use --admin-font-title'
);

const loginTitle = loginSource.match(/<h1 id="admin-login-title"[^>]*>/);
assert.ok(loginTitle, 'login title hook remains h1#admin-login-title');
assert.match(
  loginTitle[0],
  /text-\[length:var\(--admin-font-title\)\]/,
  'login title uses the default admin title token'
);
assert.match(loginTitle[0], /font-semibold/, 'login title stays semibold');
assert.doesNotMatch(loginTitle[0], /text-3xl/, 'login title must not keep text-3xl');
assert.doesNotMatch(loginSource, /text-3xl/, 'login page must not keep a text-3xl marketing title');

assert.match(
  plansSource,
  /inline-flex shrink-0 rounded-full border px-2 py-0\.5 text-\[length:var\(--admin-font-meta\)\] leading-\[var\(--admin-font-meta-leading\)\] font-semibold/,
  'plan status pills use the 12px meta badge token'
);
assert.doesNotMatch(
  plansSource,
  /text-\[0\.68rem\]/,
  'plans page must not keep 0.68rem chips or limits'
);
assert.match(
  plansSource,
  /flex flex-wrap gap-x-3 gap-y-1 text-\[length:var\(--admin-font-meta\)\] leading-\[var\(--admin-font-meta-leading\)\] text-slate-600/,
  'plan limits line uses the 12px meta token'
);
assert.match(
  plansSource,
  /function MetricInline\([\s\S]*?<p className="text-\[length:var\(--admin-font-meta\)\] leading-\[var\(--admin-font-meta-leading\)\] text-slate-500/,
  'MetricInline labels use 12px / leading-5 with no leftover kicker tracking'
);
assert.doesNotMatch(
  plansSource,
  /text-\[0\.65rem\] uppercase tracking-\[0\.18em\]/,
  'MetricInline labels must not keep 0.65rem uppercase wide tracking'
);
assert.match(
  plansSource,
  /function MetricInline\([\s\S]*?<p className="mt-1 text-sm font-semibold text-slate-950/,
  'MetricInline values stay text-sm font-semibold'
);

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

console.log('admin login and plans typography batch 18 contract passed');
