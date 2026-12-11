'use client';

import { useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import {
  BackofficePageHeader,
  BackofficePageStack,
  BackofficeSectionPanel,
} from '@/components/backoffice/BackofficeScaffold';
import { ConfirmModal, Modal } from '@/components/ui/Modal';
import { useLocale } from '@/contexts/LocaleContext';
import { formatDate } from '@/lib/utils';
import type { AdminCliToken } from '@/features/admin/cli-tokens/contracts';
import { useCliTokens } from '@/features/admin/cli-tokens/use-cli-tokens';

const STATUS_STYLES: Record<AdminCliToken['status'], string> = {
  active:
    'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300',
  revoked: 'bg-rose-50 text-rose-700 dark:bg-rose-950/40 dark:text-rose-300',
  expired: 'bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300',
};

const STATUS_LABEL_KEYS: Record<AdminCliToken['status'], string> = {
  active: 'admin.cli_tokens.status_active',
  revoked: 'admin.cli_tokens.status_revoked',
  expired: 'admin.cli_tokens.status_expired',
};

export default function AdminCliTokensPage() {
  const c = useCliTokens();
  const { t } = useLocale();
  const [composeOpen, setComposeOpen] = useState(false);
  const [label, setLabel] = useState('');
  const [confirmRevoke, setConfirmRevoke] = useState<AdminCliToken | null>(null);
  const [copied, setCopied] = useState(false);
  const [notice, setNotice] = useState('');

  const errorText = useMemo(() => {
    if (!c.errorCode) return '';
    if (c.errorCode === 'admin.cli_token_session_required') {
      return t('admin.cli_tokens.error_session');
    }
    if (c.errorCode === 'admin.cli_token_limit_reached') {
      return t('admin.cli_tokens.error_limit');
    }
    return t('admin.cli_tokens.error_generic');
  }, [c.errorCode, t]);

  const closeCompose = () => {
    setComposeOpen(false);
    setLabel('');
  };

  const submitIssue = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const nextLabel = label.trim();
    if (!nextLabel) return;
    const ok = await c.issue(nextLabel);
    if (ok) {
      setNotice('');
      closeCompose();
    }
  };

  const copyIssuedToken = async () => {
    if (!c.issued) return;
    try {
      await navigator.clipboard.writeText(c.issued.token);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };

  const revokeToken = async (token: AdminCliToken) => {
    const ok = await c.revoke(token.token_id);
    if (ok) setNotice(t('admin.cli_tokens.revoked'));
  };

  return (
    <BackofficePageStack data-ui="admin-cli-tokens-workspace">
      <BackofficePageHeader
        density="compact"
        title={t('admin.cli_tokens.title')}
        description={t('admin.cli_tokens.description')}
        secondaryAction={
          <button
            type="button"
            className="btn btn-primary gap-2"
            disabled={c.busy}
            onClick={() => setComposeOpen(true)}
          >
            <svg
              className="h-4 w-4"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M12 5v14" />
              <path d="M5 12h14" />
            </svg>
            {t('admin.cli_tokens.issue')}
          </button>
        }
      />

      {errorText ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200"
        >
          <span>{errorText}</span>
          <button type="button" className="btn btn-secondary" disabled={c.busy} onClick={() => void c.reload()}>
            {t('common.retry')}
          </button>
        </div>
      ) : null}

      {notice ? (
        <p role="status" className="text-sm text-emerald-700 dark:text-emerald-300">
          {notice}
        </p>
      ) : null}

      {c.issued ? (
        <BackofficeSectionPanel className="space-y-3 !rounded-lg" data-ui="admin-cli-token-plaintext">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-semibold">{t('admin.cli_tokens.plaintext_title')}</h2>
            <div className="flex items-center gap-2">
              <button type="button" className="btn btn-secondary" onClick={() => void copyIssuedToken()}>
                {copied ? t('admin.cli_tokens.copied') : t('common.copy')}
              </button>
              <button type="button" className="btn btn-secondary" onClick={c.clearIssued}>
                {t('common.close')}
              </button>
            </div>
          </div>
          <p className="text-sm text-amber-700 dark:text-amber-300">
            {t('admin.cli_tokens.plaintext_warning')}
          </p>
          <code
            className="block break-all rounded-md border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            data-ui="admin-cli-token-plaintext-value"
          >
            {c.issued.token}
          </code>
        </BackofficeSectionPanel>
      ) : null}

      <BackofficeSectionPanel className="min-w-0 overflow-hidden !rounded-lg !p-0 !shadow-none">
        <div className="border-b border-slate-200 px-4 py-3 dark:border-slate-800">
          <h2 className="font-semibold">{t('admin.cli_tokens.title')}</h2>
        </div>
        {c.loading ? (
          <p className="px-4 py-6 text-sm text-slate-500 dark:text-slate-400">{t('common.loading')}</p>
        ) : !c.tokens.length ? (
          <p className="px-4 py-6 text-sm text-slate-500 dark:text-slate-400">
            {t('admin.cli_tokens.empty')}
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[56rem] text-left text-sm">
              <thead>
                <tr className="border-b border-slate-200 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
                  <th className="px-4 py-2.5 font-medium">{t('admin.cli_tokens.column_token')}</th>
                  <th className="px-4 py-2.5 font-medium">{t('admin.cli_tokens.column_label')}</th>
                  <th className="px-4 py-2.5 font-medium">{t('admin.cli_tokens.column_status')}</th>
                  <th className="px-4 py-2.5 font-medium">{t('admin.cli_tokens.column_created_by')}</th>
                  <th className="px-4 py-2.5 font-medium">{t('admin.cli_tokens.column_created_at')}</th>
                  <th className="px-4 py-2.5 font-medium">{t('admin.cli_tokens.column_expires_at')}</th>
                  <th className="px-4 py-2.5 font-medium">{t('admin.cli_tokens.column_last_used')}</th>
                  <th className="px-4 py-2.5 font-medium">{t('common.actions')}</th>
                </tr>
              </thead>
              <tbody>
                {c.tokens.map((token) => (
                  <tr
                    key={token.token_id}
                    className="border-b border-slate-100 last:border-b-0 dark:border-slate-800"
                    data-ui="admin-cli-token-row"
                  >
                    <td className="px-4 py-3 font-mono text-xs">{token.token_id}</td>
                    <td className="px-4 py-3">{token.label || '—'}</td>
                    <td className="px-4 py-3">
                      <span
                        className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${STATUS_STYLES[token.status]}`}
                      >
                        {t(STATUS_LABEL_KEYS[token.status])}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-xs">{token.created_by}</td>
                    <td className="px-4 py-3 text-xs tabular-nums">
                      {token.created_at ? formatDate(token.created_at) : '—'}
                    </td>
                    <td className="px-4 py-3 text-xs tabular-nums">
                      {token.expires_at ? formatDate(token.expires_at) : '—'}
                    </td>
                    <td className="px-4 py-3 text-xs tabular-nums">
                      {token.last_used_at ? formatDate(token.last_used_at) : '—'}
                    </td>
                    <td className="px-4 py-3">
                      <button
                        type="button"
                        className="btn btn-secondary"
                        disabled={c.busy || token.status !== 'active'}
                        onClick={() => setConfirmRevoke(token)}
                      >
                        {t('admin.cli_tokens.revoke')}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </BackofficeSectionPanel>

      <Modal
        isOpen={composeOpen}
        onClose={closeCompose}
        title={t('admin.cli_tokens.issue_title')}
        description={t('admin.cli_tokens.issue_description')}
        closeLabel={t('common.close')}
        footer={
          <div className="flex w-full items-center justify-end gap-2">
            <button type="button" className="btn btn-secondary" onClick={closeCompose}>
              {t('common.cancel')}
            </button>
            <button
              type="submit"
              form="admin-cli-token-issue-form"
              className="btn btn-primary"
              disabled={c.busy || !label.trim()}
            >
              {c.busy ? t('common.loading') : t('admin.cli_tokens.issue')}
            </button>
          </div>
        }
      >
        <form id="admin-cli-token-issue-form" className="space-y-3" onSubmit={submitIssue}>
          <label className="block text-sm font-medium" htmlFor="admin-cli-token-label">
            {t('admin.cli_tokens.label')}
          </label>
          <input
            id="admin-cli-token-label"
            className="input w-full"
            maxLength={64}
            placeholder={t('admin.cli_tokens.label_placeholder')}
            value={label}
            onChange={(event) => setLabel(event.target.value)}
            autoComplete="off"
          />
          <p className="text-xs text-slate-500 dark:text-slate-400">
            {t('admin.cli_tokens.label_hint')}
          </p>
        </form>
      </Modal>

      <ConfirmModal
        isOpen={Boolean(confirmRevoke)}
        onClose={() => setConfirmRevoke(null)}
        title={t('admin.cli_tokens.revoke_title')}
        message={t('admin.cli_tokens.revoke_message', {
          id: confirmRevoke?.token_id || '',
        })}
        confirmLabel={t('admin.cli_tokens.revoke')}
        cancelLabel={t('common.cancel')}
        closeLabel={t('common.close')}
        variant="danger"
        onConfirm={() => {
          if (confirmRevoke) void revokeToken(confirmRevoke);
        }}
      />
    </BackofficePageStack>
  );
}
