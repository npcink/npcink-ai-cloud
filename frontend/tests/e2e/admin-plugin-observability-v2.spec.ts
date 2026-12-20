import { execFileSync } from 'node:child_process';
import { writeFileSync } from 'node:fs';
import { expect, test, type Page } from '@playwright/test';
import {
  buildAdminApiEnvelope,
  buildAdminApiErrorEnvelope,
  installAdminMocks,
} from './helpers/admin-operator-fixture';

import { observeAdminBrowserEvidence, writeAdminVisualReceipt } from './helpers/admin-visual-receipt';

const pluginObservabilityData = {
  generated_at: '2026-07-12T12:00:00Z',
  totals: {
    events_total: 40,
    ok_total: 36,
    error_total: 4,
    success_rate: 0.9,
    avg_latency_ms: 640,
    active_site_count: 2,
    active_plugin_count: 3,
    last_seen_at: '2026-07-12T11:58:00Z',
  },
  health: { status: 'warning', score: 72, summary: 'Plugin telemetry needs review.', reasons: ['error_rate'] },
  attention: [
    {
      attention_key: 'attention-plugin-errors',
      severity: 'warning',
      code: 'plugin_observability.error_rate_elevated',
      title: 'Elevated plugin error rate',
      detail: 'Plugin errors require review.',
      suggested_action: 'Review the linked metadata and local plugin logs.',
      workflow_status: 'active',
      site_id: 'site_mvp',
      plugin_slug: 'npcink-cloud-addon',
      event_kind: 'runtime_request',
      error_code: 'provider_timeout',
      state: null,
    },
  ],
  attention_workflow: { active: 1, acknowledged: 0, muted: 0, resolved: 0, total: 1, needs_attention: 1 },
  digest: { period_label: 'daily', window_hours: 24, headline: '', bullets: [], top_plugin_slug: 'npcink-cloud-addon', top_error_code: 'provider_timeout' },
  plugins: [
    { plugin_slug: 'npcink-cloud-addon', events_total: 24, ok_total: 20, error_total: 4, success_rate: 0.8333, avg_latency_ms: 710, last_seen_at: '2026-07-12T11:58:00Z', event_kinds: [{ event_kind: 'runtime_request', events_total: 24, error_total: 4, success_rate: 0.8333, avg_latency_ms: 710, last_seen_at: '2026-07-12T11:58:00Z' }] },
  ],
  sites: [
    { site_id: 'site_mvp', events_total: 24, error_total: 4, ok_total: 20, success_rate: 0.8333, avg_latency_ms: 710, plugin_count: 1, last_seen_at: '2026-07-12T11:58:00Z', health: { status: 'warning', score: 70, summary: 'Errors need review.', reasons: ['error_rate'] } },
  ],
  timeline: [
    { bucket_start_at: '2026-07-12T10:00:00Z', bucket_end_at: '2026-07-12T11:00:00Z', bucket_hours: 1, events_total: 18, ok_total: 16, error_total: 2, success_rate: 0.8889, avg_latency_ms: 620 },
    { bucket_start_at: '2026-07-12T11:00:00Z', bucket_end_at: '2026-07-12T12:00:00Z', bucket_hours: 1, events_total: 22, ok_total: 20, error_total: 2, success_rate: 0.9091, avg_latency_ms: 660 },
  ],
  errors: [{ site_id: 'site_mvp', plugin_slug: 'npcink-cloud-addon', event_kind: 'runtime_request', error_code: 'provider_timeout', count: 4, last_seen_at: '2026-07-12T11:58:00Z' }],
  recent_errors: [{ site_id: 'site_mvp', plugin_slug: 'npcink-cloud-addon', event_kind: 'runtime_request', error_code: 'provider_timeout', status: 'error', ability_id: 'content_summary', proposal_id: '', route: '/v1/runtime/run', received_at: '2026-07-12T11:58:00Z' }],
  window: { hours: 24, start_at: '2026-07-11T12:00:00Z', end_at: '2026-07-12T12:00:00Z' },
};

