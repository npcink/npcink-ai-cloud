#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const read = (rel) => readFileSync(resolve(root, rel), 'utf8');

const zh = read('../docs/admin-ui-spec.md');
const en = read('../docs/cloud-admin-ui-standard-v1.md');
const page = read('src/app/admin/ai-resources/page.tsx');
const account = read('src/app/admin/accounts/[accountId]/page.tsx');
const settings = read('src/app/admin/service-settings/page.tsx');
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

assert.match(zh, /操作者授权第三十四批：[\s\S]*§2\.35/, 'ZH status must record batch 34 against §2.35');
assert.match(zh, /操作者授权第三十五批：[\s\S]*§2\.35/, 'ZH status must record batch 35 against the same §2.35');
assert(
  zh.indexOf('## 2.34 供应商编辑器参考资料页收紧（2026-12-01 操作者授权）')
    < zh.indexOf('## 2.35 模型管理、加量包与支付宝回调说明收紧（2026-12-02 操作者授权）'),
  'ZH §2.35 must follow §2.34 without renumbering earlier sections',
);
assert.match(
  zh,
  /^## 2\.35 模型管理、加量包与支付宝回调说明收紧（2026-12-02 操作者授权）/m,
  'ZH §2.35 must describe the leftover catalog, top-up, and Alipay tightening',
);
assert.match(
  zh.slice(zh.indexOf('## 2.35'), zh.indexOf('## 3.')),
  /模型管理[\s\S]*单一 ⓘ[\s\S]*获取账户模型[\s\S]*justify-between[\s\S]*加量包[\s\S]*仅当前周期[\s\S]*支付宝支付回调地址[\s\S]*同一 ⓘ 还须收入字段旁口径/,
  'ZH §2.35 must require the models tip and packed header, top-up tip, and Alipay section tip',
);

assert.match(
  en,
  /^### 2\.34 Leftover Catalog, Top-up, and Alipay Callback Copy \(operator-authorized 2026-12-02\)$/m,
  'EN §2.34 must describe the leftover catalog, top-up, and Alipay tightening',
);
assert(
  en.indexOf('### 2.33 Provider Editor Reference-Catalog Tab (operator-authorized 2026-12-01)')
    < en.indexOf('### 2.34 Leftover Catalog, Top-up, and Alipay Callback Copy (operator-authorized 2026-12-02)'),
  'EN §2.34 must follow §2.33 without renumbering earlier sections',
);
assert.match(
  en.slice(
    en.indexOf('### 2.34 Leftover Catalog, Top-up, and Alipay Callback Copy'),
    en.indexOf('## 3.'),
  ),
  /Model management[\s\S]*title-adjacent ⓘ[\s\S]*Get account models[\s\S]*justify-between[\s\S]*Top-up packs[\s\S]*Current period only[\s\S]*Alipay callback URLs[\s\S]*field-level/,
  'EN §2.34 must require the models tip and packed header, top-up tip, and Alipay section tip',
);

