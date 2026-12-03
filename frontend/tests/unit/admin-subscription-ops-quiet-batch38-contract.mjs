import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const source = readFileSync(fromFrontendRoot('src/app/admin/subscriptions/page.tsx'), 'utf8');
const filter = readFileSync(fromFrontendRoot('src/components/admin/AdminColumnHeaderFilter.tsx'), 'utf8');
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
  /2026-12-03 操作者授权第三十八批续：[\s\S]*数据表[\s\S]*列头漏斗筛选[\s\S]*§2\.37/,
  'ZH status must record the batch 38 table follow-up against §2.37',
);
assert.match(
  spec,
  /2026-12-03 操作者授权第三十八批续密度：[\s\S]*同一水平行[\s\S]*§2\.37/,
  'ZH status must record the batch 38 density cleanup against §2.37',
);
assert.match(
  spec,
  /^## 2\.37 订阅运营队列 Quiet 密度（2026-12-03 操作者授权，第三十八批续改为表格）/m,
  'ZH §2.37 must describe the subscription-operations table packing',
);
assert(
  spec.indexOf('## 2.36 注册准入、站点重连、估算预算、站点解锁与积分包编辑说明收紧（2026-12-02 操作者授权）')
    < spec.indexOf('## 2.37 订阅运营队列 Quiet 密度'),
  'ZH §2.37 must follow §2.36 without renumbering earlier sections',
);
const zhBatch = spec.slice(spec.indexOf('## 2.37'), spec.indexOf('## 3.'));
assert.match(zhBatch, /页头计数/, 'ZH §2.37 packs header counts');
assert.match(zhBatch, /justify-between/, 'ZH §2.37 forbids a stretched header-count gutter');
assert.match(zhBatch, /AdminDataTableFrame/, 'ZH §2.37 requires the shared admin table frame');
assert.match(zhBatch, /客户[\s\S]*订阅状态[\s\S]*处理状态[\s\S]*套餐[\s\S]*到期时间[\s\S]*站点与用量[\s\S]*操作/, 'ZH §2.37 names the seven table columns');
assert.match(zhBatch, /AdminColumnHeaderFilter/, 'ZH §2.37 reuses the shared column-header funnel');
assert.match(zhBatch, /活跃集合/, 'ZH §2.37 keeps Active set as a grouped filter option');
assert.match(zhBatch, /默认着陆为「需要处理」/, 'ZH §2.37 keeps the needs-action default landing');
assert.match(zhBatch, /不得再保留处理状态 \/ 订阅状态药丸组/, 'ZH §2.37 removes the status pill toolbar');
assert.match(zhBatch, /清除筛选/, 'ZH §2.37 keeps Clear filters as a visible text link');
assert.match(zhBatch, /这不代表欠费或服务已受阻/, 'ZH §2.37 keeps the snapshot 口径 in the row tip');
assert.match(zhBatch, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 38 must leave the commercial freeze hint untouched');
assert.match(zhBatch, /不得改动标题字号/, 'batch 38 must not change the page title size');

assert.match(
  standard,
  /^### 2\.36 Subscription-Operations Queue Quiet Density \(operator-authorized 2026-12-03; batch-38 follow-up converts the queue to a table\)$/m,
  'EN §2.36 must describe the subscription-operations table packing',
);
assert(
  standard.indexOf('### 2.35 Leftover Registration, Relink, Budget, Site Unlock, and Pack-Editor Copy (operator-authorized 2026-12-02)')
    < standard.indexOf('### 2.36 Subscription-Operations Queue Quiet Density'),
  'EN §2.36 must follow §2.35 without renumbering earlier sections',
);
const enBatch = standard.slice(
  standard.indexOf('### 2.36 Subscription-Operations Queue Quiet Density'),
  standard.indexOf('## 3. Page Models'),
);
assert.match(enBatch, /w-fit/, 'EN §2.36 packs the header summary');
assert.match(enBatch, /AdminDataTableFrame/, 'EN §2.36 requires the shared admin table frame');
assert.match(enBatch, /Active set/, 'EN §2.36 keeps Active set as a grouped filter option');
assert.match(enBatch, /Needs follow-up/, 'EN §2.36 keeps the needs-action default landing');
assert.match(enBatch, /column-header funnel/, 'EN §2.36 uses column-header funnel filters');
assert.match(enBatch, /justify-between/, 'EN §2.36 forbids stretched header or metric gutters');
assert.match(enBatch, /commercial_freeze_hint/, 'EN §2.36 leaves the commercial freeze hint untouched');

assert.match(source, /AdminDataTableFrame/, 'the queue renders through the shared admin table frame');
assert.match(source, /dataUi="subscription-queue-table"/, 'the subscription table is marked');
assert.match(source, /<table[\s\S]*subscription-status-filter[\s\S]*subscription-risk-filter[\s\S]*subscription-plan-filter[\s\S]*subscription-expiry-filter/, 'column-header funnels live on status, risk, plan, and expiry');
assert.match(source, /value: 'active_set'/, 'Active set is a grouped option in the subscription-status funnel');
assert.match(source, /status_group: 'active'/, 'Active set still owns the status_group=active URL param');
assert.match(source, /defaultValue="needs_action"/, 'the follow-up-state funnel defaults to needs-action');
assert.match(source, /normalizeRiskFilter[\s\S]*'needs_action'/, 'the queue still defaults to the server-owned needs-action view');
assert.doesNotMatch(source, /BackofficeFilterPill|subscription-enumerated-filters|more_risk_filters|more_status_filters|subscription-filter-chrome/, 'status pill groups and the earlier two-cluster pill packing must be gone');
assert.doesNotMatch(source, /more_filters|plan_filter_placeholder/, 'More filters and the separate Plan ID field must be gone');
assert.match(source, /data-ui="subscription-table-toolbar"[\s\S]*subscription-filter-toolbar[\s\S]*customer_filter_placeholder[\s\S]*common\.clear_filters/, 'the slim toolbar keeps search and Clear');
assert.doesNotMatch(source, /subscription-table-toolbar[\s\S]*result_count/, 'the toolbar must not repeat the page count');
assert.doesNotMatch(
  source,
  /data-ui="subscription-table-toolbar"[\s\S]{0,300}?justify-between/,
  'the slim toolbar must pack to the start and not open a mid-band gutter',
);
assert.match(source, /hasLoaded \? ` · \$\{formatInteger\(total\)\}`/, 'the title still carries the total suffix');
assert.match(source, /underline-offset-2[\s\S]*common\.clear_filters/, 'Clear filters remains a text link');
assert.match(source, /button type="submit" className="sr-only"/, 'primary Apply stays visually hidden');
assert.match(source, /setTimeout\([\s\S]*updateQueueUrl\([\s\S]*customer:/, 'customer search debounce remains');
assert.match(source, /data-ui="subscription-risk-sort"[\s\S]*sort: 'priority'/, 'Follow-up state header restores the default risk sort');
assert.match(source, /data-ui="subscription-expiry-sort"[\s\S]*sort: sort === 'expiry' \? 'priority' : 'expiry'/, 'Expiry is sorted from its column header');
assert.match(source, /mode="date"[\s\S]*expires_before/, 'Expiry uses the shared date-mode header filter');
assert.match(source, /data-ui="subscription-queue-item"/, 'queue rows stay marked for inspection and e2e');
assert.match(source, /data-ui="subscription-row-reason-hint"[\s\S]*BackofficeInfoHint detail=\{riskCopy\.hint\}/, 'in-row 口径 stays in a row tip');
assert.match(source, /inspect_action[\s\S]*coverage_open_subscription_detail_action/, 'Inspect and detail actions stay visible');
assert.match(source, /flex flex-nowrap items-center justify-end gap-2/, 'Inspect and detail stay on one horizontal row');
assert.doesNotMatch(source, /flex flex-wrap justify-end gap-2/, 'row actions must not wrap into a vertical stack');
assert.match(
  source,
  /data-ui="subscription-row-metrics"[\s\S]*common\.sites[\s\S]*sites_usage_stale/,
  'sites and usage stay a compact mid-dot line',
);
assert.doesNotMatch(source, /riskCopy\.body/, 'the Follow-up state cell must not repeat the next-step sentence');
assert.match(zhBatch, /不得再在该单元格露出「本期用量统计待刷新。」/, 'ZH §2.37 forbids the refresh sentence in Follow-up state');
assert.match(enBatch, /Do not show the next-step sentence/, 'EN §2.36 forbids the refresh sentence in Follow-up state');
assert.match(zhBatch, /不得再在工具栏显示「本页 n 个 · 共 n 个」/, 'ZH §2.37 drops the toolbar page count');
assert.match(enBatch, /Do not show “本页 n 个 · 共 n 个” in the toolbar/, 'EN §2.36 drops the toolbar page count');
assert.doesNotMatch(
  source,
  /data-ui="subscription-row-metrics"[\s\S]{0,500}?justify-between/,
  'row metrics must not stretch with justify-between',
);
assert.match(filter, /mode = 'options'/, 'the shared header filter keeps its options mode');
assert.match(filter, /mode === 'date'/, 'the shared header filter can open a date panel');
assert.match(filter, /common\.reset[\s\S]*admin\.column_header_filter\.confirm/, 'Reset and OK remain on the shared funnel');

const helper = scaffold.match(/function BackofficePageHeaderSummary\([\s\S]*?\n\}\n/)?.[0] ?? '';
assert.match(
  helper,
  /className="inline-flex w-fit max-w-full flex-wrap items-center gap-x-4 gap-y-2"/,
  'shared page-header summary packs instead of stretching a short chip row',
);

for (const key of [
  'admin.subscriptions.expires_column',
  'admin.subscriptions.sites_usage_column',
  'admin.subscriptions.sites_usage_stale',
  'admin.subscriptions.reason_snapshot_stale_hint',
]) {
  assert.equal((i18n.match(new RegExp(`'${key}':`, 'g')) || []).length, 2, `${key} must exist in both locales`);
}

assert.match(
  pkg,
  /admin-subscription-ops-quiet-batch38-contract\.mjs/,
  'check:admin-ui must run the batch 38 subscription-ops Quiet contract',
);

console.log('admin_subscription_ops_quiet_batch38_contract: ok');
