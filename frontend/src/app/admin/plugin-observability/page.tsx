'use client';

import Link from 'next/link';
import { PluginHistory } from '@/features/admin/observability/PluginHistory';
import { pluginEventDisplay, pluginEventLabel } from '@/features/admin/observability/pluginEventLabels';
import { isKnownPluginError, pluginErrorLabel } from '@/features/admin/observability/pluginErrorLabels';

import { normalizeObservationWindow, type ObservationWindow } from '@/features/admin/observability/window';

import React, { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePathname, useSearchParams } from 'next/navigation';
import { AdminObservationWindow } from '@/components/admin/AdminObservationWindow';
import { AdminInspectorDrawer } from '@/components/admin/AdminInspectorDrawer';
import { AdminDataTableFrame } from '@/components/admin/AdminDataTableFrame';
import { LoadingFallback } from '@/components/ui/LoadingFallback';
import { useToast } from '@/components/ui/Toast';
import { useLocale } from '@/contexts/LocaleContext';
import {
  BackofficeEmptyState,
  BackofficeInfoHint,
  BackofficePageHeader,
  BackofficePageStack,
  BackofficeSectionPanel,
  BackofficeStackCard,
} from '@/components/backoffice/BackofficeScaffold';
import { BackofficeStatusBadge } from '@/components/backoffice/BackofficeStatusBadge';
import { BackofficeFilterPill } from '@/components/backoffice/BackofficeFilterPill';
import { BackofficeIdentifier } from '@/components/backoffice/BackofficeIdentifier';
import { BackofficeTag } from '@/components/backoffice/BackofficeTag';
import { AnalyticsBarChart, AnalyticsLineChart } from '@/components/ui/EChartsWrapper';
import { createApiClient } from '@/lib/api-client';
import { resolveUiErrorMessage } from '@/lib/errors';
import { formatDate, formatNumber as formatInteger } from '@/lib/utils';
import { AdminRefreshButton } from '@/components/admin/AdminIcon';

const pluginObservabilityClient = createApiClient({ idempotencyPrefix: 'plugin_observability' });

type PluginObservabilityTotals = {
  eventsTotal: number;
  okTotal: number;
  errorTotal: number;
  successRate: number;
  avgLatencyMs: number;
  lastSeenAt: string;
  activeSiteCount: number;
  activePluginCount: number;
};

type EventKindItem = {
  eventKind: string;
  eventsTotal: number;
  errorTotal: number;
  successRate: number;
  avgLatencyMs: number;
  lastSeenAt: string;
};

type PluginItem = {
  pluginSlug: string;
  eventsTotal: number;
  okTotal: number;
  errorTotal: number;
  successRate: number;
  avgLatencyMs: number;
  lastSeenAt: string;
  eventKinds: EventKindItem[];
};

type SiteItem = {
  siteId: string;
  siteName: string;
  siteUrl: string;
  eventsTotal: number;
  errorTotal: number;
  okTotal: number;
  successRate: number;
  avgLatencyMs: number;
  pluginCount: number;
  lastSeenAt: string;
  health: HealthSummary;
};

type ErrorItem = {
  siteId: string | null;
  pluginSlug: string;
  eventKind: string;
  errorCode: string;
  count: number;
  lastSeenAt: string;
};

type RecentErrorItem = {
  siteId: string;
  pluginSlug: string;
  eventKind: string;
  errorCode: string;
  status: string;
  abilityId: string;
  proposalId: string;
  route: string;
  receivedAt: string;
};

type TimelinePoint = {
  bucketStartAt: string;
  bucketEndAt: string;
  bucketHours: number;
  eventsTotal: number;
  okTotal: number;
  errorTotal: number;
  successRate: number;
  avgLatencyMs: number;
};

type HealthSummary = {
  status: string;
  score: number;
  summary: string;
  reasons: string[];
};

type AttentionItem = {
  attentionKey: string;
  severity: string;
  code: string;
  title: string;
  detail: string;
  suggestedAction: string;
  workflowStatus: string;
  siteId: string;
  pluginSlug: string;
  eventKind: string;
  errorCode: string;
  state: {
    mutedUntil: string;
    operatorNote: string;
    updatedAt: string;
  } | null;
};

type AttentionWorkflow = {
  active: number;
  acknowledged: number;
  muted: number;
  resolved: number;
  total: number;
  needsAttention: number;
};

type ObservabilityDigest = {
  periodLabel: string;
  windowHours: number;
  headline: string;
  bullets: string[];
  topPluginSlug: string;
  topErrorCode: string;
};

type PluginObservabilityData = {
  generatedAt: string;
  totals: PluginObservabilityTotals;
  health: HealthSummary;
  attention: AttentionItem[];
  attentionWorkflow: AttentionWorkflow;
  digest: ObservabilityDigest;
  plugins: PluginItem[];
  sites: SiteItem[];
  timeline: TimelinePoint[];
  errors: ErrorItem[];
  recentErrors: RecentErrorItem[];
  recentActivity: {
    eventId: string; eventKind: string; pluginSlug: string; receivedAt: string;
    status: string; siteId: string;
    run: { runId: string; status: string; startedAt: string; finishedAt: string; errorCode: string } | null;
  }[];
  window: {
    hours: number;
    startAt: string;
    endAt: string;
  };
};

