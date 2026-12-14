'use client';

import { useState } from 'react';
import { useLocale } from '@/contexts/LocaleContext';

export function AuditEventHandoff({ eventId }: { eventId: number }) {
  const { t } = useLocale();
  const [copied, setCopied] = useState(false);
  const [manual, setManual] = useState('');

  async function copy() {
    const query = { cloud_origin: window.location.origin, event_id: eventId };
    const text = `${t('admin.audit_workspace.copy_for_ai_prompt')}\n${JSON.stringify(query)}`;
    try {
      await navigator.clipboard.writeText(text);
      setManual('');
      setCopied(true);
    } catch {
      setCopied(false);
      setManual(text);
    }
  }

  return (
    <div data-ui="admin-audit-ai-handoff" className="space-y-1">
      <button type="button" className="btn btn-secondary btn-sm" onClick={() => void copy()}>
        {t('admin.audit_workspace.copy_for_ai')}
      </button>
      {copied ? <p role="status" className="text-xs text-slate-500">{t('admin.audit_workspace.copy_for_ai_done')}</p> : null}
      {manual ? <label className="block text-xs">
        {t('admin.audit_workspace.copy_for_ai_manual')}
        <textarea readOnly value={manual} rows={4} className="input mt-1 w-full" onFocus={event => event.target.select()} />
      </label> : null}
    </div>
  );
}
