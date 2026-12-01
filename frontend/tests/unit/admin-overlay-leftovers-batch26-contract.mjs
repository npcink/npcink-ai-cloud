#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const read = (rel) => readFileSync(resolve(root, rel), 'utf8');

const zh = read('../docs/admin-ui-spec.md');
const en = read('../docs/cloud-admin-ui-standard-v1.md');
const accountPage = read('src/app/admin/accounts/[accountId]/page.tsx');
const creditPacks = read('src/app/admin/credit-packs/page.tsx');
const pluginHistory = read('src/features/admin/observability/PluginHistory.tsx');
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

assert.match(zh, /操作者授权第二十六批：[\s\S]*§2\.28/, 'ZH status must record batch 26 against §2.28');
assert(
  zh.indexOf('## 2.27 「编写服务通知」对话框布局') < zh.indexOf('## 2.28 对话框与检查器残留：重复标题、未标注编号与标识折行'),
  'ZH §2.28 must follow §2.27 without renumbering earlier sections',
);
assert.match(zh, /^## 2\.28 对话框与检查器残留：重复标题、未标注编号与标识折行/m, 'ZH §2.28 must exist in place');
assert.match(zh, /不得在抽屉正文再重复同一标题、说明或徽章/, 'ZH §2.28 must drop the change-package inner title');
assert.match(zh, /不得在人类标题旁放置未标注的原始 `pack_…` 编号/, 'ZH §2.28 must keep unlabeled pack ids out of title chrome');
assert.match(zh, /不得在标识中间折行/, 'ZH §2.28 must stop mid-identifier wrap in the plugin inspector');
assert.match(zh, /不改「清除筛选」/, 'batch 26 must keep the clear-filters MUST NOT');
assert.match(zh, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 26 must keep the freeze-hint MUST NOT');

assert(
  en.indexOf('### 2.26 Compose Service-Notice Dialog Layout')
    < en.indexOf('### 2.27 Leftover Overlay Titles, Unlabeled IDs, and Mid-Token Wrap'),
  'EN §2.27 must follow §2.26 without renumbering earlier sections',
);
assert.match(en, /Do not repeat that same title, description, or badge in the drawer body/, 'EN §2.27 must drop the change-package inner title');
assert.match(en, /do not place an unlabeled raw `pack_.{1,3}` id beside the human title/, 'EN §2.27 must keep unlabeled pack ids out of title chrome');
assert.match(en, /do not wrap mid-identifier/, 'EN §2.27 must stop mid-identifier wrap in the plugin inspector');

const packageDrawer = accountPage.match(
  /<AdminInspectorDrawer\s+open=\{activeDrawer === 'package'\}[\s\S]*?<\/AdminInspectorDrawer>/,
);
assert(packageDrawer, 'change-package drawer must still exist');
assert.match(packageDrawer[0], /title=\{t\('admin\.account_detail\.change_customer_package_label'/, 'drawer keeps the package title');
assert.match(packageDrawer[0], /description=\{t\('admin\.account_detail\.change_customer_package_desc'/, 'drawer keeps the package description');
assert.match(packageDrawer[0], /headerAccessory=\{<BackofficeStatusBadge[\s\S]*admin\.operator_managed/, 'drawer keeps the operator-managed badge in the header');
assert.match(packageDrawer[0], /dataUi="account-package-comparison"/, 'package comparison table stays in the drawer');
assert.match(packageDrawer[0], /headerVisibility="sr-only"/, 'comparison table title stays visually hidden');
const packageBody = packageDrawer[0].replace(/^[\s\S]*?onClose=\{[^}]+\}\s*>/, '');
assert.doesNotMatch(packageBody, /admin-section-kicker[\s\S]*change_customer_package_label/, 'drawer body must not repeat the title as a kicker');
assert.doesNotMatch(packageBody, /change_customer_package_desc/, 'drawer body must not repeat the package description');
assert.doesNotMatch(packageBody, /admin\.operator_managed/, 'drawer body must not repeat the operator-managed badge');

assert.match(creditPacks, /data-ui="credit-pack-id"/, 'credit-pack dialog marks the labeled pack id');
assert.match(
  creditPacks,
  /data-ui="credit-pack-id"[\s\S]*admin\.credit_packs_pack_id_label[\s\S]*BackofficeIdentifier[\s\S]*draft\.pack_id[\s\S]*reveal="column"/,
  'credit-pack title chrome must use a labeled column identifier with copy',
);
assert.doesNotMatch(
  creditPacks,
  /headerAccessory=\{draft \? <span className="font-mono[^"]*">\{draft\.pack_id\}<\/span>/,
  'credit-pack title chrome must not show an unlabeled raw pack id',
);
assert.match(i18n, /'admin\.credit_packs_pack_id_label': 'Pack ID'/, 'EN pack id label exists');
assert.match(i18n, /'admin\.credit_packs_pack_id_label': '积分包编号'/, 'ZH pack id label exists');

const problemScope = pluginHistory.match(/data-ui="plugin-history-problem-scope"[\s\S]*?<\/div>/);
assert(problemScope, 'plugin history must mark the retained-record scope summary');
assert.doesNotMatch(problemScope[0], /break-all/, 'problem scope must not use break-all mid-wrap');
assert.match(problemScope[0], /flex flex-wrap/, 'problem scope wraps at separators');
assert.match(problemScope[0], /reveal="column"/, 'problem-scope technical tokens use the column identifier');

const sourceCell = pluginHistory.match(/data-ui="plugin-history-source-cell"[\s\S]*?<\/td>/);
assert(sourceCell, 'plugin history must mark the source / site cell');
assert.doesNotMatch(sourceCell[0], /break-all/, 'source / site cell must not use break-all mid-wrap');
assert.match(sourceCell[0], /whitespace-nowrap/, 'source / site text stays nowrap or truncated at the token');

const statusCell = pluginHistory.match(/data-ui="plugin-history-status-cell"[\s\S]*?<\/td>/);
assert(statusCell, 'plugin history must mark the status cell');
assert.doesNotMatch(statusCell[0], /break-all/, 'status-cell error codes must not use break-all mid-wrap');
assert.match(statusCell[0], /error_code[\s\S]*BackofficeIdentifier[\s\S]*reveal="column"/, 'error codes use the column identifier');

assert.match(pkg, /admin-overlay-leftovers-batch26-contract\.mjs/, 'check:admin-ui must hook the batch 26 contract');

console.log('admin-overlay-leftovers-batch26-contract: pass');
