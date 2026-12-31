import React, { useRef, useState } from 'react';
import { BackofficeSectionPanel } from '@/components/backoffice/BackofficeScaffold';
import { ConfirmModal } from '@/components/ui/Modal';
import { createApiClient } from '@/lib/api-client';
import { readDelivery, type Delivery } from './profile';

const client = createApiClient({ idempotencyPrefix: 'knowledge_delivery' });
const reasons: Record<string, [string, string]> = {
  environment: ['当前环境不能修改此投递策略。', 'This policy is read-only in this environment.'],
  article_mount: ['开发环境缺少 Milvus 文章凭据，不能启用新投递。', 'Development Milvus article credentials are missing. New delivery cannot be enabled.'],
  media_mount: ['开发环境缺少 Milvus 媒体凭据，不能启用新投递。', 'Development Milvus media credentials are missing. New delivery cannot be enabled.'],
  provider: ['请先在模型供应商中配置唯一可用的 SiliconFlow 执行账户。', 'Configure one ready SiliconFlow execution account in Model suppliers.'],
  budget: ['请先配置账户的人民币日预算和月预算。', 'Configure daily and monthly CNY budgets first.'],
  emergency_stop: ['商业服务已紧急暂停。', 'Commercial services are stopped.'],
  account_changed: ['账户已变更，需核对原绑定。', 'Account changed. Review existing bindings.'],
  search_policy: ['原策略包含搜索授权，需单独核对。', 'Review the existing search grant separately.'],
};

