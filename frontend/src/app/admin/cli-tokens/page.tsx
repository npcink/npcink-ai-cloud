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
import { CliAgentSetup } from '@/features/admin/cli-tokens/CliAgentSetup';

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

function TokenTable({ tokens, onRevoke, disabled }: {
  tokens: AdminCliToken[];
  onRevoke?: (token: AdminCliToken) => void;
  disabled?: boolean;
}) {
  const { t } = useLocale();
  const date = (value: string | null) => value ? formatDate(value) : '—';

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm" aria-label={t(onRevoke ? 'admin.cli_tokens.active' : 'admin.cli_tokens.history', { count: String(tokens.length) })}>
        <thead>
          <tr className="border-b border-slate-200 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
            <th scope="col" className="px-4 py-2.5 font-medium">{t('admin.cli_tokens.column_label')}</th>
            {!onRevoke ? <th scope="col" className="px-4 py-2.5 font-medium">{t('admin.cli_tokens.column_status')}</th> : null}
            <th scope="col" className="px-4 py-2.5 font-medium">{t('admin.cli_tokens.column_expires_at')}</th>
            <th scope="col" className="px-4 py-2.5 font-medium">{t('admin.cli_tokens.column_last_used')}</th>
            {onRevoke ? <th scope="col" className="px-4 py-2.5 font-medium">{t('common.actions')}</th> : null}
          </tr>
        </thead>
        <tbody>
          {tokens.map((token) => (
            <tr key={token.token_id} className="border-b border-slate-100 last:border-b-0 dark:border-slate-800" data-ui="admin-cli-token-row">
              <td className="px-4 py-2.5">
                <span className="break-all font-medium">{token.label || t('admin.cli_tokens.unnamed')}</span>
                <span className="ml-2 inline-block text-xs text-slate-600 dark:text-slate-400">
                  {t(token.resource_read ? 'admin.cli_tokens.with_resources' : 'admin.cli_tokens.diagnostics_only')}
                </span>
                <details className="mt-0.5 text-xs text-slate-600 dark:text-slate-400">
                  <summary className="w-fit cursor-pointer">{t('admin.cli_tokens.token_details')}</summary>
                  <dl className="mt-1 space-y-0.5">
                    <div><dt className="inline">{t('admin.cli_tokens.column_token')}: </dt><dd className="inline break-all font-mono">{token.token_id}</dd></div>
                    <div><dt className="inline">{t('admin.cli_tokens.column_created_by')}: </dt><dd className="inline break-all">{token.created_by || '—'}</dd></div>
                    <div><dt className="inline">{t('admin.cli_tokens.column_created_at')}: </dt><dd className="inline">{date(token.created_at)}</dd></div>
                  </dl>
                </details>
              </td>
              {!onRevoke ? (
                <td className="px-4 py-2.5">
                  <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${STATUS_STYLES[token.status]}`}>
                    {t(STATUS_LABEL_KEYS[token.status])}
                  </span>
                </td>
              ) : null}
              <td className="whitespace-nowrap px-4 py-2.5 text-xs tabular-nums">{date(token.expires_at)}</td>
              <td className="whitespace-nowrap px-4 py-2.5 text-xs tabular-nums">{token.last_used_at ? date(token.last_used_at) : t('admin.cli_tokens.never_used')}</td>
              {onRevoke ? (
                <td className="px-4 py-2.5">
                  <button type="button" className="btn btn-secondary whitespace-nowrap" disabled={disabled} onClick={() => onRevoke(token)}>
                    {t('admin.cli_tokens.revoke')}
                  </button>
                </td>
              ) : null}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function AdminCliTokensPage() {
  const c = useCliTokens();
  const { t } = useLocale();
  const [composeOpen, setComposeOpen] = useState(false);
  const [resourceRead, setResourceRead] = useState(false);
  const [label, setLabel] = useState('');
  const [confirmRevoke, setConfirmRevoke] = useState<AdminCliToken | null>(null);
  const [copyFeedback, setCopyFeedback] = useState<{ tokenId: string; state: 'copied' | 'failed' } | null>(null);
  const [notice, setNotice] = useState('');
  const copyState = copyFeedback?.tokenId === c.issued?.token_id ? copyFeedback?.state : undefined;
  const activeTokens = c.tokens.filter((token) => token.status === 'active');
  const inactiveTokens = c.tokens.filter((token) => token.status !== 'active');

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
    setResourceRead(false);
  };

  const submitIssue = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const nextLabel = label.trim();
    if (!nextLabel || c.busy) return;
    const ok = await c.issue(nextLabel, resourceRead);
    if (ok) {
      setCopyFeedback(null);
      setNotice('');
      closeCompose();
    }
  };

  const copyIssuedToken = async () => {
    if (!c.issued) return;
    try {
      await navigator.clipboard.writeText(c.issued.token);
      setCopyFeedback({ tokenId: c.issued.token_id, state: 'copied' });
    } catch {
      setCopyFeedback({ tokenId: c.issued.token_id, state: 'failed' });
    }
  };

  const revokeToken = async (token: AdminCliToken) => {
    setNotice('');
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
            className="btn btn-secondary gap-2"
            disabled={c.loading || c.listError || c.busy || Boolean(c.issued)}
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

      <CliAgentSetup />

      {errorText ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200"
        >
          <span>{errorText}</span>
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
                {copyState === 'copied' ? t('admin.cli_tokens.copied') : t('common.copy')}
              </button>
              <button type="button" className="btn btn-secondary" onClick={c.clearIssued}>
                {t('common.close')}
              </button>
            </div>
          </div>
          <p className="text-sm">
            {t(c.issued.resource_read ? 'admin.cli_tokens.with_resources' : 'admin.cli_tokens.diagnostics_only')}
          </p>
          <p className="text-sm text-amber-700 dark:text-amber-300">
            {t('admin.cli_tokens.plaintext_warning')}
          </p>
          {copyState === 'failed' ? <p role="alert" className="text-sm">{t('admin.cli_tokens.copy_failed')}</p> : null}
          <code
            className="block break-all rounded-md border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            data-ui="admin-cli-token-plaintext-value"
          >
            {c.issued.token}
          </code>
        </BackofficeSectionPanel>
      ) : null}

      <BackofficeSectionPanel className="min-w-0 overflow-hidden !rounded-lg !p-0 !shadow-none" data-ui="admin-cli-active-tokens">
        {c.loading ? (
          <p role="status" className="px-4 py-4 text-sm text-slate-500 dark:text-slate-400">{t('common.loading')}</p>
        ) : c.listError ? (
          <div role="alert" className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-sm">
            <span>{t('admin.cli_tokens.read_failed')}</span>
            <button type="button" className="btn btn-secondary" disabled={c.busy} onClick={() => void c.reload()}>
              {t('common.retry')}
            </button>
          </div>
        ) : (
          <>
            <h2 className="border-b border-slate-200 px-4 py-2.5 text-sm font-semibold dark:border-slate-800">
              {t('admin.cli_tokens.active', { count: String(activeTokens.length) })}
            </h2>
            {activeTokens.length ? (
              <TokenTable tokens={activeTokens} onRevoke={setConfirmRevoke} disabled={c.busy} />
            ) : (
              <p className="px-4 py-4 text-sm text-slate-500 dark:text-slate-400">{t('admin.cli_tokens.empty')}</p>
            )}
          </>
        )}
      </BackofficeSectionPanel>

      {!c.loading && !c.listError && inactiveTokens.length ? (
        <details data-ui="admin-cli-token-history" className="min-w-0 rounded-lg border border-slate-200 dark:border-slate-800">
          <summary className="cursor-pointer px-4 py-2.5 text-sm font-medium">
            {t('admin.cli_tokens.history', { count: String(inactiveTokens.length) })}
          </summary>
          <TokenTable tokens={inactiveTokens} />
        </details>
      ) : null}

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
          <div className="space-y-1">
            <label className="flex items-center gap-2 text-sm font-medium">
              <input
                type="checkbox"
                checked={resourceRead}
                disabled={c.busy}
                onChange={(event) => setResourceRead(event.target.checked)}
                aria-describedby="admin-cli-resource-hint"
              />
              {t('admin.cli_tokens.resource_read')}
            </label>
            <p id="admin-cli-resource-hint" className="text-xs text-slate-600 dark:text-slate-400">
              {t('admin.cli_tokens.resource_hint')}
            </p>
          </div>
        </form>
      </Modal>

      <ConfirmModal
        isOpen={Boolean(confirmRevoke)}
        onClose={() => setConfirmRevoke(null)}
        title={t('admin.cli_tokens.revoke_title')}
        message={t('admin.cli_tokens.revoke_message')}
        confirmLabel={t('admin.cli_tokens.revoke')}
        cancelLabel={t('common.cancel')}
        closeLabel={t('common.close')}
        variant="danger"
        onConfirm={() => {
          if (confirmRevoke) void revokeToken(confirmRevoke);
        }}
      >
        <div className="space-y-1">
          <p className="break-all text-sm font-medium">{confirmRevoke?.label || t('admin.cli_tokens.unnamed')}</p>
          <code className="break-all text-xs">{confirmRevoke?.token_id}</code>
        </div>
      </ConfirmModal>
    </BackofficePageStack>
  );
}
