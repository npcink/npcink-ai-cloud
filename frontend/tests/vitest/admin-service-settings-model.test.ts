import { describe, expect, it } from 'vitest';
import { formatCnyCost } from '@/lib/currency';
import {
  budgetLimitIssue,
  buildProviderBudgetForm,
  newProviderBudgetRow,
  projectServiceSettingsForms,
  providerBudgetOptions,
  providerBudgetReadRows,
  type ProviderBudgetSetting,
  type ServiceSetting,
  type ServiceSettingsData,
} from '@/features/admin/service-settings/service-settings-model';

function setting(
  settingId: string,
  config: Record<string, unknown>,
  overrides: Partial<ServiceSetting> = {}
): ServiceSetting {
  return {
    setting_id: settingId,
    enabled: true,
    configured: true,
    status: 'ready',
    config,
    secrets: {},
    last_tested_at: '',
    last_error_code: '',
    last_error_message: '',
    ...overrides,
  };
}

function response(overrides: Partial<ServiceSettingsData['settings']> = {}): ServiceSettingsData {
  return {
    settings: {
      portal_public: setting('portal_public', { public_base_url: 'https://cloud.example.com' }),
      qq_login: setting('qq_login', { client_id: 12345 }),
      portal_email: setting('portal_email', {
        smtp_host: 'smtp.example.com',
        smtp_port: 465,
        smtp_username: 'Operator@Example.com',
        smtp_use_ssl: true,
        smtp_use_starttls: false,
        smtp_timeout_seconds: 30,
        from_email: 'operator@example.com',
        from_name: 'Npcink Cloud',
        reply_to: 'support@example.com',
      }),
      alipay_payment: setting('alipay_payment', {
        app_id: 20260001,
        notify_url: 'https://cloud.example.com/open/payments/alipay/notify',
        return_url: 'https://cloud.example.com/open/payments/alipay/return',
      }),
      accounting_fx: setting('accounting_fx', {
        usd_cny_rate: 7.25,
        effective_at: '2026-08-15T00:00:00Z',
        source: 'operator_approved',
        note: 'August rate',
      }),
      site_relink_policy: setting('site_relink_policy', { cooldown_days: 120 }),
      platform_preferences: setting('platform_preferences', {
        timezone: 'Asia/Shanghai',
      }),
      media_recognition_policy: setting('media_recognition_policy', {
        model_id: 'vision-model',
        window_start: '23:30',
        window_end: '05:15',
        daily_limit: 250,
      }),
      provider_budget: {
        ...setting(
          'provider_account_spend_budget',
          {
            warning_ratio: 0.85,
            providers: [
              { provider_id: 'openai', status: 'missing_config' },
            ],
          },
          { enabled: false, configured: false, status: 'disabled' }
        ),
        setting_kind: 'runtime',
        revision: 'r1',
        runtime: {
          status: 'ok',
          warning_ratio: 0.85,
          configured_provider_count: 1,
          missing_provider_ids: [],
          items: [],
          connections: [],
          generated_at: '2026-08-15T00:00:00Z',
          period_timezone: 'UTC',
        },
      },
      ...overrides,
    },
  };
}

describe('registration admission projection', () => {
  it('hydrates restricted registration without treating closed access as a disabled policy', () => {
    const projection = projectServiceSettingsForms(response({
      portal_registration: setting('portal_registration', {
        public_registration_enabled: false,
        email_allowlist: ['first@example.com', 'second@example.com'],
      }),
    }));
    expect(projection.savedForms.registration).toEqual({
      public_registration_enabled: false,
      email_allowlist: 'first@example.com\nsecond@example.com',
    });
  });
  it('does not replace malformed admission data with an open editable default', () => {
    expect(() => projectServiceSettingsForms(response({
      portal_registration: setting('portal_registration', {
        public_registration_enabled: 'false', email_allowlist: [],
      }),
    }))).toThrow('Registration policy response is invalid');
  });
});

