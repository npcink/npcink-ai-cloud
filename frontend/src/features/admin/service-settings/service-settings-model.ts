export type SettingStatus = 'ready' | 'disabled' | 'missing_config' | 'error' | string;

export type ServiceSetting = {
  setting_id: string;
  setting_kind?: string;
  enabled: boolean;
  configured: boolean;
  status: SettingStatus;
  config: Record<string, unknown>;
  secrets: Record<string, { configured: boolean; display: string }>;
  last_tested_at: string;
  last_error_code: string;
  last_error_message: string;
};

export type ServiceSettingsData = {
  settings: {
    portal_public: ServiceSetting;
    portal_registration?: ServiceSetting;
    qq_login: ServiceSetting;
    portal_email: ServiceSetting;
    alipay_payment: ServiceSetting;
    accounting_fx?: ServiceSetting;
    site_relink_policy: ServiceSetting;
    platform_preferences: ServiceSetting;
    media_recognition_policy: ServiceSetting;
    provider_budget: ProviderBudgetSetting;
  };
};

type LegacyBudgetProvider = {
  provider_id: string;
  account_class: 'paid' | 'test';
  unit?: 'USD';
  daily_usd: number;
  monthly_usd: number;
};

type NativeBudgetProvider = {
  provider_id: string;
  account_class: string | null;
  unit: 'CNY' | null;
  status: string;
  daily_cny?: number | null;
  monthly_cny?: number | null;
};

type BudgetUnit = 'USD' | 'CNY';

type BudgetConfigurationIssue = { provider_id: string | null; unit: BudgetUnit | null; status: string };

export type ProviderBudgetRuntimeItem = {
  provider_id: string;
  account_class: string;
  period_kind: 'day' | 'month';
  period_start_at?: string;
  period_end_at?: string;
  utilization_ratio: number;
  warning: boolean;
  exceeded: boolean;
} & ({ unit?: 'USD'; limit_cost_usd: number; reserved_cost_usd: number; remaining_cost_usd: number }
  | { unit: 'CNY'; limit_cost_cny: number; reserved_cost_cny: number; remaining_cost_cny: number });

export type ProviderBudgetRuntime = {
  status: string;
  warning_ratio: number;
  configured_provider_count: number;
  missing_provider_ids: string[];
  configuration_issues?: BudgetConfigurationIssue[];
  legacy_write_allowed?: boolean;
  items: ProviderBudgetRuntimeItem[];
  connections: Array<{ provider_id: string; connection_id?: string; display_name: string; enabled: boolean }>;
  generated_at: string;
  period_timezone: string;
};

export type ProviderBudgetSetting = ServiceSetting & {
  config: {
    warning_ratio: number;
    conservative_unpriced_cost_usd: number;
    require_provider_configuration: boolean;
    providers: (LegacyBudgetProvider | NativeBudgetProvider)[];
  };
  runtime?: ProviderBudgetRuntime;
};

export type NormalizedServiceSettingsData = ServiceSettingsData & {
  settings: ServiceSettingsData['settings'] & {
    accounting_fx: ServiceSetting;
  };
};

export type PortalPublicForm = {
  enabled: boolean;
  public_base_url: string;
};

export type RegistrationForm = {
  public_registration_enabled: boolean;
  email_allowlist: string;
};

export type QQForm = {
  enabled: boolean;
  client_id: string;
  client_secret: string;
};

export type EmailForm = {
  enabled: boolean;
  smtp_host: string;
  smtp_port: string;
  smtp_username: string;
  smtp_username_same_as_from_email: boolean;
  smtp_password: string;
  smtp_use_ssl: boolean;
  smtp_use_starttls: boolean;
  smtp_timeout_seconds: string;
  from_email: string;
  from_name: string;
  reply_to: string;
};

export type AlipayForm = {
  enabled: boolean;
  app_id: string;
  notify_url: string;
  return_url: string;
  private_key: string;
  public_key: string;
};

export type SiteRelinkPolicyForm = {
  enabled: boolean;
  cooldown_days: string;
};

export type AccountingFxForm = {
  usd_cny_rate: string;
  effective_date: string;
  source: string;
  note: string;
};

export type PlatformPreferencesForm = {
  timezone: string;
};