async function installPluginObservabilityHarness(page: Page, responseData: typeof pluginObservabilityData & { recent_activity?: Record<string, unknown>[] } = pluginObservabilityData) {
  await installAdminMocks(page);
  let statePostCount = 0;
  const getUrls: string[] = [];
  let failNextGet = false;
  await page.route('**/api/admin/plugin-observability/attention-state', async (route) => {
    statePostCount += 1;
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(buildAdminApiEnvelope({ updated: true })) });
  });
  await page.route('**/api/admin/plugin-observability?*', async (route) => {
    getUrls.push(route.request().url());
    if (failNextGet) {
      failNextGet = false;
      await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify(buildAdminApiErrorEnvelope('temporary plugin telemetry failure')) });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(buildAdminApiEnvelope(responseData)) });
  });
  return {
    getStatePostCount: () => statePostCount,
    getUrls: () => getUrls,
    failNextRequest: () => { failNextGet = true; },
  };
}

test('administrator investigates errors and sites, preserves filters and manages alerts on demand', async ({ page }, testInfo) => {
  const browserEvidence = observeAdminBrowserEvidence(page);
  const harness = await installPluginObservabilityHarness(page);
  await page.setViewportSize({ width: 1440, height: 1050 });
  await page.goto('/admin/plugin-observability');
  const windowControl = page.locator('[data-ui="admin-observation-window"]');
  await expect(windowControl.getByRole('button', { name: /^1 day(s)?$|^1 天$/ })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.locator('[data-ui="plugin-problems"]')).toContainText(/Model service timed out|模型服务响应超时/);
  await expect(page.locator('[data-ui="plugin-sites"]')).toContainText('site_mvp');
  await page.locator('[data-ui="plugin-problems"]').getByRole('button', {name: /Inspect|排查/}).click();
  const drawer = page.getByRole('dialog');
  await expect(drawer).toContainText(/Retained records for this problem|此问题的留存记录/);
  await drawer.getByText(/Original identifiers and fields|原始编号与字段/).first().click();
  await expect(drawer).toContainText('provider_timeout');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.locator('[data-ui="plugin-error-group"]').getByRole('button', {name: /Inspect|排查/})).toBeFocused();
  await page.getByText(/All reporting sites|全部上报站点/, {exact:true}).click();
  await page.locator('[data-ui="plugin-sites"]').getByRole('button', {name: /View.*records|查看.*记录/}).click();
  await expect(drawer).toContainText(/24 reported records|24 条上报记录/);
  await page.keyboard.press('Escape');
  await page.getByRole('button', {name: /^3 days$|^3 天$/}).click();
  await expect(page).toHaveURL(/window=72/);
  await page.getByRole('combobox', {name: /^Plugin$|^插件$/}).selectOption('npcink-cloud-addon');
  await expect(page).toHaveURL(/plugin=npcink-cloud-addon/);
  await expect(page.locator('[data-ui="plugin-problems"]')).toBeVisible();
  const siteFilter = page.getByRole('combobox', {name: /Filter by site|按站点筛选/});
  await siteFilter.fill('site_mvp');
  await siteFilter.press('Tab');
  const applySite = page.getByRole('button', {name: /^Apply$|^应用$/});
  await expect(applySite).toBeFocused();
  await applySite.press('Enter');
  await expect(page).toHaveURL(/(?:\?|&)site=site_mvp(?:&|$)/);
  const scope = new URL(page.url()).searchParams;
  expect(scope.get('window')).toBe('72');
  expect(scope.get('plugin')).toBe('npcink-cloud-addon');
  await expect(windowControl.getByRole('button', { name: /^3 days$|^3 天$/ })).toHaveAttribute('aria-pressed', 'true');
  await expect.poll(() => harness.getUrls().map(url => new URL(url).searchParams).some(params => (
    params.get('site_id') === 'site_mvp' && params.get('plugin_slug') === 'npcink-cloud-addon' && params.get('window_hours') === '72'
  ))).toBe(true);
  await page.getByRole('button', {name: /Alerts and more records|提醒与更多记录/}).click();
  await page.locator('[data-ui="plugin-attention-item"]').click();
  await expect(page).toHaveURL(/focus=attention-plugin-errors/);
  await page.locator('#plugin-attention-inspector').getByRole('button', {name:/Acknowledge|确认/}).click();
  await expect.poll(() => harness.getStatePostCount()).toBe(1);
  // The acknowledgement also refreshes the scope before showing success.
  // Wait for that request to finish before arming the refresh-only failure.
  await expect(page.getByText(/Watch item state updated\.|关注项状态已更新。/)).toBeVisible();
  await page.keyboard.press('Escape');
  harness.failNextRequest();
  await page.getByRole('button', {name:/^Refresh$|^刷新$/}).click();
  await expect(page.getByRole('alert').filter({hasText:/加载数据失败|Failed to load data\./})).toBeVisible();
  await expect(page.locator('[data-ui="plugin-problems"]')).toContainText(/Model service timed out|模型服务响应超时/);
  await page.getByRole('button', {name:/^Refresh$|^刷新$/}).click();
  await expect(page.getByRole('alert').filter({hasText:/加载数据失败|Failed to load data\./})).toHaveCount(0);
  await writeAdminVisualReceipt({page,testInfo,route:'/admin/plugin-observability',pageModel:'diagnostic',testedStates:['ready','selected','partial_error','disclosure'],humanAcceptance:'pending',dataMode:'mocked',pageTitle:page.getByRole('heading',{name:/^Plugin Observability$|^插件观测$/}),workingSurface:page.locator('[data-ui="plugin-problems"]'),browserEvidence,expectedConsoleErrors:[/^Failed to load resource: the server responded with a status of 503/],routeRuleResults:[{id:'single-primary-action',status:'pass',evidence:'Only resolve is primary inside the selected alert.'},{id:'action-object-proximity',status:'pass',evidence:'Inspect and site records actions are in their rows.'},{id:'distinct-interaction-states',status:'pass',evidence:'Filters expose selected state and alert actions disable while loading.'},{id:'context-stability',status:'pass',evidence:'Refresh failure retains scope data with an error notice.'},{id:'dialog-focus-recovery',status:'pass',evidence:'Escape closes shared inspector and restores the problem trigger.'},{id:'textual-status',status:'pass',evidence:'Error causes and evidence limits are stated in text.'}],interactionResults:[{id:'scope-and-investigation',status:'pass',evidence:'URL filters, issue-to-site records and alert state update exercised.'}]});
});