type Kind = 'article' | 'media';
export function DeliverySettings({ value, zh, disabled, onSave, onEdit, onUnknown }: {
  value: Delivery; zh: boolean; disabled: boolean; onSave: (next: Delivery) => void;
  onEdit: (editing: boolean) => void; onUnknown: () => void;
}) {
  const [kind, setKind] = useState<Kind | null>(null);
  const [search, setSearch] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [saving, setSaving] = useState(false);
  const pending = useRef(false);
  const [prices, setPrices] = useState({ evidence: '', text_price: '', image_price: '' });
  const t = (cn: string, en: string) => zh ? cn : en;
  const reason = (key: string) => reasons[key]?.[zh ? 0 : 1] ?? t('策略异常，请核对。', 'Review invalid policy.');
  const label = (k: Kind) => k === 'article' ? t('文章', 'Article') : t('媒体', 'Media');
  const action = (k: Kind) => (value[k].enabled ? t('暂停', 'Pause ') : t('启用', 'Enable ')) + label(k) + t('投递', ' delivery');
  const searchAction = (k: Kind) => (value[k].native_search ? t('暂停', 'Pause ') : t('启用', 'Enable ')) + label(k) + t('搜索', ' search');
  function close() {
    setSearch(false); setKind(null); setConfirm(false); onEdit(false);
    setPrices({ evidence: '', text_price: '', image_price: '' });
  }
  async function save() {
    if (!kind || disabled || pending.current) return;
    pending.current = true; setSaving(true); setConfirm(false);
    const { enabled, revision, native_search } = value[kind];
    try {
      const response = await client.request<Delivery>('/api/admin/site-knowledge-vector-profile/delivery', {
        method: 'PUT', body: search ? { kind, revision, operation: 'search', enabled: !native_search, confirmed: true } : { kind, revision, enabled: !enabled, confirmed: true,
          ...(!enabled && { evidence: prices.evidence, text_price: Number(prices.text_price),
            ...(kind === 'media' && { image_price: Number(prices.image_price) }) }) }
      });
      const next = readDelivery(response.data);
      const row = next[kind];
      if (row.revision === revision) throw new Error('Unchanged');
      if (search) {
        if (!row.enabled || !row.search_managed || row.native_search === native_search ||
          row.text_price !== value[kind].text_price || row.image_price !== value[kind].image_price ||
          (row.native_search && (next.blocked || row.blocked))) throw new Error('Unconfirmed');
      } else if (row.native_search || row.enabled === enabled || (enabled === false &&
        (next.blocked || next[kind].blocked || next[kind].text_price !== Number(prices.text_price) ||
        (kind === 'media' && next.media.image_price !== Number(prices.image_price))))) throw new Error('Unconfirmed');
      onSave(next);
    } catch { onUnknown(); }
    finally { close(); pending.current = false; setSaving(false); }
  }
  return <BackofficeSectionPanel>
    <h2 className="font-semibold">{t('WordPress 知识库投递与搜索', 'WordPress knowledge delivery and search')}</h2>
    <p className="mt-2 text-sm">{t('先启用投递，再按需开启搜索。新站首次连接时获得当时的权限，旧站不补开。暂停投递会同时关闭该类搜索，不删除索引。', 'Enable delivery before search. New sites receive permissions at first connection. No backfill. Pausing delivery also turns off search without deleting indexes.')}</p>
    {value.blocked && <p role="status" className="mt-2 font-medium">{reason(value.blocked)}</p>}
    {(['article', 'media'] as const).map(k => {
      const row = value[k];
      return <div key={k} className="mt-3 border-t pt-3 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div><strong>{label(k)}</strong> · {!row.configured ? t('未配置', 'Not configured') : row.enabled ? t('已保存：投递开启', 'Saved: delivery on') : t('投递已暂停', 'Delivery paused')}
            {row.configured && (row.native_search ? t(' · 搜索开启', ' · Search on') : t(' · 搜索关闭', ' · Search off'))}
            {row.text_price !== null && ` · ${k === 'article' ? t('文本', 'Text') : t('查询', 'Query')} ¥${row.text_price}${row.image_price !== null ? ` / ${t('图片', 'Image')} ¥${row.image_price}` : ''} ${t('每百万 token', 'per million tokens')}`}
            {row.blocked && <p>{reason(row.blocked)}</p>}
          </div>
          {value.blocked !== 'environment' && row.blocked !== 'environment' && <div className="flex flex-wrap gap-2">
            {row.search_managed && <button className="btn btn-secondary" disabled={disabled || !!kind || (!row.native_search && !!(value.blocked || row.blocked))}
              onClick={() => { setKind(k); setSearch(true); onEdit(true); setConfirm(true); }}>{searchAction(k)}</button>}
            <button className="btn btn-secondary" disabled={disabled || !!kind || (!!row.blocked && !['account_changed', `${k}_mount`].includes(row.blocked)) || (!row.enabled && !!(value.blocked || row.blocked))}
            onClick={() => { setKind(k); onEdit(true); setConfirm(row.enabled); }}>{action(k)}</button>
          </div>}
        </div>
        {kind === k && !row.enabled && <form onSubmit={event => { event.preventDefault(); setConfirm(true); }}>
          <fieldset className="mt-3 flex flex-wrap items-end gap-3" disabled={disabled || saving}>
            <legend>{value.model} · 4096 {t('维。填写已核验的报价（元/百万 token）及验证记录编号，不要填写密钥。此处不会调用模型验证。', 'dimensions. Enter verified rates (CNY/million tokens) and a verification record ID, not a key. No model probe is run.')}</legend>
            {(['text_price', 'image_price', 'evidence'] as const).map(field => field === 'image_price' && k === 'article' ? null :
              <label key={field}>{field === 'evidence' ? t('验证编号（3–12 位数字）', 'Evidence ID (3–12 digits)') : field === 'image_price' ? t('图片报价', 'Image rate') : k === 'media' ? t('查询报价', 'Query rate') : t('文本报价', 'Text rate')}
                <input required className="input mt-1 block w-44" {...(field === 'evidence' ? { pattern: '[0-9]{3,12}', maxLength: 12 } : { type: 'number', min: '0.00000001', max: '1000000000', step: 'any' })}
                  value={prices[field]} onChange={e => setPrices({ ...prices, [field]: e.target.value })} />
              </label>)}
            <button className="btn btn-primary">{t('核对并启用', 'Review and enable')}</button>
            <button type="button" onClick={close} className="btn btn-secondary">{t('取消', 'Cancel')}</button>
          </fieldset>
        </form>}
      </div>;
    })}
    {kind && <ConfirmModal isOpen={confirm} title={search ? searchAction(kind) : action(kind)} confirmLabel={t('确认更改', 'Confirm change')} cancelLabel={t('返回', 'Back')}
      message={search ? (value[kind].native_search
        ? t('停止该类新搜索，保留投递、索引和在途请求。', 'Stop new searches of this type. Delivery, indexes and in-flight requests remain.')
        : `${t('允许新站搜索，并恢复已有搜索资格的站点。查询文本会发送给 SiliconFlow，按', 'Allow search for new sites and resume previously authorized sites. Queries go to SiliconFlow at')} ¥${value[kind].text_price} ${t('每百万 token 计费，共用账户预算。', 'per million tokens against the shared budget.')}`)
        : value[kind].enabled ? t('暂停新站绑定和后续付费投递，同时关闭该类搜索。保留索引和在途任务。恢复投递不会自动恢复搜索。', 'Stop new bindings, paid delivery and search. Keep indexes and in-flight work. Resuming delivery will not resume search.') :
        `${t('我已核验当前账户的', 'I verified this account for')} ${value.model} · 4096 · ${kind === 'media' ? t('图片与查询', 'image and query') : t('单文本', 'single text')} · #${prices.evidence} · ¥${prices.text_price}${kind === 'media' ? ` / ¥${prices.image_price}` : ''} ${t('每百万 token。此后已绑定站点也可能产生费用。', 'per million tokens. Existing bindings may incur charges.')}`}
      onClose={() => value[kind].enabled ? close() : setConfirm(false)} onConfirm={() => void save()} />}
  </BackofficeSectionPanel>;
}