export type SavedServiceSettingsForms = {
  portal: PortalPublicForm;
  registration: RegistrationForm;
  qq: QQForm;
  email: EmailForm;
  payment: AlipayForm;
  accounting: AccountingFxForm;
  siteRelink: SiteRelinkPolicyForm;
  platformPreferences: PlatformPreferencesForm;
  providerBudget: ProviderBudgetForm;
};

export type ProviderBudgetForm = {
  enabled: boolean;
  warning_ratio: string;
  conservative_unpriced_cost_usd: string;
  require_provider_configuration: boolean;
  providers: ProviderBudgetProviderForm[];
};

export type ProviderBudgetProviderForm = {
  row_id: string;
  provider_id: string;
  account_class: 'paid' | 'test';
  daily_usd: string;
  monthly_usd: string;
};

export type ServiceSettingsProjection = {
  data: NormalizedServiceSettingsData;
  savedForms: SavedServiceSettingsForms;
  emailConfigExpanded: boolean;
  providerBudgetRuntimeUnavailable: boolean;
  providerBudgetLegacyWriteAllowed: boolean;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

export function assertServiceSetting(value: unknown, name = 'response'): asserts value is ServiceSetting {
  if (!isRecord(value) || typeof value.enabled !== 'boolean' || typeof value.status !== 'string'
    || !isRecord(value.config) || !isRecord(value.secrets)) {
    throw new TypeError(`Service setting ${name} is invalid.`);
  }
}

const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);
const budgetAmount = (value: unknown): value is number => finite(value) && value >= 0;
const budgetAmountKeys = ['limit_cost', 'reserved_cost', 'remaining_cost'];

function legacyBudgetRow(value: unknown): value is LegacyBudgetProvider {
  return isRecord(value) && (value.unit === undefined || value.unit === 'USD')
    && (value.status === undefined || value.status === 'ready')
    && !Object.hasOwn(value, 'daily_cny') && !Object.hasOwn(value, 'monthly_cny')
    && typeof value.provider_id === 'string' && Boolean(value.provider_id.trim())
    && (value.account_class === 'test' || value.account_class === 'paid')
    && budgetAmount(value.daily_usd) && budgetAmount(value.monthly_usd);
}

function validBudgetRuntime(value: unknown): value is ProviderBudgetRuntime {
  if (!isRecord(value)) return false;
  return ['ok', 'disabled', 'missing_config', 'warning', 'exceeded'].includes(String(value.status)) && finite(value.warning_ratio)
    && (value.legacy_write_allowed === undefined || typeof value.legacy_write_allowed === 'boolean')
    && (value.configuration_issues === undefined || Array.isArray(value.configuration_issues)
      && value.configuration_issues.every((issue) => isRecord(issue)
        && (issue.provider_id === null || typeof issue.provider_id === 'string')
        && (issue.unit === null || issue.unit === 'USD' || issue.unit === 'CNY')
        && typeof issue.status === 'string'))
    && Number.isInteger(value.configured_provider_count) && Number(value.configured_provider_count) >= 0
    && typeof value.generated_at === 'string' && typeof value.period_timezone === 'string'
    && Array.isArray(value.missing_provider_ids) && value.missing_provider_ids.every((id) => typeof id === 'string')
    && Array.isArray(value.connections) && value.connections.every((item) => isRecord(item)
      && typeof item.provider_id === 'string' && Boolean(item.provider_id.trim())
      && typeof item.display_name === 'string' && typeof item.enabled === 'boolean'
      && (item.connection_id === undefined || typeof item.connection_id === 'string'))
    && Array.isArray(value.items) && value.items.every((item) => isRecord(item)
      && typeof item.provider_id === 'string' && typeof item.account_class === 'string'
      && ['day', 'month'].includes(String(item.period_kind))
      && budgetAmount(item.utilization_ratio)
      && (item.unit === 'CNY'
        ? budgetAmountKeys.every((key) => budgetAmount(item[`${key}_cny`]) && !Object.hasOwn(item, `${key}_usd`))
        : (item.unit === undefined || item.unit === 'USD')
          && budgetAmountKeys.every((key) => budgetAmount(item[`${key}_usd`]) && !Object.hasOwn(item, `${key}_cny`)))
      && typeof item.warning === 'boolean' && typeof item.exceeded === 'boolean'
      && (item.period_start_at === undefined || typeof item.period_start_at === 'string')
      && (item.period_end_at === undefined || typeof item.period_end_at === 'string'));
}

