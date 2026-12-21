import { test, expect } from '@playwright/test';
import { installAdminMocks, buildAdminApiEnvelope } from './helpers/admin-operator-fixture';
import { observeAdminBrowserEvidence, writeAdminVisualReceipt } from './helpers/admin-visual-receipt';

test.use({ timezoneId: 'Asia/Shanghai' });

test('usage counts, period filters and source failure stay honest', async ({ page }, testInfo) => {
  const evidence = observeAdminBrowserEvidence(page);
  await page.setViewportSize({ width: 1440, height: 1050 });
  await installAdminMocks(page);
  let pluginFail = false;
  let runtimeFail = false;
  let truncated = false;
  let emptyRuntime = false;
  const requests: string[] = [];
  const row = { id: 'site-a', runs: 12, failed: 2, success_rate: 0.75, avg_latency_ms: 10000000, succeeded_avg_latency_ms: 1200, failed_avg_latency_ms: 60000000 };
  const highVolume = { ...row, id: 'site-b', runs: 40, failed: 0, success_rate: 1 };
  await page.route('**/api/admin/runtime-telemetry*', route => {
    const requestUrl = route.request().url();
    requests.push(requestUrl);
    const filtered = new URL(requestUrl).searchParams.has('site_id');
    if (runtimeFail) return route.fulfill({ status: 503, json: {} });
    if (emptyRuntime) return route.fulfill({ json: buildAdminApiEnvelope({
      generated_at: '2026-09-10T12:00:00Z', usage_statistics: { runs: 0, failed: 0, sites: [], functions: [] },
    }) });
    return route.fulfill({ json: buildAdminApiEnvelope({ generated_at: '2026-09-10T12:00:00Z', window: { since: '2026-09-03T12:00:00Z', until: '2026-09-10T12:00:00Z' }, usage_statistics: { ...row, runs: filtered ? row.runs : row.runs + highVolume.runs, active_sites: filtered ? 1 : 2, latency_samples: 10, possibly_truncated: truncated, sites: filtered ? [row] : [highVolume, row], functions: [{ ...row, id: 'wp-ai.classification' }], timeline: [{ ...row, day: '2026-09-10' }], comparison: { sites: { series: [{ id: 'site-a', points: [{ day: '2026-09-10', runs: 12, failed: 2 }] }], other: [], group_count: 1 }, functions: { series: [{ id: 'wp-ai.classification', points: [{ day: '2026-09-10', runs: 12, failed: 2 }] }], other: [], group_count: 1 } } } }) });
  });
  await page.route('**/api/admin/plugin-observability*', route => route.fulfill(pluginFail ? { status: 503, json: {} } : { json: buildAdminApiEnvelope({ generated_at: '2026-09-10T12:00:00Z', totals: { events_total: 23, active_site_count: 1 }, plugins: [{ plugin_slug: 'test-plugin', events_total: 23, error_total: 1, success_rate: 22 / 23, avg_latency_ms: 200 }], recent_activity: [
    { event_id: 'event-1', plugin_slug: 'npcink-cloud-addon', site_id: 'site-a', status: 'ok', received_at: '2026-09-10T12:00:00Z', event_kind: route.request().url().includes('record_scope=test') ? 'validation.technical_monitoring_only' : 'addon.monitoring.state_projected' },
    { event_id: 'event-2', plugin_slug: 'npcink-cloud-addon', site_id: 'site-a', status: 'ok', received_at: '2026-09-10T11:00:00Z', event_kind: route.request().url().includes('record_scope=test') ? 'validation.technical_monitoring_only' : 'addon.monitoring.state_projected' },
  ], timeline: [{ bucket_start_at: '2026-09-10T12:00:00Z', events_total: 23, error_total: 1 }] }) }));
  await page.route('**/api/admin/plugin-observability/history?*', route => route.fulfill(pluginFail ? { status: 503, json: {} } : { json: buildAdminApiEnvelope({ items: [{ site_id: 'site-a', plugin_slug: 'npcink-cloud-addon', event_kind: route.request().url().includes('record_scope=test') ? 'validation.technical_monitoring_only' : 'addon.monitoring.state_projected', received_at: '2026-09-10T12:00:00Z', events: 2, failed: 0 }], page: 1, pages: 1, total: 1, totals: { events: 2, failed: 0, succeeded: 2 }, snapshot: { at: '2026-09-10T12:00:00Z', id: 2 } }) }));
  await page.goto('/admin/usage-statistics');
  const toolbar = page.locator('[data-ui="usage-statistics-toolbar"]');
  const scope = page.locator('[data-ui="usage-summary"]');
  const table = page.locator('[data-ui="usage-breakdown"]');
  const references = page.locator('[data-ui="usage-definitions"]');
  const dimensions = page.getByRole('navigation', { name: /Statistics dimension|统计维度/ });
  const referenceToggle = page.getByRole('button', { name: /Statistics reference|统计参考/ });
  const siteTab = dimensions.getByRole('link', { name: /^Sites$|^站点$/ });
  const runtimeTab = dimensions.getByRole('link', { name: /^Runtime types$|^运行类型$/ });
  const pluginTab = dimensions.getByRole('link', { name: /^Plugin records$|^插件记录$/ });
  const refresh = page.getByRole('button', { name: /^Refresh$|^刷新$/ });

  await expect(scope).toContainText(/52 次运行|52 runs/);
  await expect(scope).toContainText(/2 次失败|2 failed/);
  await expect(page.locator('[data-ui="backoffice-page-freshness"]')).toContainText('20:00');
  await expect(siteTab).toHaveAttribute('aria-current', 'page');
  await expect(dimensions.locator('[aria-current="page"]')).toHaveCount(1);
  await expect(toolbar.getByRole('tablist')).toHaveCount(0);
  await expect(referenceToggle).toHaveAttribute('aria-expanded', 'false');
  await expect(references).toBeHidden();
  await expect(table.getByRole('columnheader')).toHaveCount(4);
  await expect(table.getByRole('link', { name: /(?:Site diagnostics|站点诊断).*site-a/ })).toHaveAttribute('href', '/admin/troubleshooting?window=336&from=usage-statistics&site=site-a');
  await expect(table.getByRole('columnheader').nth(2)).toHaveAttribute('aria-sort', 'descending');
  await expect(table.locator('tbody tr').first()).toContainText('site-a');
  await expect(table.locator('tbody code')).toHaveCount(0);
  const firstRow = await table.locator('tbody tr').first().boundingBox();
  expect(firstRow!.y + firstRow!.height).toBeLessThan(1050);
  await page.screenshot({ path: testInfo.outputPath('table-ready.png'), fullPage: true, animations: 'disabled' });

  await page.setViewportSize({ width: 1280, height: 900 });
  expect(await toolbar.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  await expect(table.getByRole('link', { name: /(?:Site diagnostics|站点诊断).*site-a/ })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('table-1280.png'), fullPage: true, animations: 'disabled' });
  await page.setViewportSize({ width: 1440, height: 1050 });

  await table.getByRole('link', { name: /Sort by run count|按运行次数排序/ }).click();
  await expect(page).toHaveURL(/sort=volume/);
  await expect(table.getByRole('columnheader').nth(1)).toHaveAttribute('aria-sort', 'descending');
  await expect(table.locator('tbody tr').first()).toContainText('site-b');
  await page.reload();
  await expect(table.locator('tbody tr').first()).toContainText('site-b');
  await table.getByRole('link', { name: /Sort by failure count|按失败次数排序/ }).click();
  await expect(page).toHaveURL(/sort=failures/);
  await expect(table.getByRole('columnheader').nth(2)).toHaveAttribute('aria-sort', 'descending');
  await expect(table.locator('tbody tr').first()).toContainText('site-a');

  await referenceToggle.focus();
  await page.keyboard.press('Enter');
  await expect(referenceToggle).toHaveAttribute('aria-expanded', 'true');
  await expect(references).toBeVisible();
  // The API still returns comparison series for local AI; the Web keeps one table.
  await expect(page.getByRole('main').getByRole('table')).toHaveCount(1);
  await expect(references.locator('canvas, [data-ui="dimension-trend"]')).toHaveCount(0);
  await expect(references.getByRole('combobox')).toHaveCount(0);
  await expect(references).toContainText(/处理中任务|processing tasks/);
  await expect(references).toContainText('1.2');
  await expect(references).not.toContainText('10,000');
  await expect(table.getByRole('columnheader')).toHaveCount(6);
  await expect(table.locator('tbody')).toContainText('75%');
  await expect(table.locator('tbody code').first()).toHaveText('site-a');
  await expect(table.locator('tbody')).toContainText(/失败: 60|Failed: 60/);
  await page.screenshot({ path: testInfo.outputPath('reference-open.png'), fullPage: true, animations: 'disabled' });
  await referenceToggle.click();
  await expect(referenceToggle).toHaveAttribute('aria-expanded', 'false');
  await expect(references).toBeHidden();
  await expect(table.getByRole('columnheader')).toHaveCount(4);

  // Use the real links on the page, carrying the active site, period and review start into diagnostics.
  const since = '2026-09-08T00:00:00Z';
  await page.goto(`/admin/usage-statistics?window=720&site=site-a&since=${encodeURIComponent(since)}`);
  await expect.poll(() => requests.some(url => {
    const query = new URL(url).searchParams;
    return query.get('recent_minutes') === '43200' && query.get('site_id') === 'site-a' && query.get('since') === since;
  })).toBe(true);
  await runtimeTab.click();
  await expect(runtimeTab).toHaveAttribute('aria-current', 'page');
  await expect(table).toContainText(/Editorial notes|编辑建议/);
  await referenceToggle.click();
  await expect(references).toContainText(/处理中任务|processing tasks/);
  await expect(page.getByRole('main').getByRole('table')).toHaveCount(1);
  await expect(references.locator('canvas, [data-ui="dimension-trend"]')).toHaveCount(0);
  await referenceToggle.click();
  await table.getByRole('link', { name: /Runtime type diagnostics|运行类型诊断/ }).click();
  await expect(page).toHaveURL(url => url.pathname === '/admin/troubleshooting'
    && url.searchParams.get('window') === '720' && url.searchParams.get('site') === 'site-a'
    && url.searchParams.get('since') === since && url.searchParams.get('function') === 'wp-ai.classification');
  await expect(page.getByRole('heading', { name: /Runtime diagnostics|运行诊断/, exact: true })).toBeVisible();
  await page.goBack();
  await expect(runtimeTab).toHaveAttribute('aria-current', 'page');
  await expect(table).toContainText(/Editorial notes|编辑建议/);

  await pluginTab.click();
  const events = page.locator('[data-ui="usage-recent-activity"]');
  await expect(pluginTab).toHaveAttribute('aria-current', 'page');
  await expect(events.locator('tbody tr')).toHaveCount(1);
  await expect(scope).toContainText(/不是 Cloud 运行次数|not Cloud runs/);
  await expect(table).toHaveCount(0);
  await expect(references).toBeHidden();
  await referenceToggle.click();
  await expect(references).toContainText(/同一快照|one snapshot/);
  await expect(references).not.toContainText(/处理中任务|processing tasks/);
  await references.getByRole('link', { name: /View technical validation records|查看技术验证记录/ }).click();
  await expect(page).toHaveURL(/records=test/);
  await expect(page.locator('[data-ui="usage-test-scope"]')).toContainText(/Technical validation records|技术验证记录/);
  await events.locator('tbody details summary').first().click();
  await expect(events.locator('tbody details dd').first()).toHaveText('validation.technical_monitoring_only');
  await page.reload();
  await expect(page.locator('[data-ui="usage-test-scope"]')).toBeVisible();
  await expect(references).toBeHidden();
  await page.getByRole('link', { name: /Back to activity records|返回运行记录/ }).click();
  await expect(page.locator('[data-ui="usage-test-scope"]')).toHaveCount(0);
  await page.getByRole('button', { name: /^14 days$|^14 天$/ }).click();
  await expect(page).toHaveURL(/window=336/);
  await page.reload();
  await expect(page.getByRole('button', { name: /^14 days$|^14 天$/ })).toHaveAttribute('aria-pressed', 'true');
  await expect(pluginTab).toHaveAttribute('aria-current', 'page');
  await expect(events.locator('tbody tr')).toHaveCount(1);
  await page.screenshot({ path: testInfo.outputPath('plugin-records.png'), fullPage: true, animations: 'disabled' });

  pluginFail = true;
  await refresh.click();
  await expect(events.getByRole('alert')).toContainText(/History could not be loaded|记录加载失败/);
  await expect(events.locator('tbody tr')).toHaveCount(0);
  pluginFail = false;
  runtimeFail = true;
  await siteTab.click();
  await refresh.click();
  await expect(scope.getByRole('alert')).toContainText(/Failures are unknown|失败情况未知/);
  await expect(scope).not.toContainText(/0 次失败|0 failed/);
  await expect(page.locator('[data-ui="backoffice-page-freshness"]')).toHaveCount(0);
  await referenceToggle.click();
  await expect(references).toBeVisible();
  await expect(references).not.toContainText(/Runtime statistics unavailable|运行统计暂不可用/);
  await expect(scope.getByRole('alert')).toBeVisible();
  await expect(table).toHaveCount(0);
  await referenceToggle.click();

  runtimeFail = false;
  emptyRuntime = true;
  await refresh.click();
  await expect(scope).toContainText(/No run records|暂无运行记录/);
  await expect(scope.getByRole('alert')).toHaveCount(0);
  await expect(table).toHaveCount(0);

  emptyRuntime = false;
  truncated = true;
  await refresh.click();
  await expect(scope.locator('[data-ui="usage-sample-limit"]')).toBeVisible();
  await expect(references).toBeHidden();
  await expect(page.locator('[data-ui="usage-source-note"]')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('table-truncated.png'), fullPage: true, animations: 'disabled' });
  await page.emulateMedia({ colorScheme: 'dark' });
  await expect(page.locator('html')).toHaveClass(/dark/);
  await page.screenshot({ path: testInfo.outputPath('table-dark.png'), fullPage: true, animations: 'disabled' });
  await page.emulateMedia({ colorScheme: 'light' });
  await expect(page.locator('html')).not.toHaveClass(/dark/);

  await writeAdminVisualReceipt({ page, testInfo, dataMode: 'mocked', route: '/admin/usage-statistics', pageModel: 'diagnostic', testedStates: ['ready', 'filtered', 'partial_error', 'empty', 'truncated'], pageTitle: page.getByRole('heading', { name: /Runtime observation|运行观测/, exact: true }), workingSurface: page.locator('[data-ui="usage-statistics-workspace"]'), browserEvidence: evidence, humanAcceptance: 'pending', expectedConsoleErrors: [/503/], routeRuleResults: [
    { id: 'single-primary-action', status: 'not_applicable', evidence: 'read-only navigation, refresh and opt-in references' },
    { id: 'textual-status', status: 'pass', evidence: 'unknown, empty and truncated states visible independently of references' },
    { id: 'action-object-proximity', status: 'pass', evidence: 'clicked row action reaches diagnostics with site, period, review start and profile intact' },
    { id: 'distinct-interaction-states', status: 'pass', evidence: 'one aria-current dimension; keyboard opens the reference and the expanded state matches visibility' },
    { id: 'dialog-focus-recovery', status: 'not_applicable', evidence: 'no dialog' },
    { id: 'context-stability', status: 'pass', evidence: 'return restores table dimension; technical-validation record scope and window survive reload' },
  ], interactionResults: [{ id: 'filters-and-partial-failure', status: 'pass', evidence: 'period requests, scope-preserving diagnostic navigation, reference toggle and source failures verified' }] });
});
