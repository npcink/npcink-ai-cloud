#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const read = (rel) => readFileSync(resolve(root, rel), 'utf8');

const zh = read('../docs/admin-ui-spec.md');
const en = read('../docs/cloud-admin-ui-standard-v1.md');
const subscriptions = read('src/app/admin/subscriptions/page.tsx');
const plans = read('src/app/admin/plans/page.tsx');
const suppliers = read('src/app/admin/ai-resources/page.tsx');
const support = read('src/features/admin/support-requests/SupportRequestsWorkspace.tsx');
const pkg = read('../package.json');

function assert(condition, message) {
  if (!condition) {
    console.error(`FAIL ${message}`);
    process.exit(1);
  }
}
assert.match = (source, pattern, message) => {
  if (!pattern.test(source)) {
    console.error(`FAIL ${message}`);
    process.exit(1);
  }
};
assert.doesNotMatch = (source, pattern, message) => {
  if (pattern.test(source)) {
    console.error(`FAIL ${message}`);
    process.exit(1);
  }
};

assert.match(zh, /操作者授权第三十批：[\s\S]*§2\.32/, 'ZH status must record batch 30 against §2.32');
assert(
  zh.indexOf('## 2.31 运行配置页头计数与媒体识别摘要')
    < zh.indexOf('## 2.32 页头例外计数为零时隐藏'),
  'ZH §2.32 must follow §2.31 without renumbering earlier sections',
);
assert.match(zh, /^## 2\.32 页头例外计数为零时隐藏/m, 'ZH §2.32 must exist in place');
assert.match(zh, /「严重风险」「警告」仅在计数大于 0 时显示/, 'ZH §2.32 must hide zero subscription exception chips');
assert.match(zh, /「需要关注」仅在计数大于 0 时显示/, 'ZH §2.32 must hide zero needs-attention chips');
assert.match(zh, /「等待客服」「已超时」「等待客户」仅在计数大于 0 时显示/, 'ZH §2.32 must hide zero support status chips');
assert.match(zh, /须保留「当前筛选总数」与「更新时间」/, 'ZH §2.32 must keep support census and freshness');
assert.match(zh, /不得改 Support 的视图切换药丸、「应用」或「检查」/, 'ZH §2.32 must keep Support view-pills, Apply, and Inspect');
assert.match(zh, /不改「清除筛选」/, 'batch 30 must keep the clear-filters MUST NOT');
assert.match(zh, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 30 must keep the freeze-hint MUST NOT');
assert.match(zh, /不改站点详情的「失败运行数」/, 'batch 30 must leave site-detail failed-run counts alone');

assert(
  en.indexOf('### 2.30 Runtime-Profile Header Counts and Media Summary')
    < en.indexOf('### 2.31 Header Zero-Count Exception Chips'),
  'EN §2.31 must follow §2.30 without renumbering earlier sections',
);
assert.match(en, /show “严重风险” \/ “Critical” and “警告” \/ “Warning” only when the count is greater than 0/, 'EN §2.31 must hide zero subscription exception chips');
assert.match(en, /Keep “可管理套餐” \/ “Managed packages”/, 'EN §2.31 must keep plans census chips');
assert.match(en, /Do not change Support view pills, Apply, or Inspect/, 'EN §2.31 must keep Support view-pills, Apply, and Inspect');
assert.match(en, /Do not change “清除筛选” as a text link/, 'EN §2.31 must keep the clear-filters MUST NOT');
assert.match(en, /Do not re-hang or delete `admin\.commercial_freeze_hint`/, 'EN §2.31 must keep the freeze-hint MUST NOT');
assert.match(en, /Do not change site-detail “失败运行数”/, 'EN §2.31 must leave site-detail failed-run counts alone');

const subscriptionHeader = subscriptions.match(/<BackofficePageHeader[\s\S]*?\n      \/>/)?.[0] ?? '';
assert(subscriptionHeader.includes('summaryItems={['), 'subscriptions must still project summaryItems through the shared slot');
assert.match(
  subscriptionHeader,
  /summary\.critical > 0[\s\S]*summary_critical_metric[\s\S]*summary\.warning > 0[\s\S]*summary_warning_metric/,
  'subscription header must show critical and warning chips only when the count is greater than 0',
);
assert.doesNotMatch(
  subscriptionHeader,
  /value: formatInteger\(summary\.(critical|warning)\),\n\s+toneClassName: summary\.(critical|warning) > 0/,
  'subscription header must not keep a zero critical or warning chip',
);

assert.match(
  plans,
  /managed_packages[\s\S]*missingShellCount > 0[\s\S]*needs_attention_metric[\s\S]*active_subscriptions[\s\S]*common\.updated_at/,
  'plans header must hide needs-attention when the count is 0 and keep managed packages, active subscriptions, and updated',
);

assert.match(
  suppliers,
  /overview_configured_suppliers[\s\S]*directoryStale \|\| attentionSupplierCount > 0[\s\S]*overview_attention_suppliers[\s\S]*overview_supplier_total/,
  'model-supplier header must hide needs-attention when the count is 0, keep configured and total chips, and retain a stale placeholder',
);
assert.match(
  suppliers,
  /summaryAside=\{\([\s\S]*action_view_diagnostics/,
  'model-supplier header must keep the view-diagnostics text link',
);

const supportHeader = support.match(/<BackofficePageHeader[\s\S]*?\n      \/>/)?.[0] ?? '';
assert(supportHeader.includes('summaryItems={['), 'support tickets must still project summaryItems through the shared slot');
assert.match(
  supportHeader,
  /waitingForOperatorCount > 0[\s\S]*waiting_for_operator[\s\S]*overdueCount > 0[\s\S]*support_requests_overdue[\s\S]*waitingForCustomerCount > 0[\s\S]*waiting_for_customer[\s\S]*support_requests_total[\s\S]*common\.updated_at/,
  'support header must hide waiting-for-support, overdue, and waiting-for-customer when the count is 0, and keep filtered total and updated',
);
assert.match(support, /data-ui="support-request-view-pills"/, 'support view pills must remain');
assert.match(support, /t\('common\.apply', \{\}, 'Apply'\)/, 'support Apply must remain a visible action');
assert.match(support, /t\('admin\.support_requests_inspect_action', \{\}, 'Inspect'\)/, 'support Inspect must remain a visible action');

assert.match(pkg, /admin-header-zero-exception-chips-batch30-contract\.mjs/, 'check:admin-ui must hook the batch 30 contract');

console.log('admin-header-zero-exception-chips-batch30-contract: pass');