function platformTimezone(config: Record<string, unknown>): string {
  if (!Object.hasOwn(config, 'timezone')) return 'Asia/Shanghai';
  if (typeof config.timezone !== 'string' || !config.timezone.trim()) {
    throw new TypeError('Platform timezone response is invalid.');
  }
  try {
    new Intl.DateTimeFormat('en', { timeZone: config.timezone }).format();
  } catch {
    throw new TypeError('Platform timezone response is invalid.');
  }
  return config.timezone;
}

function stringValue(value: unknown): string {
  return typeof value === 'string' || typeof value === 'number' ? String(value) : '';
}

function boolValue(value: unknown, fallback: boolean): boolean {
  return typeof value === 'boolean' ? value : fallback;
}

function providerBudgetProviders(value: unknown): ProviderBudgetProviderForm[] {
  if (!Array.isArray(value) || !value.every(legacyBudgetRow)) return [];
  return value.map((item, index) => ({
    row_id: `provider-budget-row-${index}`,
    provider_id: item.provider_id,
    account_class: item.account_class,
    daily_usd: String(item.daily_usd),
    monthly_usd: String(item.monthly_usd),
  }));
}

export function providerBudgetReadRows(budget: ProviderBudgetSetting | undefined) {
  const runtime = budget?.runtime;
  const rows = (runtime?.items ?? []).map((item) => ({
    provider_id: item.provider_id, period_kind: item.period_kind, unit: item.unit ?? 'USD',
    reserved: (item.unit === 'CNY' ? item.reserved_cost_cny : item.reserved_cost_usd) as number | null,
    limit: (item.unit === 'CNY' ? item.limit_cost_cny : item.limit_cost_usd) as number | null,
    remaining: (item.unit === 'CNY' ? item.remaining_cost_cny : item.remaining_cost_usd) as number | null,
    evidence: item as ProviderBudgetRuntimeItem | undefined,
  }));
  // A known configured cap doesn't establish occupancy. In particular a zero
  // test cap, a missing period, or a corrupt counter is not a recorded zero.
  for (const row of Array.isArray(budget?.config.providers) ? budget.config.providers : []) {
    if (!isRecord(row) || row.unit !== 'CNY' || typeof row.provider_id !== 'string'
      || !['ready', 'missing_config'].includes(String(row.status))) continue;
    if (rows.some((item) => item.provider_id === row.provider_id && item.unit !== 'CNY')) continue;
    for (const [period_kind, limit] of [['day', row.daily_cny], ['month', row.monthly_cny]] as const) {
      if (!rows.some((item) => item.provider_id === row.provider_id && item.period_kind === period_kind)) {
        rows.push({ provider_id: row.provider_id, unit: 'CNY', period_kind,
          limit: budgetAmount(limit) ? limit : null, reserved: null, remaining: null, evidence: undefined });
      }
    }
  }
  return rows;
}

// Client-only placeholders and compatibility for older responses, not server policy.
export const SMTP_PORT_FALLBACK = '465';
export const SMTP_TIMEOUT_FALLBACK = '20';
export const RELINK_DAYS_FALLBACK = '90';

const BUDGET_FALLBACK = {
  warning_ratio: 0.8,
  conservative_unpriced_cost_usd: 0.05,
  require_provider_configuration: true,
};

export function newProviderBudgetRow(row_id = ''): ProviderBudgetProviderForm {
  return { row_id, provider_id: '', account_class: 'paid', daily_usd: '5', monthly_usd: '100' };
}

export function budgetLimitIssue(raw: string, accountClass: ProviderBudgetProviderForm['account_class']) {
  const value = Number(raw);
  if (!raw.trim() || !Number.isFinite(value) || value < 0) return 'invalid';
  if (accountClass === 'paid' && value === 0) return 'paid-zero';
  return null;
}

function fallbackProviderBudget(): ProviderBudgetSetting {
  return {
    setting_id: 'provider_account_spend_budget',
    setting_kind: 'runtime',
    enabled: false,
    configured: false,
    status: 'disabled',
    config: {
      ...BUDGET_FALLBACK,
      providers: [],
    },
    secrets: {},
    last_tested_at: '',
    last_error_code: '',
    last_error_message: '',
  };
}

