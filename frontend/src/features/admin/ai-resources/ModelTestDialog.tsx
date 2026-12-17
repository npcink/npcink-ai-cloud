'use client';

import { useRef, useState } from 'react';
import dynamic from 'next/dynamic';
import { AdminWorkbenchDialog } from '@/components/admin/AdminWorkbenchDialog';
import { useLocale } from '@/contexts/LocaleContext';
import { ApiError, resolveUiErrorMessage } from '@/lib/errors';
import { aiResourcesClient } from './directory';
import { upstreamModelId } from './model-reference-identity';

const ModelTestOutput = dynamic(() => import('./ModelTestOutput').then(module => module.ModelTestOutput));

export type ModelTestTarget = {
  connectionId: string;
  supplierName: string;
  modelId: string;
  displayModelId: string;
  namespacePrefix?: string;
};

type TestResult = {
  test_id: string;
  provider_id: string;
  model_id: string;
  requested_model_id?: string;
  reported_model_id?: string | null;
  reasoning_tokens?: number;
  output_text: string;
  latency_ms: number;
  tokens_in: number;
  tokens_out: number;
  finish_reason: string;
};

export function ModelTestDialog({ target, onClose }: { target: ModelTestTarget; onClose: () => void }) {
  const { t } = useLocale();
  const text = (key: string) => t(`admin.model_test.${key}`);
  const [prompt, setPrompt] = useState(text('example_text'));
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<TestResult | null>(null);
  const [error, setError] = useState('');
  const [errorId, setErrorId] = useState('');
  const pending = useRef(false);
  const clearResult = () => { setResult(null); setError(''); setErrorId(''); };

  async function run() {
    if (pending.current || !prompt.trim()) return;
    pending.current = true;
    setBusy(true);
    clearResult();
    try {
      const response = await aiResourcesClient.request<TestResult>(
        `/api/admin/provider-connections/${encodeURIComponent(target.connectionId)}/model-tests`,
        { method: 'POST', timeoutMs: 75_000, body: {
          model_id: target.modelId, capability: 'text', prompt,
        } },
      );
      setResult(response.data);
    } catch (caught) {
      const code = caught instanceof ApiError ? caught.errorCode : '';
      const specific: Record<string, string> = {
        'model_test.model_not_enabled': 'not_enabled',
        'model_test.catalog_unconfirmed': 'catalog_unconfirmed',
        'model_test.native_pricing_unavailable': 'native_pricing_unavailable',
        'model_test.empty_output': 'empty_output',
      };
      setError(specific[code] ? text(specific[code]) : resolveUiErrorMessage(caught, text('failed'), t));
      if (caught instanceof ApiError) {
        const data = caught.details as { test_id?: string } | undefined;
        setErrorId(data?.test_id || '');
      }
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }

  const control = 'w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-950 dark:text-white';
  return <AdminWorkbenchDialog
    open title={text('title')} titleId="model-test-title" width="compact" density="compact"
    saving={busy} closeLabel={text('close')} cancelLabel={text('close')}
    saveLabel={text('run')} savingLabel={text('running')} footerNotice={text('notice')}
    error={error} onClose={onClose} onSubmit={() => void run()}
    footerActions={<div className="flex shrink-0 gap-2">
      <button type="button" className="btn btn-secondary" disabled={busy} onClick={onClose}>{text('close')}</button>
      <button type="submit" className="btn btn-primary" disabled={busy || !prompt.trim()}>{busy ? text('running') : text('run')}</button>
    </div>}
  >
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
      <strong>{target.supplierName}</strong><span className="break-all">{target.displayModelId}</span>
      <span className="text-xs text-slate-500">{text('saved_model')}</span>
    </div>
    <p className="text-sm text-slate-600 dark:text-slate-300">{text('requirements')}</p>
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <div className="grid gap-3">
        <label className="grid gap-1 text-sm">{text('input')}
          <textarea aria-label={text('input')} className={`${control} min-h-32 resize-y`} value={prompt} maxLength={4000} required disabled={busy} onChange={event => { setPrompt(event.target.value); clearResult(); }} />
        </label>
        <div className="flex flex-wrap gap-2">
          {['text', 'summary'].map(example => <button key={example} type="button" disabled={busy} className="text-xs text-blue-700 underline dark:text-blue-300" onClick={() => { setPrompt(text(`example_${example}`)); clearResult(); }}>{text(`sample_${example}`)}</button>)}
        </div>
      </div>
      <section className="grid gap-2 text-sm min-w-0" aria-live="polite" aria-busy={busy}>
        <h3 className="font-semibold">{text('output')}</h3>
        {result ? <>
          <span className="text-xs text-emerald-700 dark:text-emerald-300">{text(result.output_text ? 'succeeded' : 'completed')}</span>
          {result.output_text ? <ModelTestOutput>{result.output_text}</ModelTestOutput> : <p className="min-h-32 text-slate-500">{text('no_visible_output')}</p>}
          {result.finish_reason === 'length' ? <p className="text-xs text-amber-700 dark:text-amber-300">{text('truncated')}</p> : null}
          <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-xs text-slate-600 dark:text-slate-300">
            <dt>{text('requested_model')}</dt><dd className="break-all">{result.provider_id} · {upstreamModelId(result.requested_model_id ?? result.model_id, target.namespacePrefix ?? result.provider_id)}</dd>
            <dt>{text('reported_model')}</dt><dd className="break-all">{result.reported_model_id || text('not_reported')}</dd>
            <dt>{text('latency')}</dt><dd>{(result.latency_ms / 1000).toFixed(2)} s</dd>
            <dt>{text('tokens')}</dt><dd>{result.tokens_in} / {result.tokens_out}{result.reasoning_tokens ? ` · ${text('reasoning')} ${result.reasoning_tokens}` : ''}</dd>
            <dt>{text('test_id')}</dt><dd className="break-all">{result.test_id}</dd>
          </dl>
          <p className="text-xs text-slate-500">{text('scope')}</p>
        </> : <p className="min-h-32 border-l-2 border-slate-200 pl-3 text-slate-500 dark:border-slate-700">{text(busy ? 'waiting' : 'empty')}</p>}
        {errorId ? <p className="break-all text-xs text-slate-500">{text('test_id')}: {errorId}</p> : null}
      </section>
    </div>
  </AdminWorkbenchDialog>;
}
