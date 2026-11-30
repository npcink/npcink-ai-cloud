import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const scaffoldSource = readFileSync(fromFrontendRoot('src/components/backoffice/BackofficeScaffold.tsx'), 'utf8');
const overviewSource = readFileSync(fromFrontendRoot('src/app/admin/page.tsx'), 'utf8');
const accountDetailSource = readFileSync(fromFrontendRoot('src/app/admin/accounts/[accountId]/page.tsx'), 'utf8');
const accessPanelSource = readFileSync(fromFrontendRoot('src/features/admin/accounts/CustomerAccessPanel.tsx'), 'utf8');
const pluginSource = readFileSync(fromFrontendRoot('src/app/admin/plugin-observability/page.tsx'), 'utf8');
const mediaSource = readFileSync(fromFrontendRoot('src/app/admin/media-observability/page.tsx'), 'utf8');
const vectorSource = readFileSync(fromFrontendRoot('src/app/admin/vector-observability/page.tsx'), 'utf8');
const feedbackSource = readFileSync(fromFrontendRoot('src/app/admin/agent-feedback/page.tsx'), 'utf8');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const subscriptionDetailSource = readFileSync(
  fromFrontendRoot('src/app/admin/subscriptions/[subscriptionId]/page.tsx'),
  'utf8'
);
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');

