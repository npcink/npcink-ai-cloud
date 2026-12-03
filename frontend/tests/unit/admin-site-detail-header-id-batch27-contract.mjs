#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const read = (rel) => readFileSync(resolve(root, rel), 'utf8');

const zh = read('../docs/admin-ui-spec.md');
const en = read('../docs/cloud-admin-ui-standard-v1.md');
const page = read('src/app/admin/sites/[siteId]/page.tsx');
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

assert.match(zh, /操作者授权第二十七批：[\s\S]*§2\.29/, 'ZH status must record batch 27 against §2.29');
assert(
  zh.indexOf('## 2.28 对话框与检查器残留：重复标题、未标注编号与标识折行')
    < zh.indexOf('## 2.29 站点详情标题行编号'),
  'ZH §2.29 must follow §2.28 without renumbering earlier sections',
);
assert.match(zh, /^## 2\.29 站点详情标题行编号/m, 'ZH §2.29 must exist in place');
assert.match(zh, /不得在标题行事实区放置未标注的原始 `site_…` 编号/, 'ZH §2.29 must keep unlabeled site ids out of the header fact row');
assert.match(zh, /固定可见长度 16/, 'ZH §2.29 must keep the 16-character column cap');
assert.match(zh, /不改「清除筛选」/, 'batch 27 must keep the clear-filters MUST NOT');
assert.match(zh, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 27 must keep the freeze-hint MUST NOT');
assert.match(zh, /不改客户「站点」卡片把截断 `site_id` 作为行主题链接标题的既有用法/, 'batch 27 must not retarget customer site-card link titles');

assert(
  en.indexOf('### 2.27 Leftover Overlay Titles, Unlabeled IDs, and Mid-Token Wrap')
    < en.indexOf('### 2.28 Site-Detail Header Identifier'),
  'EN §2.28 must follow §2.27 without renumbering earlier sections',
);
assert.match(en, /do not place an unlabeled raw `site_.{1,3}` id in the header fact row/, 'EN §2.28 must keep unlabeled site ids out of the header fact row');
assert.match(en, /fixed visible length of 16 characters/, 'EN §2.28 must keep the 16-character column cap');
assert.match(en, /Do not change customer “站点” \/ “Sites” cards/, 'EN §2.28 must not retarget customer site-card link titles');

const aside = page.match(/summaryAside=\{\([\s\S]*?<\/div>\s*\)\}/);
assert(aside, 'site detail must still project summaryAside in the page header');
assert.match(aside[0], /data-ui="site-detail-id"/, 'site-detail header marks the labeled site id');
assert.match(
  aside[0],
  /data-ui="site-detail-id"[\s\S]*admin\.site_detail\.site_id_label[\s\S]*BackofficeIdentifier[\s\S]*site\.site_id[\s\S]*reveal="column"/,
  'site-detail header must use a labeled column identifier with copy',
);
assert.doesNotMatch(
  aside[0],
  /<BackofficeIdentifier value=\{site\.site_id\} className="text-xs text-gray-500/,
  'site-detail header must not show an unlabeled default-truncated site id',
);

assert.match(i18n, /'admin\.site_detail\.site_id_label': 'Site ID'/, 'EN site id label exists');
assert.match(i18n, /'admin\.site_detail\.site_id_label': '站点编号'/, 'ZH site id label exists');
assert.match(pkg, /admin-site-detail-header-id-batch27-contract\.mjs/, 'check:admin-ui must hook the batch 27 contract');

console.log('admin-site-detail-header-id-batch27-contract: pass');
