#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const read = (rel) => readFileSync(resolve(root, rel), 'utf8');

const zh = read('../docs/admin-ui-spec.md');
const en = read('../docs/cloud-admin-ui-standard-v1.md');
const page = read('src/app/admin/customer-notifications/page.tsx');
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

assert.match(zh, /操作者授权第二十五批：[\s\S]*§2\.27/, 'ZH status must record batch 25 against §2.27');
assert(
  zh.indexOf('## 2.26 截断 ID 列与列头漏斗筛选') < zh.indexOf('## 2.27 「编写服务通知」对话框布局'),
  'ZH §2.27 must follow §2.26 without renumbering earlier sections',
);
assert.match(zh, /^## 2\.27 「编写服务通知」对话框布局/m, 'ZH §2.27 must exist in place');
assert.match(zh, /不得在对话框正文再重复同一标题/, 'ZH §2.27 must drop the duplicate inner title');
assert.match(zh, /查找输入不得预填或展示完整原始 `acct_…` 编号/, 'ZH §2.27 must keep raw account ids out of search');
assert.match(zh, /不得再单独展开「客户账户编号」来重复同一批选中账户信息/, 'ZH §2.27 must fold the identifier disclosure into the selected row');
assert.match(zh, /页脚「预览收件人」「取消」/, 'ZH §2.27 must keep footer actions in one row');
assert.match(zh, /不改「清除筛选」/, 'batch 25 must keep the clear-filters MUST NOT');
assert.match(zh, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 25 must keep the freeze-hint MUST NOT');

assert(
  en.indexOf('### 2.25 Truncated ID Columns and Header Funnel Filters')
    < en.indexOf('### 2.26 Compose Service-Notice Dialog Layout'),
  'EN §2.26 must follow §2.25 without renumbering earlier sections',
);
assert.match(en, /Remove the duplicate inner heading that repeats the dialog title/, 'EN §2.26 must drop the duplicate inner title');
assert.match(en, /Do not prefill or show a full raw `acct_…` id in the customer search field/, 'EN §2.26 must keep raw account ids out of search');
assert.match(en, /Do not invent a send button that was not already in the flow/, 'EN §2.26 must not invent a new send button');

const form = page.match(/data-ui="notice-compose-form"[\s\S]*?<\/form>/);
assert(form, 'compose form must still exist');
assert.doesNotMatch(form[0], /<legend(?![^>]*sr-only)[^>]*>\{\s*t\('admin\.notices\.compose'\)/, 'compose form must not repeat the dialog title as a visible legend');
assert.match(form[0], /<legend className="sr-only">\{\s*t\('admin\.notices\.compose'\)\}/, 'compose form may keep a visually hidden legend');
assert.doesNotMatch(form[0], /BackofficeDisclosure[\s\S]*admin\.notices\.customer_identifiers/, 'compose form must not keep a customer-identifier disclosure');
assert.doesNotMatch(form[0], /break-all/, 'selected recipients and search hits must not wrap mid-id with break-all');
assert.match(form[0], /data-ui="notice-compose-audience"/, 'left column must be the audience / who-to-notify pane');
assert.match(form[0], /data-ui="notice-compose-content"/, 'right column must be the message / what-to-write pane');
assert.match(form[0], /admin\.notices\.compose_to/, 'left column must use the Who to notify heading');
assert.match(form[0], /admin\.notices\.compose_message/, 'right column must use the What to write heading');
assert.match(form[0], /shortenIdentifierForColumn\(account\.id\)/, 'search hits must use the shared fixed-length helper');
assert.match(form[0], /shortenIdentifierForColumn\(id\)/, 'selected recipients must use the shared fixed-length helper');
assert.match(form[0], /data-ui="notice-selected-recipient"/, 'selected recipients must be marked');
assert.match(form[0], /reveal="hint"/, 'selected rows must keep a hint for the full account id');
const selected = form[0].match(/data-ui="notice-selected-recipients"[\s\S]*?<\/ul>/);
assert(selected, 'selected recipient list must exist');
assert.doesNotMatch(selected[0], /btn btn-secondary btn-sm/, 'remove must not use the compact circular button class');
assert.match(selected[0], /underline-offset-2/, 'remove stays a compact text action on the same row');
assert.doesNotMatch(form[0], /type="submit"/, 'preview submit lives in the dialog footer, not inside the form fields');

assert.doesNotMatch(page, /useState\(accountId\)/, 'the search field must not initialize from the raw account id');
assert.match(page, /useState\(''\)/, 'the search field starts empty');
assert.match(page, /data-ui="notice-compose-actions"/, 'footer actions share one marked row');
assert.match(
  page,
  /data-ui="notice-compose-actions"[\s\S]*common\.cancel[\s\S]*admin\.notices\.preview[\s\S]*admin\.notices\.send/,
  'footer row must include Cancel, Preview recipients, and the existing Send action',
);
assert.match(page, /form="notice-compose-form"/, 'preview in the footer must submit the compose form');
assert.match(i18n, /'admin\.notices\.compose_to': 'Who to notify'/, 'EN column heading is Who to notify');
assert.match(i18n, /'admin\.notices\.compose_to': '发给谁'/, 'ZH column heading is 发给谁');
assert.match(i18n, /'admin\.notices\.compose_message': 'What to write'/, 'EN column heading is What to write');
assert.match(i18n, /'admin\.notices\.compose_message': '写什么'/, 'ZH column heading is 写什么');
assert.match(pkg, /admin-compose-notice-dialog-batch25-contract\.mjs/, 'check:admin-ui must hook the batch 25 contract');

console.log('admin-compose-notice-dialog-batch25-contract: pass');
