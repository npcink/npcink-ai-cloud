#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const read = (rel) => readFileSync(resolve(root, rel), 'utf8');

const zh = read('../docs/admin-ui-spec.md');
const en = read('../docs/cloud-admin-ui-standard-v1.md');
const filter = read('src/components/admin/AdminColumnHeaderFilter.tsx');
const identifier = read('src/components/backoffice/BackofficeIdentifier.tsx');
const payments = read('src/features/admin/accounts/AccountPaymentOrders.tsx');
const accounts = read('src/app/admin/accounts/page.tsx');
const creditPacks = read('src/app/admin/credit-packs/page.tsx');
const support = read('src/features/admin/support-requests/SupportRequestsWorkspace.tsx');
const audit = read('src/features/admin/audit/AdminAuditWorkspace.tsx');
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

assert.match(zh, /操作者授权第二十三批：[\s\S]*§2\.25/, 'ZH status must record batch 23 against §2.25');
assert(
  zh.indexOf('## 2.24 表格分隔线与技术编号默认隐藏') < zh.indexOf('## 2.25 表格列展示与列头下拉筛选'),
  'ZH §2.25 must follow §2.24 without renumbering earlier sections',
);
assert.match(zh, /^## 2\.25 表格列展示与列头下拉筛选/m, 'ZH §2.25 must exist in place');
assert.match(zh, /须改为独立列，并去掉该披露/, 'ZH §2.25 must move order id and refund deadline into columns');
assert.match(zh, /订单号列须有人类列头「订单号」/, 'ZH §2.25 must require a labeled 订单号 column');
assert.match(zh, /须合并到该列头的下拉筛选/, 'ZH §2.25 must move account-status pills into the column header');
assert.match(zh, /不把 Support 的视图切换药丸当作本条的同类目标/, 'ZH §2.25 must leave Support view pills alone');
assert.match(zh, /不改「清除筛选」/, 'batch 23 must keep the clear-filters MUST NOT');
assert.match(zh, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 23 must keep the freeze-hint MUST NOT');

assert(
  en.indexOf('### 2.23 Quiet Table Rules and Hidden Technical IDs') < en.indexOf('### 2.24 Column Fields and Header Dropdown Filters'),
  'EN §2.24 must follow §2.23 without renumbering earlier sections',
);
assert.match(en, /move both into table columns and remove that disclosure/, 'EN §2.24 must move the two order fields into columns');
assert.match(en, /dropdown on the “账户状态” \/ “Account status” column header/, 'EN §2.24 must move status pills into the column header');
assert.match(en, /Do not treat Support view pills as a same-class target/, 'EN §2.24 must leave Support view pills alone');

assert.match(filter, /export function AdminColumnHeaderFilter/, 'shared column-header filter must exist');
assert.match(filter, /<select[\s\S]*aria-label=\{label\}[\s\S]*value=\{value\}/, 'column-header filter must be a labeled dropdown that shows the current value');

assert.match(identifier, /reveal\?: 'visible' \| 'hint' \| 'column'/, 'identifier must support a labeled column reveal');
assert.match(identifier, /data-ui="backoffice-identifier-column"/, 'column identifiers must use a dedicated marker');
assert.match(identifier, /title=\{value\}/, 'column identifiers must expose the full value on hover');

assert.match(
  payments,
  /<th className="px-4 py-2">\{t\('admin\.payments\.order_id', \{\}, 'Order ID'\)\}<\/th>/,
  'payment table must have a labeled Order ID column header',
);
assert.match(
  payments,
  /<th className="px-4 py-2">\{t\('admin\.payments\.deadline'\)\}<\/th>/,
  'payment table must have a refund-deadline column header',
);
assert.match(
  payments,
  /reveal="column"[\s\S]*admin\.payments\.order_id[\s\S]*order\.order_id/,
  'order id must appear in the labeled column with truncation and copy',
);
assert.match(
  payments,
  /order\.refund_window_end_at \? formatDate\(order\.refund_window_end_at\)/,
  'refund deadline must appear in its own column',
);
assert.match(
  payments,
  /admin\.payments\.not_recorded/,
  'rows without a refund deadline must use a clear placeholder',
);
assert.doesNotMatch(payments, /data-ui="order-evidence"|admin\.payments\.order_evidence/, 'the order-evidence disclosure must be removed');
assert.doesNotMatch(
  payments,
  /BackofficeIdentifier reveal="hint"[\s\S]*order\.order_id/,
  'do not keep an unlabeled or hint pay_ under the plan title',
);
assert.match(
  payments,
  /external_order_no && order\.external_order_no !== order\.order_id/,
  'a distinct payment-channel number may stay as a labeled secondary line',
);
assert.match(payments, /admin\.payments\.order[\s\S]*admin\.payments\.amount[\s\S]*admin\.payments\.state[\s\S]*admin\.payments\.refund/, 'existing payment columns stay');
assert.match(payments, /AdminRefreshButton/, 'payment card refresh stays');
assert.match(payments, /admin\.payments\.evidence/, 'refund evidence disclosure stays');

assert.match(accounts, /AdminColumnHeaderFilter[\s\S]*customer-directory-status-filter[\s\S]*account_status_label/, 'customer directory status filter must live on the account-status column header');
assert.match(accounts, /updateDirectoryUrl\(\{ status: status \|\| null, offset: null \}\)/, 'column-header status changes must keep URL ownership');
assert.doesNotMatch(accounts, /BackofficeFilterPill/, 'customer directory must not keep toolbar status pills');
assert.match(accounts, /customer-directory-search[\s\S]*admin\.accounts\.sort_label/, 'search and sort stay in the toolbar');
assert.match(accounts, /underline-offset-2[\s\S]*common\.clear_filters/, 'clear filters stays a text link');
for (const key of ['common.all', 'status.active', 'status.inactive', 'status.suspended']) {
  assert(accounts.includes(`t('${key}'`), `status dropdown must reuse ${key}`);
}

assert.match(creditPacks, /AdminColumnHeaderFilter[\s\S]*credit-pack-visibility-filter[\s\S]*credit_packs_visibility_toggle/, 'credit-pack visibility pills must move onto the Customer visible column header');
assert.match(creditPacks, /updateCatalogUrl\(\{ status, focus: null \}\)/, 'credit-pack visibility filter must keep URL ownership');
assert.doesNotMatch(creditPacks, /aria-pressed=\{statusFilter === status\}/, 'credit-pack catalog must not keep header-action visibility pills');
assert.match(creditPacks, /<table[\s\S]*AdminColumnHeaderFilter[\s\S]*\{filteredItems\.length \?/, 'credit-pack visibility filter must stay in the table header when the view is empty');
assert.doesNotMatch(creditPacks, /filteredItems\.length \? \([\s\S]*AdminColumnHeaderFilter/, 'credit-pack visibility filter must not live only in the non-empty branch');

assert.match(support, /data-ui="support-request-view-pills"/, 'Support view pills stay');
assert.match(support, /admin\.support_requests_apply|common\.apply/, 'Support Apply stays visible');
assert.match(audit, /admin\.audit_workspace\.apply_filters/, 'audit Apply filters stays visible');
assert.match(pkg, /admin-column-filters-order-fields-batch23-contract\.mjs/, 'check:admin-ui must hook the batch 23 contract');

console.log('admin-column-filters-order-fields-batch23-contract: pass');