function normalizePluginObservability(raw: any): PluginObservabilityData {
  const totals = raw?.totals ?? {};
  const window = raw?.window ?? {};
  const health = raw?.health ?? {};
  return {
    generatedAt: String(raw?.generated_at ?? ''),
    totals: {
      eventsTotal: Number(totals.events_total ?? 0),
      okTotal: Number(totals.ok_total ?? 0),
      errorTotal: Number(totals.error_total ?? 0),
      successRate: Number(totals.success_rate ?? 0),
      avgLatencyMs: Number(totals.avg_latency_ms ?? 0),
      lastSeenAt: String(totals.last_seen_at ?? ''),
      activeSiteCount: Number(totals.active_site_count ?? 0),
      activePluginCount: Number(totals.active_plugin_count ?? 0),
    },
    health: {
      status: String(health.status ?? 'inactive'),
      score: Number(health.score ?? 0),
      summary: String(health.summary ?? ''),
      reasons: Array.isArray(health.reasons) ? health.reasons.map((item: any) => String(item)) : [],
    },
    attention: Array.isArray(raw?.attention)
      ? raw.attention.map((item: any) => ({
          severity: String(item.severity ?? ''),
          code: String(item.code ?? ''),
          attentionKey: String(item.attention_key ?? ''),
          title: String(item.title ?? ''),
          detail: String(item.detail ?? ''),
          suggestedAction: String(item.suggested_action ?? ''),
          workflowStatus: String(item.workflow_status ?? 'active'),
          siteId: String(item.site_id ?? ''),
          pluginSlug: String(item.plugin_slug ?? ''),
          eventKind: String(item.event_kind ?? ''),
          errorCode: String(item.error_code ?? ''),
          state: item.state
            ? {
                mutedUntil: String(item.state.muted_until ?? ''),
                operatorNote: String(item.state.operator_note ?? ''),
                updatedAt: String(item.state.updated_at ?? ''),
              }
            : null,
        }))
      : [],
    attentionWorkflow: {
      active: Number(raw?.attention_workflow?.active ?? 0),
      acknowledged: Number(raw?.attention_workflow?.acknowledged ?? 0),
      muted: Number(raw?.attention_workflow?.muted ?? 0),
      resolved: Number(raw?.attention_workflow?.resolved ?? 0),
      total: Number(raw?.attention_workflow?.total ?? 0),
      needsAttention: Number(raw?.attention_workflow?.needs_attention ?? 0),
    },
    digest: {
      periodLabel: String(raw?.digest?.period_label ?? ''),
      windowHours: Number(raw?.digest?.window_hours ?? 0),
      headline: String(raw?.digest?.headline ?? ''),
      bullets: Array.isArray(raw?.digest?.bullets)
        ? raw.digest.bullets.map((item: any) => String(item))
        : [],
      topPluginSlug: String(raw?.digest?.top_plugin_slug ?? ''),
      topErrorCode: String(raw?.digest?.top_error_code ?? ''),
    },
    plugins: Array.isArray(raw?.plugins)
      ? raw.plugins.map((p: any) => ({
          pluginSlug: String(p.plugin_slug ?? ''),
          eventsTotal: Number(p.events_total ?? 0),
          okTotal: Number(p.ok_total ?? 0),
          errorTotal: Number(p.error_total ?? 0),
          successRate: Number(p.success_rate ?? 0),
          avgLatencyMs: Number(p.avg_latency_ms ?? 0),
          lastSeenAt: String(p.last_seen_at ?? ''),
          eventKinds: Array.isArray(p.event_kinds)
            ? p.event_kinds.map((ek: any) => ({
                eventKind: String(ek.event_kind ?? ''),
                eventsTotal: Number(ek.events_total ?? 0),
                errorTotal: Number(ek.error_total ?? 0),
                successRate: Number(ek.success_rate ?? 0),
                avgLatencyMs: Number(ek.avg_latency_ms ?? 0),
                lastSeenAt: String(ek.last_seen_at ?? ''),
              }))
            : [],
        }))
      : [],
    sites: Array.isArray(raw?.sites)
      ? raw.sites.map((s: any) => ({
          health: {
            status: String(s.health?.status ?? 'inactive'),
            score: Number(s.health?.score ?? 0),
            summary: String(s.health?.summary ?? ''),
            reasons: Array.isArray(s.health?.reasons) ? s.health.reasons.map((item: any) => String(item)) : [],
          },
          siteId: String(s.site_id ?? ''),
          siteName: String(s.site_name ?? ''),
          siteUrl: String(s.site_url ?? ''),
          eventsTotal: Number(s.events_total ?? 0),
          errorTotal: Number(s.error_total ?? 0),
          okTotal: Number(s.ok_total ?? 0),
          successRate: Number(s.success_rate ?? 0),
          avgLatencyMs: Number(s.avg_latency_ms ?? 0),
          pluginCount: Number(s.plugin_count ?? 0),
          lastSeenAt: String(s.last_seen_at ?? ''),
        }))
      : [],
    timeline: Array.isArray(raw?.timeline)
      ? raw.timeline.map((point: any) => ({
          bucketStartAt: String(point.bucket_start_at ?? ''),
          bucketEndAt: String(point.bucket_end_at ?? ''),
          bucketHours: Number(point.bucket_hours ?? 1),
          eventsTotal: Number(point.events_total ?? 0),
          okTotal: Number(point.ok_total ?? 0),
          errorTotal: Number(point.error_total ?? 0),
          successRate: Number(point.success_rate ?? 0),
          avgLatencyMs: Number(point.avg_latency_ms ?? 0),
        }))
      : [],
    errors: Array.isArray(raw?.errors)
      ? raw.errors.map((e: any) => ({
          siteId: e.site_id ?? null,
          pluginSlug: String(e.plugin_slug ?? ''),
          eventKind: String(e.event_kind ?? ''),
          errorCode: String(e.error_code ?? ''),
          count: Number(e.count ?? 0),
          lastSeenAt: String(e.last_seen_at ?? ''),
        }))
      : [],
    recentActivity: Array.isArray(raw?.recent_activity) ? raw.recent_activity.map((item: any) => ({
      eventId: String(item.event_id ?? ''), eventKind: String(item.event_kind ?? ''),
      pluginSlug: String(item.plugin_slug ?? ''), siteId: String(item.site_id ?? ''),
      status: String(item.status ?? ''), receivedAt: String(item.received_at ?? ''),
      run: item.run ? { runId: String(item.run.run_id ?? ''), status: String(item.run.status ?? ''),
        startedAt: String(item.run.started_at ?? ''), finishedAt: String(item.run.finished_at ?? ''),
        errorCode: String(item.run.error_code ?? '') } : null,
    })) : [],
    recentErrors: Array.isArray(raw?.recent_errors)
      ? raw.recent_errors.map((re: any) => ({
          siteId: String(re.site_id ?? ''),
          pluginSlug: String(re.plugin_slug ?? ''),
          eventKind: String(re.event_kind ?? ''),
          errorCode: String(re.error_code ?? ''),
          status: String(re.status ?? ''),
          abilityId: String(re.ability_id ?? ''),
          proposalId: String(re.proposal_id ?? ''),
          route: String(re.route ?? ''),
          receivedAt: String(re.received_at ?? ''),
        }))
      : [],
    window: {
      hours: Number(window.hours ?? 24),
      startAt: String(window.start_at ?? ''),
      endAt: String(window.end_at ?? ''),
    },
  };
}

type WindowOption = ObservationWindow;
type PluginFilter = string;
type AttentionWorkflowFilter = 'active' | 'acknowledged' | 'muted' | 'resolved' | 'all';
type AttentionSeverityFilter = 'all' | 'warning' | 'error';
type AttentionStateAction = 'acknowledge' | 'mute' | 'resolve' | 'clear';
type TranslationFn = (key: string, params?: Record<string, string>, fallback?: string) => string;


const PLUGIN_FILTER_OPTIONS: { value: PluginFilter; labelKey: string; fallback: string }[] = [
  { value: 'all', labelKey: 'admin.plugin_obs_filter_all', fallback: 'All plugins' },
  { value: 'npcink-abilities-toolkit', labelKey: 'admin.plugin_obs_filter_abilities', fallback: 'Abilities' },
  { value: 'npcink-governance-core', labelKey: 'admin.plugin_obs_filter_core', fallback: 'Core' },
  { value: 'npcink-ai-client-adapter', labelKey: 'admin.plugin_obs_filter_adapter', fallback: 'Adapter' },
  { value: 'npcink-cloud-addon', labelKey: 'admin.plugin_obs_filter_addon', fallback: 'Cloud Addon' },
];

const ATTENTION_WORKFLOW_OPTIONS: { value: AttentionWorkflowFilter; labelKey: string; fallback: string }[] = [
  { value: 'active', labelKey: 'admin.plugin_obs_workflow_active', fallback: 'Open' },
  { value: 'acknowledged', labelKey: 'admin.plugin_obs_workflow_acknowledged', fallback: 'Acknowledged' },
  { value: 'muted', labelKey: 'admin.plugin_obs_workflow_muted', fallback: 'Muted' },
  { value: 'resolved', labelKey: 'admin.plugin_obs_workflow_resolved', fallback: 'Resolved' },
  { value: 'all', labelKey: 'admin.plugin_obs_workflow_all', fallback: 'All states' },
];

const ATTENTION_SEVERITY_OPTIONS: { value: AttentionSeverityFilter; labelKey: string; fallback: string }[] = [
  { value: 'all', labelKey: 'admin.plugin_obs_severity_all', fallback: 'All severity' },
  { value: 'error', labelKey: 'admin.plugin_obs_severity_error', fallback: 'Error' },
  { value: 'warning', labelKey: 'admin.plugin_obs_severity_warning', fallback: 'Warning' },
];

function formatSuccessRate(rate: number): string {
  return `${(rate * 100).toFixed(1)}%`;
}

function successRateStatus(rate: number): string {
  if (rate >= 0.99) return 'success';
  if (rate >= 0.95) return 'warning';
  return 'error';
}

function attentionTone(severity: string): 'warning' | 'danger' | 'info' {
  if (severity === 'error') return 'danger';
  if (severity === 'warning') return 'warning';
  return 'info';
}

function timelineLabel(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  return `${date.getMonth() + 1}/${date.getDate()} ${String(date.getHours()).padStart(2, '0')}:00`;
}

function timestampValue(value: string): number {
  const timestamp = new Date(value).getTime();
  return Number.isFinite(timestamp) ? timestamp : 0;
}

type SiteSortKey = 'errors' | 'success' | 'events' | 'latency' | 'lastSeen';

function attentionCodeSuffix(code: string): string {
  return (
    code
      .trim()
      .toLowerCase()
      .replace(/^plugin_observability[._-]*/, '')
      .replace(/[^a-z0-9]+/g, '_')
      .replace(/^_+|_+$/g, '') || 'default'
  );
}

function missingPluginsFromDetail(detail: string): string {
  return detail.replace(/^Missing plugin telemetry:\s*/i, '').trim();
}

function attentionParams(t: TranslationFn, item: AttentionItem, locale: string): Record<string, string> {
  const fallback = t('common.not_available');
  return {
    site: item.siteId || fallback,
    plugin: pluginLabel(t, item.pluginSlug) || fallback,
    plugins: missingPluginsFromDetail(item.detail) || item.pluginSlug || fallback,
    eventKind: eventLabel(locale, item.eventKind) || fallback,
    errorCode: errorLabel(locale, item.errorCode) || fallback,
  };
}

