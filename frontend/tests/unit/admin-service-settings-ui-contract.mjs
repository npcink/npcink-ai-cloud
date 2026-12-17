import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import { fromFrontendRoot } from './_paths.mjs';

const pagePath = fromFrontendRoot('src/app/admin/service-settings/page.tsx');
const source = readFileSync(pagePath, 'utf8');
const modelPath = fromFrontendRoot('src/features/admin/service-settings/service-settings-model.ts');
const modelSource = readFileSync(modelPath, 'utf8');
const i18nSource = readFileSync(fromFrontendRoot('src/lib/i18n.ts'), 'utf8');

assert.match(
  source,
  /type ServiceSettingsTab = 'portal' \| 'registration' \| 'qq' \| 'email' \| 'payment' \| 'accounting' \| 'provider-budget' \| 'site-relink' \| 'system';/,
  'service settings page must expose one independent configuration group per tab'
);

assert.match(
  source,
  /label: t\('admin\.service_settings\.tab_portal', \{\}, '门户地址'\)[\s\S]*label: t\('admin\.service_settings\.tab_qq', \{\}, 'QQ 登录'\)[\s\S]*label: t\('admin\.service_settings\.tab_email', \{\}, '邮件配置'\)[\s\S]*label: t\('admin\.service_settings\.tab_payment', \{\}, '支付配置'\)[\s\S]*label: t\('admin\.service_settings\.tab_accounting', \{\}, '成本核算'\)[\s\S]*label: t\('admin\.service_settings\.tab_provider_budget', \{\}, 'AI 估算预算'\)[\s\S]*label: t\('admin\.service_settings\.tab_site_relink', \{\}, '站点重连'\)[\s\S]*label: t\('admin\.service_settings\.tab_system', \{\}, 'System settings'\)/,
  'service settings group navigation must use task-specific Chinese operator labels'
);

assert.match(
  source,
  /\/api\/admin\/service-settings\/site-relink-policy[\s\S]*cooldown_days: Number\(siteRelinkPolicyForm\.cooldown_days\)/,
  'site relink settings must save the bounded cooldown through the Cloud admin API'
);

assert.match(
  source,
  /\/api\/admin\/service-settings\/accounting-fx[\s\S]*usd_cny_rate: Number\(accountingFxForm\.usd_cny_rate\)[\s\S]*effective_at:/,
  'accounting settings must save the versioned USD/CNY rate through the Cloud admin API'
);

assert.match(
  source,
  /\/api\/admin\/service-settings\/platform-preferences[\s\S]*\{ timezone: platformPreferencesForm\.timezone \}/,
  'service settings must save the global platform timezone through the Cloud admin API'
);

assert.match(
  source,
  /activeTab === 'system'[\s\S]*AdminConfigurationTable[\s\S]*platform-timezone[\s\S]*platform_timezone_note/,
  'service settings must expose one compact platform preferences table'
);

for (const chineseSystemCopy of [
  "'admin.service_settings.tab_system': '系统设置'",
  "'admin.service_settings.system_title': '平台设置'",
  "'admin.service_settings.save_platform_preferences': '保存系统设置'",
  "'admin.service_settings.platform_timezone_configured': '已设置'",
]) {
  assert.ok(i18nSource.includes(chineseSystemCopy), `Chinese system-settings copy is registered: ${chineseSystemCopy}`);
}

assert.match(
  source,
  /accounting_fx_fallback[\s\S]*accounting_fx_snapshot_note/,
  'accounting settings must distinguish the fallback rate and explain event snapshots'
);

assert.match(
  source,
  /data-ui="site-relink-policy-help"[\s\S]*site_relink_days_hint[\s\S]*min=\{90\}[\s\S]*max=\{365\}/,
  'site relink settings must bound the default cooldown and explain prospective-only behavior in the section tip'
);

assert.match(
  source,
  /activeTab === 'portal'[\s\S]*id="service-settings-portal"[\s\S]*activeTab === 'qq'[\s\S]*id="service-settings-qq"/,
  'Portal URL and QQ login must not render as two simultaneous forms in one group'
);

assert.match(
  source,
  /savedForms, setSavedForms] = useState<SavedServiceSettingsForms[\s\S]*activeGroupDirty = \(\(\) =>[\s\S]*restoreActiveGroup/,
  'configuration groups must compare against saved state and support explicit discard'
);

assert.match(
  source,
  /pendingTab[\s\S]*requestTabChange[\s\S]*<ConfirmModal[\s\S]*discard_and_switch/,
  'switching groups with unsaved changes must require confirmation'
);

