#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const read = (rel) => readFileSync(resolve(root, rel), 'utf8');

const zh = read('../docs/admin-ui-spec.md');
const en = read('../docs/cloud-admin-ui-standard-v1.md');
const filter = read('src/components/admin/AdminColumnHeaderFilter.tsx');
const icon = read('src/components/admin/AdminIcon.tsx');
const identifier = read('src/components/backoffice/BackofficeIdentifier.tsx');
const payments = read('src/features/admin/accounts/AccountPaymentOrders.tsx');
const accounts = read('src/app/admin/accounts/page.tsx');
const creditPacks = read('src/app/admin/credit-packs/page.tsx');
const support = read('src/features/admin/support-requests/SupportRequestsWorkspace.tsx');
const subscriptions = read('src/app/admin/subscriptions/page.tsx');
const accountDetail = read("src/app/admin/accounts/[accountId]/page.tsx");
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

assert.match(zh, /操作者授权第二十四批：[\s\S]*§2\.26/, 'ZH status must record batch 24 against §2.26');
assert(
  zh.indexOf('## 2.25 表格列展示与列头下拉筛选') < zh.indexOf('## 2.26 截断 ID 列与列头漏斗筛选'),
  'ZH §2.26 must follow §2.25 without renumbering earlier sections',
);
assert.match(zh, /^## 2\.26 截断 ID 列与列头漏斗筛选/m, 'ZH §2.26 must exist in place');
assert.match(zh, /须改为独立列，列头使用已有人类标签/, 'ZH §2.26 must move row ⓘ ids into a labeled column');
assert.match(zh, /列中编号默认按固定可见长度截断（16 个字符加省略号），并提供复制按钮/, 'ZH §2.26 must require a fixed visible length with copy');
assert.match(zh, /若完整编号短于或等于该长度，则完整显示且不加省略号/, 'ZH §2.26 must show short ids in full');
assert.match(zh, /已标注的固定可见长度编号与复制/, 'ZH §2.26 must use fixed visible length in non-table rows');
assert.match(zh, /须改为列头漏斗（筛选）图标/, 'ZH §2.26 must replace the header select with a funnel icon');
assert.match(zh, /底部为「重置」与主按钮「确定」/, 'ZH §2.26 must require Reset and OK in the funnel panel');
assert.match(zh, /不把 Support 的视图切换药丸当作本条的同类目标/, 'ZH §2.26 must leave Support view pills alone');
assert.match(zh, /不改「清除筛选」/, 'batch 24 must keep the clear-filters MUST NOT');
assert.match(zh, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 24 must keep the freeze-hint MUST NOT');

assert(
  en.indexOf('### 2.24 Column Fields and Header Dropdown Filters') < en.indexOf('### 2.25 Truncated ID Columns and Header Funnel Filters'),
  'EN §2.25 must follow §2.24 without renumbering earlier sections',
);
assert.match(en, /dedicated column whose header uses the existing human label/, 'EN §2.25 must require a labeled ID column');
assert.match(en, /fixed visible length \(16 characters plus an ellipsis\)/, 'EN §2.25 must require a fixed visible length');
assert.match(en, /shorter than or equal to that cap, show it in full with no ellipsis/, 'EN §2.25 must show short ids in full');
assert.match(en, /funnel\/filter icon/, 'EN §2.25 must require a funnel icon on the column header');
assert.match(en, /Do not treat Support view pills as a same-class target/, 'EN §2.25 must leave Support view pills alone');

assert.match(identifier, /export const IDENTIFIER_COLUMN_VISIBLE_LENGTH = 16/, 'identifier must publish a fixed visible length of 16');
assert.match(identifier, /export function shortenIdentifierForColumn/, 'identifier must expose fixed-length column truncation');
assert.match(identifier, /value\.length <= IDENTIFIER_COLUMN_VISIBLE_LENGTH/, 'ids at or under the cap must show in full');
assert.match(identifier, /value\.slice\(0, IDENTIFIER_COLUMN_VISIBLE_LENGTH\)/, 'longer ids must keep a fixed leading length');
assert.match(identifier, /shortenIdentifierForColumn\(value\)/, 'column reveal must use the fixed-length helper');
assert.doesNotMatch(identifier, /shortenIdentifierToHalf|Math\.ceil\(value\.length \/ 2\)/, 'column identifiers must not truncate to half of each string');
assert.match(identifier, /data-ui="backoffice-identifier-column"/, 'column identifiers must keep their marker');
assert.match(identifier, /title=\{value\}/, 'column identifiers must expose the full value on hover');
assert.match(identifier, /common\.copy/, 'column identifiers must keep a copy control');

assert.match(icon, /'filter'/, 'AdminIcon must include a 24-grid funnel icon');
assert.match(icon, /filled \? 'currentColor' : 'none'/, 'the funnel icon must support a filled active state');

assert.match(filter, /name="filter"/, 'column-header filter must use the funnel icon');
assert.match(filter, /data-active=\{active \? 'true' : 'false'\}/, 'an active filter must be marked on the trigger');
assert.match(filter, /common\.reset/, 'funnel panel must include Reset');
assert.match(filter, /admin\.column_header_filter\.confirm/, 'funnel panel must include OK / 确定');
assert.match(filter, /role="radiogroup"|type="radio"/, 'single-select funnel options must be exclusive');
assert.match(filter, /aria-haspopup="dialog"/, 'funnel trigger must open a compact dialog');
assert.doesNotMatch(filter, /<select[\s\S]*aria-label=\{label\}/, 'column-header filter must no longer be a native select');

assert.match(
  accounts,
  /admin\.account_id[\s\S]*reveal="column"[\s\S]*account\.account_id/,
  'customer directory must show account ids in a labeled truncated column',
);
assert.doesNotMatch(accounts, /reveal="hint"[\s\S]*account\.account_id/, 'customer rows must not keep the account-id ⓘ');
assert.doesNotMatch(
  accounts,
  /<Link[\s\S]*account\.display_name[\s\S]*?<\/Link>\s*<BackofficeIdentifier/,
  'do not hang the account id beside or under the customer name',
);
assert.match(
  accounts,
  /AdminColumnHeaderFilter[\s\S]*customer-directory-status-filter[\s\S]*account_status_label[\s\S]*updateDirectoryUrl\(\{ status: status \|\| null, offset: null \}\)/,
  'account status funnel must stay on the column header and keep URL ownership',
);
assert.match(accounts, /underline-offset-2[\s\S]*common\.clear_filters/, 'clear filters stays a text link');

assert.match(
  creditPacks,
  /AdminColumnHeaderFilter[\s\S]*credit-pack-visibility-filter[\s\S]*credit_packs_visibility_toggle/,
  'credit-pack visibility filter must stay on the Customer visible column header',
);
assert.match(creditPacks, /defaultValue="all"/, 'credit-pack visibility default remains All');
assert.match(creditPacks, /<table[\s\S]*AdminColumnHeaderFilter[\s\S]*\{filteredItems\.length \?/, 'credit-pack visibility filter must stay in the table header when the view is empty');

assert.match(
  support,
  /admin\.support_requests_id[\s\S]*reveal="column"[\s\S]*item\.request_id/,
  'support list must show ticket ids in a labeled truncated column',
);
assert.doesNotMatch(support, /reveal="hint"[\s\S]*item\.request_id/, 'support list must not keep the ticket-id ⓘ under the title');
assert.match(support, /data-ui="support-request-view-pills"/, 'support view pills stay');
assert.match(support, /admin\.support_requests_inspect_action|检查/, 'support Inspect stays visible');

assert.match(
  subscriptions,
  /reveal="column"[\s\S]*admin\.account_id[\s\S]*subscription\.account_id/,
  'subscription queue must show a labeled truncated account id with copy',
);
assert.doesNotMatch(subscriptions, /reveal="hint"[\s\S]*subscription\.account_id/, 'subscription queue must not keep the account-id ⓘ');
assert.doesNotMatch(subscriptions, /shortIdentity\(subscription\.account_id\)/, 'subscription queue must not show an unlabeled truncated id under the name');

assert.match(
  payments,
  /reveal="column"[\s\S]*admin\.payments\.order_id[\s\S]*order\.order_id/,
  'payment order-id column stays a labeled truncated copyable column',
);
assert.doesNotMatch(payments, /data-ui="order-evidence"|admin\.payments\.order_evidence/, 'do not revive the order-evidence disclosure');

assert.match(accountDetail, /titleHint=\{`\$\{t\('admin\.account_detail\.account_id_label'/, 'account detail title ⓘ stays');
assert.match(audit, /admin\.audit_workspace\.apply_filters/, 'audit Apply filters stays visible');

assert.match(pkg, /admin-id-columns-header-funnels-batch24-contract\.mjs/, 'check:admin-ui must hook the batch 24 contract');

console.log('admin-id-columns-header-funnels-batch24-contract: pass');