function attentionCopy(
  t: TranslationFn,
  item: AttentionItem,
  field: 'title' | 'detail' | 'action',
  locale: string
): string {
  const params = attentionParams(t, item, locale);
  const suffix = attentionCodeSuffix(item.code);
  const defaultFallback =
    field === 'title'
      ? 'Watch item'
      : field === 'detail'
        ? 'Review this plugin observability signal against the related metadata.'
        : 'Review the linked metadata and local plugin logs.';
  const defaultCopy = t(`admin.plugin_obs_attention_${field}_default`, params, defaultFallback);
  return t(`admin.plugin_obs_attention_${field}_${suffix}`, params, defaultCopy);
}

function attentionActionLabel(t: TranslationFn, action: AttentionStateAction): string {
  return t(
    `admin.plugin_obs_action_${action}`,
    {},
    action === 'acknowledge'
      ? 'Acknowledge'
      : action === 'mute'
        ? 'Mute 24h'
        : action === 'resolve'
          ? 'Resolve'
          : 'Clear state'
  );
}

function errorKey(item: ErrorItem) { return JSON.stringify([item.siteId, item.pluginSlug, item.eventKind, item.errorCode]); }
type ErrorSummary = {
  key: string;
  reason: string | null;
  count: number;
  lastSeenAt: string;
  items: ErrorItem[];
};

function summarizeErrorGroups(errors: ErrorItem[]) {
  const scopes = new Map<string, {
    siteId: string | null;
    pluginSlug: string;
    rows: Map<string | null, ErrorSummary>;
  }>();
  for (const item of errors) {
    const scopeKey = JSON.stringify([item.siteId, item.pluginSlug]);
    let scope = scopes.get(scopeKey);
    if (!scope) {
      scope = { siteId: item.siteId, pluginSlug: item.pluginSlug, rows: new Map() };
      scopes.set(scopeKey, scope);
    }
    const code = item.errorCode.trim().toLowerCase();
    // Legacy spelling of the same rejection. Group for display only; never
    // rewrite the original group used for requests, copying or inspection.
    const reason = !isKnownPluginError(code) ? null : code === 'magick_ai_core_proposal_not_approved'
      ? 'npcink_governance_core_proposal_not_approved' : code;
    let row = scope.rows.get(reason);
    if (!row) {
      row = { key: JSON.stringify([scopeKey, reason]), reason, count: 0, lastSeenAt: '', items: [] };
      scope.rows.set(reason, row);
    }
    // The returned groups are disjoint report counts, not distinct runs.
    row.items.push(item);
    row.count += item.count;
    if (timestampValue(item.lastSeenAt) > timestampValue(row.lastSeenAt)) row.lastSeenAt = item.lastSeenAt;
  }
  return Array.from(scopes, ([key, { siteId, pluginSlug, rows }]) => ({
    key, siteId, pluginSlug,
    rows: Array.from(rows.values()).sort((a, b) => b.count - a.count || timestampValue(b.lastSeenAt) - timestampValue(a.lastSeenAt)),
  }));
}

function pluginLabel(t: TranslationFn, slug: string) {
  const option = PLUGIN_FILTER_OPTIONS.find(item => item.value === slug);
  return option ? t(option.labelKey) : t('admin.plugin_obs_other_plugin');
}
function eventLabel(locale: string, code: string) {
  return pluginEventLabel(code, locale);
}
function errorLabel(locale: string, code: string) {
  return pluginErrorLabel(code, locale);
}
function healthReason(t: TranslationFn, code: string) {
  const known: Record<string, string> = {"plugin_observability.error_rate_high": "admin.plugin_obs_health_map_0", "plugin_observability.error_rate_elevated": "admin.plugin_obs_health_map_1", "plugin_observability.latency_high": "admin.plugin_obs_health_map_2", "plugin_observability.reporting_stale": "admin.plugin_obs_health_map_3", "plugin_observability.inactive": "admin.plugin_obs_health_map_4"};
  return t(known[code] || 'admin.plugin_obs_health_other');
}

function normalizeWindowOption(value: string | null): WindowOption {
  return normalizeObservationWindow(value, 24, 'plugin');
}

function normalizePluginFilter(value: string | null): PluginFilter {
  return value?.trim() || 'all';
}

