import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const scaffoldSource = readFileSync(fromFrontendRoot('src/components/backoffice/BackofficeScaffold.tsx'), 'utf8');
const pluginSource = readFileSync(fromFrontendRoot('src/app/admin/plugin-observability/page.tsx'), 'utf8');
const coverageSource = readFileSync(fromFrontendRoot('src/app/admin/coverage/page.tsx'), 'utf8');
const mediaSource = readFileSync(fromFrontendRoot('src/app/admin/media-observability/page.tsx'), 'utf8');
const vectorSource = readFileSync(fromFrontendRoot('src/app/admin/vector-observability/page.tsx'), 'utf8');
const usageSource = readFileSync(fromFrontendRoot('src/app/admin/usage-statistics/page.tsx'), 'utf8');
const troubleshootingSource = readFileSync(fromFrontendRoot('src/app/admin/troubleshooting/page.tsx'), 'utf8');
const overviewSource = readFileSync(fromFrontendRoot('src/app/admin/page.tsx'), 'utf8');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const subscriptionDetailSource = readFileSync(fromFrontendRoot('src/app/admin/subscriptions/[subscriptionId]/page.tsx'), 'utf8');
const siteComplianceSource = readFileSync(fromFrontendRoot('src/app/admin/site-compliance/page.tsx'), 'utf8');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');