export function buildProviderBudgetForm(
  { enabled, config }: ServiceSetting = fallbackProviderBudget(),
): ProviderBudgetForm {
  const raw = config.warning_ratio;
  const ratio = typeof raw === 'number' && Number.isFinite(raw) ? raw : BUDGET_FALLBACK.warning_ratio;
  const bounded = Math.min(1, Math.max(0.01, ratio));
  return {
    enabled,
    warning_ratio: String(Math.round(bounded * 1000) / 10),
    conservative_unpriced_cost_usd: stringValue(config.conservative_unpriced_cost_usd)
      || String(BUDGET_FALLBACK.conservative_unpriced_cost_usd),
    require_provider_configuration: boolValue(
      config.require_provider_configuration, BUDGET_FALLBACK.require_provider_configuration,
    ),
    providers: providerBudgetProviders(config.providers),
  };
}

function fallbackAccountingFx(): ServiceSetting {
  return {
    setting_id: 'commercial_accounting_fx',
    enabled: true,
    configured: false,
    status: 'missing_config',
    config: {
      usd_cny_rate: '7.200000',
      effective_at: '2026-07-01T00:00:00Z',
      source: 'platform_default',
      note: '',
      rate_version: 'usd-cny-20260701T000000Z-7_200000',
      is_fallback: true,
    },
    secrets: {},
    last_tested_at: '',
    last_error_code: '',
    last_error_message: '',
  };
}

