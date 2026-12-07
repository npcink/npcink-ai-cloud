'use client';

import { Suspense, useEffect, useState, type FormEvent } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { AdminIcon } from '@/components/admin/AdminIcon';
import { BackofficeInfoHint } from '@/components/backoffice/BackofficeScaffold';
import { useLocale } from '@/contexts/LocaleContext';
import { LoadingFallback } from '@/components/ui/LoadingFallback';
import { createApiClient } from '@/lib/api-client';
import { ApiError } from '@/lib/errors';

const adminLoginSessionClient = createApiClient({ idempotencyPrefix: 'admin_login_session' });

function resolveAdminLoginRedirect(value: string | null): string {
  const redirect = String(value || '').trim();
  if (
    redirect === '/admin' ||
    redirect.startsWith('/admin/') ||
    redirect.startsWith('/admin?') ||
    redirect.startsWith('/admin#')
  ) {
    return redirect;
  }
  return '/admin';
}

function AdminLoginPageContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const { t } = useLocale();
  const [isCheckingSession, setIsCheckingSession] = useState(true);
  const [isKeyVisible, setIsKeyVisible] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [loginSucceeded, setLoginSucceeded] = useState(false);
  const [submissionError, setSubmissionError] = useState<{ code: string; traceId: string } | null>(null);
  const error = isSubmitting || loginSucceeded ? null : submissionError?.code || searchParams.get('error');
  const traceId = submissionError?.traceId || searchParams.get('trace_id');
  const redirectTo = resolveAdminLoginRedirect(searchParams.get('redirect'));
  const tokenHelp = t('admin.login_token_help', {}, 'The key is used only to establish the current admin session.');
  const keyVisibilityLabel = isKeyVisible
    ? t('admin.login_hide_key', {}, 'Hide key')
    : t('admin.login_show_key', {}, 'Show key');
  const errorMessage = (() => {
    switch (error) {
      case 'auth.admin_key_invalid':
        return t('admin.login_error_invalid');
      case 'auth.admin_key_required':
        return t('admin.login_error_required');
      case 'auth.admin_key_not_configured':
        return t('admin.login_error_not_configured');
      case 'auth.origin_not_allowed':
      case 'auth.browser_origin_not_allowed':
        return t('admin.login_error_origin');
      case 'auth.dev_entry_unreachable':
      case 'auth.admin_login_unreachable':
      case 'client.network_error':
        return t('admin.login_error_unreachable');
      case 'auth.admin_login_timeout':
      case 'client.request_timeout':
        return t('admin.login_error_timeout');
      case 'proxy.admin_login_invalid_response':
      case 'client.non_json_response':
        return t('admin.login_error_upstream');
      default:
        return error || '';
    }
  })();

  useEffect(() => {
    let cancelled = false;
    void adminLoginSessionClient
      .request('/admin/session')
      .then(() => {
        if (cancelled) {
          return;
        }
        router.replace(redirectTo);
        setLoginSucceeded(true);
        setIsCheckingSession(false);
      })
      .catch(() => {
        if (!cancelled) {
          setIsCheckingSession(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [redirectTo, router]);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isSubmitting) return;
    const fields = new FormData(event.currentTarget);
    setIsSubmitting(true);
    setSubmissionError(null);
    try {
      await adminLoginSessionClient.request('/admin/auth/login', {
        method: 'POST',
        body: { admin_key: String(fields.get('admin_key') || ''), redirect: redirectTo },
      });
      setLoginSucceeded(true);
      // A document navigation reads the newly issued HttpOnly session cookie.
      // Keep a visible link if the destination navigation cannot complete.
      window.location.assign(redirectTo);
    } catch (caught) {
      setSubmissionError({
        code: caught instanceof ApiError ? caught.errorCode : 'auth.admin_login_unreachable',
        traceId: caught instanceof ApiError ? caught.traceId || '' : '',
      });
    } finally {
      setIsSubmitting(false);
    }
  };

  if (isCheckingSession) {
    return <LoadingFallback />;
  }

  return (
    <div className="mx-auto flex min-h-[calc(100dvh-3.5rem)] w-full max-w-lg items-center px-4 py-8 sm:py-12">
      <section
        className="w-full rounded-2xl border border-slate-200/90 bg-white p-6 shadow-[0_20px_55px_rgba(37,69,125,0.10)] dark:border-slate-800 dark:bg-slate-950 dark:shadow-[0_20px_55px_rgba(2,6,23,0.38)] sm:p-8"
        aria-labelledby="admin-login-title"
        data-ui="admin-login-card"
      >
        <div className="mb-7">
          <div className="flex items-center gap-1">
            <h1 id="admin-login-title" className="font-semibold tracking-tight text-slate-950 dark:text-white text-[length:var(--admin-font-title)]">
              {t('admin.login_title', {}, 'Sign in to admin')}
            </h1>
            <span data-ui="admin-login-title-hint">
              <BackofficeInfoHint detail={tokenHelp} />
            </span>
          </div>
          <p className="mt-3 text-sm leading-6 text-slate-600 dark:text-slate-300">
            {t('admin.login_desc', {}, 'For platform administrators only.')}
          </p>
        </div>

        <div className="space-y-5">
          {error ? (
            <div id="admin-login-error" role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
              <p className="font-medium">{errorMessage}</p>
              {error || traceId ? (
                <details className="mt-2 text-xs text-red-600/85 dark:text-red-300/85">
                  <summary className="cursor-pointer font-medium">
                    {t('portal.support_information', {}, 'Support information')}
                  </summary>
                  {error ? <p className="mt-1 break-all font-mono">{t('admin.login_error_code')}: {error}</p> : null}
                  {traceId ? <p className="mt-1 break-all font-mono">Trace: {traceId}</p> : null}
                </details>
              ) : null}
            </div>
          ) : null}

          {loginSucceeded ? <p role="status" className="text-sm leading-6">
            {t('admin.login_success_opening')} <a className="font-semibold text-blue-700 underline dark:text-blue-300" href={redirectTo}>{t('admin.open_admin_with_key')}</a>
          </p> : <form action="/admin/auth/login" method="post" className="space-y-5" onSubmit={handleSubmit}>
            <input type="hidden" name="redirect" value={redirectTo} />

            <div>
              <label
                htmlFor="admin_key"
                className="mb-2 block text-sm font-medium text-slate-700 dark:text-slate-200"
              >
                {t('admin.admin_key')}
              </label>
              <div className="relative">
                <input
                  id="admin_key"
                  name="admin_key"
                  type={isKeyVisible ? 'text' : 'password'}
                  autoComplete="current-password"
                  autoFocus
                  required
                  aria-invalid={error ? true : undefined}
                  aria-describedby={error ? 'admin-login-token-help admin-login-error' : 'admin-login-token-help'}
                  className="input h-12 rounded-xl pr-12 font-mono"
                  placeholder={t('admin.admin_key_placeholder')}
                />
                <button
                  type="button"
                  data-ui="admin-login-key-visibility"
                  className="absolute inset-y-1.5 right-1.5 inline-flex w-9 items-center justify-center rounded-lg text-slate-500 transition hover:bg-slate-100 hover:text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-500/40 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white"
                  aria-pressed={isKeyVisible}
                  aria-label={keyVisibilityLabel}
                  title={keyVisibilityLabel}
                  onClick={() => setIsKeyVisible((current) => !current)}
                >
                  <AdminIcon name={isKeyVisible ? 'eyeOff' : 'eye'} size={16} />
                </button>
              </div>
              <span id="admin-login-token-help" className="sr-only">
                {tokenHelp}
              </span>
            </div>

            <button
              type="submit"
              disabled={isSubmitting}
              className="inline-flex min-h-12 w-full items-center justify-center rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white transition hover:bg-blue-700 active:scale-[0.98] focus:outline-none focus:ring-2 focus:ring-blue-500 focus:ring-offset-2 disabled:cursor-wait disabled:opacity-70 dark:bg-blue-500 dark:text-slate-950 dark:hover:bg-blue-400 dark:focus:ring-offset-slate-950"
            >
              {isSubmitting ? t('admin.login_submitting') : t('admin.open_admin_with_key')}
            </button>
          </form>}

          <p className="border-t border-slate-200 pt-5 text-center text-sm text-slate-500 dark:border-slate-800 dark:text-slate-400">
            {t('admin.login_portal_prompt')}{' '}
            <Link
              href="/portal"
              className="font-medium text-slate-700 underline-offset-4 hover:text-blue-700 hover:underline dark:text-slate-200 dark:hover:text-blue-300"
            >
              {t('admin.login_portal_link')}
            </Link>
          </p>
        </div>
      </section>
    </div>
  );
}

export default function AdminLoginPage() {
  return (
    <Suspense fallback={null}>
      <AdminLoginPageContent />
    </Suspense>
  );
}
