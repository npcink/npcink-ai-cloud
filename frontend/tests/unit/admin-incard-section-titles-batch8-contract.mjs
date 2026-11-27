import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');
const subscriptionSource = readFileSync(fromFrontendRoot('src/app/admin/subscriptions/[subscriptionId]/page.tsx'), 'utf8');
const siteSource = readFileSync(fromFrontendRoot('src/app/admin/site-compliance/page.tsx'), 'utf8');
const accountSource = readFileSync(fromFrontendRoot('src/app/admin/accounts/[accountId]/page.tsx'), 'utf8');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const drawerSource = readFileSync(fromFrontendRoot('src/components/admin/AdminContextDrawer.tsx'), 'utf8');
const metadataSource = readFileSync(fromFrontendRoot('src/components/backoffice/CloudWorkflowMetadataPanel.tsx'), 'utf8');

assert.match(
  specSource,
  /2026-11-27 操作者授权第八批：.*§2\.10/,
  'admin UI spec status must record the eighth-batch authorization'
);
assert.match(
  specSource,
  /## 2\.10 残留卡内分区标题尺度/,
  'admin UI spec must add §2.10 for leftover in-card section titles'
);
const specBatch = specSource.slice(specSource.indexOf('## 2.10'), specSource.indexOf('## 3.'));
assert.match(specBatch, /预算与用量/, 'spec §2.10 names the subscription usage title');
assert.match(specBatch, /关联站点/, 'spec §2.10 names the subscription sites title');
assert.match(specBatch, /运营主体与联系方式/, 'spec §2.10 names the site-compliance form title');
assert.match(specBatch, /付费套餐已覆盖/, 'spec §2.10 names the commercial coverage title');
assert.match(specBatch, /套餐与 Agency 操作/, 'spec §2.10 names the commercial actions title');
assert.match(specBatch, /不改「刷新本期账单统计」/, 'spec §2.10 keeps the billing refresh CTA parked');
assert.match(specBatch, /不改「设置目录」的 tracking/, 'spec §2.10 leaves site-compliance directory tracking parked');
assert.match(specBatch, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 8 must leave the commercial freeze hint untouched');
assert.match(specSource, /## 2\.8 默认密度页头纵向节奏/, 'prior §2.8 vertical rhythm stays in force');
assert.match(specSource, /## 2\.9 概览默认页头横向构图/, 'prior §2.9 overview composition stays in force');

assert.match(
  standardSource,
  /### 2\.9 Leftover In-Card Section Titles/,
  'UI standard must record leftover in-card section titles'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

const usageTitle = subscriptionSource.match(
  /admin\.subscription_detail\.usage_title[\s\S]{0,80}/
)?.[0] ?? '';
assert.match(
  subscriptionSource,
  /<h2 className="admin-section-title text-slate-950 dark:text-white">\s*\{t\('admin\.subscription_detail\.usage_title'/,
  'subscription usage title uses the 16px section token'
);
assert.doesNotMatch(
  subscriptionSource,
  /text-lg font-semibold[\s\S]{0,80}admin\.subscription_detail\.usage_title|admin\.subscription_detail\.usage_title[\s\S]{0,120}text-lg/,
  'subscription usage title must not stay at text-lg'
);
assert.match(
  subscriptionSource,
  /<h2 className="admin-section-title mt-1 text-gray-950 dark:text-white">\s*\{t\('admin\.subscription_detail\.covered_sites_label'/,
  'subscription covered-sites title uses the 16px section token'
);
assert.doesNotMatch(
  subscriptionSource,
  /text-xl font-semibold[\s\S]{0,80}admin\.subscription_detail\.covered_sites_label|admin\.subscription_detail\.covered_sites_label[\s\S]{0,160}text-xl/,
  'subscription covered-sites title must not stay at text-xl'
);
assert.match(
  subscriptionSource,
  /<p className="admin-section-kicker text-slate-500 dark:text-slate-400">\s*\{t\('admin\.subscription_detail\.current_follow_up'/,
  'current-conclusion kicker uses the 12px kicker token'
);
assert.match(
  subscriptionSource,
  /<p className="admin-section-kicker text-gray-500 dark:text-gray-400">\s*\{t\('admin\.subscription_detail\.related_evidence_eyebrow'/,
  'related-evidence kicker uses the 12px kicker token'
);
assert.doesNotMatch(
  subscriptionSource,
  /admin\.subscription_detail\.current_follow_up[\s\S]{0,200}tracking-\[|tracking-\[[^\]]+\][\s\S]{0,160}admin\.subscription_detail\.current_follow_up/,
  'current-conclusion kicker must not keep wide tracking'
);
assert.doesNotMatch(
  subscriptionSource,
  /admin\.subscription_detail\.related_evidence_eyebrow[\s\S]{0,200}tracking-\[|tracking-\[[^\]]+\][\s\S]{0,200}admin\.subscription_detail\.related_evidence_eyebrow/,
  'related-evidence kicker must not keep wide tracking'
);
assert.match(
  subscriptionSource,
  /admin\.subscription_detail\.snapshot_refresh_action/,
  'subscription billing refresh CTA remains present'
);
assert.match(
  subscriptionSource,
  /className=\{needsCustomerCoverage \? 'btn btn-secondary' : 'btn btn-primary'\}[\s\S]*snapshot_refresh_action/,
  'billing refresh CTA stays a visible primary/secondary button, not an icon refresh'
);

assert.match(
  siteSource,
  /function SectionTitle\([\s\S]*?<h2 className="admin-section-title text-slate-950 dark:text-white">\{title\}<\/h2>/,
  'site-compliance form SectionTitle uses the 16px section token'
);
assert.doesNotMatch(
  siteSource,
  /function SectionTitle\([\s\S]*?text-lg font-bold/,
  'site-compliance SectionTitle must not stay at 18px bold'
);
assert.match(
  siteSource,
  /px-3 pb-2 pt-1 text-xs font-semibold uppercase tracking-\[0\.14em\][\s\S]{0,80}设置目录/,
  'parked site-compliance directory tracking stays unchanged'
);

assert.match(
  accountSource,
  /<h2 className="admin-section-title text-slate-950 dark:text-white">\{postureTitle\}<\/h2>/,
  'account default-landing coverage title uses the 16px section token'
);
assert.match(
  accountSource,
  /<p className="admin-section-title mt-1 text-gray-950 dark:text-white">\{postureTitle\}<\/p>/,
  'account commercial coverage title uses the 16px section token'
);
assert.match(
  accountSource,
  /<h3 className="admin-section-title mt-2 text-gray-950 dark:text-white">\s*\{activeDetailTab === 'commercial'\s*\? t\('admin\.account_detail\.commercial_actions_title'/,
  'package and Agency operations title uses the 16px section token'
);

assert.match(loginSource, /text-3xl/, 'login page title stays parked at text-3xl');
assert.match(
  drawerSource,
  /className=\{`\$\{eyebrow \? 'mt-2' : ''\} truncate text-xl font-semibold/,
  'shared plugin drawer title chrome stays parked'
);
assert.match(
  metadataSource,
  /<h2 className="mt-2 text-xl font-semibold text-slate-950 dark:text-white">/,
  'shared workflow metadata panel title stays parked at text-xl'
);

console.log('admin in-card section titles batch 8 contract passed');
