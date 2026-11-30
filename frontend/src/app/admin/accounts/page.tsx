'use client';

import React, { FormEvent, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { customerLabel } from '@/features/admin/accounts/customer-label';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { AdminDataTableFrame } from '@/components/admin/AdminDataTableFrame';
import { AdminWorkbenchDialog } from '@/components/admin/AdminWorkbenchDialog';
import { BackofficeFilterPill } from '@/components/backoffice/BackofficeFilterPill';
import { BackofficeIdentifier } from '@/components/backoffice/BackofficeIdentifier';
import { BackofficeStatusBadge } from '@/components/backoffice/BackofficeStatusBadge';
import {
  BackofficeEmptyState,
  BackofficePageHeader,
  BackofficePageStack,
  BackofficeSectionPanel,
} from '@/components/backoffice/BackofficeScaffold';
import { LoadingFallback } from '@/components/ui/LoadingFallback';
import { ListPagination } from '@/components/ui/ListPagination';
import { useToast } from '@/components/ui/Toast';
import { useLocale } from '@/contexts/LocaleContext';
import {
  CreateAccountForm,
  useCreateAccountForm,
} from '@/features/admin/accounts/CreateAccountForm';
import { useAccountCreation } from '@/features/admin/accounts/account-create-confirmation';
import {
  resolveCustomerPackageDisplay,
  type CoverageState,
  type PackageKind,
} from '@/lib/customer-package-display';
import { createApiClient } from '@/lib/api-client';
import { resolveUiErrorMessage } from '@/lib/errors';
import { validateAccountDirectory } from '@/features/admin/accounts/account-projection';
import {
  ADMIN_QUEUE_PATHNAMES,
  buildAdminAccountDetailPathname,
  buildAdminDetailHref,
  buildAdminQueueReturnTo,
} from '@/lib/admin-return-context';
import { formatDate, formatNumber as formatInteger } from '@/lib/utils';
import { AdminRefreshButton } from '@/components/admin/AdminIcon';

type IdentityRelationshipState = 'healthy' | 'missing' | 'conflict' | 'access_disabled';
type AccountSort = 'display_name' | 'created_at';

interface PrimaryIdentity {
  principal_id: string;
  email: string;
  status: string;
  last_login_at?: string;
  membership_status: string;
}

interface Account {
  account_id: string;
  display_name: string;
  operator_note: string;
  status: string;
  created_at?: string;
  site_count: number;
  display_package_label: string;
  primary_identity: PrimaryIdentity | null;
  identity_relationship_state: IdentityRelationshipState;
}

interface AccountsApiItem {
  account?: {
    account_id?: string;
    name?: string;
    status?: string;
    created_at?: string;
    metadata?: Record<string, unknown>;
  };
  site_count?: number;
  top_plan_id?: string;
  display_package_label?: string;
  package_alias?: string;
  plan_kind?: string;
  package_kind?: PackageKind;
  coverage_state?: CoverageState;
  primary_identity?: Partial<PrimaryIdentity> | null;
  identity_relationship_state?: IdentityRelationshipState;
}

interface AccountsListPayload {
  items?: AccountsApiItem[];
  total?: number;
  hidden_internal_total?: number;
}

const MALFORMED_ACCOUNT_TEXT_RE = /Fatal error|Stack trace|Command line code|Uncaught ValueError|Path must not be empty/i;
const ACCOUNTS_RETURN_CONTEXT_POLICY = {
  allowedPathnames: [ADMIN_QUEUE_PATHNAMES.accounts],
  fallback: ADMIN_QUEUE_PATHNAMES.accounts,
} as const;
const INTERNAL_TEST_ACCOUNT_RE = /(^|[_-])(smoke)([_-]|$)|codex_image_smoke|site_knowledge_smoke/i;
const ACCOUNT_SORTS = new Set<AccountSort>(['display_name', 'created_at']);
const PAGE_SIZE = 10;
const accountsClient = createApiClient({ idempotencyPrefix: 'admin_accounts' });

function isMalformedAccountText(value?: string): boolean {
  return MALFORMED_ACCOUNT_TEXT_RE.test(String(value || ''));
}

function normalizeAccount(
  item: AccountsApiItem,
  t: (key: string, params?: Record<string, string>, fallback?: string) => string
): Account | null {
  const account = item.account;
  if (!account?.account_id) return null;
  const metadata = account.metadata || {};
  const packageDisplay = resolveCustomerPackageDisplay(t, {
    planId: item.top_plan_id,
    packageAlias: item.package_alias,
    planKind: item.plan_kind,
    packageKind: item.package_kind,
    coverageState: item.coverage_state,
  });
  const primaryIdentity = item.primary_identity?.principal_id
    ? {
        principal_id: String(item.primary_identity.principal_id),
        email: String(item.primary_identity.email || ''),
        status: String(item.primary_identity.status || ''),
        last_login_at: item.primary_identity.last_login_at,
        membership_status: String(item.primary_identity.membership_status || ''),
      }
    : null;

  return {
    account_id: account.account_id,
    display_name: customerLabel(account, t('admin.accounts.unnamed_customer', {}, 'Unnamed customer')),
    operator_note: String(metadata.operator_note || '').trim(),
    status: String(account.status || 'inactive'),
    created_at: account.created_at,
    site_count: Number(item.site_count || 0),
    display_package_label:
      String(item.display_package_label || '') || packageDisplay.display_package_label,
    primary_identity: primaryIdentity,
    identity_relationship_state: item.identity_relationship_state || 'missing',
  };
}

function isInternalAccount(account: Account): boolean {
  const searchable = [account.account_id, account.display_name].join(' ');
  return isMalformedAccountText(searchable) || INTERNAL_TEST_ACCOUNT_RE.test(searchable);
}

function normalizeSort(value: string | null): AccountSort {
  return value && ACCOUNT_SORTS.has(value as AccountSort)
    ? (value as AccountSort)
    : 'display_name';
}

function normalizeOffset(value: string | null): number {
  const parsed = Number(value || 0);
  return Number.isInteger(parsed) && parsed >= 0 ? parsed : 0;
}

function AccountsContent() {
  const { t } = useLocale();
  const toast = useToast();
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const searchParamsKey = searchParams.toString();
  const appliedQuery = searchParams.get('q') || '';
  const appliedStatus = searchParams.get('status') || '';
  const showInternalAccounts = searchParams.get('internal') === '1';
  const sort = normalizeSort(searchParams.get('sort'));
  const offset = normalizeOffset(searchParams.get('offset'));
  const queueReturnTo = useMemo(() => buildAdminQueueReturnTo({
    pathname,
    searchParams: searchParamsKey,
    policy: ACCOUNTS_RETURN_CONTEXT_POLICY,
  }), [pathname, searchParamsKey]);
  const accountDetailHref = useCallback((accountId: string) => {
    try {
      return buildAdminDetailHref({
        detailPathname: buildAdminAccountDetailPathname(accountId),
        returnTo: queueReturnTo,
        policy: ACCOUNTS_RETURN_CONTEXT_POLICY,
      });
    } catch {
      return ADMIN_QUEUE_PATHNAMES.accounts;
    }
  }, [queueReturnTo]);

  const [accounts, setAccounts] = useState<Account[]>([]);
  const [total, setTotal] = useState(0);
  const [hiddenInternalTotal, setHiddenInternalTotal] = useState(0);
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [isCreateOpen, setIsCreateOpen] = useState(false);
  const [loadedAt, setLoadedAt] = useState<Date | null>(null);
  const [loadedRequestKey, setLoadedRequestKey] = useState('');
  const [hasLoaded, setHasLoaded] = useState(false);
  const [draftQuery, setDraftQuery] = useState(appliedQuery);
  const mountedRef = useRef(false);
  const hasLoadedRef = useRef(false);
  const activeRequestKeyRef = useRef('');
  const requestSequenceRef = useRef(0);
  const createAccountForm = useCreateAccountForm();

  const requestKey = useMemo(() => {
    const params = new URLSearchParams();
    if (appliedQuery.trim()) params.set('q', appliedQuery.trim());
    if (appliedStatus) params.set('status', appliedStatus);
    if (!showInternalAccounts) params.set('exclude_internal', 'true');
    params.set('sort', sort);
    params.set('limit', String(PAGE_SIZE));
    if (offset > 0) params.set('offset', String(offset));
    return params.toString();
  }, [appliedQuery, appliedStatus, offset, showInternalAccounts, sort]);

  const updateDirectoryUrl = useCallback(
    (patch: Record<string, string | null>) => {
      const nextParams = new URLSearchParams(searchParamsKey);
      Object.entries(patch).forEach(([key, value]) => {
        const isDefault =
          (key === 'sort' && value === 'display_name') ||
          (key === 'offset' && value === '0');
        if (!value || isDefault) nextParams.delete(key);
        else nextParams.set(key, value);
      });
      const nextQuery = nextParams.toString();
      router.replace(nextQuery ? `${pathname}?${nextQuery}` : pathname, { scroll: false });
    },
    [pathname, router, searchParamsKey]
  );

  const loadAccounts = useCallback(
    async (force = false) => {
      if (!force && activeRequestKeyRef.current === requestKey) return;
      const sequence = requestSequenceRef.current + 1;
      requestSequenceRef.current = sequence;
      activeRequestKeyRef.current = requestKey;
      setLoadError('');
      if (force || hasLoadedRef.current) setIsRefreshing(true);
      else setIsLoading(true);

      try {
        const payload = (
          await accountsClient.request<AccountsListPayload>(`/api/admin/accounts?${requestKey}`)
        ).data;
        validateAccountDirectory(payload);
        const normalized = payload.items!
          .map((item) => normalizeAccount(item, t))
          .filter((item): item is Account => Boolean(item));
        if (mountedRef.current && requestSequenceRef.current === sequence) {
          setAccounts(normalized);
          setTotal(Number(payload.total ?? normalized.length));
          setHiddenInternalTotal(Number(payload.hidden_internal_total || 0));
          setLoadedAt(new Date());
          setLoadedRequestKey(requestKey);
          hasLoadedRef.current = true;
          setHasLoaded(true);
        }
      } catch (err) {
        if (mountedRef.current && requestSequenceRef.current === sequence) {
          setLoadError(resolveUiErrorMessage(err, t('error.failed_load')));
        }
      } finally {
        if (requestSequenceRef.current === sequence) {
          activeRequestKeyRef.current = '';
          if (mountedRef.current) {
            setIsLoading(false);
            setIsRefreshing(false);
          }
        }
      }
    },
    [requestKey, t]
  );

  useEffect(() => {
    mountedRef.current = true;
    void loadAccounts();
    return () => {
      mountedRef.current = false;
    };
  }, [loadAccounts]);

  useEffect(() => {
    setDraftQuery(appliedQuery);
  }, [appliedQuery]);

  // Quiet density: debounce search into the URL; Enter still applies immediately.
  useEffect(() => {
    const nextQuery = draftQuery.trim();
    const currentQuery = appliedQuery.trim();
    if (nextQuery === currentQuery) return;
    const timer = window.setTimeout(() => {
      updateDirectoryUrl({ q: nextQuery || null, offset: null });
    }, 250);
    return () => window.clearTimeout(timer);
  }, [appliedQuery, draftQuery, updateDirectoryUrl]);

  const visibleAccounts = useMemo(
    () => (showInternalAccounts ? accounts : accounts.filter((account) => !isInternalAccount(account))),
    [accounts, showInternalAccounts]
  );
  const isShowingRetainedResults = Boolean(
    loadError && loadedRequestKey && loadedRequestKey !== requestKey
  );

  // Rows and total belong to the last successful request, including while a
  // different URL page is pending or its request has failed.
  const loadedOffset = normalizeOffset(new URLSearchParams(loadedRequestKey).get('offset'));
  const loadedQuery = new URLSearchParams(loadedRequestKey);
  const requestedQuery = new URLSearchParams(requestKey);
  loadedQuery.delete('offset');
  requestedQuery.delete('offset');
  const isRetainingDifferentQuery = hasLoaded && loadedQuery.toString() !== requestedQuery.toString();
  const isOutOfRangePage = hasLoaded && total > 0 && loadedOffset >= total && !visibleAccounts.length;
  const changePage = (nextOffset: number) => {
    if (isRetainingDifferentQuery) return;
    if (nextOffset === offset) void loadAccounts(true);
    else updateDirectoryUrl({ offset: String(nextOffset) });
  };

  const applySearch = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    updateDirectoryUrl({ q: draftQuery.trim() || null, offset: null });
  };

  const clearFilters = () => {
    setDraftQuery('');
    updateDirectoryUrl({
      q: null,
      status: null,
      internal: null,
      sort: null,
      offset: null,
    });
  };

  const creation = useAccountCreation({
    failureMessage: t('admin.accounts.create_rejected'),
    emailConflictMessage: t('admin.accounts.email_already_owned'),
    identityUnavailableMessage: t('admin.accounts.identity_unavailable'),
    readFailureMessage: t('admin.customer_confirmation.read_failed'),
    onCreated: (createdAccountId, values) => {
      toast.success(values.bind_default_free
        ? t('admin.accounts.onboarding_created_notice') : t('admin.accounts.account_created_notice'),
        t('admin.accounts.account_created_title'));
      setIsCreateOpen(false);
      router.push(accountDetailHref(createdAccountId));
    },
  });
  const isCreating = creation.busy;
  const closeCreateDialog = () => {
    if (isCreating) return;
    setIsCreateOpen(false);
    if (!creation.intent) { creation.reset(); createAccountForm.reset(); }
  };
  const handleCreateAccount = async (fields: FormData) => {
    if (!hasLoaded || loadError) return;
    const validation = createAccountForm.validate(fields);
    if (validation.success) await creation.submit(validation.data);
  };
  const creationRecovery = creation.intent ? (
    <div role="status" data-ui="customer-creation-unconfirmed" className="space-y-2 text-sm text-amber-800 dark:text-amber-200">
      <p>{t('admin.customer_confirmation.create_unconfirmed')}</p>
      <p className="break-words">{creation.intent.values.name} · {creation.intent.values.primary_email}</p>
      <p className="break-all">{t('admin.customer_confirmation.operation')}: {creation.intent.operation_id}</p>
      <button type="button" className="btn btn-secondary" disabled={isCreating} onClick={() => void creation.confirm()}>
        {t('admin.customer_confirmation.read_result')}
      </button>
    </div>
  ) : null;

  if (isLoading && !hasLoaded) return <LoadingFallback />;

  const hasFilters =
    Boolean(appliedQuery || appliedStatus || showInternalAccounts) || sort !== 'display_name';

  const directoryPagination = visibleAccounts.length && (total > PAGE_SIZE || loadedOffset > 0) ? (
    <ListPagination
      offset={loadedOffset}
      limit={PAGE_SIZE}
      total={total}
      isLoading={isRefreshing || isRetainingDifferentQuery}
      onOffsetChange={changePage}
      divider={false}
    />
  ) : hasLoaded ? (
    <p data-ui="customer-directory-range" className="px-5 py-4 text-xs text-slate-500 dark:text-slate-400">
      {t('common.pagination_summary', {
        start: visibleAccounts.length ? String(loadedOffset + 1) : '0',
        end: visibleAccounts.length ? String(Math.min(loadedOffset + visibleAccounts.length, total)) : '0',
        total: String(total),
      })}
    </p>
  ) : null;

  return (
    <BackofficePageStack className="space-y-5">
      <BackofficePageHeader
        density="compact"
        title={`${t('admin.accounts.list_title', {}, 'Customers')}${hasLoaded ? ` · ${formatInteger(total)}` : ''}`}
        description={t(
          'admin.accounts.directory_boundary',
          {},
          'This page is the customer directory. Open Service status for cross-customer problems, then resolve customer-specific work in the customer record.'
        )}
        primaryAction={(
          <button
            type="button"
            className="btn btn-primary"
            disabled={!hasLoaded || Boolean(loadError)}
            onClick={() => {
              creation.reset();
              createAccountForm.reset();
              setIsCreateOpen(true);
            }}
          >
            {t('admin.accounts.add_customer_action', {}, 'Add customer')}
          </button>
        )}
        secondaryAction={(
          <AdminRefreshButton
            label={t('common.refresh', {}, 'Refresh')}
            loadingLabel={t('common.loading', {}, 'Loading...')}
            loading={isRefreshing}
            disabled={isRefreshing}
            onClick={() => void loadAccounts(true)}
          />
        )}
      />

      <AdminWorkbenchDialog
        open={isCreateOpen}
        title={t('admin.accounts.create_title', {}, 'Add customer')}
        titleId="create-customer-dialog-title"
        saving={isCreating}
        closeLabel={t('common.close', {}, 'Close')}
        cancelLabel={t('common.cancel', {}, 'Cancel')}
        saveLabel={t('admin.accounts.create_customer_account', {}, 'Create customer')}
        savingLabel={t('common.saving', {}, 'Saving...')}
        footerNotice={t(
          'admin.accounts.create_desc',
          {},
          'Create one customer account, its owner login identity, and optional Free package in one audited service-plane action.'
        )}
        width="compact"
        onClose={closeCreateDialog}
        onSubmit={(fields) => void handleCreateAccount(fields)}
        footerActions={creation.locked || !hasLoaded || Boolean(loadError) ? <button type="button" className="btn btn-secondary" disabled={isCreating} onClick={closeCreateDialog}>{t('common.close')}</button> : undefined}
      >
        <p className="text-sm text-slate-600 dark:text-slate-300 md:col-span-2">
          {t(
            'admin.accounts.account_id_auto_desc',
            {},
            'Account ID is generated automatically after creation.'
          )}
        </p>
        {creationRecovery}
        {creation.storageBlocked ? <p role="alert" className="text-sm text-rose-700 dark:text-rose-300">{t('admin.customer_confirmation.storage_blocked')}</p> : null}
        <CreateAccountForm
          actionError={creation.error}
          values={creation.values}
          setField={creation.setField}
          locked={creation.locked || !hasLoaded || Boolean(loadError)}
          errors={createAccountForm.errors}
        />
      </AdminWorkbenchDialog>

      {!isCreateOpen ? creationRecovery : null}
      {!isCreateOpen && creation.storageBlocked ? <p role="alert" className="text-sm text-rose-700 dark:text-rose-300">{t('admin.customer_confirmation.storage_blocked')}</p> : null}
      {!isCreateOpen && creation.error && creation.intent ? <p role="alert">{creation.error}</p> : null}
      {creation.confirmedId ? <a className="btn btn-secondary" href={accountDetailHref(creation.confirmedId)}>{t('admin.customer_confirmation.open_created')}</a> : null}
      {loadError ? (
        <div
          role="alert"
          className="border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/25 dark:text-rose-200"
        >
          <p>{loadError}</p>
          {isShowingRetainedResults ? (
            <p className="mt-1 text-xs">
              {t(
                'admin.accounts.retained_results_notice',
                {},
                'Showing the last successfully loaded page; the requested directory filters were not applied.'
              )}
            </p>
          ) : null}
        </div>
      ) : null}

      <BackofficeSectionPanel className="overflow-hidden p-0">
        <div
          data-ui="customer-directory-toolbar"
          className="flex flex-col gap-3 px-4 py-4"
        >
          <form
            data-ui="customer-directory-search"
            className="flex flex-wrap items-center gap-3"
            onSubmit={applySearch}
          >
            <label className="min-w-0 basis-full xl:basis-64 xl:flex-1">
              <span className="sr-only">{t('common.search', {}, 'Search')}</span>
              <input
                type="search"
                className="input w-full"
                value={draftQuery}
                placeholder={t(
                  'admin.accounts.search_placeholder',
                  {},
                  'Customer name, email, account ID, or note'
                )}
                onChange={(event) => setDraftQuery(event.target.value)}
              />
            </label>
            <button type="submit" className="sr-only">
              {t('common.search', {}, 'Search')}
            </button>
            <div role="group" aria-label={t('common.status', {}, 'Status')} className="flex flex-wrap items-center gap-2">
              <span className="sr-only">{t('common.status', {}, 'Status')}</span>
              {[
                { value: '', label: t('admin.accounts.all_statuses', {}, 'All account states') },
                { value: 'active', label: t('status.active', {}, 'Active') },
                { value: 'inactive', label: t('status.inactive', {}, 'Inactive') },
                { value: 'suspended', label: t('status.suspended', {}, 'Suspended') },
              ].map(({ value, label }) => (
                <BackofficeFilterPill
                  key={value}
                  active={appliedStatus === value}
                  aria-pressed={appliedStatus === value}
                  onClick={() => updateDirectoryUrl({ status: value || null, offset: null })}
                >
                  {label}
                </BackofficeFilterPill>
              ))}
            </div>
            <label className="w-full shrink-0 sm:w-48">
              <span className="sr-only">{t('admin.accounts.sort_label', {}, 'Sort')}</span>
              <select
                className="input w-full"
                value={sort}
                onChange={(event) =>
                  updateDirectoryUrl({
                    sort: normalizeSort(event.target.value),
                    offset: null,
                  })
                }
              >
                <option value="display_name">
                  {t('admin.accounts.sort_name', {}, 'Sort: customer name')}
                </option>
                <option value="created_at">
                  {t('admin.accounts.sort_created', {}, 'Sort: recently created')}
                </option>
              </select>
            </label>
            {hasFilters || draftQuery ? (
              <div className="flex items-center justify-end whitespace-nowrap">
                <button
                  type="button"
                  className="text-xs font-medium text-slate-500 underline-offset-2 transition hover:text-slate-800 hover:underline dark:text-slate-400 dark:hover:text-slate-200"
                  onClick={clearFilters}
                >
                  {t('common.clear_filters', {}, 'Clear filters')}
                </button>
              </div>
            ) : null}
          </form>
        </div>

        {hiddenInternalTotal > 0 ? (
          <div className="flex items-center justify-between gap-3 border-b border-slate-200/80 bg-slate-50 px-4 py-2 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-950/40 dark:text-slate-300">
            <span>
              {t(
                'admin.accounts.hidden_internal_records_note',
                { count: formatInteger(hiddenInternalTotal) },
                `${formatInteger(hiddenInternalTotal)} test or malformed records are hidden.`
              )}
            </span>
            <button
              type="button"
              className="font-semibold text-blue-700 hover:underline dark:text-blue-300"
              onClick={() =>
                updateDirectoryUrl({
                  internal: showInternalAccounts ? null : '1',
                  offset: null,
                })
              }
            >
              {showInternalAccounts
                ? t('admin.accounts.hide_internal_records', {}, 'Hide test records')
                : t('admin.accounts.show_internal_records', { count: formatInteger(hiddenInternalTotal) }, 'Show test records')}
            </button>
          </div>
        ) : null}

        {visibleAccounts.length ? (
          <AdminDataTableFrame
            dataUi="customer-directory-table"
            density="compact"
            framed={false}
            headerVisibility="sr-only"
            title={t('admin.accounts.list_title', {}, 'Customers')}
            resultLabel={t(
              'admin.accounts.result_count',
              {
                visible: formatInteger(visibleAccounts.length),
                total: formatInteger(total),
              },
              `${formatInteger(visibleAccounts.length)} on this page · ${formatInteger(total)} total`
            )}
            bodyClassName="overflow-x-auto"
            footer={directoryPagination}
          >
            <table
              className="w-full min-w-[44rem] table-fixed border-collapse text-left text-sm"
              aria-label={t('admin.accounts.table_region_label', {}, 'Customer directory')}
            >
              <thead className="bg-slate-50/80 text-xs font-semibold text-slate-500 dark:bg-slate-950/40 dark:text-slate-400">
                <tr>
                  <th className="px-4 py-3">{t('common.accounts', {}, 'Customer')}</th>
                  <th className="w-[30%] px-4 py-3">
                    {t('admin.accounts.login_email_label', {}, 'Login email')}
                  </th>
                  <th className="w-32 px-4 py-3">{t('admin.accounts.account_status_label', {}, 'Account status')}</th>
                  <th className="w-24 px-4 py-3">{t('common.package', {}, 'Package')}</th>
                  <th className="w-16 px-4 py-3">
                    {t('admin.accounts.sites_label', {}, 'Sites')}
                  </th>
                  <th className="w-20 px-4 py-3 text-right">{t('common.actions', {}, 'Actions')}</th>
                </tr>
              </thead>
              <tbody>
                {visibleAccounts.map((account) => (
                  <tr
                    key={account.account_id}
                    data-ui="customer-directory-row"
                    className="border-t border-slate-200/80 align-middle dark:border-slate-800"
                  >
                    <td className="px-4 py-3">
                      <div className="flex min-w-0 items-center">
                        <Link
                          href={accountDetailHref(account.account_id)}
                          title={account.display_name}
                          className="block min-w-0 truncate font-semibold text-blue-700 hover:underline dark:text-blue-300"
                        >
                          {account.display_name}
                        </Link>
                        <BackofficeIdentifier
                          reveal="hint"
                          label={t('admin.account_id', {}, 'Account ID')}
                          value={account.account_id}
                        />
                      </div>
                      {account.operator_note ? (
                        <p title={account.operator_note} className="mt-1 truncate text-xs text-slate-500 dark:text-slate-400">
                          {account.operator_note}
                        </p>
                      ) : null}
                    </td>
                    <td className="px-4 py-3">
                      <p title={account.primary_identity?.email} className="truncate font-medium text-slate-900 dark:text-slate-100">
                        {account.primary_identity?.email || (account.identity_relationship_state === 'missing'
                          ? t('admin.accounts.identity_missing_label', {}, 'Login identity missing')
                          : '—')}
                      </p>
                      {account.identity_relationship_state !== 'healthy' && (account.identity_relationship_state !== 'missing' || account.primary_identity?.email) ? (
                        <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">
                          {account.identity_relationship_state === 'missing'
                            ? t('admin.accounts.identity_missing_label', {}, 'Login identity missing')
                            : t(`admin.accounts.directory_identity_${account.identity_relationship_state}`)}
                        </p>
                      ) : null}
                      {account.primary_identity && account.identity_relationship_state !== 'missing' ? (
                        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                          {account.primary_identity.last_login_at
                            ? t('admin.accounts.last_login_value', { date: formatDate(account.primary_identity.last_login_at) })
                            : t('admin.accounts.never_logged_in', {}, 'No recorded login')}
                        </p>
                      ) : null}
                    </td>
                    <td className="px-4 py-3">
                      <BackofficeStatusBadge
                        status={account.status}
                        label={t(`status.${account.status}`, {}, account.status)}
                      />
                    </td>
                    <td className="px-4 py-3 font-medium text-slate-900 dark:text-slate-100">
                      {account.display_package_label}
                    </td>
                    <td className="px-4 py-3">
                      <p className="font-medium text-slate-900 dark:text-slate-100">
                        {formatInteger(account.site_count)}
                      </p>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Link
                        href={accountDetailHref(account.account_id)}
                        className="inline-flex min-h-9 items-center whitespace-nowrap font-medium text-blue-700 underline-offset-2 hover:underline dark:text-blue-300"
                      >
                        {t('common.details', {}, 'Details')}
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </AdminDataTableFrame>
        ) : (
          <>
            <BackofficeEmptyState
              className="m-5 md:m-6"
              title={total > 0
                ? t('empty.no_data_title', {}, 'No data available')
                : t('admin.accounts.no_match_title', {}, 'No customers match these filters')}
              description={total > 0
                ? t('empty.no_data_desc', {}, 'There is no data to display at this time.')
                : t('admin.accounts.no_match_desc', {}, 'Clear or adjust the customer search and account-state filter. No customer record has been changed.')}
              action={isOutOfRangePage ? (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={isRefreshing || isRetainingDifferentQuery}
                  onClick={() => changePage(Math.min(
                    Math.max(0, loadedOffset - PAGE_SIZE),
                    Math.floor((total - 1) / PAGE_SIZE) * PAGE_SIZE
                  ))}
                >
                  {t('common.previous', {}, 'Previous')}
                </button>
              ) : hasFilters ? (
                <button type="button" className="btn btn-secondary btn-sm" onClick={clearFilters}>
                  {t('common.clear_filters', {}, 'Clear filters')}
                </button>
              ) : null}
            />
            {directoryPagination}
          </>
        )}
      </BackofficeSectionPanel>

      {loadedAt ? (
        <p className="text-xs text-slate-500 dark:text-slate-400">
          {t('common.updated_at', {}, 'Updated')} {formatDate(loadedAt.toISOString())}
        </p>
      ) : null}
    </BackofficePageStack>
  );
}

export default function AdminAccountsPage() {
  return (
    <Suspense fallback={<LoadingFallback />}>
      <AccountsContent />
    </Suspense>
  );
}
