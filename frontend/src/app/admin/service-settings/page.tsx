'use client';

import React, { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import {
  BackofficeConfigurationHeader,
  BackofficeDiagnosticNotice,
  BackofficePageStack,
} from '@/components/backoffice/BackofficeScaffold';
import { AdminRouteSkeleton } from '@/components/admin/AdminRouteSkeleton';
import {
  AdminConfigurationRow,
  AdminConfigurationTable,
} from '@/components/admin/AdminConfigurationTable';
import { AdminCredentialField } from '@/components/admin/AdminCredentialField';
import { AdminSettingsWorkbench } from '@/components/admin/AdminSettingsWorkbench';
import { AdminSettingsDisclosure } from '@/components/admin/AdminSettingsDisclosure';
import { AdminHelpTip } from '@/components/admin/AdminHelpTip';
import { AdminWorkbenchDialog } from '@/components/admin/AdminWorkbenchDialog';
import { ConfirmModal } from '@/components/ui/Modal';
import { useToast } from '@/components/ui/Toast';
import { useAdminNavigationGuard } from '@/hooks/useAdminNavigationGuard';
import { useLocale } from '@/contexts/LocaleContext';
import { createApiClient } from '@/lib/api-client';
import { adminWriteOutcomeUnknown } from '@/lib/admin-write-outcome';
import { formatCnyCost } from '@/lib/currency';
import { ApiError, resolveUiErrorMessage } from '@/lib/errors';
import { cn } from '@/lib/utils';
import {
  budgetLimitIssue,
  buildProviderBudgetForm,
  newProviderBudgetRow,
  RELINK_DAYS_FALLBACK,
  SMTP_PORT_FALLBACK,
  SMTP_TIMEOUT_FALLBACK,
  projectServiceSettingsForms,
  assertServiceSetting,
  type AccountingFxForm,
  type AlipayForm,
  type EmailForm,
  type PlatformPreferencesForm,
  providerBudgetOptions,
  providerBudgetReadRows,
  type ProviderBudgetForm,
  type ProviderBudgetProviderForm,
  type NormalizedServiceSettingsData,
  type PortalPublicForm,
  type QQForm,
  type RegistrationForm,
  type SavedServiceSettingsForms,
  type ServiceSettingsData,
  type SettingStatus,
  type SiteRelinkPolicyForm,
} from '@/features/admin/service-settings/service-settings-model';

type ServiceSettingsTab = 'portal' | 'registration' | 'qq' | 'email' | 'payment' | 'accounting' | 'provider-budget' | 'site-relink' | 'system';
const SERVICE_SETTINGS_TAB_IDS: readonly ServiceSettingsTab[] = [
  'portal',
  'registration',
  'qq',
  'email',
  'payment',
  'accounting',
  'provider-budget',
  'site-relink',
  'system',
];

function serviceSettingsTabFromQuery(value: string | null): ServiceSettingsTab {
  return value && SERVICE_SETTINGS_TAB_IDS.includes(value as ServiceSettingsTab)
    ? value as ServiceSettingsTab
    : 'portal';
}

function persistServiceSettingsTab(pathname: string, nextTab: ServiceSettingsTab): void {
  const params = new URLSearchParams(window.location.search);
  params.set('tab', nextTab);
  const query = params.toString();
  window.history.pushState(null, '', `${pathname}?${query}`);
}
type EmailPreviewType = 'login' | 'registration' | 'email_change' | 'email_changed' | 'test';
type EmailPreviewMode = 'html' | 'text';
type Translator = (key: string, params?: Record<string, string>, fallback?: string) => string;

const serviceSettingsClient = createApiClient({
  cache: 'default',
  idempotencyPrefix: 'admin_service_settings',
});

type EmailPreview = {
  preview_type: string;
  subject: string;
  text: string;
  html: string;
  from_name: string;
  from_email: string;
  recommended_from_name: string;
};

function stringValue(value: unknown): string {
  return typeof value === 'string' || typeof value === 'number' ? String(value) : '';
}

function statusLabel(status: SettingStatus, t: Translator): string {
  if (status === 'ready') return t('admin.service_settings.status_ready', {}, 'Ready');
  if (status === 'disabled') return t('admin.service_settings.status_disabled', {}, 'Disabled');
  if (status === 'error') return t('admin.service_settings.status_error', {}, 'Error');
  return t('admin.service_settings.status_missing_config', {}, 'Not configured');
}

function statusTone(status: SettingStatus): string {
  if (status === 'ready') return 'text-emerald-700 dark:text-emerald-300';
  if (status === 'error') return 'text-rose-700 dark:text-rose-300';
  if (status === 'disabled') return 'text-slate-500 dark:text-slate-400';
  return 'text-amber-700 dark:text-amber-300';
}

function providerBudgetRuntimeStatus(status: string, t: Translator): string {
  if (status === 'unknown') return t('admin.service_settings.awaiting_read', {}, 'Awaiting confirmation');
  if (status === 'error') return statusLabel('error', t);
  if (status === 'ok' || status === 'ready') return t('admin.service_settings.provider_budget_runtime_ok', {}, 'Within estimated budget');
  if (status === 'warning') return t('admin.service_settings.provider_budget_runtime_warning', {}, 'Near estimated limit');
  if (status === 'exceeded') return t('admin.service_settings.provider_budget_runtime_exceeded', {}, '已停止新调用');
  if (status === 'missing_config') return t('admin.service_settings.provider_budget_runtime_missing', {}, '待配置');
  return t('admin.service_settings.status_disabled', {}, '未启用');
}

function providerBudgetRuntimeTone(status: string | undefined): 'neutral' | 'attention' {
  if (status && ['unknown', 'error', 'exceeded', 'warning', 'missing_config'].includes(status)) return 'attention';
  return 'neutral';
}

function providerBudgetIssueLabel(status: string, t: Translator): string {
  switch (status) {
    case 'mixed_units': return t('admin.service_settings.provider_budget_issue_mixed', {}, 'Conflicting currency units');
    case 'invalid_config': return t('admin.service_settings.provider_budget_issue_config', {}, 'Invalid budget configuration');
    case 'invalid_counter': return t('admin.service_settings.provider_budget_issue_counter', {}, 'Invalid occupancy data for a period');
    case 'shadowed_cny': return t('admin.service_settings.provider_budget_issue_shadowed', {}, 'CNY evidence is obscured by a legacy setting');
    case 'missing_config': return t('admin.service_settings.provider_budget_issue_missing', {}, 'Budget configuration is incomplete');
    default: return t('admin.service_settings.provider_budget_issue_config', {}, 'Invalid budget configuration');
  }
}

function providerBudgetPercent(value: number, reserved: number | null, limit: number | null): string {
  if (!Number.isFinite(value) || value < 0) return '—';
  const rounded = Math.round(value * 100);
  if (rounded === 0 && reserved != null && reserved > 0) return '<1%';
  if (rounded === 100 && reserved != null && limit != null && reserved < limit) return '<100%';
  return `${rounded}%`;
}

function formatBudgetAmount(unit: 'CNY' | 'USD', value: number | null): string {
  if (unit === 'CNY') return formatCnyCost(value);
  return value == null ? '—' : `$${value.toFixed(4)}`;
}

function fieldClassName(): string {
  return 'input mt-1 w-full';
}

function checkboxClassName(): string {
  return 'h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500 dark:border-slate-700 dark:bg-slate-950';
}

function switchButtonClassName(checked: boolean): string {
  return `relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition focus:outline-none focus:ring-2 focus:ring-blue-200 disabled:cursor-not-allowed disabled:opacity-60 dark:focus:ring-blue-950 ${
    checked
      ? 'border-blue-600 bg-blue-600'
      : 'border-slate-300 bg-slate-200 dark:border-slate-700 dark:bg-slate-800'
  }`;
}

function switchKnobClassName(checked: boolean): string {
  return `inline-block h-5 w-5 rounded-full bg-white shadow-sm transition ${
    checked ? 'translate-x-5' : 'translate-x-0.5'
  }`;
}

function labelClassName(): string {
  return 'text-sm font-medium text-slate-700 dark:text-slate-200';
}

function buildQqRedirectUri(publicBaseUrl: string): string {
  const raw = publicBaseUrl.trim();
  if (!raw) return '';
  try {
    const parsed = new URL(raw);
    return `${parsed.protocol}//${parsed.host}/open/auth/qq/callback`;
  } catch {
    return '';
  }
}

function buildAlipayNotifyUrl(publicBaseUrl: string): string {
  const raw = publicBaseUrl.trim();
  if (!raw) return '';
  try {
    const parsed = new URL(raw);
    return `${parsed.protocol}//${parsed.host}/open/payments/alipay/notify`;
  } catch {
    return '';
  }
}

function buildAlipayReturnUrl(publicBaseUrl: string): string {
  const raw = publicBaseUrl.trim();
  if (!raw) return '';
  try {
    const parsed = new URL(raw);
    return `${parsed.protocol}//${parsed.host}/open/payments/alipay/return`;
  } catch {
    return '';
  }
}

function inferBrowserPublicBaseUrl(): string {
  if (typeof window === 'undefined') return '';
  try {
    const parsed = new URL(window.location.origin);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return '';
    if (
      parsed.hostname === 'localhost' ||
      parsed.hostname === '::1' ||
      parsed.hostname.startsWith('127.')
    ) {
      return '';
    }
    return `${parsed.protocol}//${parsed.host}`;
  } catch {
    return '';
  }
}

function serviceSettingsErrorDetail(
  errorCode: string,
  rawMessage: string,
  fallback: string,
  t: Translator
): string {
  if (errorCode === 'service_settings.email_delivery_failed') {
    if (/Authentication failure|authentication failed|auth/i.test(rawMessage)) {
      return t('admin.service_settings.error_email_auth_failed', {}, 'SMTP 服务器拒绝认证。请检查 SMTP 用户名、密码或应用专用密码，并确认发件邮箱已启用 SMTP。');
    }
    if (/timed out|timeout/i.test(rawMessage)) {
      return t('admin.service_settings.error_email_timeout', {}, 'The SMTP connection timed out. Check the SMTP host, port, SSL/STARTTLS mode, and network connectivity.');
    }
    if (/Name or service not known|getaddrinfo|ENOTFOUND/i.test(rawMessage)) {
      return t('admin.service_settings.error_email_host_lookup', {}, 'The SMTP host could not be resolved. Check the SMTP server domain.');
    }
    return t('admin.service_settings.error_email_delivery_failed', {}, 'Test email failed. Check the SMTP host, port, authentication, and encryption mode.');
  }
  if (errorCode === 'service_settings.email_tls_mode_invalid') {
    return t('admin.service_settings.error_tls_mode_invalid', {}, 'SMTP 加密方式不能同时启用 SSL 和 STARTTLS。465 端口通常只使用 SSL，587 端口通常只使用 STARTTLS。');
  }
  if (errorCode === 'service_settings.email_password_required') {
    return t(
      'admin.service_settings.error_email_password_required',
      {},
      '已有 SMTP 密码密文无法用当前运行时密钥读取。请重新输入 SMTP 密码或应用专用授权码并保存。'
    );
  }
  if (errorCode === 'service_settings.email_username_required') {
    return t('admin.service_settings.error_email_username_required', {}, 'SMTP username is required when an SMTP password is set.');
  }
  if (errorCode === 'service_settings.email_smtp_host_required') {
    return t('admin.service_settings.error_email_smtp_host_required', {}, 'Enter an SMTP server.');
  }
  if (errorCode === 'service_settings.email_from_email_invalid') {
    return t('admin.service_settings.error_email_from_invalid', {}, 'Enter a valid sender email address.');
  }
  if (errorCode === 'service_settings.alipay_private_key_required') {
    return t('admin.service_settings.error_alipay_private_key_required', {}, '请输入支付宝应用私钥。');
  }
  if (errorCode === 'service_settings.alipay_public_key_required') {
    return t('admin.service_settings.error_alipay_public_key_required', {}, '请输入支付宝公钥。');
  }
  if (errorCode === 'service_settings.alipay_notify_url_invalid') {
    return t('admin.service_settings.error_alipay_notify_url_invalid', {}, '支付宝异步通知地址必须来自门户基础地址，并使用 /open/payments/alipay/notify。');
  }
  if (errorCode === 'service_settings.alipay_return_url_invalid') {
    return t('admin.service_settings.error_alipay_return_url_invalid', {}, '支付宝同步返回地址必须来自门户基础地址，并使用 /open/payments/alipay/return。');
  }
  if (errorCode === 'service_settings.alipay_config_invalid') {
    if (/Could not deserialize key data|ASN\.1|unsupported key type|incorrect format/i.test(rawMessage)) {
      return t('admin.service_settings.error_alipay_key_format', {}, '支付宝密钥格式无效。应用私钥请填写应用私钥，支付宝公钥请填写支付宝开放平台提供的支付宝公钥；支持 PEM 格式或裸 Base64 内容。');
    }
    return t('admin.service_settings.error_alipay_config_invalid', {}, '支付宝配置检查失败。请检查 App ID、应用私钥、支付宝公钥。');
  }
  return resolveUiErrorMessage(rawMessage, fallback);
}

function serviceSettingsRequestErrorMessage(
  error: unknown,
  fallback: string,
  t: Translator
): string {
  if (!(error instanceof ApiError)) {
    return resolveUiErrorMessage(error, fallback);
  }

  const message = serviceSettingsErrorDetail(error.errorCode, error.message, fallback, t);
  if (error.errorCode.startsWith('service_settings.')) {
    return error.statusCode >= 500
      ? t('admin.service_settings.error_http_suffix', { message, status: String(error.statusCode) }, '{{message}} (HTTP {{status}}).')
      : message;
  }
  if (error.errorCode.startsWith('proxy.') || error.statusCode === 502 || error.statusCode === 503 || error.statusCode === 504) {
    return t('admin.service_settings.error_upstream_unavailable', { status: String(error.statusCode) }, 'The service or session upstream is temporarily unavailable (HTTP {{status}}). Retry later; this does not establish a configuration failure.');
  }
  if (error.statusCode >= 500) {
    return t('admin.service_settings.error_http_migration_hint', { message, status: String(error.statusCode) }, '{{message}}（HTTP {{status}}）。请确认数据库迁移已执行，并查看 API 日志。');
  }
  return message;
}

function settingTone(status: SettingStatus): 'ready' | 'attention' | 'neutral' | 'error' {
  if (status === 'ready') return 'ready';
  if (status === 'error') return 'error';
  if (status === 'missing_config') return 'attention';
  return 'neutral';
}

export default function AdminServiceSettingsPage() {
  const { t, locale } = useLocale();
  const translatorRef = useRef(t);
  useEffect(() => { translatorRef.current = t; }, [t]);
  const searchParams = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();
  const { success: showSuccessToast } = useToast();
  const [activeTab, setActiveTab] = useState<ServiceSettingsTab>(() => {
    if (typeof window === 'undefined') return 'portal';
    return serviceSettingsTabFromQuery(new URLSearchParams(window.location.search).get('tab'));
  });
  const [validatedFields, setValidatedFields] = useState<Record<string, boolean>>({});
  const [validationAttempted, setValidationAttempted] = useState(false);
  const [editingField, setEditingField] = useState('');
  const [pendingTab, setPendingTab] = useState<ServiceSettingsTab | null>(null);
  const [pendingNavigationHref, setPendingNavigationHref] = useState('');
  const [providerBudgetDisableConfirmOpen, setProviderBudgetDisableConfirmOpen] = useState(false);
  const [data, setData] = useState<NormalizedServiceSettingsData | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState('');
  const operationRef = useRef(false);
  const [snapshotCurrent, setSnapshotCurrent] = useState(false);
  const [pendingReadMessage, setPendingReadMessage] = useState('');
  const preserveDraftOnReadRef = useRef(false);
  const [writeRecoveryNotice, setWriteRecoveryNotice] = useState(false);
  const [providerBudgetRuntimeUnavailable, setProviderBudgetRuntimeUnavailable] = useState(false);
  const [providerBudgetRuntimeLoading, setProviderBudgetRuntimeLoading] = useState(false);
  const providerBudgetRuntimeReadActive = useRef(false);
  const providerBudgetProtectedRef = useRef(false);
  const providerBudgetReadReadyRef = useRef(false);
  const [providerBudgetProtected, setProviderBudgetProtected] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState('');
  const previewRequestRef = useRef(0);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [emailTestRecipient, setEmailTestRecipient] = useState('');
  const [emailPreviewType, setEmailPreviewType] = useState<EmailPreviewType>('login');
  const [emailPreviewMode, setEmailPreviewMode] = useState<EmailPreviewMode>('html');
  const [emailPreview, setEmailPreview] = useState<EmailPreview | null>(null);
  const [emailConfigExpanded, setEmailConfigExpanded] = useState(false);
  const [emailPreviewOpen, setEmailPreviewOpen] = useState(false);
  const [browserPublicBaseUrl, setBrowserPublicBaseUrl] = useState('');
  const [qqCredentialRevealed, setQqCredentialRevealed] = useState(false);
  const [emailCredentialRevealed, setEmailCredentialRevealed] = useState(false);
  const [alipayPrivateKeyRevealed, setAlipayPrivateKeyRevealed] = useState(false);
  const [alipayPublicKeyRevealed, setAlipayPublicKeyRevealed] = useState(false);

  const [portalPublicForm, setPortalPublicForm] = useState<PortalPublicForm>({
    enabled: true,
    public_base_url: '',
  });
  const [registrationForm, setRegistrationForm] = useState<RegistrationForm>({
    public_registration_enabled: true,
    email_allowlist: '',
  });
  const [qqForm, setQqForm] = useState<QQForm>({
    enabled: true,
    client_id: '',
    client_secret: '',
  });
  const [emailForm, setEmailForm] = useState<EmailForm>({
    enabled: true,
    smtp_host: '',
    smtp_port: SMTP_PORT_FALLBACK,
    smtp_username: '',
    smtp_username_same_as_from_email: false,
    smtp_password: '',
    smtp_use_ssl: true,
    smtp_use_starttls: false,
    smtp_timeout_seconds: SMTP_TIMEOUT_FALLBACK,
    from_email: '',
    from_name: '',
    reply_to: '',
  });
  const [alipayForm, setAlipayForm] = useState<AlipayForm>({
    enabled: false,
    app_id: '',
    notify_url: '',
    return_url: '',
    private_key: '',
    public_key: '',
  });
  const [siteRelinkPolicyForm, setSiteRelinkPolicyForm] = useState<SiteRelinkPolicyForm>({
    enabled: true,
    cooldown_days: RELINK_DAYS_FALLBACK,
  });
  const [accountingFxForm, setAccountingFxForm] = useState<AccountingFxForm>({
    usd_cny_rate: '7.200000',
    effective_date: '2026-07-01',
    source: 'operator_approved',
    note: '',
  });
  const [platformPreferencesForm, setPlatformPreferencesForm] = useState<PlatformPreferencesForm>({
    timezone: 'Asia/Shanghai',
  });
  const [providerBudgetForm, setProviderBudgetForm] = useState<ProviderBudgetForm>(buildProviderBudgetForm);
  const [providerBudgetAddOpen, setProviderBudgetAddOpen] = useState(false);
  const [providerBudgetAddForm, setProviderBudgetAddForm] = useState<ProviderBudgetProviderForm>(newProviderBudgetRow);
  const [providerBudgetAddError, setProviderBudgetAddError] = useState('');
  const [savedForms, setSavedForms] = useState<SavedServiceSettingsForms | null>(null);
  const savedFormsRef = useRef<SavedServiceSettingsForms | null>(null);
  const settingsMountedRef = useRef(false);
  const settingsRequestActiveRef = useRef(false);
  const settingsRequestSequenceRef = useRef(0);

  useEffect(() => {
    if (!notice) {
      return;
    }
    showSuccessToast(
      notice,
      t('admin.service_settings.operation_completed_title', {}, 'Service setting updated')
    );
    setNotice('');
  }, [notice, showSuccessToast, t]);

  const protectProviderBudget = useCallback(() => {
    // Never re-arm a pre-cutover USD draft in the same page, even if a later
    // response looks legacy again. A new page starts from a fresh baseline.
    providerBudgetProtectedRef.current = true;
    setProviderBudgetProtected(true);
    setProviderBudgetDisableConfirmOpen(false);
    setProviderBudgetAddOpen(false);
  }, []);

  const applyProviderBudgetRead = useCallback((projection: ReturnType<typeof projectServiceSettingsForms>) => {
    if (!projection.providerBudgetLegacyWriteAllowed) protectProviderBudget();
    const unavailable = projection.providerBudgetRuntimeUnavailable
      || (providerBudgetProtectedRef.current && projection.providerBudgetLegacyWriteAllowed);
    providerBudgetReadReadyRef.current = !unavailable && !providerBudgetProtectedRef.current;
    setProviderBudgetRuntimeUnavailable(unavailable);
  }, [protectProviderBudget]);

  const loadSettings = useCallback(async function loadSettings() {
    if (settingsRequestActiveRef.current) return false;
    const t = translatorRef.current;
    const requestSequence = settingsRequestSequenceRef.current + 1;
    settingsRequestSequenceRef.current = requestSequence;
    settingsRequestActiveRef.current = true;
    setLoading(true);
    setError('');
    try {
      const nextData = (await serviceSettingsClient.request<ServiceSettingsData>(
        '/api/admin/service-settings'
      )).data;
      if (!nextData?.settings) {
        throw new Error(t('admin.service_settings.invalid_response', {}, 'Service settings response is invalid.'));
      }
      if (!settingsMountedRef.current || settingsRequestSequenceRef.current !== requestSequence) {
        return false;
      }
      const projection = projectServiceSettingsForms(nextData);
      const preserveDraft = preserveDraftOnReadRef.current;
      setData(projection.data);
      setSnapshotCurrent(true);
      setPendingReadMessage('');
      applyProviderBudgetRead(projection);
      const nextSavedForms = projection.savedForms;
      if (providerBudgetProtectedRef.current && savedFormsRef.current) {
        nextSavedForms.providerBudget = savedFormsRef.current.providerBudget;
      }
      savedFormsRef.current = nextSavedForms;
      setSavedForms(nextSavedForms);
      if (!preserveDraft) {
        setValidatedFields({});
        setValidationAttempted(false);
        setEmailConfigExpanded(projection.emailConfigExpanded);
        setPortalPublicForm(nextSavedForms.portal);
        setQqForm(nextSavedForms.qq);
        setRegistrationForm(nextSavedForms.registration);
        setEmailForm(nextSavedForms.email);
        setAlipayForm(nextSavedForms.payment);
        setAccountingFxForm(nextSavedForms.accounting);
        setSiteRelinkPolicyForm(nextSavedForms.siteRelink);
        setPlatformPreferencesForm(nextSavedForms.platformPreferences);
        if (!providerBudgetProtectedRef.current) setProviderBudgetForm(nextSavedForms.providerBudget);
        setQqCredentialRevealed(false);
        setEmailCredentialRevealed(false);
        setAlipayPrivateKeyRevealed(false);
        setAlipayPublicKeyRevealed(false);
      }
      preserveDraftOnReadRef.current = false;
      return true;
    } catch (loadError) {
      if (settingsMountedRef.current && settingsRequestSequenceRef.current === requestSequence) {
        setSnapshotCurrent(false);
        setError(serviceSettingsRequestErrorMessage(loadError, t('admin.service_settings.load_failed', {}, 'Failed to load service settings.'), t));
      }
      return false;
    } finally {
      if (settingsRequestSequenceRef.current === requestSequence) {
        settingsRequestActiveRef.current = false;
        if (settingsMountedRef.current) {
          setLoading(false);
        }
      }
    }
  }, [applyProviderBudgetRead]);

  async function loadProviderBudgetRuntime(recoveringWrite = false) {
    if ((!recoveringWrite && operationRef.current) || settingsRequestActiveRef.current || providerBudgetRuntimeReadActive.current) return false;
    providerBudgetRuntimeReadActive.current = true;
    const sequence = settingsRequestSequenceRef.current;
    setProviderBudgetRuntimeLoading(true);
    try {
      const response = await serviceSettingsClient.request<ServiceSettingsData>('/api/admin/service-settings');
      const projection = projectServiceSettingsForms(response.data);
      if (!settingsMountedRef.current || settingsRequestSequenceRef.current !== sequence) return false;
      applyProviderBudgetRead(projection);
      setData((current) => current ? { ...current, settings: { ...current.settings,
        provider_budget: projection.data.settings.provider_budget,
      } } : current);
      const previous = savedFormsRef.current;
      if (!providerBudgetProtectedRef.current && previous) {
        const next = { ...previous, providerBudget: projection.savedForms.providerBudget };
        savedFormsRef.current = next;
        setSavedForms(next);
        setProviderBudgetForm((draft) => JSON.stringify(draft) === JSON.stringify(previous.providerBudget)
          ? next.providerBudget : draft);
      }
      return providerBudgetReadReadyRef.current;
    } catch {
      if (settingsMountedRef.current && settingsRequestSequenceRef.current === sequence) {
        providerBudgetReadReadyRef.current = false;
        setProviderBudgetRuntimeUnavailable(true);
      }
      return false;
    } finally {
      providerBudgetRuntimeReadActive.current = false;
      if (settingsMountedRef.current) setProviderBudgetRuntimeLoading(false);
    }
  }

  useEffect(() => {
    settingsMountedRef.current = true;
    void loadSettings();
    return () => {
      settingsMountedRef.current = false;
    };
  }, [loadSettings]);

  useEffect(() => {
    setBrowserPublicBaseUrl(inferBrowserPublicBaseUrl());
  }, []);

  const budgetRuntime = data?.settings.provider_budget.runtime;
  const budgetIssues = budgetRuntime?.configuration_issues ?? [];
  const budgetMissing = (budgetRuntime?.missing_provider_ids ?? [])
    .filter((id) => !budgetIssues.some((issue) => issue.provider_id === id));
  const budgetHasConfigIssues = budgetIssues.length > 0 || budgetMissing.length > 0;
  const budgetStatus = providerBudgetRuntimeUnavailable ? 'unknown'
    : data?.settings.provider_budget.status === 'error' ? 'error'
      : budgetRuntime?.status ?? data?.settings.provider_budget.status ?? 'unknown';

  const metrics = useMemo(() => {
    if (!data || !snapshotCurrent) return [];
    const groups = [
      ['portal_public', t('admin.service_settings.metric_public_url', {}, 'Public URL')],
      ['qq_login', t('admin.service_settings.metric_qq_login', {}, 'QQ login')],
      ['portal_email', t('admin.service_settings.metric_email', {}, 'Email delivery')],
      ['alipay_payment', t('admin.service_settings.metric_payment', {}, 'Payment')],
      ['accounting_fx', t('admin.service_settings.metric_accounting_fx', {}, 'Accounting FX')],
      ['site_relink_policy', t('admin.service_settings.metric_site_relink', {}, 'Site relink')],
      ['provider_budget', t('admin.service_settings.metric_provider_budget', {}, 'AI budget')],
    ] as const;
    const attention = groups.filter(([id]) => {
      if (id === 'provider_budget') return budgetHasConfigIssues || ['unknown', 'error', 'missing_config', 'exceeded'].includes(budgetStatus);
      const status = data.settings[id].status;
      return status !== 'ready' && status !== 'disabled';
    });
    return attention.length ? [{
      label: t('admin.service_settings.needs_attention', {}, 'Needs attention'),
      value: `${attention.length} · ${attention.map(([, label]) => label).join(' · ')}`,
      toneClassName: 'text-amber-700 dark:text-amber-300',
      size: 'compact' as const,
    }] : [];
  }, [budgetHasConfigIssues, budgetStatus, data, snapshotCurrent, t]);

  const qqRedirectUri = useMemo(() => {
    return buildQqRedirectUri(portalPublicForm.public_base_url);
  }, [portalPublicForm.public_base_url]);

  const savedPortalPublicBaseUrl = portalPublicForm.public_base_url.trim();
  const effectivePortalPublicBaseUrl = savedPortalPublicBaseUrl || browserPublicBaseUrl;

  const defaultAlipayNotifyUrl = useMemo(() => {
    return buildAlipayNotifyUrl(savedPortalPublicBaseUrl);
  }, [savedPortalPublicBaseUrl]);

  const defaultAlipayReturnUrl = useMemo(() => {
    return buildAlipayReturnUrl(savedPortalPublicBaseUrl);
  }, [savedPortalPublicBaseUrl]);

  const resolvedAlipayNotifyUrl = alipayForm.notify_url || defaultAlipayNotifyUrl;
  const resolvedAlipayReturnUrl = alipayForm.return_url || defaultAlipayReturnUrl;

  async function copyQqRedirectUri() {
    if (!qqRedirectUri) {
      setError(t('admin.service_settings.public_base_url_required', {}, 'Enter a valid public base URL first.'));
      setNotice('');
      return;
    }
    try {
      await navigator.clipboard.writeText(qqRedirectUri);
      setError('');
      setNotice(t('admin.service_settings.qq_redirect_copied', {}, 'QQ 回调地址已复制。'));
    } catch {
      setError(t('admin.service_settings.copy_failed', {}, 'This browser could not copy automatically. Copy the redirect URL manually.'));
      setNotice('');
    }
  }

  async function copyText(value: string, successMessage: string) {
    if (!value) {
      setError(t('admin.service_settings.copy_empty', {}, 'Nothing to copy yet.'));
      setNotice('');
      return;
    }
    try {
      await navigator.clipboard.writeText(value);
      setError('');
      setNotice(successMessage);
    } catch {
      setError(t('admin.service_settings.copy_failed', {}, 'This browser could not copy automatically. Copy the value manually.'));
      setNotice('');
    }
  }

  async function writeJson(
    path: string,
    method: 'PATCH' | 'POST',
    body: Record<string, unknown>
  ): Promise<unknown> {
    return (await serviceSettingsClient.request<unknown>(path, {
      method,
      body,
    })).data;
  }

  async function saveJson(
    path: string,
    body: Record<string, unknown>,
    savingKey: string,
    successMessage: string
  ) {
    if (operationRef.current || settingsRequestActiveRef.current || !snapshotCurrent || loading) return;
    operationRef.current = true;
    setSaving(savingKey);
    setError('');
    setNotice('');
    setWriteRecoveryNotice(false);
    try {
      const result = await writeJson(path, 'PATCH', body);
      assertServiceSetting(result);
      const confirmed = await loadSettings();
      if (confirmed) setNotice(successMessage);
      else setPendingReadMessage(t('admin.service_settings.saved_read_failed', {}, 'Settings saved, but the latest state could not be read. Retry the read; do not save again.'));
    } catch (saveError) {
      if (savingKey === 'provider-budget' && saveError instanceof ApiError && saveError.statusCode === 409
        && saveError.errorCode === 'service_settings.provider_budget_cny_protected') {
        protectProviderBudget();
        providerBudgetReadReadyRef.current = false;
        setProviderBudgetRuntimeUnavailable(true);
        await loadProviderBudgetRuntime(true);
      } else if (adminWriteOutcomeUnknown(saveError)) {
        preserveDraftOnReadRef.current = true;
        setSnapshotCurrent(false);
        setWriteRecoveryNotice(true);
        setPendingReadMessage(t('admin.service_settings.write_unknown', {}, 'The save result is unknown. Your draft is retained and writes are paused until the latest settings can be read. Recovery only reads; it does not save again.'));
        await loadSettings();
      } else {
        setError(serviceSettingsRequestErrorMessage(saveError, t('admin.service_settings.save_failed', {}, 'Failed to save service settings.'), t));
      }
    } finally {
      operationRef.current = false;
      setSaving('');
    }
  }

  async function postJson(
    path: string,
    body: Record<string, unknown>,
    savingKey: string,
    successMessage: string
  ) {
    if (operationRef.current || !snapshotCurrent || loading || activeGroupDirty) return;
    operationRef.current = true;
    setSaving(savingKey);
    setError('');
    setNotice('');
    try {
      await writeJson(path, 'POST', body);
      const confirmed = await loadSettings();
      if (confirmed) setNotice(successMessage);
      else setPendingReadMessage(t('admin.service_settings.tested_read_failed', {}, 'The test completed, but the latest state could not be read. Retry the read; do not repeat the test.'));
    } catch (testError) {
      // Tests persist their result on the server, including failures.
      await loadSettings();
      setError(serviceSettingsRequestErrorMessage(testError, t('admin.service_settings.test_failed', {}, 'Failed to test service settings.'), t));
    } finally {
      operationRef.current = false;
      setSaving('');
    }
  }

  async function loadEmailPreview(type: EmailPreviewType = emailPreviewType) {
    if (previewLoading || operationRef.current) return;
    const requestId = ++previewRequestRef.current;
    setPreviewLoading(true);
    setPreviewError('');
    setEmailPreview(null);
    try {
      const preview = (await serviceSettingsClient.request<EmailPreview>(
        '/api/admin/service-settings/email/preview',
        {
          method: 'POST',
          body: {
            preview_type: type,
            locale,
            from_name: emailForm.from_name,
            from_email: emailForm.from_email,
          },
        }
      )).data;
      if (!preview?.html || !preview.subject) {
        throw new Error(t('admin.service_settings.email_preview_invalid', {}, 'Email preview response is invalid.'));
      }
      if (requestId !== previewRequestRef.current) return;
      setEmailPreview(preview);
      setNotice('');
    } catch (previewError) {
      if (requestId !== previewRequestRef.current) return;
      setEmailPreview(null);
      setPreviewError(serviceSettingsRequestErrorMessage(previewError, t('admin.service_settings.email_preview_failed', {}, 'Failed to load email preview.'), t));
    } finally {
      if (requestId === previewRequestRef.current) setPreviewLoading(false);
    }
  }

  function closeEmailPreview() {
    previewRequestRef.current += 1;
    setPreviewLoading(false);
    setEmailPreviewOpen(false);
  }

  function openEmailPreviewDrawer() {
    setEmailPreviewOpen(true);
    void loadEmailPreview();
  }

  function submitRegistration(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (activeValidationIssues.length > 0) {
      setValidationAttempted(true);
      setEditingField('');
      return;
    }
    void saveJson('/api/admin/service-settings/portal-registration', {
      public_registration_enabled: registrationForm.public_registration_enabled,
      email_allowlist: registrationForm.email_allowlist.split('\n').map((email) => email.trim()).filter(Boolean),
    }, 'portal-registration', t('admin.service_settings.registration_saved', {}, 'Registration policy saved.'));
  }

  function submitPortalPublic(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (activeValidationIssues.length > 0) {
      setValidationAttempted(true);
      setEditingField('');
      return;
    }
    void saveJson(
      '/api/admin/service-settings/portal-public',
      portalPublicForm,
      'portal-public',
      t('admin.service_settings.public_url_saved', {}, 'Public URL saved.')
    );
  }

  function submitSiteRelinkPolicy(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (activeValidationIssues.length > 0) {
      setValidationAttempted(true);
      setEditingField('');
      return;
    }
    void saveJson(
      '/api/admin/service-settings/site-relink-policy',
      {
        enabled: siteRelinkPolicyForm.enabled,
        cooldown_days: Number(siteRelinkPolicyForm.cooldown_days),
      },
      'site-relink-policy',
      t(
        'admin.service_settings.site_relink_saved',
        {},
        'Site relink policy saved.'
      )
    );
  }

  function submitPlatformPreferences(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (activeValidationIssues.length > 0) {
      setValidationAttempted(true);
      setEditingField('');
      return;
    }
    void saveJson(
      '/api/admin/service-settings/platform-preferences',
      { timezone: platformPreferencesForm.timezone },
      'platform-preferences',
      t('admin.service_settings.platform_preferences_saved', {}, 'Platform preferences saved.')
    );
  }

  function submitAccountingFx(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (activeValidationIssues.length > 0) {
      setValidationAttempted(true);
      setEditingField('');
      return;
    }
    void saveJson(
      '/api/admin/service-settings/accounting-fx',
      {
        usd_cny_rate: Number(accountingFxForm.usd_cny_rate),
        effective_at: `${accountingFxForm.effective_date}T00:00:00Z`,
        source: accountingFxForm.source,
        note: accountingFxForm.note,
      },
      'accounting-fx',
      t('admin.service_settings.accounting_fx_saved', {}, 'Accounting FX rate saved.')
    );
  }

  function canWriteLegacyBudget() {
    return providerBudgetReadReadyRef.current && !providerBudgetProtectedRef.current
      && !providerBudgetRuntimeReadActive.current && !settingsRequestActiveRef.current
      && !operationRef.current && snapshotCurrent && !loading;
  }

  function addProviderBudgetRow() {
    if (!canWriteLegacyBudget()) return;
    setProviderBudgetAddForm(newProviderBudgetRow(
      `provider-budget-row-new-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    ));
    setProviderBudgetAddError('');
    setProviderBudgetAddOpen(true);
  }

  function closeProviderBudgetAdd() {
    setProviderBudgetAddOpen(false);
    setProviderBudgetAddError('');
  }

  function submitProviderBudgetAdd(_formData: FormData) {
    if (!canWriteLegacyBudget()) return;
    const providerId = providerBudgetAddForm.provider_id.trim();
    if (!providerId) {
      setProviderBudgetAddError(t('admin.service_settings.provider_budget_add_provider_required', {}, 'Select a supplier before adding it.'));
      return;
    }
    if (providerBudgetForm.providers.some((provider) => provider.provider_id.trim() === providerId)) {
      setProviderBudgetAddError(t('admin.service_settings.provider_budget_add_duplicate', {}, 'This supplier already has a budget row.'));
      return;
    }
    const issues = [providerBudgetAddForm.daily_usd, providerBudgetAddForm.monthly_usd]
      .map((raw) => budgetLimitIssue(raw, providerBudgetAddForm.account_class));
    if (issues.includes('invalid')) {
      setProviderBudgetAddError(t('admin.service_settings.provider_budget_add_limits_invalid', {}, 'Enter non-negative daily and monthly estimated limits.'));
      return;
    }
    if (issues.includes('paid-zero')) {
      setProviderBudgetAddError(t('admin.service_settings.provider_budget_add_paid_limits_invalid', {}, 'Paid suppliers need positive daily and monthly estimated limits.'));
      return;
    }
    setProviderBudgetForm((current) => ({
      ...current,
      providers: [...current.providers, { ...providerBudgetAddForm, provider_id: providerId }],
    }));
    closeProviderBudgetAdd();
  }

  function updateProviderBudgetRow(
    index: number,
    patch: Partial<ProviderBudgetProviderForm>,
  ) {
    setProviderBudgetForm((current) => ({
      ...current,
      providers: current.providers.map((provider, providerIndex) => (
        providerIndex === index ? { ...provider, ...patch } : provider
      )),
    }));
  }

  function removeProviderBudgetRow(index: number) {
    setProviderBudgetForm((current) => ({
      ...current,
      providers: current.providers.filter((_, providerIndex) => providerIndex !== index),
    }));
  }

  function saveProviderBudget() {
    if (!canWriteLegacyBudget()) return;
    void saveJson(
      '/api/admin/service-settings/provider-account-spend-budget',
      {
        enabled: providerBudgetForm.enabled,
        warning_ratio: Number(providerBudgetForm.warning_ratio) / 100,
        conservative_unpriced_cost_usd: Number(providerBudgetForm.conservative_unpriced_cost_usd),
        require_provider_configuration: providerBudgetForm.require_provider_configuration,
        providers: providerBudgetForm.providers.map((provider) => ({
          provider_id: provider.provider_id.trim(),
          account_class: provider.account_class,
          daily_usd: Number(provider.daily_usd),
          monthly_usd: Number(provider.monthly_usd),
        })),
      },
      'provider-budget',
      t('admin.service_settings.provider_budget_saved', {}, 'Estimated AI budget saved.')
    );
  }

  function submitProviderBudget(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canWriteLegacyBudget()) return;
    if (activeValidationIssues.length > 0) {
      setValidationAttempted(true);
      setEditingField('');
      return;
    }
    if (savedForms?.providerBudget.enabled && !providerBudgetForm.enabled) {
      setProviderBudgetDisableConfirmOpen(true);
      return;
    }
    saveProviderBudget();
  }

  function submitQq(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (activeValidationIssues.length > 0) {
      setValidationAttempted(true);
      setEditingField('');
      return;
    }
    if (!qqRedirectUri) {
      setNotice('');
      setError(t('admin.service_settings.qq_redirect_requires_public_url', {}, 'Enter a valid public base URL first. The QQ redirect URL is generated automatically.'));
      return;
    }
    const payload: Record<string, unknown> = {
      enabled: qqForm.enabled,
      client_id: qqForm.client_id,
      redirect_uri: qqRedirectUri,
      scope: 'get_user_info',
      timeout_seconds: 10,
    };
    if (qqForm.client_secret) {
      payload.client_secret = qqForm.client_secret;
    }
    void saveJson('/api/admin/service-settings/qq-login', payload, 'qq-login', t('admin.service_settings.qq_saved', {}, 'QQ login settings saved.'));
  }

  function submitEmail(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (activeValidationIssues.length > 0) {
      setValidationAttempted(true);
      setEditingField('');
      return;
    }
    if (emailForm.smtp_use_ssl && emailForm.smtp_use_starttls) {
      setNotice('');
      setError(t('admin.service_settings.error_tls_mode_invalid', {}, 'SSL and STARTTLS cannot be enabled at the same time. Port 465 usually uses SSL only; port 587 usually uses STARTTLS only.'));
      return;
    }
    const payload: Record<string, unknown> = {
      enabled: emailForm.enabled,
      smtp_host: emailForm.smtp_host,
      smtp_port: Number(emailForm.smtp_port || SMTP_PORT_FALLBACK),
      smtp_username: emailForm.smtp_username_same_as_from_email
        ? emailForm.from_email
        : emailForm.smtp_username,
      smtp_use_ssl: emailForm.smtp_use_ssl,
      smtp_use_starttls: emailForm.smtp_use_starttls,
      smtp_timeout_seconds: Number(emailForm.smtp_timeout_seconds || SMTP_TIMEOUT_FALLBACK),
      from_email: emailForm.from_email,
      from_name: emailForm.from_name,
      reply_to: emailForm.reply_to,
    };
    if (emailForm.smtp_password) {
      payload.smtp_password = emailForm.smtp_password;
    }
    void saveJson('/api/admin/service-settings/email', payload, 'email', t('admin.service_settings.email_saved', {}, 'Email settings saved.'));
  }

  async function submitAlipay(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (activeValidationIssues.length > 0) {
      setValidationAttempted(true);
      setEditingField('');
      return;
    }
    const alipayPublicBaseUrl = savedPortalPublicBaseUrl;
    const nextAlipayNotifyUrl = alipayForm.notify_url || buildAlipayNotifyUrl(alipayPublicBaseUrl);
    const nextAlipayReturnUrl = alipayForm.return_url || buildAlipayReturnUrl(alipayPublicBaseUrl);
    if (alipayForm.enabled && !savedPortalPublicBaseUrl) {
      setNotice('');
      setError(t('admin.service_settings.alipay_requires_saved_public_url', {}, '请先显式保存门户公网基础地址，再启用支付宝支付。系统不会使用当前浏览器地址作为支付回调地址。'));
      return;
    }
    const payload: Record<string, unknown> = {
      enabled: alipayForm.enabled,
      app_id: alipayForm.app_id,
      notify_url: nextAlipayNotifyUrl,
      return_url: nextAlipayReturnUrl,
    };
    if (alipayForm.private_key) {
      payload.private_key = alipayForm.private_key;
    }
    if (alipayForm.public_key) {
      payload.public_key = alipayForm.public_key;
    }
    await saveJson('/api/admin/service-settings/alipay-payment', payload, 'alipay-payment', t('admin.service_settings.alipay_saved', {}, '支付宝支付配置已保存。'));
  }

  const secretConfigured = {
    qq: Boolean(data?.settings.qq_login.secrets.client_secret?.configured),
    email: Boolean(data?.settings.portal_email.secrets.smtp_password?.configured),
    alipayPrivateKey: Boolean(data?.settings.alipay_payment.secrets.private_key?.configured),
    alipayPublicKey: Boolean(data?.settings.alipay_payment.secrets.public_key?.configured),
  };
  const budgetRows = providerBudgetReadRows(data?.settings.provider_budget);

  const activeGroupDirty = (() => {
    if (!savedForms || !snapshotCurrent) return false;
    if (activeTab === 'portal') return JSON.stringify(portalPublicForm) !== JSON.stringify(savedForms.portal);
    if (activeTab === 'registration') return JSON.stringify(registrationForm) !== JSON.stringify(savedForms.registration);
    if (activeTab === 'qq') return JSON.stringify(qqForm) !== JSON.stringify(savedForms.qq);
    if (activeTab === 'email') return JSON.stringify(emailForm) !== JSON.stringify(savedForms.email);
    if (activeTab === 'site-relink') {
      return JSON.stringify(siteRelinkPolicyForm) !== JSON.stringify(savedForms.siteRelink);
    }
    if (activeTab === 'accounting') {
      return JSON.stringify(accountingFxForm) !== JSON.stringify(savedForms.accounting);
    }
    if (activeTab === 'provider-budget') {
      return !providerBudgetProtected && JSON.stringify(providerBudgetForm) !== JSON.stringify(savedForms.providerBudget);
    }
    if (activeTab === 'system') {
      return platformPreferencesForm.timezone !== savedForms.platformPreferences.timezone;
    }
    return JSON.stringify(alipayForm) !== JSON.stringify(savedForms.payment);
  })();

  const activeValidationDetails = (() => {
    const issues: Array<{ field: string; message: string }> = [];
    const addIssue = (field: string, message: string) => issues.push({ field, message });
    const replacements = activeTab === 'qq' ? [qqForm.client_secret]
      : activeTab === 'email' ? [emailForm.smtp_password]
        : activeTab === 'payment' ? [alipayForm.private_key, alipayForm.public_key] : [];
    replacements.forEach((value, index) => {
      if (value.length > 0 && !value.trim()) {
        const field = activeTab === 'qq' ? 'client_secret' : activeTab === 'email' ? 'smtp_password' : index === 0 ? 'private_key' : 'public_key';
        addIssue(field, t('admin.service_settings.validation_secret_blank', {}, 'A replacement credential cannot contain only whitespace. Cancel replacement to keep the saved credential.'));
      }
    });
    if (activeTab === 'portal') {
      try {
        const parsed = new URL(portalPublicForm.public_base_url.trim());
        if (!['http:', 'https:'].includes(parsed.protocol)) {
          throw new Error('unsupported protocol');
        }
      } catch {
        addIssue('public_base_url', t('admin.service_settings.validation_public_url', {}, 'Enter a valid HTTP or HTTPS public URL.'));
      }
    }
    if (activeTab === 'registration') {
      const emails = registrationForm.email_allowlist.split('\n').map((email) => email.trim()).filter(Boolean);
      if (emails.length > 200 || emails.some((email) => email.includes('*') || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email))) {
        addIssue('email_allowlist', t('admin.service_settings.registration_invalid', {}, 'Enter one valid email address per line, up to 200 entries.'));
      }
    }
    if (activeTab === 'qq' && qqForm.enabled) {
      if (!qqForm.client_id.trim()) {
        addIssue('client_id', t('admin.service_settings.validation_qq_app_id', {}, 'Enter the QQ App ID.'));
      }
      if (!secretConfigured.qq && !qqForm.client_secret.trim()) {
        addIssue('client_secret', t('admin.service_settings.validation_qq_secret', {}, 'Enter the QQ App Secret.'));
      }
      if (!qqRedirectUri) {
        addIssue('saved-dependency', t('admin.service_settings.validation_qq_redirect', {}, 'Save a valid Portal public URL before enabling QQ login.'));
      }
    }
    if (activeTab === 'email' && emailForm.enabled) {
      const port = Number(emailForm.smtp_port);
      const timeout = Number(emailForm.smtp_timeout_seconds);
      if (!emailForm.smtp_host.trim()) {
        addIssue('smtp_host', t('admin.service_settings.validation_email_host', {}, 'Enter the SMTP server.'));
      }
      if (!emailForm.from_email.includes('@')) {
        addIssue('from_email', t('admin.service_settings.validation_email_sender', {}, 'Enter a valid sender email address.'));
      }
      if (!Number.isInteger(port) || port <= 0 || port > 65535) {
        addIssue('smtp_port', t('admin.service_settings.validation_email_port', {}, 'Enter a valid SMTP port from 1 to 65535.'));
      }
      if (!Number.isFinite(timeout) || timeout <= 0) {
        addIssue('smtp_timeout_seconds', t('admin.service_settings.validation_email_timeout', {}, 'Enter a positive SMTP timeout.'));
      }
      if (emailForm.smtp_use_ssl && emailForm.smtp_use_starttls) {
        addIssue('saved-dependency', t('admin.service_settings.error_tls_mode_invalid', {}, 'SSL and STARTTLS cannot be enabled at the same time.'));
      }
      const username = emailForm.smtp_username_same_as_from_email
        ? emailForm.from_email.trim()
        : emailForm.smtp_username.trim();
      if (username && !secretConfigured.email && !emailForm.smtp_password.trim()) {
        addIssue('smtp_password', t('admin.service_settings.validation_email_password', {}, 'Enter the SMTP password for the configured username.'));
      }
      if (!username && emailForm.smtp_password.trim()) {
        addIssue('smtp_username', t('admin.service_settings.validation_email_username', {}, 'Enter the SMTP username before entering a password.'));
      }
    }
    if (activeTab === 'payment' && alipayForm.enabled) {
      if (!savedPortalPublicBaseUrl) {
        addIssue('saved-dependency', t('admin.service_settings.validation_payment_public_url', {}, 'Save a public URL before enabling Alipay.'));
      }
      if (!alipayForm.app_id.trim()) {
        addIssue('app_id', t('admin.service_settings.validation_payment_app_id', {}, 'Enter the Alipay App ID.'));
      }
      if (!secretConfigured.alipayPrivateKey && !alipayForm.private_key.trim()) {
        addIssue('private_key', t('admin.service_settings.validation_payment_private_key', {}, 'Enter the Alipay application private key.'));
      }
      if (!secretConfigured.alipayPublicKey && !alipayForm.public_key.trim()) {
        addIssue('public_key', t('admin.service_settings.validation_payment_public_key', {}, 'Enter the Alipay public key.'));
      }
    }
    if (activeTab === 'site-relink') {
      const cooldownDays = Number(siteRelinkPolicyForm.cooldown_days);
      if (
        !Number.isInteger(cooldownDays) ||
        cooldownDays < 90 ||
        cooldownDays > 365
      ) {
        addIssue('cooldown_days',
          t(
            'admin.service_settings.validation_site_relink_days',
            {},
            'Enter a whole number from 90 to 365 days.'
          )
        );
      }
    }
    if (activeTab === 'accounting') {
      const rate = Number(accountingFxForm.usd_cny_rate);
      if (!Number.isFinite(rate) || rate < 0.000001 || rate > 20) {
        addIssue('usd_cny_rate',
          t(
            'admin.service_settings.validation_accounting_fx_rate',
            {},
            'Enter a USD/CNY rate from 0.000001 to 20.'
          )
        );
      }
      if (!accountingFxForm.effective_date) {
        addIssue('effective_date',
          t(
            'admin.service_settings.validation_accounting_fx_date',
            {},
            'Select the accounting rate effective date.'
          )
        );
      }
      if (!accountingFxForm.source.trim()) {
        addIssue('source',
          t(
            'admin.service_settings.validation_accounting_fx_source',
            {},
            'Enter the accounting rate source.'
          )
        );
      }
    }
    if (activeTab === 'provider-budget' && !providerBudgetProtected) {
      const warningRatio = Number(providerBudgetForm.warning_ratio);
      const conservativeCost = Number(providerBudgetForm.conservative_unpriced_cost_usd);
      if (!Number.isFinite(warningRatio) || warningRatio < 1 || warningRatio > 100) {
        addIssue('warning_ratio', t('admin.service_settings.validation_provider_budget_warning_ratio', {}, '预警比例必须在 1% 到 100% 之间。'));
      }
      if (!Number.isFinite(conservativeCost) || conservativeCost < 0.000001 || conservativeCost > 1000) {
        addIssue('conservative_unpriced_cost_usd', t('admin.service_settings.validation_provider_budget_conservative_cost', {}, 'Enter a per-call reserve from 0.000001 to 1000 USD.'));
      }
      const seen = new Set<string>();
      providerBudgetForm.providers.forEach((provider) => {
        const providerId = provider.provider_id.trim();
        if (!providerId) addIssue(`provider-${provider.row_id}-provider_id`, t('admin.service_settings.validation_provider_budget_provider_id', {}, 'Select a supplier for each budget row.'));
        if (providerId) {
          if (seen.has(providerId)) addIssue(`provider-${provider.row_id}-provider_id`, t('admin.service_settings.validation_provider_budget_duplicate', {}, 'Each supplier can have only one budget row.'));
          seen.add(providerId);
        }
        for (const field of ['daily_usd', 'monthly_usd'] as const) {
          const issue = budgetLimitIssue(provider[field], provider.account_class);
          if (issue === 'invalid') {
            addIssue(`provider-${provider.row_id}-${field}`, t('admin.service_settings.validation_provider_budget_limits', {}, 'Daily and monthly estimated limits must be non-negative numbers.'));
          } else if (issue === 'paid-zero') {
            addIssue(`provider-${provider.row_id}-${field}`, t('admin.service_settings.validation_provider_budget_paid_limits', {}, 'Paid suppliers need positive daily and monthly estimated limits.'));
          }
        }
      });
      if (providerBudgetForm.enabled && providerBudgetForm.providers.length === 0) {
        addIssue('saved-dependency', t('admin.service_settings.validation_provider_budget_provider_required', {}, 'Add at least one supplier budget before enabling protection.'));
      }
    }
    if (activeTab === 'system') {
      if (!platformPreferencesForm.timezone) {
        addIssue('timezone', t('admin.service_settings.validation_platform_timezone', {}, 'Select a platform timezone.'));
      }
    }
    return issues;
  })();

  const activeValidationIssues = activeValidationDetails.map((issue) => issue.message);
  const visibleValidationIssues = Array.from(new Set(activeValidationDetails.filter(({ field }) =>
    field !== editingField && (field === 'saved-dependency' || validationAttempted || validatedFields[`${activeTab}:${field}`])
  ).map((issue) => issue.message)));

  useEffect(() => {
    setValidatedFields({});
    setValidationAttempted(false);
    setEditingField('');
  }, [activeTab]);

  function validationField(target: EventTarget) {
    return target instanceof HTMLElement ? target.closest<HTMLElement>('[data-validation-field]')?.dataset.validationField || '' : '';
  }

  function handleValidationInput(event: React.SyntheticEvent<HTMLFormElement>) {
    setEditingField(validationField(event.target));
  }

  function handleValidationBlur(event: React.FocusEvent<HTMLFormElement>) {
    const field = validationField(event.target);
    setEditingField('');
    if (field) setValidatedFields((current) => ({ ...current, [`${activeTab}:${field}`]: true }));
  }

  const restoreActiveGroup = useCallback(() => {
    const saved = savedFormsRef.current;
    if (!saved) return;
    if (activeTab === 'portal') setPortalPublicForm(saved.portal);
    if (activeTab === 'qq') setQqForm(saved.qq);
    if (activeTab === 'registration') setRegistrationForm(saved.registration);
    if (activeTab === 'email') setEmailForm(saved.email);
    if (activeTab === 'payment') setAlipayForm(saved.payment);
    if (activeTab === 'site-relink') setSiteRelinkPolicyForm(saved.siteRelink);
    if (activeTab === 'accounting') setAccountingFxForm(saved.accounting);
    if (activeTab === 'system') setPlatformPreferencesForm(saved.platformPreferences);
    if (activeTab === 'provider-budget') setProviderBudgetForm(saved.providerBudget);
    if (activeTab === 'qq') setQqCredentialRevealed(false);
    if (activeTab === 'email') setEmailCredentialRevealed(false);
    if (activeTab === 'payment') {
      setAlipayPrivateKeyRevealed(false);
      setAlipayPublicKeyRevealed(false);
    }
    setError('');
    setWriteRecoveryNotice(false);
    setValidatedFields({});
    setValidationAttempted(false);
  }, [activeTab]);

  function requestTabChange(nextTab: ServiceSettingsTab) {
    if (nextTab === activeTab || operationRef.current || loading || !snapshotCurrent) return;
    if (activeGroupDirty) {
      setPendingTab(nextTab);
      return;
    }
    setError('');
    persistServiceSettingsTab(pathname, nextTab);
  }

  useEffect(() => {
    const requested = serviceSettingsTabFromQuery(searchParams.get('tab'));
    if (requested === activeTab) return;
    if (activeGroupDirty || operationRef.current) {
      const params = new URLSearchParams(window.location.search);
      params.set('tab', activeTab);
      window.history.replaceState(null, '', `${pathname}?${params.toString()}`);
      if (!operationRef.current) setPendingTab(requested);
    } else {
      setError('');
      setActiveTab(requested);
    }
  }, [searchParams, activeTab, activeGroupDirty, pathname]);

  const { confirmNavigation, cancelNavigation } = useAdminNavigationGuard(
    activeGroupDirty, setPendingNavigationHref, (href) => router.push(href),
  );

  const emailSetting = data?.settings.portal_email;
  const emailStatus = emailSetting?.status || 'missing_config';
  const emailServerSummary = emailForm.smtp_host
    ? `${emailForm.smtp_host}:${emailForm.smtp_port || SMTP_PORT_FALLBACK}`
    : t('admin.service_settings.email_summary_not_configured', {}, 'Not configured');
  const emailSenderSummary = emailForm.from_email
    ? `${emailForm.from_name || 'Npcink AI Cloud'} <${emailForm.from_email}>`
    : t('admin.service_settings.email_summary_not_configured', {}, 'Not configured');
  const emailEncryptionSummary = emailForm.smtp_use_ssl
    ? 'SSL'
    : emailForm.smtp_use_starttls
      ? 'STARTTLS'
      : t('admin.service_settings.email_summary_no_encryption', {}, 'None');
  const emailLastTestedSummary = emailSetting?.last_tested_at
    ? emailSetting.last_tested_at
    : t('admin.service_settings.email_summary_never_tested', {}, 'Never tested');
  const tabs: Array<{
    id: ServiceSettingsTab;
    label: string;
    description: string;
    tone: 'ready' | 'attention' | 'neutral' | 'error';
  }> = [
    {
      id: 'portal',
      label: t('admin.service_settings.tab_portal', {}, '门户地址'),
      description: activeTab === 'portal' && activeGroupDirty
        ? t('admin.service_settings.unsaved_short', {}, 'Unsaved')
        : statusLabel(data?.settings.portal_public.status || 'missing_config', t),
      tone: activeTab === 'portal' && activeGroupDirty
        ? 'attention'
        : settingTone(data?.settings.portal_public.status || 'missing_config'),
    },
    {
      id: 'registration',
      label: t('admin.service_settings.tab_registration', {}, '注册准入'),
      description: activeTab === 'registration' && activeGroupDirty
        ? t('admin.service_settings.unsaved_short', {}, 'Unsaved')
        : data?.settings.portal_registration?.status === 'error'
          ? statusLabel('error', t)
          : savedForms?.registration.public_registration_enabled
            ? t('admin.service_settings.registration_open', {}, 'Open registration')
            : t('admin.service_settings.registration_restricted', {}, 'Email allowlist only'),
      tone: activeTab === 'registration' && activeGroupDirty ? 'attention'
        : data?.settings.portal_registration?.status === 'error' ? 'error' : 'neutral',
    },
    {
      id: 'qq',
      label: t('admin.service_settings.tab_qq', {}, 'QQ 登录'),
      description: activeTab === 'qq' && activeGroupDirty
        ? t('admin.service_settings.unsaved_short', {}, 'Unsaved')
        : statusLabel(data?.settings.qq_login.status || 'missing_config', t),
      tone: activeTab === 'qq' && activeGroupDirty
        ? 'attention'
        : settingTone(data?.settings.qq_login.status || 'missing_config'),
    },
    {
      id: 'email',
      label: t('admin.service_settings.tab_email', {}, '邮件配置'),
      description: activeTab === 'email' && activeGroupDirty
        ? t('admin.service_settings.unsaved_short', {}, 'Unsaved')
        : statusLabel(data?.settings.portal_email.status || 'missing_config', t),
      tone: activeTab === 'email' && activeGroupDirty
        ? 'attention'
        : settingTone(data?.settings.portal_email.status || 'missing_config'),
    },
    {
      id: 'payment',
      label: t('admin.service_settings.tab_payment', {}, '支付配置'),
      description: activeTab === 'payment' && activeGroupDirty
        ? t('admin.service_settings.unsaved_short', {}, 'Unsaved')
        : statusLabel(data?.settings.alipay_payment.status || 'missing_config', t),
      tone: activeTab === 'payment' && activeGroupDirty
        ? 'attention'
        : settingTone(data?.settings.alipay_payment.status || 'missing_config'),
    },
    {
      id: 'accounting',
      label: t('admin.service_settings.tab_accounting', {}, '成本核算'),
      description: activeTab === 'accounting' && activeGroupDirty
        ? t('admin.service_settings.unsaved_short', {}, 'Unsaved')
        : statusLabel(data?.settings.accounting_fx.status || 'missing_config', t),
      tone: activeTab === 'accounting' && activeGroupDirty
        ? 'attention'
        : settingTone(data?.settings.accounting_fx.status || 'missing_config'),
    },
    {
      id: 'provider-budget',
      label: t('admin.service_settings.tab_provider_budget', {}, 'AI 估算预算'),
      description: activeTab === 'provider-budget' && activeGroupDirty
        ? t('admin.service_settings.unsaved_short', {}, 'Unsaved')
        : budgetStatus === 'ok' ? t('common.enabled', {}, 'Enabled') : providerBudgetRuntimeStatus(budgetStatus, t),
      tone: activeTab === 'provider-budget' && activeGroupDirty ? 'attention' : providerBudgetRuntimeTone(budgetStatus),
    },
    {
      id: 'site-relink',
      label: t('admin.service_settings.tab_site_relink', {}, '站点重连'),
      description: activeTab === 'site-relink' && activeGroupDirty
        ? t('admin.service_settings.unsaved_short', {}, 'Unsaved')
        : data?.settings.site_relink_policy.enabled
          ? `${stringValue(data.settings.site_relink_policy.config.cooldown_days) || RELINK_DAYS_FALLBACK} ${t('common.days', {}, 'days')}`
          : t('admin.service_settings.site_relink_disabled', {}, 'Cross-account disabled'),
      tone: activeTab === 'site-relink' && activeGroupDirty
        ? 'attention'
        : data?.settings.site_relink_policy.enabled
          ? 'ready'
          : 'neutral',
    },
    {
      id: 'system',
      label: t('admin.service_settings.tab_system', {}, 'System settings'),
      description: activeTab === 'system' && activeGroupDirty
        ? t('admin.service_settings.unsaved_short', {}, 'Unsaved')
        : t('admin.service_settings.platform_timezone_configured', {}, 'Set'),
      tone: activeTab === 'system' && activeGroupDirty
        ? 'attention'
        : 'neutral',
    },
  ];

  const emailPreviewOptions: Array<{ id: EmailPreviewType; label: string }> = [
    {
      id: 'login',
      label: t('admin.service_settings.email_preview_login', {}, '登录验证码'),
    },
    {
      id: 'registration',
      label: t('admin.service_settings.email_preview_registration', {}, '注册验证码'),
    },
    {
      id: 'email_change',
      label: t('admin.service_settings.email_preview_email_change', {}, '更换邮箱验证码'),
    },
    {
      id: 'email_changed',
      label: t('admin.service_settings.email_preview_email_changed', {}, '邮箱已更换通知'),
    },
    {
      id: 'test',
      label: t('admin.service_settings.email_preview_test', {}, '测试邮件'),
    },
  ];
  const providerBudgetReadout = providerBudgetRuntimeUnavailable ? (
    <div role="status" data-ui="provider-budget-runtime-unavailable" className="border-l-2 border-amber-300 px-3 py-2 text-sm text-amber-800 dark:text-amber-200">
      <p>{t('admin.service_settings.provider_budget_runtime_unavailable', {}, 'Current budget evidence is unavailable. Budget saves are paused; other settings remain available.')}</p>
      <button type="button" className="btn btn-secondary btn-sm mt-2" disabled={providerBudgetRuntimeLoading || Boolean(saving)} onClick={() => void loadProviderBudgetRuntime()}>{t('common.retry')}</button>
    </div>
  ) : (
    <section data-ui="provider-budget-runtime-state" className="grid gap-2 border-t border-slate-200 pt-3 dark:border-slate-800">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h3 className="inline-flex items-center gap-1 text-sm font-semibold text-slate-900 dark:text-white">
            {t('admin.service_settings.provider_budget_runtime_title', {}, 'Current budget occupancy')}
            <span data-ui="provider-budget-runtime-hint">
              <AdminHelpTip label={[
                t('admin.service_settings.provider_budget_runtime_desc', {}, 'Changing a limit does not reset occupancy.'),
              ].join(' ')}>
                {t('admin.service_settings.provider_budget_runtime_desc', {}, 'Changing a limit does not reset occupancy.')}
              </AdminHelpTip>
            </span>
          </h3>
          <span className={`text-xs font-medium ${providerBudgetRuntimeTone(budgetStatus) === 'attention' ? 'text-amber-700 dark:text-amber-300' : 'text-slate-600 dark:text-slate-300'}`}>
            {providerBudgetRuntimeStatus(budgetStatus, t)}
          </span>
        </div>
        <button type="button" className="btn btn-secondary btn-sm" disabled={providerBudgetRuntimeLoading || Boolean(saving)} onClick={() => void loadProviderBudgetRuntime()}>
          {providerBudgetRuntimeLoading ? t('common.refreshing') : t('common.refresh')}
        </button>
      </div>
      <p className="text-xs text-slate-600 dark:text-slate-300">{t('admin.service_settings.provider_budget_runtime_basis', {}, 'UTC periods. Occupancy includes estimated costs and pending reservations; remaining budget is not the supplier account balance. A dash means unknown, not zero.')}</p>
      {budgetIssues.length ? (
        <ul data-ui="provider-budget-configuration-issues" className="space-y-1 text-sm text-amber-800 dark:text-amber-200">
          {budgetIssues.map((issue) => (
            <li key={`${issue.provider_id}-${issue.unit}-${issue.status}`}>
              {[issue.provider_id, issue.unit].filter(Boolean).join(' · ')}{issue.provider_id || issue.unit ? ' — ' : ''}{providerBudgetIssueLabel(issue.status, t)}
            </li>
          ))}
        </ul>
      ) : null}
      {budgetMissing.length ? (
        <p className="text-sm text-amber-800 dark:text-amber-200">{t('admin.service_settings.provider_budget_missing_detail', { ids: budgetMissing.join(', ') }, 'These enabled suppliers need budget configuration: {{ids}}')}</p>
      ) : null}
      {budgetRows.length ? (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-slate-600 dark:text-slate-300">
              <tr>
                <th className="py-2 pr-3 font-medium" scope="col">{t('admin.service_settings.provider_budget_provider_id', {}, 'Supplier')}</th>
                <th className="py-2 pr-3 font-medium" scope="col">{t('admin.service_settings.provider_budget_period', {}, 'Period')}</th>
                <th className="py-2 pr-3 text-right font-medium" scope="col">{t('admin.service_settings.provider_budget_used', {}, 'Occupied / limit')}</th>
                <th className="py-2 pr-3 text-right font-medium" scope="col">{t('admin.service_settings.provider_budget_remaining', {}, 'Remaining')}</th>
                <th className="py-2 text-right font-medium" scope="col">{t('admin.service_settings.provider_budget_utilization', {}, 'Budget occupancy')}</th>
              </tr>
            </thead>
            <tbody>
              {budgetRows.map(({ provider_id, unit, period_kind, reserved, limit, remaining, evidence }) => (
                <tr key={`${provider_id}-${unit}-${period_kind}`} className="border-t border-slate-100 dark:border-slate-800">
                  <th scope="row" className="py-2 pr-3 font-medium text-slate-800 dark:text-slate-100">{provider_id} <span className="text-slate-500 dark:text-slate-400">· {unit}</span></th>
                  <td className="py-2 pr-3 text-slate-600 dark:text-slate-300">{period_kind === 'day' ? t('admin.service_settings.provider_budget_day', {}, 'Today (UTC)') : t('admin.service_settings.provider_budget_month', {}, 'This month (UTC)')}</td>
                  <td className="whitespace-nowrap py-2 pr-3 text-right tabular-nums text-slate-700 dark:text-slate-200">{formatBudgetAmount(unit, reserved)} / {formatBudgetAmount(unit, limit)}</td>
                  <td className="whitespace-nowrap py-2 pr-3 text-right tabular-nums text-slate-700 dark:text-slate-200">{formatBudgetAmount(unit, remaining)}</td>
                  <td className={`py-2 text-right font-medium ${evidence?.exceeded ? 'text-rose-700 dark:text-rose-300' : evidence?.warning ? 'text-amber-700 dark:text-amber-300' : 'text-slate-600 dark:text-slate-300'}`}>{evidence ? providerBudgetPercent(evidence.utilization_ratio, reserved, limit) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-sm text-slate-600 dark:text-slate-300">{t('admin.service_settings.provider_budget_runtime_empty_short', {}, 'No current-period budget counters.')}</p>
      )}
    </section>
  );

  const activeStateNotice = (activeGroupDirty || visibleValidationIssues.length > 0 || error) && snapshotCurrent ? (
    <div
      data-ui="service-settings-active-state"
      role={error || visibleValidationIssues.length > 0 ? 'alert' : 'status'}
      className={cn(
        'flex flex-col gap-3 border-l-2 px-3 py-2 text-sm sm:flex-row sm:items-start sm:justify-between',
        error || visibleValidationIssues.length > 0
          ? 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/25 dark:text-rose-200'
          : 'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/25 dark:text-amber-200'
      )}
    >
      <div>
        <p className="font-semibold">
          {error
            ? t('admin.service_settings.action_failed_title', {}, 'This configuration action failed')
            : visibleValidationIssues.length > 0
              ? t('admin.service_settings.validation_title', {}, 'Resolve these fields before saving')
              : t('admin.service_settings.unsaved_title', {}, 'Unsaved changes')}
        </p>
        {error ? <p className="mt-1">{error}</p> : null}
        {visibleValidationIssues.length > 0 ? (
          <ul className="mt-2 list-disc space-y-1 pl-5">
            {visibleValidationIssues.map((issue, index) => <li key={`${index}:${issue}`}>{issue}</li>)}
          </ul>
        ) : activeGroupDirty ? (
          <p className="mt-1">
            {t('admin.service_settings.unsaved_desc', {}, 'Save this group before testing it or opening another configuration group.')}
          </p>
        ) : null}
      </div>
      {activeGroupDirty ? (
        <button type="button" className="btn btn-secondary btn-sm shrink-0" onClick={restoreActiveGroup}>
          {t('admin.service_settings.restore_saved_values', {}, 'Restore saved values')}
        </button>
      ) : null}
    </div>
  ) : null;

  if (loading && !data) {
    return <AdminRouteSkeleton />;
  }

  if (!data) {
    return (
      <BackofficePageStack>
        <BackofficeConfigurationHeader
          title={t('admin.service_settings_title', {}, 'Service settings')}
          description={t('admin.service_settings.load_shell_desc', {}, 'The service-settings shell remains available while this bounded configuration read is retried.')}
          summaryItems={[{
            label: t('common.status', {}, 'Status'),
            value: statusLabel('error', t),
            toneClassName: statusTone('error'),
            size: 'compact',
          }]}
        />
        <BackofficeDiagnosticNotice
          message={error || t('admin.service_settings.load_failed', {}, 'Failed to load service settings.')}
          retryLabel={t('common.retry')}
          onRetry={() => void loadSettings()}
        />
      </BackofficePageStack>
    );
  }

  return (
    <BackofficePageStack className="space-y-3">
      <BackofficeConfigurationHeader
        title={t('admin.service_settings_title', {}, 'Service settings')}
        description={t(
          'admin.service_settings_desc',
          {},
          'Configure Cloud-owned Portal login, QQ quick login, email delivery, and payment. Values are stored in Cloud runtime storage; .env fallback is no longer read.'
        )}
        summaryItems={metrics}
      />

      {!snapshotCurrent ? (
        <div role="status" className="border-l-2 border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200">
          <p>{pendingReadMessage || t('admin.service_settings.stale_snapshot', {}, 'Showing the previous snapshot. Current settings are unknown; editing is paused until the read recovers.')}</p>
          {error ? <p className="mt-1">{error}</p> : null}
          <button type="button" className="btn btn-secondary btn-sm mt-2" disabled={loading || Boolean(saving)} onClick={() => void loadSettings()}>{t('common.retry')}</button>
        </div>
      ) : null}
      {snapshotCurrent && writeRecoveryNotice ? (
        <p role="status" data-ui="service-settings-write-recovered" className="border-l-2 border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200">
          {t('admin.service_settings.write_recovered', {}, 'Latest settings read. Your draft is retained for comparison. A masked credential cannot confirm which replacement was saved; restore saved values to discard the draft, or review it before explicitly saving again.')}
        </p>
      ) : null}
      <fieldset className="min-w-0" disabled={loading || Boolean(saving) || !snapshotCurrent}>
      <AdminSettingsWorkbench
        ariaLabel={t('admin.service_settings.tablist_label', {}, 'Service settings categories')}
        activeId={activeTab}
        items={tabs.map((tab) => ({
          id: tab.id,
          label: tab.label,
          status: snapshotCurrent ? tab.description : t('admin.service_settings.awaiting_read', {}, 'Awaiting confirmation'),
          tone: snapshotCurrent ? tab.tone : 'attention',
        }))}
        onSelect={(nextTab) => requestTabChange(nextTab as ServiceSettingsTab)}
      >

      {activeTab === 'portal' ? (
          <div id="service-settings-portal" aria-labelledby="service-settings-tab-portal" className="grid gap-3" role="tabpanel">
            <div className="flex min-w-0 items-baseline gap-3">
              <h2 className="shrink-0 text-base font-semibold text-slate-950 dark:text-white">
                {t('admin.service_settings.portal_public_title', {}, '门户基础地址')}
              </h2>
              <p className="truncate text-xs text-slate-500 dark:text-slate-400">
                {t('admin.service_settings.portal_public_desc', {}, 'Used to generate public callback URLs for QQ login, WeChat login, and payment notifications.')}
              </p>
            </div>
            {activeStateNotice}
            <form className="grid gap-3" noValidate
              onFocusCapture={handleValidationInput} onInputCapture={handleValidationInput}
              onBlurCapture={handleValidationBlur} onSubmit={submitPortalPublic}>
              <AdminConfigurationTable
                ariaLabel={t('admin.service_settings.portal_public_title', {}, 'Portal public URL')}
                itemHeading={t('admin.service_settings.configuration_item', {}, 'Setting')}
                valueHeading={t('admin.service_settings.current_value', {}, 'Current value')}
                detailHeading={t('admin.service_settings.action_or_note', {}, 'Action / note')}
                density="compact"
              >
                <AdminConfigurationRow
                  rowId="portal-base-url"
                  label={t('admin.service_settings.base_url_label', {}, 'Base URL')}
                  value={<input
                  className="input w-full"
                  data-validation-field="public_base_url" value={portalPublicForm.public_base_url}
                  onChange={(event) => setPortalPublicForm((current) => ({ ...current, public_base_url: event.target.value }))}
                  placeholder="https://cloud.example.com"
                  disabled={loading}
                  aria-label={t('admin.service_settings.base_url_label', {}, 'Base URL')}
                />}
                  detail={browserPublicBaseUrl && portalPublicForm.public_base_url.trim() !== browserPublicBaseUrl ? (
                    <button
                      type="button"
                      className="font-semibold text-blue-700 hover:underline dark:text-blue-300"
                      disabled={saving === 'portal-public'}
                      onClick={() => setPortalPublicForm((current) => ({ ...current, enabled: true, public_base_url: browserPublicBaseUrl }))}
                    >
                      {t('admin.service_settings.use_current_base_url', {}, 'Use current URL')}
                    </button>
                  ) : t('admin.service_settings.callback_source_note', {}, 'Callback URL source')}
                />
                <AdminConfigurationRow
                  rowId="portal-enabled"
                  label={t('admin.service_settings.portal_enabled_label', {}, 'Portal entry enabled')}
                  value={portalPublicForm.enabled
                    ? t('common.enabled', {}, 'Enabled')
                    : t('common.disabled', {}, 'Disabled')}
                  detail={<label className="inline-flex cursor-pointer items-center gap-2 font-medium text-slate-700 dark:text-slate-200">
                  <button
                    type="button"
                    role="switch"
                    aria-label={t('admin.service_settings.public_url_toggle_label', {}, 'Enable public URL')}
                    aria-checked={portalPublicForm.enabled}
                    className={switchButtonClassName(portalPublicForm.enabled)}
                    disabled={loading}
                    onClick={() => setPortalPublicForm((current) => ({ ...current, enabled: !current.enabled }))}
                  >
                    <span className={switchKnobClassName(portalPublicForm.enabled)} />
                  </button>
                  {t('admin.service_settings.portal_enabled_label', {}, 'Portal entry enabled')}
                  </label>}
                />
              </AdminConfigurationTable>
              <div className="flex justify-end">
                <button
                  type="submit"
                  className="btn btn-primary btn-sm"
                  disabled={saving === 'portal-public' || !activeGroupDirty}
                >
                  {saving === 'portal-public'
                    ? t('admin.service_settings.saving', {}, 'Saving')
                    : t('admin.service_settings.save_base_url', {}, '保存基础地址')}
                </button>
              </div>
            </form>
          </div>
      ) : null}

      {activeTab === 'registration' ? (
        <div id="service-settings-registration" aria-labelledby="service-settings-tab-registration" className="grid gap-3" role="tabpanel">
          {activeStateNotice}
          <div className="flex min-w-0 items-center gap-1.5">
            <h2 className="text-base font-semibold text-slate-950 dark:text-white">
              {t('admin.service_settings.tab_registration', {}, '注册准入')}
            </h2>
            <span data-ui="registration-access-help" className="inline-flex items-center">
              <AdminHelpTip label={t('admin.service_settings.registration_help_label', {}, 'About registration access')}>
                {t('admin.service_settings.registration_scope', {}, 'Applies to new accounts. Existing users can still sign in, purchase and start eligible trials.')}
                <span className="mt-2 block">
                  {t('admin.service_settings.registration_allowlist', {}, 'Registration email allowlist')}
                  {': '}
                  {t('admin.service_settings.registration_allowlist_note', {}, 'One complete email address per line, up to 200. When public registration is off, only these verified email addresses can create accounts. An empty list blocks all new accounts.')}
                </span>
                <span className="mt-2 block">
                  {t('admin.service_settings.registration_qq_note', {}, 'When public registration is off, QQ cannot create new accounts. Register with an approved email address first, then bind QQ from your account. Existing QQ sign-in remains available.')}
                </span>
              </AdminHelpTip>
            </span>
          </div>
          {data.settings.portal_registration?.status === 'error' ? (
            <p role="alert" className="text-sm text-rose-700 dark:text-rose-200">
              {t('admin.service_settings.registration_policy_error', {}, 'The stored registration policy is invalid. New accounts are blocked until a valid policy is saved.')}
            </p>
          ) : null}
          <form className="grid gap-4" noValidate
              onFocusCapture={handleValidationInput} onInputCapture={handleValidationInput}
              onBlurCapture={handleValidationBlur} onSubmit={submitRegistration}>
            <label className="flex items-center gap-3 text-sm font-medium text-slate-700 dark:text-slate-200">
              <button type="button" role="switch"
                aria-label={t('admin.service_settings.registration_public', {}, 'Open public registration')}
                aria-checked={registrationForm.public_registration_enabled}
                className={switchButtonClassName(registrationForm.public_registration_enabled)}
                onClick={() => setRegistrationForm((current) => ({ ...current, public_registration_enabled: !current.public_registration_enabled }))}>
                <span className={switchKnobClassName(registrationForm.public_registration_enabled)} />
              </button>
              {t('admin.service_settings.registration_public', {}, 'Open public registration')}
            </label>
            <label className="grid gap-2 text-sm font-medium text-slate-700 dark:text-slate-200">
              {t('admin.service_settings.registration_allowlist', {}, 'Registration email allowlist')}
              <textarea rows={6} className="input mt-1 w-full resize-y !h-auto !min-h-36"
                data-validation-field="email_allowlist" value={registrationForm.email_allowlist}
                onChange={(event) => setRegistrationForm((current) => ({ ...current, email_allowlist: event.target.value }))} />
            </label>
            <div className="flex justify-end">
              <button type="submit" className="btn btn-primary btn-sm"
                disabled={saving === 'portal-registration' || !activeGroupDirty}>
                {saving === 'portal-registration'
                  ? t('admin.service_settings.saving', {}, 'Saving')
                  : t('admin.service_settings.registration_save', {}, 'Save registration policy')}
              </button>
            </div>
          </form>
        </div>
      ) : null}

      {activeTab === 'accounting' ? (
          <div id="service-settings-accounting" aria-labelledby="service-settings-tab-accounting" className="grid gap-3" role="tabpanel">
            <div className="flex min-w-0 items-baseline gap-3">
              <h2 className="shrink-0 text-base font-semibold text-slate-950 dark:text-white">
                {t('admin.service_settings.accounting_fx_title', {}, 'USD/CNY accounting rate')}
              </h2>
              <p className="truncate text-xs text-slate-500 dark:text-slate-400">
                {t(
                  'admin.service_settings.accounting_fx_desc',
                  {},
                  'Provider costs remain in USD; Cloud snapshots the approved rate and the converted CNY amount for operator accounting.'
                )}
              </p>
            </div>
            {activeStateNotice}
            <form className="grid gap-3" noValidate
              onFocusCapture={handleValidationInput} onInputCapture={handleValidationInput}
              onBlurCapture={handleValidationBlur} onSubmit={submitAccountingFx}>
              <AdminConfigurationTable
                ariaLabel={t('admin.service_settings.accounting_fx_title', {}, 'USD/CNY accounting rate')}
                itemHeading={t('admin.service_settings.configuration_item', {}, 'Setting')}
                valueHeading={t('admin.service_settings.current_value', {}, 'Current value')}
                detailHeading={t('admin.service_settings.action_or_note', {}, 'Action / note')}
                density="compact"
              >
                <AdminConfigurationRow
                  rowId="accounting-fx-rate"
                  label={t('admin.service_settings.accounting_fx_rate_label', {}, 'CNY per USD')}
                  value={<input
                    className="input w-full"
                    type="number"
                    min="0.000001"
                    max="20"
                    step="0.000001"
                    data-validation-field="usd_cny_rate" value={accountingFxForm.usd_cny_rate}
                    onChange={(event) => setAccountingFxForm((current) => ({
                      ...current,
                      usd_cny_rate: event.target.value,
                    }))}
                  />}
                  detail={t(
                    'admin.service_settings.accounting_fx_rate_detail',
                    {},
                    'One global operator-approved rate. It is not a customer currency selector.'
                  )}
                />
                <AdminConfigurationRow
                  rowId="accounting-fx-effective-date"
                  label={t('admin.service_settings.accounting_fx_effective_label', {}, 'Effective date')}
                  value={<input
                    className="input w-full"
                    type="date"
                    data-validation-field="effective_date" value={accountingFxForm.effective_date}
                    onChange={(event) => setAccountingFxForm((current) => ({
                      ...current,
                      effective_date: event.target.value,
                    }))}
                  />}
                  detail={stringValue(data.settings.accounting_fx.config.rate_version)}
                />
                <AdminConfigurationRow
                  rowId="accounting-fx-source"
                  label={t('admin.service_settings.accounting_fx_source_label', {}, 'Source')}
                  value={<input
                    className="input w-full"
                    maxLength={128}
                    data-validation-field="source" value={accountingFxForm.source}
                    onChange={(event) => setAccountingFxForm((current) => ({
                      ...current,
                      source: event.target.value,
                    }))}
                  />}
                  detail={t(
                    'admin.service_settings.accounting_fx_source_detail',
                    {},
                    'For example: operator-approved monthly accounting rate.'
                  )}
                />
                <AdminConfigurationRow
                  rowId="accounting-fx-note"
                  label={t('admin.service_settings.accounting_fx_note_label', {}, 'Note')}
                  value={<input
                    className="input w-full"
                    maxLength={500}
                    data-validation-field="note" value={accountingFxForm.note}
                    onChange={(event) => setAccountingFxForm((current) => ({
                      ...current,
                      note: event.target.value,
                    }))}
                  />}
                  detail={data.settings.accounting_fx.config.is_fallback
                    ? t(
                        'admin.service_settings.accounting_fx_fallback',
                        {},
                        'The fallback rate is active. Save an operator-approved rate before relying on CNY margin reporting.'
                      )
                    : t(
                        'admin.service_settings.accounting_fx_snapshot_note',
                        {},
                        'New provider-cost events snapshot this rate version; historical snapshots are not rewritten.'
                      )}
                />
              </AdminConfigurationTable>
              <div className="flex justify-end">
                <button
                  type="submit"
                  className="btn btn-primary btn-sm"
                  disabled={
                    saving === 'accounting-fx' ||
                    !activeGroupDirty
                  }
                >
                  {saving === 'accounting-fx'
                    ? t('admin.service_settings.saving', {}, 'Saving')
                    : t('admin.service_settings.save_accounting_fx', {}, 'Save accounting rate')}
                </button>
              </div>
            </form>
          </div>
      ) : null}

      {activeTab === 'provider-budget' ? (
          <div id="service-settings-provider-budget" aria-labelledby="service-settings-tab-provider-budget" className="grid gap-3" role="tabpanel">
            <div className="flex min-w-0 items-center gap-1.5">
              <h2 className="shrink-0 text-base font-semibold text-slate-950 dark:text-white">
                {t('admin.service_settings.provider_budget_title', {}, 'AI call estimated budget')}
              </h2>
              <span data-ui="provider-budget-title-hint" className="inline-flex items-center">
                <AdminHelpTip label={t('admin.service_settings.provider_budget_help_label', {}, 'About AI call estimated budget')}>
                  <span className="block">
                    {t('admin.service_settings.provider_budget_provider_list_title', {}, 'Supplier limits')}
                    {': '}
                    {t('admin.service_settings.provider_budget_provider_list_desc', {}, 'Paid suppliers need both limits. With protection enabled, a new call is blocked if its estimate would exceed either limit.')}
                  </span>
                  <span className="mt-2 block">
                    {t('admin.service_settings.provider_budget_warning_ratio_label', {}, 'Warn at')}
                    {': '}
                    {t('admin.service_settings.provider_budget_warning_ratio_detail', {}, 'Warn when daily or monthly budget occupancy reaches this percentage. Calls can continue if the next estimate fits.')}
                  </span>
                </AdminHelpTip>
              </span>
            </div>
            <p data-ui="provider-budget-estimate-boundary" className="text-xs text-slate-600 dark:text-slate-300">
              {t('admin.service_settings.provider_budget_desc', {}, 'Costs are estimated from model prices and usage. Actual charges follow your API supplier bill; this limit cannot guarantee the same cap on actual charges.')}
            </p>
            {activeStateNotice}
            {providerBudgetProtected ? (
              <div role="status" data-ui="provider-budget-readonly" className="space-y-1 border-l-2 border-amber-300 px-3 py-2 text-sm text-amber-800 dark:text-amber-200">
                <p>{t('admin.service_settings.provider_budget_readonly', {}, 'Budget is read-only here. This page cannot save new CNY settings or overwrite protected budget data with USD settings.')}</p>
                {savedForms && JSON.stringify(providerBudgetForm) !== JSON.stringify(savedForms.providerBudget) ? (
                  <p>{t('admin.service_settings.provider_budget_draft_retained', {}, 'Your previous USD draft remains in this page but cannot be submitted.')}</p>
                ) : null}
              </div>
            ) : null}
            {providerBudgetProtected ? providerBudgetReadout : null}
            {!providerBudgetProtected ? (
            <form className="grid gap-3" noValidate
              onFocusCapture={handleValidationInput} onInputCapture={handleValidationInput}
              onBlurCapture={handleValidationBlur} onSubmit={submitProviderBudget}>
              <AdminConfigurationTable
                ariaLabel={t('admin.service_settings.provider_budget_title', {}, 'AI call estimated budget')}
                itemHeading={t('admin.service_settings.configuration_item', {}, 'Setting')}
                valueHeading={t('admin.service_settings.current_value', {}, 'Current value')}
                detailHeading={t('admin.service_settings.action_or_note', {}, 'Action / note')}
                density="compact"
              >
                <AdminConfigurationRow
                  rowId="provider-budget-enabled"
                  label={t('admin.service_settings.provider_budget_enabled_label', {}, 'Limit calls by estimated cost')}
                  value={providerBudgetForm.enabled
                    ? t('common.enabled', {}, 'Enabled')
                    : t('common.disabled', {}, 'Disabled')}
                  detail={<button
                    type="button"
                    role="switch"
                    aria-label={t('admin.service_settings.provider_budget_toggle_label', {}, 'Enable estimated budget protection')}
                    aria-checked={providerBudgetForm.enabled}
                    className={switchButtonClassName(providerBudgetForm.enabled)}
                    disabled={loading}
                    onClick={() => setProviderBudgetForm((current) => ({ ...current, enabled: !current.enabled }))}
                  >
                    <span className={switchKnobClassName(providerBudgetForm.enabled)} />
                  </button>}
                />
                <AdminConfigurationRow
                  rowId="provider-budget-warning-ratio"
                  label={t('admin.service_settings.provider_budget_warning_ratio_label', {}, 'Warn at')}
                  value={<div className="flex items-center gap-2">
                    <input
                      className="input w-full"
                      type="number"
                      min="1"
                      max="100"
                      step="1"
                      data-validation-field="warning_ratio" value={providerBudgetForm.warning_ratio}
                      aria-label={t('admin.service_settings.provider_budget_warning_ratio_label', {}, 'Warn at')}
                      onChange={(event) => setProviderBudgetForm((current) => ({ ...current, warning_ratio: event.target.value }))}
                    />
                    <span className="text-xs text-slate-500">%</span>
                  </div>}
                />
              </AdminConfigurationTable>

              <section data-ui="provider-budget-provider-list" className="grid gap-3 border-t border-slate-200 pt-3 dark:border-slate-800">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <h3 className="text-sm font-semibold text-slate-900 dark:text-white">{t('admin.service_settings.provider_budget_provider_list_title', {}, 'Supplier limits')}</h3>
                  <span className="text-xs font-medium text-slate-600 dark:text-slate-300">{`${providerBudgetForm.providers.length} ${t('admin.service_settings.provider_budget_provider_count', {}, '个')}`}</span>
                </div>
                <div className="flex justify-end">
                  <button type="button" className="btn btn-secondary btn-sm" disabled={providerBudgetRuntimeLoading || providerBudgetRuntimeUnavailable} onClick={addProviderBudgetRow}>
                    {t('admin.service_settings.provider_budget_add_provider', {}, 'Add supplier')}
                  </button>
                </div>
                {providerBudgetForm.providers.length === 0 ? (
                  <div className="text-sm text-slate-500 dark:text-slate-400">
                    {t('admin.service_settings.provider_budget_empty', {}, 'No supplier budgets yet. Add one before enabling protection.')}
                  </div>
                ) : (
                  <div className="grid gap-3">
                    {providerBudgetForm.providers.map((provider, index) => (
                      <div key={provider.row_id} className="grid gap-3 border-b border-slate-200 pb-3 last:border-b-0 last:pb-0 dark:border-slate-800 lg:grid-cols-[1.2fr_0.8fr_1fr_1fr_auto] lg:items-end">
                        <label className="text-xs font-medium text-slate-600 dark:text-slate-300">
                          {t('admin.service_settings.provider_budget_provider_id', {}, 'Supplier')}
                          <select
                            className="input mt-1 w-full"
                            data-validation-field={`provider-${provider.row_id}-provider_id`} value={provider.provider_id}
                            aria-label={`${t('admin.service_settings.provider_budget_provider_id', {}, 'Supplier')} ${index + 1}`}
                            onChange={(event) => updateProviderBudgetRow(index, { provider_id: event.target.value })}
                          >
                            <option value="">{t('admin.service_settings.provider_budget_select_provider', {}, 'Select a supplier')}</option>
                            {provider.provider_id && !data?.settings.provider_budget.runtime?.connections.some((connection) => connection.provider_id === provider.provider_id) ? (
                              <option value={provider.provider_id}>{provider.provider_id} ({t('admin.service_settings.provider_budget_unlisted_provider', {}, 'connection unavailable')})</option>
                            ) : null}
                            {providerBudgetOptions(data?.settings.provider_budget.runtime?.connections || []).map((option) => (
                              <option key={option.value} value={option.value} disabled={providerBudgetForm.providers.some((row, rowIndex) => rowIndex !== index && row.provider_id === option.value)}>
                                {option.label}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label className="text-xs font-medium text-slate-600 dark:text-slate-300">
                          {t('admin.service_settings.provider_budget_account_class', {}, 'Account type')}
                          <select
                            className="input mt-1 w-full"
                            data-validation-field={`provider-${provider.row_id}-account_class`} value={provider.account_class}
                            aria-label={`${t('admin.service_settings.provider_budget_account_class', {}, 'Account type')} ${index + 1}`}
                            onChange={(event) => updateProviderBudgetRow(index, { account_class: event.target.value as 'paid' | 'test' })}
                          >
                            <option value="paid">{t('admin.service_settings.provider_budget_paid', {}, '付费')}</option>
                            <option value="test">{t('admin.service_settings.provider_budget_test', {}, '测试')}</option>
                          </select>
                        </label>
                        <label className="text-xs font-medium text-slate-600 dark:text-slate-300">
                          {t('admin.service_settings.provider_budget_daily_limit', {}, 'Daily estimate limit (USD)')}
                          <input
                            className="input mt-1 w-full"
                            type="number"
                            min="0"
                            step="0.01"
                            data-validation-field={`provider-${provider.row_id}-daily_usd`} value={provider.daily_usd}
                            aria-label={`${t('admin.service_settings.provider_budget_daily_limit', {}, 'Daily estimate limit (USD)')} ${index + 1}`}
                            onChange={(event) => updateProviderBudgetRow(index, { daily_usd: event.target.value })}
                          />
                        </label>
                        <label className="text-xs font-medium text-slate-600 dark:text-slate-300">
                          {t('admin.service_settings.provider_budget_monthly_limit', {}, 'Monthly estimate limit (USD)')}
                          <input
                            className="input mt-1 w-full"
                            type="number"
                            min="0"
                            step="0.01"
                            data-validation-field={`provider-${provider.row_id}-monthly_usd`} value={provider.monthly_usd}
                            aria-label={`${t('admin.service_settings.provider_budget_monthly_limit', {}, 'Monthly estimate limit (USD)')} ${index + 1}`}
                            onChange={(event) => updateProviderBudgetRow(index, { monthly_usd: event.target.value })}
                          />
                        </label>
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => removeProviderBudgetRow(index)}>
                          {t('common.remove', {}, '移除')}
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              {providerBudgetReadout}

              <AdminSettingsDisclosure
                dataUi="provider-budget-advanced"
                title={t('admin.service_settings.provider_budget_advanced_title', {}, 'Advanced budget settings')}
                description={providerBudgetForm.require_provider_configuration
                  ? t('admin.service_settings.provider_budget_unconfigured_blocked', {}, 'With protection enabled, suppliers without a budget are blocked.')
                  : t('admin.service_settings.provider_budget_unconfigured_allowed', {}, 'With protection enabled, suppliers without a budget may call without this limit.')}
              >
                <AdminConfigurationTable
                  ariaLabel={t('admin.service_settings.provider_budget_advanced_title', {}, 'Advanced budget settings')}
                  itemHeading={t('admin.service_settings.configuration_item', {}, 'Setting')}
                  valueHeading={t('admin.service_settings.current_value', {}, 'Current value')}
                  detailHeading={t('admin.service_settings.action_or_note', {}, 'Action / note')}
                  density="compact"
                >
                  <AdminConfigurationRow
                    rowId="provider-budget-conservative-cost"
                    label={t('admin.service_settings.provider_budget_conservative_cost_label', {}, 'Reserve per call without a price')}
                    value={<div className="flex items-center gap-2">
                      <input
                        className="input w-full"
                        type="number"
                        min="0.000001"
                        max="1000"
                        step="0.000001"
                        data-validation-field="conservative_unpriced_cost_usd" value={providerBudgetForm.conservative_unpriced_cost_usd}
                        aria-label={t('admin.service_settings.provider_budget_conservative_cost_label', {}, 'Reserve per call without a price')}
                        onChange={(event) => setProviderBudgetForm((current) => ({ ...current, conservative_unpriced_cost_usd: event.target.value }))}
                      />
                      <span className="text-xs text-slate-500">USD</span>
                    </div>}
                    detail={t('admin.service_settings.provider_budget_conservative_cost_detail', {}, 'Temporarily occupy this amount per attempt when no positive cost estimate is available. This is not an API supplier charge.')}
                  />
                  <AdminConfigurationRow
                    rowId="provider-budget-require-configuration"
                    label={t('admin.service_settings.provider_budget_require_configuration_label', {}, 'Block suppliers without a budget')}
                    value={providerBudgetForm.require_provider_configuration
                      ? t('common.enabled', {}, 'Enabled')
                      : t('common.disabled', {}, 'Disabled')}
                    detail={<div className="grid gap-1">
                      <button
                        type="button"
                        role="switch"
                        aria-label={t('admin.service_settings.provider_budget_require_configuration_toggle', {}, 'Block suppliers without a budget')}
                        aria-checked={providerBudgetForm.require_provider_configuration}
                        className={switchButtonClassName(providerBudgetForm.require_provider_configuration)}
                        disabled={loading}
                        onClick={() => setProviderBudgetForm((current) => ({ ...current, require_provider_configuration: !current.require_provider_configuration }))}
                      >
                        <span className={switchKnobClassName(providerBudgetForm.require_provider_configuration)} />
                      </button>
                      <p className="text-xs text-slate-500 dark:text-slate-400">{t('admin.service_settings.provider_budget_require_configuration_detail', {}, 'Applies when protection is enabled. Turning this off does not bypass configured limits.')}</p>
                    </div>}
                  />
                </AdminConfigurationTable>
              </AdminSettingsDisclosure>

              <div className="flex justify-end">
                <button type="submit" className="btn btn-primary btn-sm" disabled={Boolean(saving) || providerBudgetRuntimeUnavailable || providerBudgetRuntimeLoading || !activeGroupDirty}>
                  {saving === 'provider-budget'
                    ? t('admin.service_settings.saving', {}, 'Saving')
                    : t('admin.service_settings.provider_budget_save', {}, 'Save estimated budget')}
                </button>
              </div>
            </form>
            ) : null}
            <AdminSettingsDisclosure
              dataUi="provider-budget-help"
              title={t('admin.service_settings.provider_budget_help_title', {}, 'How estimated budgets work')}
              description={t('admin.service_settings.provider_budget_help_desc', {}, 'Calculation, example and period boundaries. Customer prices and credits are unchanged.')}
            >
              <ol className="list-decimal space-y-2 pl-5 text-sm text-slate-600 dark:text-slate-300">
                <li>{providerBudgetProtected ? t('admin.service_settings.provider_budget_help_before_readonly', {}, 'Before a call, reserve the estimated cost under the supplier limits. Incomplete budget evidence is not a zero cost or available budget.') : t('admin.service_settings.provider_budget_help_before', {}, 'Before a call: estimate the cost from the configured model prices and expected usage, then reserve budget. If no positive estimate is available, use the per-call reserve in advanced settings.')}</li>
                <li>{t('admin.service_settings.provider_budget_help_after', {}, 'After a call: recalculate from returned usage when available and replace the reservation, without counting it twice. Tokens multiplied by model prices are still an estimate, not confirmed supplier charges.')}</li>
                <li>{t('admin.service_settings.provider_budget_help_unknown', {}, 'If a timeout or incomplete cost data leaves the charge unknown, the reserve remains occupied. Remaining budget is the limit minus total occupancy; it is not your API account balance.')}</li>
              </ol>
              {!providerBudgetProtected ? <p className="text-sm text-slate-600 dark:text-slate-300">{t('admin.service_settings.provider_budget_help_example', {}, 'Example: with daily $0.50, monthly $2.50 and an 80% warning, warn at $0.40 today or $2.00 this month. With protection enabled, block a call that would take either estimate over its limit, even if the other still has room.')}</p> : null}
              <p className="text-sm text-slate-600 dark:text-slate-300">{t('admin.service_settings.provider_budget_help_period', {}, 'Periods follow UTC: a new day starts at 00:00 UTC and a new month at 00:00 UTC on the first. In Beijing time, these are 08:00 daily and 08:00 on the first of each month.')}</p>
            </AdminSettingsDisclosure>
          </div>
      ) : null}

      {activeTab === 'site-relink' ? (
          <div id="service-settings-site-relink" aria-labelledby="service-settings-tab-site-relink" className="grid gap-3" role="tabpanel">
              <div className="flex min-w-0 items-center gap-1.5">
                <h2 className="shrink-0 text-base font-semibold text-slate-950 dark:text-white">
                  {t(
                    'admin.service_settings.site_relink_title',
                    {},
                    '跨账号站点重连'
                  )}
                </h2>
                <span data-ui="site-relink-policy-help" className="inline-flex items-center">
                  <AdminHelpTip label={t('admin.service_settings.site_relink_help_label', {}, 'About cross-account site relink')}>
                    {t(
                      'admin.service_settings.site_relink_desc',
                      {},
                      'The cooldown starts only after the current account removes the site. Same-account reconnects remain available immediately, and Free entitlement stays account-owned.'
                    )}
                    <span className="mt-2 block">
                      {t(
                        'admin.service_settings.site_relink_enabled_label',
                        {},
                        'Allow cross-account relink after cooldown'
                      )}
                      {': '}
                      {t(
                        'admin.service_settings.site_relink_enabled_hint',
                        {},
                        'When disabled, a removed site remains unavailable to other accounts until this policy is enabled or an operator changes the site record.'
                      )}
                    </span>
                    <span className="mt-2 block">
                      {t(
                        'admin.service_settings.site_relink_days_label',
                        {},
                        'Default cooldown days'
                      )}
                      {': '}
                      {t(
                        'admin.service_settings.site_relink_days_hint',
                        {},
                        'Applies to future removals. Existing sites keep their stored unlock time until changed from site detail.'
                      )}
                    </span>
                  </AdminHelpTip>
                </span>
              </div>
              {activeStateNotice}
              <form className="space-y-5" noValidate
              onFocusCapture={handleValidationInput} onInputCapture={handleValidationInput}
              onBlurCapture={handleValidationBlur} onSubmit={submitSiteRelinkPolicy}>
                <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(12rem,0.35fr)]">
                  <div className="rounded-xl border border-slate-200 px-4 py-4 dark:border-slate-800">
                    <div className="flex items-start justify-between gap-4">
                      <div>
                        <p className="text-sm font-semibold text-slate-950 dark:text-white">
                          {t(
                            'admin.service_settings.site_relink_enabled_label',
                            {},
                            'Allow cross-account relink after cooldown'
                          )}
                        </p>
                      </div>
                      <button
                        type="button"
                        role="switch"
                        aria-label={t(
                          'admin.service_settings.site_relink_toggle_label',
                          {},
                          'Enable cross-account site relink'
                        )}
                        aria-checked={siteRelinkPolicyForm.enabled}
                        className={switchButtonClassName(siteRelinkPolicyForm.enabled)}
                        disabled={loading}
                        onClick={() =>
                          setSiteRelinkPolicyForm((current) => ({
                            ...current,
                            enabled: !current.enabled,
                          }))
                        }
                      >
                        <span className={switchKnobClassName(siteRelinkPolicyForm.enabled)} />
                      </button>
                    </div>
                  </div>
                  <label className={labelClassName()}>
                    {t(
                      'admin.service_settings.site_relink_days_label',
                      {},
                      'Default cooldown days'
                    )}
                    <input
                      type="number"
                      min={90}
                      max={365}
                      step={1}
                      className={fieldClassName()}
                      data-validation-field="cooldown_days" value={siteRelinkPolicyForm.cooldown_days}
                      onChange={(event) =>
                        setSiteRelinkPolicyForm((current) => ({
                          ...current,
                          cooldown_days: event.target.value,
                        }))
                      }
                      disabled={loading}
                    />
                  </label>
                </div>
                <div className="flex justify-end">
                  <button
                    type="submit"
                    className="btn btn-primary btn-sm"
                    disabled={
                      saving === 'site-relink-policy' ||
                      !activeGroupDirty
                    }
                  >
                    {saving === 'site-relink-policy'
                      ? t('admin.service_settings.saving', {}, 'Saving')
                      : t(
                          'admin.service_settings.save_site_relink',
                          {},
                          '保存重连策略'
                        )}
                  </button>
                </div>
              </form>
          </div>
      ) : null}

      {activeTab === 'system' ? (
        <div id="service-settings-system" aria-labelledby="service-settings-tab-system" className="grid gap-3" role="tabpanel">
          <div className="flex min-w-0 items-baseline gap-3">
            <h2 className="shrink-0 text-base font-semibold text-slate-950 dark:text-white">
              {t('admin.service_settings.system_title', {}, 'Platform preferences')}
            </h2>
            <p className="truncate text-xs text-slate-500 dark:text-slate-400">
              {t('admin.service_settings.system_desc', {}, 'Configure shared platform behavior used by background services.')}
            </p>
          </div>
          {activeStateNotice}
          <form className="grid gap-3" noValidate
              onFocusCapture={handleValidationInput} onInputCapture={handleValidationInput}
              onBlurCapture={handleValidationBlur} onSubmit={submitPlatformPreferences}>
            <AdminConfigurationTable
              ariaLabel={t('admin.service_settings.system_title', {}, 'Platform preferences')}
              itemHeading={t('admin.service_settings.configuration_item', {}, 'Setting')}
              valueHeading={t('admin.service_settings.current_value', {}, 'Current value')}
              detailHeading={t('admin.service_settings.action_or_note', {}, 'Action / note')}
              density="compact"
            >
              <AdminConfigurationRow
                rowId="platform-timezone"
                label={t('admin.service_settings.platform_timezone', {}, 'Platform timezone')}
                value={<select
                  className="input w-full"
                  data-validation-field="timezone" value={platformPreferencesForm.timezone}
                  onChange={(event) => setPlatformPreferencesForm((current) => ({ ...current, timezone: event.target.value }))}
                >
                  {Array.from(new Set([platformPreferencesForm.timezone, 'Asia/Shanghai', 'UTC', 'Asia/Hong_Kong', 'Asia/Tokyo', 'America/Los_Angeles', 'Europe/London'])).map((timezone) => (
                    <option key={timezone} value={timezone}>{timezone}</option>
                  ))}
                </select>}
                detail={t('admin.service_settings.platform_timezone_note', {}, 'Background execution windows and daily boundaries use this timezone. Timestamps remain stored in UTC.')}
              />
            </AdminConfigurationTable>
            <div className="flex justify-end">
              <button type="submit" className="btn btn-primary btn-sm" disabled={saving === 'platform-preferences' || !activeGroupDirty}>
                {saving === 'platform-preferences'
                  ? t('admin.service_settings.saving', {}, 'Saving')
                  : t('admin.service_settings.save_platform_preferences', {}, 'Save system settings')}
              </button>
            </div>
          </form>
        </div>
      ) : null}

      {activeTab === 'qq' ? (
          <div id="service-settings-qq" aria-labelledby="service-settings-tab-qq" className="grid gap-3" role="tabpanel">
            <div className="flex min-w-0 items-baseline gap-3">
              <h2 className="shrink-0 text-base font-semibold text-slate-950 dark:text-white">{t('admin.service_settings.qq_title', {}, 'QQ 快捷登录')}</h2>
              <p className="truncate text-xs text-slate-500 dark:text-slate-400">
                {t('admin.service_settings.qq_desc', {}, '回调地址由门户基础地址自动生成。这里仅保存 QQ 应用凭证和登录开关。')}
              </p>
            </div>
            {activeStateNotice}
            <form className="grid min-w-0 gap-4 md:grid-cols-2 [&_label]:min-w-0" noValidate
              onFocusCapture={handleValidationInput} onInputCapture={handleValidationInput}
              onBlurCapture={handleValidationBlur} onSubmit={submitQq}>
              <label className={labelClassName()}>
                App ID
                <input className={fieldClassName()} data-validation-field="client_id" value={qqForm.client_id} disabled={loading} onChange={(event) => setQqForm((current) => ({ ...current, client_id: event.target.value }))} />
              </label>
              <div className="contents" data-validation-field="client_secret">
<AdminCredentialField
                mode={secretConfigured.qq ? 'edit' : 'create'}
                revealed={qqCredentialRevealed}
                value={qqForm.client_secret}
                label={`App Secret ${secretConfigured.qq
                  ? t('admin.service_settings.secret_configured_suffix', {}, '(configured)')
                  : t('admin.service_settings.secret_missing_suffix', {}, '(not configured)')}`}
                unchangedLabel={t('admin.service_settings.credential_unchanged', {}, 'Current saved credential remains unchanged')}
                replaceLabel={t('admin.service_settings.replace_credential', {}, 'Replace credential')}
                cancelReplacementLabel={t('admin.service_settings.cancel_credential_replacement', {}, 'Cancel replacement')}
                keepCurrentPlaceholder={t('admin.service_settings.qq_secret_keep_placeholder', {}, 'Leave empty to keep the current secret')}
                density="compact"
                onChange={(value) => setQqForm((current) => ({ ...current, client_secret: value }))}
                onReveal={() => setQqCredentialRevealed(true)}
                onCancelReplacement={() => {
                  setQqCredentialRevealed(false);
                  setQqForm((current) => ({ ...current, client_secret: '' }));
                }}
              />
              </div>
              <div className="md:col-span-2">
                <div className={labelClassName()}>
                  {t('admin.service_settings.redirect_uri_label', {}, 'Redirect URL')}
                  <div className="mt-1 grid min-w-0 gap-2 sm:grid-cols-[minmax(0,1fr)_auto]">
                    <input
                      className={fieldClassName()}
                      value={qqRedirectUri}
                      aria-label={t('admin.service_settings.redirect_uri_label', {}, 'Redirect URL')}
                      readOnly
                      disabled={loading}
                      placeholder={t('admin.service_settings.redirect_uri_placeholder', {}, 'Generated after a public base URL is entered')}
                    />
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={!qqRedirectUri}
                      onClick={() => void copyQqRedirectUri()}
                    >
                      {t('common.copy', {}, 'Copy')}
                    </button>
                  </div>
                </div>
              </div>
              <div className="flex flex-wrap items-end justify-between gap-3 md:col-span-2">
                <div className="mb-2 inline-flex items-center gap-2 text-sm text-slate-700 dark:text-slate-200">
                  <button
                    type="button"
                    role="switch"
                    aria-label={t('admin.service_settings.qq_toggle_label', {}, '启用 QQ 快捷登录')}
                    aria-checked={qqForm.enabled}
                    className={switchButtonClassName(qqForm.enabled)}
                    disabled={loading}
                    onClick={() => setQqForm((current) => ({ ...current, enabled: !current.enabled }))}
                  >
                    <span className={switchKnobClassName(qqForm.enabled)} />
                  </button>
                  {t('admin.service_settings.qq_enabled_label', {}, '启用 QQ 登录')}
                </div>
                <div className="flex flex-wrap justify-end gap-2">
                  <button type="button" className="btn btn-secondary" disabled={saving === 'qq-test' || activeGroupDirty || activeValidationIssues.length > 0} onClick={() => postJson('/api/admin/service-settings/qq-login/test', {}, 'qq-test', t('admin.service_settings.qq_test_done', {}, 'QQ login configuration check completed.'))}>
                    {t('admin.service_settings.check_qq', {}, 'Check QQ settings')}
                  </button>
                  <button type="submit" className="btn btn-primary btn-sm" disabled={saving === 'qq-login' || !activeGroupDirty}>
                    {saving === 'qq-login'
                      ? t('admin.service_settings.saving', {}, 'Saving')
                      : t('admin.service_settings.save_qq', {}, '保存 QQ 配置')}
                  </button>
                </div>
              </div>
            </form>
          </div>
      ) : null}

      {activeTab === 'email' ? (
          <div id="service-settings-email" aria-labelledby="service-settings-tab-email" className="space-y-4" role="tabpanel">
            <section className="space-y-4">
              <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                <div>
                  <div className="flex min-w-0 items-baseline gap-3">
                  <h2 className="shrink-0 text-base font-semibold text-slate-950 dark:text-white">{t('admin.service_settings.email_title', {}, 'Email delivery')}</h2>

                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setEmailConfigExpanded((current) => !current)}
                >
                  {emailConfigExpanded
                    ? t('admin.service_settings.email_config_collapse', {}, '收起 SMTP 配置')
                    : t('admin.service_settings.email_config_edit', {}, '编辑 SMTP 配置')}
                </button>
              </div>

              {activeStateNotice}

              <div className="grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm dark:border-slate-800 dark:bg-slate-950/40 md:grid-cols-2 xl:grid-cols-5">
                <div>
                  <div className="text-xs text-slate-500 dark:text-slate-400">
                    {t('admin.service_settings.email_summary_status', {}, 'Status')}
                  </div>
                  <div className={`mt-1 font-semibold ${statusTone(emailStatus)}`}>
                    {statusLabel(emailStatus, t)}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-slate-500 dark:text-slate-400">
                    {t('admin.service_settings.email_summary_server', {}, 'Server')}
                  </div>
                  <div className="mt-1 break-all font-semibold text-slate-900 dark:text-slate-100">
                    {emailServerSummary}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-slate-500 dark:text-slate-400">
                    {t('admin.service_settings.email_summary_sender', {}, 'Sender')}
                  </div>
                  <div className="mt-1 break-all font-semibold text-slate-900 dark:text-slate-100">
                    {emailSenderSummary}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-slate-500 dark:text-slate-400">
                    {t('admin.service_settings.email_summary_encryption', {}, 'Encryption')}
                  </div>
                  <div className="mt-1 font-semibold text-slate-900 dark:text-slate-100">
                    {emailEncryptionSummary}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-slate-500 dark:text-slate-400">
                    {t('admin.service_settings.email_summary_last_tested', {}, 'Last test')}
                  </div>
                  <div className="mt-1 break-all font-semibold text-slate-900 dark:text-slate-100">
                    {emailLastTestedSummary}
                  </div>
                </div>
              </div>

              {emailConfigExpanded ? (
            <form className="grid min-w-0 gap-4 md:grid-cols-2 [&_label]:min-w-0" noValidate
              onFocusCapture={handleValidationInput} onInputCapture={handleValidationInput}
              onBlurCapture={handleValidationBlur} onSubmit={submitEmail}>
              <label className={labelClassName()}>
                {t('admin.service_settings.smtp_host_label', {}, 'SMTP server')}
                <input className={fieldClassName()} data-validation-field="smtp_host" value={emailForm.smtp_host} disabled={loading} onChange={(event) => setEmailForm((current) => ({ ...current, smtp_host: event.target.value }))} />
              </label>
              <label className={labelClassName()}>
                {t('admin.service_settings.smtp_port_label', {}, 'SMTP port')}
                <input className={fieldClassName()} data-validation-field="smtp_port" value={emailForm.smtp_port} disabled={loading} onChange={(event) => setEmailForm((current) => ({ ...current, smtp_port: event.target.value }))} />
              </label>
              <label className={labelClassName()}>
                <span className="flex items-center justify-between gap-3">
                  <span>{t('admin.service_settings.smtp_username_label', {}, 'SMTP username')}</span>
                  <span className="inline-flex items-center gap-2 text-xs font-normal text-slate-500 dark:text-slate-400">
                    <input
                      type="checkbox"
                      className={checkboxClassName()}
                      checked={emailForm.smtp_username_same_as_from_email}
                      disabled={loading}
                      onChange={(event) =>
                        setEmailForm((current) => ({
                          ...current,
                          smtp_username_same_as_from_email: event.target.checked,
                          smtp_username: event.target.checked
                            ? current.from_email
                            : current.smtp_username,
                        }))
                      }
                    />
                    {t('admin.service_settings.same_as_from_email', {}, '同发件邮箱')}
                  </span>
                </span>
                <input
                  className={fieldClassName()}
                  data-validation-field="smtp_username"
                  value={
                    emailForm.smtp_username_same_as_from_email
                      ? emailForm.from_email
                      : emailForm.smtp_username
                  }
                  disabled={loading || emailForm.smtp_username_same_as_from_email}
                  onChange={(event) =>
                    setEmailForm((current) => ({
                      ...current,
                      smtp_username: event.target.value,
                    }))
                  }
                  placeholder={
                    emailForm.smtp_username_same_as_from_email
                      ? t('admin.service_settings.auto_from_email_placeholder', {}, 'Uses the sender email automatically')
                      : t('admin.service_settings.smtp_username_placeholder', {}, 'Usually the full email address')
                  }
                />
              </label>
              <div className="contents" data-validation-field="smtp_password">
<AdminCredentialField
                mode={secretConfigured.email ? 'edit' : 'create'}
                revealed={emailCredentialRevealed}
                value={emailForm.smtp_password}
                label={`${t('admin.service_settings.smtp_password_label', {}, 'SMTP password')} ${secretConfigured.email
                  ? t('admin.service_settings.secret_configured_suffix', {}, '(configured)')
                  : t('admin.service_settings.secret_missing_suffix', {}, '(not configured)')}`}
                unchangedLabel={t('admin.service_settings.credential_unchanged', {}, 'Current saved credential remains unchanged')}
                replaceLabel={t('admin.service_settings.replace_credential', {}, 'Replace credential')}
                cancelReplacementLabel={t('admin.service_settings.cancel_credential_replacement', {}, 'Cancel replacement')}
                keepCurrentPlaceholder={t('admin.service_settings.email_password_keep_placeholder', {}, 'Leave empty to keep the current password')}
                density="compact"
                onChange={(value) => setEmailForm((current) => ({ ...current, smtp_password: value }))}
                onReveal={() => setEmailCredentialRevealed(true)}
                onCancelReplacement={() => {
                  setEmailCredentialRevealed(false);
                  setEmailForm((current) => ({ ...current, smtp_password: '' }));
                }}
              />
              </div>
              <label className={labelClassName()}>
                {t('admin.service_settings.from_email_label', {}, 'Sender email')}
                <input
                  className={fieldClassName()}
                  data-validation-field="from_email" value={emailForm.from_email}
                  disabled={loading}
                  onChange={(event) =>
                    setEmailForm((current) => ({
                      ...current,
                      from_email: event.target.value,
                      smtp_username: current.smtp_username_same_as_from_email
                        ? event.target.value
                        : current.smtp_username,
                    }))
                  }
                />
              </label>
	              <label className={labelClassName()}>
	                {t('admin.service_settings.from_name_label', {}, 'Sender name')}
	                <input
	                  className={fieldClassName()}
	                  data-validation-field="from_name" value={emailForm.from_name}
	                  disabled={loading}
	                  onChange={(event) =>
	                    setEmailForm((current) => ({
	                      ...current,
	                      from_name: event.target.value,
	                    }))
	                  }
	                  placeholder="Npcink AI Cloud"
	                />
	                <div className="mt-2 rounded-lg border border-blue-100 bg-blue-50 px-3 py-2 text-xs leading-5 text-blue-800 dark:border-blue-900/60 dark:bg-blue-950/30 dark:text-blue-200">
	                  <div className="flex flex-wrap items-center justify-between gap-2">
	                    <span>
	                      {t(
	                        'admin.service_settings.from_name_recommendation',
	                        {},
	                        '建议使用 Npcink AI Cloud。收件箱会把它显示为发件人名称，更容易和服务品牌对应。'
	                      )}
	                    </span>
	                    <button
	                      type="button"
	                      className="text-xs font-semibold underline-offset-4 hover:underline"
	                      disabled={loading}
	                      onClick={() =>
	                        setEmailForm((current) => ({
	                          ...current,
	                          from_name: 'Npcink AI Cloud',
	                        }))
	                      }
	                    >
	                      {t('admin.service_settings.use_recommended_from_name', {}, '使用推荐值')}
	                    </button>
	                  </div>
	                </div>
	              </label>
              <label className={labelClassName()}>
                {t('admin.service_settings.reply_to_label', {}, 'Reply-to email')}
                <input className={fieldClassName()} data-validation-field="reply_to" value={emailForm.reply_to} disabled={loading} onChange={(event) => setEmailForm((current) => ({ ...current, reply_to: event.target.value }))} />
              </label>
              <label className={labelClassName()}>
                {t('admin.service_settings.timeout_seconds_label', {}, 'Timeout (seconds)')}
                <input className={fieldClassName()} data-validation-field="smtp_timeout_seconds" value={emailForm.smtp_timeout_seconds} disabled={loading} onChange={(event) => setEmailForm((current) => ({ ...current, smtp_timeout_seconds: event.target.value }))} />
              </label>
              <div className="flex flex-wrap items-center gap-5 text-sm text-slate-700 dark:text-slate-200">
                <label className="inline-flex items-center gap-2">
                  <input type="checkbox" className={checkboxClassName()} checked={emailForm.smtp_use_ssl} disabled={loading} onChange={(event) => setEmailForm((current) => ({ ...current, smtp_use_ssl: event.target.checked, smtp_use_starttls: event.target.checked ? false : current.smtp_use_starttls }))} />
                  SSL
                </label>
                <label className="inline-flex items-center gap-2">
                  <input type="checkbox" className={checkboxClassName()} checked={emailForm.smtp_use_starttls} disabled={loading} onChange={(event) => setEmailForm((current) => ({ ...current, smtp_use_starttls: event.target.checked, smtp_use_ssl: event.target.checked ? false : current.smtp_use_ssl }))} />
                  STARTTLS
                </label>
                <label className="inline-flex items-center gap-2">
                  <input type="checkbox" className={checkboxClassName()} checked={emailForm.enabled} disabled={loading} onChange={(event) => setEmailForm((current) => ({ ...current, enabled: event.target.checked }))} />
                  {t('admin.service_settings.enabled_label', {}, 'Enabled')}
                </label>
              </div>
              <div className="flex justify-end">
                <button type="submit" className="btn btn-primary" disabled={saving === 'email' || !activeGroupDirty}>
                  {saving === 'email'
                    ? t('admin.service_settings.saving', {}, 'Saving')
                    : t('common.save', {}, 'Save')}
                </button>
              </div>
            </form>
              ) : null}
            </section>

            <section className="grid gap-3 border-t border-slate-200 pt-6 dark:border-slate-800 lg:grid-cols-[1fr_auto]">
              <label className={labelClassName()}>
                {t('admin.service_settings.test_recipient_label', {}, 'Test recipient')}
                <input className={fieldClassName()} value={emailTestRecipient} onChange={(event) => setEmailTestRecipient(event.target.value)} placeholder="operator@example.com" />
              </label>
              <div className="flex flex-wrap items-end justify-end gap-2">
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={saving === 'email-test' || !emailTestRecipient || activeGroupDirty || activeValidationIssues.length > 0}
                  onClick={() => postJson('/api/admin/service-settings/email/test', { recipient_email: emailTestRecipient }, 'email-test', t('admin.service_settings.email_test_sent', {}, 'Test email sent.'))}
                >
                  {t('admin.service_settings.send_test_email', {}, 'Send test email')}
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={openEmailPreviewDrawer}
                >
                  {t('admin.service_settings.email_preview_open', {}, '预览邮件模板')}
                </button>
              </div>
            </section>
          </div>
      ) : null}

      <AdminWorkbenchDialog
        open={emailPreviewOpen}
        error={previewError}
        title={t('admin.service_settings.email_preview_title', {}, 'Preview email')}
        titleId="email-preview-drawer-title"
        headerAccessory={(
          <span className="truncate text-xs text-slate-500 dark:text-slate-400">
            {t(
              'admin.service_settings.email_preview_desc',
              {},
              'Uses the real backend template for preview only; it does not send email or save settings.'
            )}
          </span>
        )}
        saving={false}
        closeLabel={t('common.close', {}, 'Close')}
        cancelLabel={t('common.cancel', {}, 'Cancel')}
        saveLabel={t('admin.service_settings.email_preview_refresh', {}, 'Generate preview')}
        savingLabel={t('admin.service_settings.email_preview_loading', {}, 'Generating')}
        footerNotice={t(
          'admin.service_settings.email_preview_desc',
          {},
          'Uses the real backend template for preview only; it does not send email or save settings.'
        )}
        footerActions={(
          <div className="flex flex-wrap justify-end gap-2">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={previewLoading}
              onClick={() => void loadEmailPreview()}
            >
              {previewLoading
                ? t('admin.service_settings.email_preview_loading', {}, 'Generating')
                : t('admin.service_settings.email_preview_refresh', {}, 'Generate preview')}
            </button>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={closeEmailPreview}
            >
              {t('admin.service_settings.email_preview_close', {}, 'Close preview')}
            </button>
          </div>
        )}
        density="compact"
        contentMode="contained"
        onClose={closeEmailPreview}
        onSubmit={() => void loadEmailPreview()}
      >
            <div data-ui="email-preview-workspace-scroll" className="grid min-h-0 flex-1 overflow-y-auto overscroll-contain lg:grid-cols-[16rem_1fr] lg:overflow-hidden">
              <aside data-ui="email-preview-settings-scroll" className="space-y-3 border-b border-slate-200 pr-4 dark:border-slate-800 lg:overflow-auto lg:border-b-0 lg:border-r">
                <label className={labelClassName()}>
                  {t('admin.service_settings.email_preview_type_label', {}, '邮件类型')}
                  <select
                    className={fieldClassName()}
                    value={emailPreviewType}
                    disabled={previewLoading}
                    onChange={(event) => {
                      const nextType = event.target.value as EmailPreviewType;
                      setEmailPreviewType(nextType);
                      void loadEmailPreview(nextType);
                    }}
                  >
                    {emailPreviewOptions.map((option) => (
                      <option key={option.id} value={option.id}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>

                <div className="border-t border-slate-200 pt-3 text-sm dark:border-slate-800">
                  <p className="text-xs font-semibold uppercase tracking-[0.16em] text-slate-500 dark:text-slate-400">
                    {t('admin.service_settings.email_preview_inbox_label', {}, 'Inbox header')}
                  </p>
                  <dl className="mt-3 space-y-2">
                    <div>
                      <dt className="text-xs text-slate-500 dark:text-slate-400">
                        {t('admin.service_settings.email_preview_from', {}, 'From')}
                      </dt>
                      <dd className="break-all font-medium text-slate-900 dark:text-slate-100">
                        {emailPreview
                          ? `${emailPreview.from_name} <${emailPreview.from_email}>`
                          : `${emailForm.from_name || 'Npcink AI Cloud'} <${emailForm.from_email || 'auth@npc.ink'}>`}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-xs text-slate-500 dark:text-slate-400">
                        {t('admin.service_settings.email_preview_subject', {}, 'Subject')}
                      </dt>
                      <dd className="break-words font-medium text-slate-900 dark:text-slate-100">
                        {emailPreview?.subject || t(
                          'admin.service_settings.email_preview_not_loaded',
                          {},
                          '点击生成预览后显示主题'
                        )}
                      </dd>
                    </div>
                  </dl>
                </div>
              </aside>

              <div className="flex min-h-[24rem] flex-col overflow-hidden pl-4 lg:min-h-0">
                <div className="flex items-center justify-between border-b border-slate-200 bg-white pb-2 dark:border-slate-800 dark:bg-slate-950">
                  <div className="text-sm font-semibold text-slate-800 dark:text-slate-100">
                    {emailPreviewMode === 'html'
                      ? t('admin.service_settings.email_preview_html', {}, 'HTML 预览')
                      : t('admin.service_settings.email_preview_text', {}, '文本预览')}
                  </div>
                  <div className="inline-flex border border-slate-200 bg-slate-50 p-0.5 text-xs dark:border-slate-800 dark:bg-slate-900">
                    <button
                      type="button"
                      className={`rounded-md px-2 py-1 ${emailPreviewMode === 'html' ? 'bg-white text-slate-950 shadow-sm dark:bg-slate-700 dark:text-white' : 'text-slate-500 dark:text-slate-400'}`}
                      onClick={() => setEmailPreviewMode('html')}
                    >
                      HTML
                    </button>
                    <button
                      type="button"
                      className={`rounded-md px-2 py-1 ${emailPreviewMode === 'text' ? 'bg-white text-slate-950 shadow-sm dark:bg-slate-700 dark:text-white' : 'text-slate-500 dark:text-slate-400'}`}
                      onClick={() => setEmailPreviewMode('text')}
                    >
                      Text
                    </button>
                  </div>
                </div>
                {emailPreview ? (
                  emailPreviewMode === 'html' ? (
                    <iframe
                      title={t('admin.service_settings.email_preview_iframe_title', {}, 'Email HTML preview')}
                      sandbox=""
                      className="min-h-0 flex-1 bg-white"
                      srcDoc={emailPreview.html}
                    />
                  ) : (
                    <pre data-ui="email-preview-content-scroll" className="min-h-0 flex-1 overflow-auto whitespace-pre-wrap bg-white p-5 text-sm leading-6 text-slate-800 dark:bg-slate-950 dark:text-slate-100">
                      {emailPreview.text}
                    </pre>
                  )
                ) : (
                  <div className="flex min-h-[24rem] flex-1 items-center justify-center px-6 text-center text-sm text-slate-500 dark:text-slate-400">
                    {t(
                      'admin.service_settings.email_preview_empty',
                      {},
                      '选择邮件类型并生成预览，确认收件箱显示、主题和正文是否合适。'
                    )}
                  </div>
                )}
              </div>
            </div>
      </AdminWorkbenchDialog>

      {activeTab === 'payment' ? (
          <div id="service-settings-payment" aria-labelledby="service-settings-tab-payment" className="space-y-4" role="tabpanel">
            <section className="space-y-4">
              <div className="flex min-w-0 items-baseline gap-3">
                <h2 className="shrink-0 text-base font-semibold text-slate-950 dark:text-white">
                  {t('admin.service_settings.alipay_title', {}, '支付宝支付')}
                </h2>
                <p className="truncate text-xs text-slate-500 dark:text-slate-400">
                  {t('admin.service_settings.alipay_desc', {}, '保存支付宝网页支付所需凭证。密钥加密存储，不会在页面回显。')}
                </p>
              </div>

              {activeStateNotice}

              <div
                data-ui="service-settings-high-risk"
                className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-900/70 dark:bg-amber-950/25 dark:text-amber-100"
              >
                <p className="font-semibold">
                  {t('admin.service_settings.payment_high_risk_title', {}, 'High-risk payment configuration')}
                </p>
                <p className="mt-1 leading-6">
                  {t('admin.service_settings.payment_high_risk_desc', {}, 'Changing application keys or callback identity can interrupt payment confirmation. Save first, run the configuration check, and treat the server notify callback as the payment truth.')}
                </p>
              </div>

              <form className="grid gap-4 lg:grid-cols-2" noValidate
              onFocusCapture={handleValidationInput} onInputCapture={handleValidationInput}
              onBlurCapture={handleValidationBlur} onSubmit={(event) => void submitAlipay(event)}>
                <label className={labelClassName()}>
                  App ID
                  <input
                    className={fieldClassName()}
                    data-validation-field="app_id" value={alipayForm.app_id}
                    disabled={loading}
                    onChange={(event) => setAlipayForm((current) => ({ ...current, app_id: event.target.value }))}
                  />
                </label>
                <section className="rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm dark:border-slate-800 dark:bg-slate-950/60 lg:col-span-2">
                  <div className="flex flex-col gap-1">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <h3 className="font-medium text-slate-700 dark:text-slate-200">
                        {t('admin.service_settings.alipay_callback_urls_title', {}, '支付宝支付回调地址')}
                      </h3>
                      <span data-ui="alipay-callback-help" className="inline-flex items-center">
                        <AdminHelpTip label={t('admin.service_settings.alipay_callback_help_label', {}, 'About Alipay callback URLs')}>
                          {t('admin.service_settings.alipay_callback_console_guidance', {}, '这两个地址会随每笔网页支付请求发送给支付宝，不需要填写支付宝开放平台的“授权回调地址”。如控制台单独要求“异步通知地址”，请填左侧地址；“同步跳转地址”才填右侧地址。')}
                          {' '}
                          {savedPortalPublicBaseUrl ? t('admin.service_settings.alipay_callback_base_ready', {}, 'notify_url 和 return_url 会从已保存的公网基础地址自动生成。') : null}
                          <span className="mt-2 block">
                            {t('admin.service_settings.alipay_notify_url_label', {}, '异步通知地址')}
                            {': '}
                            {t('admin.service_settings.alipay_notify_url_hint', {}, '支付宝服务端通知支付结果；这是唯一的支付确认依据。')}
                            {' '}
                            {t('admin.service_settings.alipay_return_url_label', {}, '同步返回地址')}
                            {': '}
                            {t('admin.service_settings.alipay_return_url_hint', {}, '用户支付后返回 Portal；只用于页面提示，不代表支付成功。')}
                          </span>
                        </AdminHelpTip>
                      </span>
                    </div>
                    <p className="font-mono text-xs text-slate-600 dark:text-slate-300">
                      {t('admin.service_settings.alipay_callback_base_label', {}, '回调基础地址')}: {savedPortalPublicBaseUrl || t('admin.service_settings.alipay_callback_base_missing', {}, '尚未设置')}
                    </p>
                    {!savedPortalPublicBaseUrl ? (
                      <p className="mt-1 text-xs text-slate-700 dark:text-slate-300">
                        {t('admin.service_settings.alipay_callback_base_required', {}, '请先在“门户地址”中显式保存公网基础地址；不会使用当前浏览器地址。')}
                      </p>
                    ) : null}
                  </div>
                  <div className="mt-4 border-t border-slate-200 pt-4 dark:border-slate-800">
                    <div className="grid gap-4 md:grid-cols-2">
                      <div className={labelClassName()}>
                        <span>{t('admin.service_settings.alipay_notify_url_label', {}, '异步通知地址')}</span>
                        <div className="mt-1 grid gap-2 sm:grid-cols-[1fr_auto]">
                          <input
                            className={fieldClassName()}
                            value={resolvedAlipayNotifyUrl}
                            readOnly
                            disabled={loading}
                            placeholder={t('admin.service_settings.alipay_url_placeholder', {}, '保存门户基础地址后自动生成')}
                          />
                          <button
                            type="button"
                            className="btn btn-secondary"
                            disabled={!resolvedAlipayNotifyUrl}
                            onClick={() => void copyText(resolvedAlipayNotifyUrl, t('admin.service_settings.alipay_notify_copied', {}, '支付宝异步通知地址已复制。'))}
                          >
                            {t('common.copy', {}, 'Copy')}
                          </button>
                        </div>
                      </div>
                      <div className={labelClassName()}>
                        <span>{t('admin.service_settings.alipay_return_url_label', {}, '同步返回地址')}</span>
                        <div className="mt-1 grid gap-2 sm:grid-cols-[1fr_auto]">
                          <input
                            className={fieldClassName()}
                            value={resolvedAlipayReturnUrl}
                            readOnly
                            disabled={loading}
                            placeholder={t('admin.service_settings.alipay_url_placeholder', {}, '保存门户基础地址后自动生成')}
                          />
                          <button
                            type="button"
                            className="btn btn-secondary"
                            disabled={!resolvedAlipayReturnUrl}
                            onClick={() => void copyText(resolvedAlipayReturnUrl, t('admin.service_settings.alipay_return_copied', {}, '支付宝同步返回地址已复制。'))}
                          >
                            {t('common.copy', {}, 'Copy')}
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>
                </section>

                <div className="contents" data-validation-field="private_key">
<AdminCredentialField
                  mode={secretConfigured.alipayPrivateKey ? 'edit' : 'create'}
                  revealed={alipayPrivateKeyRevealed}
                  value={alipayForm.private_key}
                  label={`${t('admin.service_settings.alipay_private_key_label', {}, 'Application private key')} ${secretConfigured.alipayPrivateKey
                    ? t('admin.service_settings.secret_configured_suffix', {}, '(configured)')
                    : t('admin.service_settings.secret_missing_suffix', {}, '(not configured)')}`}
                  unchangedLabel={t('admin.service_settings.credential_unchanged', {}, 'Current saved credential remains unchanged')}
                  replaceLabel={t('admin.service_settings.replace_credential', {}, 'Replace credential')}
                  cancelReplacementLabel={t('admin.service_settings.cancel_credential_replacement', {}, 'Cancel replacement')}
                  keepCurrentPlaceholder={t('admin.service_settings.secret_keep_placeholder', {}, 'Leave empty to keep the current key')}
                  density="compact"
                  multiline
                  onChange={(value) => setAlipayForm((current) => ({ ...current, private_key: value }))}
                  onReveal={() => setAlipayPrivateKeyRevealed(true)}
                  onCancelReplacement={() => {
                    setAlipayPrivateKeyRevealed(false);
                    setAlipayForm((current) => ({ ...current, private_key: '' }));
                  }}
                />
              </div>
                <div className="contents" data-validation-field="public_key">
<AdminCredentialField
                  mode={secretConfigured.alipayPublicKey ? 'edit' : 'create'}
                  revealed={alipayPublicKeyRevealed}
                  value={alipayForm.public_key}
                  label={`${t('admin.service_settings.alipay_public_key_label', {}, 'Alipay public key')} ${secretConfigured.alipayPublicKey
                    ? t('admin.service_settings.secret_configured_suffix', {}, '(configured)')
                    : t('admin.service_settings.secret_missing_suffix', {}, '(not configured)')}`}
                  unchangedLabel={t('admin.service_settings.credential_unchanged', {}, 'Current saved credential remains unchanged')}
                  replaceLabel={t('admin.service_settings.replace_credential', {}, 'Replace credential')}
                  cancelReplacementLabel={t('admin.service_settings.cancel_credential_replacement', {}, 'Cancel replacement')}
                  keepCurrentPlaceholder={t('admin.service_settings.secret_keep_placeholder', {}, 'Leave empty to keep the current key')}
                  density="compact"
                  multiline
                  onChange={(value) => setAlipayForm((current) => ({ ...current, public_key: value }))}
                  onReveal={() => setAlipayPublicKeyRevealed(true)}
                  onCancelReplacement={() => {
                    setAlipayPublicKeyRevealed(false);
                    setAlipayForm((current) => ({ ...current, public_key: '' }));
                  }}
                />
              </div>

                <div className="flex flex-col gap-3 border-t border-slate-200 pt-4 dark:border-slate-800 lg:col-span-2 lg:flex-row lg:items-center lg:justify-between">
                  <div className="inline-flex items-center gap-2 text-sm text-slate-700 dark:text-slate-200">
                    <button
                      type="button"
                      role="switch"
                      aria-label={t('admin.service_settings.alipay_toggle_label', {}, '启用支付宝支付')}
                      aria-checked={alipayForm.enabled}
                      className={switchButtonClassName(alipayForm.enabled)}
                      disabled={loading}
                      onClick={() => setAlipayForm((current) => ({ ...current, enabled: !current.enabled }))}
                    >
                      <span className={switchKnobClassName(alipayForm.enabled)} />
                    </button>
                    {t('admin.service_settings.alipay_enabled_label', {}, '启用支付宝支付')}
                  </div>
                  <div className="flex flex-wrap justify-end gap-2">
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={saving === 'alipay-test' || activeGroupDirty || activeValidationIssues.length > 0}
                      onClick={() => postJson('/api/admin/service-settings/alipay-payment/test', {}, 'alipay-test', t('admin.service_settings.alipay_test_done', {}, '支付宝配置检查完成。'))}
                    >
                      {saving === 'alipay-test'
                        ? t('admin.service_settings.checking', {}, 'Checking')
                        : t('admin.service_settings.check_alipay', {}, '检查支付宝配置')}
                    </button>
                    <button type="submit" className="btn btn-primary" disabled={saving === 'alipay-payment' || !activeGroupDirty}>
                      {saving === 'alipay-payment'
                        ? t('admin.service_settings.saving', {}, 'Saving')
                        : t('admin.service_settings.save_alipay', {}, '保存支付宝配置')}
                    </button>
                  </div>
                </div>
              </form>
            </section>
          </div>
      ) : null}

      </AdminSettingsWorkbench>
      </fieldset>

      <AdminWorkbenchDialog
        open={providerBudgetAddOpen && !providerBudgetProtected}
        error={providerBudgetAddError}
        title={t('admin.service_settings.provider_budget_add_title', {}, 'Add supplier budget')}
        titleId="provider-budget-add-dialog-title"
        saving={false}
        closeLabel={t('common.close', {}, 'Close')}
        cancelLabel={t('admin.service_settings.provider_budget_add_cancel', {}, 'Cancel')}
        saveLabel={t('admin.service_settings.provider_budget_add_save', {}, 'Add supplier')}
        savingLabel={t('admin.service_settings.provider_budget_add_save', {}, 'Add supplier')}
        footerNotice={t(
          'admin.service_settings.provider_budget_add_footer',
          {},
          'This adds the row to the current draft. Click Save estimated budget on the page to apply it.'
        )}
        width="compact"
        density="compact"
        onClose={closeProviderBudgetAdd}
        onSubmit={submitProviderBudgetAdd}
      >
        <p className="text-sm text-slate-500 dark:text-slate-400">
          {t('admin.service_settings.provider_budget_add_desc', {}, 'Choose a connected supplier and set the estimated daily and monthly limits before adding it to this draft.')}
        </p>
        <label className={labelClassName()}>
          {t('admin.service_settings.provider_budget_provider_id', {}, 'Supplier')}
          <select
            className={fieldClassName()}
            value={providerBudgetAddForm.provider_id}
            aria-label={t('admin.service_settings.provider_budget_provider_id', {}, 'Supplier')}
            onChange={(event) => {
              setProviderBudgetAddError('');
              setProviderBudgetAddForm((current) => ({ ...current, provider_id: event.target.value }));
            }}
          >
            <option value="">{t('admin.service_settings.provider_budget_select_provider', {}, 'Select a supplier')}</option>
            {providerBudgetOptions(data?.settings.provider_budget.runtime?.connections || []).map((option) => (
              <option
                key={option.value}
                value={option.value}
                disabled={providerBudgetForm.providers.some((provider) => provider.provider_id === option.value)}
              >
                {option.label}
              </option>
            ))}
          </select>
        </label>
        <label className={labelClassName()}>
          {t('admin.service_settings.provider_budget_account_class', {}, 'Account type')}
          <select
            className={fieldClassName()}
            value={providerBudgetAddForm.account_class}
            aria-label={t('admin.service_settings.provider_budget_account_class', {}, 'Account type')}
            onChange={(event) => {
              setProviderBudgetAddError('');
              setProviderBudgetAddForm((current) => ({ ...current, account_class: event.target.value as 'paid' | 'test' }));
            }}
          >
            <option value="paid">{t('admin.service_settings.provider_budget_paid', {}, 'Paid')}</option>
            <option value="test">{t('admin.service_settings.provider_budget_test', {}, 'Test')}</option>
          </select>
        </label>
        <label className={labelClassName()}>
          {t('admin.service_settings.provider_budget_daily_limit', {}, 'Daily estimate limit (USD)')}
          <input
            className={fieldClassName()}
            type="number"
            min="0"
            step="0.01"
            value={providerBudgetAddForm.daily_usd}
            aria-label={t('admin.service_settings.provider_budget_daily_limit', {}, 'Daily estimate limit (USD)')}
            onChange={(event) => {
              setProviderBudgetAddError('');
              setProviderBudgetAddForm((current) => ({ ...current, daily_usd: event.target.value }));
            }}
          />
        </label>
        <label className={labelClassName()}>
          {t('admin.service_settings.provider_budget_monthly_limit', {}, 'Monthly estimate limit (USD)')}
          <input
            className={fieldClassName()}
            type="number"
            min="0"
            step="0.01"
            value={providerBudgetAddForm.monthly_usd}
            aria-label={t('admin.service_settings.provider_budget_monthly_limit', {}, 'Monthly estimate limit (USD)')}
            onChange={(event) => {
              setProviderBudgetAddError('');
              setProviderBudgetAddForm((current) => ({ ...current, monthly_usd: event.target.value }));
            }}
          />
        </label>
      </AdminWorkbenchDialog>

      <ConfirmModal
        isOpen={pendingTab !== null}
        title={t('admin.service_settings.unsaved_switch_title', {}, 'Discard unsaved changes?')}
        message={t(
          'admin.service_settings.unsaved_switch_desc',
          {},
          'Opening another configuration group will discard the edits in this group. Saved settings are not affected.'
        )}
        confirmLabel={t('admin.service_settings.discard_and_switch', {}, 'Discard and switch')}
        cancelLabel={t('common.cancel', {}, 'Cancel')}
        variant="danger"
        onClose={() => setPendingTab(null)}
        onConfirm={() => {
          const nextTab = pendingTab;
          restoreActiveGroup();
          setPendingTab(null);
          if (nextTab) {
            persistServiceSettingsTab(pathname, nextTab);
          }
        }}
      />

      <ConfirmModal
        isOpen={Boolean(pendingNavigationHref)}
        title={t('admin.service_settings.unsaved_leave_title', {}, 'Leave with unsaved changes?')}
        message={t(
          'admin.service_settings.unsaved_leave_desc',
          {},
          'Leaving this page will discard the edits in the current group. Saved service settings are not affected.'
        )}
        confirmLabel={t('admin.service_settings.discard_and_leave', {}, 'Discard and leave')}
        cancelLabel={t('common.cancel', {}, 'Cancel')}
        variant="danger"
        onClose={cancelNavigation}
        onConfirm={() => {
          const href = pendingNavigationHref;
          restoreActiveGroup();
          setPendingNavigationHref('');
          confirmNavigation(href);
        }}
      />

      <ConfirmModal
        isOpen={providerBudgetDisableConfirmOpen && !providerBudgetProtected}
        title={t(
          'admin.service_settings.provider_budget_disable_title',
          {},
          'Disable Provider budget protection?'
        )}
        message={t(
          'admin.service_settings.provider_budget_disable_desc',
          {},
          'New Provider calls will no longer be stopped by this account budget. Existing usage records and limits remain available for review.'
        )}
        confirmLabel={t(
          'admin.service_settings.provider_budget_disable_confirm',
          {},
          'Disable protection'
        )}
        cancelLabel={t('common.cancel', {}, 'Cancel')}
        variant="danger"
        onClose={() => setProviderBudgetDisableConfirmOpen(false)}
        onConfirm={() => {
          setProviderBudgetDisableConfirmOpen(false);
          // Protection can change while the confirmation is open. Read the
          // authoritative policy again before authorizing a disable PATCH.
          void loadProviderBudgetRuntime().then((allowed) => {
            if (allowed) saveProviderBudget();
          });
        }}
      />
    </BackofficePageStack>
  );
}
