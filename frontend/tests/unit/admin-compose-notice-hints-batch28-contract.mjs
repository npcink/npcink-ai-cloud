#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const read = (rel) => readFileSync(resolve(root, rel), 'utf8');

const zh = read('../docs/admin-ui-spec.md');
const en = read('../docs/cloud-admin-ui-standard-v1.md');
const page = read('src/app/admin/customer-notifications/page.tsx');
const modal = read('src/components/ui/Modal.tsx');
const i18n = read('src/lib/i18n.ts');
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

assert.match(zh, /操作者授权第二十八批：[\s\S]*§2\.30/, 'ZH status must record batch 28 against §2.30');
assert(
  zh.indexOf('## 2.29 站点详情标题行编号') < zh.indexOf('## 2.30 「编写服务通知」标题提示与选中编号'),
  'ZH §2.30 must follow §2.29 without renumbering earlier sections',
);
assert.match(zh, /^## 2\.30 「编写服务通知」标题提示与选中编号/m, 'ZH §2.30 must exist in place');
assert.match(zh, /须收入标题旁的一个 ℹ/, 'ZH §2.30 must fold scope and search copy into one title-adjacent hint');
assert.match(zh, /不得作为「发送范围」或查找字段下的正文辅助说明/, 'ZH §2.30 must drop field-level helper copy');
assert.match(zh, /也不得在字段标签后再留一个空的提示标记/, 'ZH §2.30 must not leave an empty hint after the field label');
assert.match(zh, /选中收件人行默认只显示邮箱/, 'ZH §2.30 must show email first on the selected row');
assert.match(zh, /账户编号放入该行的 ℹ，提示内可复制完整编号/, 'ZH §2.30 must keep the id inside the selected-row hint with copy');
assert.match(zh, /但仍须支持用账户编号查找/, 'ZH §2.30 must keep account-id search');
assert.match(zh, /不改「清除筛选」/, 'batch 28 must keep the clear-filters MUST NOT');
assert.match(zh, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 28 must keep the freeze-hint MUST NOT');

assert(
  en.indexOf('### 2.28 Site-Detail Header Identifier')
    < en.indexOf('### 2.29 Compose-Notice Title Hint and Selected IDs'),
  'EN §2.29 must follow §2.28 without renumbering earlier sections',
);
assert.match(en, /Fold the recipient-scope caveats/, 'EN §2.29 must fold scope copy into the title hint');
assert.match(en, /Do not leave that copy as helper text under “发送范围” \/ “Recipients”/, 'EN §2.29 must drop field-level helper copy');
assert.match(en, /show the email by default/, 'EN §2.29 must show email first on the selected row');
assert.match(en, /searching by account id must still find the account/, 'EN §2.29 must keep account-id search');

assert.match(modal, /titleAccessory\?: React\.ReactNode/, 'Modal must accept an optional title accessory');
assert.match(
  page,
  /titleAccessory=\{\([\s\S]*data-ui="notice-compose-title-hint"[\s\S]*AdminHelpTip[\s\S]*admin\.notices\.compose_hint_label/,
  'compose dialog must attach one title-adjacent help tip',
);
assert.match(
  page,
  /data-ui="notice-compose-title-hint"[\s\S]*admin\.notices\.all_scope[\s\S]*admin\.notices\.owner_scope[\s\S]*admin\.notices\.search_hint/,
  'title hint must carry scope caveats and search guidance',
);
assert.doesNotMatch(
  page,
  /<p className="mt-1 text-sm text-slate-600 dark:text-slate-300">\s*\{t\(v\.audience === 'all' \? 'admin\.notices\.all_scope' : 'admin\.notices\.owner_scope'\)\}/,
  'compose form must not keep scope copy under the Recipients field',
);

const form = page.match(/data-ui="notice-compose-form"[\s\S]*?<\/form>/);
assert(form, 'compose form must still exist');
assert.doesNotMatch(form[0], /AdminHelpTip/, 'compose form body must not add a second help tip');
assert.doesNotMatch(
  form[0],
  /accountPrimary\(account\)\} · \{shortenIdentifierForColumn\(account\.id\)\}/,
  'search hits must not show a visible mid-dot truncated id by default',
);
const selected = form[0].match(/data-ui="notice-selected-recipients"[\s\S]*?<\/ul>/);
assert(selected, 'selected recipient list must exist');
assert.match(selected[0], /renderAccountFacing\(knownAccounts\[id\], id\)/, 'selected row uses the email / name / labeled-id facing helper');
assert.doesNotMatch(
  selected[0],
  /whitespace-nowrap font-mono[\s\S]*shortenIdentifierForColumn\(id\)/,
  'selected row must not show a bare truncated id beside the facing label',
);
assert.match(selected[0], /BackofficeIdentifier[\s\S]*reveal="hint"[\s\S]*value=\{id\}/, 'selected row keeps the full account id in a hint with copy');
assert.match(page, /option\?\.email\?\.trim\(\)/, 'facing label prefers email when present');
assert.match(page, /useState\(''\)/, 'the search field starts empty');
assert.doesNotMatch(page, /useState\(accountId\)/, 'the search field must not initialize from the raw account id');
assert.match(page, /\/api\/admin\/accounts\?q=\$\{encodeURIComponent\(query\)\}/, 'customer search still uses the accounts list query, which matches account ids');

assert.match(i18n, /'admin\.notices\.search': 'Find customers'/, 'EN search label is shortened');
assert.match(i18n, /'admin\.notices\.search': '查找客户'/, 'ZH search label is shortened');
assert.match(i18n, /'admin\.notices\.search_hint': 'Search by name, email, or account ID\.'/, 'EN search hint mentions account ID');
assert.match(i18n, /'admin\.notices\.search_hint': '可按名称、邮箱或账户编号查找。'/, 'ZH search hint mentions account ID');
assert.match(pkg, /admin-compose-notice-hints-batch28-contract\.mjs/, 'check:admin-ui must hook the batch 28 contract');

console.log('admin-compose-notice-hints-batch28-contract: pass');
