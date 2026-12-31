'use client';

import Link from 'next/link';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AdminConfigurationRow,
  AdminConfigurationTable,
} from '@/components/admin/AdminConfigurationTable';
import { AdminCredentialField } from '@/components/admin/AdminCredentialField';
import { AdminHelpTip } from '@/components/admin/AdminHelpTip';
import { AdminDataTableFrame } from '@/components/admin/AdminDataTableFrame';
import { AdminRouteSkeleton } from '@/components/admin/AdminRouteSkeleton';
import { AdminWorkbenchDialog } from '@/components/admin/AdminWorkbenchDialog';
import { ConfirmModal } from '@/components/ui/Modal';
import {
  BackofficePageHeader,
  BackofficeDiagnosticNotice,
  BackofficePageStack,
  BackofficeSectionPanel,
} from '@/components/backoffice/BackofficeScaffold';
import { BackofficeStatusBadge } from '@/components/backoffice/BackofficeStatusBadge';
import { supplierName } from '@/features/admin/supplier-name';
import { useLocale } from '@/contexts/LocaleContext';
import { useAdminNavigationGuard } from '@/hooks/useAdminNavigationGuard';
import { createApiClient } from '@/lib/api-client';
import { resolveUiErrorMessage } from '@/lib/errors';

type ServiceCategory = 'search' | 'image' | 'agent';

const externalServicesClient = createApiClient({ idempotencyPrefix: 'external_services' });

type ProviderConnection = {
  connection_id: string;
  provider_id: string;
  provider_type: string;
  kind: string;
  display_name: string;
  enabled: boolean;
  configured: boolean;
  status: string;
  verification_status?: string;
  attention_required?: boolean;
  last_error_code?: string;
  base_url: string;
  source_role: string;
  capability_ids: string[];
  runtime_profile_ids: string[];
  config?: Record<string, unknown>;
  metadata?: Record<string, unknown>;
  runtime_effective?: boolean;
  runtime_effective_reason?: string;
  priced_search_sources?: string[];
};

type ServiceOption = {
  id: string;
  category: ServiceCategory;
  label: string;
  description: string;
  descriptionZh: string;
  kind: 'web_search_provider' | 'image_source_provider' | 'managed_agent_account';
  baseUrl: string;
  capabilityIds: string[];
  runtimeProfileIds: string[];
  role: 'primary' | 'retired' | 'selectable';
  credentialName?: string;
  credentialHelpUrl?: string;
  retired?: ProviderConnection;
};

type RowFeedback = {
  tone: 'success' | 'error' | 'warning';
  message: string;
};

const SERVICE_OPTIONS: ServiceOption[] = [
  { id: 'deepseek_search', category: 'search', label: 'DeepSeek', description: 'Test checks general search only, not page previews.', descriptionZh: '测试仅验证通搜，不验证单页预览。', kind: 'web_search_provider', baseUrl: 'https://api.deepseek.com', capabilityIds: ['web_search'], runtimeProfileIds: ['web-search.managed'], role: 'primary' },
  { id: 'zhihu', category: 'search', label: 'Zhihu Open Platform', description: 'Test checks content search only, not the manual hot list.', descriptionZh: '测试仅验证内容搜索，不验证手动热榜。', kind: 'web_search_provider', baseUrl: 'https://developer.zhihu.com', capabilityIds: ['web_search'], runtimeProfileIds: ['web-search.managed'], role: 'primary', credentialName: 'Access Secret', credentialHelpUrl: 'https://developer.zhihu.com/docs' },
  { id: 'unsplash', category: 'image', label: 'Unsplash', description: 'Search this source only when selected. No automatic fallback.', descriptionZh: '选中后只搜索此图库，不自动切换来源。', kind: 'image_source_provider', baseUrl: 'https://api.unsplash.com', capabilityIds: ['image_source'], runtimeProfileIds: ['image-source.managed'], role: 'selectable', credentialName: 'Access Key', credentialHelpUrl: 'https://unsplash.com/oauth/applications' },
  { id: 'pixabay', category: 'image', label: 'Pixabay', description: 'Search this source only when selected. No automatic fallback.', descriptionZh: '选中后只搜索此图库，不自动切换来源。', kind: 'image_source_provider', baseUrl: 'https://pixabay.com/api', capabilityIds: ['image_source'], runtimeProfileIds: ['image-source.managed'], role: 'selectable', credentialName: 'API Key', credentialHelpUrl: 'https://pixabay.com/api/docs/' },
  { id: 'pexels', category: 'image', label: 'Pexels', description: 'Search this source only when selected. No automatic fallback.', descriptionZh: '选中后只搜索此图库，不自动切换来源。', kind: 'image_source_provider', baseUrl: 'https://api.pexels.com/v1', capabilityIds: ['image_source'], runtimeProfileIds: ['image-source.managed'], role: 'selectable', credentialName: 'API Key', credentialHelpUrl: 'https://www.pexels.com/api/key/' },
];

const searchItems = {
  deepseek_search: [
    { id: 'deepseek_search', field: 'query_price_cny', zh: '通搜', en: 'Search', price: 0.005 },
    { id: 'deepseek_fetch', field: 'page_price_cny', zh: '单页', en: 'Page', price: 0.005 },
  ],
  zhihu: [
    { id: 'zhihu_search', field: 'zhihu_search', zh: '内容', en: 'Content', price: 0.02 },
    { id: 'zhihu_hot_list', field: 'zhihu_hot_list', zh: '手动热榜', en: 'Manual hot list', price: 0.01 },
  ],
};

