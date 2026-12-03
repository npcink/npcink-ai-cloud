import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot, frontendRoot } from './_paths.mjs';
import { resolve } from 'node:path';

const repoRoot = resolve(frontendRoot, '..');

const runtime = readFileSync(fromFrontendRoot('src/app/admin/runtime-profiles/page.tsx'), 'utf8');
const subscription = readFileSync(fromFrontendRoot('src/app/admin/subscriptions/[subscriptionId]/page.tsx'), 'utf8');
const compliance = readFileSync(fromFrontendRoot('src/app/admin/site-compliance/page.tsx'), 'utf8');
const account = readFileSync(fromFrontendRoot('src/app/admin/accounts/[accountId]/page.tsx'), 'utf8');
const zh = readFileSync(resolve(repoRoot, 'docs/admin-ui-spec.md'), 'utf8');
const en = readFileSync(resolve(repoRoot, 'docs/cloud-admin-ui-standard-v1.md'), 'utf8');
const pkg = readFileSync(resolve(repoRoot, 'package.json'), 'utf8');

assert.match(zh, /## 2.39 运行配置、订阅详情、网站合规资料与客户站点的计数收紧/, 'ZH Spec must add §2.39 for batch 40');
assert.match(zh, /第四十批/, 'ZH changelog must record batch 40');
assert.match(en, /### 2.38 Admin Count Density Follow-through \(operator-authorized 2026-12-03, batch 40\)/, 'EN standard must add §2.38 for batch 40');
assert.match(pkg, /admin-count-density-batch40-contract\.mjs/, 'check:admin-ui must hook the batch 40 contract');

assert.match(
  runtime,
  /title=\{`\$\{copy\('title', 'Runtime Profiles'\)\}\$\{data \? ` · \$\{drafts\.length\}` : ''\}`\}/,
  'runtime profiles title must use a · n suffix from the usage total',
);
assert.doesNotMatch(runtime, /resultLabel=\{copy\('usage_count'/, 'runtime profiles must not keep the usage-count table resultLabel');
assert.match(
  runtime,
  /configuredCount > 0[\s\S]*unconfiguredCount > 0[\s\S]*pausedCount > 0/,
  'runtime profiles must keep hide-zero configured / unconfigured / paused chips',
);
assert.match(
  runtime,
  /data-ui="runtime-profile-state-hint"[\s\S]*BackofficeInfoHint detail=\{`\$\{copy\('smart_ask_needs_model'/,
  'unconfigured editorial usage must fold Smart Ask copy into a status 口径 hint',
);
assert.doesNotMatch(
  runtime,
  /text-amber-700[\s\S]{0,160}smart_ask_needs_model/,
  'the Smart Ask needs-model sentence must not remain as orange body copy in the primary-model cell',
);
assert.match(
  runtime,
  /profile\.profile_id === 'wp-ai\.editorial' && profile\.candidate_instance_ids\.length \?[\s\S]*smart_ask_shared_model/,
  'the Smart Ask shared-model note under the name stays only when the editorial usage already has a model',
);
assert.match(
  runtime,
  /<td className="px-3 py-3 text-right align-top"><button type="button" className="btn btn-secondary btn-sm whitespace-nowrap"/,
  'runtime profile row Configure must stay a single horizontal action',
);

assert.match(
  subscription,
  /summaryItems=\{\[[\s\S]*admin\.subscription_detail\.covered_sites_label[\s\S]*siteCountValue/,
  'subscription detail must keep the covered-sites count in the page header',
);
assert.doesNotMatch(
  subscription,
  /data-ui="subscription-summary-card"[\s\S]*admin\.subscription_detail\.covered_sites_label[\s\S]*siteCountValue/,
  'subscription facts must not repeat the covered-sites count',
);
assert.doesNotMatch(
  subscription,
  /relatedSiteCountLabel/,
  'the covered-sites card must not keep a count chip label',
);
assert.match(
  subscription,
  /admin\.site_detail\.open_site_action[\s\S]*Open site/,
  'subscription detail must keep the Open site action on covered-site rows',
);

assert.match(
  compliance,
  /label: copy\('发布门槛', 'Publish gate'\)[\s\S]*个阻塞项/,
  'site compliance must keep the blocker count in the header publish-gate chip',
);
assert.doesNotMatch(
  compliance,
  /id: 'checks',[\s\S]{0,280}个阻塞项/,
  'the Publish checks nav label must not repeat the blocker numeral',
);
assert.doesNotMatch(
  compliance,
  /个结果/,
  'publish-checks must not keep a results resultLabel',
);
assert.match(
  compliance,
  /id: 'versions'[\s\S]*\(workspace\?\.history\.length \?\? 0\) > 0/,
  'version-history nav must hide the zero historical-version count',
);
assert.match(
  compliance,
  /resultLabel=\{versionRows\.length \? copy\(`\$\{versionRows\.length\} 个版本`/,
  'the version table must not show a zero resultLabel',
);

assert.match(
  account,
  /label: t\('admin\.account_detail\.sites_tab'/,
  'customer detail must keep the Sites tab / nav chrome',
);
const sitesTab = account.slice(account.indexOf("activeDetailTab === 'sites'"));
assert.doesNotMatch(
  sitesTab,
  /admin\.active_sites/,
  'the Sites tab card must not show the Active sites metric',
);
assert.match(
  sitesTab,
  /admin\.account_detail\.user_site_workspace_metric/,
  'the Sites tab may keep the user-site workspace metric',
);

console.log('admin-count-density-batch40-contract: pass');
