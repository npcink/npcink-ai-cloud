'use client';

import { Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { BackofficeDiagnosticNotice, BackofficePageHeader, BackofficePageStack, BackofficeSectionPanel } from '@/components/backoffice/BackofficeScaffold';
import { BackofficeFilterPill } from '@/components/backoffice/BackofficeFilterPill';
import { BackofficeStatusBadge } from '@/components/backoffice/BackofficeStatusBadge';
import { LoadingFallback } from '@/components/ui/LoadingFallback';
import { AdminRefreshButton } from '@/components/admin/AdminIcon';
import { useLocale } from '@/contexts/LocaleContext';
import { normalizeObservationWindow, observationWindows } from '@/features/admin/observability/window';
import { createApiClient } from '@/lib/api-client';
import { resolveUiErrorMessage } from '@/lib/errors';
import { formatDate, formatNumber } from '@/lib/utils';

const agentFeedbackClient = createApiClient({ idempotencyPrefix: 'agent_feedback' });
type TranslationFn = ReturnType<typeof useLocale>['t'];
type JsonRecord = Record<string, unknown>;
type Signal = { id: string; label: string; count: string; note: string; selectable?: boolean };
const WINDOW_OPTIONS = observationWindows('feedback').map(value => ({ value, label: value === 24 ? '24h' : `${value / 24}d` }));

const LABEL_FALLBACKS: Record<string, { key: string; fallback: string }> = {
  already_handled: { key: 'admin.agent_feedback.label_already_handled', fallback: 'Already handled' },
  duplicate_suggestion: { key: 'admin.agent_feedback.label_duplicate_suggestion', fallback: 'Duplicate suggestion' },
  evidence_weak: { key: 'admin.agent_feedback.label_evidence_weak', fallback: 'Evidence weak' },
  missing_context: { key: 'admin.agent_feedback.label_missing_context', fallback: 'Missing context' },
  not_relevant_to_site: { key: 'admin.agent_feedback.label_not_relevant_to_site', fallback: 'Not relevant' },
  operator_confidence_low: { key: 'admin.agent_feedback.label_operator_confidence_low', fallback: 'Low confidence' },
  source_or_license_risk: { key: 'admin.agent_feedback.label_source_or_license_risk', fallback: 'Source/license risk' },
  too_generic: { key: 'admin.agent_feedback.label_too_generic', fallback: 'Too generic' },
  unsafe_or_overreaching: { key: 'admin.agent_feedback.label_unsafe_or_overreaching', fallback: 'Unsafe or overreaching' },
  visual_quality_low: { key: 'admin.agent_feedback.label_visual_quality_low', fallback: 'Visual quality low' },
  wrong_intent: { key: 'admin.agent_feedback.label_wrong_intent', fallback: 'Wrong intent' },
  wrong_next_step: { key: 'admin.agent_feedback.label_wrong_next_step', fallback: 'Wrong next step' },
  wrong_priority: { key: 'admin.agent_feedback.label_wrong_priority', fallback: 'Wrong priority' },
};

const LOW_QUALITY_LABELS = new Set([
  'duplicate_suggestion',
  'evidence_weak',
  'missing_context',
  'not_relevant_to_site',
  'operator_confidence_low',
  'source_or_license_risk',
  'too_generic',
  'unsafe_or_overreaching',
  'visual_quality_low',
  'wrong_intent',
  'wrong_next_step',
]);

function record(value: unknown): JsonRecord {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as JsonRecord : {};
}

function isCount(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;
}

function count(value: unknown): number {
  return isCount(value) ? value : 0;
}

function readSummary(value: unknown) {
  const raw = record(value);
  if (raw.artifact_type !== 'cloud_agent_feedback_summary' || raw.production_mutation !== false || !isCount(raw.events_total) || !isCount(raw.quality_events_total)
    || raw.quality_events_total > raw.events_total || typeof raw.limited !== 'boolean'
    || !isCount(raw.max_events) || !Array.isArray(raw.low_quality_labels)) return null;

  const labels = new Map<string, number>();
  for (const [label, value] of Object.entries(record(raw.labels))) {
    if (LOW_QUALITY_LABELS.has(label) && count(value) > 0) labels.set(label, count(value));
  }
  for (const item of raw.low_quality_labels) {
    const { label, count: occurrences } = record(item);
    if (typeof label === 'string' && isCount(occurrences) && occurrences > 0) labels.set(label, occurrences);
  }
  return {
    siteId: raw.site_id,
    windowHours: raw.window_hours,
    scope: raw.scope,
    events: raw.events_total,
    quality: raw.quality_events_total,
    engineering: count(raw.engineering_events_total),
    limited: raw.limited,
    maxEvents: raw.max_events,
    generatedAt: typeof raw.generated_at === 'string' ? raw.generated_at : '',
    labels: [...labels.entries()].sort(([a, x], [b, y]) => y - x || a.localeCompare(b)),
    media: record(raw.media_quality),
    recommendations: record(raw.recommendation_quality),
  };
}

type FeedbackSummary = NonNullable<ReturnType<typeof readSummary>>;

function signalRows(data: FeedbackSummary, t: TranslationFn): Signal[] {
  const rows: Signal[] = data.labels.map(([id, value]) => {
    const copy = Object.hasOwn(LABEL_FALLBACKS, id) ? LABEL_FALLBACKS[id] : undefined;
    return { id, label: copy ? t(copy.key, {}, copy.fallback) : id, count: formatNumber(value), note: '—', selectable: true };
  });
  const minimum = (n: unknown) => isCount(n) && n > 0 ? n : 20;
  const sampleNote = (n: number, min: number) => t('admin.agent_feedback.compact_below', { count: formatNumber(n), minimum: formatNumber(min) });
  for (const { id, label } of [
    { id: 'internal_links', label: t('admin.agent_feedback.recommendation_internal_links') },
    { id: 'related_articles', label: t('admin.agent_feedback.recommendation_related_articles') },
  ]) {
    const row = record(data.recommendations[id]);
    const samples = count(row.impression_sessions_total);
    const orphans = count(row.orphan_event_count);
    const min = minimum(data.recommendations.minimum_sample_size);
    if (!count(row.events_total)) continue;
    const warnings = [
      samples < min ? sampleNote(samples, min) : '',
      orphans ? t('admin.agent_feedback.recommendation_orphans', { count: formatNumber(orphans) }) : '',
      count(row.apply_total) && !count(row.saved_sessions_total) ? t('admin.agent_feedback.compact_no_save_receipt') : '',
    ].filter(Boolean);
    if (warnings.length) rows.push({ id: `recommendation:${id}`, label, count: '—', note: warnings.join(' · ') });
  }

  const mediaMin = minimum(data.media.minimum_sample_size);
  const search = record(data.media.search);
  const errors = count(search.runtime_error_total);
  const noResults = count(search.no_results_total);
  const completed = count(search.completed_total);
  if (errors) rows.push({ id: 'media:error', label: t('admin.agent_feedback.compact_media_error'), count: formatNumber(errors), note: '—' });
  if (noResults) rows.push({ id: 'media:no-results', label: t('admin.agent_feedback.compact_media_no_results'), count: formatNumber(noResults), note: '—' });
  if (count(search.attempts_total) && completed < mediaMin) {
    rows.push({ id: 'media:search-sample', label: t('admin.agent_feedback.compact_media_search_sample'), count: '—', note: sampleNote(completed, mediaMin) });
  }
  const candidates = record(data.media.candidate_adoption);
  const resultSessions = count(candidates.result_sessions_total);
  if (resultSessions && resultSessions < mediaMin) {
    rows.push({ id: 'media:candidate-sample', label: t('admin.agent_feedback.compact_media_candidate_sample'), count: '—', note: sampleNote(resultSessions, mediaMin) });
  }
  const alt = record(data.media.alt);
  const altComparable = count(alt.saved_unchanged_total) + count(alt.saved_edited_total);
  const notSaved = count(alt.not_saved_total);
  if (notSaved) rows.push({ id: 'media:alt-not-saved', label: t('admin.agent_feedback.compact_alt_not_saved'), count: formatNumber(notSaved), note: '—' });
  if ((count(alt.applied_total) || count(alt.save_confirmed_total)) && altComparable < mediaMin) {
    rows.push({ id: 'media:alt-sample', label: t('admin.agent_feedback.compact_alt_sample'), count: '—', note: sampleNote(altComparable, mediaMin) });
  }
  return rows;
}

function FeedbackHandoff({ siteId, windowHours, label }: { siteId: string; windowHours: number; label: string }) {
  const { t } = useLocale();
  const [copied, setCopied] = useState(false);
  const [manual, setManual] = useState('');
  async function copy() {
    const scope = { cloud_origin: window.location.origin, window_hours: windowHours, ...(siteId ? { site_id: siteId } : {}), ...(label ? { focus_label: label } : {}) };
    const text = `${t('admin.agent_feedback.compact_ai_prompt')}\n${JSON.stringify(scope)}`;
    try {
      await navigator.clipboard.writeText(text);
      setManual('');
      setCopied(true);
    } catch {
      setCopied(false);
      setManual(text);
    }
  }
  return <>
    <div className="flex items-center gap-2">
      <button type="button" className="btn btn-secondary btn-sm" onClick={() => void copy()}>{t('admin.audit_workspace.copy_for_ai')}</button>
      {copied ? <span role="status" className="text-xs text-slate-500 dark:text-slate-400">{t('admin.audit_workspace.copy_for_ai_done')}</span> : null}
    </div>
    {manual ? <label className="w-full text-xs">
      {t('admin.audit_workspace.copy_for_ai_manual')}
      <textarea readOnly value={manual} rows={4} className="input mt-1 w-full" onFocus={event => event.target.select()} />
    </label> : null}
  </>;
}

function AgentFeedbackQualityDashboard() {
  const { t } = useLocale();
  const pathname = usePathname();
  const router = useRouter();
  const searchParams = useSearchParams();
  const windowHours = normalizeObservationWindow(searchParams.get('window'), 24, 'feedback');
  const siteIdFilter = searchParams.get('site')?.trim() || '';
  const focusedLabel = searchParams.get('focus') || '';
  const scopeKey = JSON.stringify([windowHours, siteIdFilter]);
  const [snapshot, setSnapshot] = useState<{ scope: string; data: FeedbackSummary } | null>(null);
  const data = snapshot?.scope === scopeKey ? snapshot.data : null;
  const [loading, setLoading] = useState(true);
  const [sourceError, setSourceError] = useState<{ scope: string; message: string } | null>(null);
  const error = sourceError?.scope === scopeKey ? sourceError.message : '';
  const [siteIdInput, setSiteIdInput] = useState(siteIdFilter);
  const requestControllerRef = useRef<AbortController | null>(null);
  const requestSequenceRef = useRef(0);

  const updateUrl = useCallback((updates: { window?: number | null; site?: string | null; focus?: string | null }) => {
    const params = new URLSearchParams(searchParams.toString());
    Object.entries(updates).forEach(([key, value]) => {
      if (value && !(key === 'window' && value === 24)) params.set(key, String(value));
      else params.delete(key);
    });
    const query = params.toString();
    router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false });
  }, [pathname, router, searchParams]);

  const [refreshVersion, setRefreshVersion] = useState(0);
  const refresh = () => setRefreshVersion(value => value + 1);

  useEffect(() => {
    async function loadData() {
      requestControllerRef.current?.abort();
      const sequence = ++requestSequenceRef.current;
      setLoading(true);
      setSourceError(null);
      const controller = new AbortController();
      requestControllerRef.current = controller;
      const timeout = globalThis.setTimeout(() => controller.abort(), 8000);
      try {
        const params = new URLSearchParams();
        params.set('window_hours', String(windowHours));
        if (siteIdFilter) {
          params.set('site_id', siteIdFilter);
        }
        const response = await agentFeedbackClient.request<unknown>(`/api/admin/agent-feedback?${params.toString()}`, {
          signal: controller.signal,
        });
        const next = readSummary(response.data);
        if (!next || next.siteId !== siteIdFilter || next.windowHours !== windowHours
          || next.scope !== (siteIdFilter ? 'site' : 'all_sites')) {
          if (sequence === requestSequenceRef.current) setSourceError({ scope: scopeKey, message: t('admin.agent_feedback.compact_invalid_summary') });
          return;
        }
        if (sequence === requestSequenceRef.current) {
          setSnapshot({ scope: scopeKey, data: next });
        }
      } catch (err) {
        if (sequence === requestSequenceRef.current) {
          setSourceError({ scope: scopeKey, message: resolveUiErrorMessage(err, t('admin.agent_feedback.load_error', {}, 'Failed to load Agent feedback diagnostics.')) });
        }
      } finally {
        globalThis.clearTimeout(timeout);
        if (sequence === requestSequenceRef.current) {
          requestControllerRef.current = null;
          setLoading(false);
        }
      }
    }
    void loadData();
    return () => { requestControllerRef.current?.abort(); requestSequenceRef.current += 1; };
  }, [siteIdFilter, t, windowHours, scopeKey, refreshVersion]);

  useEffect(() => {
    setSiteIdInput(siteIdFilter);
  }, [siteIdFilter]);

  const rows = data ? signalRows(data, t) : [];
  const focused = rows.find(row => row.selectable && row.id === focusedLabel);
  const sampleState = data && (data.events === 0
    ? t('admin.agent_feedback.empty_title')
    : data.quality === 0 ? t('admin.agent_feedback.compact_no_quality') : '');

  return (
    <BackofficePageStack spacing="compact">
      <BackofficePageHeader density="compact"
        title={t('admin.agent_feedback.title')}
        description={t('admin.agent_feedback.desc', {}, 'Read-only feedback. WordPress approval, preflight, and final writes stay local.')}
        descriptionDisplay="hint"
        secondaryAction={<AdminRefreshButton label={t('common.refresh')} disabled={loading} onClick={refresh} />}
      />
      <BackofficeSectionPanel className="space-y-2 p-4">
        <div className="flex flex-wrap items-center gap-2">
          {WINDOW_OPTIONS.map(opt => (
            <BackofficeFilterPill key={opt.value} active={windowHours === opt.value} tone="info"
              onClick={() => updateUrl({ window: opt.value, focus: null })}>{opt.label}</BackofficeFilterPill>
          ))}
          <form className="flex flex-wrap items-center gap-2" onSubmit={event => { event.preventDefault(); updateUrl({ site: siteIdInput.trim() || null, focus: null }); }}>
            <input type="text" value={siteIdInput} aria-label={t('admin.agent_feedback.site_filter_label')}
              onChange={event => setSiteIdInput(event.target.value)} placeholder={t('admin.agent_feedback.site_filter')}
              className="input h-9 min-w-0 w-44" />
            <button type="submit" className="btn btn-secondary btn-sm">{t('admin.agent_feedback.filter_action')}</button>
            {siteIdFilter ? <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setSiteIdInput(''); updateUrl({ site: null, focus: null }); }}>{t('common.clear_filters')}</button> : null}
          </form>
          {data ? <FeedbackHandoff key={JSON.stringify([scopeKey, focusedLabel])} siteId={siteIdFilter} windowHours={windowHours} label={focusedLabel} /> : null}
        </div>
        <div data-ui="feedback-scope" className="flex flex-wrap items-center gap-x-3 gap-y-1 break-all text-xs text-slate-600 dark:text-slate-300">
          <BackofficeStatusBadge status="read_only" label={t('admin.read_only', {}, 'Read-only')} />
          <span>{siteIdFilter ? `${t('admin.agent_feedback.site_filter')}: ${siteIdFilter}` : t('admin.agent_feedback.all_sites')}</span>
          {data ? <>
            <span>{t('admin.agent_feedback.compact_sample', { total: formatNumber(data.events), quality: formatNumber(data.quality) })}</span>
            {data.engineering > 0 ? <span>{t('admin.agent_feedback.engineering_samples', { count: formatNumber(data.engineering) })}</span> : null}
            {data.limited ? <strong>{t('admin.agent_feedback.limited_detail', { count: formatNumber(data.maxEvents) })}</strong> : null}
            {error && data.generatedAt ? <span>{t('common.updated_at')}: {formatDate(data.generatedAt)}</span> : null}
          </> : null}
        </div>
      </BackofficeSectionPanel>
      {error ? <BackofficeDiagnosticNotice message={error} staleDescription={data ? t('admin.agent_feedback.stale_notice') : undefined}
        retryLabel={t('common.retry')} onRetry={refresh} /> : null}
      {loading && !data ? <LoadingFallback /> : null}
      {data ? <BackofficeSectionPanel className="overflow-hidden p-0 md:p-0">
        <div className="px-4 py-3">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <h2 className="text-sm font-semibold" id="feedback-signals">{t('admin.agent_feedback.compact_signals')}</h2>
            {data.labels.length ? <span className="text-xs text-slate-600 dark:text-slate-300">{t('admin.agent_feedback.compact_tag_count')}</span> : null}
          </div>
          {sampleState && rows.length ? <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{sampleState}</p> : null}
          {focusedLabel && !focused ? <p className="mt-1 break-all text-sm">{t('admin.agent_feedback.focus_absent')} · {focusedLabel}</p> : null}
        </div>
        <table aria-labelledby="feedback-signals" className="w-full border-t border-slate-200 text-left text-sm dark:border-slate-800">
          <thead className="bg-slate-50 text-xs dark:bg-slate-900">
            <tr>
              <th scope="col" className="w-[32%] px-4 py-2">{t('admin.agent_feedback.compact_signal')}</th>
              <th scope="col" className="w-20 whitespace-nowrap px-4 py-2 text-right">{t('admin.agent_feedback.compact_count')}</th>
              <th scope="col" className="px-4 py-2">{t('admin.agent_feedback.compact_note')}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
            {rows.map(row => <tr key={row.id} className={focused?.id === row.id ? 'bg-blue-50 dark:bg-blue-950/30' : undefined}>
              <th scope="row" className="break-words px-4 py-2 font-medium">
                {row.selectable ? <button type="button" data-ui="feedback-quality-item" aria-pressed={focused?.id === row.id}
                  className="text-left underline-offset-2 hover:underline" onClick={() => updateUrl({ focus: focused?.id === row.id ? null : row.id })}>{row.label}</button> : row.label}
              </th>
              <td className="whitespace-nowrap px-4 py-2 text-right tabular-nums">{row.count}</td>
              <td className="px-4 py-2 text-slate-600 dark:text-slate-300">{row.note}</td>
            </tr>)}
            {!rows.length ? <tr><td colSpan={3} className="px-4 py-3 text-slate-600 dark:text-slate-300">
              {sampleState || t('admin.agent_feedback.compact_no_signals')}
            </td></tr> : null}
          </tbody>
        </table>
      </BackofficeSectionPanel> : null}
    </BackofficePageStack>
  );
}

export default function AdminAgentFeedbackPage() {
  return (
    <Suspense fallback={<LoadingFallback />}>
      <AgentFeedbackQualityDashboard />
    </Suspense>
  );
}