function itemsFor(id: string) {
  return id === 'zhihu' || id === 'deepseek_search' ? searchItems[id] : [];
}

function quotesFor(id: string, config: Record<string, unknown> = {}) {
  return (id === 'zhihu' ? config.query_prices_cny ?? {} : config) as Record<string, { amount: number }>;
}

function connectionFor(option: ServiceOption, connections: ProviderConnection[]) {
  return option.retired ?? connections.find((connection) => connection.kind === option.kind && connection.provider_id === option.id);
}

function isProviderConnection(value: unknown): value is ProviderConnection {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  const item = value as Record<string, unknown>;
  return ['connection_id', 'provider_id', 'provider_type', 'kind', 'display_name', 'status', 'base_url', 'source_role']
    .every(key => typeof item[key] === 'string')
    && Boolean(item.connection_id && item.provider_id && item.kind)
    && (item.priced_search_sources === undefined || Array.isArray(item.priced_search_sources))
    && typeof item.enabled === 'boolean' && typeof item.configured === 'boolean'
    && [item.capability_ids, item.runtime_profile_ids].every(ids => Array.isArray(ids) && ids.every(id => typeof id === 'string'))
    && [item.config, item.metadata].every(record => record === undefined || (record !== null && typeof record === 'object' && !Array.isArray(record)));
}

