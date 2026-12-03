#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const read = (rel) => readFileSync(resolve(root, rel), 'utf8');

const zh = read('../docs/admin-ui-spec.md');
const en = read('../docs/cloud-admin-ui-standard-v1.md');
const frame = read('src/components/admin/AdminDataTableFrame.tsx');
const pager = read('src/components/ui/ListPagination.tsx');
const identifier = read('src/components/backoffice/BackofficeIdentifier.tsx');
const accounts = read('src/app/admin/accounts/page.tsx');
const accountDetail = read('src/app/admin/accounts/[accountId]/page.tsx');
const payments = read('src/features/admin/accounts/AccountPaymentOrders.tsx');
const audit = read('src/features/admin/audit/AdminAuditWorkspace.tsx');
const support = read('src/features/admin/support-requests/SupportRequestsWorkspace.tsx');
const subscriptions = read('src/app/admin/subscriptions/page.tsx');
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

assert.match(zh, /操作者授权第二十二批：[\s\S]*§2\.24/, 'ZH status must record batch 22 against §2.24');
assert(zh.indexOf('## 2.24 表格分隔线与技术编号默认隐藏') < (zh.search(/^## 2\.25 /m) === -1 ? zh.length + 1 : zh.search(/^## 2\.25 /m)), 'ZH §2.24 stays in place; later batches may add §2.25 after it');
assert.match(zh, /^## 2\.24 表格分隔线与技术编号默认隐藏/m, 'ZH §2.24 must exist in place');
assert.match(zh, /保留外框与行间细线，去掉筛选工具栏下方与表足处的多余分隔线/, 'ZH §2.24 must quiet toolbar and footer rules');
assert.match(zh, /原始技术编号[\s\S]*不得再始终可见[\s\S]*ⓘ[\s\S]*复制/, 'ZH §2.24 must hide default technical ids behind a hint or copy control');
assert.match(zh, /同一 `pay_` 只保留一次，并标注「订单号」/, 'ZH §2.24 must keep a voucher pay_ id once and label it 订单号');

assert.match(en, /^### 2\.23 Quiet Table Rules and Hidden Technical IDs/m, 'EN §2.23 must exist; do not renumber earlier EN sections');
assert(en.indexOf('### 2.23 Quiet Table Rules and Hidden Technical IDs') < (en.search(/^### 2\.24 /m) === -1 ? en.length + 1 : en.search(/^### 2\.24 /m)), 'EN §2.23 stays in place; later batches may add §2.24 after it');
assert.match(en, /Remove the extra rules under the filter toolbar and at the footer/, 'EN §2.23 must remove toolbar and footer rules');
assert.match(en, /must not stay always visible/, 'EN §2.23 must hide default technical ids');

assert.match(frame, /framed = true/, 'shared table frame must support an unframed nested card');
assert.match(frame, /data-framed=\{framed \? 'true' : 'false'\}/, 'frame must expose framed state');
assert.doesNotMatch(frame, /<div className=\{`flex border-b border-slate-200/, 'shared frame header must not add a rule under the toolbar');
assert.match(frame, /<div className=\{`flex \$\{/, 'shared frame header row remains');

assert.match(pager, /divider = true/, 'ListPagination must keep a default divider for portal callers');
assert.match(pager, /divider \? 'border-t border-slate-200/, 'ListPagination divider must be optional');

assert.match(identifier, /reveal\?: 'visible' \| 'hint'( \| 'column')?/, 'identifier must support hint reveal');
assert.match(identifier, /data-ui="backoffice-identifier-hint"/, 'hidden identifiers must use a dedicated hint marker');
assert.match(identifier, /navigator\.clipboard\.writeText\(value\)/, 'hidden identifiers must remain copyable');

assert.match(accounts, /framed=\{false\}/, 'customer directory must not nest a second framed table inside the card');
assert.match(accounts, /data-ui="customer-directory-toolbar"[\s\S]*className="flex flex-col gap-3 px-4 py-4"/, 'customer toolbar must drop the extra rule under the filters');
assert.match(accounts, /data-ui="customer-directory-range" className="px-5 py-4 text-xs text-slate-500/, 'customer footer range must drop the extra footer rule');
assert.match(accounts, /divider=\{false\}/, 'customer pager must drop the footer rule');
assert.match(accounts, /reveal="column"[\s\S]*account\.account_id/, 'customer row ids must stay in a labeled column, not under the name');
assert.doesNotMatch(accounts, /<BackofficeIdentifier value=\{account\.account_id\} className="block text-xs" \/>/, 'customer row ids must not stay always-visible under the name');
assert.doesNotMatch(accounts, /reveal="hint"[\s\S]*account\.account_id/, 'customer row ids must not return to a row ⓘ');
assert.match(accounts, /admin\.accounts\.add_customer_action/, 'Add customer stays');
assert.match(accounts, /common\.details/, 'row Details stays');
assert.match(accounts, /common\.clear_filters/, 'Clear filters stays');

assert.match(accountDetail, /titleHint=\{`\$\{t\('admin\.account_detail\.account_id_label'/, 'account detail must fold the account id into the title hint');
assert.doesNotMatch(accountDetail, /customer_identity[\s\S]*shortIdentity\(account\.account_id\)/, 'account detail subtitle must not keep the raw account id');
assert.match(accountDetail, /scope=\{account\.primary_identity\?\.email \? <span>\{account\.primary_identity\.email\}<\/span> : undefined\}/, 'account detail must keep the email visible when present');

assert.match(payments, /admin\.payments\.order_id[\s\S]*order\.order_id/, 'a labeled Order ID must remain available for the pay_ value');
assert.match(payments, /external_order_no && order\.external_order_no !== order\.order_id/, 'a distinct payment-channel number must not repeat the same pay_ id');

assert.doesNotMatch(payments, /<p className="break-words font-medium">\{order\.subject\}<\/p>\s*<BackofficeIdentifier value=\{order\.order_id\} \/>/, 'payment rows must not show a raw pay_ id under the title');
assert.doesNotMatch(payments, /<summary[\s\S]*order_evidence[\s\S]*<p className="mt-1 break-all">\{order\.order_id\}<\/p>/, 'voucher disclosure must not repeat an unlabeled pay_ id');

assert.match(audit, /data-ui="admin-audit-filter-workbench" className="p-3"/, 'audit filter workbench must drop the extra toolbar rule');
assert.match(audit, /data-ui="admin-audit-pagination" className="flex items-center justify-between px-3 py-2"/, 'audit footer must drop the extra footer rule');
assert.match(audit, /admin\.audit_workspace\.apply_filters[\s\S]*admin\.audit_workspace\.clear_filters/, 'audit Apply filters and Clear filters stay visible');

assert.match(support, /data-ui="support-request-toolbar"[\s\S]*className="flex flex-wrap items-center gap-2 px-3 py-2"/, 'support toolbar must drop the extra rule');
assert.match(support, /support-request-single-page-range" className="px-3 py-3 text-xs/, 'support footer range must drop the extra rule');
assert.match(support, /reveal="column"[\s\S]*item\.request_id/, 'support list must keep ticket ids in a labeled column, not under the title');
assert.match(support, /data-ui="support-request-view-pills"/, 'support view pills stay');

assert.match(subscriptions, /reveal="column"[\s\S]*subscription\.account_id/, 'subscription queue account ids must stay labeled, not under the name');
assert.doesNotMatch(subscriptions, /shortIdentity\(subscription\.account_id\)/, 'subscription queue must not show a truncated account id under the name');
assert.doesNotMatch(subscriptions, /reveal="hint"[\s\S]*subscription\.account_id/, 'subscription queue must not return to a row ⓘ');
assert.match(subscriptions, /divider=\{false\}/, 'subscription pager must drop the footer rule');

assert.match(pkg, /admin-table-chrome-identifiers-batch22-contract\.mjs/, 'check:admin-ui must hook the batch 22 contract');
assert.match(zh, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 22 must keep the freeze-hint MUST NOT');
assert.match(zh, /不改「清除筛选」/, 'batch 22 must keep the clear-filters MUST NOT');

console.log('admin-table-chrome-identifiers-batch22-contract: pass');
