'use client';

import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { BackofficePageHeader, BackofficePageStack } from '@/components/backoffice/BackofficeScaffold';
import { AdminDataTableFrame } from '@/components/admin/AdminDataTableFrame';
import { EditorAssistQualityPanel } from '@/components/admin/EditorAssistQualityPanel';
import { PluginHistory } from '@/features/admin/observability/PluginHistory';
import { createApiClient } from '@/lib/api-client';
import { formatDateTime } from '@/lib/utils';
import { useLocale } from '@/contexts/LocaleContext';
import { normalizeObservationWindow, observationCapability } from '@/features/admin/observability/window';
import { AdminObservationWindow } from '@/components/admin/AdminObservationWindow';
import { readSiteDisplay, siteIdentity } from '@/lib/identity-display';
import { AdminRefreshButton } from '@/components/admin/AdminIcon';

const client = createApiClient({ idempotencyPrefix: 'admin_usage_statistics' });
type Row = { id: string; runs: number; failed: number; success_rate: number | null; avg_latency_ms: number | null; succeeded_avg_latency_ms?: number | null; failed_avg_latency_ms?: number | null };
type Stats = Row & { active_sites: number; latency_samples: number; possibly_truncated: boolean; sites: Row[]; functions: Row[] };
type Runtime = { site_display?: unknown; generated_at: string; window: { since: string; until: string }; usage_statistics?: Stats };