export default function ExternalServicesPage() {
  const { locale, t } = useLocale();
  const zh = locale.startsWith('zh');
  const copy = useCallback((key: string, zhText: string, enText: string) => t(key, {}, zh ? zhText : enText), [t, zh]);
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const [agentEndpoint, setAgentEndpoint] = useState('');
  const requested = searchParams.get('category');
  const category: ServiceCategory = requested === 'image' || (requested === 'agent' && agentEndpoint) ? requested : 'search';
  const categories: ServiceCategory[] = ['search', 'image'];
  const agentTitle = zh ? '托管 Agent' : 'Managed Agent';
  const [hasLoaded, setHasLoaded] = useState(false);
  const [snapshotCurrent, setSnapshotCurrent] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const readRevision = useRef(0);
  const mutationRunning = useRef(false);
  const [connections, setConnections] = useState<ProviderConnection[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState<Record<string, RowFeedback>>({});
  const [editingId, setEditingId] = useState('');
  const [draftEnabled, setDraftEnabled] = useState(false);
  const [draftPrices, setDraftPrices] = useState<Record<string, { checked: boolean; text: string }>>({});
  const [draftCredential, setDraftCredential] = useState('');
  const [credentialRevealed, setCredentialRevealed] = useState(false);
  const [dialogError, setDialogError] = useState('');
  const [confirmingClear, setConfirmingClear] = useState(false);
  const [discardConfirmationOpen, setDiscardConfirmationOpen] = useState(false);
  const [pendingNavigationHref, setPendingNavigationHref] = useState('');

  const loadConnections = useCallback(async () => {
    const revision = ++readRevision.current;
    setRefreshing(true);
    setSnapshotCurrent(false);
    setError('');
    try {
      const response = await externalServicesClient.request<{ connections?: ProviderConnection[]; managed_agent_endpoint?: string }>(
        '/api/admin/provider-connections'
      );
      if (!Array.isArray(response.data?.connections) || !response.data.connections.every(isProviderConnection)) throw new Error('Invalid connection directory');
      if (revision !== readRevision.current) return false;
      setAgentEndpoint(typeof response.data.managed_agent_endpoint === 'string' ? response.data.managed_agent_endpoint : '');
      setConnections(response.data.connections);
      setHasLoaded(true);
      setSnapshotCurrent(true);
      setFeedback(current => Object.fromEntries(Object.entries(current).filter(([, item]) => item.tone !== 'warning')));
      return true;
    } catch (loadError) {
      if (revision === readRevision.current) setError(resolveUiErrorMessage(loadError, copy('admin.external_services.load_error', '加载外部服务失败。', 'Failed to load external services.')));
      return false;
    } finally {
      if (revision === readRevision.current) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, [copy]);

  useEffect(() => {
    void loadConnections();
    return () => { readRevision.current += 1; };
  }, [loadConnections]);

  function setCategory(value: ServiceCategory) {
    const params = new URLSearchParams(searchParams.toString());
    params.set('category', value);
    router.push(`${pathname}?${params.toString()}`, { scroll: false });
  }

  const actionsBlocked = !snapshotCurrent || refreshing || busy !== '';

  const visibleOptions = useMemo<ServiceOption[]>(() => {
    if (category === 'agent' && agentEndpoint) return [{
      id: 'zhipu', category, label: 'Zhipu', kind: 'managed_agent_account', baseUrl: agentEndpoint,
      descriptionZh: '执行前需配置供应商预算并单独授权。',
      description: 'Execution requires a supplier budget and separate approval.',
      capabilityIds: [], runtimeProfileIds: [], role: 'primary',
    } satisfies ServiceOption];
    const options = SERVICE_OPTIONS.filter(option => option.category === category);
    if (category === 'search') for (const row of connections) {
      if (row.kind !== 'web_search_provider' || SERVICE_OPTIONS.some(o => o.kind === row.kind && o.id === row.provider_id)) continue;
      options.push({
        id: `retired:${row.connection_id}`, category, kind: row.kind, label: row.display_name,
        role: 'retired', retired: row, baseUrl: row.base_url,
        capabilityIds: row.capability_ids, runtimeProfileIds: row.runtime_profile_ids,
        description: row.connection_id, descriptionZh: row.connection_id,
      });
    }
    return options;
  }, [category, connections, agentEndpoint]);
  const editingOption = visibleOptions.find(option => option.id === editingId);
  const providerName = (option: ServiceOption) => supplierName(option.id, option.label, zh);
  const credentialLabel = editingOption?.id === 'zhihu' && editingOption.credentialName
    ? editingOption.credentialName : copy('admin.external_services.credential', 'API Key / Token', 'API key / token');
  const sharedKey = editingId === 'deepseek_search';
  function roleLabel(option: ServiceOption) {
    if (option.category === 'agent') return zh ? '智能提问' : 'Smart Ask';
    if (option.retired) return zh ? '已退役' : 'Retired';
    if (option.category === 'image') return copy('admin.external_services.role_selectable', '单选来源', 'Single source');
    return option.id === 'zhihu' ? (zh ? '内容与手动热榜' : 'Content & manual hot list') : (zh ? '通搜与单页预览' : 'Search & page preview');
  }
  function verified(row?: ProviderConnection) {
    const probe = itemsFor(row?.provider_id ?? '')[0];
    return row?.enabled && row.configured && row.verification_status === 'passed'
      && !row.attention_required && row.status === 'ready'
      && (!probe || row.priced_search_sources?.includes(probe.id));
  }
  function verifiedLabel(id: string) {
    if (id === 'deepseek_search') return zh ? '仅通搜通过' : 'Verified: search only';
    if (id === 'zhihu') return zh ? '仅内容通过' : 'Verified: content only';
    return copy('admin.external_services.verification_passed', '验证通过', 'Verified');
  }
  const editingConnection = editingOption ? connectionFor(editingOption, connections) : undefined;
  const priceRows = itemsFor(editingId).map(item => {
    const saved = quotesFor(editingId, editingConnection?.config)[item.field]?.amount;
    const priced = Boolean(editingConnection?.priced_search_sources?.includes(item.id));
    const initial = typeof saved === 'number' ? saved.toFixed(9).replace(/\.?0+$/, '') : String(item.price);
    const { checked, text } = draftPrices[item.id] ?? { checked: priced, text: initial };
    return { ...item, saved, priced, checked, text, label: zh ? item.zh : item.en,
      changed: checked !== priced || (checked && text !== initial) };
  });
  const priceChanged = priceRows.some(row => row.changed);
  const editorDirty = Boolean(
    editingOption
    && ((!editingOption.retired && draftEnabled !== Boolean(editingConnection?.enabled)) || draftCredential || priceChanged)
  );
  const { confirmNavigation, cancelNavigation } = useAdminNavigationGuard(
    editorDirty, setPendingNavigationHref, href => router.push(href),
  );
  const readyCount = SERVICE_OPTIONS.filter(option => verified(connectionFor(option, connections))).length;

  function setRowFeedback(optionId: string, next: RowFeedback) {
    setFeedback((current) => ({ ...current, [optionId]: next }));
  }

  function openEditor(option: ServiceOption) {
    if (actionsBlocked || mutationRunning.current) return;
    const connection = connectionFor(option, connections);
    setEditingId(option.id);
    setDraftPrices({});
    setDraftEnabled(!option.retired && Boolean(connection?.enabled));
    setDraftCredential('');
    setCredentialRevealed(false);
    setDialogError('');
    setConfirmingClear(false);
    setDiscardConfirmationOpen(false);
  }

  function discardEditor() {
    setEditingId('');
    setDraftCredential('');
    setCredentialRevealed(false);
    setDialogError('');
    setConfirmingClear(false);
    setDiscardConfirmationOpen(false);
  }

  function closeEditor() {
    if (busy) return;
    if (editorDirty) {
      setDiscardConfirmationOpen(true);
      return;
    }
    discardEditor();
  }

  async function saveOption(option: ServiceOption, enabled: boolean, clearCredential = false) {
    if (actionsBlocked || mutationRunning.current) return;
    const existing = connectionFor(option, connections);
    const credential = sharedKey ? undefined : clearCredential ? '' : draftCredential.trim() || undefined;
    if (!clearCredential && draftCredential !== '' && !credential) {
      setDialogError(copy('admin.external_services.credential_blank', '凭据不能只有空白字符。请填写新凭据，或取消替换以保留原值。', 'Credentials cannot contain only whitespace. Enter a new credential or cancel replacement to keep the saved value.'));
      return;
    }
    if (enabled && !credential && !existing?.configured && (!sharedKey || existing)) {
      if (sharedKey) {
        setDialogError(zh ? '请先在 AI 资源中配置 DeepSeek 模型密钥。' : 'Configure the DeepSeek model key in AI resources first.');
        return;
      }
      setDialogError(copy('admin.external_services.credential_required', '启用前请填写凭据。', 'Enter the credential before enabling this service.'));
      return;
    }
    const config = { ...existing?.config };
    if (priceChanged && !clearCredential) {
      const quotes: Record<string, unknown> = sharedKey ? config : { ...quotesFor(option.id, config) };
      for (const { field, checked, text, label, changed } of priceRows) {
        if (!changed) continue;
        if (!checked) {
          delete quotes[field];
          continue;
        }
        const amount = Number(text);
        if (!/^\d+(?:\.\d{1,9})?$/.test(text.trim()) || amount > 4_000_000) {
          setDialogError(zh ? `${label}单价须为 0 至 4000000 元，最多 9 位小数。` : `${label}: enter 0 to 4000000 CNY with up to 9 decimals.`);
          return;
        }
        quotes[field] = { unit: field === 'page_price_cny' ? 'CNY/page' : 'CNY/query', amount, provider_id: option.id, base_url: option.baseUrl };
      }
      if (option.id === 'zhihu') config.query_prices_cny = quotes;
    }
    mutationRunning.current = true;
    readRevision.current += 1;
    setBusy(`${clearCredential ? 'clear' : 'save'}:${option.id}`);
    setDialogError('');
    try {
      await externalServicesClient.request<unknown>(
        existing ? `/api/admin/provider-connections/${encodeURIComponent(existing.connection_id)}` : '/api/admin/provider-connections',
        {
          method: existing ? 'PATCH' : 'POST',
          body: {
            connection_id: existing?.connection_id || (option.category === 'agent' ? option.id : `external_${option.id}`),
            provider_id: option.retired?.provider_id ?? option.id,
            provider_type: option.kind,
            kind: option.kind,
            display_name: option.label,
            enabled: clearCredential ? false : enabled,
            base_url: option.baseUrl,
            source_role: existing?.source_role ?? 'execution_source',
            capability_ids: option.capabilityIds,
            runtime_profile_ids: option.runtimeProfileIds,
            config: option.category === 'agent' ? {} : config,
            metadata: option.category === 'agent' ? {} : existing?.metadata ?? { ui_source: 'external_services', service_role: option.role },
            credential,
          },
        }
      );
      const savedMessage = clearCredential
        ? copy('admin.external_services.cleared', '凭据已清除，服务已停用。', 'Credential cleared and service disabled.')
        : copy('admin.external_services.saved', '外部服务设置已保存。', 'External service settings saved.');
      const refreshed = await loadConnections();
      setRowFeedback(option.id, {
        tone: refreshed ? 'success' : 'warning',
        message: refreshed ? savedMessage : copy('admin.external_services.saved_read_failed', '设置已保存，但最新状态读取失败。请重试读取，无需再次保存。', 'Settings were saved, but the latest state could not be read. Retry reading; do not save again.'),
      });
      setEditingId('');
      setDraftCredential('');
      setCredentialRevealed(false);
      setConfirmingClear(false);
    } catch (saveError) {
      setDialogError(resolveUiErrorMessage(saveError, copy('admin.external_services.save_error', '保存外部服务失败。', 'Failed to save external service.')));
    } finally {
      mutationRunning.current = false;
      setBusy('');
    }
  }

  async function testOption(option: ServiceOption) {
    if (actionsBlocked || mutationRunning.current) return;
    const connection = connectionFor(option, connections);
    if (!connection) return;
    mutationRunning.current = true;
    setBusy(`test:${option.id}`);
    setRowFeedback(option.id, { tone: 'success', message: copy('common.testing', '测试中…', 'Testing…') });
    try {
      const result = await externalServicesClient.request<{ ok: boolean }>(
        `/api/admin/provider-connections/${encodeURIComponent(connection.connection_id)}/test`,
        { method: 'POST' }
      );
      if (result.data?.ok !== true) throw new Error(zh ? '连接测试未通过' : 'Connection test failed');
      setRowFeedback(option.id, {
        tone: 'success',
        message: option.role === 'primary' ? verifiedLabel(option.id) : copy('admin.external_services.test_passed', '连接测试通过。', 'Connection test passed.'),
      });
      await loadConnections();
    } catch (testError) {
      setRowFeedback(option.id, {
        tone: 'error',
        message: resolveUiErrorMessage(testError, copy('admin.external_services.test_error', '连接测试失败。', 'Connection test failed.'), t),
      });
      await loadConnections();
    } finally {
      mutationRunning.current = false;
      setBusy('');
    }
  }

  if (loading) return <AdminRouteSkeleton />;

  return (
    <BackofficePageStack data-page-model="configuration" data-external-services-page>
      <BackofficePageHeader
        title={category === 'agent' ? agentTitle : copy('admin.external_services.title', '搜索与图片', 'Search & images')}
        description={category === 'agent' ? (zh ? '管理智能提问使用的供应商账户。' : 'Manage the supplier account for Smart Ask.') : copy('admin.external_services.description', '从固定服务清单配置网页搜索和图库来源，无需创建供应商记录。', 'Configure web search and stock-image sources from a fixed service directory; no supplier records need to be created.')}
        secondaryAction={<Link href="/admin/troubleshooting" className="btn btn-secondary">{copy('admin.external_services.open_diagnostics', '查看运行诊断', 'Open runtime diagnostics')}</Link>}
        summaryItems={category === 'agent' ? [
          { label: zh ? '范围' : 'Scope', value: zh ? '仅开发环境' : 'Development only' },
          { label: zh ? '执行条件' : 'Execution', value: zh ? '供应商预算和单次授权' : 'Budget and per-task approval' },
        ] : [
          { label: zh ? '连接测试通过' : 'Connection tests passed', value: snapshotCurrent ? `${readyCount}/${SERVICE_OPTIONS.length}` : '—' },
          { label: copy('admin.external_services.search_rule', '搜索规则', 'Search rule'), value: copy('admin.external_services.search_rule_value', '按用途独立计价', 'Priced by use') },
          { label: copy('admin.external_services.image_rule', '图片规则', 'Image rule'), value: copy('admin.external_services.image_rule_value', '每次只搜索一家', 'One source per search') },
        ]}
      />

      {error ? <BackofficeDiagnosticNotice message={error} retryLabel={copy('common.retry', '重试', 'Retry')} onRetry={() => { if (!mutationRunning.current && !refreshing) void loadConnections(); }} /> : null}

      {hasLoaded && !snapshotCurrent ? <p role="status" data-ui="external-stale-snapshot" className="text-sm text-amber-800 dark:text-amber-200">{copy('admin.external_services.stale_snapshot', '以下为上次读取的快照，最新配置尚未确认。确认前不能修改或测试连接。', 'The last read snapshot is shown below. The latest configuration is unconfirmed; changes and tests are unavailable until refreshed.')}</p> : null}
      {hasLoaded ? <BackofficeSectionPanel>
        <div className="flex flex-wrap items-center justify-between gap-3">
          {category === 'agent' ? <span className="font-medium">{zh ? '供应商账户' : 'Supplier account'}</span> : <div className="flex flex-wrap gap-2" role="tablist" aria-label={copy('admin.external_services.categories', '服务类型', 'Service category')}
            onKeyDown={(event) => {
              const tabs = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'));
              const index = tabs.indexOf(event.target as HTMLButtonElement);
              if (index < 0 || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
              event.preventDefault();
              const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
              tabs[next].focus();
              tabs[next].click();
            }}>
            {categories.map((value) => (
              <button key={value} id={`external-tab-${value}`} type="button" role="tab" aria-controls={`external-panel-${value}`} tabIndex={category === value ? 0 : -1} aria-selected={category === value} className={category === value ? 'btn btn-primary btn-sm' : 'btn btn-secondary btn-sm'} onClick={() => setCategory(value)}>
                {value === 'search' ? copy('admin.external_services.search', '网页搜索', 'Web search') : copy('admin.external_services.images', '图库来源', 'Image sources')}
              </button>
            ))}
          </div>}
          {category !== 'image' && <Link href="/admin/service-settings?tab=provider-budget" className="text-sm font-medium underline">
            {zh ? '供应商预算' : 'Provider budgets'}
          </Link>}
        </div>

        <div data-external-category={category} role={category === 'agent' ? 'region' : 'tabpanel'} id={`external-panel-${category}`} aria-label={category === 'agent' ? agentTitle : undefined} aria-labelledby={category === 'agent' ? undefined : `external-tab-${category}`} tabIndex={0}>
          <AdminDataTableFrame
            dataUi="external-service-directory"
            title={category === 'agent' ? (zh ? '智能提问' : 'Smart Ask') : category === 'search'
              ? copy('admin.external_services.search_directory', '网页搜索服务', 'Web search services')
              : copy('admin.external_services.image_directory', '图库来源', 'Image sources')}
            resultLabel={copy('admin.external_services.result_count', `${visibleOptions.length} 项服务`, `${visibleOptions.length} services`)}
            footer={(
              <details data-ui="external-service-boundary" className="border-t border-slate-200 px-4 py-3 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
                <summary className="cursor-pointer font-medium text-slate-600 dark:text-slate-300">
                  {copy('admin.external_services.boundary_title', '运行边界', 'Runtime boundary')}
                </summary>
                <p className="mt-2 max-w-3xl leading-5">
                  {copy('admin.external_services.boundary', '这里只配置 Cloud 运行时外部服务，不定义 WordPress 能力、工作流或写入权限。', 'This page configures Cloud runtime services only; it does not define WordPress abilities, workflows, or write authority.')}
                </p>
              </details>
            )}
          >
            <table data-ui="external-service-table" className="w-full table-fixed text-left text-sm">
              <thead className="border-b border-slate-200 bg-white text-xs font-semibold text-slate-500 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-400">
                <tr>
                  <th className="w-[22%] px-4 py-2.5">{copy('admin.external_services.column_service', '服务', 'Service')}</th>
                  <th className="w-[18%] px-3 py-2.5">{copy('admin.external_services.column_role', '角色', 'Role')}</th>
                  <th className="w-[14%] px-3 py-2.5">{copy('admin.external_services.column_status', '状态', 'Status')}</th>
                  <th className="w-[15%] px-3 py-2.5">{copy('admin.external_services.column_credential', '凭据', 'Credential')}</th>
                  <th className="w-[12%] px-3 py-2.5">{copy('admin.external_services.column_runtime', '运行调用', 'Runtime')}</th>
                  <th className="w-[19%] px-4 py-2.5 text-right">{copy('admin.external_services.column_actions', '操作', 'Actions')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {visibleOptions.map((option) => {
                  const connection = connectionFor(option, connections);
                  const enabled = Boolean(connection?.enabled);
                  const configured = Boolean(connection?.configured);
                  const failed = connection?.verification_status === 'failed' || connection?.status === 'error';
                  const ready = !option.retired && verified(connection);
                  const actions = itemsFor(option.id).map(item => [item.id, zh ? item.zh : item.en]);
                  const missing = actions.filter(([key]) => !connection?.priced_search_sources?.includes(key));
                  const canTest = enabled && !missing.includes(actions[0]);
                  const rowFeedback = feedback[option.id];
                  return (
                    <React.Fragment key={option.id}>
                      <tr data-external-service-id={option.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-900/30">
                        <td className="px-4 py-3 align-top">
                          <button type="button" disabled={actionsBlocked} className="font-semibold text-slate-950 hover:text-blue-700 dark:text-white dark:hover:text-blue-300 disabled:cursor-not-allowed" onClick={() => openEditor(option)}>
                            {providerName(option)}
                          </button>
                          <AdminHelpTip label={copy('admin.external_services.service_details', '服务详情', 'Service details')}>
                            {!option.retired && <span className="block break-all">{option.baseUrl}</span>}
                            <span className="mt-1 block">{zh ? option.descriptionZh : option.description}</span>
                          </AdminHelpTip>
                        </td>
                        <td className="px-3 py-3 align-top">
                          <span className="font-medium text-slate-800 dark:text-slate-200">
                            {roleLabel(option)}
                          </span>
                        </td>
                        <td className="px-3 py-3 align-top">
                          <BackofficeStatusBadge
                            label={failed
                              ? copy('admin.external_services.verification_failed', '验证失败', 'Verification failed')
                              : ready ? verifiedLabel(option.id)
                              : enabled && configured ? copy('admin.external_services.not_verified', '未验证', 'Not verified')
                              : enabled
                                ? option.id === 'deepseek_search' ? (zh ? '密钥不可用' : 'Key unavailable') : copy('common.missing_config', '缺少凭据', 'Missing credential')
                                : copy('common.disabled', '已停用', 'Disabled')}
                            status={failed ? 'failed' : ready ? 'success' : enabled ? 'warning' : 'neutral'}
                          />
                          {failed && connection?.last_error_code ? <code className="mt-1 block break-all text-xs text-rose-700 dark:text-rose-300">{connection.last_error_code}</code> : null}
                        </td>
                        <td className="px-3 py-3 align-top text-slate-600 dark:text-slate-300">
                          {option.id === 'deepseek_search' ? (
                            <Link href="/admin/ai-resources?q=deepseek" className="underline">
                              {zh ? '模型密钥' : 'Model key'}{connection ? (configured ? (zh ? '可用' : ' available') : (zh ? '不可用' : ' unavailable')) : ''}
                            </Link>
                          ) : connection?.configured
                              ? copy('admin.external_services.credential_saved', '已保存', 'Saved')
                              : copy('admin.external_services.credential_missing', '未配置', 'Missing')}
                        </td>
                        <td className="px-3 py-3 align-top text-slate-600 dark:text-slate-300">
                          {option.category === 'agent' ? (zh ? '单次授权' : 'Per task') : option.retired ? (zh ? '不可调用' : 'Unavailable') : connection?.runtime_effective && (option.category === 'image' || missing.length < actions.length) ? (
                            <span className="block text-xs font-medium text-emerald-700 dark:text-emerald-300">
                              {option.category === 'image'
                                ? copy('admin.external_services.runtime_selectable', '可选用', 'Available for selection')
                                : actions.filter(a => !missing.includes(a)).map(([, label]) => label).join(' / ') + (zh ? '已启用并报价' : ' enabled and priced')}
                            </span>
                          ) : connection?.runtime_effective_reason === 'restricted' ? (
                            <span>{copy('admin.external_services.restricted', '受配置限制，不可选用', 'Restricted by configuration')}</span>
                          ) : connection?.runtime_effective_reason === 'secondary' ? (
                            <span className="mt-1 block text-xs text-slate-500 dark:text-slate-400">
                              {copy('admin.external_services.runtime_secondary', '已启用：备用', 'Enabled: secondary')}
                            </span>
                          ) : enabled ? (zh ? '不可调用' : 'Unavailable') : null}
                          {missing.length > 0 && <span className="block text-xs text-amber-800 dark:text-amber-200">{missing.map(([, label]) => label).join(' / ')}{zh ? '缺有效报价，不可用' : ': missing price, unavailable'}</span>}
                        </td>
                        <td className="px-4 py-3 align-top">
                          <div className="flex flex-wrap justify-end gap-2">
                            {option.category !== 'agent' && !option.retired && connection?.configured ? (
                              <button type="button" className="btn btn-secondary btn-sm" disabled={actionsBlocked || !canTest} title={!enabled ? copy('admin.external_services.save_before_test', '先启用并保存，再测试连接。', 'Enable and save before testing the connection.') : undefined} onClick={() => void testOption(option)}>
                                {busy === `test:${option.id}` ? copy('common.testing', '测试中…', 'Testing…')
                                  : option.id === 'deepseek_search' ? (zh ? '测试通搜' : 'Test search')
                                  : option.id === 'zhihu' ? (zh ? '测试内容搜索' : 'Test content search')
                                  : copy('common.test_connection', '测试', 'Test')}
                              </button>
                            ) : null}
                            <button type="button" className="btn btn-secondary btn-sm" disabled={actionsBlocked} onClick={() => openEditor(option)}>
                              {copy('common.configure', '配置', 'Configure')}
                            </button>
                          </div>
                        </td>
                      </tr>
                      {rowFeedback ? (
                        <tr data-external-service-feedback={option.id}>
                          <td colSpan={6} className={`px-4 py-2 text-xs ${rowFeedback.tone === 'error' ? 'bg-rose-50 text-rose-700 dark:bg-rose-950/20 dark:text-rose-300' : rowFeedback.tone === 'warning' ? 'bg-amber-50 text-amber-800 dark:bg-amber-950/20 dark:text-amber-200' : 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/20 dark:text-emerald-300'}`} role={rowFeedback.tone === 'error' ? 'alert' : 'status'}>
                            {rowFeedback.message}
                          </td>
                        </tr>
                      ) : null}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          </AdminDataTableFrame>
        </div>
      </BackofficeSectionPanel> : null}

      <AdminWorkbenchDialog
        open={Boolean(editingOption) && !discardConfirmationOpen}
        title={editingOption ? copy('admin.external_services.edit_title', `配置 ${providerName(editingOption)}`, `Configure ${providerName(editingOption)}`) : ''}
        titleId="external-service-workbench-title"
        error={dialogError}
        saving={busy.startsWith('save:') || busy.startsWith('clear:')}
        closeLabel={copy('common.close', '关闭', 'Close')}
        cancelLabel={copy('common.cancel', '取消', 'Cancel')}
        saveLabel={editingOption?.retired ? (zh ? '停用' : 'Disable') : copy('common.save', '保存设置', 'Save settings')}
        savingLabel={copy('common.saving', '保存中…', 'Saving…')}
        footerNotice={editingOption?.category === 'agent' ? (zh ? '仅保存账户设置，不验证密钥或发起付费调用。' : 'Saves account settings only. No key verification or paid calls.') : priceChanged ? (zh ? '保存即确认分项报价。取消勾选将移除该项报价，暂停整个供应商可保留报价。' : 'Save to confirm prices. Unchecking removes a price. Pause runtime calls to keep prices.') : copy('admin.external_services.footer_notice', '保存后仅更新当前服务；连接测试需单独执行。', 'Saving updates this service only; connection tests run separately.')}
        hideFooterActions={confirmingClear || Boolean(editingOption?.retired && !editingConnection?.enabled)}
        width="compact"
        onClose={closeEditor}
        onSubmit={() => { if (editingOption) void saveOption(editingOption, draftEnabled); }}
      >
        {editingOption ? (
          <fieldset disabled={busy !== '' || !snapshotCurrent} className="min-w-0">
          <AdminConfigurationTable
            ariaLabel={copy('admin.external_services.configuration_table', `${providerName(editingOption)} 配置`, `${providerName(editingOption)} configuration`)}
            itemHeading={copy('admin.external_services.configuration_item', '配置项', 'Setting')}
            valueHeading={copy('admin.external_services.current_value', '当前设置', 'Current setting')}
            detailHeading={copy('admin.external_services.action_or_note', '操作 / 说明', 'Action / note')}
          >
            <AdminConfigurationRow
              rowId="service-role"
              label={copy('admin.external_services.service_role', '服务角色', 'Service role')}
              value={roleLabel(editingOption)}
              detail={editingOption.category !== 'image' ? (zh ? editingOption.descriptionZh : editingOption.description)
                : copy('admin.external_services.selection_role', '未指定时默认 Pexels，固定后不可改选。', 'Defaults to Pexels unless pinned.')}
            />
            {!editingOption.retired && <>
            <AdminConfigurationRow
              rowId="service-url"
              label={copy('admin.external_services.service_url', '服务地址', 'Service URL')}
              value={<code className="break-all text-xs text-slate-700 dark:text-slate-200">{editingOption.baseUrl}</code>}
              detail={copy('admin.external_services.fixed_value', '系统固定', 'System fixed')}
            />
            {sharedKey ? <AdminConfigurationRow
              rowId="model-key"
              label={zh ? '共用模型密钥' : 'Shared model key'}
              value={!editingConnection ? (zh ? '未确认' : 'Unconfirmed') : editingConnection.configured ? (zh ? '可用' : 'Available') : (zh ? '不可用' : 'Unavailable')}
              detail={<>{zh ? '无需重复填写。' : 'No separate key needed. '}<Link target="_blank" rel="noopener noreferrer" className="underline" href="/admin/ai-resources?q=deepseek">{zh ? '在 AI 资源管理密钥' : 'Manage key in AI resources'}</Link></>}
            /> : <AdminConfigurationRow
              rowId="credential"
              label={credentialLabel}
              value={(
                <AdminCredentialField
                  mode={editingConnection?.configured ? 'edit' : 'create'}
                  revealed={credentialRevealed}
                  value={draftCredential}
                  label={credentialLabel}
                  unchangedLabel={copy('admin.external_services.credential_unchanged', '保留当前已保存凭据', 'Current saved credential remains unchanged')}
                  replaceLabel={copy('admin.external_services.replace_credential', '替换凭据', 'Replace credential')}
                  cancelReplacementLabel={copy('admin.external_services.cancel_replace', '取消替换', 'Cancel replacement')}
                  keepCurrentPlaceholder={copy('admin.external_services.new_credential', '输入新凭据', 'Enter a new credential')}
                  density="compact"
                  hideLabel
                  onChange={setDraftCredential}
                  onReveal={() => setCredentialRevealed(true)}
                  onCancelReplacement={() => {
                    setCredentialRevealed(false);
                    setDraftCredential('');
                  }}
                />
              )}
              detail={(
                  <div className="grid gap-1">
                    <span>
                      {editingConnection?.configured
                        ? copy('admin.external_services.credential_saved', '已保存，不会显示原值', 'Saved; the original value is never shown')
                        : copy('admin.external_services.credential_missing', '尚未配置', 'Not configured')}
                    </span>
                    {editingOption.id === 'zhihu' && <span>{zh ? '内容搜索与手动热榜共用此凭据。' : 'Shared by content search and the manual hot list.'}</span>}
                    {editingOption.credentialHelpUrl && editingOption.credentialName ? (
                      <a
                        data-external-credential-link={editingOption.id}
                        href={editingOption.credentialHelpUrl}
                        target="_blank"
                        rel="noreferrer noopener"
                        className="w-fit font-semibold text-blue-700 hover:underline dark:text-blue-300"
                      >
                        {editingConnection?.configured
                          ? copy('admin.external_services.manage_credential', `管理 ${editingOption.credentialName}`, `Manage ${editingOption.credentialName}`)
                          : copy('admin.external_services.get_credential', `获取 ${editingOption.credentialName}`, `Get ${editingOption.credentialName}`)}
                        {' ↗'}
                      </a>
                    ) : null}
                  </div>
                )}
            />}
            {priceRows.map(({ id, field, label, saved, priced, checked, text, price }) => {
              const perPage = field === 'page_price_cny';
              const unit = perPage ? (zh ? '元/页' : 'CNY/page') : (zh ? '元/次' : 'CNY/query');
              return <AdminConfigurationRow key={id} rowId={id}
                label={sharedKey && (zh || perPage) ? `${label} (${perPage ? 'Fetch' : 'Search'})` : label}
                value={<div className="flex flex-wrap items-center gap-2">
                  <input aria-label={`${label}${zh ? '单价' : ' price'} (${unit})`} inputMode="decimal" disabled={!checked}
                    className="input h-8 w-40 text-right" value={text}
                    onChange={event => setDraftPrices({ ...draftPrices, [id]: { checked, text: event.target.value } })} />
                  <span>{unit}</span>
                  {saved == null && <span className="text-xs">{zh ? '建议' : 'Suggested'} ¥{price}</span>}
                </div>}
                detail={<label className="inline-flex items-center gap-2">
                  <input type="checkbox" aria-label={label} checked={checked}
                    onChange={event => setDraftPrices({ ...draftPrices, [id]: { checked: event.target.checked, text } })} />
                  {priced && !checked ? (zh ? '保存后移除报价' : 'Remove price on save') : (zh ? '启用此项并确认报价' : 'Enable and confirm price')}
                </label>}
              />;
            })}
            <AdminConfigurationRow
              rowId="runtime-enabled"
              label={editingOption.category === 'agent' ? (zh ? '供应商账户' : 'Supplier account') : copy('admin.external_services.enable_runtime', '运行调用', 'Runtime calls')}
              value={draftEnabled ? copy('common.enabled', '已启用', 'Enabled') : copy('common.disabled', '已停用', 'Disabled')}
              detail={(
                <label className="inline-flex cursor-pointer items-center gap-2 font-medium text-slate-700 dark:text-slate-200">
                  <input type="checkbox" checked={draftEnabled} disabled={busy !== ''} onChange={(event) => setDraftEnabled(event.target.checked)} />
                  {editingOption.category === 'agent' ? (zh ? '启用此账户' : 'Enable account') : editingOption.category === 'search' ? (zh ? '允许该供应商的搜索服务运行' : 'Allow this supplier’s search services to run') : copy('admin.external_services.enable_runtime_action', '启用于运行时调用', 'Enable for runtime calls')}
                </label>
              )}
            />
            </>}
            {!sharedKey && (editingConnection?.configured || editingOption.retired) ? (
              <AdminConfigurationRow
                rowId="credential-clear"
                label={copy('admin.external_services.credential_action', '凭据操作', 'Credential action')}
                value={confirmingClear
                  ? copy('admin.external_services.clear_confirm', `确认清除 ${providerName(editingOption)} 的凭据并立即停用该服务？`, `Clear the credential for ${providerName(editingOption)} and disable this service now?`)
                  : copy('admin.external_services.clear_effect', '清除凭据后立即停用服务', 'Clearing the credential disables the service immediately')}
                detail={!confirmingClear ? (
                  <button type="button" className="font-semibold text-rose-700 hover:underline dark:text-rose-300" onClick={() => setConfirmingClear(true)}>
                    {copy('admin.external_services.clear_credential', '清除凭据并停用', 'Clear credential and disable')}
                  </button>
                ) : (
                  <div className="flex flex-wrap justify-end gap-2">
                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => setConfirmingClear(false)}>
                      {copy('common.cancel', '取消', 'Cancel')}
                    </button>
                    <button type="button" className="btn btn-danger btn-sm" disabled={busy !== ''} onClick={() => void saveOption(editingOption, false, true)}>
                      {busy === `clear:${editingOption.id}` ? copy('common.saving', '处理中…', 'Working…') : copy('admin.external_services.confirm_clear', '确认清除并停用', 'Clear and disable')}
                    </button>
                  </div>
                )}
              />
            ) : null}
          </AdminConfigurationTable>
          </fieldset>
        ) : null}
      </AdminWorkbenchDialog>

      <ConfirmModal
        isOpen={discardConfirmationOpen}
        title={copy(
          'admin.external_services.discard_title',
          '放弃未保存的修改？',
          'Discard unsaved changes?'
        )}
        message={copy(
          'admin.external_services.discard_confirm',
          '当前服务有未保存的修改。放弃后，已保存的服务设置不会受影响。',
          'This service has unsaved changes. Discarding them will not affect the saved service settings.'
        )}
        confirmLabel={copy(
          'admin.external_services.discard_action',
          '放弃修改',
          'Discard changes'
        )}
        cancelLabel={copy('admin.external_services.keep_editing', '继续编辑', 'Keep editing')}
        variant="danger"
        onClose={() => setDiscardConfirmationOpen(false)}
        onConfirm={discardEditor}
      />
      <ConfirmModal
        isOpen={Boolean(pendingNavigationHref)}
        title={copy('admin.external_services.discard_title', '放弃未保存的修改？', 'Discard unsaved changes?')}
        message={copy('admin.external_services.discard_confirm', '当前服务有未保存的修改。放弃后，已保存的服务设置不会受影响。', 'This service has unsaved changes. Discarding them will not affect the saved service settings.')}
        confirmLabel={copy('admin.external_services.discard_action', '放弃修改', 'Discard changes')}
        cancelLabel={copy('admin.external_services.keep_editing', '继续编辑', 'Keep editing')}
        variant="danger"
        onClose={cancelNavigation}
        onConfirm={() => {
          const href = pendingNavigationHref;
          discardEditor();
          setPendingNavigationHref('');
          confirmNavigation(href);
        }}
      />
    </BackofficePageStack>
  );
}
