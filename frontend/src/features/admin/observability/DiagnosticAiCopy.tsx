'use client';

import { useState } from 'react';
import { useLocale } from '@/contexts/LocaleContext';

type QueryContext = Record<string, string | number | boolean | null | undefined>;

export function DiagnosticAiCopy({ query, exact = false }: { query: QueryContext; exact?: boolean }) {
  const { t } = useLocale();
  const [result, setResult] = useState<{ key: string; fallback: string } | null>(null);
  const key = JSON.stringify(query);
  const current = result?.key === key ? result : null;
  const copy = async () => {
    const prompt = t(exact ? 'admin.troubleshooting.compact_copy_prompt' : 'admin.troubleshooting.copy_anomaly_prompt');
    const text = `${prompt}\n${JSON.stringify({ cloud_origin: window.location.origin, ...query })}`;
    try {
      await navigator.clipboard.writeText(text);
      setResult({ key, fallback: '' });
    } catch {
      setResult({ key, fallback: text });
    }
  };
  return <div>
    <button type="button" className="whitespace-nowrap text-xs font-medium text-blue-700 hover:underline dark:text-blue-300" onClick={() => void copy()}>{t('admin.troubleshooting.compact_copy')}</button>
    {current?.fallback ? <label className="mt-1 block max-w-xs text-xs">
      {t('admin.troubleshooting.compact_copy_failed')}
      <textarea className="mt-1 w-full min-w-32 rounded border border-slate-300 p-2 dark:border-slate-700 dark:bg-slate-900" rows={3} value={current.fallback} readOnly onFocus={event => event.target.select()} />
    </label> : current ? <p role="status" className="mt-1 text-xs text-slate-500">{t('admin.troubleshooting.compact_copied')}</p> : null}
  </div>;
}
