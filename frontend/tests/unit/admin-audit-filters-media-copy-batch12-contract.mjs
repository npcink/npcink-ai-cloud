import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const auditSource = readFileSync(fromFrontendRoot('src/features/admin/audit/AdminAuditWorkspace.tsx'), 'utf8');
const mediaSource = readFileSync(fromFrontendRoot('src/app/admin/media-observability/page.tsx'), 'utf8');
const i18nSource = readFileSync(fromFrontendRoot('src/lib/i18n.ts'), 'utf8');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const subscriptionDetailSource = readFileSync(
  fromFrontendRoot('src/app/admin/subscriptions/[subscriptionId]/page.tsx'),
  'utf8'
);
const pluginSource = readFileSync(fromFrontendRoot('src/app/admin/plugin-observability/page.tsx'), 'utf8');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');

assert.match(
  specSource,
  /2026-11-28 操作者授权第十二批：.*§2\.14/,
  'admin UI spec status must record the twelfth-batch authorization'
);
assert.match(
  specSource,
  /## 2\.14 审计主筛选同行标签与媒体空状态文案/,
  'admin UI spec must add §2.14 for audit inline filters and media empty copy'
);
const specBatch = specSource.slice(specSource.indexOf('## 2.14'), specSource.indexOf('\n## ', specSource.indexOf('## 2.14') + 1));
assert.match(specBatch, /标签与控件同一行/, 'spec §2.14 requires inline audit primary filter labels');
assert.match(specBatch, /「应用筛选」保持可见的带标签按钮/, 'spec §2.14 keeps a visible Apply filters control');
assert.match(specBatch, /「清除筛选」保持文本链接/, 'spec §2.14 keeps 清除筛选 as a text link');
assert.match(specBatch, /不得再出现「新衍生任务已暂停」/, 'spec §2.14 forbids repeating the pause caveat in the empty body');
assert.match(specBatch, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 12 must leave the commercial freeze hint untouched');
assert.match(specSource, /## 2\.13 插件观测筛选行与文案密度/, 'prior §2.13 plugin filter row stays in force');
assert.match(specSource, /## 2\.8 默认密度页头纵向节奏/, 'prior §2.8 vertical rhythm stays in force');

assert.match(
  standardSource,
  /### 2\.13 Audit Filter Inline Labels and Media Empty-State Copy/,
  'UI standard must record the audit filter and media empty-copy rules'
);
assert.match(
  standardSource,
  /This supersedes only the affected Audit evidence instructions in batches 12 and 40\./,
  'the compact Audit rules supersede affected historical rules without rewriting the media batch'
);
assert.match(
  standardSource,
  /### 2\.12 Plugin Observability Filter Row and Copy Density/,
  'prior English §2.12 stays in force; do not renumber it'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

const primaryFilters = auditSource.match(
  /data-ui="admin-audit-primary-filters"[\s\S]*?<\/div>/
)?.[0] ?? '';
assert.match(primaryFilters, /data-ui="admin-audit-primary-filters"/, 'primary audit filters have a stable marker');
for (const key of [
  'admin.audit_workspace.event_kind',
  'admin.audit_workspace.outcome',
  'admin.audit_workspace.site_id',
]) {
  assert.match(
    primaryFilters,
    new RegExp(`<label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-600 dark:text-slate-300">\\s*\\{t\\('${key.replaceAll('.', '\\.')}'`),
    `${key} label sits inline with its control`
  );
}
assert.doesNotMatch(
  primaryFilters,
  /className="text-xs font-semibold text-slate-600 dark:text-slate-300"/,
  'primary audit filter labels must not use the stacked text-xs class without inline-flex'
);
assert.doesNotMatch(
  primaryFilters,
  /className="input mt-1 w-full"/,
  'primary audit filter controls must not keep the stacked mt-1 full-width class'
);

assert.doesNotMatch(primaryFilters, /name="account_id"/, 'Account belongs under More filters');
assert.match(
  primaryFilters,
  /<button type="submit" className="btn btn-primary(?: [^"\n]+)?">\s*\{t\('admin\.audit_workspace\.apply_filters'/,
  '审计 应用筛选 stays a visible labeled submit button'
);
assert.doesNotMatch(
  primaryFilters,
  /apply_filters[\s\S]{0,80}sr-only|sr-only[\s\S]{0,80}apply_filters/,
  '审计 应用筛选 must not be sr-only'
);
assert.match(
  primaryFilters,
  /<Link href=\{pathname\} [^>]*>\s*\{t\('admin\.audit_workspace\.clear_filters'/,
  '审计 清除筛选 stays a Link text control, not a button'
);
assert.doesNotMatch(
  primaryFilters,
  /<button[^>]*>\s*\{t\('admin\.audit_workspace\.clear_filters'/,
  '审计 清除筛选 must not become a button'
);

const moreFilters = auditSource.match(
  /admin\.audit_workspace\.more_filters[\s\S]*?<\/details>/
)?.[0] ?? '';
assert.match(moreFilters, /name="account_id"/, 'Account remains available under More filters');
assert.match(
  moreFilters,
  /<label className="text-xs font-semibold text-slate-600 dark:text-slate-300">\s*\{t\('admin\.audit_workspace\.event_id'/,
  'precise Event ID remains available under More filters'
);

assert.match(
  mediaSource,
  /\? t\('admin\.media_obs\.empty_title'/,
  'media empty-state title key stays in place'
);
assert.match(
  mediaSource,
  /图片衍生处理为只读历史；新衍生及优化任务已暂停/,
  'media header/filter cluster still states the derivative-pause caveat once'
);

const zhStart = i18nSource.indexOf("'zh-CN': {");
const enSource = i18nSource.slice(0, zhStart);
const zhSource = i18nSource.slice(zhStart);
assert.match(
  zhSource,
  /'admin\.media_obs\.empty_title': '暂无衍生处理历史'/,
  'Chinese media empty title is unchanged'
);
assert.match(
  enSource,
  /'admin\.media_obs\.empty_title': 'No derivative processing history'/,
  'English media empty title is unchanged'
);
const zhEmpty = zhSource.match(/'admin\.media_obs\.empty_desc': '([^']*)'/)?.[1] ?? '';
const enEmpty = enSource.match(/'admin\.media_obs\.empty_desc': '([^']*)'/)?.[1] ?? '';
assert.ok(zhEmpty, 'Chinese media empty_desc exists');
assert.ok(enEmpty, 'English media empty_desc exists');
assert.doesNotMatch(zhEmpty, /新衍生任务已暂停|新衍生及优化任务已暂停/, 'Chinese empty body must not repeat the pause caveat');
assert.doesNotMatch(enEmpty, /New derivative jobs are paused|new derivative and optimization jobs are paused/i, 'English empty body must not repeat the pause caveat');
assert.match(
  zhSource,
  /'admin\.media_obs\.empty_desc': '媒体交付证据在上方单独显示。'/,
  'Chinese empty body keeps a short delivery pointer'
);
assert.match(
  enSource,
  /'admin\.media_obs\.empty_desc': 'Media delivery evidence is shown separately above\.'/,
  'English empty body keeps a short delivery pointer'
);

assert.match(
  pluginSource,
  /data-ui="plugin-obs-header-filters"[\s\S]*inline-flex items-center gap-2 text-sm/,
  'plugin batch 11 inline filter labels stay in place'
);
assert.match(loginSource, /text-\[length:var\(--admin-font-title\)\]/, 'login page title uses the default admin title token (unparked in batch 18)');
assert.doesNotMatch(loginSource, /text-3xl/, 'login page title no longer uses text-3xl');
assert.match(
  subscriptionDetailSource,
  /admin\.subscription_detail\.snapshot_refresh_action/,
  'subscription detail still has the period-billing refresh action to leave alone'
);
assert.match(
  auditSource,
  /admin\.audit_workspace\.technical_detail[\s\S]*?font-mono/,
  'technical receipt identifiers remain visually distinct'
);

console.log('admin audit filters and media empty copy batch 12 contract passed');