export default function UsageStatisticsPage() {
  const { locale, t } = useLocale();
  const c = (zh: string, en: string) => locale === 'zh-CN' ? zh : en;
  const params = useSearchParams();
  const router = useRouter();
  const hours = normalizeObservationWindow(params.get('window'), 336, observationCapability(`/admin/usage-statistics?${params}`) ?? 'runtime');
  const qualityView = params.get('view') === 'quality';
  const dimension = ['sites', 'functions', 'plugins'].includes(params.get('group') || '') ? params.get('group')! : 'sites';
  const scopedPluginHistory = dimension === 'plugins' && params.get('from') === 'plugin-observability';
  const pluginFilter = scopedPluginHistory ? params.get('plugin') || '' : '';
  const recordScope = params.get('records') === 'test' ? 'test' : scopedPluginHistory && params.get('records') === 'all' ? 'all' : 'operational';
  const since = params.get('since') || '';
  const siteFilter = params.get('site') || '';
  const functionFilter = params.get('function') || '';
  const sortMode = params.get('sort') === 'volume' ? 'volume' : 'failures';
  const pageSize = 20;
  const requestedPage = Math.max(1, Number(params.get('page') || 1) || 1);
  const [runtime, setRuntime] = useState<Runtime | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const onQualityState = useCallback((state: { loading: boolean }) => setLoading(state.loading), []);
  const [referenceOpen, setReferenceOpen] = useState(false);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    if (qualityView) return;
    const controller = new AbortController();
    setLoading(true); setRuntime(null); setErrors([]);
    void client.request<Runtime>(`/api/admin/runtime-telemetry?recent_minutes=${hours * 60}&limit=100${siteFilter ? `&site_id=${encodeURIComponent(siteFilter)}` : ''}${functionFilter ? `&capability=${encodeURIComponent(functionFilter)}` : ''}${since ? `&since=${encodeURIComponent(since)}` : ''}`, { signal: controller.signal }).then(response => {
      if (!controller.signal.aborted) setRuntime(response.data);
    }).catch(() => { if (!controller.signal.aborted) setErrors(['runtime']); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [hours, refresh, siteFilter, functionFilter, qualityView, since]);
  const filterHref = (key: string, value: string) => { const next = new URLSearchParams(params.toString()); if (value) next.set(key, value); else next.delete(key); if (key === 'group' && value === 'plugins') { next.delete('function'); next.delete('since'); } if (key !== 'page') next.delete('page'); return `/admin/usage-statistics?${next}`; };
  const stats = runtime?.usage_statistics;
  const number = (value: number | null | undefined, suffix = '') => value == null ? '—' : `${Number(value.toFixed(1)).toLocaleString()}${suffix}`;
  const pluginMode = dimension === 'plugins';
  const pluginObservationQuery = new URLSearchParams({ window: String(hours) });
  if (siteFilter) pluginObservationQuery.set('site', siteFilter);
  if (pluginFilter) pluginObservationQuery.set('plugin', pluginFilter);
  const localTime = (value?: string) => formatDateTime(value, locale) || '—';
  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const rows: Row[] = dimension === 'functions' ? stats?.functions || [] : stats?.sites || [];
  const displayRows = [...rows].sort((left, right) => sortMode === 'failures'
    ? right.failed - left.failed || right.runs - left.runs || left.id.localeCompare(right.id)
    : right.runs - left.runs || right.failed - left.failed || left.id.localeCompare(right.id));
  const pageCount = Math.max(1, Math.ceil(displayRows.length / pageSize));
  const page = Math.min(requestedPage, pageCount);
  const pageRows = displayRows.slice((page - 1) * pageSize, page * pageSize);
  const functionNames: Record<string, string> = {
    'text.ai': c('通用文本生成', 'General text generation'),
    'text.balanced': c('均衡文本生成', 'Balanced text generation'),
    'web-search.managed': c('托管网页搜索', 'Managed web search'),
    'media.upload': c('媒体上传', 'Media upload'),
    'media.transform.worker': c('图片处理', 'Image processing'),
    'content-format.managed': c('内容排版', 'Content formatting'),
    'vision.ai': c('图片内容识别', 'Image understanding'),
    'wp-ai.image-generation': c('AI 图片生成', 'AI image generation'),
    'wp-ai.audio-generation': c('AI 音频生成', 'AI audio generation'),
    'wp-ai.classification': t('admin.runtime_profiles.profile_classification'),
    'wp-ai.short-text': t('admin.runtime_profiles.profile_default_text'),
    'wp-ai.editorial': t('admin.runtime_profiles.profile_editorial'),
    'site-knowledge.managed': c('站点知识库', 'Site knowledge'),
  };
  const diagnosticHref = (id: string) => {
    const scope = new URLSearchParams({ window: String(hours), from: 'usage-statistics' });
    if (since) scope.set('since', since);
    if (siteFilter) scope.set('site', siteFilter);
    if (functionFilter) scope.set('function', functionFilter);
    scope.set(dimension === 'sites' ? 'site' : 'function', id);
    return `/admin/troubleshooting?${scope}`;
  };
  const nameColumn = dimension === 'functions' ? c('运行类型（配置）', 'Runtime type (profile)') : c('站点', 'Site');
  const siteDisplay = readSiteDisplay(runtime?.site_display);
  const siteLabel = (id: string) => siteIdentity(siteDisplay[id]?.name, siteDisplay[id]?.url, id, c('未命名站点', 'Unnamed site'));
  const siteLabelCounts = new Map<string, number>();
  if (dimension === 'sites') for (const { id } of rows) {
    const label = siteLabel(id);
    siteLabelCounts.set(label, (siteLabelCounts.get(label) ?? 0) + 1);
  }
  const rowSiteLabel = (id: string) => {
    const label = siteLabel(id);
    return (siteLabelCounts.get(label) ?? 0) > 1 ? `${label} · ${id}` : label;
  };
  const rowName = (id: string) => dimension === 'functions'
    ? <span title={`${c('运行配置编号', 'Runtime profile ID')}: ${id}`}>{functionNames[id] || `${c('其他运行类型', 'Other runtime type')} (${id})`}</span>
    : <div>{rowSiteLabel(id)}{referenceOpen && rowSiteLabel(id) === siteLabel(id) && <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">{c('站点编号', 'Site ID')}: <code className="select-text break-all">{id}</code></p>}</div>;
  const usageSourceNote = pluginMode
    ? c('数据来源：插件已留存上报事件；一次 Cloud 运行可对应多条事件。', 'Source: retained plugin report events. One Cloud run can produce several events.')
    : c('数据来源：Cloud 运行记录；任务成功不代表结果被编辑采纳。', 'Source: Cloud run records. Task success does not establish editor adoption.');
  const usageSampleLimit = stats?.possibly_truncated
    ? c('已达到 5000 条上限，仅代表返回样本', '5,000-run cap reached; returned sample only')
    : null;
  const runtimeUnavailable = !loading && (!stats || errors.includes('runtime'));
  const percent = (value: number | null | undefined) => number(value == null ? null : value * 100, '%');
  const duration = (value: number | null | undefined) => number(value == null ? null : value / 1000, c(' 秒', ' s'));
  const dimensions = [
    ['sites', c('站点', 'Sites')],
    ['functions', c('运行类型', 'Runtime types')],
    ['plugins', c('插件记录', 'Plugin records')],
  ];
  return <BackofficePageStack spacing="compact">
    <BackofficePageHeader
      density="compact"
      descriptionDisplay="hint"
      title={qualityView ? c('编辑质量证据', 'Editorial quality evidence') : c('运行观测', 'Runtime observation')}
      toolbarControls={<AdminObservationWindow />}
      secondaryAction={<AdminRefreshButton label={c('刷新', 'Refresh')} disabled={loading} onClick={() => setRefresh(v => v + 1)} />}
      scope={qualityView ? undefined : <div data-ui="usage-summary" className="space-y-1">
        <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm text-slate-700 dark:text-slate-200">
          {pluginMode ? <span>{c('插件上报事件，不是 Cloud 运行次数', 'Plugin report events, not Cloud runs')}</span> : loading ? (
            <span role="status">{c('正在加载所选时段…', 'Loading selected period…')}</span>
          ) : runtimeUnavailable ? (
            <span role="alert">{c('运行统计暂不可用，失败情况未知。请刷新重试。', 'Runtime statistics unavailable. Failures are unknown. Refresh to retry.')}</span>
          ) : stats && <>
            {stats.runs === 0 ? <span>{c('暂无运行记录', 'No run records')}</span> : <>
              <span className={stats.failed ? 'font-medium text-amber-700 dark:text-amber-300' : undefined}>
                {c(`${number(stats.failed)} 次失败`, `${number(stats.failed)} failed`)}
              </span>
              <span>{c(`共 ${number(stats.runs)} 次运行`, `${number(stats.runs)} runs total`)}</span>
            </>}
            {usageSampleLimit && <span data-ui="usage-sample-limit" className="text-amber-700 dark:text-amber-300">{usageSampleLimit}</span>}
          </>}
        </p>
        {siteFilter || functionFilter || (since && !pluginMode) ? (
          <p className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-600 dark:text-slate-300">
            {siteFilter && <span>{c('站点', 'Site')}: {siteLabel(siteFilter)}</span>}
            {functionFilter && <span>{pluginMode ? c('插件记录不使用运行类型筛选', 'Runtime type filter does not apply to plugin records') : `${c('运行类型', 'Runtime type')}: ${functionFilter}`}</span>}
            {since && !pluginMode && <span>{c('仅统计此后开始的运行', 'Runs started after')}: {localTime(since)}</span>}
          </p>
        ) : null}
      </div>}
      freshness={qualityView ? undefined : !pluginMode && runtime && !runtimeUnavailable ? (
        `${c('数据更新于', 'Updated')} ${localTime(runtime.generated_at)} · ${timeZone}`
      ) : undefined}
    />
    {qualityView ? <EditorAssistQualityPanel taskKey={params.get('task') || ''} onTaskKeyChange={value => router.push(filterHref('task', value))} onClearSite={() => router.push(filterHref('site', ''))} onRequestStateChange={onQualityState} siteId={siteFilter} windowHours={hours} refreshSignal={refresh} /> : (
      <section data-ui="usage-statistics-workspace" className="space-y-2">
        <nav data-ui="usage-statistics-toolbar" aria-label={c('统计维度', 'Statistics dimension')}
          className="flex flex-wrap items-center gap-x-5 border-b border-slate-200 dark:border-slate-800">
          {dimensions.map(([key, label]) => (
            <Link key={key} className={`-mb-px border-b-2 py-2 text-sm ${dimension === key
              ? 'border-blue-600 font-semibold text-slate-950 dark:border-blue-400 dark:text-white'
              : 'border-transparent text-slate-600 hover:text-slate-950 dark:text-slate-300 dark:hover:text-white'}`}
              aria-current={dimension === key ? 'page' : undefined} href={filterHref('group', key)} onClick={() => setReferenceOpen(false)}>{label}</Link>
          ))}
        </nav>

        {pluginMode ? <>
          {scopedPluginHistory ? <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
            {recordScope === 'all' && <span data-ui="usage-all-plugin-records">{c('全部留存上报，含技术验证记录', 'All retained reports, including technical validation')}</span>}
            {pluginFilter && <span>{c('插件', 'Plugin')}: <span className="break-all">{pluginFilter}</span></span>}
            <Link className="text-blue-700 underline dark:text-blue-400" href={`/admin/plugin-observability?${pluginObservationQuery}`}>
              {c('返回插件观测', 'Back to plugin observability')}
            </Link>
          </div> : null}
          {recordScope === 'test' && <div data-ui="usage-test-scope" className="flex flex-wrap items-center gap-3 text-sm">
            <span className="text-amber-700 dark:text-amber-300">{c('技术验证记录，不代表业务使用。', 'Technical validation records, not business usage.')}</span>
            <Link className="text-blue-700 underline dark:text-blue-400" href={filterHref('records', scopedPluginHistory ? 'all' : 'operational')}>{scopedPluginHistory ? c('返回全部上报', 'Back to all reports') : c('返回运行记录', 'Back to activity records')}</Link>
          </div>}
          <PluginHistory key={`${hours}:${siteFilter}:${recordScope}:${pluginFilter}:${refresh}`} hours={hours} site={siteFilter} plugin={pluginFilter} recordScope={recordScope} />
        </> : !loading && !runtimeUnavailable && (stats?.runs !== 0 || displayRows.length > 0) ? (
          <div className={referenceOpen ? undefined : 'max-w-3xl'}>
            <AdminDataTableFrame title={c('运行明细', 'Run breakdown')} dataUi="usage-breakdown" headerVisibility="sr-only" density="compact" placement="adjacent">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 dark:bg-slate-900">
                  <tr>
                    <th scope="col" className="whitespace-nowrap px-3 py-2">{nameColumn}</th>
                    {([
                      ['volume', c('运行次数', 'Runs'), c('运行次数', 'run count')],
                      ['failures', c('失败次数', 'Failures'), c('失败次数', 'failure count')],
                    ] as const).map(([key, label, sortLabel]) => (
                      <th key={key} scope="col" aria-sort={sortMode === key ? 'descending' : undefined} className="w-24 whitespace-nowrap px-3 py-2 text-right">
                        <Link className="inline-flex items-center gap-1 underline decoration-slate-400 underline-offset-4"
                          aria-label={locale === 'zh-CN' ? `按${sortLabel}排序` : `${label}: Sort by ${sortLabel}`} href={filterHref('sort', key)}>
                          {label}{sortMode === key && <span aria-hidden="true">↓</span>}
                        </Link>
                      </th>
                    ))}
                    {referenceOpen && <>
                      <th scope="col" className="whitespace-nowrap px-3 py-2">{c('成功率', 'Success rate')}</th>
                      <th scope="col" className="whitespace-nowrap px-3 py-2">{c('平均耗时（按结果）', 'Average duration by outcome')}</th>
                    </>}
                    <th scope="col" className="w-20 whitespace-nowrap px-3 py-2 text-right"><span className="sr-only">{c('操作', 'Action')}</span></th>
                  </tr>
                </thead>
                <tbody>
                  {pageRows.map(row => (
                    <tr key={row.id} className="border-t border-slate-200 dark:border-slate-800">
                      <td className="px-3 py-2 [overflow-wrap:anywhere]">{rowName(row.id)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{number(row.runs)}</td>
                      <td className={`px-3 py-2 text-right tabular-nums ${row.failed > 0 ? 'font-semibold text-amber-700 dark:text-amber-300' : ''}`}>{number(row.failed)}</td>
                      {referenceOpen && <>
                        <td className="px-3 py-2 tabular-nums">{percent(row.success_rate)}</td>
                        <td className="px-3 py-2">
                          <span className="block whitespace-nowrap">{c('成功', 'Succeeded')}: {duration(row.succeeded_avg_latency_ms)}</span>
                          <span className="block whitespace-nowrap text-xs text-slate-600 dark:text-slate-300">{c('失败', 'Failed')}: {duration(row.failed_avg_latency_ms)}</span>
                        </td>
                      </>}
                      <td className="whitespace-nowrap px-3 py-2 text-right">
                        <Link className="text-blue-700 underline dark:text-blue-400" href={diagnosticHref(row.id)}
                          aria-label={`${dimension === 'sites' ? c('站点诊断', 'Site diagnostics') : c('运行类型诊断', 'Runtime type diagnostics')}: ${dimension === 'sites' ? rowSiteLabel(row.id) : functionNames[row.id] || row.id}`}>
                          {c('诊断', 'Diagnose')}
                        </Link>
                      </td>
                    </tr>
                  ))}
                  {!displayRows.length && <tr><td colSpan={referenceOpen ? 6 : 4} className="px-3 py-4">
                    {c('所选范围暂无运行明细。', 'No run details in this scope.')}
                  </td></tr>}
                </tbody>
              </table>
              {pageCount > 1 && <div className="flex items-center justify-between gap-2 border-t border-slate-200 px-3 py-2 text-xs dark:border-slate-800">
                <span>{c(`第 ${page} / ${pageCount} 页`, `Page ${page} of ${pageCount}`)}</span>
                <span className="flex gap-2">
                  {[page - 1, page + 1].map(target => {
                    const label = target < page ? c('上一页', 'Previous') : c('下一页', 'Next');
                    return target < 1 || target > pageCount ? <span key={target} className="text-slate-500">{label}</span> : (
                      <Link key={target} className="text-blue-700 underline dark:text-blue-400" href={filterHref('page', String(target))}>{label}</Link>
                    );
                  })}
                </span>
              </div>}
            </AdminDataTableFrame>
          </div>
        ) : null}

        <button type="button" className="inline-flex items-center gap-1 border-0 bg-transparent py-1 text-xs text-slate-600 underline-offset-4 hover:underline dark:text-slate-300"
          aria-expanded={referenceOpen} aria-controls="usage-statistics-reference" onClick={() => setReferenceOpen(open => !open)}>
          <span aria-hidden="true">{referenceOpen ? '▾' : '▸'}</span>{c('统计参考', 'Statistics reference')}
        </button>
        <section id="usage-statistics-reference" data-ui="usage-definitions" hidden={!referenceOpen}
          aria-label={c('统计参考', 'Statistics reference')} className="space-y-2 pt-2">
          {referenceOpen && <p data-ui="usage-source-note" className="text-xs text-slate-600 dark:text-slate-300">{usageSourceNote}</p>}
          {pluginMode ? (
            <div className="space-y-2 text-sm text-slate-600 dark:text-slate-300">
              <p>{c('插件记录只统计所选时段内已留存的上报，分组和逐条记录均由服务端分页；翻页保持同一快照。', 'Plugin records cover retained reports in the selected window. Groups and individual records are server-paginated over one snapshot.')}</p>
              <p>{c('未关联运行不代表调用失败；已清理或未上报的数据不在范围内。', 'An unlinked run does not imply failure; purged or unreported data is outside the scope.')}</p>
              {recordScope !== 'test' && <p>
                <Link className="text-blue-700 underline dark:text-blue-400" href={filterHref('records', 'test')} onClick={() => setReferenceOpen(false)}>{c('查看技术验证记录', 'View technical validation records')}</Link>
                {' · '}{c('默认与业务运行记录分开，此入口不会创建或执行测试。', 'Separate from operational activity by default; this link does not create or run tests.')}
              </p>}
            </div>
          ) : <>
            {stats && !loading && !runtimeUnavailable && (
              <dl className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
                <div><dt className="inline">{c('有运行的站点', 'Sites with runs')}: </dt><dd className="inline font-medium">{number(stats.active_sites)}</dd></div>
                <div><dt className="inline">{c('运行成功率', 'Run success rate')}: </dt><dd className="inline font-medium">{percent(stats.success_rate)}</dd></div>
                <div><dt className="inline">{c('成功任务平均耗时', 'Average succeeded task duration')}: </dt><dd className="inline font-medium">{duration(stats.succeeded_avg_latency_ms)}</dd></div>
              </dl>
            )}
            <p className="text-xs text-slate-600 dark:text-slate-300">
              {c('统计最多使用 5,000 条样本；成功率的分母含处理中任务。耗时只统计完整起止时间，不等于模型执行耗时；失败耗时可能包含超时清理前的等待。运行类型按 Cloud 配置分组。— 不是 0。',
                'Statistics use up to 5,000 samples. The success-rate denominator includes processing tasks. Duration needs complete timestamps and is not model execution time. Failed duration can include waiting before timeout cleanup. Runtime types are grouped by Cloud profile. — does not mean zero.')}
            </p>
          </>}
        </section>
      </section>
    )}
  </BackofficePageStack>;
}
