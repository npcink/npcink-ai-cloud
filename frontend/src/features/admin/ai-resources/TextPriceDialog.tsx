'use client';

import { useEffect, useRef, useState } from 'react';
import { AdminWorkbenchDialog } from '@/components/admin/AdminWorkbenchDialog';
import { useLocale } from '@/contexts/LocaleContext';
import { adminWriteOutcomeUnknown } from '@/lib/admin-write-outcome';
import { ApiError } from '@/lib/errors';
import { aiResourcesClient } from './directory';
import { priceBody, priceSlot, rateKeys, savedRates, type PriceDraft, type PriceSlot } from './text-price';

export type PriceTarget = { connectionId: string; modelId: string; supplierName: string };

async function readSlot(target: PriceTarget) {
  const { data } = await aiResourcesClient.request<{ available_instances: { text: PriceSlot[]; vision?: PriceSlot[] } }>('/api/admin/runtime-profiles');
  const { text, vision = [] } = data.available_instances;
  return priceSlot([...text, ...vision], target.connectionId, target.modelId);
}

export function TextPriceDialog({ target, onClose }: { target: PriceTarget; onClose: () => void }) {
  const { t } = useLocale();
  const [slot, setSlot] = useState<PriceSlot | null>(null);
  const [draft, setDraft] = useState<PriceDraft | null>(null);
  const [state, setState] = useState<'loading' | 'blocked' | 'failed' | 'edit' | 'saving' | 'conflict' | 'unknown' | 'pending' | 'saved'>('loading');
  const [error, setError] = useState('');
  const [discard, setDiscard] = useState(false);
  const [reload, setReload] = useState(0);
  const writing = useRef(false);
  const dirty = slot && draft && rateKeys.some(key => savedRates(slot)[key] !== draft[key]);
  const locked = state !== 'edit' || discard;

  useEffect(() => {
    let active = true;
    void readSlot(target).then(row => {
      if (!active) return;
      setSlot(row);
      setDraft(row && savedRates(row));
      setState(row ? 'edit' : 'blocked');
    }).catch(() => { if (active) setState('failed'); });
    return () => { active = false; };
  }, [target, reload]);

  async function save() {
    if (!slot || !draft || locked || !dirty || writing.current) return;
    const body = priceBody(slot, draft);
    if (!body) return setError(t('admin.quote.range'));
    writing.current = true;
    setError('');
    setState('saving');
    let accepted = false;
    try {
      const { data } = await aiResourcesClient.request<{ connection_id: string; instance_id: string; model_id: string; endpoint_variant: string; revision: string }>(
        `/api/admin/provider-connections/${encodeURIComponent(target.connectionId)}/text-price`, { method: 'PUT', body },
      );
      if (data?.connection_id !== target.connectionId || data.model_id !== target.modelId || data.instance_id !== slot.instance_id
        || data.endpoint_variant !== 'responses' || !data.revision || data.revision === slot.expected_model_revision) return setState('unknown');
      accepted = true;
      const latest = await readSlot(target);
      if (!latest || latest.instance_id !== slot.instance_id || latest.expected_model_revision !== data.revision
        || latest.text_price_cny.status !== 'ready' || rateKeys.some(key => latest.text_price_cny.rates[key] !== (body[key] ?? null))) return setState('pending');
      setSlot(latest);
      setDraft(savedRates(latest));
      setState('saved');
    } catch (cause) {
      if (accepted) setState('pending');
      else if (adminWriteOutcomeUnknown(cause)) setState('unknown');
      else if (cause instanceof ApiError && cause.statusCode === 409) setState('conflict');
      else {
        setState('edit');
        setError(t('admin.quote.rejected'));
      }
    } finally {
      writing.current = false;
    }
  }

  const errors = {
    blocked: t('admin.quote.blocked'), failed: t('admin.quote.failed'), conflict: t('admin.quote.conflict'),
    pending: t('admin.quote.pending'), unknown: t('admin.quote.unknown'),
  };
  const labels = {
    price_input: t('admin.quote.input'), price_output: t('admin.quote.output'),
    price_cache_read: t('admin.quote.read'), price_cache_write: t('admin.quote.write'),
  };
  const statuses = {
    ready: t('admin.quote.ready'), missing: t('admin.quote.missing'),
    partial: t('admin.quote.partial'), invalid: t('admin.quote.invalid'),
  };
  const close = () => {
    if (writing.current) return;
    if (dirty) setDiscard(true);
    else onClose();
  };
  return <AdminWorkbenchDialog open width="compact" titleId="text-price-title" title={t('admin.quote.title')}
    saving={state === 'saving'} onClose={close} onSubmit={() => void save()} closeLabel={t('common.close')}
    cancelLabel={t('common.cancel')} saveLabel={t('common.save')} savingLabel={t('common.saving')}
    message={state === 'saved' ? t('admin.quote.saved') : ''} error={state in errors ? errors[state as keyof typeof errors] : error}
    footerNotice={discard ? t('admin.quote.discard_prompt') : t('admin.quote.notice')}
    footerActions={<div className="flex shrink-0 gap-2">
      {discard ? <>
        <button type="button" className="btn btn-secondary" onClick={() => setDiscard(false)}>{t('common.cancel')}</button>
        <button type="button" className="btn btn-danger" onClick={onClose}>{t('admin.quote.discard')}</button>
      </> : state in errors ? <button type="button" className="btn btn-secondary" onClick={() => {
        setState('loading'); setReload(value => value + 1);
      }}>{dirty ? t('admin.quote.replace') : t('admin.quote.reload')}</button>
        : state === 'saved' ? <button type="button" className="btn btn-secondary" onClick={close}>{t('admin.model_test.close')}</button>
          : <button type="submit" className="btn btn-primary" disabled={locked || !dirty}>{state === 'saving' ? t('common.saving') : t('common.save')}</button>}
    </div>}>
    <div className="break-all font-semibold">{target.supplierName} · {target.modelId}</div>
    {state === 'loading' ? <p>{t('common.loading')}</p> : slot && draft ? <>
      <p>{statuses[slot.text_price_cny.status]} · {t('admin.quote.unit')}</p>
      <div className="grid grid-cols-2 gap-3">
        {rateKeys.map(key => <label key={key} className="grid gap-1 text-sm">{labels[key]}
          <input className="input w-full" inputMode="decimal" disabled={locked} value={draft[key]}
            onChange={event => { setError(''); setDraft({ ...draft, [key]: event.target.value }); }} />
        </label>)}
      </div>
      <p className="text-sm">{t('admin.quote.hint')}</p>
    </> : null}
  </AdminWorkbenchDialog>;
}
