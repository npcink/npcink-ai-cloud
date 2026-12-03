#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const read = (rel) => readFileSync(resolve(root, rel), 'utf8');

const zh = read('../docs/admin-ui-spec.md');
const en = read('../docs/cloud-admin-ui-standard-v1.md');
const settings = read('src/app/admin/service-settings/page.tsx');
const site = read('src/app/admin/sites/[siteId]/page.tsx');
const packs = read('src/app/admin/credit-packs/page.tsx');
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

assert.match(zh, /操作者授权第三十六批：[\s\S]*§2\.36/, 'ZH status must record batch 36 against §2.36');
assert(
  zh.indexOf('## 2.35 模型管理、加量包与支付宝回调说明收紧（2026-12-02 操作者授权）')
    < zh.indexOf('## 2.36 注册准入、站点重连、估算预算、站点解锁与积分包编辑说明收紧（2026-12-02 操作者授权）'),
  'ZH §2.36 must follow §2.35 without renumbering earlier sections',
);
assert.match(
  zh,
  /^## 2\.36 注册准入、站点重连、估算预算、站点解锁与积分包编辑说明收紧（2026-12-02 操作者授权）/m,
  'ZH §2.36 must describe the leftover registration, relink, budget, site-unlock, and pack-editor tightening',
);
assert.match(
  zh.slice(zh.indexOf('## 2.36'), zh.indexOf('## 3.')),
  /注册准入[\s\S]*单一 ⓘ[\s\S]*站点重连[\s\S]*跨账号站点重连[\s\S]*AI 估算预算[\s\S]*当前预算占用[\s\S]*站点详情跨账号重连冷却[\s\S]*积分包编辑对话框/,
  'ZH §2.36 must require one tip on each of the five leftover surfaces',
);

assert.match(
  en,
  /^### 2\.35 Leftover Registration, Relink, Budget, Site Unlock, and Pack-Editor Copy \(operator-authorized 2026-12-02\)$/m,
  'EN §2.35 must describe the leftover registration, relink, budget, site-unlock, and pack-editor tightening',
);
assert(
  en.indexOf('### 2.34 Leftover Catalog, Top-up, and Alipay Callback Copy (operator-authorized 2026-12-02)')
    < en.indexOf('### 2.35 Leftover Registration, Relink, Budget, Site Unlock, and Pack-Editor Copy (operator-authorized 2026-12-02)'),
  'EN §2.35 must follow §2.34 without renumbering earlier sections',
);
assert.match(
  en.slice(
    en.indexOf('### 2.35 Leftover Registration, Relink, Budget, Site Unlock, and Pack-Editor Copy'),
    en.indexOf('## 3.'),
  ),
  /Registration access[\s\S]*Site relink[\s\S]*AI call estimated budget[\s\S]*Current budget occupancy[\s\S]*Site-detail cross-account relink cooldown[\s\S]*Credit-pack edit dialog/,
  'EN §2.35 must require one tip on each of the five leftover surfaces',
);

