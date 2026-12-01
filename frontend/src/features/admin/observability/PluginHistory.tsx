'use client';
import { siteIdentity } from '@/lib/identity-display';

import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import { AdminDataTableFrame } from '@/components/admin/AdminDataTableFrame';
import { BackofficeIdentifier } from '@/components/backoffice/BackofficeIdentifier';
import { AdminHelpTip } from '@/components/admin/AdminHelpTip';
import { useLocale } from '@/contexts/LocaleContext';
import { createApiClient } from '@/lib/api-client';
import { formatDateTime } from '@/lib/utils';
import { pluginEventLabel } from '@/features/admin/observability/pluginEventLabels';

const client = createApiClient({ idempotencyPrefix: 'plugin_history' });
type Item = { id?: number; event_id?: string; site_id: string; site_name?: string; site_url?: string; plugin_slug: string; event_kind: string; received_at: string; events?: number; failed?: number; status?: string; error_code?: string | null; run_id?: string | null };
type Snapshot = { at: string; id: number };
type History = { items: Item[]; page: number; pages: number; total: number; totals: { events: number; succeeded: number; failed: number }; snapshot: Snapshot };

type ProblemScope = { plugin: string; event: string; error: string; unassignedSite?: boolean };

export function PluginHistory({ hours, site, recordScope, problem, plugin = '' }: { hours: number; site: string; recordScope: string; plugin?: string; problem?: ProblemScope }) {
  const { locale } = useLocale();
  const c = (zh: string, en: string) => locale === 'zh-CN' ? zh : en;
  const [filters, setFilters] = useState({ status: problem ? 'failed' : 'all', sort: 'latest', view: problem ? 'events' : 'groups', category: 'all', page: 1, group: null as Item | null });
  const [result, setResult] = useState<History | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const snapshot = useRef<{ key: string; value: Snapshot } | null>(null);
  const scopeKey = JSON.stringify([hours, site, recordScope, plugin, problem, filters.status, filters.sort, filters.view, filters.category, filters.group]);
  const change = (patch: Partial<typeof filters>) => { snapshot.current = null; setFilters(value => ({ ...value, ...patch, page: 1 })); };
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setFailed(false); setResult(null);
    const query = new URLSearchParams({ window_hours: String(hours), site_id: filters.group?.site_id || site, record_scope: recordScope, status: filters.status, sort: filters.sort, view: filters.view, page: String(filters.page), page_size: '20' });
    query.set('event_category', filters.category);
    if (plugin) query.set('plugin_slug', plugin);
    if (problem) { query.set('plugin_slug', problem.plugin); query.set('event_kind', problem.event); query.set('error_code', problem.error); if (problem.unassignedSite) query.set('unassigned_site', 'true'); }
    if (filters.group) { query.set('plugin_slug', filters.group.plugin_slug); query.set('event_kind', filters.group.event_kind); }
    if (snapshot.current?.key === scopeKey) { query.set('snapshot_at', snapshot.current.value.at); query.set('snapshot_id', String(snapshot.current.value.id)); }
    void client.request<History>(`/api/admin/plugin-observability/history?${query}`, { signal: controller.signal }).then(response => {
      if (controller.signal.aborted) return;
      snapshot.current = { key: scopeKey, value: response.data.snapshot }; setResult(response.data);
    }).catch(() => { if (!controller.signal.aborted) setFailed(true); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [hours, site, recordScope, plugin, problem, filters, retry, scopeKey]);
  const siteLabel = (item: Pick<Item, 'site_id' | 'site_name' | 'site_url'>) => item.site_id
    ? siteIdentity(item.site_name, item.site_url, item.site_id, c('未命名站点', 'Unnamed site'))
    : c('未关联站点', 'Unassigned site');
  const pluginNames: Record<string, string> = { 'magick-ai': 'Magick AI', 'npcink-ai': 'Npcink AI',
    'npcink-ai-cloud-addon': 'Npcink AI Cloud Addon', 'npcink-cloud-addon': 'Npcink Cloud Addon', 'npcink-abilities-toolkit': 'Npcink Abilities Toolkit' };
  const noMidWrap = (value: string) => (
    <span className="inline-block max-w-full truncate whitespace-nowrap align-bottom" title={value}>{value}</span>
  );
  const pluginSourceLabel = (slug: string) => Object.hasOwn(pluginNames, slug)
    ? noMidWrap(pluginNames[slug])
    : (
      <span className="inline-flex min-w-0 max-w-full items-center gap-1">
        <span className="shrink-0 whitespace-nowrap">{c('插件', 'Plugin')} ·</span>
        <BackofficeIdentifier value={slug || c('来源待确认', 'Source unconfirmed')} reveal="column" label={c('插件标识', 'Plugin identifier')} />
      </span>
    );
  const statusName = (value?: string) => ({ ok: c('成功', 'Succeeded'), succeeded: c('成功', 'Succeeded'), error: c('失败', 'Failed'), failed: c('失败', 'Failed'), warning: c('需关注', 'Warning') }[value || ''] || c('其他状态', 'Other status'));
  const groups = filters.view === 'groups';
  const historyScopeNote = c('所选时段的已留存上报，每页 20 项；未上报或已清理的数据不在范围内。', 'Retained reports in this period, 20 per page; unreported or purged data is excluded.');
  return <AdminDataTableFrame title={<span className="inline-flex items-center gap-1.5">{problem ? c('此问题的留存记录', 'Retained records for this problem') : c('插件事件', 'Plugin events')}<span data-ui="plugin-history-scope-hint"><AdminHelpTip label={historyScopeNote}>{historyScopeNote}</AdminHelpTip></span></span>} dataUi="usage-recent-activity" bodyClassName="max-h-[var(--admin-diagnostic-queue-max-height)] overflow-auto"
    resultLabel={result ? c(`${result.totals.events} 条记录 · ${result.totals.failed} 条失败`, `${result.totals.events} records · ${result.totals.failed} failed`) : c('读取已留存记录', 'Reading retained records')}
    headerActions={<div className="flex flex-wrap items-center gap-2">
      {problem ? null : filters.group ? <button className="btn btn-secondary btn-sm" onClick={() => change({ group: null, view: 'groups' })}>{c('返回分组', 'Back to groups')}</button> : <label className="text-xs">{c('展示', 'View')} <select className="btn btn-secondary btn-sm" aria-label={c('记录展示', 'Record view')} value={filters.view} onChange={e => change({ view: e.target.value })}><option value="groups">{c('按事件分组', 'Event groups')}</option><option value="events">{c('逐条记录', 'Individual records')}</option></select></label>}
      {!problem ? <select className="btn btn-secondary btn-sm" aria-label={c('状态筛选', 'Status filter')} value={filters.status} onChange={e => change({ status: e.target.value })}><option value="all">{c('全部状态', 'All statuses')}</option><option value="ok">{c('成功', 'Succeeded')}</option><option value="failed">{c('失败', 'Failed')}</option><option value="other">{c('其他状态', 'Other statuses')}</option></select> : null}
      {!problem ? <select className="btn btn-secondary btn-sm" aria-label={c('事件类别', 'Event category')} value={filters.category} onChange={e => change({ category: e.target.value })}><option value="all">{c('全部事件', 'All events')}</option><option value="activity">{c('任务与反馈等事件', 'Activity and feedback')}</option><option value="status">{c('连接与状态上报', 'Connection and status')}</option></select> : null}
      <button className="btn btn-secondary btn-sm" onClick={() => change({ sort: filters.sort === 'latest' ? 'failures' : 'latest' })}>{filters.sort === 'latest' ? c('失败优先', 'Failures first') : c('最新优先', 'Latest first')}</button>
    </div>}
    footer={<div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs">
      <span>{result ? c(`共 ${result.total} ${groups ? '组' : '条'} · 第 ${result.page} / ${result.pages} 页`, `${result.total} ${groups ? 'groups' : 'records'} · Page ${result.page} of ${result.pages}`) : '—'}</span>
      {result && result.pages > 1 ? <div className="flex gap-3"><button disabled={loading || result.page <= 1} onClick={() => setFilters(value => ({ ...value, page: result.page - 1 }))}>{c('上一页', 'Previous')}</button><button disabled={loading || result.page >= result.pages} onClick={() => setFilters(value => ({ ...value, page: result.page + 1 }))}>{c('下一页', 'Next')}</button></div> : null}
      {result ? <p className="text-slate-500">{`${c('快照', 'Snapshot')}: ${formatDateTime(result.snapshot.at, locale)}`}</p> : null}
    </div>}>
    {problem ? <div data-ui="plugin-history-problem-scope" className="flex flex-wrap items-center gap-x-1.5 gap-y-1 px-3 py-2 text-xs text-slate-600 dark:text-slate-300">{noMidWrap(siteLabel(result?.items.find(item => item.site_id === site) || { site_id: site }))}<span aria-hidden className="text-slate-400">·</span>{pluginSourceLabel(problem.plugin)}<span aria-hidden className="text-slate-400">·</span><BackofficeIdentifier value={problem.event} reveal="column" label={c('事件代码', 'Event code')} />{problem.error ? <><span aria-hidden className="text-slate-400">·</span><BackofficeIdentifier value={problem.error} reveal="column" label={c('错误码', 'Error code')} /></> : <><span aria-hidden className="text-slate-400">·</span>{noMidWrap(c('未提供错误码', 'No error code provided'))}</>}</div> : null}
    {filters.group ? <p className="px-3 py-2 text-sm">{pluginEventLabel(filters.group.event_kind, locale)} · {siteLabel(filters.group)}</p> : null}
    {failed ? <p role="alert" className="px-3 py-4">{c('记录加载失败，请重试。', 'History could not be loaded.')} <button className="btn btn-secondary btn-sm" onClick={() => setRetry(value => value + 1)}>{c('重试', 'Retry')}</button></p> : loading ? <p role="status" className="px-3 py-4">{c('正在加载记录…', 'Loading records…')}</p> : <table className="w-full text-left text-sm"><thead className="sticky top-0 z-10 bg-slate-50 dark:bg-slate-900"><tr>{[c('时间', 'Time'), groups ? c('次数 / 失败', 'Events / failed') : c('状态', 'Status'), c('事件', 'Event'), c('来源 / 站点', 'Source / site'), c('查看', 'Inspect')].map(label => <th className="whitespace-nowrap px-3 py-2" key={label}>{label}</th>)}</tr></thead><tbody>
      {result?.items.map(item => <tr key={item.id ?? JSON.stringify([item.site_id, item.plugin_slug, item.event_kind])} className="border-t border-slate-200 dark:border-slate-800">
        <td className="px-3 py-2 text-xs">{formatDateTime(item.received_at, locale)}</td>
        <td className="px-3 py-2" data-ui="plugin-history-status-cell"><span className="whitespace-nowrap">{groups ? `${item.events} / ${item.failed}` : statusName(item.status)}</span>{item.error_code ? <div className="mt-1 flex min-w-0 max-w-full items-center gap-1 text-xs text-slate-600 dark:text-slate-300"><span className="shrink-0 whitespace-nowrap">{c('错误码', 'Error code')}:</span><BackofficeIdentifier value={item.error_code} reveal="column" label={c('错误码', 'Error code')} /></div> : null}</td>
        <td className="px-3 py-2"><details><summary className="cursor-pointer">{pluginEventLabel(item.event_kind, locale)}</summary><dl className="select-text space-y-1 break-all text-xs text-slate-500">
          <div><dt>{c('事件代码', 'Event code')}</dt><dd>{item.event_kind}</dd></div>
          <div><dt>{c('插件标识', 'Plugin identifier')}</dt><dd>{item.plugin_slug || '—'}</dd></div>
          <div><dt>{c('站点编号', 'Site ID')}</dt><dd>{item.site_id || '—'}</dd></div>
          {item.run_id ? <div><dt>{c('运行编号', 'Run ID')}</dt><dd>{item.run_id}</dd></div> : null}
          {item.error_code ? <div><dt>{c('错误码', 'Error code')}</dt><dd>{item.error_code}</dd></div> : null}
          {item.event_id ? <div><dt>{c('事件编号', 'Event ID')}</dt><dd>{item.event_id}</dd></div> : null}
        </dl></details></td>
        <td className="px-3 py-2 text-xs" data-ui="plugin-history-source-cell"><div className="min-w-0">{pluginSourceLabel(item.plugin_slug)}<p className="mt-0.5 max-w-full truncate whitespace-nowrap" title={siteLabel(item)}>{siteLabel(item)}</p></div></td>
        <td className="whitespace-nowrap px-3 py-2">{groups ? <button className="text-blue-700 underline dark:text-blue-400" onClick={() => change({ view: 'events', group: item })}>{c('查看记录', 'View records')}</button> : item.run_id ? <Link className="text-blue-700 underline dark:text-blue-400" href={`/admin/troubleshooting?window=${hours}&site=${encodeURIComponent(item.site_id)}&run_id=${encodeURIComponent(item.run_id)}&from=usage-statistics`}>{c('查看此运行', 'Inspect this run')}</Link> : <span className="text-xs text-slate-500">{c('未关联', 'Unlinked')}</span>}</td>
      </tr>)}
      {!result?.items.length ? <tr><td className="px-3 py-4" colSpan={5}>{c('所选范围暂无记录。', 'No records in this scope.')}</td></tr> : null}
    </tbody></table>}
  </AdminDataTableFrame>;
}
