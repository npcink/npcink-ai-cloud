import { expect, test } from '@playwright/test';
import { buildAdminApiEnvelope, installAdminMocks } from './helpers/admin-operator-fixture';
import { observeAdminBrowserEvidence, writeAdminVisualReceipt } from './helpers/admin-visual-receipt';

test('four observation views share time and site scope with one selected tab', async ({ page }, testInfo) => {
  const evidence = observeAdminBrowserEvidence(page);
  await page.setViewportSize({ width: 1440, height: 1050 });
  await installAdminMocks(page);
  const requests: string[] = [];
  page.on('request', request => { if (request.url().includes('/api/admin/')) requests.push(request.url()); });
  for (const path of ['media-observability', 'vector-observability']) {
    await page.route(`**/api/admin/${path}?*`, route => route.fulfill({ json: buildAdminApiEnvelope({ generated_at: '2026-09-16T02:00:00Z', totals: {}, window: { hours: Number(new URL(route.request().url()).searchParams.get('window_hours')) } }) }));
  }
  const tabs = page.locator('[data-ui="admin-observability-tabs"]');
  const period = page.getByRole('group', { name: /Observation period|观测时间范围/ });
  await page.goto('/admin/usage-statistics?view=quality&window=336&site=site-a');
  await expect(tabs.locator('[aria-current="page"]')).toHaveText(/Editorial quality evidence|编辑质量证据/);
  await expect(tabs.locator('[aria-current="page"]')).toHaveCount(1);
  await expect(period).toHaveCount(1);
  await expect(period.getByRole('button', { pressed: true })).toHaveText(/14/);
  await expect(page.locator('[data-ui="editor-assist-quality-panel"]')).toContainText('65');
  expect(requests.filter(url => /\/api\/admin\/(runtime-telemetry|plugin-observability)\?/.test(url))).toHaveLength(0);
  await expect.poll(() => requests.some(url => url.includes('editor-assist-quality?') && url.includes('window_hours=336') && url.includes('site_id=site-a'))).toBe(true);
  await page.screenshot({ path: testInfo.outputPath('quality-1440.png'), fullPage: true, animations: 'disabled' });

  for (const [label, path] of [[/Media observability|媒体观测/, 'media-observability'], [/Vector observability|向量观测/, 'vector-observability'], [/Runtime observation|运行观测/, 'usage-statistics']] as const) {
    await tabs.getByRole('link', { name: label, exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/admin/${path}\\?window=336&site=site-a$`));
    await expect(tabs.locator('[aria-current="page"]')).toHaveCount(1);
    await expect(tabs.locator('[aria-current="page"]')).toHaveText(label);
    await expect(period.getByRole('button', { pressed: true })).toHaveText(/14/);
    if (path !== 'usage-statistics') await expect.poll(() => requests.some(url => url.includes(`/api/admin/${path}?`) && url.includes('window_hours=336') && url.includes('site_id=site-a'))).toBe(true);
  }
  await period.getByRole('button', { name: /^30 天$|^30 days$/ }).click();
  await expect(page).toHaveURL(/window=720&site=site-a/);
  await expect.poll(() => requests.some(url => url.includes('runtime-telemetry?') && url.includes('recent_minutes=43200') && url.includes('site_id=site-a'))).toBe(true);
  expect(requests.some(url => url.includes('plugin-observability?'))).toBe(false); // History loads only in its active view.
  await page.reload();
  await expect(period.getByRole('button', { pressed: true })).toHaveText(/30/);
  await page.goBack();
  await expect(period.getByRole('button', { pressed: true })).toHaveText(/14/);
  await page.goForward();
  await expect(period.getByRole('button', { pressed: true })).toHaveText(/30/);

  await tabs.getByRole('link', { name: /Editorial quality evidence|编辑质量证据/ }).click();
  await expect(page.locator('[data-ui="editor-assist-quality-panel"]')).toContainText('65');
  await expect(tabs.locator('[aria-current="page"]')).toHaveCount(1);
  await expect(page.locator('[data-ui="usage-definitions"]')).toHaveCount(0);
  const trend = page.locator('[data-ui="editor-quality-trend-samples"]');
  await expect(trend).not.toHaveAttribute('open', '');
  for (const [width, height] of [[1440, 1050], [1056, 640]]) {
    await page.setViewportSize({ width, height });
    await page.reload();
    const firstCandidate = page.locator('[data-ui="editor-assist-quality-candidate-table"] tbody tr').first();
    await expect(firstCandidate).toBeInViewport();
    await expect(page.locator('[data-ui="editor-quality-sample-limit"]')).toContainText(/观察中|Observing/);
    await expect(trend.getByRole('table', { includeHidden: true })).toBeHidden();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`quality-problems-${width}.png`), animations: 'disabled' });
  }
  await trend.locator('summary').press('Enter');
  await page.setViewportSize({ width: 1920, height: 1080 });
  await expect(trend.getByRole('table')).toBeVisible();
  await expect(trend.locator('tbody tr')).toHaveCount(7);
  expect(await trend.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath('quality-1920.png'), fullPage: true, animations: 'disabled' });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(() => page.locator('.admin-shell-content').evaluate(element => getComputedStyle(element).paddingLeft)).toBe('0px');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath('quality-narrow.png'), fullPage: true, animations: 'disabled' });
  await page.setViewportSize({ width: 1440, height: 1050 });
  await page.route('**/api/admin/editor-assist-quality?*', route => route.fulfill({ status: 503, json: {} }));
  await page.getByRole('button', { name: /^刷新$|^Refresh$/ }).click();
  await expect(page.locator('[data-ui="editor-assist-quality-panel"] [role="alert"]')).toHaveText(/Failed to load editor-assist quality|加载编辑辅助质量数据失败/);
  await expect(period.getByRole('button', { pressed: true })).toHaveText(/30/);
  await expect(page.locator('[data-ui="editor-assist-quality-export"]')).toBeDisabled();
  await expect(page.locator('[data-ui="editor-quality-rate"]')).toHaveCount(0);
  await expect(page.locator('[data-ui="editor-assist-quality-candidate-table"]')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('quality-error-1440.png'), fullPage: true });
  await writeAdminVisualReceipt({ page, testInfo, route: '/admin/usage-statistics', pageModel: 'diagnostic', testedStates: ['ready', 'filtered', 'partial_error'], pageTitle: page.getByRole('heading', { name: /Editorial quality evidence|编辑质量证据/, exact: true }), workingSurface: page.locator('[data-ui="editor-assist-quality-panel"]'), browserEvidence: evidence, dataMode: 'mocked', humanAcceptance: 'pending', expectedConsoleErrors: [/503/], routeRuleResults: [
    { id: 'single-primary-action', status: 'not_applicable', evidence: 'read-only observation views' },
    { id: 'textual-status', status: 'pass', evidence: 'quality sample stage and explicit fetch failure' },
    { id: 'action-object-proximity', status: 'pass', evidence: 'shared period above active evidence' },
    { id: 'distinct-interaction-states', status: 'pass', evidence: 'one current navigation link and one pressed period' },
    { id: 'dialog-focus-recovery', status: 'not_applicable', evidence: 'no dialog' },
    { id: 'context-stability', status: 'pass', evidence: 'period/site survive tab switch, reload and history; failed export disabled' },
  ], interactionResults: [{ id: 'shared-scope', status: 'pass', evidence: 'four views, 14/30 day queries, site filters and history verified' }] });
});

test('quality keeps scope in URL and distinguishes missing samples from zero rates', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 1050 });
  await installAdminMocks(page);
  const requests: string[] = [];
  let mode: 'empty' | 'pending' | 'mixed' = 'empty';
  await page.route('**/api/admin/editor-assist-quality?*', route => {
    requests.push(route.request().url());
    const totals = mode === 'empty'
      ? { session_total: 0, resolved_session_total: 0, pending_session_total: 0 }
      : mode === 'pending'
        ? { session_total: 2, resolved_session_total: 0, pending_session_total: 2, repeated_session_total: 0, repeat_session_rate: 0 }
        : { session_total: 3, resolved_session_total: 1, pending_session_total: 2, exact_saved_session_total: 1, exact_saved_rate: 1, repeated_session_total: 0, repeat_session_rate: 0 };
    const trend = [
      { label: '2026-10-01', start_at: '2026-10-01T00:00:00Z', end_at: '2026-10-03T00:00:00Z', session_total: 1, resolved_session_total: 1, exact_saved_session_total: 1, exact_saved_rate: 1, repeated_session_total: 0, repeat_session_rate: 0 },
      { label: '2026-10-03', start_at: '2026-10-03T00:00:00Z', end_at: '2026-10-05T00:00:00Z', session_total: 0, resolved_session_total: 0 },
      { label: '2026-10-05', start_at: '2026-10-05T00:00:00Z', end_at: '2026-10-07T00:00:00Z', session_total: 2, resolved_session_total: 0, repeated_session_total: 0, repeat_session_rate: 0 },
    ];
    return route.fulfill({ json: buildAdminApiEnvelope({ generated_at: '2026-10-07T00:00:00Z', totals: { ...totals, sample_stage: 'validation' }, trend: mode === 'mixed' ? trend : [], issue_candidates: [] }) });
  });
  await page.goto('/admin/usage-statistics?view=quality&window=336&site=site-a&task=content_summary');
  const rates = page.locator('[data-ui="editor-quality-rate"]');
  const scope = page.locator('[data-ui="editor-quality-scope"]');
  const task = page.getByRole('combobox');
  await expect(scope).toContainText('site-a');
  await expect(page.getByRole('button', { name: /^14 天$|^14 days$/ })).toHaveAttribute('aria-pressed', 'true');
  await expect(task).toHaveValue('content_summary');
  await expect(page.locator('[data-ui="editor-quality-sample-limit"]')).toContainText(/当前时间窗没有编辑辅助会话|No editor-assist sessions in this window/);
  await expect(rates).toHaveCount(0);
  mode = 'pending';
  await page.getByRole('button', { name: /^刷新$|^Refresh$/ }).click();
  await expect(rates.locator('dd')).toHaveText(['0%', '—', '—', '—']);
  await expect(page.locator('[data-ui="editor-assist-quality-panel"]')).toContainText(/2 sessions pending|2 个会话待定/);
  mode = 'mixed';
  await page.getByRole('button', { name: /^刷新$|^Refresh$/ }).click();
  await expect(rates.locator('dd')).toHaveText(['0%', '100%', '0%', '0%']);
  await expect(rates.nth(1)).toContainText('1 / 1');
  const samples = page.locator('[data-ui="editor-quality-trend-samples"]');
  await samples.locator('summary').click();
  await expect(samples.locator('tbody tr').nth(1).locator('td')).toHaveText(['0 / 0', '—', '—']);
  await expect(samples.locator('tbody tr').nth(2).locator('td')).toHaveText(['0 / 2', '—', '0% (0 / 2)']);
  for (const [width, height] of [[1056, 640], [1440, 1050]]) {
    await page.setViewportSize({ width, height });
    await samples.getByRole('table').scrollIntoViewIfNeeded();
    await expect(samples.getByRole('table')).toBeInViewport();
    expect(await samples.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`quality-sample-gaps-${width}.png`), fullPage: true });
  }
  await task.selectOption('title_generation');
  await expect(page).toHaveURL(/task=title_generation/);
  await expect.poll(() => requests.at(-1)).toContain('task_key=title_generation');
  await page.reload();
  await expect(task).toHaveValue('title_generation');
  await page.goBack();
  await expect(task).toHaveValue('content_summary');
  await page.getByRole('button', { name: /Clear site filter|清除站点筛选/ }).click();
  await expect(page).not.toHaveURL(/site=/);
  await expect(scope).toContainText(/All sites|全部站点/);
  await expect.poll(() => requests.at(-1)).not.toContain('site_id=');
  await page.getByRole('button', { name: /Clear task filter|清除任务筛选/ }).click();
  await expect(task).toHaveValue('');
  await expect(page).not.toHaveURL(/task=/);
  await expect.poll(() => requests.at(-1)).not.toContain('task_key=');
});
