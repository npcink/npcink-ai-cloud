'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  BackofficeConfigurationHeader,
  BackofficeDiagnosticNotice,
  BackofficePageStack,
  BackofficeSectionPanel,
} from '@/components/backoffice/BackofficeScaffold';
import {
  AdminConfigurationRow,
  AdminConfigurationTable
} from '@/components/admin/AdminConfigurationTable';
import { AdminCredentialField } from '@/components/admin/AdminCredentialField';
import { AdminRouteSkeleton } from '@/components/admin/AdminRouteSkeleton';
import { AdminHelpTip } from '@/components/admin/AdminHelpTip';
import { AdminSettingsDisclosure } from '@/components/admin/AdminSettingsDisclosure';
import { BackofficeStatusBadge } from '@/components/backoffice/BackofficeStatusBadge';
import { ConfirmModal } from '@/components/ui/Modal';
import { useLocale } from '@/contexts/LocaleContext';
import { useAdminNavigationGuard } from '@/hooks/useAdminNavigationGuard';
import { readVectorProfile, type VectorProfile } from '@/features/admin/vector-settings/profile';
import { createApiClient } from '@/lib/api-client';
import { ApiError, resolveUiErrorMessage } from '@/lib/errors';

const vectorSettingsClient = createApiClient({
  idempotencyPrefix: 'vector_settings'
});

type ConfigurationSaveStep = 'embedding' | 'vector_store';
type ConfigurationStepStatus = 'pending' | 'succeeded' | 'failed' | 'not_started' | 'unconfirmed';
type ConfigurationSaveReceipt = {
  embedding: ConfigurationStepStatus;
  vectorStore: ConfigurationStepStatus;
  failedStep: ConfigurationSaveStep | null;
};

function writeResultUnknown(error: unknown): boolean {
  return !(error instanceof ApiError) || error.statusCode === 0
    || error.errorCode.startsWith('client.')
    || (error.statusCode >= 500 && !error.errorCode.startsWith('site_knowledge_vector_profile.'));
}

function formatBackend(value: string): string {
  if (value === 'zilliz_cloud') return 'Zilliz Cloud';
  if (value === 'postgres_json') return 'PostgreSQL JSON';
  return value || '—';
}