assert.match(specSource, /## 2\.7 卡内标题旁侧、概览字号、访问刷新与观测分区/, 'admin UI spec must record the fifth Quiet batch');
const specBatch = specSource.slice(specSource.indexOf('## 2.7'), specSource.indexOf('## 3.'));
assert.match(specBatch, /admin-meta-label/, 'spec §2.7 must map overview 警示/直达队列 to meta labels');
assert.match(specBatch, /BackofficeSectionHeader|共享原语/, 'spec §2.7 must require a shared in-card header primitive');
assert.match(specBatch, /admin\.customer_ops\.recheck_access/, 'spec §2.7 must keep the access-refresh copy key');
assert.match(specBatch, /刷新本期账单统计/, 'spec §2.7 must leave the billing refresh CTA parked');
assert.match(specBatch, /text-3xl/, 'spec §2.7 must leave the login title parked');
assert.match(
  specBatch,
  /不重挂或删除 `admin\.commercial_freeze_hint`/,
  'batch 5 must leave the commercial freeze hint untouched'
);

assert.match(
  standardSource,
  /### 2\.6 In-Card Title\/Aside Rows, Overview Meta Type, Access Refresh, And Diagnostic Section Titles/,
  'UI standard must record the fifth Quiet batch'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

const helper = scaffoldSource.match(
  /export function BackofficeSectionHeader\([\s\S]*?\n\}\n/
)?.[0] ?? '';
assert.match(helper, /data-ui="backoffice-section-header"/, 'in-card section header is marked');
assert.match(
  helper,
  /className=\{cn\('flex flex-wrap items-start gap-x-4 gap-y-2', className\)\}/,
  'in-card section header is a left-aligned compact wrapping group'
);
assert.doesNotMatch(
  helper,
  /justify-between|xl:justify-between|ml-auto|justify-end|flex-1/,
  'in-card section header must not stretch title and aside across the full width'
);
assert.match(
  helper,
  /data-ui="backoffice-section-header-aside"/,
  'section-header aside is marked inside the same compact group'
);

assert.match(
  overviewSource,
  /admin-meta-label mt-0\.5 shrink-0 rounded-full border px-2 py-0\.5/,
  'overview 警示 pills use the meta label, not 0.65rem uppercase tracking'
);
assert.doesNotMatch(
  overviewSource,
  /text-\[0\.65rem\][^\n]*uppercase tracking-\[0\.16em\]/,
  'overview 警示 pills must drop uppercase wide tracking'
);
assert.match(
  overviewSource,
  /admin-meta-label mr-1 text-gray-500 dark:text-gray-400/,
  'overview 直达队列 kicker uses the meta label'
);
assert.doesNotMatch(
  overviewSource,
  /uppercase tracking-\[0\.16em\]/,
  'overview first-screen typography must drop uppercase wide tracking'
);

const evidence = overviewSource.slice(overviewSource.indexOf('runtimeEvidenceRef'));
for (const marker of [
  'admin.home_evidence_window_title',
  'admin.home_section_platform_title',
  'admin.home_section_commercial_title',
  'admin.home_section_runtime_title',
]) {
  const idx = evidence.indexOf(marker);
  assert.notEqual(idx, -1, `overview evidence still has ${marker}`);
  const window = evidence.slice(Math.max(0, idx - 800), idx + 400);
  assert.match(window, /<BackofficeSectionHeader/, `${marker} must sit in the shared unstretched section header`);
}

assert.match(
  accessPanelSource,
  /<BackofficeSectionHeader[\s\S]*relationshipLabel[\s\S]*<\/BackofficeSectionHeader>/,
  'customer access header packs the status badge in the shared section header'
);
assert.doesNotMatch(
  accessPanelSource,
  /sm:justify-between/,
  'customer access header must not stretch the status badge to the far right'
);
assert.match(
  accessPanelSource,
  /<AdminRefreshButton[\s\S]*label=\{t\('admin\.customer_ops\.recheck_access'/,
  'refresh access evidence keeps its existing copy as the accessible name'
);
assert.match(
  accessPanelSource,
  /data-ui="admin-refresh-action"|AdminRefreshButton/,
  'refresh access evidence is the shared icon button'
);
assert.match(
  accessPanelSource,
  /admin\.customer_ops\.recheck_service/,
  'recheck service status stays a visible labeled action'
);
assert.doesNotMatch(
  accessPanelSource,
  /className="btn btn-secondary"[^>]*recheck_access/,
  'refresh access evidence must not remain a labeled text button'
);

assert.match(
  accountDetailSource,
  /admin\.account_detail\.current_coverage_title[\s\S]{0,400}<BackofficeSectionHeader| <BackofficeSectionHeader[\s\S]*admin\.account_detail\.current_coverage_title/,
  'coverage header uses the shared unstretched section header'
);
const coverageIdx = accountDetailSource.indexOf("admin.account_detail.current_coverage_title");
assert.notEqual(coverageIdx, -1);
assert.match(
  accountDetailSource.slice(coverageIdx - 600, coverageIdx + 200),
  /<BackofficeSectionHeader/,
  'coverage title/aside uses the shared section header'
);
assert.doesNotMatch(
  accountDetailSource.slice(coverageIdx - 200, coverageIdx + 80),
  /lg:justify-between/,
  'coverage header must not stretch the status badge'
);

for (const [label, haystackStart] of [
  ['open_package_options_action', 'account-package-collapsed'],
  ['open_agency_operations_action', 'admin.account_detail.agency_commerce_label'],
  ['open_subscription_repair_action', 'admin.account_detail.package_actions_reveal'],
]) {
  const idx = accountDetailSource.indexOf(haystackStart);
  assert.notEqual(idx, -1, `${haystackStart} missing`);
  const window = accountDetailSource.slice(Math.max(0, idx - 900), idx + 900);
  assert.match(window, /<BackofficeSectionHeader/, `${label} must be packed in the shared section header`);
  assert.doesNotMatch(window, /sm:justify-between/, `${label} row must not stretch the action to the far right`);
}

const accessTab = accountDetailSource.slice(
  accountDetailSource.lastIndexOf("activeDetailTab === 'access'"),
  accountDetailSource.lastIndexOf("activeDetailTab === 'audit'")
);
assert.match(
  accessTab,
  /<BackofficeSectionHeader[\s\S]*admin\.account_detail\.access_status_title[\s\S]*<\/BackofficeSectionHeader>/,
  'customer access status packs 暂停账户 in the shared section header'
);
assert.doesNotMatch(
  accessTab,
  /lg:flex-row lg:items-center lg:justify-between|lg:justify-between/,
  'customer access status card must not stretch 暂停账户 across the row'
);
assert.match(
  accountDetailSource,
  /admin\.accounts\.suspend_account_action/,
  'suspend account remains a visible labeled action'
);

const diagnosticSources = [
  ['plugin observability', pluginSource],
  ['media observability', mediaSource],
  ['vector observability', vectorSource],
  ['agent feedback', feedbackSource],
];
for (const [name, source] of diagnosticSources) {
  assert.doesNotMatch(source, /text-xl font-semibold/, `${name} must not keep text-xl section heroes`);
  assert.doesNotMatch(
    source,
    /uppercase tracking-\[0\.(16|18)em\]/,
    `${name} must drop 0.16–0.18em uppercase tracking on labels`
  );
}

assert.match(loginSource, /text-\[length:var\(--admin-font-title\)\]/, 'login page title uses the default admin title token (unparked in batch 18)');
assert.doesNotMatch(loginSource, /text-3xl/, 'login page title no longer uses text-3xl');
assert.match(
  subscriptionDetailSource,
  /admin\.subscription_detail\.snapshot_refresh_action/,
  'subscription detail still has the period-billing refresh action to leave alone'
);
assert.doesNotMatch(
  subscriptionDetailSource,
  /<AdminRefreshButton[\s\S]{0,240}snapshot_refresh_action/,
  'subscription-detail billing refresh must not be converted in this batch'
);

console.log('admin quiet density batch 5 contract passed');
