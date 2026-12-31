'use client';

import { ApiError } from '@/lib/errors';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  BackofficeConfigurationHeader,
  BackofficePageStack,
  BackofficeSectionPanel,
} from '@/components/backoffice/BackofficeScaffold';
import {
  AdminConfigurationRow,
  AdminConfigurationTable
} from '@/components/admin/AdminConfigurationTable';
import { AdminCredentialField } from '@/components/admin/AdminCredentialField';
import { ConfirmModal } from '@/components/ui/Modal';
import { useLocale } from '@/contexts/LocaleContext';
import { useAdminNavigationGuard } from '@/hooks/useAdminNavigationGuard';
import { DeliverySettings } from '@/features/admin/vector-settings/DeliverySettings';
import { readVectorProfile, type VectorProfile } from '@/features/admin/vector-settings/profile';
import { createApiClient } from '@/lib/api-client';

const vectorSettingsClient = createApiClient({
  idempotencyPrefix: 'vector_settings'
});
export default function VectorSettingsPage() {
  const { locale, t } = useLocale();
  const zh = locale.startsWith('zh');
  const copy = useCallback(
    (key: string, zhText: string, enText: string) => t(key, {}, zh ? zhText : enText),
    [t, zh]
  );
  const [profile, setProfile] = useState<VectorProfile | null>(null);
  const articleDraft = profile?.article_draft;
  const [zillizEndpoint, setZillizEndpoint] = useState('');
  const [zillizToken, setZillizToken] = useState('');
  const [zillizTokenRevealed, setZillizTokenRevealed] = useState(false);
  const [busy, setBusy] = useState(true);
  const [unknown, setUnknown] = useState(false);
  const [error, setError] = useState('');
  const pending = useRef(false);
  const endpointBaseline = articleDraft?.endpoint ?? '';
  const editorDirty = Boolean(zillizToken || zillizEndpoint !== endpointBaseline);
  const [editingDelivery, setEditingDelivery] = useState(false);
  const router = useRouter();
  const [pendingNavigationHref, setPendingNavigationHref] = useState('');
  const { confirmNavigation, cancelNavigation } = useAdminNavigationGuard(
    editorDirty || editingDelivery, setPendingNavigationHref, href => router.push(href),
  );

  const load = useCallback(async () => {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    try {
      const response = await vectorSettingsClient.request<VectorProfile>('/api/admin/site-knowledge-vector-profile');
      const next = readVectorProfile(response.data);
      setProfile(next);
      setZillizEndpoint(next.article_draft?.endpoint ?? '');
      setZillizToken('');
      setZillizTokenRevealed(false);
      setError('');
      setUnknown(false);
    } catch {
      setUnknown(true);
      setError(zh ? '无法读取配置，请重新读取。' : 'Could not read configuration. Reload to retry.');
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }, [zh]);
  useEffect(() => { void load(); }, [load]);

  async function saveConfiguration() {
    if (pending.current || unknown || !articleDraft) return;
    const endpoint = zillizEndpoint.trim();
    const token = zillizToken.trim();
    if (!endpoint) return setError(zh ? '请填写 Zilliz Endpoint。' : 'Enter the Zilliz endpoint.');
    if (!token && (zillizTokenRevealed || !articleDraft.token_configured || endpoint !== endpointBaseline)) {
      return setError(zh ? '请填写 Zilliz Token。' : 'Enter the Zilliz token.');
    }
    pending.current = true;
    setBusy(true);
    setError('');
    try {
      const response = await vectorSettingsClient.request<VectorProfile>('/api/admin/site-knowledge-vector-profile/vector-store', {
        method: 'PUT', body: { mode: 'article_draft', endpoint, token: token || null }
      });
      const next = readVectorProfile(response.data);
      if (!next.article_draft?.token_configured || next.article_draft.endpoint !== endpoint.replace(/\/+$/, '')) throw new Error('Unconfirmed');
      setProfile({ ...next, delivery: profile?.delivery });
      setZillizEndpoint(next.article_draft.endpoint);
      setZillizToken('');
      setZillizTokenRevealed(false);
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 400) {
        setError(zh ? '请检查集群地址和 Token。' : 'Check the cluster endpoint and token.');
      } else {
        setUnknown(true);
        setError(zh ? '保存结果未确认。重新读取会清除未保存的输入，不会重复提交。' : 'Save unconfirmed. Reload discards edits without resubmitting.');
      }
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }

  return (
    <BackofficePageStack data-page-model="configuration">
      <BackofficeConfigurationHeader
        title={copy('admin.vector_settings.title', '站点向量服务', 'Site vector service')}
        description={zh ? '查看当前环境的向量模型和索引存储，分别管理文章与媒体的投递和搜索权限。' : 'Review the vector model and index storage for this environment and manage delivery and search permissions for articles and media separately.'}
        secondaryAction={
          <Link href="/admin/vector-observability" className="btn btn-secondary">
            {copy(
              'admin.vector_settings.open_observability',
              '查看向量诊断',
              'Open vector diagnostics'
            )}
          </Link>
        }
        summaryItems={[]}
      />
      {error && <p role="alert">{error}</p>}
      {unknown && <button className="btn btn-secondary" disabled={busy} onClick={() => void load()}>{zh ? '重新读取' : 'Reload'}</button>}
      {busy && !profile && <p role="status">{zh ? '正在读取配置…' : 'Loading configuration…'}</p>}
      {profile && <BackofficeSectionPanel>
        <h2 className="font-semibold">{profile.runtime.environment === 'production'
          ? (zh ? '正式运行配置' : 'Production runtime configuration')
          : (zh ? '当前环境运行配置' : 'Current runtime configuration')}</h2>
        <p className="mt-2 break-all text-sm">{profile.runtime.environment} · {profile.runtime.backend} · {profile.runtime.provider_id} · {profile.runtime.model_id} · {profile.runtime.dimensions} {zh ? '维' : 'dimensions'}</p>
        <Link className="underline text-sm" href="/admin/ai-resources">{zh ? '在模型供应商中管理 SiliconFlow 账户' : 'Manage SiliconFlow in Model suppliers'}</Link>
      </BackofficeSectionPanel>}
      {profile?.delivery && <DeliverySettings value={profile.delivery} zh={zh} disabled={busy || unknown}
        onEdit={setEditingDelivery} onSave={delivery => setProfile({ ...profile, delivery })}
        onUnknown={() => {
          setUnknown(true);
          setError(zh ? '策略发生变化或保存结果未确认，请重新读取。' : 'Policy changed or save unconfirmed. Reload before editing.');
        }} />}
      {articleDraft && <BackofficeSectionPanel>
        <h2 className="font-semibold">{zh ? '文章搜索 · Zilliz 测试连接' : 'Article search · Zilliz test connection'}</h2>
        <p className="mt-2 text-sm">{zh ? '仅保存测试连接，不会创建集合或切换当前搜索。' : 'Saving this test connection does not create a collection or switch the current search backend.'}</p>
        <p role="status" className="mt-2 text-sm">{editorDirty ? (zh ? '有未保存的修改。' : 'Unsaved changes.') : articleDraft.token_configured
          ? (zh ? '已保存，尚未验证或启用。' : 'Saved. Not verified or enabled.') : (zh ? '未配置' : 'Not configured')}</p>
        <fieldset disabled={busy || unknown} className="mt-3 min-w-0">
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
                  mode={articleDraft.token_configured ? 'edit' : 'create'}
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
              detail={zh ? '更换集群时需填写新 Token。' : 'Enter a new token when changing clusters.'}
            />
          </AdminConfigurationTable>
          <div className="mt-4 flex justify-end">
            <button type="button" className="btn btn-primary" onClick={() => void saveConfiguration()}>
              {busy ? copy('common.saving', '保存中…', 'Saving…') : (zh ? '保存测试连接' : 'Save test connection')}
            </button>
          </div>
        </fieldset>
      </BackofficeSectionPanel>}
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
          setZillizToken('');
          setZillizEndpoint(endpointBaseline);
          setPendingNavigationHref('');
          confirmNavigation(href);
        }}
      />
    </BackofficePageStack>
  );
}
