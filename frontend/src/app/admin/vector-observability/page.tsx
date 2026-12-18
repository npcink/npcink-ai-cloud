'use client';

import React, { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import {
  BackofficeDiagnosticNotice,
  BackofficeDisclosure,
  BackofficePageHeader,
  BackofficePageStack,
} from '@/components/backoffice/BackofficeScaffold';
import { hasVectorSettingsLink, vectorCount } from '@/features/admin/observability/vector-guidance';
import { vectorErrorDisplay } from '@/features/admin/observability/vectorErrorLabels';
import { normalizeObservationWindow } from '@/features/admin/observability/window';
import { AdminObservationWindow } from '@/components/admin/AdminObservationWindow';
import { BackofficeIdentifier } from '@/components/backoffice/BackofficeIdentifier';
import { BackofficeStatusBadge } from '@/components/backoffice/BackofficeStatusBadge';
import { BackofficeTag } from '@/components/backoffice/BackofficeTag';
import { LoadingFallback } from '@/components/ui/LoadingFallback';
import { useLocale } from '@/contexts/LocaleContext';
import { createApiClient } from '@/lib/api-client';
import { resolveUiErrorMessage } from '@/lib/errors';
import { formatDate, formatNumber } from '@/lib/utils';

import { ObservationIntervals } from '@/features/admin/observability/ObservationIntervals';
import { AdminRefreshButton } from '@/components/admin/AdminIcon';

const vectorObservabilityClient = createApiClient({ idempotencyPrefix: 'vector_observability' });

type VectorObservabilityData = {
  lastSearchAt: string | null;
  generatedAt: string;
  totals: {
    indexJobsTotal: number | null;
    indexFailedTotal: number | null;
    indexedChunksTotal: number;
    searchQueriesTotal: number | null;
    searchFailedTotal: number | null;
    noHitTotal: number | null;
    noHitRate: number | null;
    p95SearchLatencyMs: number | null;
    avgTop1Score: number | null;
    currentDocumentCount: number | null;
    currentChunkCount: number | null;
  };
  health: { status: string; score: number };
  timeline: Array<{
    bucketStartAt: string;
    bucketEndAt: string;
    indexJobsTotal: number;
    indexedChunksTotal: number;
    searchQueriesTotal: number;
    noHitTotal: number;
    failedTotal: number;
  }>;
  intents: Array<{
    intent: string;
    queriesTotal: number;
    noHitTotal: number;
  }>;
  sites: Array<{
    siteId: string;
    queriesTotal: number;
    noHitTotal: number;
    noHitRate: number;
    avgTop1Score: number;
    avgLatencyMs: number;
    lastSearchFinishedAt: string;
    documentCount: number;
    chunkCount: number;
    lastIndexedAt: string;
    capturedAt: string;
    indexJobsTotal: number;
    indexFailedTotal: number;
    searchFailedTotal: number;
  }>;
  indexSnapshots: Array<{
    siteId: string;
    documentCount: number;
    chunkCount: number;
    postTypeCounts: Record<string, number>;
    sourceTypeCounts: Record<string, number>;
    lastIndexedAt: string;
    embeddingProvider: string;
    embeddingDimensions: number;
    vectorBackend: string;
    capturedAt: string;
  }>;
  errors: Array<{ kind: string; errorCode: string; count: number; lastSeenAt: string }>;
  sitesTruncated: boolean;
  errorsTruncated: boolean;
};

function normalizeVectorObservability(raw: any): VectorObservabilityData {
  const totals = raw?.totals ?? {};
  const window = raw?.window ?? {};
  const health = raw?.health ?? {};
  return {
    lastSearchAt: typeof totals.last_search_finished_at === 'string' && Number.isFinite(Date.parse(totals.last_search_finished_at))
      ? totals.last_search_finished_at : null,
    generatedAt: String(raw?.generated_at ?? ''),
    totals: {
      indexJobsTotal: vectorCount(totals.index_jobs_total),
      indexFailedTotal: vectorCount(totals.index_failed_total),
      indexedChunksTotal: Number(totals.indexed_chunks_total ?? 0),
      searchQueriesTotal: vectorCount(totals.search_queries_total),
      searchFailedTotal: vectorCount(totals.search_failed_total),
      noHitTotal: vectorCount(totals.no_hit_total),
      noHitRate: Number.isFinite(totals.no_hit_rate) && totals.no_hit_rate >= 0 && totals.no_hit_rate <= 1 ? totals.no_hit_rate : null,
      p95SearchLatencyMs: Number.isFinite(totals.p95_search_latency_ms) && totals.p95_search_latency_ms >= 0 ? totals.p95_search_latency_ms : null,
      avgTop1Score: Number.isFinite(totals.avg_top1_score) ? totals.avg_top1_score : null,
      currentDocumentCount: vectorCount(totals.current_document_count),
      currentChunkCount: vectorCount(totals.current_chunk_count),
    },
    health: {
      status: String(health.status ?? 'inactive'),
      score: Number(health.score ?? 0),
    },
    timeline: Array.isArray(raw?.timeline)
      ? raw.timeline.map((item: any, index: number) => ({
          bucketStartAt: String(item.bucket_start_at ?? ''),
          bucketEndAt: String(item.bucket_end_at ?? raw.timeline[index + 1]?.bucket_start_at ?? window.end_at ?? ''),
          indexJobsTotal: Number(item.index_jobs_total ?? 0),
          indexedChunksTotal: Number(item.indexed_chunks_total ?? 0),
          searchQueriesTotal: Number(item.search_queries_total ?? 0),
          noHitTotal: Number(item.no_hit_total ?? 0),
          failedTotal: Number(item.failed_total ?? 0),
        }))
      : [],
    intents: Array.isArray(raw?.intents)
      ? raw.intents.map((item: any) => ({
          intent: String(item.intent ?? ''),
          queriesTotal: Number(item.queries_total ?? 0),
          noHitTotal: Number(item.no_hit_total ?? 0),
        }))
      : [],
    sites: Array.isArray(raw?.sites)
      ? raw.sites.map((item: any) => ({
          siteId: String(item.site_id ?? ''),
          queriesTotal: Number(item.queries_total ?? 0),
          noHitTotal: Number(item.no_hit_total ?? 0),
          noHitRate: Number(item.no_hit_rate ?? 0),
          avgTop1Score: Number(item.avg_top1_score ?? 0),
          avgLatencyMs: Number(item.avg_latency_ms ?? 0),
          lastSearchFinishedAt: String(item.last_search_finished_at ?? ''),
          capturedAt: String(item.captured_at ?? ''),
          indexJobsTotal: Number(item.index_jobs_total ?? 0),
          indexFailedTotal: Number(item.index_failed_total ?? 0),
          searchFailedTotal: Number(item.search_failed_total ?? 0),
          documentCount: Number(item.document_count ?? 0),
          chunkCount: Number(item.chunk_count ?? 0),
          lastIndexedAt: String(item.last_indexed_at ?? ''),
        }))
      : [],
    indexSnapshots: Array.isArray(raw?.index_snapshots)
      ? raw.index_snapshots.map((item: any) => ({
          siteId: String(item.site_id ?? ''),
          documentCount: Number(item.document_count ?? 0),
          chunkCount: Number(item.chunk_count ?? 0),
          postTypeCounts: item.post_type_counts ?? {},
          sourceTypeCounts: item.source_type_counts ?? {},
          lastIndexedAt: String(item.last_indexed_at ?? ''),
          embeddingProvider: String(item.embedding_provider ?? ''),
          embeddingDimensions: Number(item.embedding_dimensions ?? 0),
          vectorBackend: String(item.vector_backend ?? ''),
          capturedAt: String(item.captured_at ?? ''),
        }))
      : [],
    sitesTruncated: Boolean(raw?.sites_truncated),
    errorsTruncated: Boolean(raw?.failure_groups_truncated),
    errors: Array.isArray(raw?.failure_groups ?? raw?.errors)
      ? (raw.failure_groups ?? raw.errors).map((item: any) => ({
          kind: String(item.kind ?? 'search'),
          errorCode: String(item.error_code ?? ''),
          count: Number(item.count ?? 0),
          lastSeenAt: String(item.last_seen_at ?? ''),
        }))
      : [],
  };
}

function formatPercent(value: number): string {
  return `${(Number(value || 0) * 100).toFixed(1)}%`;
}

function formatScore(value: number): string {
  return Number(value || 0).toFixed(3);
}

function vectorStatusLabel(
  t: (key: string, params?: Record<string, string>, fallback?: string) => string,
  status: string
): string {
  return t(`status.${status || 'unknown'}`, {}, status || 'unknown');
}

function AdminVectorObservabilityContent() {
  const { t, locale } = useLocale();
  const c = (zh: string, en: string) => locale === 'zh-CN' ? zh : en;
  const failureKey = (item: VectorObservabilityData['errors'][number]) => `${item.kind}:${item.errorCode}`;
  const failureKind = (kind: string) => kind === 'index' ? c('索引', 'Index') : c('搜索', 'Search');
  const pathname = usePathname();
  const router = useRouter();
  const searchParams = useSearchParams();
  const windowHours = normalizeObservationWindow(searchParams.get('window'), 336, 'vector');
  const siteIdFilter = searchParams.get('site') || '';
  const focusedErrorCode = searchParams.get('focus') || '';
  const [data, setData] = useState<VectorObservabilityData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [siteIdInput, setSiteIdInput] = useState(siteIdFilter);
  const requestControllerRef = useRef<AbortController | null>(null);
  const requestSequenceRef = useRef(0);

  const updateUrl = useCallback((updates: { window?: number | null; site?: string | null; focus?: string | null }) => {
    const params = new URLSearchParams(searchParams.toString());
    Object.entries(updates).forEach(([key, value]) => {
      if (value) params.set(key, String(value));
      else params.delete(key);
    });
    const query = params.toString();
    router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false });
  }, [pathname, router, searchParams]);

  const loadData = useCallback(async (refresh = false) => {
    requestControllerRef.current?.abort();
    const sequence = ++requestSequenceRef.current;
    setLoading(true);
    if (!refresh) setData(null);
    setError('');
    const controller = new AbortController();
    requestControllerRef.current = controller;
    const timeout = globalThis.setTimeout(() => controller.abort(), 8000);
    try {
      const params = new URLSearchParams();
      params.set('window_hours', String(windowHours));
      if (siteIdFilter.trim()) {
        params.set('site_id', siteIdFilter.trim());
      }
      const response = await vectorObservabilityClient.request<unknown>(`/api/admin/vector-observability?${params.toString()}`, {
        signal: controller.signal,
      });
      if (sequence === requestSequenceRef.current) {
        setData(normalizeVectorObservability(response.data));
      }
    } catch (err) {
      if (sequence === requestSequenceRef.current) {
        setError(resolveUiErrorMessage(err, t('admin.vector_obs.load_error', {}, 'Failed to load vector diagnostics.')));
      }
    } finally {
      globalThis.clearTimeout(timeout);
      if (sequence === requestSequenceRef.current) {
        requestControllerRef.current = null;
        setLoading(false);
      }
    }
  }, [siteIdFilter, t, windowHours]);

  useEffect(() => {
    void loadData();
    return () => { requestSequenceRef.current += 1; requestControllerRef.current?.abort(); };
  }, [loadData]);

  useEffect(() => {
    setSiteIdInput(siteIdFilter);
  }, [siteIdFilter]);

  const selectedError = focusedErrorCode
    ? data?.errors.find(item => failureKey(item) === focusedErrorCode || (item.kind === 'search' && item.errorCode === focusedErrorCode)) || null
    : null;
  const failureGroups = useMemo(() => {
    const groups = new Map<string, { items: VectorObservabilityData['errors']; count: number; latest: string }>();
    for (const item of data?.errors ?? []) {
      const key = JSON.stringify([item.kind, vectorErrorDisplay(item.errorCode, 'en').title]);
      const group = groups.get(key) ?? { items: [], count: 0, latest: '' };
      group.items.push(item);
      group.count += item.count;
      if (item.lastSeenAt > group.latest) group.latest = item.lastSeenAt;
      groups.set(key, group);
    }
    return [...groups.entries()];
  }, [data]);
  const selectedGroup = selectedError ? failureGroups.find(([, group]) => group.items.includes(selectedError))?.[1] : undefined;

  const diagnosticParams = new URLSearchParams({ window: String(windowHours) });
  if (siteIdFilter.trim()) diagnosticParams.set('site', siteIdFilter.trim());
  const diagnosticHref = `/admin/troubleshooting?${diagnosticParams.toString()}`;

  const absentFocus = Boolean(data && focusedErrorCode && !selectedError);
  const totals = data?.totals;
  const failureTotal = totals && totals.indexFailedTotal !== null && totals.searchFailedTotal !== null
    ? totals.indexFailedTotal + totals.searchFailedTotal : null;
  const hasFailures = Boolean(totals?.indexFailedTotal || totals?.searchFailedTotal);
  const displayCount = (value: number | null) => value === null ? '—' : formatNumber(value);
  const isEmpty =
    data !== null &&
    failureTotal === 0 && !data.errors.length && !data.errorsTruncated && !data.sitesTruncated &&
    !data.intents.length && !data.indexSnapshots.length &&
    !data.timeline.some(point => point.indexJobsTotal || point.searchQueriesTotal || point.failedTotal || point.indexedChunksTotal || point.noHitTotal) &&
    data.totals.indexJobsTotal === 0 &&
    data.totals.searchQueriesTotal === 0 &&
    data.totals.currentChunkCount === 0 &&
    data.totals.currentDocumentCount === 0 &&
    data.sites.length === 0;
  const emptyChecks = [
    t(
      'admin.vector_obs.empty_check_sync',
      {},
      'Confirm the site has run Site Knowledge sync through Cloud.'
    ),
    t(
      'admin.vector_obs.empty_check_embedding',
      {},
      'Check the embedding provider and model binding before retrying sync.'
    ),
    t(
      'admin.vector_obs.empty_check_vector_store',
      {},
      'Check vector store connectivity if sync jobs exist but no chunks appear.'
    ),
    t(
      'admin.vector_obs.empty_check_search',
      {},
      'Confirm semantic search traffic exists for the selected site and window.'
    ),
  ];

  return (
    <BackofficePageStack spacing="compact">
      <BackofficePageHeader
        density="compact"
        toolbarControls={<AdminObservationWindow />}
        freshness={data?.generatedAt ? `${t('common.updated_at')}: ${formatDate(data.generatedAt)}` : undefined}
        title={t('admin.vector_obs.title', {}, 'Vector Observability')}
        secondaryAction={<AdminRefreshButton label={t('common.refresh', {}, 'Refresh')} loading={loading} disabled={loading} onClick={() => void loadData(true)} />}
      />

      {loading ? <p role="status" className="text-sm text-slate-500">{t('common.loading', {}, 'Loading…')}</p> : null}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2" data-ui="vector-observability-scope-row">
        <input
          type="text"
          value={siteIdInput}
          aria-label={t('admin.vector_obs.site_filter_label', {}, 'Filter by site ID')}
          onChange={(event) => setSiteIdInput(event.target.value)}
          onKeyDown={(event) => { if (event.key === 'Enter') updateUrl({ site: siteIdInput.trim() || null, focus: null }); }}
          placeholder={t('admin.vector_obs.site_filter', {}, 'Site ID')}
          className="input h-8 w-44 min-w-0"
        />
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => updateUrl({ site: siteIdInput.trim() || null, focus: null })}>
          {t('common.apply', {}, 'Apply')}
        </button>
        {siteIdFilter ? <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setSiteIdInput(''); updateUrl({ site: null, focus: null }); }}>{t('common.clear_filters', {}, 'Clear filters')}</button> : null}
        {(!siteIdFilter || siteIdInput.trim() !== siteIdFilter) ? <span className="text-xs text-slate-500">
          {siteIdFilter || t('admin.vector_obs.all_sites', {}, 'All sites')}
        </span> : null}
      </div>

      {error ? <BackofficeDiagnosticNotice message={error} staleDescription={data ? t('admin.vector_obs.stale_notice', {}, 'The last successfully loaded vector snapshot remains visible.') : undefined} retryLabel={t('common.retry')} onRetry={() => void loadData(true)} /> : null}

      {absentFocus ? <div data-ui="vector-focus-absent" role="status" className="border border-slate-200 p-3 text-sm dark:border-slate-800">
        {c('指定错误不在当前范围或返回的分组中；未选择其他错误。', 'The requested error is outside this scope or returned groups; no other error was selected.')} <code className="break-all">{focusedErrorCode}</code>
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => updateUrl({ focus: null })}>{c('清除定位', 'Clear focus')}</button>
      </div> : null}
      {totals ? (
        <div data-ui="vector-observability-metrics" className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm tabular-nums">
          <span className={hasFailures || failureTotal === null ? 'font-medium text-amber-700 dark:text-amber-300' : undefined}>
            {failureTotal === null ? c('失败计数未核实', 'Failure counts unverified') : `${c('失败', 'Failures')} ${formatNumber(failureTotal)}`}
          </span>
          <span>{c('索引失败', 'Index failures')} {displayCount(totals.indexFailedTotal)} · {c('搜索失败', 'Search failures')} {displayCount(totals.searchFailedTotal)}</span>
          <span>{c('索引任务', 'Index jobs')} {displayCount(totals.indexJobsTotal)}</span>
          <span>{t('admin.vector_obs.searches')} {displayCount(totals.searchQueriesTotal)}</span>
          <span>{t('admin.vector_obs.no_hit')} {displayCount(totals.noHitTotal)}</span>
          <span>{t('admin.vector_obs.no_hit_rate')} {totals.searchQueriesTotal && totals.noHitRate !== null ? formatPercent(totals.noHitRate) : '—'}</span>
          <span>{t('admin.vector_obs.p95')} {totals.searchQueriesTotal && totals.p95SearchLatencyMs !== null ? `${formatNumber(totals.p95SearchLatencyMs)} ms` : '—'}</span>
          <span>Top1 {totals.searchQueriesTotal && totals.avgTop1Score !== null ? formatScore(totals.avgTop1Score) : '—'}</span>
          <span>{c('最新索引快照', 'Latest index snapshot')}: {t('admin.vector_obs.coverage_value', { docs: displayCount(totals.currentDocumentCount), chunks: displayCount(totals.currentChunkCount) })}</span>
          <span>{c('最近检索：', 'Last search: ')}{data?.lastSearchAt ? formatDate(data.lastSearchAt) : c('时间未提供', 'Time not provided')}</span>
          {!isEmpty ? <span data-ui="vector-signal-scope" className="text-xs text-slate-500 dark:text-slate-400">{c('历史信号，当前恢复未核实，也不能说明当前仍不可用。刷新只重读记录。', 'Historical signal; current recovery is unverified. These records do not establish continued unavailability. Refresh only reloads records.')}</span> : null}
          <Link className="text-blue-700 underline dark:text-blue-300" href={diagnosticHref}>{c('查看运行诊断', 'View runtime diagnostics')}</Link>
        </div>
      ) : null}

      {!data ? null : isEmpty ? (
        <>
          <h2 className="text-sm font-semibold">{t('admin.vector_obs.empty_title', {}, 'No vector activity yet')}</h2>
          <p className="text-sm">{c('没有业务样本，无法核实索引或检索是否正常。', 'No activity samples are available to verify indexing or search.')}</p>
          <BackofficeDisclosure summary={t('admin.vector_obs.empty_checks_title', {}, 'Read-only checks')} summaryClassName="py-2">
            <p className="text-sm text-slate-600 dark:text-slate-300">{t('admin.vector_obs.empty_desc', {}, 'Vector observability will populate after sites run knowledge sync or semantic search through Cloud.')}</p>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-600 dark:text-slate-300">
              {emptyChecks.map((item) => <li key={item}>{item}</li>)}
            </ul>
          </BackofficeDisclosure>
        </>
      ) : (
        <>
          <section aria-labelledby="vector-errors-heading" className="space-y-2" data-ui="vector-error-workspace">
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <h2 id="vector-errors-heading" className="text-sm font-semibold">{t('admin.vector_obs.error_queue_title', {}, 'Vector error queue')}</h2>
              {data.errorsTruncated ? <span className="text-xs text-amber-700 dark:text-amber-300">{c('仅展示返回的前 25 个原始分组', 'Only the first 25 returned groups are represented')}</span>
                : failureTotal !== null && failureGroups.length > 0 && failureGroups.reduce((sum, [, group]) => sum + group.count, 0) < failureTotal
                  ? <span className="text-xs text-amber-700 dark:text-amber-300">{c('部分失败没有分组明细', 'Group details are missing for some failures')}</span> : null}
            </div>
            {failureGroups.length ? <div className="overflow-x-auto">
              <table className="w-full text-left text-sm [&_td]:px-2 [&_td]:py-1 [&_th]:px-2 [&_th]:py-2" data-ui="vector-error-table" aria-labelledby="vector-errors-heading">
                <thead className="border-b border-slate-200 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
                  <tr>
                    <th scope="col">{c('问题', 'Issue')}</th>
                    <th scope="col">{c('类型', 'Kind')}</th>
                    <th scope="col" className="text-right">{c('次数', 'Count')}</th>
                    <th scope="col">{c('最后发生', 'Last seen')}</th>
                    <th scope="col">{c('操作', 'Action')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                  {failureGroups.map(([key, group]) => {
                    const first = group.items[0];
                    const selected = selectedGroup === group;
                    return <tr key={key} data-ui="vector-error-item" className={selected ? 'bg-blue-50/65 dark:bg-blue-950/45' : undefined}>
                      <td className="font-medium" data-ui="vector-error-title">{vectorErrorDisplay(first.errorCode, locale).title}</td>
                      <td>{failureKind(first.kind)}</td>
                      <td className="text-right tabular-nums">{formatNumber(group.count)}</td>
                      <td className="tabular-nums">{group.latest ? formatDate(group.latest) : t('common.not_found')}</td>
                      <td><button type="button" className="btn btn-ghost btn-sm whitespace-nowrap" aria-expanded={selected} aria-controls={selected ? 'vector-error-inspector' : undefined} onClick={() => updateUrl({ focus: selected ? null : failureKey(first) })}>{selected ? c('收起', 'Close') : c('排查', 'Investigate')}</button></td>
                    </tr>;
                  })}
                </tbody>
              </table>
            </div> : <p className="text-sm text-slate-500 dark:text-slate-400">{hasFailures
              ? c('存在失败，但没有返回可展示的分组。', 'Failures exist, but no groups were returned.')
              : failureTotal === null ? c('暂无可展示的错误分组。', 'No error groups are available.')
              : c('所选时段没有索引或搜索失败。', 'No index or search failures in this period.')}</p>}
          </section>
          {selectedError && selectedGroup ? (
            <section id="vector-error-inspector" aria-labelledby="vector-error-inspector-title" className="space-y-3 rounded-lg border border-slate-200 p-3 dark:border-slate-800">
              <div>
                {(() => { const selectedDisplay = vectorErrorDisplay(selectedError.errorCode, locale); return <><h3 className="mt-1 break-words text-base font-semibold text-slate-950 dark:text-white" id="vector-error-inspector-title" data-ui="vector-error-inspector-title">{selectedDisplay.title}</h3>{selectedDisplay.kind ? <p data-ui="vector-error-kind" className="mt-1 break-all font-mono text-xs font-normal text-slate-500 dark:text-slate-400">{selectedDisplay.kind}</p> : null}</>; })()}
              </div>
              {selectedGroup.items.length > 1 ? <label className="flex flex-wrap items-center gap-2 text-sm">
                {c('原始错误分组', 'Original error group')}
                <select className="input h-8 max-w-full" value={failureKey(selectedError)} onChange={(event) => updateUrl({ focus: event.target.value })}>
                  {selectedGroup.items.map((item) => <option key={failureKey(item)} value={failureKey(item)}>{item.errorCode || c('未提供错误码', 'No error code provided')} · {formatNumber(item.count)}</option>)}
                </select>
              </label> : null}
              <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-2 text-sm">
                <dt className="text-slate-500 dark:text-slate-400">{c('类型', 'Kind')}</dt>
                <dd className="text-slate-800 dark:text-slate-100">{failureKind(selectedError.kind)}</dd>
                <dt className="text-slate-500 dark:text-slate-400">{t('admin.vector_obs.occurrences', {}, 'Occurrences')}</dt>
                <dd className="text-slate-800 dark:text-slate-100">{formatNumber(selectedError.count)}</dd>
                <dt className="text-slate-500 dark:text-slate-400">{t('admin.vector_obs.last_seen', {}, 'Last seen')}</dt>
                <dd className="text-slate-800 dark:text-slate-100">{selectedError.lastSeenAt ? formatDate(selectedError.lastSeenAt) : t('common.not_found')}</dd>
                <dt className="text-slate-500 dark:text-slate-400">{t('admin.vector_obs.scope', {}, 'Current scope')}</dt>
                <dd className="break-words text-slate-800 dark:text-slate-100">{siteIdFilter || t('admin.vector_obs.all_sites', {}, 'All sites')} · {windowHours}h</dd>
              </dl>
              {hasVectorSettingsLink(selectedError.errorCode) ? <Link className="text-sm text-blue-700 underline dark:text-blue-300" href="/admin/vector-settings">{c('核对向量配置', 'Check vector configuration')}</Link> : null}
            </section>
          ) : null}
          <ObservationIntervals
            points={data.timeline.map(point => ({
              startAt: point.bucketStartAt,
              endAt: point.bucketEndAt,
              values: [point.searchQueriesTotal, point.noHitTotal, point.indexJobsTotal, point.indexedChunksTotal, point.failedTotal],
            }))}
            columns={[t('admin.vector_obs.searches'), t('admin.vector_obs.no_hit'), c('索引任务', 'Index jobs'), t('admin.vector_obs.chunks'), t('admin.vector_obs.failures')]}
          />

          {data.sitesTruncated ? <p className="text-xs text-amber-700 dark:text-amber-300">{c('仅显示前 50 个站点；使用站点筛选查看其他站点。', 'Only the first 50 sites are shown; filter by site to inspect others.')}</p> : null}
          <BackofficeDisclosure data-ui="vector-distributions" summary={c('站点与搜索意图分布', 'Site and search intent breakdown')} summaryClassName="py-2">
          <div className="grid gap-3 xl:grid-cols-3">
            <section className="admin-tier-card overflow-hidden p-3 xl:col-span-2">
              <h3 className="text-sm font-semibold text-slate-950 dark:text-white">
                {t('admin.vector_obs.sites', {}, 'Sites')}
              </h3>

              <div className="overflow-x-auto">
                <table className="min-w-full text-left text-sm">
                  <thead className="admin-meta-label text-slate-500 dark:text-slate-400">
                    <tr>
                      <th className="px-3 py-2">{t('common.site', {}, 'Site')}</th>
                      <th className="px-3 py-2">{t('admin.vector_obs.coverage', {}, 'Coverage')}</th>
                      <th className="px-3 py-2">{t('admin.vector_obs.searches', {}, 'Searches')}</th>
                      <th className="px-3 py-2">{t('admin.vector_obs.no_hit', {}, 'No-hit')}</th>
                      <th className="px-3 py-2">{t('admin.vector_obs.latency', {}, 'Latency')}</th>
                      <th className="px-3 py-2">{c('索引 / 失败', 'Index jobs / failures')}</th><th className="px-3 py-2">{c('最后搜索 / 快照', 'Last search / snapshot')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                    {(data?.sites || []).map((site) => (
                      <tr key={site.siteId}>
                        <td className="px-3 py-3">
                          <BackofficeIdentifier value={site.siteId} />
                        </td>
                        <td className="px-3 py-3">
                          {t(
                            'admin.vector_obs.coverage_value',
                            {
                              docs: formatNumber(site.documentCount),
                              chunks: formatNumber(site.chunkCount),
                            },
                            '{{docs}} docs · {{chunks}} chunks'
                          )}
                        </td>
                        <td className="px-3 py-3">{formatNumber(site.queriesTotal)}</td>
                        <td className="px-3 py-3">{site.queriesTotal ? formatPercent(site.noHitRate) : '—'}</td>
                        <td className="px-3 py-3">{site.queriesTotal ? `${formatNumber(site.avgLatencyMs)}ms` : '—'}</td>
                        <td className="px-3 py-3">{site.indexJobsTotal} / {site.indexFailedTotal}<br />{c('搜索失败', 'Search failures')}: {site.searchFailedTotal}</td>
                        <td className="px-3 py-3 text-xs">{site.lastSearchFinishedAt ? formatDate(site.lastSearchFinishedAt) : '—'}<br />{c('快照', 'Snapshot')}: {site.capturedAt ? formatDate(site.capturedAt) : '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            <section className="admin-tier-card overflow-hidden p-3">
              <h3 className="text-sm font-semibold text-slate-950 dark:text-white">
                {t('admin.vector_obs.intents', {}, 'Search intents')}
              </h3>
              <table data-ui="vector-intents" className="mt-2 w-full text-right text-sm tabular-nums [&_td]:py-1">
                <thead><tr>
                  <th className="text-left">{c('意图', 'Intent')}</th>
                  <th>{t('admin.vector_obs.searches')}</th>
                  <th>{t('admin.vector_obs.no_hit')}</th>
                </tr></thead>
                <tbody>{data.intents.map(item => (
                  <tr key={item.intent}>
                    <td className="break-all text-left">
                      {item.intent === 'internal_links' ? c('内链推荐 ', 'Internal links ') : item.intent === 'related_content' ? c('相关文章 ', 'Related content ') : null}
                      <code>{item.intent || t('admin.vector_obs.unknown_intent')}</code>
                    </td>
                    <td>{formatNumber(item.queriesTotal)}</td>
                    <td>{formatNumber(item.noHitTotal)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </section>
          </div>

          </BackofficeDisclosure>
          <BackofficeDisclosure summary={c('健康评分口径', 'Health scoring method')} summaryClassName="py-2">
            <p className="mb-1 inline-flex items-center gap-2 text-sm">{c('所选时段健康分', 'Selected-period health score')}: <BackofficeStatusBadge status={data.health.status} label={`${vectorStatusLabel(t, data.health.status)} · ${data.health.score}`} /></p>
            <p className="text-sm text-slate-600 dark:text-slate-300">{c('评分依据：出现失败扣 25；无命中率 ≥25%/50% 扣 10/25；P95 ≥1200/3000 ms 扣 8/15。', 'Score deductions: any failure 25; no-hit rate ≥25%/50% deducts 10/25; P95 ≥1200/3000 ms deducts 8/15.')}</p>
          </BackofficeDisclosure>
          <BackofficeDisclosure summary={t('admin.vector_obs.advanced_snapshots', {}, 'Advanced index snapshots')} summaryClassName="py-2" contentClassName="grid gap-3 md:grid-cols-2"><p className="text-xs text-slate-500 dark:text-slate-400 md:col-span-2">{t('admin.vector_obs.error_boundary', {}, 'This surface exposes aggregate runtime evidence only. Chunk text, embeddings, and query text remain hidden.')}</p>{data.indexSnapshots.slice(0, 8).map((snapshot) => <div key={`${snapshot.siteId}-${snapshot.capturedAt}`} className="min-w-0 rounded-xl border border-slate-200/80 p-3 text-sm dark:border-slate-800"><div className="flex flex-wrap items-center justify-between gap-2"><BackofficeIdentifier value={snapshot.siteId} /><BackofficeTag tone="info">{snapshot.vectorBackend || t('admin.vector_obs.backend_local', {}, 'local')}</BackofficeTag></div><div className="mt-2 text-slate-600 dark:text-slate-300">{t('admin.vector_obs.coverage_value', { docs: formatNumber(snapshot.documentCount), chunks: formatNumber(snapshot.chunkCount) }, '{{docs}} docs · {{chunks}} chunks')} · {snapshot.embeddingProvider || t('admin.vector_obs.embedding_deterministic', {}, 'deterministic')} {snapshot.embeddingDimensions}d</div><p className="mt-2 text-xs text-slate-500">{c('快照时间', 'Captured')}: {snapshot.capturedAt ? formatDate(snapshot.capturedAt) : '—'} · {c('最后索引', 'Last indexed')}: {snapshot.lastIndexedAt ? formatDate(snapshot.lastIndexedAt) : '—'}</p></div>)}</BackofficeDisclosure>
        </>
      )}
    </BackofficePageStack>
  );
}

export default function AdminVectorObservabilityPage() {
  return (
    <Suspense fallback={<LoadingFallback />}>
      <AdminVectorObservabilityContent />
    </Suspense>
  );
}