assert.match(
  specSource,
  /2026-11-28 操作者授权第十批：.*§2\.12/,
  'admin UI spec status must record the tenth-batch authorization'
);
assert.match(
  specSource,
  /## 2\.12 紧凑页头 freshness 与插件观测页头簇/,
  'admin UI spec must add §2.12 for compact freshness packing and the plugin header cluster'
);
const specBatch = specSource.slice(specSource.indexOf('## 2.12'), specSource.indexOf('## 3.'));
assert.match(specBatch, /不得再渲染单独的通栏上下文行/, 'spec §2.12 forbids a solo full-width freshness context row');
assert.match(specBatch, /不得用 `justify-between` 拉到行尾填空/, 'spec §2.12 must not justify-between freshness to the far right');
assert.match(specBatch, /「应用」保持可见按钮/, 'spec §2.12 keeps a visible Apply control');
assert.match(specBatch, /「提醒与更多记录」保持在标题行右侧/, 'spec §2.12 keeps the reminders action on the title-row right');
assert.match(specBatch, /不改默认密度页头/, 'spec §2.12 must not retarget default-density headers');
assert.match(specBatch, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 10 must leave the commercial freeze hint untouched');
assert.match(specSource, /## 2\.11 残留共享\/特殊标题尺度/, 'prior §2.11 typography rules stay in force');
assert.match(specSource, /## 2\.9 概览默认页头横向构图/, 'prior §2.9 overview composition stays in force');
assert.match(specSource, /## 2\.8 默认密度页头纵向节奏/, 'prior §2.8 vertical rhythm stays in force');

assert.match(
  standardSource,
  /### 2\.11 Compact Header Freshness Without Scope/,
  'UI standard must record compact header freshness without scope'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

const headerFn = scaffoldSource.match(
  /export function BackofficePageHeader\([\s\S]*?\nexport function BackofficeConfigurationHeader/
)?.[0] ?? '';

const compactBranch = headerFn.match(/data-density="compact"[\s\S]*?<BackofficePageHeaderSummary[\s\S]*?\/>/)?.[0] ?? '';
assert.match(compactBranch, /className="space-y-2"/, 'compact headers keep their existing stack');
assert.match(
  compactBranch,
  /text-\[length:var\(--admin-font-title-compact\)\]/,
  'compact headers keep the 20px title token'
);
assert.doesNotMatch(
  compactBranch,
  /scope \|\| freshness \? <BackofficePageContext/,
  'compact headers must not give freshness-only a full-width context row'
);
assert.match(
  compactBranch,
  /scope \? <BackofficePageContext scope=\{scope\} freshness=\{freshness\} \/>/,
  'compact headers still use page context when scope is present'
);
assert.match(
  compactBranch,
  /packFreshnessWithSummary \? freshness : undefined/,
  'compact freshness without scope is packed onto the summary row when counts exist'
);
assert.match(
  compactBranch,
  /packFreshnessByTitle/,
  'compact freshness without scope or summary is packed near the title'
);
assert.match(
  compactBranch,
  /flex flex-wrap items-center justify-between gap-x-4 gap-y-2/,
  'compact title-row actions may stay on the right'
);

const defaultBranch = headerFn.match(/data-density="default"[\s\S]*?<BackofficePageHeaderSummary[\s\S]*?\/>/)?.[0] ?? '';
assert.match(
  defaultBranch,
  /scope \|\| freshness \? <BackofficePageContext scope=\{scope\} freshness=\{freshness\} \/>/,
  'default-density headers still use the shared context row for scope and freshness'
);
assert.match(defaultBranch, /className="space-y-1"/, 'default-density vertical rhythm stays space-y-1');

const summary = scaffoldSource.match(
  /function BackofficePageHeaderSummary\([\s\S]*?\n\}\n/
)?.[0] ?? '';
assert.match(
  summary,
  /className="inline-flex w-fit max-w-full flex-wrap items-center gap-x-4 gap-y-2"/,
  'shared summary row stays a left-aligned wrapping group'
);
assert.doesNotMatch(
  summary,
  /justify-between|xl:justify-between|ml-auto|xl:text-right|justify-end|flex-1/,
  'freshness packed onto the summary row must not be stretched to the far right'
);
assert.match(
  summary,
  /data-ui="backoffice-page-freshness"/,
  'packed summary freshness keeps the shared freshness marker'
);

const context = scaffoldSource.match(
  /function BackofficePageContext\([\s\S]*?\n\}\n/
)?.[0] ?? '';
assert.match(
  context,
  /data-ui="backoffice-page-context" className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1/,
  'shared page context still places scope on the left and freshness on the right'
);

assert.match(
  pluginSource,
  /<BackofficePageHeader[\s\S]*summaryItems=\{data \? \[[\s\S]*?\] : \[\]\}>/,
  'plugin page renders filters and disclaimer as header children, not a self-closing header'
);
assert.match(
  pluginSource,
  /data-ui="plugin-obs-header-filters"/,
  'plugin filters live in the header cluster'
);
assert.match(
  pluginSource,
  /data-ui="plugin-obs-header-disclaimer"/,
  'plugin disclaimer lives in the header cluster'
);
assert.match(
  pluginSource,
  /data && \(data\.totals\.eventsTotal === 0 \|\| data\.totals\.errorTotal > 0\) \? \([\s\S]*data-ui="plugin-obs-header-disclaimer"[\s\S]*?<\/p>\s*\) : null\}\s*<\/BackofficePageHeader>/,
  'plugin filters and the remaining visible next-step disclaimer close inside the header, not as later stack siblings'
);
assert.match(
  pluginSource,
  /<button className="btn btn-secondary btn-sm" onClick=\{handleSiteIdSubmit\}>\{t\('common\.apply'\)\}<\/button>/,
  'plugin Apply stays a visible labeled btn'
);
assert.doesNotMatch(
  pluginSource,
  /t\('common\.apply'\)[\s\S]{0,80}sr-only|sr-only[\s\S]{0,80}t\('common\.apply'\)/,
  'plugin Apply must not be sr-only'
);
assert.match(
  pluginSource,
  /secondaryAction=\{<div className="flex gap-2"><button className="btn btn-secondary btn-sm" onClick=\{\(\) => setMoreOpen\(true\)\}>\{t\('admin\.plugin_obs_more'\)\}/,
  '提醒与更多记录 stays on the title-row right as secondaryAction'
);
assert.doesNotMatch(
  pluginSource,
  /<\/BackofficePageHeader>\s*<div className="flex flex-wrap items-center gap-3">/,
  'plugin filters must not remain a loose stack sibling under the header'
);
assert.doesNotMatch(
  pluginSource,
  /\{data \? <>\s*<p className="text-sm text-slate-600">\{data\.totals\.eventsTotal/,
  'plugin disclaimer must not remain a loose text-sm stack sibling above the tables'
);

assert.match(coverageSource, /density="compact"/, 'coverage stays a compact header');
assert.match(
  coverageSource,
  /freshness=\{[\s\S]*common\.updated_at[\s\S]*activeQueue\.generated_at/,
  'coverage still passes freshness without scope into the shared header'
);
assert.doesNotMatch(
  coverageSource.slice(coverageSource.indexOf('<BackofficePageHeader'), coverageSource.indexOf('/>', coverageSource.indexOf('freshness=')) + 2),
  /\bscope=/,
  'coverage compact header has freshness and no scope'
);

assert.match(
  mediaSource,
  /density="compact"[\s\S]*freshness=\{data\?\.generatedAt/,
  'media observability still passes freshness into the compact header'
);
assert.doesNotMatch(
  mediaSource.slice(mediaSource.indexOf('<BackofficePageHeader'), mediaSource.indexOf('/>', mediaSource.indexOf('freshness=')) + 2),
  /\bscope=|summaryItems=/,
  'media observability compact header has freshness without scope or summary'
);

assert.match(
  vectorSource,
  /density="compact"[\s\S]*freshness=\{data\?\.generatedAt/,
  'vector observability still passes freshness into the compact header'
);
assert.doesNotMatch(
  vectorSource.slice(vectorSource.indexOf('<BackofficePageHeader'), vectorSource.indexOf('/>', vectorSource.indexOf('freshness=')) + 2),
  /\bscope=|summaryItems=/,
  'vector observability compact header has freshness without scope or summary'
);

assert.match(
  usageSource,
  /scope=\{qualityView \? undefined :[\s\S]*freshness=\{qualityView \? undefined :/,
  'usage-statistics still passes both scope and freshness into the compact header'
);
assert.match(
  troubleshootingSource,
  /freshness=\{data\?\.generatedAt[\s\S]*scope=\{siteFilter \|\| capabilityFilter \?/,
  'troubleshooting still passes both scope and freshness into the compact header'
);

assert.match(
  overviewSource,
  /scope=\{\(\s*<p role="status" data-ui="admin-overview-conclusion"/,
  'overview conclusion stays in the left scope slot'
);
assert.match(
  overviewSource,
  /freshness=\{\([\s\S]*data-ui="admin-overview-readiness"/,
  'overview readiness stays in the right-side freshness slot'
);

assert.match(loginSource, /text-\[length:var\(--admin-font-title\)\]/, 'login page title uses the default admin title token (unparked in batch 18)');
assert.doesNotMatch(loginSource, /text-3xl/, 'login page title no longer uses text-3xl');
assert.match(
  subscriptionDetailSource,
  /admin\.subscription_detail\.snapshot_refresh_action/,
  'subscription detail still has the period-billing refresh action to leave alone'
);
assert.match(
  siteComplianceSource,
  /设置目录|tracking-\[/,
  'site-compliance 设置目录 tracking stays parked'
);

console.log('admin compact header freshness batch 10 contract passed');