export function projectServiceSettingsForms(
  source: ServiceSettingsData
): ServiceSettingsProjection {
  // Missing/malformed settings are unknown, never an editable empty configuration.
  const required = ['portal_public', 'qq_login', 'portal_email', 'alipay_payment',
    'site_relink_policy', 'platform_preferences'] as const;
  if (!source?.settings || typeof source.settings !== 'object' || Array.isArray(source.settings)) {
    throw new TypeError('Service settings response is invalid.');
  }
  for (const key of [...required, 'accounting_fx', 'portal_registration'] as const) {
    const setting = source.settings[key];
    if (setting === undefined && !required.includes(key as typeof required[number])) continue;
    assertServiceSetting(setting, key);
  }
  const registration = source.settings.portal_registration;
  if (registration && (typeof registration.config.public_registration_enabled !== 'boolean'
    || !Array.isArray(registration.config.email_allowlist)
    || !registration.config.email_allowlist.every((value) => typeof value === 'string'))) {
    throw new TypeError('Registration policy response is invalid.');
  }
  const portalPublic = source.settings.portal_public;
  const qq = source.settings.qq_login;
  const email = source.settings.portal_email;
  const alipay = source.settings.alipay_payment;
  const accountingFx = source.settings.accounting_fx || fallbackAccountingFx();
  const siteRelinkPolicy = source.settings.site_relink_policy;
  const platformPreferences = source.settings.platform_preferences;
  const budgetSource = source.settings.provider_budget;
  const validBudget = isRecord(budgetSource) && typeof budgetSource.enabled === 'boolean'
    && typeof budgetSource.status === 'string' && isRecord(budgetSource.config) && isRecord(budgetSource.secrets);
  const rawProviderBudget = validBudget ? budgetSource : fallbackProviderBudget();
  const runtime = rawProviderBudget.runtime;
  const providerBudgetRuntimeUnavailable = budgetSource !== undefined && !validBudgetRuntime(runtime);
  const { config } = rawProviderBudget;
  const providers = config.providers;
  const providerBudgetLegacyWriteAllowed = validBudget
    && (config.unit === undefined || config.unit === 'USD')
    && !Object.hasOwn(config, 'daily_cny') && !Object.hasOwn(config, 'monthly_cny')
    && (providers === undefined || Array.isArray(providers) && providers.every(legacyBudgetRow)
      && new Set(providers.map((row) => row.provider_id.trim())).size === providers.length)
    && (!isRecord(runtime) || (
      (runtime.legacy_write_allowed === undefined || runtime.legacy_write_allowed === true)
      && (runtime.configuration_issues === undefined || Array.isArray(runtime.configuration_issues)
        && runtime.configuration_issues.length === 0)
      && (!Array.isArray(runtime.items) || runtime.items.every((item) => !isRecord(item)
        || (item.unit === undefined || item.unit === 'USD') && budgetAmountKeys.every((key) => !Object.hasOwn(item, `${key}_cny`))))
    ));
  const providerBudget = { ...rawProviderBudget,
    runtime: providerBudgetRuntimeUnavailable ? undefined : runtime };
  const emailSmtpUsername = stringValue(email.config.smtp_username);
  const emailFromAddress = stringValue(email.config.from_email);
  const emailUsernameSameAsFromEmail =
    Boolean(emailSmtpUsername && emailFromAddress) &&
    emailSmtpUsername.toLowerCase() === emailFromAddress.toLowerCase();

  const savedForms: SavedServiceSettingsForms = {
    portal: {
      enabled: portalPublic.enabled,
      public_base_url: stringValue(portalPublic.config.public_base_url),
    },
    registration: {
      public_registration_enabled: registration ? registration.config.public_registration_enabled as boolean : true,
      email_allowlist: registration ? (registration.config.email_allowlist as string[]).join('\n') : '',
    },
    qq: {
      enabled: qq.enabled,
      client_id: stringValue(qq.config.client_id),
      client_secret: '',
    },
    email: {
      enabled: email.enabled,
      smtp_host: stringValue(email.config.smtp_host),
      smtp_port: stringValue(email.config.smtp_port) || SMTP_PORT_FALLBACK,
      smtp_username: emailUsernameSameAsFromEmail ? emailFromAddress : emailSmtpUsername,
      smtp_username_same_as_from_email: emailUsernameSameAsFromEmail,
      smtp_password: '',
      smtp_use_ssl: boolValue(email.config.smtp_use_ssl, true),
      smtp_use_starttls: boolValue(email.config.smtp_use_starttls, false),
      smtp_timeout_seconds: stringValue(email.config.smtp_timeout_seconds) || SMTP_TIMEOUT_FALLBACK,
      from_email: emailFromAddress,
      from_name: stringValue(email.config.from_name),
      reply_to: stringValue(email.config.reply_to),
    },
    payment: {
      enabled: alipay.enabled,
      app_id: stringValue(alipay.config.app_id),
      notify_url: stringValue(alipay.config.notify_url),
      return_url: stringValue(alipay.config.return_url),
      private_key: '',
      public_key: '',
    },
    accounting: {
      usd_cny_rate: stringValue(accountingFx.config.usd_cny_rate) || '7.200000',
      effective_date:
        stringValue(accountingFx.config.effective_at).slice(0, 10) || '2026-07-01',
      source: stringValue(accountingFx.config.source) || 'operator_approved',
      note: stringValue(accountingFx.config.note),
    },
    siteRelink: {
      enabled: siteRelinkPolicy.enabled,
      cooldown_days: stringValue(siteRelinkPolicy.config.cooldown_days) || RELINK_DAYS_FALLBACK,
    },
    platformPreferences: {
      timezone: platformTimezone(platformPreferences.config),
    },
    providerBudget: providerBudgetLegacyWriteAllowed ? buildProviderBudgetForm(providerBudget) : buildProviderBudgetForm(),
  };

  return {
    data: {
      ...source,
      settings: {
        ...source.settings,
        accounting_fx: accountingFx,
        provider_budget: providerBudget,
      },
    },
    savedForms,
    emailConfigExpanded: email.status === 'missing_config' || email.status === 'error',
    providerBudgetRuntimeUnavailable,
    providerBudgetLegacyWriteAllowed,
  };
}

/** Budget keys are runtime Provider IDs; several connections may share a counter. */
export function providerBudgetOptions(connections: ProviderBudgetRuntime['connections']) {
  const groups = new Map<string, string[]>();
  for (const connection of connections) {
    const id = connection.provider_id.trim();
    if (!id) continue;
    const labels = groups.get(id) || [];
    const name = connection.display_name || connection.connection_id || id;
    if (!labels.includes(name)) labels.push(name);
    groups.set(id, labels);
  }
  return [...groups].map(([value, names]) => ({ value, label: `${names.join(' / ')} (${value})` }));
}