describe('service settings response projection', () => {
  it('hydrates all form groups while keeping secret inputs blank', () => {
    const projection = projectServiceSettingsForms(response());

    expect(projection.savedForms).toEqual({
      portal: { enabled: true, public_base_url: 'https://cloud.example.com' },
      qq: { enabled: true, client_id: '12345', client_secret: '' },
      registration: { public_registration_enabled: true, email_allowlist: '' },
      email: {
        enabled: true,
        smtp_host: 'smtp.example.com',
        smtp_port: '465',
        smtp_username: 'operator@example.com',
        smtp_username_same_as_from_email: true,
        smtp_password: '',
        smtp_use_ssl: true,
        smtp_use_starttls: false,
        smtp_timeout_seconds: '30',
        from_email: 'operator@example.com',
        from_name: 'Npcink Cloud',
        reply_to: 'support@example.com',
      },
      payment: {
        enabled: true,
        app_id: '20260001',
        notify_url: 'https://cloud.example.com/open/payments/alipay/notify',
        return_url: 'https://cloud.example.com/open/payments/alipay/return',
        private_key: '',
        public_key: '',
      },
      accounting: {
        usd_cny_rate: '7.25',
        effective_date: '2026-08-15',
        source: 'operator_approved',
        note: 'August rate',
      },
      siteRelink: { enabled: true, cooldown_days: '120' },
      platformPreferences: { timezone: 'Asia/Shanghai' },
      providerBudget: {
        expected_revision: 'r1',
        warning_ratio: '85',
        providers: [
          {
            row_id: 'provider-budget-row-0',
            provider_id: 'openai',
            daily_cny: '',
            monthly_cny: '',
          },
        ],
      },
    });
    expect(projection.emailConfigExpanded).toBe(false);
  });

  it('supplies the disabled provider budget fallback when an older response omits it', () => {
    const source = response();
    delete (source.settings as Record<string, unknown>).provider_budget;

    const projection = projectServiceSettingsForms(source);

    expect(projection.data.settings.provider_budget).toMatchObject({
      setting_id: 'provider_account_spend_budget',
      enabled: false,
      configured: false,
      status: 'disabled',
    });
    expect(projection.savedForms.providerBudget).toEqual(buildProviderBudgetForm());
    expect(projection.savedForms.providerBudget).toEqual({
      expected_revision: null,
      warning_ratio: '80',
      providers: [],
    });
  });

  it('keeps the warning-ratio form input numeric-safe for partial or noisy configs', () => {
    const partial = response({
      provider_budget: {
        ...setting('provider_account_spend_budget', {}, { enabled: false, status: 'disabled' }),
        setting_kind: 'runtime',
        revision: 'r1',
      },
    });

    expect(projectServiceSettingsForms(partial).savedForms.providerBudget.warning_ratio).toBe('80');
    expect(projectServiceSettingsForms(partial).providerBudgetRuntimeUnavailable).toBe(true);

    const noisy = response({
      provider_budget: {
        ...setting(
          'provider_account_spend_budget',
          { warning_ratio: 0.855, conservative_unpriced_cost_usd: 0.02, providers: [] },
          { enabled: true, status: 'ready' },
        ),
        setting_kind: 'runtime',
        revision: 'r1',
      },
    });

    expect(projectServiceSettingsForms(noisy).savedForms.providerBudget.warning_ratio).toBe('85.5');
  });

  it('rejects a malformed budget configuration instead of making it editable as defaults', () => {
    const malformed = response({
      provider_budget: {
        ...setting('provider_account_spend_budget', {}, { enabled: false, status: 'disabled' }),
        setting_kind: 'runtime',
        revision: 'r1',
        config: null as unknown as ProviderBudgetSetting['config'],
      },
    });

    const projection = projectServiceSettingsForms(malformed);
    expect(projection.providerBudgetRuntimeUnavailable).toBe(true);
    expect(projection.savedForms.providerBudget.providers).toEqual([]);
    expect(projection.savedForms.portal.public_base_url).toBe('https://cloud.example.com');
  });

  it('supplies the accepted accounting fallback when an older response omits it', () => {
    const source = response();
    delete source.settings.accounting_fx;

    const projection = projectServiceSettingsForms(source);

    expect(projection.data.settings.accounting_fx).toMatchObject({
      setting_id: 'commercial_accounting_fx',
      configured: false,
      status: 'missing_config',
      config: {
        usd_cny_rate: '7.200000',
        source: 'platform_default',
        is_fallback: true,
      },
    });
    expect(projection.savedForms.accounting).toEqual({
      usd_cny_rate: '7.200000',
      effective_date: '2026-07-01',
      source: 'platform_default',
      note: '',
    });
  });

  it('uses safe email defaults and expands configuration only for attention states', () => {
    const email = setting('portal_email', {
      smtp_host: null,
      smtp_port: null,
      smtp_username: 'different@example.com',
      smtp_use_ssl: 'true',
      smtp_timeout_seconds: null,
      from_email: 'sender@example.com',
    }, { status: 'error' });

    const projection = projectServiceSettingsForms(response({ portal_email: email }));

    expect(projection.savedForms.email).toMatchObject({
      smtp_host: '',
      smtp_port: '465',
      smtp_username: 'different@example.com',
      smtp_username_same_as_from_email: false,
      smtp_use_ssl: true,
      smtp_use_starttls: false,
      smtp_timeout_seconds: '20',
      from_email: 'sender@example.com',
    });
    expect(projection.emailConfigExpanded).toBe(true);
  });

  it('uses the platform timezone default when the preference is omitted', () => {
    const projection = projectServiceSettingsForms(
      response({
        platform_preferences: setting('platform_preferences', {}),
      })
    );

    expect(projection.savedForms.platformPreferences).toEqual({
      timezone: 'Asia/Shanghai',
    });
  });
});