test('plugin workspace is mobile safe and errors stay inspectable', async ({page}) => {
  await installPluginObservabilityHarness(page);
  await page.setViewportSize({width:390,height:844});
  await page.goto('/admin/plugin-observability');
  await expect(page.locator('[data-ui="plugin-problems"]')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.locator('[data-ui="plugin-error-group"]').getByRole('button', {name: /Inspect|排查/}).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('zero records keep monitoring alerts accessible and never claim health', async ({page}) => {
  await installPluginObservabilityHarness(page, {...pluginObservabilityData, totals:{...pluginObservabilityData.totals,events_total:0,error_total:0},plugins:[],sites:[],timeline:[],errors:[],recent_errors:[]});
  await page.goto('/admin/plugin-observability');
  await expect(page.getByText(/No records received in this scope|当前范围没有收到记录/)).toBeVisible();
  await page.getByRole('button', {name:/Alerts and more records|提醒与更多记录/}).click();
  await expect(page.locator('[data-ui="plugin-attention-item"]')).toHaveCount(1);
});

test('problem list summarizes recurring reports by site and plugin with exact drilldown', async ({page}, testInfo) => {
  await page.addInitScript(() => localStorage.setItem('locale', 'zh-CN'));
  const base = { ...pluginObservabilityData.errors[0], count: 2, plugin_slug: 'npcink-ai-client-adapter' };
  const proposal = { ...base, error_code: 'npcink_governance_core_proposal_not_approved', event_kind: 'adapter.core.request' };
  const latest = '2026-07-12T11:59:00Z';
  const errors = [
    proposal,
    { ...proposal, event_kind: 'adapter.openclaw.dispatch.failed', count: 3, last_seen_at: latest },
    { ...proposal, error_code: 'magick_ai_core_proposal_not_approved', event_kind: 'adapter.proposal.execute', count: 1 },
    { ...base, error_code: 'npcink_openclaw_adapter_core_read_authorization_required', event_kind: 'adapter.ability.run_read' },
    { ...base, error_code: 'npcink_openclaw_adapter_core_read_authorization_required', event_kind: 'adapter.openclaw.dispatch.failed', count: 1 },
    { ...base, error_code: 'rest_invalid_param', event_kind: 'adapter.openclaw.dispatch.failed' },
    { ...base, error_code: 'new_vendor_failure', event_kind: 'new.event', count: 1 },
    { ...base, error_code: 'another_vendor_failure', event_kind: 'another.new.event', count: 1 },
    { ...proposal, plugin_slug: 'npcink-governance-core', count: 1 },
    { ...proposal, site_id: 'secondary-site' },
  ];
  const site = pluginObservabilityData.sites[0];
  const sites = [
    { ...site, site_name: '主要站点', error_total: 14, health: { ...site.health, reasons: [] } },
    { ...site, site_id: 'secondary-site', site_name: '第二站点', error_total: 2, health: { ...site.health, reasons: [] } },
  ];
  await installPluginObservabilityHarness(page, {
    ...pluginObservabilityData, totals: { ...pluginObservabilityData.totals, error_total: 16 },
    sites, errors, recent_errors: [],
  });
  const historyRequests: URL[] = [];
  await page.route('**/api/admin/plugin-observability/history?*', route => {
    historyRequests.push(new URL(route.request().url()));
    return route.fulfill({ json: buildAdminApiEnvelope({
      items: [], page: 1, total: 0, pages: 1, totals: { events: 0, failed: 0, succeeded: 0 },
      snapshot: { at: pluginObservabilityData.generated_at, id: 8 },
    }) });
  });
  await page.setViewportSize({width: 1056, height: 640});
  await page.goto('/admin/plugin-observability');
  const scopes = page.locator('[data-ui="plugin-error-scope"]');
  await expect(scopes).toHaveCount(3);
  const mainScope = scopes.first();
  const rows = mainScope.locator('[data-ui="plugin-error-group"]');
  await expect(rows).toHaveCount(4);
  await expect(mainScope.getByText('主要站点', {exact:true})).toHaveCount(1);
  await expect(mainScope.getByText('AI 连接插件', {exact:true})).toHaveCount(1);
  await expect(mainScope.locator('th[scope="rowgroup"]')).toHaveAttribute('rowspan', '4');
  const named = (label: string) => rows.filter({ has: page.getByText(label, { exact: true }) });
  const proposalRow = named('提案尚未批准');
  await expect(proposalRow.locator('[data-ui="plugin-error-count"]')).toHaveText('6');
  await expect(proposalRow.locator('time')).toHaveAttribute('datetime', latest);
  await expect(named('读取需授权').locator('[data-ui="plugin-error-count"]')).toHaveText('3');
  await expect(named('请求参数无效').locator('[data-ui="plugin-error-count"]')).toHaveText('2');
  const unknownRow = named('未归类错误');
  await expect(unknownRow.locator('[data-ui="plugin-error-count"]')).toHaveText('2');
  await expect(scopes.nth(1).locator('[data-ui="plugin-error-count"]')).toHaveText('1');
  await expect(scopes.nth(2).getByText('第二站点', {exact:true})).toBeVisible();
  await expect(scopes.nth(2).locator('[data-ui="plugin-error-count"]')).toHaveText('2');
  await expect(mainScope).not.toContainText(/分组 [1-9]|读取能力数据|OpenClaw 分发失败|npcink_governance_core_proposal_not_approved|another_vendor_failure/);
  await expect(scopes.locator('code')).toHaveCount(0);
  await expect(page.locator('[data-ui="plugin-signal-table"]')).toBeInViewport({ratio: 1});
  await page.screenshot({path: testInfo.outputPath('plugin-summary-1056.png'), animations: 'disabled'});
  await page.setViewportSize({width: 1440, height: 900});
  await page.screenshot({path: testInfo.outputPath('plugin-summary-1440.png'), animations: 'disabled'});

  const inspect = proposalRow.getByRole('button', {name: '排查'});
  await inspect.click();
  const dialog = page.getByRole('dialog');
  const picker = dialog.getByRole('combobox', {name: '选择原始分组'});
  await expect(picker.locator('option')).toHaveCount(4);
  expect(historyRequests).toHaveLength(0);
  await picker.selectOption({label: '3. 执行提案 · 1 条失败上报'});
  await expect.poll(() => historyRequests.at(-1)?.searchParams.get('event_kind')).toBe('adapter.proposal.execute');
  expect(historyRequests.at(-1)?.searchParams.get('error_code')).toBe('magick_ai_core_proposal_not_approved');
  expect(historyRequests.at(-1)?.searchParams.get('site_id')).toBe('site_mvp');
  expect(historyRequests.at(-1)?.searchParams.get('plugin_slug')).toBe('npcink-ai-client-adapter');
  await dialog.getByText('原始编号与字段', {exact:true}).click();
  await expect(dialog.locator('details code').filter({hasText: /^magick_ai_core_proposal_not_approved$/})).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(inspect).toBeFocused();

  await unknownRow.getByRole('button', {name: '排查'}).click();
  await picker.selectOption({index: 2});
  await expect.poll(() => historyRequests.at(-1)?.searchParams.get('error_code')).toBe('another_vendor_failure');
  expect(historyRequests.at(-1)?.searchParams.get('event_kind')).toBe('another.new.event');
});

test('failed scope change clears obsolete data and retry loads requested scope', async ({page}) => {
  const harness = await installPluginObservabilityHarness(page);
  await page.goto('/admin/plugin-observability');
  await expect(page.locator('[data-ui="plugin-problems"]')).toBeVisible();
  harness.failNextRequest();
  await page.getByRole('button', {name:/^7 days$|^7 天$/}).click();
  await expect(page).toHaveURL(/window=168/);
  await expect(page.getByRole('alert').filter({hasText:/加载数据失败|Failed to load data\./})).toBeVisible();
  await expect(page.locator('[data-ui="plugin-problems"]')).toHaveCount(0);
  await expect(page.getByText('temporary plugin telemetry failure', { exact: true })).toHaveCount(0);
  await page.getByRole('button', {name:/^Refresh$|^刷新$/}).click();
  await expect(page.locator('[data-ui="plugin-problems"]')).toBeVisible();
});

test('Chinese labels explain known events and retain original identifiers', async ({page}) => {
  await page.addInitScript(() => localStorage.setItem('locale','zh-CN'));
  await installPluginObservabilityHarness(page, {...pluginObservabilityData, errors:[{...pluginObservabilityData.errors[0],error_code:'runtimecanceled',event_kind:'addon.media_recognition.failed'}],recent_errors:[]});
  await page.goto('/admin/plugin-observability?window=168');
  await expect(page.getByRole('heading',{name:'插件观测',exact:true})).toBeVisible();
  await expect(page.locator('[data-ui="plugin-problems"]')).toContainText('运行被取消');
  const problems = page.locator('[data-ui="plugin-problems"]');
  await expect(problems).not.toContainText('媒体识别失败');
  await expect(problems).toContainText('云端增强插件');
  await problems.getByRole('button', { name: '排查' }).click();
  await expect(page.getByRole('dialog')).toContainText('媒体识别失败');
});

test('successful report exposes linked execution separately from receipt time', async ({ page }, testInfo) => {
  const browserEvidence = observeAdminBrowserEvidence(page);
  await page.setViewportSize({ width: 1440, height: 1050 });
  await installPluginObservabilityHarness(page, { ...pluginObservabilityData,
    recent_activity: [{ event_id: 'evt-linked', site_id: 'site_mvp',
      plugin_slug: 'npcink-cloud-addon', event_kind: 'addon.editor_assist.generation.presented',
      status: 'ok', received_at: '2026-07-12T08:42:53Z',
      run: { run_id: 'run-linked', status: 'succeeded', started_at: '2026-07-12T08:10:06Z',
        finished_at: '2026-07-12T08:10:22Z', error_code: '' } }],
  });
  await page.goto('/admin/plugin-observability');
  const activity = page.locator('[data-ui="plugin-recent-activity"]');
  await expect(activity).toBeHidden();
  await page.getByText(/Recent report sample and linked runs|近期上报样本与关联运行/, { exact: true }).click();
  await expect(activity).toContainText(/Succeeded|成功/);
  await expect(activity.getByText('run-linked', { exact: true })).not.toBeVisible();
  await expect(activity.getByRole('link', { name: /Inspect this run|查看此运行/ })).toBeVisible();
  await expect(activity.locator('[data-ui="linked-run"] > p')).toContainText(/Succeeded|成功/);
  await activity.getByText(/Run details|运行详情/, { exact: true }).click();
  await expect(activity.getByText('run-linked', { exact: true })).toBeVisible();
  await expect(activity).toContainText(/Execution started|实际开始/);
  await expect(activity).toContainText(/Report received|收到上报/);
  await activity.getByText(/Run details|运行详情/, { exact: true }).click();
  for (const width of [1440, 1056]) {
    await page.setViewportSize({ width, height: width === 1440 ? 1050 : 900 });
    await expect(activity.getByRole('link', { name: /Inspect this run|查看此运行/ })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await testInfo.attach(`linked-run-${width}`, { body: await page.screenshot({ path: testInfo.outputPath(`linked-run-${width}.png`) }), contentType: 'image/png' });
  }
  expect(browserEvidence.consoleErrors).toEqual([]);
  writeFileSync(testInfo.outputPath('linked-run-review.json'), JSON.stringify({
    route: '/admin/plugin-observability', page_model: 'diagnostic', scope: 'linked-run status and navigation only',
    source_revision: execFileSync('git', ['rev-parse', 'HEAD'], { encoding: 'utf8' }).trim(), source_dirty: true,
    environment: process.env.NPCINK_CLOUD_FRONTEND_BASE_URL || 'local', data_mode: 'mocked', viewports: [{ width: 1440, height: 1050 }, { width: 1056, height: 900 }],
    tested_states: ['ready', 'linked-run', 'technical-details-open-and-closed', 'pc-narrow'],
    results: { direct_navigation: 'pass', visible_status: 'pass', technical_detail_retained: 'pass', no_horizontal_overflow: 'pass', human_visual_review: 'review_required' },
    screenshot_paths: ['linked-run-1440.png', 'linked-run-1056.png'],
    console_errors: browserEvidence.consoleErrors, network_failures: browserEvidence.networkFailures, human_acceptance: 'pending',
  }, null, 2));
});

test('recent reports preview five without reordering and expand without fetching history', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1440, height: 1050 });
  let historyRequests = 0;
  page.on('request', request => { if (request.url().includes('/plugin-observability/history?')) historyRequests += 1; });
  const harness = await installPluginObservabilityHarness(page, {
    ...pluginObservabilityData,
    recent_activity: Array.from({ length: 12 }, (_, index) => ({
      event_id: `evt-preview-${index}`, site_id: 'site_mvp', plugin_slug: 'npcink-cloud-addon',
      event_kind: `preview_event_${index}`, status: 'ok', received_at: '2026-07-12T11:58:00Z',
      run: index === 11 ? { run_id: 'run-preview-last', status: 'succeeded', started_at: '2026-07-12T11:57:00Z', finished_at: '2026-07-12T11:57:30Z' } : null,
    })),
  });
  await page.goto('/admin/plugin-observability');
  const recent = page.locator('[data-ui="plugin-recent-activity"]');
  const records = recent.locator('[data-ui="plugin-recent-record"]');
  await expect(recent).toBeHidden();
  await page.getByText(/Recent report sample and linked runs|近期上报样本与关联运行/, { exact: true }).click();
  await expect(records).toHaveCount(5);
  await expect(records.first()).toContainText('preview_event_0');
  await expect(records.last()).toContainText('preview_event_4');
  await expect(recent.locator('[data-ui="plugin-unlinked-note"]')).toHaveCount(1);
  const reads = harness.getUrls().length;
  await recent.getByRole('button', { name: /Show all returned reports|展开本次返回的全部记录/ }).click();
  await expect(records).toHaveCount(12);
  expect(harness.getUrls().length).toBe(reads);
  expect(historyRequests).toBe(0);
  await records.last().locator('summary').click();
  await expect(records.last().getByText('run-preview-last', { exact: true })).toBeVisible();
  await expect(records.last().getByRole('link')).toHaveAttribute('href', /run_id=run-preview-last/);
  await recent.getByRole('button', { name: /Show latest 5|收起为最近 5 条/ }).click();
  await expect(records).toHaveCount(5);
  await recent.getByRole('button', { name: /Show all returned reports|展开本次返回的全部记录/ }).click();
  await recent.getByRole('combobox', { name: /Recent event category|近期事件类别/ }).selectOption('status');
  await expect(records).toHaveCount(5);
  await expect.poll(() => harness.getUrls().at(-1)).toContain('activity_category=status');
  await expect(recent).toBeVisible();
  expect(historyRequests).toBe(0);
  for (const width of [1440, 900]) {
    await page.setViewportSize({ width, height: 1050 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: `/tmp/admin-hierarchy-plugin-${width}.png`, fullPage: true });
  }
});


test('plugin obs keeps site signals visible and sends the exact scope to the one retained records destination', async ({page}, testInfo) => {
  const fixtureSite = pluginObservabilityData.sites[0];
  const failedSite = { ...fixtureSite, health: { ...fixtureSite.health, reasons: ['plugin_observability.error_rate_elevated'] } };
  const quietSite = { ...failedSite, site_id: 'site-quiet', events_total: 3, ok_total: 3, error_total: 0, health: { ...failedSite.health, reasons: [] } };
  const staleSite = { ...quietSite, site_id: 'site-stale', last_seen_at: '2026-07-10T09:00:00Z', health: { ...quietSite.health, reasons: ['plugin_observability.reporting_stale'] } };
  const ungroupedSite = { ...failedSite, site_id: 'site-ungrouped', events_total: 10, ok_total: 6, error_total: 4 };
  await page.addInitScript(() => localStorage.setItem('locale', 'zh-CN'));
  await installPluginObservabilityHarness(page, {
    ...pluginObservabilityData,
    totals: { ...pluginObservabilityData.totals, ok_total: 32, error_total: 8, success_rate: 0.8, active_site_count: 4 },
    sites: [failedSite, quietSite, staleSite, ungroupedSite],
  });
  const historyRequests: URL[] = [];
  await page.route('**/api/admin/plugin-observability/history?*', route => {
    historyRequests.push(new URL(route.request().url()));
    return route.fulfill({ json: buildAdminApiEnvelope({
      items: [{ site_id: 'site_mvp', plugin_slug: 'npcink-cloud-addon', event_kind: 'runtime_request', received_at: '2026-07-12T11:58:00Z', events: 4, failed: 4 }],
      page: 1, total: 1, pages: 1, totals: { events: 4, failed: 4, succeeded: 0 }, snapshot: { at: '2026-07-12T12:00:00Z', id: 8 },
    }) });
  });
  await page.setViewportSize({ width: 1440, height: 1050 });
  await page.goto('/admin/plugin-observability?window=72&plugin=npcink-cloud-addon');
  const problems = page.locator('[data-ui="plugin-problems"]');
  const sites = page.locator('[data-ui="plugin-sites"]');
  const groups = problems.locator('[data-ui="plugin-error-group"]');
  const siteSignals = problems.locator('[data-ui="plugin-site-signal"]');
  await expect(groups).toHaveCount(1);
  await expect(groups).not.toContainText('provider_timeout');
  await expect(problems.locator('[data-ui="plugin-problems-sample-limit"]')).toHaveText(/4 \/ 8/);
  await expect(siteSignals).toHaveCount(2);
  await expect(siteSignals.filter({ hasText: 'site-stale' })).toContainText('较久没有收到上报');
  await expect(siteSignals.filter({ hasText: 'site-ungrouped' })).toContainText('有失败上报未分组');
  await expect(problems.getByText('site_mvp', {exact:true})).toHaveCount(1);
  await expect(problems).not.toContainText('site-quiet');
  await expect(sites).toBeHidden();
  await expect(page.locator('[data-ui="plugin-recent-activity"]')).toBeHidden();
  expect(historyRequests).toHaveLength(0);
  await page.screenshot({path: testInfo.outputPath('plugin-default-1440.png')});
  await page.setViewportSize({ width: 1056, height: 640 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await expect(problems.locator('table')).toBeInViewport({ ratio: 1 });
  await expect(siteSignals.last().getByRole('button')).toBeInViewport({ ratio: 1 });
  const recordsLink = page.getByRole('link', {name:'查看完整插件记录'});
  await expect(recordsLink).toBeInViewport();
  await page.screenshot({path: testInfo.outputPath('plugin-default-1056.png')});
  await page.emulateMedia({ colorScheme: 'dark' });
  await expect(page.locator('html')).toHaveClass(/dark/);
  await page.screenshot({path: testInfo.outputPath('plugin-default-dark.png')});
  const allSites = page.getByText('全部上报站点', {exact:true});
  await allSites.press('Enter');
  await expect(sites.getByText('site-quiet', {exact:true})).toBeVisible();
  await allSites.click();
  await expect(sites).toBeHidden();
  const filter = page.getByRole('combobox', { name: '按站点筛选' });
  await filter.fill('site_mvp');
  await expect(page.locator('[data-ui="plugin-obs-header-disclaimer"]')).toContainText('当前站点:');
  await filter.press('Enter');
  await expect(page).toHaveURL(/site=site_mvp/);

  await recordsLink.click();
  await expect(page).toHaveURL(url => url.pathname === '/admin/usage-statistics' && url.searchParams.get('group') === 'plugins');
  await expect(page.getByRole('button', {name:'3 天', exact:true})).toHaveAttribute('aria-pressed', 'true');
  await expect(page.locator('[data-ui="usage-all-plugin-records"]')).toContainText('含技术验证记录');
  await expect(page.locator('[data-ui="usage-recent-activity"] tbody tr')).toHaveCount(1);
  const request = historyRequests.at(-1)!.searchParams;
  expect([request.get('window_hours'), request.get('site_id'), request.get('plugin_slug'), request.get('record_scope')]).toEqual(['72', 'site_mvp', 'npcink-cloud-addon', 'all']);
  await page.reload();
  await expect(page.locator('[data-ui="usage-all-plugin-records"]')).toBeVisible();
  await page.getByRole('link', {name:'返回插件观测'}).click();
  await expect(page).toHaveURL(url => url.pathname === '/admin/plugin-observability' && url.searchParams.get('window') === '72' && url.searchParams.get('site') === 'site_mvp' && url.searchParams.get('plugin') === 'npcink-cloud-addon');
  await expect(groups).toHaveCount(1);
});

test('reported-zero keeps the verification caveat visible without an empty problem table', async ({page}) => {
  await installPluginObservabilityHarness(page, { ...pluginObservabilityData, totals: {...pluginObservabilityData.totals,error_total:0}, sites:[], errors:[] });
  await page.goto('/admin/plugin-observability');
  const scope = page.locator('[data-ui="plugin-obs-header-disclaimer"]');
  await expect(scope).toContainText(/0 条失败上报|0 failed reports/);
  await expect(scope).toContainText(/没有上报错误不代表|does not mean all features are verified/);
  await expect(page.locator('[data-ui="plugin-problems"]')).toHaveCount(0);
});


test('zero failures still shows independent site clues and missing error breakdown stays explicit', async ({page}) => {
  const site = pluginObservabilityData.sites[0];
  const stale = { ...site, error_total: 0, health: { ...site.health, reasons: ['plugin_observability.reporting_stale'] } };
  const zero = { ...pluginObservabilityData, totals: { ...pluginObservabilityData.totals, error_total: 0 }, sites: [stale], errors: [] };
  await installPluginObservabilityHarness(page, zero);
  await page.route('**/api/admin/plugin-observability?*', route => route.fulfill({ json: buildAdminApiEnvelope(
    new URL(route.request().url()).searchParams.get('window_hours') === '72'
      ? { ...zero, totals: {...zero.totals, error_total: 4}, sites: [site] }
      : zero,
  ) }));
  await page.goto('/admin/plugin-observability');
  await expect(page.locator('[data-ui="plugin-obs-header-disclaimer"]')).toContainText(/0 条失败上报|0 failed reports/);
  const signal = page.locator('[data-ui="plugin-site-signal"]');
  await expect(signal).toContainText(/较久没有收到上报|No recent reports/);
  await expect(signal.getByRole('cell').nth(2)).toHaveText('—');
  await page.getByRole('button', {name:/^3 days$|^3 天$/}).click();
  await expect(page.locator('[data-ui="plugin-problems"]')).toContainText(/当前没有对应明细|no breakdown was returned/);
  await expect(signal.getByRole('cell').nth(2)).toHaveText('4');
});

for (const width of [1440, 1056]) {
  test(`plugin breakdown keeps counts together without a duplicate chart at ${width}px`, async ({ page }, testInfo) => {
    await installPluginObservabilityHarness(page);
    await page.setViewportSize({ width, height: width === 1440 ? 1050 : 640 });
    await page.goto('/admin/plugin-observability');
    await expect(page.locator('[data-ui="plugin-problems"]')).toBeVisible();
    await page.getByRole('button', { name: /Alerts and more records|提醒与更多记录/ }).click();
    const drawer = page.getByRole('dialog');
    const counts = drawer.getByText(/24 reported records, including 4 errors|24 条上报记录，其中 4 条错误/);
    await counts.scrollIntoViewIfNeeded();
    await expect(counts).toBeInViewport();
    await expect(drawer.getByText(/83\.3%/)).toHaveCount(1);
    await expect(drawer.locator('canvas')).toHaveCount(0);
    expect(await drawer.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`plugin-counts-${width}.png`) });
  });
}
