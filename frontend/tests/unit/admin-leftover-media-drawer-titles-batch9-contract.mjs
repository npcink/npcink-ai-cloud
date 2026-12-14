import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');
const metadataSource = readFileSync(fromFrontendRoot('src/components/backoffice/CloudWorkflowMetadataPanel.tsx'), 'utf8');
const inspectorSource = readFileSync(fromFrontendRoot('src/components/admin/AdminInspectorDrawer.tsx'), 'utf8');
const scaffoldSource = readFileSync(fromFrontendRoot('src/components/backoffice/BackofficeScaffold.tsx'), 'utf8');
const mediaSource = readFileSync(fromFrontendRoot('src/app/admin/media-observability/page.tsx'), 'utf8');
const pluginSource = readFileSync(fromFrontendRoot('src/app/admin/plugin-observability/page.tsx'), 'utf8');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const siteSource = readFileSync(fromFrontendRoot('src/app/admin/site-compliance/page.tsx'), 'utf8');
const subscriptionSource = readFileSync(fromFrontendRoot('src/app/admin/subscriptions/[subscriptionId]/page.tsx'), 'utf8');
const contextDrawerSource = readFileSync(fromFrontendRoot('src/components/admin/AdminContextDrawer.tsx'), 'utf8');

assert.match(
  specSource,
  /2026-11-27 操作者授权第九批：.*§2\.11/,
  'admin UI spec status must record the ninth-batch authorization'
);
assert.match(
  specSource,
  /## 2\.11 残留共享\/特殊标题尺度/,
  'admin UI spec must add §2.11 for leftover shared and special titles'
);
const specBatch = specSource.slice(specSource.indexOf('## 2.11'), specSource.indexOf('## 3.'));
assert.match(specBatch, /CloudWorkflowMetadataPanel/, 'spec §2.11 names the shared workflow metadata panel');
assert.match(specBatch, /媒体衍生工件生成/, 'spec §2.11 names the media metadata title');
assert.match(specBatch, /提醒与更多记录/, 'spec §2.11 names the plugin drawer title');
assert.match(specBatch, /暂无衍生处理历史/, 'spec §2.11 names the media empty-state title');
assert.match(specBatch, /不改登录 `text-3xl`/, 'spec §2.11 leaves login typography parked');
assert.match(specBatch, /站点合规「设置目录」tracking/, 'spec §2.11 leaves site-compliance directory tracking parked');
assert.match(specBatch, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 9 must leave the commercial freeze hint untouched');
assert.match(specSource, /## 2\.8 默认密度页头纵向节奏/, 'prior §2.8 vertical rhythm stays in force');
assert.match(specSource, /## 2\.9 概览默认页头横向构图/, 'prior §2.9 overview composition stays in force');
assert.match(specSource, /## 2\.10 残留卡内分区标题尺度/, 'prior §2.10 in-card titles stay in force');

assert.match(
  standardSource,
  /### 2\.10 Leftover Shared and Special Titles/,
  'UI standard must record leftover shared and special titles'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

assert.match(
  metadataSource,
  /<h2 className="admin-section-title mt-2 text-slate-950 dark:text-white">/,
  'workflow metadata panel title uses the 16px section token'
);
assert.doesNotMatch(
  metadataSource,
  /text-xl font-semibold/,
  'workflow metadata panel title must not stay at text-xl'
);
assert.match(
  metadataSource,
  /<p className="admin-section-kicker text-slate-500 dark:text-slate-400">\s*\{t\('workflow_metadata\.label'/,
  'workflow metadata kicker uses the 12px kicker token'
);
assert.match(
  metadataSource,
  /<p className="admin-meta-label text-slate-500 dark:text-slate-400">\s*\{label\}/,
  'workflow metadata card labels use the 12px meta-label token'
);
assert.match(
  metadataSource,
  /<p className="admin-section-kicker text-slate-500 dark:text-slate-400">\s*\{title\}/,
  'workflow metadata list titles use the 12px kicker token'
);
assert.doesNotMatch(
  metadataSource,
  /tracking-\[/,
  'workflow metadata kickers must not use wide tracking'
);
assert.doesNotMatch(
  metadataSource,
  /uppercase/,
  'workflow metadata kickers must not force uppercase'
);

assert.match(
  inspectorSource,
  /<h2 id=\{titleId\} className="admin-section-title text-slate-950 dark:text-white">/,
  'shared inspector drawer title uses the 16px section token'
);
assert.doesNotMatch(
  inspectorSource,
  /<h2 id=\{titleId\} className="text-lg font-semibold/,
  'shared inspector drawer title must not stay at text-lg'
);
assert.match(
  inspectorSource,
  /text-xs font-semibold uppercase tracking-\[0\.18em\]/,
  'inspector drawer eyebrow tracking stays parked'
);

assert.match(
  scaffoldSource,
  /<h2 className="admin-section-title text-slate-950 dark:text-white">\{title\}<\/h2>/,
  'shared empty-state title uses the 16px section token'
);
assert.doesNotMatch(
  scaffoldSource,
  /<h2 className="text-lg font-semibold text-slate-950 dark:text-white">\{title\}<\/h2>/,
  'shared empty-state title must not stay at text-lg'
);

assert.match(
  mediaSource,
  /<CloudWorkflowMetadataPanel metadata=\{data\.workflowMetadata\}/,
  'media observability still renders the shared metadata panel'
);
assert.match(
  mediaSource,
  /<h2 id="media-failure-heading"[^>]*>\{isEmpty\s*\? t\('admin\.media_obs\.empty_title'/,
  'empty derivative history replaces the queue heading without a second panel'
);
assert.match(
  pluginSource,
  /<AdminInspectorDrawer[^>]*title=\{t\('admin\.plugin_obs_more'\)/,
  'plugin reminders drawer still uses the shared inspector drawer title'
);

assert.match(loginSource, /text-\[length:var\(--admin-font-title\)\]/, 'login page title uses the default admin title token (unparked in batch 18)');
assert.doesNotMatch(loginSource, /text-3xl/, 'login page title no longer uses text-3xl');
assert.match(
  siteSource,
  /uppercase tracking-\[0\.14em\]/,
  'site-compliance directory tracking stays parked'
);
assert.match(
  subscriptionSource,
  /admin\.subscription_detail\.snapshot_refresh_action/,
  'subscription billing refresh CTA remains in the subscription detail source'
);
assert.match(
  contextDrawerSource,
  /truncate text-xl font-semibold/,
  'AdminContextDrawer 20px title chrome stays parked'
);

console.log('admin leftover media and drawer titles batch 9 contract passed');
