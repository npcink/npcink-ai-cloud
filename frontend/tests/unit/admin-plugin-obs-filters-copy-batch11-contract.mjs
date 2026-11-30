import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const pluginSource = readFileSync(fromFrontendRoot('src/app/admin/plugin-observability/page.tsx'), 'utf8');
const i18nSource = readFileSync(fromFrontendRoot('src/lib/i18n.ts'), 'utf8');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const subscriptionDetailSource = readFileSync(
  fromFrontendRoot('src/app/admin/subscriptions/[subscriptionId]/page.tsx'),
  'utf8'
);
const mediaSource = readFileSync(fromFrontendRoot('src/app/admin/media-observability/page.tsx'), 'utf8');
const vectorSource = readFileSync(fromFrontendRoot('src/app/admin/vector-observability/page.tsx'), 'utf8');
const coverageSource = readFileSync(fromFrontendRoot('src/app/admin/coverage/page.tsx'), 'utf8');
const scaffoldSource = readFileSync(fromFrontendRoot('src/components/backoffice/BackofficeScaffold.tsx'), 'utf8');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');

assert.match(
  specSource,
  /2026-11-28 操作者授权第十一批：.*§2\.13/,
  'admin UI spec status must record the eleventh-batch authorization'
);
assert.match(
  specSource,
  /## 2\.13 插件观测筛选行与文案密度/,
  'admin UI spec must add §2.13 for the plugin filter row and copy density'
);
const specBatch = specSource.slice(specSource.indexOf('## 2.13'), specSource.indexOf('## 3.'));
assert.match(specBatch, /标签与控件同一行/, 'spec §2.13 requires inline filter labels');
assert.match(specBatch, /「应用」保持可见按钮/, 'spec §2.13 keeps a visible Apply control');
assert.match(specBatch, /暂无上报错误/, 'spec §2.13 requires a short problems empty state');
assert.match(specBatch, /不得在每一行再重复「未关联运行」/, 'spec §2.13 forbids per-row unlinked-run repetition');
assert.match(specBatch, /不得再附加「最近 50 条以内」/, 'spec §2.13 forbids the recent-reports cap clause');
assert.match(specBatch, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 11 must leave the commercial freeze hint untouched');
assert.match(specSource, /## 2\.12 紧凑页头 freshness 与插件观测页头簇/, 'prior §2.12 compact header packing stays in force');
assert.match(specSource, /## 2\.8 默认密度页头纵向节奏/, 'prior §2.8 vertical rhythm stays in force');

assert.match(
  standardSource,
  /### 2\.12 Plugin Observability Filter Row and Copy Density/,
  'UI standard must record the plugin filter row and copy-density rules'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

const filterBlock = pluginSource.match(
  /data-ui="plugin-obs-header-filters"[\s\S]*?<\/div>/
)?.[0] ?? '';
assert.match(
  filterBlock,
  /<label className="inline-flex items-center gap-2 text-sm">\{t\('admin\.plugin_obs_plugin'\)\}/,
  'plugin filter label sits inline with the select'
);
assert.match(
  filterBlock,
  /<label className="inline-flex items-center gap-2 text-sm">\{t\('admin\.plugin_obs_site'\)\}/,
  'site filter label sits inline with the input'
);
assert.doesNotMatch(
  filterBlock,
  /<label className="text-sm">/,
  'plugin filter labels must not use the stacked text-sm label without inline-flex'
);
assert.match(
  filterBlock,
  /<button className="btn btn-secondary btn-sm" onClick=\{handleSiteIdSubmit\}>\{t\('common\.apply'\)\}<\/button>/,
  'plugin Apply stays a visible labeled btn'
);
assert.doesNotMatch(
  filterBlock,
  /t\('common\.apply'\)[\s\S]{0,80}sr-only|sr-only[\s\S]{0,80}t\('common\.apply'\)/,
  'plugin Apply must not be sr-only'
);
assert.match(
  filterBlock,
  /admin\.plugin_obs_reset/,
  'reset/clear remains available when filters are active'
);

assert.match(
  pluginSource,
  /secondaryAction=\{<div className="flex gap-2"><button className="btn btn-secondary btn-sm" onClick=\{\(\) => setMoreOpen\(true\)\}>\{t\('admin\.plugin_obs_more'\)\}/,
  '提醒与更多记录 stays on the title-row right as secondaryAction'
);

assert.match(
  pluginSource,
  /admin\.plugin_obs_intro'\)\}\$\{data && data\.totals\.eventsTotal !== 0 && data\.totals\.errorTotal === 0 \? ` \$\{t\('admin\.plugin_obs_no_errors'\)\}/,
  'the no-errors caveat is folded into the page-title hint'
);
assert.match(
  pluginSource,
  /data-ui="plugin-obs-header-disclaimer"[\s\S]*admin\.plugin_obs_has_errors/,
  'the has-errors next-step may remain visible in the header cluster'
);
assert.doesNotMatch(
  pluginSource,
  /data-ui="plugin-obs-header-disclaimer"[\s\S]{0,400}admin\.plugin_obs_no_errors/,
  'the no-errors caveat must not remain the visible header disclaimer'
);
assert.match(
  pluginSource,
  /t\('admin\.plugin_obs_missing_breakdown'\) : t\('admin\.plugin_obs_problems_empty'\)/,
  'problems empty state uses the short problems-empty key'
);
const problemsFrame = pluginSource.match(
  /dataUi="plugin-problems"[\s\S]*?<\/AdminDataTableFrame>/
)?.[0] ?? '';
assert.match(problemsFrame, /admin\.plugin_obs_problems_empty/, 'problems frame uses the short empty state');
assert.doesNotMatch(
  problemsFrame,
  /plugin_obs_zero_errors/,
  'problems empty state must not reuse the longer zero-errors wording'
);

const zhStart = i18nSource.indexOf("'zh-CN': {");
const enSource = i18nSource.slice(0, zhStart);
const zhSource = i18nSource.slice(zhStart);
assert.match(
  zhSource,
  /'admin\.plugin_obs_problems_empty': '暂无上报错误'/,
  'Chinese problems empty state is the short line'
);
assert.match(
  enSource,
  /'admin\.plugin_obs_problems_empty': 'No reported errors'/,
  'English problems empty state is the short line'
);
assert.match(
  zhSource,
  /'admin\.plugin_obs_no_errors': "没有上报错误不代表所有功能均已验证正常。"/,
  'Chinese header caveat no longer announces 未发现上报的错误'
);
assert.doesNotMatch(
  zhSource.split("'admin.plugin_obs_no_errors'")[1].slice(0, 80),
  /未发现上报的错误/,
  'Chinese no_errors copy must not restate 未发现上报的错误'
);
assert.match(
  zhSource,
  /'admin\.plugin_obs_site_count': '\{\{count\}\} 个站点'/,
  'Chinese site overview uses a short count'
);
assert.match(
  enSource,
  /'admin\.plugin_obs_site_count': '\{\{count\}\} sites'/,
  'English site overview uses a short count'
);

assert.match(
  pluginSource,
  /BackofficeInfoHint detail=\{t\('admin\.plugin_obs_group_note'\)\}/,
  'problems grouping note moves to an info hint on the section title'
);
assert.doesNotMatch(
  pluginSource,
  /resultLabel=\{t\('admin\.plugin_obs_group_note'\)\}/,
  'problems grouping note must not remain always-visible resultLabel chrome'
);
assert.match(
  pluginSource,
  /resultLabel=\{t\('admin\.plugin_obs_site_count'/,
  'site overview subtitle is a short count'
);
assert.doesNotMatch(
  pluginSource,
  /resultLabel=\{t\('admin\.plugin_obs_site_scope'\)\}/,
  'site overview must not keep the boilerplate scope subtitle'
);

assert.doesNotMatch(
  pluginSource,
  /所选范围内最近 50 条以内|Latest up to 50 in selected scope/,
  'recent-reports resultLabel must not include the long 50-cap clause'
);
assert.match(
  pluginSource,
  /resultLabel=\{`\$\{Math\.min\(data\.recentActivity\.length, recentExpanded \? 50 : 5\)\} \/ \$\{data\.recentActivity\.length\}`\}/,
  'recent-reports resultLabel is a title-adjacent count only'
);
assert.match(
  pluginSource,
  /data-ui="plugin-recent-meta"/,
  'recent reports keep a single compact meta line'
);
assert.doesNotMatch(
  pluginSource,
  /px-3 pt-3 text-xs[\s\S]*plugin-unlinked-note" className="px-3 pt-2/,
  'unlinked-run caveat must not remain a second stacked paragraph'
);
assert.doesNotMatch(
  pluginSource,
  /<\/div> : <p className="text-xs text-slate-500">\{c\('未关联运行', 'No linked run'\)\}<\/p>\}/,
  'rows must not repeat the unlinked-run caveat after the section meta exists'
);
assert.match(
  pluginSource,
  /data-ui="linked-run"/,
  'linked-run actions stay visible when a run is linked'
);
assert.match(
  pluginSource,
  /c\('查看此运行', 'Inspect this run'\)/,
  'Inspect this run stays a visible labeled action'
);
assert.match(
  pluginSource,
  /data-ui="plugin-unlinked-note"/,
  'the unlinked-run caveat remains once as a section-level mark'
);

assert.doesNotMatch(
  mediaSource,
  /plugin_obs_problems_empty|inline-flex items-center gap-2 text-sm/,
  'media observability is not retargeted by this page-local batch'
);
assert.doesNotMatch(
  vectorSource,
  /plugin_obs_problems_empty/,
  'vector observability is not retargeted by this page-local batch'
);
assert.doesNotMatch(
  coverageSource,
  /plugin_obs_problems_empty/,
  'coverage is not retargeted by this page-local batch'
);
assert.match(
  scaffoldSource,
  /packFreshnessWithSummary \? freshness : undefined/,
  'shared compact freshness packing from batch 10 stays in place'
);

assert.match(loginSource, /text-\[length:var\(--admin-font-title\)\]/, 'login page title uses the default admin title token (unparked in batch 18)');
assert.doesNotMatch(loginSource, /text-3xl/, 'login page title no longer uses text-3xl');
assert.match(
  subscriptionDetailSource,
  /admin\.subscription_detail\.snapshot_refresh_action/,
  'subscription detail still has the period-billing refresh action to leave alone'
);

console.log('admin plugin observability filters and copy batch 11 contract passed');