export default function VectorSettingsPage() {
  const { locale, t } = useLocale();
  const zh = locale.startsWith('zh');
  const copy = useCallback(
    (key: string, zhText: string, enText: string) => t(key, {}, zh ? zhText : enText),
    [t, zh]
  );
  const [profile, setProfile] = useState<VectorProfile | null>(null);
  const articleDraft = profile?.article_draft;
  const [credential, setCredential] = useState('');
  const [zillizEndpoint, setZillizEndpoint] = useState('');
  const [zillizToken, setZillizToken] = useState('');
  const [providerCredentialRevealed, setProviderCredentialRevealed] = useState(false);
  const [zillizTokenRevealed, setZillizTokenRevealed] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [snapshotCurrent, setSnapshotCurrent] = useState(false);
  const router = useRouter();
  const [endpointBaseline, setEndpointBaseline] = useState('');
  const endpointDirty = zillizEndpoint !== endpointBaseline;
  const editorDirty = Boolean(credential || zillizToken || endpointDirty);
  const draftState = useRef({ endpointDirty: false });
  useEffect(() => { draftState.current = { endpointDirty }; }, [endpointDirty]);
  const [pendingNavigationHref, setPendingNavigationHref] = useState('');
  const { confirmNavigation, cancelNavigation } = useAdminNavigationGuard(
    editorDirty, setPendingNavigationHref, href => router.push(href),
  );
  const operation = useRef<'save' | 'rebuild' | null>(null);
  const draftMode = useRef<boolean | null>(null);
  const readRevision = useRef(0);
  const readInFlight = useRef(false);
  const [saving, setSaving] = useState(false);
  const [savingVectorStore, setSavingVectorStore] = useState(false);
  const [savingConfiguration, setSavingConfiguration] = useState(false);
  const [rebuilding, setRebuilding] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [recoveryAction, setRecoveryAction] = useState<ConfigurationSaveStep | 'rebuild' | 'read' | null>(null);
  const [configurationReceipt, setConfigurationReceipt] = useState<ConfigurationSaveReceipt | null>(null);

  const loadProfile = useCallback(async (confirmingWrite = false) => {
    if ((operation.current && !confirmingWrite) || readInFlight.current) return null;
    const revision = ++readRevision.current;
    readInFlight.current = true;
    setLoadError('');
    try {
      const response = await vectorSettingsClient.request<VectorProfile>(
        '/api/admin/site-knowledge-vector-profile'
      );
      const nextProfile = readVectorProfile(response.data);
      if (revision !== readRevision.current) return null;
      // Never reinterpret an unsent draft as a verified legacy write after a refresh.
      if (draftMode.current !== null && draftMode.current !== Boolean(nextProfile.article_draft)) {
        throw new Error('Vector settings mode changed; reload the page.');
      }
      draftMode.current = Boolean(nextProfile.article_draft);
      setProfile(nextProfile);
      setSnapshotCurrent(true);
      const store = nextProfile.article_draft ?? nextProfile.vector_store;
      setEndpointBaseline(store.endpoint);
      if (!draftState.current.endpointDirty) setZillizEndpoint(store.endpoint);
      // Revealing a field is not a modification; never hide a nonempty draft.
      if (!nextProfile.provider.configured) setProviderCredentialRevealed(true);
      if (!store.token_configured) setZillizTokenRevealed(true);
      return nextProfile;
    } catch (loadFailure) {
      if (revision !== readRevision.current) return null;
      setSnapshotCurrent(false);
      setLoadError(
        resolveUiErrorMessage(
          loadFailure,
          copy(
            'admin.vector_settings.load_error',
            '加载向量服务失败。',
            'Failed to load the vector service.'
          )
        )
      );
      return null;
    } finally {
      if (revision === readRevision.current) {
        readInFlight.current = false;
        setLoading(false);
      }
    }
  }, [copy]);

  useEffect(() => {
    void loadProfile();
    return () => { readRevision.current += 1; readInFlight.current = false; };
  }, [loadProfile]);
  const indexInProgress = ['awaiting_site_sync', 'rebuilding'].includes(profile?.validation.index.status || '')
    || ['awaiting_site_sync', 'rebuilding'].includes(profile?.status || '');
  useEffect(() => {
    if (!indexInProgress) return;
    const timer = window.setInterval(() => {
      void loadProfile();
    }, 15000);
    return () => window.clearInterval(timer);
  }, [loadProfile, indexInProgress]);

  async function saveAndVerify() {
    if (!credential.trim() && !profile?.provider.configured)
      throw new Error('provider credential required');
    setSaving(true);
    try {
      const response = await vectorSettingsClient.request<VectorProfile>(
        '/api/admin/site-knowledge-vector-profile',
        { method: 'PUT', body: { credential: credential.trim() || null } }
      );
      const nextProfile = readVectorProfile(response.data);
      setProfile(nextProfile);
      setCredential('');
      setProviderCredentialRevealed(false);
    } finally {
      setSaving(false);
    }
  }

  async function saveAndVerifyVectorStore() {
    if (!zillizEndpoint.trim() || (!zillizToken.trim() && !(articleDraft ?? profile?.vector_store)?.token_configured))
      throw new Error('vector store credentials required');
    setSavingVectorStore(true);
    try {
      const response = await vectorSettingsClient.request<VectorProfile>(
        '/api/admin/site-knowledge-vector-profile/vector-store',
        {
          method: 'PUT',
          body: {
            ...(articleDraft ? { mode: 'article_draft' } : {}),
            endpoint: zillizEndpoint.trim(),
            token: zillizToken.trim() || null
          }
        }
      );
      const nextProfile = readVectorProfile(response.data);
      if (articleDraft && !nextProfile.article_draft?.token_configured) throw new Error('Draft unconfirmed');
      setProfile(nextProfile);
      const store = nextProfile.article_draft ?? nextProfile.vector_store;
      setEndpointBaseline(store.endpoint);
      setZillizEndpoint(store.endpoint);
      setZillizToken('');
      setZillizTokenRevealed(false);
    } finally {
      setSavingVectorStore(false);
    }
  }

  async function saveConfiguration(startAt: ConfigurationSaveStep = 'embedding') {
    // A replacement typed after a partial save invalidates the old embedding
    // receipt. An unchanged failed store can still retry without another probe.
    if (articleDraft) startAt = 'vector_store';
    else if (credential) startAt = 'embedding';
    if (!snapshotCurrent || operation.current || indexInProgress) return;
    if ((credential && !credential.trim()) || (zillizToken && !zillizToken.trim())) {
      setError(copy('admin.vector_settings.credential_blank', '密钥或 Token 不能只有空白字符，请填写或取消替换。', 'A key or token cannot contain only whitespace. Enter a value or cancel replacement.'));
      setRecoveryAction(null);
      return;
    }
    if (!articleDraft && !credential.trim() && !profile?.provider.configured) {
      setError(
        copy(
          'admin.vector_settings.credential_required',
          '请填写 SiliconFlow API Key。',
          'Enter the SiliconFlow API key.'
        )
      );
      return;
    }
    if (!zillizEndpoint.trim()) {
      setError(
        copy(
          'admin.vector_settings.zilliz_endpoint_required',
          '请填写 Zilliz Endpoint。',
          'Enter the Zilliz endpoint.'
        )
      );
      return;
    }
    if (!zillizToken.trim() && ((articleDraft && endpointDirty) || !(articleDraft ?? profile?.vector_store)?.token_configured)) {
      setError(
        copy(
          'admin.vector_settings.zilliz_token_required',
          '请填写 Zilliz Token。',
          'Enter the Zilliz token.'
        )
      );
      return;
    }
    operation.current = 'save';
    readRevision.current += 1;
    readInFlight.current = false;
    setSavingConfiguration(true);
    setError('');
    setRecoveryAction(null);
    setMessage('');
    let activeStep: ConfigurationSaveStep = startAt;
    setConfigurationReceipt({
      embedding: startAt === 'embedding' ? 'pending' : 'succeeded',
      vectorStore: 'not_started',
      failedStep: null
    });
    try {
      if (startAt === 'embedding') {
        await saveAndVerify();
        setConfigurationReceipt({
          embedding: 'succeeded',
          vectorStore: 'pending',
          failedStep: null
        });
      }
      activeStep = 'vector_store';
      await saveAndVerifyVectorStore();
      if (articleDraft) {
        setConfigurationReceipt(null);
        setMessage(zh ? '连接已保存，尚未验证或启用。' : 'Connection saved. Not verified or enabled.');
        return;
      }
      setConfigurationReceipt({
        embedding: 'succeeded',
        vectorStore: 'succeeded',
        failedStep: null
      });
    } catch (saveError) {
      const unconfirmed = writeResultUnknown(saveError);
      const stepStatus = unconfirmed ? 'unconfirmed' : 'failed';
      setRecoveryAction(unconfirmed ? 'read' : activeStep);
      setConfigurationReceipt({
        embedding: activeStep === 'embedding' ? stepStatus : 'succeeded',
        vectorStore: activeStep === 'vector_store' ? stepStatus : 'not_started',
        failedStep: activeStep
      });
      if (unconfirmed) {
        setSnapshotCurrent(false);
        setError(copy('admin.vector_settings.write_unconfirmed', '提交结果待确认。已尝试读取最新状态，不会自动重复保存。草稿已保留；已保存的密钥不会回显，无法据此确认本次替换。', 'The submission result is unconfirmed. The latest state was requested without repeating the write. Drafts are retained; saved keys are never shown, so their replacement cannot be confirmed from this read.'));
        await loadProfile(true);
        return;
      }
      const errorCode = saveError instanceof ApiError ? saveError.errorCode : '';
      const knownMessage =
        errorCode === 'site_knowledge_vector_profile.zilliz_endpoint_invalid'
          ? copy(
              'admin.vector_settings.zilliz_endpoint_invalid',
              'Endpoint 格式不正确，请粘贴 Zilliz 集群详情中的公共 Endpoint。',
              'The endpoint is invalid. Paste the public endpoint from the Zilliz cluster details.'
            )
          : errorCode === 'site_knowledge_vector_profile.zilliz_sdk_unavailable'
            ? copy(
                'admin.vector_settings.zilliz_sdk_unavailable',
                '当前 Cloud 服务缺少 Zilliz 运行组件，请联系部署管理员重建服务镜像后重试。',
                'This Cloud instance is missing the Zilliz runtime component. Ask the deployment operator to rebuild the service image, then retry.'
              )
            : errorCode === 'site_knowledge_vector_profile.zilliz_schema_incompatible'
              ? copy(
                  'admin.vector_settings.zilliz_schema_incompatible',
                  '固定 Collection 的结构、1024 维或 COSINE 索引不兼容，请更换空集群或删除冲突 Collection 后重试。',
                  'The fixed collection has an incompatible schema, dimension, or metric. Use an empty cluster or remove the conflicting collection before retrying.'
                )
              : errorCode === 'site_knowledge_vector_profile.zilliz_probe_failed'
                ? copy(
                    'admin.vector_settings.zilliz_probe_failed',
                    '无法连接 Zilliz，请检查公共 Endpoint、Token 权限和集群运行状态。',
                    'Could not connect to Zilliz. Check the public endpoint, token permissions, and cluster status.'
                  )
                : '';
      setError(
        knownMessage ||
          resolveUiErrorMessage(
            saveError,
            copy(
              'admin.vector_settings.save_error',
              '保存配置失败。',
              'Failed to save configuration.'
            )
          )
      );
    } finally {
      operation.current = null;
      setSaving(false);
      setSavingVectorStore(false);
      setSavingConfiguration(false);
    }
  }

  async function rebuildIndex() {
    if (!snapshotCurrent || operation.current || indexInProgress || profile?.validation.connection.status !== 'ready') return;
    operation.current = 'rebuild';
    readRevision.current += 1;
    readInFlight.current = false;
    setRebuilding(true);
    setRecoveryAction(null);
    setError('');
    setMessage('');
    try {
      const response = await vectorSettingsClient.request<VectorProfile>(
        '/api/admin/site-knowledge-vector-profile/index-rebuilds',
        {
          method: 'POST',
          body: { confirmation: 'rebuild_site_knowledge_index' }
        }
      );
      const nextProfile = readVectorProfile(response.data);
      setProfile(nextProfile);
      setMessage(
        nextProfile.validation.index.status === 'awaiting_site_sync'
          ? copy(
              'admin.vector_settings.site_sync_requested',
              '已通知各站点在后台自动重送公开内容；无需站点管理员手动操作。',
              'Sites will automatically resend public content in the background. No site-admin action is required.'
            )
          : copy(
              'admin.vector_settings.rebuild_complete',
              'Zilliz 索引已重建并通过往返自检。请执行一次正常的站点知识搜索，完成真实检索验收。',
              'The Zilliz index was rebuilt and passed its round-trip check. Run a normal Site Knowledge search to complete retrieval validation.'
            )
      );
    } catch (rebuildError) {
      const errorCode = rebuildError instanceof ApiError ? rebuildError.errorCode : '';
      const knownMessage =
        errorCode === 'site_knowledge_vector_profile.embedding_space_mismatch'
          ? copy(
              'admin.vector_settings.embedding_space_mismatch',
              '现有资料来自旧向量来源，不能直接迁移。请从站点端执行一次全量 Site Knowledge 同步。',
              'Existing content belongs to an older vector source and cannot be copied. Run a full Site Knowledge sync from the site.'
            )
          : errorCode === 'site_knowledge_vector_profile.embedding_invalid' ||
              errorCode === 'site_knowledge_vector_profile.dimension_mismatch'
            ? copy(
                'admin.vector_settings.stored_embedding_invalid',
                '现有资料的向量不符合固定档案，请从站点端执行一次全量 Site Knowledge 同步。',
                'Existing vectors do not match the fixed profile. Run a full Site Knowledge sync from the site.'
              )
            : '';
      const unconfirmed = writeResultUnknown(rebuildError);
      setRecoveryAction(unconfirmed ? 'read' : 'rebuild');
      setSnapshotCurrent(false);
      await loadProfile(true);
      if (unconfirmed) {
        setError(copy('admin.vector_settings.rebuild_unconfirmed', '重建提交结果待确认。已尝试读取最新状态，不会自动再次重建；请核对当前索引状态。', 'The rebuild submission is unconfirmed. The latest state was requested without starting another rebuild; review the current index state.'));
        return;
      }
      setError(
        knownMessage ||
          resolveUiErrorMessage(
            rebuildError,
            copy(
              'admin.vector_settings.rebuild_error',
              '索引重建失败，请查看向量诊断后重试。',
              'Index rebuild failed. Review vector diagnostics and retry.'
            )
          )
      );
    } finally {
      operation.current = null;
      setRebuilding(false);
    }
  }

  const status = useMemo(() => {
    const states: Record<
      string,
      {
        label: string;
        tone: 'success' | 'warning' | 'failed' | 'inactive';
        description: string;
      }
    > = {
      not_configured: {
        label: copy('admin.vector_settings.status_not_configured', '未配置', 'Not configured'),
        tone: 'inactive',
        description: copy('admin.vector_settings.connection_required', '请先完成连接配置和检测。', 'Complete connection configuration and checks first.')
      },
      ready: {
        label: copy('admin.vector_settings.status_ready', '已就绪', 'Ready'),
        tone: 'success',
        description: copy(
          'admin.vector_settings.status_ready_desc',
          'Embedding 连接已验证，当前环境可以使用固定向量档案。',
          'The embedding connection is verified and the fixed vector profile is available.'
        )
      },
      vector_store_pending: {
        label: copy(
          'admin.vector_settings.status_vector_pending',
          '等待向量库',
          'Vector store pending'
        ),
        tone: 'warning',
        description: copy(
          'admin.vector_settings.status_vector_pending_desc',
          'Embedding 已验证；生产部署仍需准备 Zilliz Cloud。',
          'Embedding is verified; the production deployment still needs Zilliz Cloud.'
        )
      },
      reindex_required: {
        label: copy(
          'admin.vector_settings.status_reindex_required',
          '需要重建索引',
          'Reindex required'
        ),
        tone: 'warning',
        description: copy(
          'admin.vector_settings.status_reindex_required_desc',
          '连接已经就绪，但现有站点资料尚未迁入当前 Zilliz 向量空间。',
          'Connections are ready, but existing Site Knowledge has not been moved into the active Zilliz space.'
        )
      },
      rebuilding: {
        label: copy('admin.vector_settings.status_rebuilding', '正在重建', 'Rebuilding'),
        tone: 'warning',
        description: copy(
          'admin.vector_settings.status_rebuilding_desc',
          '正在把 Cloud 已保存的站点资料迁入 Zilliz。',
          'Cloud-owned Site Knowledge is being moved into Zilliz.'
        )
      },
      awaiting_site_sync: {
        label: copy(
          'admin.vector_settings.status_awaiting_site_sync',
          '站点自动更新中',
          'Refreshing sites'
        ),
        tone: 'warning',
        description: copy(
          'admin.vector_settings.status_awaiting_site_sync_desc',
          '站点正在后台分批重送公开内容；无需站点管理员手动执行全量同步。',
          'Sites are resending public content in bounded background batches; no site-admin full sync is required.'
        )
      },
      failed: {
        label: copy('admin.vector_settings.status_rebuild_failed', '重建失败', 'Rebuild failed'),
        tone: 'failed',
        description: copy(
          'admin.vector_settings.status_rebuild_failed_desc',
          '索引尚不可用，请查看诊断后重试。',
          'The index is not usable yet. Review diagnostics and retry.'
        )
      },
      probe_required: {
        label: copy('admin.vector_settings.status_probe_required', '需要验证', 'Probe required'),
        tone: 'warning',
        description: copy(
          'admin.vector_settings.status_probe_required_desc',
          '已保存凭据，但尚未通过当前固定档案的真实向量探测。',
          'A credential exists but has not passed the current profile probe.'
        )
      }
    };
    return (
      states[profile?.status === 'ready' && profile.validation.connection.status !== 'ready'
        ? 'vector_store_pending' : profile?.status || ''] || {
        label: copy('admin.vector_settings.status_unknown', '状态未知', 'Unknown state'),
        tone: 'inactive' as const,
        description: copy(
          'admin.vector_settings.unknown_state_desc',
          '当前状态无法识别，请刷新或查看诊断。',
          'The current state is not recognized. Refresh or review diagnostics.'
        )
      }
    );
  }, [copy, profile]);

  if (loading) return <AdminRouteSkeleton />;
  if (!profile) return (
    <BackofficePageStack data-page-model="configuration">
      <BackofficeConfigurationHeader title={copy('admin.vector_settings.title', '站点向量服务', 'Site vector service')}
        description={copy('admin.vector_settings.unavailable', '尚未读取到向量配置，无法判断连接和索引状态。', 'Vector configuration has not been read; connection and index state are unknown.')} summaryItems={[]} />
      <BackofficeDiagnosticNotice message={loadError} retryLabel={copy('common.retry', '重试', 'Retry')} onRetry={() => void loadProfile()} />
    </BackofficePageStack>
  );
  const actionBusy = savingConfiguration || rebuilding || saving || savingVectorStore;
  const stepLabels: Record<ConfigurationStepStatus, string> = {
    pending: copy('admin.vector_settings.step_pending', '进行中', 'In progress'),
    succeeded: copy('admin.vector_settings.step_succeeded', '已完成', 'Completed'),
    failed: copy('admin.vector_settings.step_failed', '失败', 'Failed'),
    not_started: copy('admin.vector_settings.step_not_started', '未开始', 'Not started'),
    unconfirmed: copy('admin.vector_settings.step_unconfirmed', '结果待确认', 'Result unconfirmed'),
  };
  const localRuntime = profile?.runtime?.provider_id === 'ollama-m4-embedding';
  const runtimeIndexStatus = profile?.runtime?.index_status || '';
  const runtimeStatusLabel = {
    ready: zh ? '已就绪' : 'Ready',
    empty: zh ? '暂无索引' : 'No index',
    reindex_required: zh ? '待重建' : 'Rebuild required'
  }[runtimeIndexStatus] || runtimeIndexStatus;
  const indexNeedsAction = ['reindex_required', 'awaiting_site_sync', 'failed'].includes(
    profile?.validation.index.status || ''
  );
  const connectionReady = profile?.validation.connection.status === 'ready';
  const indexReady = profile?.validation.index.status === 'ready';
  const retrievalPassed = profile?.validation.retrieval.status === 'passed';
  const retrievalStatusLabel = retrievalPassed
    ? copy('common.ready', '已通过', 'Passed')
    : profile.validation.retrieval.status === 'failed'
      ? copy('common.failed', '失败', 'Failed')
      : profile.validation.retrieval.status === 'no_hit'
        ? copy('admin.vector_settings.retrieval_no_hit', '已检索，零命中', 'Searched, no hits')
        : profile.validation.retrieval.status === 'pending'
          ? copy('admin.vector_settings.pending_validation', '等待验证', 'Pending')
          : copy('admin.vector_settings.status_unknown', '状态未知', 'Unknown state');

  return (
    <BackofficePageStack data-page-model="configuration">
      <BackofficeConfigurationHeader
        title={copy('admin.vector_settings.title', '站点向量服务', 'Site vector service')}
        description={articleDraft ? (zh ? '这里只保存测试连接，不创建集合，也不切换现有搜索。' : 'Save a test connection without creating a collection or switching search.') : localRuntime
          ? (zh
              ? '本地通过 Ollama 提供图文向量；下方生产连接配置在发布时单独使用。'
              : 'Ollama provides local text and image embeddings. Production connections below are configured separately for release.')
          : copy(
          'admin.vector_settings.description',
          '使用平台固定的中文站点向量档案。管理员只需提供供应商密钥和 Zilliz 连接凭证。',
          'Use the platform-defined Chinese Site Knowledge vector profile. Admins only provide the provider key and Zilliz connection credentials.'
        )}
        secondaryAction={
          <Link href="/admin/vector-observability" className="btn btn-secondary">
            {copy(
              'admin.vector_settings.open_observability',
              '查看向量诊断',
              'Open vector diagnostics'
            )}
          </Link>
        }
        summaryItems={articleDraft ? [] : [
          {
            label: copy('admin.vector_settings.current_status', '当前状态', 'Current status'),
            value: localRuntime ? runtimeStatusLabel : status.label,
            toneClassName: (localRuntime ? runtimeIndexStatus === 'ready' : status.tone === 'success')
              ? 'text-emerald-700 dark:text-emerald-300'
              : status.tone === 'warning' || status.tone === 'failed'
                ? 'text-amber-700 dark:text-amber-300'
                : undefined
          },
          {
            label: copy('admin.vector_settings.retrieval_check', '真实检索', 'Live retrieval'),
            value: retrievalStatusLabel,
          },
        ]}
      />

      {!articleDraft && <>
      <div data-ui="vector-configuration-next-step" className="space-y-1 text-sm text-slate-600 dark:text-slate-300">
        <p className="inline-flex items-start gap-1.5">
          <span>{copy('admin.vector_settings.production_validation_title', '生产连接与索引验证', 'Production connection and index validation')}: {status.description}</span>
          {profile.validation.retrieval.status === 'pending' ? (
            <span data-ui="vector-retrieval-pending-hint">
              <AdminHelpTip label={copy('admin.vector_settings.retrieval_pending', '重建后执行一次正常的 Site Knowledge 搜索；这里会自动记录结果，不另设测试入口。', 'After rebuilding, run a normal Site Knowledge search. Its evidence appears here automatically.')}>
                {copy('admin.vector_settings.retrieval_pending', '重建后执行一次正常的 Site Knowledge 搜索；这里会自动记录结果，不另设测试入口。', 'After rebuilding, run a normal Site Knowledge search. Its evidence appears here automatically.')}
              </AdminHelpTip>
            </span>
          ) : null}
        </p>
      </div>
      {profile?.runtime ? <details data-testid="vector-runtime-profile" className="text-xs text-slate-500 dark:text-slate-400">
        <summary className="cursor-pointer">{zh ? '当前运行配置' : 'Current runtime'}: {profile.runtime.environment} · {runtimeStatusLabel}</summary>
        <p className="mt-2 break-all">{profile.runtime.model_id} · {profile.runtime.dimensions}D · {formatBackend(profile.runtime.backend)}</p>
      </details> : null}

      </>}
      {loadError ? <BackofficeDiagnosticNotice message={loadError} retryLabel={copy('common.retry', '重试', 'Retry')} onRetry={() => void loadProfile()} /> : null}
      {!snapshotCurrent ? <p role="status" className="text-sm text-amber-800 dark:text-amber-200">{copy('admin.vector_settings.stale_snapshot', '以下为上次读取的快照，最新状态未确认。请重试读取后再保存或重建。', 'The last read snapshot is shown below. The latest state is unconfirmed. Retry reading before saving or rebuilding.')}</p> : null}
      {error ? (
        <BackofficeDiagnosticNotice
          message={error}
          retryLabel={!snapshotCurrent || recoveryAction === 'read'
            ? copy('admin.vector_settings.retry_read', '重试读取状态', 'Retry reading state')
            : recoveryAction === 'embedding' || (recoveryAction === 'vector_store' && credential)
              ? copy('admin.vector_settings.retry_embedding', '重试 Embedding 并继续', 'Retry embedding and continue')
              : recoveryAction === 'vector_store'
                ? copy('admin.vector_settings.retry_vector_store', '仅重试 Vector store', 'Retry vector store only')
                : recoveryAction === 'rebuild'
                  ? copy('admin.vector_settings.retry_rebuild', '重试索引重建', 'Retry index rebuild')
                  : undefined}
          onRetry={recoveryAction || !snapshotCurrent ? () => {
            if (!snapshotCurrent || recoveryAction === 'read') { void loadProfile(); return; }
            if (recoveryAction === 'rebuild') void rebuildIndex();
            else if (recoveryAction) void saveConfiguration(recoveryAction);
          } : undefined}
        />
      ) : null}
      {editorDirty ? <p role="status" data-ui="vector-unsaved-draft" className="text-sm text-amber-800 dark:text-amber-200">{copy('admin.vector_settings.unsaved_draft', '有未保存的修改。步骤回执仅对应已提交的配置。', 'There are unsaved changes. Step receipts describe the submitted configuration only.')}</p> : null}
      {message && !(articleDraft && editorDirty) ? (
        <p
          role="status"
          className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200"
        >
          {message}
        </p>
      ) : null}

      <BackofficeSectionPanel data-vector-section="configuration" className="!shadow-none">
        <div className="flex flex-col gap-3 border-b border-slate-200 pb-4 dark:border-slate-800 sm:flex-row sm:items-start sm:justify-between">
          <div className="flex items-center gap-1">
            <h2 className="text-base font-semibold text-slate-950 dark:text-white">
              {articleDraft ? (zh ? '文章搜索 · Zilliz 测试连接' : 'Article search · Zilliz test connection') : localRuntime ? (zh ? '生产向量配置' : 'Production vector configuration') : copy(
                'admin.vector_settings.configuration_title',
                '向量配置',
                'Vector configuration'
              )}
            </h2>
            {!articleDraft && <AdminHelpTip label={copy('admin.vector_settings.configuration_scope', '配置范围', 'Configuration scope')}>
              {copy(
                'admin.vector_settings.configuration_desc',
                '固定档案由平台维护；只填写连接凭据并保存。',
                'The platform owns the fixed profile; only connection values can be saved here.'
              )}
            </AdminHelpTip>}
          </div>
          {articleDraft ? <BackofficeStatusBadge status="warning" label={articleDraft.token_configured
            ? (zh ? '已保存，未验证' : 'Saved, unverified') : (zh ? '未配置' : 'Not configured')} />
            : <BackofficeStatusBadge label={status.label} status={status.tone} />}
        </div>
        <fieldset disabled={actionBusy} className="mt-3 min-w-0" data-density="compact" data-vector-section="fixed-profile">
          <AdminConfigurationTable
            density="compact"
            ariaLabel={copy(
              'admin.vector_settings.configuration_table',
              '向量配置表',
              'Vector configuration table'
            )}
            itemHeading={copy('admin.vector_settings.configuration_item', '配置项', 'Setting')}
            valueHeading={copy(
              'admin.vector_settings.configuration_value',
              '当前值',
              'Current value'
            )}
            detailHeading={copy(
              'admin.vector_settings.configuration_note',
              '状态 / 说明',
              'Status / note'
            )}
          >
            {articleDraft ? <AdminConfigurationRow
              rowId="article-provider" label="SiliconFlow"
              value={<Link className="underline" href="/admin/ai-resources">{zh ? '在 AI 资源中管理' : 'Manage in AI resources'}</Link>}
              detail={zh ? '无需重复填写模型密钥。' : 'No additional model key is needed.'}
            /> : <>
            <AdminConfigurationRow
              rowId="fixed-profile"
              label={copy(
                'admin.vector_settings.fixed_profile_title',
                '固定向量档案',
                'Fixed vector profile'
              )}
              value={
                <details className="text-xs">
                  <summary className="cursor-pointer">{copy('admin.vector_settings.model', '模型', 'Model')}: {profile?.model_id || 'BAAI/bge-m3'}</summary>
                  <code className="mt-2 block break-all">{profile?.profile_id || 'site-knowledge.zh.v1'} · {profile?.dimensions || 1024} · {profile?.metric || 'COSINE'}</code>
                </details>
              }
              detail={copy(
                'admin.vector_settings.fixed_profile_desc',
                '模型、维度、距离算法和生产向量库由平台统一维护，不能在此修改。',
                'The platform owns the model, dimensions, metric, and production vector store.'
              )}
            />
            <AdminConfigurationRow
              rowId="provider-key"
              label="SiliconFlow API Key"
              value={
                <AdminCredentialField
                  mode={profile?.provider.configured ? 'edit' : 'create'}
                  revealed={providerCredentialRevealed}
                  value={credential}
                  label="SiliconFlow API Key"
                  unchangedLabel={copy(
                    'admin.vector_settings.credential_saved',
                    '已保存，原值不会显示',
                    'Saved; the original value is never shown'
                  )}
                  replaceLabel={copy(
                    'admin.vector_settings.replace_credential',
                    '替换密钥',
                    'Replace key'
                  )}
                  cancelReplacementLabel={copy(
                    'admin.vector_settings.cancel_replace_credential',
                    '取消替换',
                    'Cancel replacement'
                  )}
                  keepCurrentPlaceholder={copy(
                    'admin.vector_settings.new_credential',
                    '输入新 API Key',
                    'Enter a new API key'
                  )}
                  density="compact"
                  hideLabel
                  onChange={setCredential}
                  onReveal={() => setProviderCredentialRevealed(true)}
                  onCancelReplacement={() => {
                    setProviderCredentialRevealed(false);
                    setCredential('');
                  }}
                />
              }
              detail={
                profile?.provider.verified
                  ? copy(
                      'admin.vector_settings.provider_verified',
                      '已保存并通过 BGE-M3 1024 维真实探测。',
                      'Saved and verified by a live BGE-M3 1024-dimension probe.'
                    )
                  : copy(
                      'admin.vector_settings.provider_unverified',
                      '保存后执行真实探测；密钥不会回显。',
                      'Saving runs a live probe; the key is never returned.'
                    )
              }
            />
            </>}
            <AdminConfigurationRow
              rowId="zilliz-endpoint"
              label="Zilliz Endpoint"
              value={
                <input
                  type="url"
                  inputMode="url"
                  autoComplete="url"
                  className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                  value={zillizEndpoint}
                  onChange={(event) => setZillizEndpoint(event.target.value)}
                  placeholder="https://…vectordb.zilliz…"
                  aria-label="Zilliz Endpoint"
                />
              }
              detail={copy(
                'admin.vector_settings.zilliz_endpoint_notice',
                '使用集群详情中的公共 Endpoint。',
                'Use the public endpoint from the cluster details.'
              )}
            />
            <AdminConfigurationRow
              rowId="zilliz-token"
              label="Zilliz Token"
              value={
                <AdminCredentialField
                  mode={articleDraft ? (articleDraft.token_configured ? 'edit' : 'create') : profile?.vector_store.token_configured ? 'edit' : 'create'}
                  revealed={zillizTokenRevealed}
                  value={zillizToken}
                  label="Zilliz Token"
                  unchangedLabel={copy(
                    'admin.vector_settings.token_saved',
                    '已保存，原值不会显示',
                    'Saved; the original value is never shown'
                  )}
                  replaceLabel={copy(
                    'admin.vector_settings.replace_token',
                    '替换 Token',
                    'Replace token'
                  )}
                  cancelReplacementLabel={copy(
                    'admin.vector_settings.cancel_replace_token',
                    '取消替换',
                    'Cancel replacement'
                  )}
                  keepCurrentPlaceholder={copy(
                    'admin.vector_settings.new_token',
                    '输入新 Token',
                    'Enter a new token'
                  )}
                  density="compact"
                  hideLabel
                  onChange={setZillizToken}
                  onReveal={() => setZillizTokenRevealed(true)}
                  onCancelReplacement={() => {
                    setZillizTokenRevealed(false);
                    setZillizToken('');
                  }}
                />
              }
              detail={
                articleDraft ? (zh ? '更换集群时需填写新 Token。' : 'Enter a new token when changing clusters.') : profile?.vector_store.verified
                  ? copy(
                      'admin.vector_settings.store_verified',
                      '已保存并通过固定 Collection 检测。',
                      'Saved and verified against the fixed collection.'
                    )
                  : copy(
                      'admin.vector_settings.store_unverified',
                      '保存后会检测并初始化固定 Collection。',
                      'Saving checks and initializes the fixed collection.'
                    )
              }
            />
            {!articleDraft && <AdminConfigurationRow
              rowId="fixed-collection"
              label="Collection"
              value={
                <code className="text-xs">
                  {profile?.vector_store.collection || 'site_knowledge_zh_v1'}
                </code>
              }
              detail={copy(
                'admin.vector_settings.collection_fixed',
                '固定为 1024 维 COSINE；不兼容时不会修改。',
                'Fixed to 1024-dimension COSINE; incompatible collections are not changed.'
              )}
            />}
          </AdminConfigurationTable>
        </fieldset>
        <div className="mt-4 flex justify-end">
          <button
            type="button"
            className="btn btn-primary"
            disabled={actionBusy || indexInProgress || !snapshotCurrent}
            onClick={() => void saveConfiguration()}
          >
            {savingConfiguration
              ? copy('common.saving', '保存中…', 'Saving…')
              : copy('admin.vector_settings.save_configuration', '保存配置', 'Save configuration')}
          </button>
        </div>
        {!articleDraft && configurationReceipt ? (
          <div
            className="mt-4 border-t border-slate-200 pt-4 dark:border-slate-800"
            data-ui="vector-configuration-save-receipt"
            role="status"
          >
            {!editorDirty && !configurationReceipt.failedStep && configurationReceipt.vectorStore === 'succeeded' ? (
              <p className="mb-2 text-sm font-semibold text-emerald-700 dark:text-emerald-300">
                {copy(
                  'admin.vector_settings.configuration_saved',
                  '配置已保存，并已完成当前固定档案的连接检测。',
                  'Configuration saved and checked against the current fixed profile.'
                )}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-4 text-sm">
              <span>
                {copy('admin.vector_settings.embedding_step', 'Embedding 配置', 'Embedding configuration')}: {' '}
                <strong>{stepLabels[configurationReceipt.embedding === 'succeeded' && credential ? 'not_started' : configurationReceipt.embedding]}</strong>
              </span>
              <span>
                {copy('admin.vector_settings.vector_store_step', 'Vector store 配置', 'Vector store configuration')}: {' '}
                <strong>{stepLabels[configurationReceipt.vectorStore === 'succeeded' && (endpointDirty || zillizToken) ? 'not_started' : configurationReceipt.vectorStore]}</strong>
              </span>
            </div>
          </div>
        ) : null}
      </BackofficeSectionPanel>

      {!articleDraft && <>
      <BackofficeSectionPanel data-vector-section="validation">
        <div className="border-b border-slate-200 pb-4 dark:border-slate-800">
          <h2 className="text-base font-semibold text-slate-950 dark:text-white">
            {copy('admin.vector_settings.production_validation_title', '生产连接与索引验证', 'Production connection and index validation')}
          </h2>
          <p className="mt-1 text-sm leading-6 text-slate-600 dark:text-slate-300">
            {copy(
              'admin.vector_settings.production_validation_desc',
              '下表验证生产 BGE-M3 / Zilliz 配置，不代表上方本地运行环境。进行中的索引任务会自动刷新。',
              'These checks cover the production BGE-M3 / Zilliz configuration, independently of the local runtime above. Index work in progress refreshes automatically.'
            )}
          </p>
        </div>
        <div className="mt-4">
          <AdminConfigurationTable
            ariaLabel={copy(
              'admin.vector_settings.validation_table',
              '验证结果表',
              'Validation results table'
            )}
            itemHeading={copy('admin.vector_settings.validation_item', '验证项', 'Check')}
            valueHeading={copy('admin.vector_settings.validation_result', '结果', 'Result')}
            detailHeading={copy(
              'admin.vector_settings.validation_evidence',
              '证据 / 后续操作',
              'Evidence / next step'
            )}
          >
            <AdminConfigurationRow
              rowId="connection-check"
              label={`1. ${copy('admin.vector_settings.connection_check', '连接检测', 'Connection check')}`}
              value={
                <BackofficeStatusBadge
                  label={
                    connectionReady
                      ? copy('common.ready', '已通过', 'Passed')
                      : copy('admin.vector_settings.not_ready', '未完成', 'Not ready')
                  }
                  status={connectionReady ? 'success' : 'inactive'}
                />
              }
              detail={copy(
                'admin.vector_settings.connection_check_desc',
                'Embedding 与 Zilliz 均需通过真实探测。',
                'Both embedding and Zilliz must pass live probes.'
              )}
            />
            <AdminConfigurationRow
              rowId="index-check"
              label={`2. ${copy('admin.vector_settings.index_check', '索引检测', 'Index check')}`}
              value={
                <BackofficeStatusBadge
                  label={
                    indexReady
                      ? copy('common.ready', '已通过', 'Passed')
                      : profile.validation.index.status === 'not_ready'
                        ? copy('admin.vector_settings.index_waiting_connection', '等待连接配置', 'Awaiting connection configuration')
                      : profile.validation.index.status === 'rebuilding'
                        ? copy('admin.vector_settings.status_rebuilding', '正在重建', 'Rebuilding')
                      : profile?.validation.index.status === 'awaiting_site_sync'
                        ? copy(
                            'admin.vector_settings.awaiting_site_sync',
                            '站点更新中',
                            'Refreshing sites'
                          )
                        : profile?.validation.index.status === 'empty'
                          ? copy('admin.vector_settings.index_empty', '暂无资料', 'No content')
                          : profile.validation.index.status === 'failed'
                            ? copy('admin.vector_settings.status_rebuild_failed', '重建失败', 'Rebuild failed')
                          : profile.validation.index.status === 'reindex_required'
                            ? copy('admin.vector_settings.reindex_needed', '需要重建', 'Rebuild needed')
                            : copy('admin.vector_settings.status_unknown', '状态未知', 'Unknown state')
                  }
                  status={indexReady ? 'success' : 'warning'}
                />
              }
              detail={
                profile.validation.index.status === 'not_ready'
                  ? copy('admin.vector_settings.connection_required', '请先完成连接配置和检测。', 'Complete connection configuration and checks first.')
                  : profile?.validation.index.reason === 'embedding_space_mismatch'
                  ? copy(
                      'admin.vector_settings.index_space_mismatch',
                      '现有资料属于旧向量空间。启动后，各站点会在后台自动重送公开内容，不会混入旧索引。',
                      'Existing content belongs to an older vector space. Once started, sites resend public content in the background without mixing it into the old index.'
                    )
                  : copy(
                      'admin.vector_settings.index_counts',
                      `Cloud 已有 ${profile?.validation.index.source_document_count || 0} 篇资料、${profile?.validation.index.source_chunk_count || 0} 个分块；Zilliz 已确认 ${profile?.validation.index.indexed_chunk_count || 0} 个分块。`,
                      `Cloud has ${profile?.validation.index.source_document_count || 0} documents and ${profile?.validation.index.source_chunk_count || 0} chunks; ${profile?.validation.index.indexed_chunk_count || 0} Zilliz chunks are confirmed.`
                    )
              }
            />
            <AdminConfigurationRow
              rowId="retrieval-check"
              label={`3. ${copy('admin.vector_settings.retrieval_check', '真实检索', 'Live retrieval')}`}
              value={
                <BackofficeStatusBadge
                  label={
                    retrievalStatusLabel
                  }
                  status={
                    retrievalPassed
                      ? 'success'
                      : profile?.validation.retrieval.status === 'failed'
                        ? 'failed'
                        : 'inactive'
                  }
                />
              }
              detail={
                profile.validation.retrieval.status !== 'pending' && profile.validation.retrieval.last_verified_at
                  ? <div className="space-y-1">
                      <p>{copy('admin.vector_settings.retrieval_evidence', `最近检索：${profile.validation.retrieval.last_verified_at} · ${profile.validation.retrieval.result_count} 条结果。`, `Latest search: ${profile.validation.retrieval.last_verified_at} · ${profile.validation.retrieval.result_count} results.`)}</p>
                      {profile.validation.retrieval.status === 'no_hit' ? <p>{copy('admin.vector_settings.no_hit_next', '请核对资料范围、索引和查询相关性；零命中不表示尚未执行。', 'Check content scope, indexing, and query relevance; no hits does not mean the search was not executed.')}</p> : null}
                    </div>
                  : copy('admin.vector_settings.retrieval_pending', '重建后执行一次正常的 Site Knowledge 搜索；这里会自动记录结果，不另设测试入口。', 'After rebuilding, run a normal Site Knowledge search. Its evidence appears here automatically.')
              }
            />
          </AdminConfigurationTable>
        </div>
        {indexNeedsAction ? (
          <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-xs leading-5 text-slate-500 dark:text-slate-400">
              {copy(
                'admin.vector_settings.rebuild_boundary',
                '仅迁移 Cloud 已接收的公开站点资料；不会写入 WordPress，也不会重新消耗普通 AI 积分。',
                'Only public content already received by Cloud is moved. WordPress is not written and ordinary AI credits are not consumed.'
              )}
            </p>
            <button
              type="button"
              className="btn btn-secondary shrink-0"
              disabled={actionBusy || indexInProgress || !connectionReady || !snapshotCurrent}
              onClick={() => void rebuildIndex()}
            >
              {rebuilding
                ? copy('admin.vector_settings.rebuilding', '重建中…', 'Rebuilding…')
                : profile?.validation.index.reason === 'embedding_space_mismatch' ||
                    profile?.validation.index.status === 'awaiting_site_sync'
                  ? copy(
                      'admin.vector_settings.start_automatic_sync',
                      '启动自动更新',
                      'Start automatic refresh'
                    )
                  : copy(
                      'admin.vector_settings.rebuild_index',
                      '重建向量索引',
                      'Rebuild vector index'
                    )}
            </button>
          </div>
        ) : null}
      </BackofficeSectionPanel>

      <AdminSettingsDisclosure
        dataUi="vector-settings-technical-details"
        title={copy('admin.vector_settings.advanced_details', '技术详情', 'Technical details')}
        description={copy(
          'admin.vector_settings.technical_details_desc',
          '连接标识、当前后端和索引策略。',
          'Connection identifiers, active backend, and index policy.'
        )}
        statusLabel={status.label}
        statusTone={
          status.tone === 'success'
            ? 'configured'
            : status.tone === 'warning' || status.tone === 'failed'
              ? 'attention'
              : 'neutral'
        }
      >
        <dl className="grid gap-4 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-xs text-slate-500 dark:text-slate-400">Connection ID</dt>
            <dd className="mt-1 break-all text-slate-800 dark:text-slate-100">
              {profile?.provider.connection_id || 'site_knowledge_vector_siliconflow'}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500 dark:text-slate-400">
              {copy('admin.vector_settings.active_backend', '当前后端', 'Active backend')}
            </dt>
            <dd className="mt-1 text-slate-800 dark:text-slate-100">
              {formatBackend(profile?.active_backend || '')}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500 dark:text-slate-400">
              {copy('admin.vector_settings.last_verified', '最近验证', 'Last verified')}
            </dt>
            <dd className="mt-1 text-slate-800 dark:text-slate-100">
              {profile?.provider.last_tested_at || '—'}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500 dark:text-slate-400">
              {copy('admin.vector_settings.reindex_policy', '索引策略', 'Index policy')}
            </dt>
            <dd className="mt-1 text-slate-800 dark:text-slate-100">
              {copy(
                'admin.vector_settings.reindex_required',
                '档案事实变化后必须重建',
                'Reindex after profile facts change'
              )}
            </dd>
          </div>
        </dl>
        <p className="mt-4 border-t border-slate-200 pt-3 text-xs leading-5 text-slate-500 dark:border-slate-800 dark:text-slate-400">
          {copy(
            'admin.vector_settings.boundary',
            '该页面只管理 Cloud 运行配置；Site Knowledge 结果仍为建议型，不拥有 WordPress 写入权限。',
            'This page manages Cloud runtime configuration only. Site Knowledge remains suggestion-only and has no WordPress write authority.'
          )}
        </p>
      </AdminSettingsDisclosure>
      </>}
      <ConfirmModal
        isOpen={Boolean(pendingNavigationHref)}
        title={copy('admin.vector_settings.discard_title', '放弃未保存的修改？', 'Discard unsaved changes?')}
        message={copy('admin.vector_settings.discard_confirm', '离开将丢弃向量配置草稿，已保存的配置不会受影响。', 'Leaving discards the vector configuration draft. Saved configuration is not affected.')}
        confirmLabel={copy('admin.vector_settings.discard_action', '放弃修改并离开', 'Discard and leave')}
        cancelLabel={copy('admin.vector_settings.keep_editing', '继续编辑', 'Keep editing')}
        variant="danger"
        onClose={cancelNavigation}
        onConfirm={() => {
          const href = pendingNavigationHref;
          setCredential('');
          setZillizToken('');
          setZillizEndpoint(endpointBaseline);
          setPendingNavigationHref('');
          confirmNavigation(href);
        }}
      />
    </BackofficePageStack>
  );
}