assert.match(
  settings,
  /data-ui="registration-access-help"[\s\S]*<AdminHelpTip label=\{t\('admin\.service_settings\.registration_help_label'[\s\S]*registration_scope[\s\S]*registration_allowlist_note[\s\S]*registration_qq_note[\s\S]*<\/AdminHelpTip>/,
  'the Registration access section must fold the title 口径 and the two allowlist paragraphs into one title-adjacent tip',
);
assert.doesNotMatch(
  settings,
  /<p className="text-sm text-slate-600 dark:text-slate-300">\s*\{t\('admin\.service_settings\.registration_scope'/,
  'the registration title 口径 must not remain a visible body paragraph',
);
assert.doesNotMatch(
  settings,
  /id="registration-allowlist-note"/,
  'the allowlist and QQ boundary notes must not remain stacked under the allowlist field',
);
assert.match(
  settings,
  /registration_public[\s\S]*registration_allowlist[\s\S]*registration_save/,
  'registration access must keep the toggle, allowlist field, and save action',
);

assert.match(
  settings,
  /data-ui="site-relink-policy-help"[\s\S]*<AdminHelpTip label=\{t\('admin\.service_settings\.site_relink_help_label'[\s\S]*site_relink_desc[\s\S]*site_relink_enabled_hint[\s\S]*site_relink_days_hint[\s\S]*<\/AdminHelpTip>/,
  'the Site relink section must fold the title, toggle, and days 口径 into one title-adjacent tip',
);
assert.doesNotMatch(
  settings,
  /<p className="truncate text-xs text-slate-500 dark:text-slate-400">\s*\{t\(\s*'admin\.service_settings\.site_relink_desc'/,
  'the relink title-row 口径 must not remain a visible description',
);
assert.doesNotMatch(
  settings,
  /site_relink_enabled_label[\s\S]*<p className="mt-1 text-sm text-slate-500[\s\S]*site_relink_enabled_hint/,
  'the relink toggle 口径 must not remain visible under the toggle label',
);
assert.doesNotMatch(
  settings,
  /site_relink_days_label[\s\S]*mt-2 block text-xs font-normal text-slate-500[\s\S]*site_relink_days_hint/,
  'the relink days hint must not remain visible under the days field',
);
assert.match(
  settings,
  /site_relink_enabled_label[\s\S]*site_relink_days_label[\s\S]*save_site_relink/,
  'site relink must keep the toggle, days field, and save action',
);

assert.match(
  settings,
  /data-ui="provider-budget-title-hint"[\s\S]*<AdminHelpTip label=\{t\('admin\.service_settings\.provider_budget_help_label'[\s\S]*provider_budget_provider_list_desc[\s\S]*provider_budget_warning_ratio_detail[\s\S]*<\/AdminHelpTip>/,
  'the AI budget section must fold the supplier-limit and warn-at guidance into one section tip',
);
assert.match(
  settings,
  /<p data-ui="provider-budget-estimate-boundary"[^>]*>\s*\{t\('admin\.service_settings\.provider_budget_desc'/,
  'the actual-charge boundary must stay visible independently of help',
);
assert(settings.match(/'admin\.service_settings\.provider_budget_desc'/g)?.length === 1, 'do not duplicate the actual-charge boundary in help');
assert.doesNotMatch(
  settings,
  /provider_budget_provider_list_title[\s\S]*provider_budget_provider_count[\s\S]*<p className="text-xs text-slate-500[\s\S]*provider_budget_provider_list_desc/,
  'the supplier-limit 口径 must not remain stacked under the subsection title',
);
assert.doesNotMatch(
  settings,
  /provider_budget_warning_ratio_label[\s\S]*detail=\{t\('admin\.service_settings\.provider_budget_warning_ratio_detail'/,
  'the warn-at Action / note must not remain in the configuration table',
);
assert.match(
  settings,
  /data-ui="provider-budget-runtime-hint"[\s\S]*<AdminHelpTip label=\{\[\s*t\('admin\.service_settings\.provider_budget_runtime_desc'/,
  'the existing Current budget occupancy tip must stay',
);
assert.match(
  settings,
  /provider_budget_help_before[\s\S]*provider_budget_help_after[\s\S]*provider_budget_help_unknown/,
  'the budget calculation disclosure must stay',
);
assert.match(
  settings,
  /provider_budget_add_provider[\s\S]*provider_budget_save|submitProviderBudget[\s\S]*provider_budget_add_provider/,
  'budget must keep Add supplier and the save action',
);

assert.match(
  site,
  /data-ui="site-relink-cooldown-help"[\s\S]*<AdminHelpTip label=\{t\('admin\.site_detail\.relink_policy_help_label'[\s\S]*relink_policy_released_desc[\s\S]*relink_policy_bound_desc[\s\S]*relink_unlock_hint[\s\S]*<\/AdminHelpTip>/,
  'site detail must fold the section body 口径 and unlock-field hint into one tip beside Cross-account relink cooldown',
);
assert.doesNotMatch(
  site,
  /<p className="mt-1 max-w-2xl text-sm text-gray-600[\s\S]*relink_policy_released_desc/,
  'the site-detail released/bound 口径 must not remain a visible section body paragraph',
);
assert.doesNotMatch(
  site,
  /relink_unlock_at[\s\S]*text-xs font-normal text-gray-500[\s\S]*relink_unlock_hint/,
  'the unlock-time hint must not remain visible under the date field',
);
assert.match(
  site,
  /relink_unlock_at[\s\S]*datetime-local[\s\S]*relink_reset_default[\s\S]*relink_clear_now[\s\S]*relink_save_date/,
  'site detail must keep the unlock field and Restore default / Allow now / Save unlock time actions',
);

assert.match(
  packs,
  /data-ui="credit-pack-edit-help"[\s\S]*<AdminHelpTip label=\{t\('admin\.credit_packs_edit_help_label'[\s\S]*credit_packs_edit_boundary[\s\S]*credit_packs_credits_note[\s\S]*credit_packs_visibility_note[\s\S]*credit_packs_recommended_note[\s\S]*<\/AdminHelpTip>/,
  'the pack editor must fold the footer boundary and longer field 口径 into one title-adjacent tip',
);
assert.match(
  packs,
  /title=\{draft \? t\('admin\.credit_packs_edit_title'[\s\S]*footerNotice=""/,
  'the pack editor must clear the footer boundary notice',
);
assert.doesNotMatch(
  packs,
  /detail=\{t\('admin\.credit_packs_credits_note'/,
  'the future-grant note must not remain in the field column',
);
assert.doesNotMatch(
  packs,
  /detail=\{t\('admin\.credit_packs_visibility_note'/,
  'the visibility note must not remain in the field column',
);
assert.doesNotMatch(
  packs,
  /detail=\{t\('admin\.credit_packs_recommended_note'/,
  'the recommended-pack caveats must not remain in the field column',
);
assert.match(
  packs,
  /data-ui="credit-pack-id"[\s\S]*credit_packs_pack_id_label/,
  'the pack editor must keep the labeled pack id',
);
assert.match(
  packs,
  /credit_packs_currency_fixed_cny/,
  'the pack editor may keep the short RMB unit note in the field column',
);
assert.match(
  packs,
  /common\.cancel[\s\S]*credit_packs_save_pack_action/,
  'the pack editor must keep Cancel and Save actions',
);

assert.match(i18n, /'admin\.service_settings\.registration_help_label': 'About registration access'/, 'EN registration tip must have a label');
assert.match(i18n, /'admin\.service_settings\.registration_help_label': '关于注册准入'/, 'ZH registration tip must have a label');
assert.match(i18n, /'admin\.service_settings\.site_relink_help_label': 'About cross-account site relink'/, 'EN relink tip must have a label');
assert.match(i18n, /'admin\.service_settings\.site_relink_help_label': '关于跨账号站点重连'/, 'ZH relink tip must have a label');
assert.match(i18n, /'admin\.service_settings\.provider_budget_help_label': 'About AI call estimated budget'/, 'EN budget tip must have a label');
assert.match(i18n, /'admin\.service_settings\.provider_budget_help_label': '关于 AI 调用估算预算'/, 'ZH budget tip must have a label');
assert.match(i18n, /'admin\.site_detail\.relink_policy_help_label': 'About cross-account relink cooldown'/, 'EN site-cooldown tip must have a label');
assert.match(i18n, /'admin\.site_detail\.relink_policy_help_label': '关于跨账号重连冷却'/, 'ZH site-cooldown tip must have a label');
assert.match(i18n, /'admin\.credit_packs_edit_help_label': 'About editing this pack'/, 'EN pack-editor tip must have a label');
assert.match(i18n, /'admin\.credit_packs_edit_help_label': '关于编辑此积分包'/, 'ZH pack-editor tip must have a label');

assert.match(pkg, /admin-leftover-registration-relink-budget-pack-batch36-contract\.mjs/, 'check:admin-ui must hook the batch 36 contract');

console.log('admin leftover registration / relink / budget / pack batch 36 contract: ok');