function AdminPluginObservabilityContent() {
  const { t, locale } = useLocale();
  const c = (zh: string, en: string) => locale === 'zh-CN' ? zh : en;
  const activityStatus = (status: string) => ({
    ok: c('成功', 'Succeeded'), succeeded: c('成功', 'Succeeded'),
    error: c('失败', 'Failed'), failed: c('失败', 'Failed'),
    warning: c('需关注', 'Warning'), running: c('运行中', 'Running'),
    queued: c('排队中', 'Queued'), canceled: c('已取消', 'Canceled'),
  })[status] || c('其他状态', 'Other status');
  const toast = useToast();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const windowHours = normalizeWindowOption(searchParams.get('window'));
  const pluginFilter = normalizePluginFilter(searchParams.get('plugin'));
  const siteIdFilter = searchParams.get('site') || '';
  const activityCategory = ['activity', 'status'].includes(searchParams.get('activity') || '') ? searchParams.get('activity')! : 'all';
  const focusedAttentionKey = searchParams.get('focus') || '';
  const [data, setData] = useState<PluginObservabilityData | null>(null);
  const [error, setError] = useState('');
  const [siteIdInput, setSiteIdInput] = useState(siteIdFilter);
  const [loading, setLoading] = useState(true);
  const [moreOpen, setMoreOpen] = useState(false);
  const [recentExpanded, setRecentExpanded] = useState(false);
  const [recentSampleOpen, setRecentSampleOpen] = useState(false);
  const [issueSelection, setIssueSelection] = useState<{ summaryKey: string; memberKey?: string } | null>(null);
  const [inspectedSite, setInspectedSite] = useState<string | null>(null);
  const [siteSort, setSiteSort] = useState<SiteSortKey>('errors');
  const [attentionWorkflowFilter, setAttentionWorkflowFilter] =
    useState<AttentionWorkflowFilter>('active');
  const [attentionSeverityFilter, setAttentionSeverityFilter] =
    useState<AttentionSeverityFilter>('all');
  const [attentionCodeFilter, setAttentionCodeFilter] = useState('all');
  const [attentionActionKey, setAttentionActionKey] = useState('');
  const requestSequenceRef = useRef(0);
  const requestAbortRef = useRef<AbortController | null>(null);

  const updateUrl = useCallback((updates: {
    window?: WindowOption | null;
    plugin?: PluginFilter | null;
    site?: string | null;
    focus?: string | null;
    activity?: string | null;
  }) => {
    // The time control writes to history before this render's search params catch up.
    const params = new URLSearchParams(window.location.search);
    Object.entries(updates).forEach(([key, value]) => {
      if (value && !(key === 'window' && value === 24) && !(key === 'plugin' && value === 'all')) params.set(key, String(value));
      else params.delete(key);
    });
    const query = params.toString();
    window.history.replaceState(null, '', query ? `${pathname}?${query}` : pathname);
  }, [pathname]);

  const loadData = useCallback(async (refresh = false) => {
    requestAbortRef.current?.abort();
    const sequence = ++requestSequenceRef.current;
    const controller = new AbortController();
    requestAbortRef.current = controller;
    setLoading(true);
    if (!refresh) { setData(null); setIssueSelection(null); setInspectedSite(null); setRecentExpanded(false); }
    setError('');
    try {
      const params = new URLSearchParams({ window_hours: String(windowHours) });
      if (pluginFilter !== 'all') params.set('plugin_slug', pluginFilter);
      if (siteIdFilter) params.set('site_id', siteIdFilter);
      params.set('activity_category', activityCategory);
      const response = await pluginObservabilityClient.request<unknown>(
        `/api/admin/plugin-observability?${params.toString()}`,
        { signal: controller.signal }
      );
      if (sequence !== requestSequenceRef.current) return;
      setData(normalizePluginObservability(response.data));
    } catch (err) {
      if (sequence !== requestSequenceRef.current) return;
      setError(resolveUiErrorMessage(err, t('error.failed_load')));
    } finally {
      if (sequence === requestSequenceRef.current) {
        requestAbortRef.current = null;
        setLoading(false);
      }
    }
  }, [windowHours, pluginFilter, siteIdFilter, activityCategory, t]);

  useEffect(() => {
    void loadData();
    return () => {
      requestSequenceRef.current += 1;
      requestAbortRef.current?.abort();
    };
  }, [loadData]);

  useEffect(() => {
    setSiteIdInput(siteIdFilter);
  }, [siteIdFilter]);

  const handleSiteIdSubmit = () => {
    updateUrl({ site: siteIdInput.trim() || null, focus: null });
  };

  const handleSiteIdKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter') handleSiteIdSubmit();
  };

  const handleAttentionStateAction = useCallback(
    async (item: AttentionItem, action: AttentionStateAction) => {
      if (!item.attentionKey) return;
      setAttentionActionKey(`${item.attentionKey}-${action}`);
      try {
        await pluginObservabilityClient.request<unknown>('/api/admin/plugin-observability/attention-state', {
          method: 'POST',
          body: {
            attention_key: item.attentionKey,
            attention_code: item.code,
            action,
            site_id: item.siteId,
            plugin_slug: item.pluginSlug,
            event_kind: item.eventKind,
            error_code: item.errorCode,
            mute_hours: 24,
          },
        });
        await loadData();
        toast.success(
          t('admin.plugin_obs_attention_state_updated', {}, 'Watch item state updated.'),
          t('common.success')
        );
      } catch (err) {
        const message = resolveUiErrorMessage(err, t('error.failed_load'));
        setError(message);
      } finally {
        setAttentionActionKey('');
      }
    },
    [loadData, t, toast]
  );

  const timelineData = useMemo(
    () =>
      (data?.timeline || []).map((point) => ({
        label: timelineLabel(point.bucketStartAt),
        value: point.eventsTotal,
        secondaryValue: point.errorTotal,
      })),
    [data]
  );

  const pluginErrorData = useMemo(
    () =>
      (data?.plugins || []).map((plugin) => ({
        label: pluginLabel(t, plugin.pluginSlug),
        value: plugin.errorTotal,
        color: plugin.errorTotal > 0 ? '#f59e0b' : '#22c55e',
      })),
    [data, t]
  );

  const pluginVolumeData = useMemo(
    () =>
      (data?.plugins || []).map((plugin) => ({
        label: pluginLabel(t, plugin.pluginSlug),
        value: plugin.eventsTotal,
        color: plugin.errorTotal > 0 ? '#f59e0b' : '#2563eb',
      })),
    [data, t]
  );

  const hasPluginErrors = pluginErrorData.some((item) => item.value > 0);

  const attentionCodeOptions = useMemo(() => {
    const codes = new Set((data?.attention || []).map((item) => item.code).filter(Boolean));
    return ['all', ...Array.from(codes).sort()];
  }, [data]);

  const filteredAttention = useMemo(() => {
    return (data?.attention || []).filter((item) => {
      if (
        attentionWorkflowFilter !== 'all' &&
        item.workflowStatus !== attentionWorkflowFilter
      ) {
        return false;
      }
      if (attentionSeverityFilter !== 'all' && item.severity !== attentionSeverityFilter) {
        return false;
      }
      if (attentionCodeFilter !== 'all' && item.code !== attentionCodeFilter) {
        return false;
      }
      return true;
    });
  }, [attentionCodeFilter, attentionSeverityFilter, attentionWorkflowFilter, data]);
  const selectedAttention = filteredAttention.find((item) => item.attentionKey === focusedAttentionKey)
    || null;

  const sortedSites = useMemo(() => {
    const sites = [...(data?.sites || [])];
    return sites.sort((a, b) => {
      if (siteSort === 'success') return a.successRate - b.successRate;
      if (siteSort === 'events') return b.eventsTotal - a.eventsTotal;
      if (siteSort === 'latency') return b.avgLatencyMs - a.avgLatencyMs;
      if (siteSort === 'lastSeen') {
        return timestampValue(b.lastSeenAt) - timestampValue(a.lastSeenAt);
      }
      return b.errorTotal - a.errorTotal || a.successRate - b.successRate;
    });
  }, [data, siteSort]);

  const errors = data?.errors || [];
  const groupedErrorsBySite = new Map<string, number>();
  let groupedErrorsTotal = 0;
  for (const item of errors) {
    groupedErrorsTotal += item.count;
    const siteKey = item.siteId || '';
    groupedErrorsBySite.set(siteKey, (groupedErrorsBySite.get(siteKey) || 0) + item.count);
  }
  const siteSignals = (data?.sites || []).flatMap(site => {
    const grouped = groupedErrorsBySite.get(site.siteId) || 0;
    const ungrouped = Math.max(0, site.errorTotal - grouped);
    // Do not list the same failures again as a site signal. Independent clues
    // (for example delayed reports or high latency) still need a visible row.
    const reasons = site.health.reasons.filter(reason =>
      reason !== 'plugin_observability.error_rate_elevated' &&
      !(grouped > 0 && ungrouped === 0 && reason === 'plugin_observability.error_rate_high')
    );
    return ungrouped || reasons.length ? [{ site, ungrouped, reasons }] : [];
  }).sort((a, b) => b.ungrouped - a.ungrouped);
  const recordsQuery = new URLSearchParams({ group: 'plugins', window: String(windowHours), records: 'all', from: 'plugin-observability' });
  if (pluginFilter !== 'all') recordsQuery.set('plugin', pluginFilter);
  if (siteIdFilter) recordsQuery.set('site', siteIdFilter);
  const partialErrors = data && errors.length > 0 && groupedErrorsTotal < data.totals.errorTotal;

  const extraPlugins = Array.from(new Set([pluginFilter, ...(data?.plugins.map(plugin => plugin.pluginSlug) || [])])).filter(slug => !PLUGIN_FILTER_OPTIONS.some(option => option.value === slug));
  const siteName = (id: string | null) => data?.sites.find((site) => site.siteId === id)?.siteName || id || t('admin.plugin_obs_unknown_site');
  const scopes = summarizeErrorGroups(errors);
  const summaryTitle = (summary: ErrorSummary) => summary.reason
    ? errorLabel(locale, summary.reason)
    : c('未归类错误', 'Unclassified errors');
  const selectedScope = scopes.find(scope => scope.rows.some(row => row.key === issueSelection?.summaryKey));
  const selectedSummary = selectedScope?.rows.find(row => row.key === issueSelection?.summaryKey);
  const selectedIssue = selectedSummary?.items.length === 1 ? selectedSummary.items[0]
    : selectedSummary?.items.find(item => errorKey(item) === issueSelection?.memberKey);
  const scopePlugin = (slug: string) => PLUGIN_FILTER_OPTIONS.some(option => option.value === slug)
    ? pluginLabel(t, slug) : slug || t('admin.plugin_obs_other_plugin');
  const siteIdsByName = new Map<string, Set<string | null>>();
  for (const id of [...scopes.map(scope => scope.siteId), ...siteSignals.map(({site}) => site.siteId)]) {
    const name = siteName(id);
    const ids = siteIdsByName.get(name) || new Set();
    ids.add(id);
    siteIdsByName.set(name, ids);
  }
  const scopeSite = (id: string | null) => {
    const name = siteName(id);
    return id && (siteIdsByName.get(name)?.size || 0) > 1 ? `${name} (${id})` : name;
  };
  const siteDetails = inspectedSite ? data?.sites.find((site) => site.siteId === inspectedSite) : undefined;
  const recent = (data?.recentErrors || []).filter((item) => selectedIssue
    ? item.siteId === selectedIssue.siteId && item.pluginSlug === selectedIssue.pluginSlug && item.eventKind === selectedIssue.eventKind && item.errorCode === selectedIssue.errorCode
    : item.siteId === inspectedSite);
  const copyEvidence = async () => {
    if (!selectedIssue) return;
    try {
      await navigator.clipboard.writeText(JSON.stringify({ window: data?.window, problem: selectedIssue, sampleScope: "global_latest_10_filtered_not_complete", recentErrors: recent }, null, 2));
      toast.success(t('admin.plugin_obs_copied'));
    } catch { toast.error(t('admin.plugin_obs_copy_failed')); }
  };
  const signalCell = 'px-3 py-2 text-left text-sm';
  const signalAction = 'btn btn-ghost btn-sm sm:whitespace-nowrap';
  const cellClass = 'px-4 py-3 text-left text-sm';
  const closeLabel = t('common.close', {}, 'Close');

  return (
    <BackofficePageStack spacing="compact">
      <BackofficePageHeader density="compact" descriptionDisplay="hint" title={t('admin.plugin_observability_title')} description={t('admin.plugin_obs_intro')}
        toolbarControls={<AdminObservationWindow defaultHours={24} />}
        freshness={data?.generatedAt ? `${t('common.updated_at')}: ${formatDate(data.generatedAt)}` : undefined}
        secondaryAction={<div className="flex gap-2"><button className="btn btn-secondary btn-sm" onClick={() => setMoreOpen(true)}>{t('admin.plugin_obs_more')}{data ? ` · ${data.attentionWorkflow.needsAttention}` : ''}</button><AdminRefreshButton label={t('common.refresh')} loading={loading} disabled={loading} onClick={() => void loadData(true)} /></div>}
        scope={data ? <div data-ui="plugin-obs-header-disclaimer" className="space-y-1 text-sm text-slate-700 dark:text-slate-200">
          {data.totals.eventsTotal === 0 ? <p>{t('admin.plugin_obs_no_records')}</p> : (
            <p className="flex flex-wrap gap-x-3 gap-y-1">
              <span className={data.totals.errorTotal > 0 ? 'font-semibold text-amber-700 dark:text-amber-300' : undefined}>
                {c(`${formatInteger(data.totals.errorTotal)} 条失败上报`, `${formatInteger(data.totals.errorTotal)} failed reports`)}
              </span>
              <span>{c(`共 ${formatInteger(data.totals.eventsTotal)} 条上报`, `${formatInteger(data.totals.eventsTotal)} reports total`)}</span>
              {data.totals.errorTotal === 0 ? <span>{t('admin.plugin_obs_no_errors')}</span> : <span>{c('恢复情况待核对。', 'Recovery not verified.')}</span>}
            </p>
          )}
          {siteIdInput !== siteIdFilter || (siteIdFilter && siteName(siteIdFilter) !== siteIdFilter) ? (
            <p className="text-xs">{c('当前站点', 'Applied site')}: {siteIdFilter ? siteName(siteIdFilter) : t('admin.plugin_obs_all_sites')}</p>
          ) : null}
        </div> : null}>
        <div data-ui="plugin-obs-header-filters" className="flex flex-wrap items-center gap-3">
        <label className="inline-flex items-center gap-2 text-sm">{t('admin.plugin_obs_plugin')}<select className="input w-auto" aria-label={t('admin.plugin_obs_plugin')} value={pluginFilter} onChange={event => updateUrl({plugin: event.target.value as PluginFilter, focus: null})}>{PLUGIN_FILTER_OPTIONS.map(opt => <option key={opt.value} value={opt.value}>{t(opt.labelKey)}</option>)}{extraPlugins.map(slug => <option key={slug} value={slug}>{pluginLabel(t, slug)} · {slug}</option>)}</select></label>
        <label className="inline-flex items-center gap-2 text-sm">{t('admin.plugin_obs_site')}<input list="plugin-sites" className="input w-auto" aria-label={t('admin.plugin_obs_site_filter')} value={siteIdInput} onChange={event => setSiteIdInput(event.target.value)} onKeyDown={handleSiteIdKeyDown} placeholder={t('admin.plugin_obs_all_sites')} /><datalist id="plugin-sites">{data?.sites.map(site => <option key={site.siteId} value={site.siteId}>{site.siteName || site.siteId}</option>)}</datalist></label>
        <button className="btn btn-secondary btn-sm" onClick={handleSiteIdSubmit}>{t('common.apply')}</button>
        {siteIdFilter || pluginFilter !== 'all' ? <button className="btn btn-ghost btn-sm" onClick={() => {setSiteIdInput(''); updateUrl({site: null, plugin: null, focus: null});}}>{t('admin.plugin_obs_reset')}</button> : null}
        <Link className="whitespace-nowrap py-1 text-sm text-blue-700 underline dark:text-blue-400" href={`/admin/usage-statistics?${recordsQuery}`}>
          {c('查看完整插件记录', 'View all retained plugin records')}
        </Link>
        </div>
      </BackofficePageHeader>
      {error ? <div role="alert" className="text-sm text-rose-700">{t('error.failed_load')}<details><summary className="cursor-pointer">{t('admin.plugin_obs_raw')}</summary>{error}</details>{data ? <p>{t('admin.plugin_obs_stale_notice')}</p> : null}</div> : null}
      {loading && !data ? <LoadingFallback /> : null}
      {data && (data.totals.errorTotal > 0 || siteSignals.length > 0) ? (
        <AdminDataTableFrame
          title={<span className="inline-flex items-center gap-1.5">{c('异常线索', 'Issues to check')}<BackofficeInfoHint detail={t('admin.plugin_obs_group_note')} /></span>}
          dataUi="plugin-problems"
          density="compact"
          placement="adjacent"
        >
          {data.totals.errorTotal > 0 && !errors.length ? (
            <p className="px-3 py-2 text-sm text-amber-700 dark:text-amber-300">{t('admin.plugin_obs_missing_breakdown')}</p>
          ) : null}
          {partialErrors ? (
            <p data-ui="plugin-problems-sample-limit" className="px-3 py-2 text-xs text-amber-700 dark:text-amber-300">
              {c(`仅 ${formatInteger(groupedErrorsTotal)} / ${formatInteger(data.totals.errorTotal)} 条失败上报有分组明细。`, `Group details cover ${formatInteger(groupedErrorsTotal)} of ${formatInteger(data.totals.errorTotal)} failed reports.`)}
            </p>
          ) : null}
          {errors.length || siteSignals.length ? (
            <table className="w-full" data-ui="plugin-signal-table">
              <thead>
                <tr className="border-t border-slate-100 dark:border-slate-800">
                  <th scope="col" className={`${signalCell} w-[31%]`}>{c('站点 / 插件', 'Site / plugin')}</th>
                  <th scope="col" className={`${signalCell} w-[33%]`}>{c('问题', 'Issue')}</th>
                  <th scope="col" className={`${signalCell} sm:whitespace-nowrap tabular-nums`}>{c('失败上报', 'Failed reports')}</th>
                  <th scope="col" className={`${signalCell} sm:whitespace-nowrap`}>{t('admin.plugin_obs_col_last_report')}</th>
                  <th scope="col" className={signalCell}><span className="sr-only">{t('admin.plugin_obs_col_action')}</span></th>
                </tr>
              </thead>
              {scopes.map(scope => (
                <tbody key={scope.key} data-ui="plugin-error-scope" className="border-t border-slate-200 dark:border-slate-700">
                  {scope.rows.map((summary, index) => (
                    <tr key={summary.key} data-ui="plugin-error-group" className={index > 0 ? 'border-t border-slate-100 dark:border-slate-800' : undefined}>
                      {index === 0 ? (
                        <th scope="rowgroup" rowSpan={scope.rows.length} className={`${signalCell} align-top font-medium [overflow-wrap:anywhere]`}>
                          <span className="block">{scopeSite(scope.siteId)}</span>
                          <span className="block text-xs font-normal text-slate-500 dark:text-slate-400">{scopePlugin(scope.pluginSlug)}</span>
                        </th>
                      ) : null}
                      <td className={`${signalCell} font-medium [overflow-wrap:anywhere]`} data-ui="plugin-problem-error-title">{summaryTitle(summary)}</td>
                      <td className={`${signalCell} tabular-nums`} data-ui="plugin-error-count">{formatInteger(summary.count)}</td>
                      <td className={`${signalCell} sm:whitespace-nowrap tabular-nums`} data-ui="plugin-error-last-seen">
                        {summary.lastSeenAt ? <time dateTime={summary.lastSeenAt}>{formatDate(summary.lastSeenAt)}</time> : '—'}
                      </td>
                      <td className={signalCell}><button className={signalAction} aria-haspopup="dialog" onClick={() => setIssueSelection({ summaryKey: summary.key })}>{t('admin.plugin_obs_inspect')}</button></td>
                    </tr>
                  ))}
                </tbody>
              ))}
              <tbody>
                {siteSignals.map(({ site, ungrouped, reasons }) => (
                  <tr key={`site:${site.siteId}`} data-ui="plugin-site-signal" className="border-t border-slate-200 dark:border-slate-700">
                    <td className={`${signalCell} font-medium [overflow-wrap:anywhere]`}>{scopeSite(site.siteId)}</td>
                    <td className={signalCell}>
                      {reasons.length ? <p className="font-medium">{reasons.map(reason => healthReason(t, reason)).join(' · ')}</p> : null}
                      {ungrouped > 0 ? <p className={reasons.length ? 'text-xs text-slate-500 dark:text-slate-400' : 'font-medium'}>{c('有失败上报未分组', 'Ungrouped failed reports')}</p> : null}
                    </td>
                    <td className={`${signalCell} tabular-nums`}>{ungrouped > 0 ? formatInteger(ungrouped) : '—'}</td>
                    <td className={`${signalCell} sm:whitespace-nowrap tabular-nums`}>{site.lastSeenAt ? formatDate(site.lastSeenAt) : '—'}</td>
                    <td className={signalCell}>{site.siteId ? <button className={signalAction} aria-haspopup="dialog" onClick={() => setInspectedSite(site.siteId)}>{t('admin.plugin_obs_view_records')}</button> : null}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : null}
        </AdminDataTableFrame>
      ) : null}
      {data ? <div className="flex flex-wrap gap-x-5 gap-y-1 px-1 text-sm">
        {sortedSites.length ? (
          <details className="py-1 open:w-full">
            <summary className="cursor-pointer text-slate-600 dark:text-slate-300">{c('全部上报站点', 'All reporting sites')}</summary>
            <AdminDataTableFrame title={t('admin.plugin_obs_site_overview')} resultLabel={t('admin.plugin_obs_site_count', { count: formatInteger(sortedSites.length) }, '{{count}} sites')} dataUi="plugin-sites" density="compact" headerActions={<select aria-label={t('admin.plugin_obs_sort')} className="input w-auto" value={siteSort} onChange={e => setSiteSort(e.target.value as SiteSortKey)}><option value="errors">{t('admin.plugin_obs_sort_errors')}</option><option value="lastSeen">{t('admin.plugin_obs_sort_recent')}</option><option value="events">{t('admin.plugin_obs_record_count')}</option></select>}>
              <table className="w-full"><thead><tr>{['site','clue','records','errors','last_report','action'].map(key => <th scope="col" className={signalCell} key={key}>{t(`admin.plugin_obs_col_${key}`)}</th>)}</tr></thead><tbody>{sortedSites.map(site => <tr className="border-t border-slate-100 dark:border-slate-800" key={site.siteId}><td className={`${signalCell} [overflow-wrap:anywhere]`}>{siteName(site.siteId)}</td><td className={signalCell}>{site.health.reasons.length ? site.health.reasons.map(reason => healthReason(t, reason)).join(' · ') : site.errorTotal > 0 ? t('admin.plugin_obs_has_errors') : t('admin.plugin_obs_zero_errors')}</td><td className={signalCell}>{site.eventsTotal}</td><td className={signalCell}>{site.errorTotal}</td><td className={signalCell}>{site.lastSeenAt ? formatDate(site.lastSeenAt) : '—'}</td><td className={signalCell}>{site.siteId ? <button className={signalAction} aria-haspopup="dialog" onClick={() => setInspectedSite(site.siteId)}>{t('admin.plugin_obs_view_records')}</button> : null}</td></tr>)}</tbody></table>
            </AdminDataTableFrame>
          </details>
        ) : null}
        <details data-ui="plugin-recent-sample" open={recentSampleOpen} onToggle={event => setRecentSampleOpen(event.currentTarget.open)} className="py-1 open:w-full">
          <summary className="cursor-pointer text-slate-600 dark:text-slate-300">{c('近期上报样本与关联运行', 'Recent report sample and linked runs')}</summary>
          <AdminDataTableFrame dataUi="plugin-recent-activity" title={<span className="inline-flex items-center gap-1.5">{c('近期上报', 'Recent reports')}<span data-ui="plugin-recent-meta"><span data-ui="plugin-unlinked-note"><BackofficeInfoHint detail={`${c('按收到上报的时间排列，非实际运行时间', 'Ordered by report receipt, not execution time')} · ${c('时区', 'Timezone')} ${Intl.DateTimeFormat().resolvedOptions().timeZone}${data.recentActivity.some(item => !item.run) ? ` · ${c('未关联运行不代表调用失败，部分事件只是状态上报。', 'An unlinked run does not imply failure; some events only report state.')}` : ''}`} /></span></span></span>} resultLabel={`${Math.min(data.recentActivity.length, recentExpanded ? 50 : 5)} / ${data.recentActivity.length}`} density="compact" headerActions={<select aria-label={c('近期事件类别', 'Recent event category')} className="input w-auto" value={activityCategory} onChange={e => updateUrl({ activity: e.target.value === 'all' ? null : e.target.value })}><option value="all">{c('全部事件', 'All events')}</option><option value="activity">{c('任务与反馈等事件', 'Activity and feedback')}</option><option value="status">{c('连接与状态上报', 'Connection and status')}</option></select>}>
            {data.recentActivity.length ? (
            <div id="plugin-recent-records" className="overflow-x-auto">
            <table className="w-full" data-ui="plugin-recent-table">
              <thead>
                <tr>
                  <th className={cellClass} scope="col">{c('结果', 'Result')}</th>
                  <th className={cellClass} scope="col">{c('事件', 'Event')}</th>
                  <th className={cellClass} scope="col">{c('插件', 'Plugin')}</th>
                  <th className={cellClass} scope="col">{c('站点', 'Site')}</th>
                  <th className={cellClass} scope="col">{c('收到上报', 'Report received')}</th>
                  <th className={cellClass} scope="col">{c('操作', 'Action')}</th>
                </tr>
              </thead>
              <tbody>
                {data.recentActivity.slice(0, recentExpanded ? 50 : 5).map((item, index) => {
                  const event = pluginEventDisplay(item.eventKind, locale);
                  return (
                <tr data-ui="plugin-recent-record" key={`${item.eventId}-${index}`} className="border-t border-slate-100 dark:border-slate-800">
                  <td className={cellClass}>{activityStatus(item.status)}</td>
                  <td className={cellClass}>
                    <p className="font-medium" data-ui="plugin-recent-event-title">{event.title}</p>
                    {event.kind ? <p className="mt-1 break-all font-mono text-xs text-slate-500 dark:text-slate-400" data-ui="plugin-recent-event-kind">{event.kind}</p> : null}
                  </td>
                  <td className={cellClass}>{pluginLabel(t, item.pluginSlug)}</td>
                  <td className={cellClass}>{siteName(item.siteId)}</td>
                  <td className={cellClass}>{item.receivedAt ? formatDate(item.receivedAt) : '—'}</td>
                  <td className={cellClass}>
                    {item.run ? <div data-ui="linked-run">
                      <p className="flex flex-wrap items-center gap-3"><span>{c('运行状态', 'Run status')}: {activityStatus(item.run.status)}</span><Link className="text-blue-700 underline dark:text-blue-300" href={`/admin/troubleshooting?window=${windowHours}&site=${encodeURIComponent(item.siteId || '')}&run_id=${encodeURIComponent(item.run.runId)}`}>{c('查看此运行', 'Inspect this run')}</Link></p>
                      <details className="mt-1 text-xs text-slate-500"><summary className="cursor-pointer">{c('运行详情', 'Run details')}</summary>
                      <dl className="space-y-1 py-2">
                        <dt>{c('实际开始', 'Execution started')}</dt><dd>{formatDate(item.run.startedAt) || '—'}</dd>
                        <dt>{c('实际完成', 'Execution finished')}</dt><dd>{formatDate(item.run.finishedAt) || '—'}</dd>
                        <dt>{c('运行编号', 'Run ID')}</dt><dd className="break-all"><code>{item.run.runId}</code></dd>
                        {item.run.errorCode ? <><dt>{c('错误代码', 'Error code')}</dt><dd>{item.run.errorCode}</dd></> : null}
                      </dl></details>
                    </div> : null}
                  </td>
                </tr>
                  );
                })}
              </tbody>
            </table>
            </div>
            ) : <p className="p-3 text-sm">{c('所选范围暂无近期上报。', 'No recent reports in this scope.')}</p>}
            <div className="flex flex-wrap items-center gap-3 border-t border-slate-200 p-3 dark:border-slate-800">
              {data.recentActivity.length > 5 ? <button type="button" className="btn btn-ghost btn-sm" aria-expanded={recentExpanded} aria-controls="plugin-recent-records" onClick={() => setRecentExpanded(expanded => !expanded)}>{recentExpanded ? c('收起为最近 5 条', 'Show latest 5') : `${c('展开本次返回的全部记录', 'Show all returned reports')} (${data.recentActivity.length})`}</button> : null}
              <details><summary className="cursor-pointer text-xs text-slate-500 dark:text-slate-400">{c('上报时间说明', 'About report timing')}</summary><p className="mt-2 max-w-2xl text-xs text-slate-500 dark:text-slate-400">{t('admin.plugin_obs_receipt_time_note')}</p></details>
            </div>
          </AdminDataTableFrame>
        </details>
        <details className="py-1 open:w-full"><summary className="cursor-pointer text-slate-600 dark:text-slate-300">{t('admin.plugin_obs_trend')}</summary><p className="my-3 text-xs text-slate-500">{t('admin.plugin_obs_count_note')} {t('admin.plugin_obs_receipt_time_note')} ({Intl.DateTimeFormat().resolvedOptions().timeZone})</p>{data.timeline.length ? <AnalyticsLineChart data={timelineData} height={240} primarySeriesName={t('admin.plugin_obs_record_count')} secondarySeriesName={t('admin.plugin_obs_error_records')} /> : <p>{t('admin.plugin_obs_no_trend')}</p>}</details>
      </div> : null}
      <AdminInspectorDrawer open={Boolean(selectedSummary || siteDetails)} title={selectedSummary ? summaryTitle(selectedSummary) : siteName(inspectedSite)} titleId="plugin-problem-title" closeLabel={closeLabel} onClose={() => {setIssueSelection(null);setInspectedSite(null);}}>
        <div className="space-y-5 text-sm">
          {selectedSummary && selectedScope ? (
            <div className="space-y-2">
              <p>{scopeSite(selectedScope.siteId)} · {scopePlugin(selectedScope.pluginSlug)}</p>
              {selectedSummary.items.length > 1 ? (
                <label className="block space-y-1">
                  <span>{c('选择原始分组', 'Original error group')}</span>
                  <select className="input w-full" value={selectedIssue ? errorKey(selectedIssue) : ''} onChange={event => setIssueSelection({ summaryKey: selectedSummary.key, memberKey: event.target.value })}>
                    <option value="">{c('选择后查看该组记录', 'Choose a group to view its records')}</option>
                    {selectedSummary.items.map((item, index) => (
                      <option key={errorKey(item)} value={errorKey(item)}>
                        {`${index + 1}. ${eventLabel(locale, item.eventKind)} · ${c(`${formatInteger(item.count)} 条失败上报`, `${formatInteger(item.count)} failed reports`)}`}
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
            </div>
          ) : null}
          {selectedIssue ? <>{selectedSummary?.items.length === 1 ? <p>{eventLabel(locale, selectedIssue.eventKind)} · {c(`${formatInteger(selectedIssue.count)} 条失败上报`, `${formatInteger(selectedIssue.count)} failed reports`)}</p> : null}<h3 className="font-semibold">{t('admin.plugin_obs_known')}</h3><p>{t('admin.plugin_obs_unknown_cause')}</p><h3 className="font-semibold">{t('admin.plugin_obs_next')}</h3><ol className="list-decimal space-y-2 pl-5"><li>{t('admin.plugin_obs_step_records')}</li><li>{t('admin.plugin_obs_step_logs')}</li></ol><button className="btn btn-ghost btn-sm" onClick={() => void copyEvidence()}>{t('admin.plugin_obs_copy')}</button></> : null}
          {siteDetails ? <div className="space-y-1">
            <p>{t('admin.plugin_obs_site_summary', {records: String(siteDetails.eventsTotal), errors: String(siteDetails.errorTotal)})}</p>
            {siteDetails.health.reasons.length ? <p>{siteDetails.health.reasons.map(reason => healthReason(t, reason)).join(' · ')}</p> : null}
            {siteDetails.siteUrl ? <p className="break-all text-xs text-slate-500 dark:text-slate-400">{siteDetails.siteUrl}</p> : null}
          </div> : null}
          {selectedIssue ? <PluginHistory key={errorKey(selectedIssue)} hours={windowHours} site={selectedIssue.siteId || ''} recordScope="all" problem={{ plugin: selectedIssue.pluginSlug, event: selectedIssue.eventKind, error: selectedIssue.errorCode, unassignedSite: !selectedIssue.siteId }} /> : siteDetails ? <PluginHistory key={siteDetails.siteId} hours={windowHours} site={siteDetails.siteId} recordScope="all" /> : null}
          {selectedIssue ? <details><summary className="cursor-pointer">{t('admin.plugin_obs_raw')}</summary><dl className="space-y-2 break-all py-3"><dt>{t('admin.plugin_obs_error_id')}</dt><dd><code>{selectedIssue.errorCode}</code></dd><dt>{t('admin.plugin_obs_event_id')}</dt><dd><code>{selectedIssue.eventKind}</code></dd><dt>{t('admin.plugin_obs_plugin_id')}</dt><dd><code>{selectedIssue.pluginSlug}</code></dd><dt>{t('admin.plugin_obs_site_id')}</dt><dd><code>{selectedIssue.siteId || '—'}</code></dd></dl></details> : null}
          {siteDetails ? <><button className="btn btn-secondary btn-sm" onClick={() => {updateUrl({site: siteDetails.siteId, focus: null});setInspectedSite(null);}}>{t('admin.plugin_obs_filter_site')}</button><details><summary className="cursor-pointer">{t('admin.plugin_obs_statistics')}</summary><p className="py-3">{t('admin.plugin_obs_record_stats', {rate: formatSuccessRate(siteDetails.successRate), seconds: (siteDetails.avgLatencyMs / 1000).toFixed(1)})}</p><p>{t('admin.plugin_obs_count_note')} {t('admin.plugin_obs_receipt_time_note')} ({Intl.DateTimeFormat().resolvedOptions().timeZone})</p><code className="break-all">{siteDetails.siteId}</code></details></> : null}
        </div>
      </AdminInspectorDrawer>
      <AdminInspectorDrawer open={moreOpen || Boolean(focusedAttentionKey)} title={t('admin.plugin_obs_more')} titleId="plugin-more-title" closeLabel={closeLabel} onClose={() => {setMoreOpen(false);updateUrl({focus:null});}}>
        <p className="mb-4 text-sm text-slate-500">{t('admin.plugin_obs_more_note')}</p>
                  {data?.attention.length ? (
            <BackofficeSectionPanel className="overflow-hidden p-0 md:p-0">
              <div className="border-b border-slate-200 px-5 py-4 dark:border-slate-800 md:px-6">
                <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                  <div><p className="admin-section-kicker text-gray-500 dark:text-gray-400">{t('admin.plugin_obs_attention_label', {}, 'Attention')}</p><h2 className="admin-section-title mt-2 text-gray-950 dark:text-white">{t('admin.plugin_obs_attention_title', {}, 'Current watch items')}</h2><p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{t('admin.plugin_obs_attention_count_detail', { open: formatInteger(data.attentionWorkflow.needsAttention), total: formatInteger(data.attentionWorkflow.total) }, '{{open}} open / {{total}} total')}</p></div>

                </div>
                <div className="mt-4 flex flex-wrap gap-2">
                  {ATTENTION_WORKFLOW_OPTIONS.map((option) => <BackofficeFilterPill key={option.value} active={attentionWorkflowFilter === option.value} tone="info" onClick={() => { setAttentionWorkflowFilter(option.value); updateUrl({ focus: null }); }}>{t(option.labelKey, {}, option.fallback)}</BackofficeFilterPill>)}
                  {ATTENTION_SEVERITY_OPTIONS.map((option) => <BackofficeFilterPill key={option.value} active={attentionSeverityFilter === option.value} tone="accent" onClick={() => { setAttentionSeverityFilter(option.value); updateUrl({ focus: null }); }}>{t(option.labelKey, {}, option.fallback)}</BackofficeFilterPill>)}
                  <select value={attentionCodeFilter} aria-label={t('admin.plugin_obs_attention_code_filter', {}, 'Watch item code')} onChange={(event) => { setAttentionCodeFilter(event.target.value); updateUrl({ focus: null }); }} className="h-8 rounded-full border border-slate-200/80 bg-white/80 px-3 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-900/60 dark:text-slate-200">{attentionCodeOptions.map((code) => <option key={code} value={code}>{code === 'all' ? t('admin.plugin_obs_attention_all_codes', {}, 'All codes') : t(`admin.plugin_obs_attention_title_${attentionCodeSuffix(code)}`, {}, t('admin.plugin_obs_health_other'))}</option>)}</select>
                </div>
              </div>
              <div className="space-y-3">
                <div className="max-h-[38rem] divide-y divide-slate-200 overflow-y-auto dark:divide-slate-800">
                  {filteredAttention.map((item) => {
                    const selected = selectedAttention?.attentionKey === item.attentionKey;
                    return <button key={item.attentionKey || `${item.code}-${item.siteId}`} type="button" data-ui="plugin-attention-item" aria-pressed={selected} aria-controls="plugin-attention-inspector" className={`grid w-full cursor-pointer gap-3 px-5 py-4 text-left transition hover:bg-slate-50 dark:hover:bg-slate-900/45  md:px-6 ${selected ? 'bg-blue-50/65 dark:bg-blue-950/20' : ''}`} onClick={() => updateUrl({ focus: item.attentionKey })}>
                      <div className="min-w-0"><div className="flex flex-wrap items-center gap-2"><span className="font-semibold text-slate-950 dark:text-white">{attentionCopy(t, item, 'title', locale)}</span><BackofficeTag tone={attentionTone(item.severity)}>{t(`admin.plugin_obs_severity_${item.severity}`, {}, item.severity)}</BackofficeTag></div><p className="mt-1 text-sm leading-6 text-slate-600 dark:text-slate-300">{attentionCopy(t, item, 'detail', locale)}</p><p className="mt-2 truncate text-xs text-slate-500 dark:text-slate-400">{[item.siteId, item.pluginSlug, item.errorCode].filter(Boolean).join(' · ')}</p></div>
                      <div className="text-sm font-medium text-slate-500 md:text-right dark:text-slate-400">{t(`admin.plugin_obs_workflow_${item.workflowStatus}`, {}, item.workflowStatus)}</div>
                    </button>;
                  })}
                  {!filteredAttention.length ? <BackofficeEmptyState className="m-5 md:m-6" title={t('admin.plugin_obs_attention_filtered_empty', {}, 'No watch items match the selected filters.')} description={t('admin.plugin_obs_attention_filtered_empty_desc', {}, 'Clear a workflow, severity, or code filter to return to the active watch queue.')} /> : null}
                </div>
                <div id="plugin-attention-inspector" className="border-t border-slate-200 p-5 dark:border-slate-800 ">
                  {selectedAttention ? <div className="space-y-5"><div><p className="admin-meta-label text-slate-500 dark:text-slate-400">{t('admin.plugin_obs_selected_watch_item', {}, 'Selected watch item')}</p><div className="mt-2 flex items-start justify-between gap-3"><h3 className="admin-section-title text-slate-950 dark:text-white">{attentionCopy(t, selectedAttention, 'title', locale)}</h3><BackofficeTag tone={attentionTone(selectedAttention.severity)}>{t(`admin.plugin_obs_severity_${selectedAttention.severity}`, {}, selectedAttention.severity)}</BackofficeTag></div><p className="mt-2 text-sm leading-6 text-slate-600 dark:text-slate-300">{attentionCopy(t, selectedAttention, 'detail', locale)}</p></div>
                    <dl className="grid gap-3 text-sm"><div><dt className="text-xs text-slate-500 dark:text-slate-400">{t('admin.plugin_obs_suggested_step', {}, 'Suggested review step')}</dt><dd className="mt-1 text-slate-800 dark:text-slate-100">{attentionCopy(t, selectedAttention, 'action', locale)}</dd></div>{selectedAttention.siteId ? <div><dt className="text-xs text-slate-500 dark:text-slate-400">{t('common.site', {}, 'Site')}</dt><dd className="mt-1"><BackofficeIdentifier value={selectedAttention.siteId} /></dd></div> : null}{selectedAttention.pluginSlug ? <div><dt className="text-xs text-slate-500 dark:text-slate-400">{t('admin.plugin_obs_plugins', {}, 'Plugin')}</dt><dd className="mt-1 text-slate-800 dark:text-slate-100">{selectedAttention.pluginSlug}</dd></div> : null}{selectedAttention.errorCode ? <div><dt className="text-xs text-slate-500 dark:text-slate-400">{t('admin.plugin_obs_error_codes', {}, 'Error code')}</dt><dd className="mt-1 break-all font-mono text-xs text-rose-700 dark:text-rose-300">{selectedAttention.errorCode}</dd></div> : null}</dl>
                    <div className="grid gap-2 sm:grid-cols-3 xl:grid-cols-1">{(['acknowledge', 'mute', 'resolve'] as AttentionStateAction[]).map((action) => <button key={action} type="button" className={action === 'resolve' ? 'btn btn-primary justify-center' : 'btn btn-secondary justify-center'} disabled={Boolean(attentionActionKey) || loading || Boolean(error)} onClick={() => void handleAttentionStateAction(selectedAttention, action)}>{attentionActionLabel(t, action)}</button>)}</div>
                    {selectedAttention.workflowStatus !== 'active' ? <button type="button" className="btn btn-ghost w-full justify-center" disabled={Boolean(attentionActionKey) || loading || Boolean(error)} onClick={() => void handleAttentionStateAction(selectedAttention, 'clear')}>{attentionActionLabel(t, 'clear')}</button> : null}
                    <p className="rounded-xl bg-slate-50 p-3 text-xs leading-5 text-slate-500 dark:bg-slate-900/45 dark:text-slate-400">{t('admin.plugin_obs_attention_scope_notice', {}, 'Attention state is Cloud display state only. It does not mutate local plugin settings, approvals, ability definitions, routing, or WordPress content.')}</p>
                  </div> : <p className="text-sm text-slate-500">{t('admin.plugin_obs_select_alert')}</p>}
                </div>
              </div>
            </BackofficeSectionPanel>
          ) : null}


          <div className="grid gap-5 ">
            <BackofficeSectionPanel className="space-y-4">
              <div>
                <p className="admin-section-kicker text-gray-500 dark:text-gray-400">
                  {t('admin.plugin_obs_plugin_compare_label', {}, 'Plugin comparison')}
                </p>
                <h2 className="admin-section-title mt-2 text-gray-950 dark:text-white">
                  {hasPluginErrors
                    ? t('admin.plugin_obs_plugin_error_title', {}, 'Error pressure')
                    : t('admin.plugin_obs_plugin_volume_title', {}, 'Event volume')}
                </h2>
              </div>
              <AnalyticsBarChart
                data={hasPluginErrors ? pluginErrorData : pluginVolumeData}
                height={280}
                barColor={hasPluginErrors ? '#f59e0b' : '#2563eb'}
              />
            </BackofficeSectionPanel>
          </div>

            <BackofficeSectionPanel className="space-y-4">
              <div>
                <p className="admin-section-kicker text-gray-500 dark:text-gray-400">
                  {t('admin.plugin_obs_plugins', {}, 'Plugins')}
                </p>
                <h2 className="admin-section-title mt-2 text-gray-950 dark:text-white">
                  {t('admin.plugin_obs_plugin_breakdown', {}, 'Plugin breakdown')}
                </h2>
              </div>
              <div className="space-y-3">
                {data?.plugins.map((plugin) => (
                  <BackofficeStackCard key={plugin.pluginSlug}>
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <p className="font-semibold text-slate-950 dark:text-white">{pluginLabel(t, plugin.pluginSlug)}</p>
                        <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
                          {t(
                            'admin.plugin_obs_record_stats',
                            {
                              records: formatInteger(plugin.eventsTotal),
                              rate: formatSuccessRate(plugin.successRate),
                              seconds: (plugin.avgLatencyMs / 1000).toFixed(1),
                            },
                            '{{events}} events · {{rate}} · avg {{latency}}ms'
                          )}
                        </p>
                        <details className="mt-2"><summary className="cursor-pointer text-sm">{t('admin.plugin_obs_raw')}</summary><code className="break-all text-xs">{plugin.pluginSlug}</code></details>
                        <div className="mt-2 space-y-2">
                          {plugin.eventKinds.map((ek) => (
                            <details key={ek.eventKind}><summary className="cursor-pointer text-sm">{eventLabel(locale, ek.eventKind)} · {ek.eventsTotal}</summary><code className="break-all text-xs">{ek.eventKind}</code></details>
                          ))}
                        </div>
                      </div>
                      <BackofficeStatusBadge
                        status={successRateStatus(plugin.successRate)}
                        label={formatSuccessRate(plugin.successRate)}
                      />
                    </div>
                  </BackofficeStackCard>
                ))}
              </div>
            </BackofficeSectionPanel>


      </AdminInspectorDrawer>
    </BackofficePageStack>
  );
}

export default function AdminPluginObservabilityPage() {
  return (
    <Suspense fallback={<LoadingFallback />}>
      <AdminPluginObservabilityContent />
    </Suspense>
  );
}
