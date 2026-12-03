#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const read = (rel) => readFileSync(resolve(root, rel), 'utf8');

const zh = read('../docs/admin-ui-spec.md');
const en = read('../docs/cloud-admin-ui-standard-v1.md');
const panel = read('src/features/admin/ai-resources/ModelReferencePanel.tsx');
const page = read('src/app/admin/ai-resources/page.tsx');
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

assert.match(zh, /操作者授权第三十三批：[\s\S]*§2\.34/, 'ZH status must record batch 33 against §2.34');
assert(
  zh.indexOf('## 2.33 运行配置媒体识别条移出页头（2026-12-01 操作者授权）')
    < zh.indexOf('## 2.34 供应商编辑器参考资料页收紧（2026-12-01 操作者授权）'),
  'ZH §2.34 must follow §2.33 without renumbering earlier sections',
);
assert.match(
  zh,
  /^## 2\.34 供应商编辑器参考资料页收紧（2026-12-01 操作者授权）/m,
  'ZH §2.34 must describe the provider reference-catalog tab tightening',
);
assert.match(
  zh.slice(zh.indexOf('## 2.34'), zh.indexOf('## 3.')),
  /单一 ⓘ[\s\S]*资料源[\s\S]*更新参考资料[\s\S]*justify-between/,
  'ZH §2.34 must require one tip, shortened visible controls, and a packed freshness row',
);

assert.match(
  en,
  /^### 2\.33 Provider Editor Reference-Catalog Tab \(operator-authorized 2026-12-01\)$/m,
  'EN §2.33 must describe the provider reference-catalog tab tightening',
);
assert(
  en.indexOf('### 2.32 Runtime-Profile Media-Recognition Bar (operator-authorized 2026-12-01)')
    < en.indexOf('### 2.33 Provider Editor Reference-Catalog Tab (operator-authorized 2026-12-01)'),
  'EN §2.33 must follow §2.32 without renumbering earlier sections',
);
assert.match(
  en.slice(en.indexOf('### 2.33 Provider Editor Reference-Catalog Tab'), en.indexOf('## 3.')),
  /single title-adjacent ⓘ[\s\S]*Update reference information[\s\S]*justify-between/,
  'EN §2.33 must require one tip, shortened visible controls, and a packed freshness row',
);

assert.match(
  panel,
  /flex min-w-0 flex-wrap items-center gap-x-3[\s\S]*reference_stale[\s\S]*model-visibility-status[\s\S]*model-reference-retry[\s\S]*action_sync_model_references/,
  'the reference panel must pack freshness with the update action on one compact row',
);
assert.doesNotMatch(
  panel,
  /justify-between/,
  'the reference panel must not stretch freshness and the update action with justify-between',
);
assert.match(
  panel,
  /reference_current_models[\s\S]*reference_exact_model_missing[\s\S]*reference_other_models[\s\S]*field_search_models[\s\S]*history_view_preference[\s\S]*model_visibility_empty/,
  'the reference panel must keep the current-model section, empty state, historical disclosure, filter, checkbox, and unmatched-filter empty line',
);
assert.doesNotMatch(
  panel,
  /reference_other_note|reference_historical_count|reference_panel_note/,
  'the reference panel must not keep the folded read-only helpers as always-visible copy',
);
assert.match(
  panel,
  /reference_source_view_label/,
  'the reference panel must keep the source control',
);

assert.match(
  page,
  /data-ui="model-reference-tab-help"[\s\S]*<AdminHelpTip label=\{aiText\('reference_tab_help_label'/,
  'the Reference information tab must have one title-adjacent help tip',
);
assert.match(
  page,
  /providerWorkbenchSection === 'references' \? '' : aiText\('save_supplier_short'/,
  'the references tab must not keep the read-only footer notice as visible footer copy',
);
assert.match(
  page,
  /providerWorkbenchSection === 'references' \? <div key="reference-actions"[\s\S]*action_cancel[\s\S]*action_manage_models/,
  'the references tab must keep Cancel and Manage models footer actions',
);
assert.match(
  page,
  /headerAccessory=\{<AdminHelpTip label=\{aiText\('save_help'/,
  'the shared dialog must keep the existing save help tip on the title for other tabs',
);
assert(
  (page.match(/<AdminHelpTip /g) || []).length === 3,
  'the provider dialog must keep the save tip and reference tip, and may add the models tab tip from batch 34',
);

assert.match(
  i18n,
  /'admin\.ai_resources\.reference_source_view_label': 'Reference source'/,
  'EN source label must drop the view-only parenthesis',
);
assert.match(
  i18n,
  /'admin\.ai_resources\.reference_source_view_label': '参考资料来源'/,
  'ZH source label must drop the 仅浏览 parenthesis',
);
assert.doesNotMatch(
  i18n,
  /reference_source_view_label': 'Reference source \(view only\)'|reference_source_view_label': '参考资料来源（仅浏览）'/,
  'source labels must not keep the view-only parenthesis',
);
assert.match(
  i18n,
  /'admin\.ai_resources\.history_view_preference': 'Show historical\/deprecated models'/,
  'EN checkbox label must be shortened',
);
assert.match(
  i18n,
  /'admin\.ai_resources\.history_view_preference': '显示历史\/废弃型号'/,
  'ZH checkbox label must be shortened',
);
assert.doesNotMatch(
  i18n,
  /history_view_preference': 'Show historical\/deprecated models \(list only|history_view_preference': '显示历史\/废弃型号（仅影响列表/,
  'checkbox labels must not keep the long parenthesis',
);
assert.match(
  i18n,
  /'admin\.ai_resources\.reference_tab_help': 'Reference information is view-only and read-only[\s\S]*inspection only and cannot be enabled here[\s\S]*remembered in this browser\.'/,
  'EN tip must fold the view-only, read-only, historical, and list-preference caveats',
);
assert.match(
  i18n,
  /'admin\.ai_resources\.reference_tab_help': '参考资料仅浏览，只读，不改变启用型号或运行配置。[\s\S]*仅供查阅，不能在此启用。[\s\S]*仅影响列表，并由本浏览器记住。'/,
  'ZH tip must fold the 仅浏览, read-only, historical, and list-preference caveats',
);

assert.match(pkg, /admin-provider-reference-tab-batch33-contract\.mjs/, 'check:admin-ui must hook the batch 33 contract');

console.log('admin-provider-reference-tab-batch33-contract: pass');