assert.match(
  source,
  /pendingNavigationHref[\s\S]*useAdminNavigationGuard\([\s\S]*activeGroupDirty, setPendingNavigationHref[\s\S]*unsaved_leave_title[\s\S]*discard_and_leave/,
  'unsaved configuration must use an application confirmation for internal navigation and browser protection for unload'
);
assert.doesNotMatch(source, /window\.confirm/, 'service settings must not use a browser-native confirmation dialog');

assert.match(
  source,
  /activeValidationDetails = \(\(\) =>[\s\S]*validation_public_url[\s\S]*validation_qq_app_id[\s\S]*validation_email_host[\s\S]*validation_payment_app_id/,
  'each configuration group must expose contextual client validation'
);

assert.match(
  source,
  /useToast\(\)[\s\S]*operation_completed_title/,
  'transient configuration success must use the global Toast surface'
);

assert.doesNotMatch(
  source,
  /\{notice \? \([\s\S]*role="status"/,
  'success feedback must not insert a notice card into the configuration workspace'
);

assert.match(
  source,
  /settingsRequestActiveRef = useRef[\s\S]*settingsRequestSequenceRef = useRef/,
  'initial service settings loading must deduplicate React development requests'
);

assert.match(
  source,
  /createApiClient[\s\S]*serviceSettingsClient\.request<ServiceSettingsData>/,
  'service settings page must parse backend responses through the shared strict client'
);

assert.match(
  source,
  /function serviceSettingsRequestErrorMessage[\s\S]*error instanceof ApiError/,
  'service settings page must preserve structured backend error handling'
);

assert.doesNotMatch(
  source,
  /const payload = await response\.json\(\);/,
  'service settings requests must not blindly parse non-JSON 500 responses as JSON'
);

assert.match(
  source,
  /请确认数据库迁移已执行/,
  'service settings page must explain likely migration failure in Chinese'
);

assert.match(
  source,
  /service_settings\.email_tls_mode_invalid/,
  'service settings page must translate the SMTP TLS mode validation error'
);

assert.match(
  source,
  /service_settings\.email_delivery_failed/,
  'service settings page must translate SMTP delivery failures'
);

assert.match(
  source,
  /已有 SMTP 密码密文无法用当前运行时密钥读取/,
  'service settings page must explain unreadable saved SMTP password ciphertext without blaming database migration'
);

assert.match(
  source,
  /SMTP 服务器拒绝认证/,
  'service settings page must explain SMTP authentication failures in Chinese'
);

assert.match(
  modelSource,
  /smtp_username_same_as_from_email: boolean;/,
  'service settings projection must track whether SMTP username follows from_email'
);

assert.match(
  source,
  /const \[emailConfigExpanded, setEmailConfigExpanded\] = useState\(false\);/,
  'low-frequency SMTP fields must be hidden behind an explicit expanded state'
);

assert.match(
  modelSource,
  /emailConfigExpanded: email\.status === 'missing_config' \|\| email\.status === 'error'/,
  'service settings projection should auto-expand SMTP config only when missing or errored'
);

assert.match(
  source,
  /const projection = projectServiceSettingsForms\(nextData\);[\s\S]*setData\(projection\.data\);[\s\S]*setSavedForms\(nextSavedForms\);/,
  'the route must delegate response hydration to the service settings feature model'
);

assert.match(
  source,
  /const \[emailPreviewOpen, setEmailPreviewOpen\] = useState\(false\);/,
  'email template preview must live behind an explicit drawer state'
);

assert.match(
  source,
  /AdminWorkbenchDialog[\s\S]*open=\{emailPreviewOpen\}[\s\S]*titleId="email-preview-drawer-title"[\s\S]*density="compact"/,
  'email template preview must reuse the compact shared workbench instead of route-local dialog code'
);

assert.match(
  source,
  /function addProviderBudgetRow\(\)[\s\S]*setProviderBudgetAddOpen\(true\)/,
  'adding a supplier must open a dialog instead of inserting an incomplete row into the page draft'
);

assert.match(
  source,
  /AdminWorkbenchDialog[\s\S]*open=\{providerBudgetAddOpen && !budgetDraftStale && !providerBudgetRuntimeUnavailable\}[\s\S]*titleId="provider-budget-add-dialog-title"[\s\S]*onSubmit=\{submitProviderBudgetAdd\}/,
  'supplier budget creation must use the shared dialog and submit only after the modal form is complete'
);

assert.match(
  source,
  /function submitProviderBudgetAdd\(_formData: FormData\)[\s\S]*setProviderBudgetAddError[\s\S]*providerBudgetForm\.providers\.some[\s\S]*setProviderBudgetForm[\s\S]*closeProviderBudgetAdd/,
  'supplier budget dialog validation must stay local and append only a valid row'
);

const budgetSave = source.slice(source.indexOf('  function saveProviderBudget()'), source.indexOf('  function submitQq('));
assert.match(budgetSave, /expected_revision:[\s\S]*daily_cny:[\s\S]*monthly_cny:/,
  'budget writes must carry a revision and both explicit CNY limits');
assert.doesNotMatch(budgetSave, /daily_usd|monthly_usd|conservative_unpriced_cost_usd|require_provider_configuration|enabled:/,
  'the budget editor must not save legacy fallback values or disable protection');

for (const providerBudgetDialogCopy of [
  "'admin.service_settings.provider_budget_add_title': '添加服务商预算'",
  "'admin.service_settings.provider_budget_add_footer': '这里只会加入当前页面草稿；要真正应用，请再点击页面上的“保存估算预算”。'",
  "'admin.service_settings.provider_budget_add_provider_required': '请先选择服务商，再添加预算。'",
]) {
  assert.ok(i18nSource.includes(providerBudgetDialogCopy), `provider-budget add dialog copy is registered: ${providerBudgetDialogCopy}`);
}

assert.match(
  source,
  /onClick=\{openEmailPreviewDrawer\}/,
  'email settings page must expose a dedicated action to open the preview drawer'
);

assert.match(
  source,
  /同发件邮箱/,
  'service settings page must expose a same-as-from-email SMTP username shortcut'
);

assert.match(
  source,
  /smtp_username: emailForm\.smtp_username_same_as_from_email\s*\?\s*emailForm\.from_email\s*:\s*emailForm\.smtp_username/,
  'service settings save payload must use from_email as SMTP username when the shortcut is enabled'
);

assert.match(
  source,
  /disabled=\{loading \|\| emailForm\.smtp_username_same_as_from_email\}/,
  'SMTP username input must be disabled while following from_email'
);

assert.match(
  source,
  /errorCode\.startsWith\('service_settings\.'\)/,
  'structured service settings errors must not show the database migration hint'
);

assert.match(
  source,
  /SMTP 加密方式不能同时启用 SSL 和 STARTTLS/,
  'service settings page must explain mutually exclusive SMTP TLS modes in Chinese'
);

assert.match(
  source,
  /function buildAlipayNotifyUrl\(publicBaseUrl: string\)[\s\S]*\/open\/payments\/alipay\/notify/,
  'Alipay notify URL must be generated from the public base URL'
);

assert.match(
  source,
  /function buildAlipayReturnUrl\(publicBaseUrl: string\)[\s\S]*\/open\/payments\/alipay\/return/,
  'Alipay return URL must be generated from the public base URL'
);

assert.match(
  source,
  /function inferBrowserPublicBaseUrl\(\): string[\s\S]*window\.location\.origin[\s\S]*parsed\.protocol !== 'http:' && parsed\.protocol !== 'https:'[\s\S]*parsed\.hostname === 'localhost'[\s\S]*parsed\.hostname\.startsWith\('127\.'\)[\s\S]*return `\$\{parsed\.protocol\}\/\/\$\{parsed\.host\}`;/,
  'Alipay setup should be able to infer the current public base URL from the admin page origin'
);

assert.match(
  source,
  /const \[browserPublicBaseUrl, setBrowserPublicBaseUrl\] = useState\(''\);[\s\S]*setBrowserPublicBaseUrl\(inferBrowserPublicBaseUrl\(\)\);/,
  'service settings page must store the inferred current public base URL'
);

assert.match(
  source,
  /const defaultAlipayNotifyUrl = useMemo\(\(\) => \{[\s\S]*buildAlipayNotifyUrl\(savedPortalPublicBaseUrl\)[\s\S]*const defaultAlipayReturnUrl = useMemo\(\(\) => \{[\s\S]*buildAlipayReturnUrl\(savedPortalPublicBaseUrl\)/,
  'Alipay callback URLs must use the explicitly saved public base URL'
);

assert.doesNotMatch(
  source,
  /\/api\/admin\/service-settings\/portal-public[\s\S]*enabled: true,[\s\S]*public_base_url: browserPublicBaseUrl,[\s\S]*\/api\/admin\/service-settings\/alipay-payment/,
  'saving Alipay settings must not autosave the portal base URL from the current browser origin'
);

assert.match(
  source,
  /alipay_callback_base_required[\s\S]*不会使用当前浏览器地址/,
  'Alipay settings must explain that an explicitly saved public base URL is required'
);
assert.match(
  source,
  /alipay_callback_base_label/,
  'Alipay settings must still show the live callback base URL label'
);

assert.match(
  source,
  /alipay_callback_console_guidance[\s\S]*md:grid-cols-2[\s\S]*alipay_notify_url_label[\s\S]*alipay_return_url_label/,
  'Alipay callback URLs must be shown side by side with clear console guidance'
);

assert.match(
  source,
  /alipay_notify_url_hint[\s\S]*唯一的支付确认依据[\s\S]*alipay_return_url_hint[\s\S]*不代表支付成功/,
  'Alipay settings must distinguish the authoritative notify callback from the browser return callback'
);

assert.doesNotMatch(
  source,
  /value=\{alipayForm\.gateway_url\}/,
  'the fixed Alipay gateway must not be exposed as an editable operator setting'
);

assert.match(
  source,
  /Could not deserialize key data\|ASN\\\.1[\s\S]*error_alipay_key_format/,
  'Alipay key parser failures must be translated into an operator-friendly key-format message'
);

assert.match(
  source,
  /\/api\/admin\/service-settings\/alipay-payment/,
  'service settings page must save Alipay payment settings through the admin service-settings API'
);

assert.match(
  source,
  /\/api\/admin\/service-settings\/alipay-payment\/test/,
  'service settings page must expose an Alipay configuration check action'
);

assert.match(
  source,
  /alipayPrivateKey:[\s\S]*secrets\.private_key\?\.configured[\s\S]*alipayPublicKey:[\s\S]*secrets\.public_key\?\.configured/,
  'Alipay key state must be displayed as configured or missing instead of echoing key values'
);

assert.doesNotMatch(
  source,
  /value=\{stringValue\(alipay\.secrets|value=\{data\?\.settings\.alipay_payment\.secrets/,
  'Alipay secret values must never be echoed into the form'
);

assert.match(
  source,
  /function buildQqRedirectUri\(publicBaseUrl: string\)/,
  'QQ redirect URI must be generated from the public base URL instead of hand-entered'
);

assert.match(
  source,
  /return `\$\{parsed\.protocol\}\/\/\$\{parsed\.host\}\/open\/auth\/qq\/callback`;/,
  'QQ redirect URI generation must use the normalized /open/auth/qq/callback path'
);

assert.match(
  source,
  /const qqRedirectUri = useMemo/,
  'service settings page must derive the QQ redirect URI as a computed value'
);

assert.match(
  source,
  /redirect_uri: qqRedirectUri,[\s\S]*scope: 'get_user_info',[\s\S]*timeout_seconds: 10,/,
  'QQ save payload must use generated callback, fixed scope, and default timeout'
);

assert.doesNotMatch(
  source,
  /value=\{qqForm\.scope\}/,
  'QQ OAuth scope must not be exposed as a routine editable field'
);

assert.doesNotMatch(
  source,
  /value=\{qqForm\.timeout_seconds\}/,
  'QQ OAuth timeout must not be exposed as a routine editable field'
);

assert.match(
  source,
  /role="switch"[\s\S]*aria-label=\{t\('admin\.service_settings\.qq_toggle_label', \{\}, '启用 QQ 快捷登录'\)\}/,
  'QQ enable control must render as a switch'
);

assert.match(
  source,
  /QQ 回调地址已复制/,
  'service settings page must provide a copy action for the generated QQ callback URL'
);

assert.match(
  source,
  /门户基础地址[\s\S]*保存基础地址[\s\S]*QQ 快捷登录[\s\S]*保存 QQ 配置/,
  'portal base URL and QQ login sections must use distinct save labels'
);

assert.match(
  source,
  /回调地址由门户基础地址自动生成/,
  'QQ login section must explain that callback URLs are derived from the portal base URL'
);

assert.match(
  source,
  /smtp_use_ssl: event\.target\.checked, smtp_use_starttls: event\.target\.checked \? false : current\.smtp_use_starttls/,
  'enabling SSL must turn off STARTTLS in the service settings form'
);

assert.match(
  source,
  /smtp_use_starttls: event\.target\.checked, smtp_use_ssl: event\.target\.checked \? false : current\.smtp_use_ssl/,
  'enabling STARTTLS must turn off SSL in the service settings form'
);

console.log('admin_service_settings_ui_contract: ok');