const modelsHeaderStart = page.indexOf('data-ui="model-management-header"');
assert(modelsHeaderStart >= 0, 'the models tab must expose a packed header');
const toolbarStart = page.indexOf('data-ui="model-visibility-toolbar"', modelsHeaderStart);
assert(toolbarStart > modelsHeaderStart, 'the models-tab packed header must precede the visibility toolbar');
const modelsHeader = page.slice(modelsHeaderStart, toolbarStart);
assert.match(
  modelsHeader,
  /flex shrink-0 flex-wrap items-center gap-x-3[\s\S]*account_model_counts[\s\S]*data-ui="model-sync-primary"[\s\S]*action_fetch_upstream_models/,
  'the models tab must pack enabled/catalog counts with Get account models on one compact row',
);
assert.doesNotMatch(
  modelsHeader,
  /justify-between/,
  'the models-tab header must not stretch counts and Get account models with justify-between',
);
assert.match(
  page,
  /data-ui="model-management-tab-help"[\s\S]*<AdminHelpTip label=\{aiText\('models_tab_help_label'[\s\S]*admin\.model_capabilities\.scope/,
  'the Model management tab must have one title-adjacent help tip that folds the capability-scope caveat',
);
assert.doesNotMatch(
  page,
  /<p className="shrink-0 text-\[11px\] text-slate-500[\s\S]*admin\.model_capabilities\.scope/,
  'the capability-scope caveat must not remain a visible body paragraph on the models tab',
);
assert.match(
  page,
  /data-ui="model-visibility-toolbar"[\s\S]*action_enable_filtered_models[\s\S]*action_disable_filtered_models[\s\S]*data-ui="model-visibility-directory"/,
  'the models tab must keep the filter, enable/disable matching actions, and the model table',
);
assert.match(
  page,
  /action_save_supplier[\s\S]*save_supplier_short[\s\S]*action_cancel/,
  'the models tab must keep the save-connection footer notice and Cancel / Save supplier actions',
);
assert.match(
  page,
  /headerAccessory=\{<AdminHelpTip label=\{aiText\('save_help'/,
  'the shared dialog must keep the existing save help tip on the title',
);
assert.match(
  page,
  /data-ui="model-reference-tab-help"[\s\S]*reference_tab_help_label/,
  'the accepted Reference information tab tip must stay',
);
assert.match(
  i18n,
  /'admin\.ai_resources\.models_tab_help_label': 'About model management'/,
  'EN models tab tip must have a label',
);
assert.match(
  i18n,
  /'admin\.ai_resources\.models_tab_help_label': '关于模型管理'/,
  'ZH models tab tip must have a label',
);

assert.match(
  account,
  /data-ui="account-topup-help"[\s\S]*<AdminHelpTip label=\{t\('admin\.account_detail\.topup_packs_help_label'[\s\S]*topup_packs_desc/,
  'the top-up dialog must fold the scope sentence into a title-adjacent tip',
);
assert.doesNotMatch(
  account,
  /<p className="text-sm text-slate-600[\s\S]*topup_packs_desc/,
  'the top-up dialog must not keep the scope sentence as body copy',
);
assert.match(
  account,
  /title=\{t\('admin\.account_detail\.topup_packs_label'[\s\S]*footerNotice=""/,
  'the top-up dialog must clear the footer Current period only repeat',
);
assert.match(
  account,
  /data-ui="account-topup-options"[\s\S]*admin\.current_period_only[\s\S]*confirm_topup_action/,
  'the top-up dialog must keep pack-row Current period only meta and the Apply top-up action',
);
assert.match(
  i18n,
  /'admin\.account_detail\.topup_packs_help_label': 'About top-up packs'/,
  'EN top-up tip must have a label',
);
assert.match(
  i18n,
  /'admin\.account_detail\.topup_packs_help_label': '关于加量包'/,
  'ZH top-up tip must have a label',
);

assert.match(
  settings,
  /data-ui="alipay-callback-help"[\s\S]*<AdminHelpTip label=\{t\('admin\.service_settings\.alipay_callback_help_label'[\s\S]*alipay_callback_console_guidance[\s\S]*alipay_callback_base_ready[\s\S]*alipay_notify_url_hint[\s\S]*alipay_return_url_hint[\s\S]*<\/AdminHelpTip>/,
  'the Alipay section tip must hold the technical guidance and both field-level caveats',
);
assert.match(
  settings,
  /alipay_callback_base_missing[^\n]*\n\s*<\/p>\s*\{!savedPortalPublicBaseUrl \? \(\s*<p[^>]*>\s*\{t\('admin\.service_settings\.alipay_callback_base_required'/,
  'the missing callback base prerequisite must be visible next to the live base status',
);
assert.doesNotMatch(
  settings,
  /<p className="text-xs leading-5 text-slate-600[\s\S]*alipay_callback_console_guidance/,
  'the Alipay console-guidance paragraph must not remain stacked under the section title',
);
assert.match(
  settings,
  /alipay_callback_urls_title[\s\S]*alipay-callback-help[\s\S]*alipay_callback_base_label[\s\S]*alipay_callback_base_missing[\s\S]*md:grid-cols-2[\s\S]*alipay_notify_url_label[\s\S]*alipay_return_url_label/,
  'the Alipay section must keep the live base URL, both field labels, and both URL fields',
);
assert.doesNotMatch(
  settings,
  /alipay_notify_url_label[\s\S]*text-xs font-normal text-slate-500[\s\S]*alipay_notify_url_hint/,
  'the notify field caveat must not remain visible beside the field label',
);
assert.doesNotMatch(
  settings,
  /alipay_return_url_label[\s\S]*text-xs font-normal text-slate-500[\s\S]*alipay_return_url_hint/,
  'the return field caveat must not remain visible beside the field label',
);
assert.match(
  settings,
  /data-ui="service-settings-high-risk"[\s\S]*payment_high_risk_title[\s\S]*payment_high_risk_desc/,
  'the high-risk payment banner must stay visible',
);
assert.match(
  i18n,
  /'admin\.service_settings\.alipay_callback_help_label': 'About Alipay callback URLs'/,
  'EN Alipay tip must have a label',
);
assert.match(
  i18n,
  /'admin\.service_settings\.alipay_callback_help_label': '关于支付宝支付回调地址'/,
  'ZH Alipay tip must have a label',
);

assert.match(pkg, /admin-leftover-catalog-topup-alipay-batch34-contract\.mjs/, 'check:admin-ui must hook the batch 34 contract');

console.log('admin leftover catalog / top-up / Alipay batch 34 contract: ok');