it('selects runtime budget keys once for aliased connections', () => {
  expect(providerBudgetOptions([
    {provider_id: 'openai', connection_id: 'mqzj', display_name: 'Npcink Cloud', enabled: true, budget_selectable: true},
    {provider_id: 'openai', connection_id: 'second', display_name: 'Backup', enabled: false, budget_selectable: true},
    {provider_id: 'deepseek', display_name: 'DeepSeek', enabled: true, budget_selectable: true},
  ])).toEqual([
    {value: 'openai', label: 'Npcink Cloud / Backup (openai)'},
    {value: 'deepseek', label: 'DeepSeek (deepseek)'},
  ]);
});

it.each([null, {}, 123, '', 'Invalid/Timezone'])('rejects an invalid present timezone %j', (timezone) => {
  const source = response();
  source.settings.platform_preferences.config.timezone = timezone;
  expect(() => projectServiceSettingsForms(source)).toThrow('Platform timezone');
});

it('keeps supported timezone defaults distinct from malformed values', () => {
  const source = response();
  delete source.settings.platform_preferences.config.timezone;
  expect(projectServiceSettingsForms(source).savedForms.platformPreferences.timezone).toBe('Asia/Shanghai');
  source.settings.platform_preferences.config.timezone = 'Pacific/Chatham';
  expect(projectServiceSettingsForms(source).savedForms.platformPreferences.timezone).toBe('Pacific/Chatham');
});

it.each([
  { connections: [null] }, { connections: [{ provider_id: {} }] },
  { items: [null] }, { items: [{ provider_id: 'openai', reserved_cost_usd: 'bad' }] },
  { missing_provider_ids: [null] }, { warning_ratio: Number.NaN },
])('isolates malformed budget runtime %j while retaining saved forms', (invalid) => {
  const source = response();
  Object.assign(source.settings.provider_budget.runtime!, invalid);
  const projection = projectServiceSettingsForms(source);
  expect(projection.providerBudgetRuntimeUnavailable).toBe(true);
  expect(projection.data.settings.provider_budget.runtime).toBeUndefined();
  expect(projection.savedForms.providerBudget.providers[0].provider_id).toBe('openai');
  expect(projection.savedForms.portal.public_base_url).toBe('https://cloud.example.com');
});


describe('provider budget drafts', () => {
  it('starts each add dialog empty and rejects zero, invalid and sub-tick inputs', () => {
    expect(newProviderBudgetRow('fresh')).toEqual({ row_id: 'fresh', provider_id: '', daily_cny: '', monthly_cny: '' });
    expect(buildProviderBudgetForm().providers).not.toBe(buildProviderBudgetForm().providers);
    for (const invalid of ['', ' ', '-1', '0', '0.0000000001', '1000001', 'Infinity']) {
      expect(budgetLimitIssue(invalid)).toBe(true);
    }
    for (const valid of ['0.000000001', '.002', '1000000']) expect(budgetLimitIssue(valid)).toBe(false);
  });
});

it('keeps native CNY runtime evidence without generating legacy USD rows', () => {
  const source = response();
  const budget = source.settings.provider_budget;
  Object.assign(budget.config, { providers: [
    { provider_id: 'openai', account_class: 'paid', unit: 'CNY', status: 'ready', daily_cny: 1, monthly_cny: 10 },
  ] });
  Object.assign(budget.runtime!, { items: [
    { provider_id: 'openai', account_class: 'paid', period_kind: 'day', unit: 'CNY',
      limit_cost_cny: 1, reserved_cost_cny: 0.000000001, remaining_cost_cny: 0.999999999,
      utilization_ratio: 0, warning: false, exceeded: false },
  ] });
  const projection = projectServiceSettingsForms(source);
  expect(projection.providerBudgetRuntimeUnavailable).toBe(false);
  expect(projection.data.settings.provider_budget.runtime?.items[0]).toMatchObject({ reserved_cost_cny: 0.000000001 });
  expect(projection.savedForms.providerBudget.providers[0]).toMatchObject({ daily_cny: '1', monthly_cny: '10' });
  expect(providerBudgetReadRows(projection.data.settings.provider_budget)).toMatchObject([
    { unit: 'CNY', reserved: 1e-9, limit: 1 },
    { unit: 'CNY', reserved: null, limit: 10, remaining: null },
  ]);
  expect(formatCnyCost(1e-9)).toBe('¥0.000000001');
  expect(formatCnyCost(0)).toBe('¥0.00');
  expect(formatCnyCost(null)).toBe('—');
});

it.each([
  { unit: 'USD', daily_cny: 1 }, { unit: null, status: 'mixed_units' },
  { unit: 'CNY', status: 'invalid_config' }, { daily_usd: null },
  { unit: 'CNY', status: 'ready', daily_cny: 1, monthly_cny: 10, daily_usd: 2 },
  { unit: 'CNY', status: 'ready', daily_cny: 1 },
])('keeps incomplete or legacy evidence %j out of editable CNY amounts', (patch) => {
  const source = response();
  Object.assign(source.settings.provider_budget.config.providers[0], patch);
  const projection = projectServiceSettingsForms(source);
  expect(projection.savedForms.providerBudget.providers[0]).toMatchObject({ provider_id: 'openai', daily_cny: '', monthly_cny: '' });
});
