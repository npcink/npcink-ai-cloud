import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const source = readFileSync(fromFrontendRoot('src/app/admin/subscriptions/page.tsx'), 'utf8');
const scaffold = readFileSync(fromFrontendRoot('src/components/backoffice/BackofficeScaffold.tsx'), 'utf8');
const i18n = readFileSync(fromFrontendRoot('src/lib/i18n.ts'), 'utf8');
const spec = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standard = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');
const pkg = readFileSync(`${repositoryRoot}/package.json`, 'utf8');

assert.match(
  spec,
  /2026-12-03 操作者授权第三十八批：[\s\S]*§2\.37/,
  'ZH status must record batch 38 against §2.37',
);
assert.match(
  spec,
  /2026-12-03 操作者授权第三十八批补修：[\s\S]*双簇排布[\s\S]*§2\.37/,
  'ZH status must record the batch 38 right-cluster follow-up against §2.37',
);
assert.match(
  spec,
  /^## 2\.37 订阅运营队列 Quiet 密度（2026-12-03 操作者授权）/m,
  'ZH §2.37 must describe the subscription-operations Quiet packing',
);
assert(
  spec.indexOf('## 2.36 注册准入、站点重连、估算预算、站点解锁与积分包编辑说明收紧（2026-12-02 操作者授权）')
    < spec.indexOf('## 2.37 订阅运营队列 Quiet 密度（2026-12-03 操作者授权）'),
  'ZH §2.37 must follow §2.36 without renumbering earlier sections',
);
const zhBatch = spec.slice(spec.indexOf('## 2.37'), spec.indexOf('## 3.'));
assert.match(zhBatch, /页头计数/, 'ZH §2.37 packs header counts');
assert.match(zhBatch, /justify-between/, 'ZH §2.37 forbids a stretched header-count gutter');
assert.match(zhBatch, /需要处理[\s\S]*严重风险[\s\S]*警告/, 'ZH §2.37 names the primary processing pills');
assert.match(zhBatch, /全部处理状态[\s\S]*待观察[\s\S]*正常[\s\S]*更多处理状态/, 'ZH §2.37 folds remaining processing values behind More');
assert.match(zhBatch, /活跃集合/, 'ZH §2.37 keeps the Active set cohort visible');
assert.match(zhBatch, /全部订阅状态[\s\S]*更多订阅状态/, 'ZH §2.37 folds all-statuses and individual states behind More');
assert.match(zhBatch, /清除筛选/, 'ZH §2.37 keeps Clear filters as a visible text link');
assert.match(zhBatch, /更多筛选/, 'ZH §2.37 keeps secondary toolbar fields behind More filters');
assert.match(zhBatch, /筛选卡双簇排布/, 'ZH §2.37 records the two-cluster filter-card packing');
assert.match(zhBatch, /左侧只放处理状态与订阅状态/, 'ZH §2.37 keeps status groups on the left');
assert.match(zhBatch, /右侧放「本页 n 个 · 共 n 个」/, 'ZH §2.37 moves the page count and tools to the right');
assert.match(zhBatch, /不得把全部控件堆在左侧而在右侧留下大块空白/, 'ZH §2.37 forbids a left-stacked void on the right');
assert.match(zhBatch, /不得把右侧工具挤乱或顶到其他行/, 'ZH §2.37 keeps opened More pills from shoving the right-side tools');
assert.match(zhBatch, /这不代表欠费或服务已受阻/, 'ZH §2.37 folds the snapshot 口径 into a row tip');
assert.match(zhBatch, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 38 must leave the commercial freeze hint untouched');
assert.match(zhBatch, /不得改动标题字号/, 'batch 38 must not change the page title size');

assert.match(
  standard,
  /^### 2\.36 Subscription-Operations Queue Quiet Density \(operator-authorized 2026-12-03\)$/m,
  'EN §2.36 must describe the subscription-operations Quiet packing',
);
assert(
  standard.indexOf('### 2.35 Leftover Registration, Relink, Budget, Site Unlock, and Pack-Editor Copy (operator-authorized 2026-12-02)')
    < standard.indexOf('### 2.36 Subscription-Operations Queue Quiet Density (operator-authorized 2026-12-03)'),
  'EN §2.36 must follow §2.35 without renumbering earlier sections',
);
const enBatch = standard.slice(
  standard.indexOf('### 2.36 Subscription-Operations Queue Quiet Density (operator-authorized 2026-12-03)'),
  standard.indexOf('## 3. Page Models'),
);
assert.match(enBatch, /w-fit/, 'EN §2.36 packs the header summary');
assert.match(enBatch, /Needs follow-up[\s\S]*Critical[\s\S]*Warning/, 'EN §2.36 names the primary processing pills');
assert.match(enBatch, /Active set/, 'EN §2.36 keeps the Active set cohort visible');
assert.match(enBatch, /justify-between/, 'EN §2.36 forbids stretched header or metric gutters');
assert.match(enBatch, /two functional clusters/, 'EN §2.36 records the two-cluster filter-card packing');
assert.match(enBatch, /on the left, only the processing-status and subscription-status groups/, 'EN §2.36 keeps status groups on the left');
assert.match(enBatch, /on the right, the page count/, 'EN §2.36 moves the page count and tools to the right');
assert.match(enBatch, /must not shove or scramble the right-side tools/, 'EN §2.36 keeps opened More pills from shoving the right-side tools');
assert.match(enBatch, /commercial_freeze_hint/, 'EN §2.36 leaves the commercial freeze hint untouched');

assert.match(
  source,
  /const primaryRiskFilters: RiskFilter\[\] = \['needs_action', 'critical', 'warning'\];/,
  'processing primaries are needs-action, critical, and warning only',
);
assert.match(
  source,
  /const moreRiskFilters: RiskFilter\[\] = \['all', 'monitor', 'stable'\];/,
  'all / monitor / stable processing values stay behind More',
);
assert.doesNotMatch(
  source,
  /primaryRiskFilters: RiskFilter\[\] = \[[^\]]*'all'/,
  'All follow-up states must not stay in the primary processing row',
);
assert.match(
  source,
  /data-ui="subscription-more-status-filters"[\s\S]*admin\.subscriptions\.all_statuses/,
  'All subscription states lives inside the more-status disclosure',
);
assert.doesNotMatch(
  source,
  /active_status_group\}[\s\S]{0,400}?all_statuses[\s\S]{0,200}?subscription-more-status-filters/,
  'All subscription states must not sit as a sibling primary pill next to Active set',
);
assert.match(source, /active_status_group/, 'Active set remains a visible named cohort');
assert.match(
  source,
  /moreRiskActive \? \{ open: true \}/,
  'selecting a hidden processing value forces the risk disclosure open',
);
assert.match(
  source,
  /moreStatusActive \? \{ open: true \}/,
  'selecting a hidden subscription status forces the status disclosure open',
);
assert.match(
  source,
  /data-ui="subscription-more-risk-filters"[\s\S]*open:w-full open:basis-full/,
  'opened processing More content takes a full row so pills do not jump groups',
);
assert.match(
  source,
  /data-ui="subscription-more-status-filters"[\s\S]*open:w-full open:basis-full/,
  'opened subscription More content takes a full row so pills do not jump groups',
);
assert.match(
  source,
  /data-ui="subscription-filter-chrome"[\s\S]*items-start justify-between[\s\S]*data-ui="subscription-enumerated-filters"[\s\S]*data-ui="subscription-filter-toolbar-cluster"/,
  'the filter card is one band with a left status cluster and a right tools cluster',
);
assert.match(
  source,
  /data-ui="subscription-enumerated-filters"[\s\S]*risk_filter_label[\s\S]*status_filter_label[\s\S]*data-ui="subscription-filter-toolbar-cluster"/,
  'the left cluster holds only the processing and subscription status groups',
);
assert.doesNotMatch(
  source,
  /data-ui="subscription-enumerated-filters"[\s\S]*data-ui="subscription-filter-toolbar"[\s\S]*data-ui="subscription-filter-toolbar-cluster"/,
  'search and sort must not stay stacked under the pills inside the left cluster',
);
assert.match(
  source,
  /data-ui="subscription-filter-toolbar-cluster"[\s\S]*result_count[\s\S]*data-ui="subscription-filter-toolbar"[\s\S]*customer_filter_placeholder[\s\S]*sort_label[\s\S]*common\.clear_filters[\s\S]*data-ui="subscription-more-filters"/,
  'the right cluster holds the page count, search, sort, Clear, and More filters',
);
assert.match(
  source,
  /data-ui="subscription-more-risk-filters"[\s\S]*open:w-full open:basis-full[\s\S]*data-ui="subscription-filter-toolbar-cluster"/,
  'opened processing More stays in the left cluster so it cannot shove the right-side tools',
);
assert.doesNotMatch(
  source,
  /lg:ml-auto lg:justify-end/,
  'do not park a lone short count with a trailing auto margin',
);
assert.doesNotMatch(
  source,
  /basis-full xl:basis-56 xl:flex-1/,
  'search must not stretch or wrap onto its own full-width row',
);
assert.match(
  source,
  /data-ui="subscription-filter-toolbar"[\s\S]*className="min-w-0 w-56 shrink-0"[\s\S]*className="w-48 shrink-0"[\s\S]*common\.clear_filters/,
  'search, sort, and Clear pack on one default toolbar row',
);
assert.match(
  source,
  /subscription-more-filters[\s\S]*hasMoreTextFilters \? \{ open: true \}/,
  'plan id and expiry stay behind More filters and auto-expand when set',
);
assert.match(source, /button type="submit" className="sr-only"/, 'primary Apply stays visually hidden');
assert.match(source, /underline-offset-2[\s\S]*common\.clear_filters/, 'Clear filters remains a text link');
assert.match(source, /setTimeout\([\s\S]*updateQueueUrl\([\s\S]*customer:/, 'debounce apply remains');
assert.match(
  source,
  /data-ui="subscription-row-reason-hint"[\s\S]*BackofficeInfoHint detail=\{riskCopy\.hint\}/,
  'in-row 口径 folds into a badge-adjacent BackofficeInfoHint',
);
assert.match(source, /reason_snapshot_stale_hint/, 'stale-snapshot 口径 uses a dedicated hint key');
assert.match(source, /reason_snapshot_missing_hint/, 'missing-snapshot 口径 uses a dedicated hint key');
assert.match(source, /reason_expiring_hint/, 'expiring 口径 uses a dedicated hint key');
assert.doesNotMatch(
  source,
  /这不代表欠费或服务已受阻/,
  'the snapshot 口径 sentence must not remain visible in-row copy in the page source',
);
assert.match(
  source,
  /data-ui="subscription-row-metrics"[\s\S]*common\.sites[\s\S]*snapshot_status_metric[\s\S]*days_until_end/,
  'row metrics stay a compact mid-dot line',
);
assert.doesNotMatch(
  source,
  /data-ui="subscription-row-metrics"[\s\S]{0,500}?justify-between/,
  'row metrics must not stretch with justify-between',
);

const helper = scaffold.match(/function BackofficePageHeaderSummary\([\s\S]*?\n\}\n/)?.[0] ?? '';
assert.match(
  helper,
  /className="inline-flex w-fit max-w-full flex-wrap items-center gap-x-4 gap-y-2"/,
  'shared page-header summary packs instead of stretching a short chip row',
);
assert.doesNotMatch(
  helper,
  /justify-between|flex-1/,
  'shared page-header summary must not use a stretch gutter',
);

for (const key of [
  'admin.subscriptions.reason_snapshot_stale_hint',
  'admin.subscriptions.reason_snapshot_missing_hint',
  'admin.subscriptions.reason_expiring_hint',
]) {
  assert.equal((i18n.match(new RegExp(`'${key}':`, 'g')) || []).length, 2, `${key} must exist in both locales`);
}
assert.match(i18n, /这不代表欠费或服务已受阻/, 'ZH stale-snapshot hint keeps the 口径 sentence');
assert.match(i18n, /This does not establish payment failure or blocked access/, 'EN stale-snapshot hint keeps the 口径 sentence');

assert.match(
  pkg,
  /admin-subscription-ops-quiet-batch38-contract\.mjs/,
  'check:admin-ui must run the batch 38 subscription-ops Quiet contract',
);

console.log('admin_subscription_ops_quiet_batch38_contract: ok');
