import { expect, test } from '@playwright/test';
import { buildAdminApiEnvelope, installAdminMocks } from './helpers/admin-operator-fixture';
import { observeAdminBrowserEvidence, writeAdminVisualReceipt } from './helpers/admin-visual-receipt';

test('retired quality bookmark and remaining observation views share time and site scope with one selected tab', async ({ page }, testInfo) => {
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
  await expect(tabs.locator('[aria-current="page"]')).toHaveText(/Runtime observation|运行观测/);
  await expect(tabs.locator('[aria-current="page"]')).toHaveCount(1);
  await expect(period).toHaveCount(1);
  await expect(period.getByRole('button', { pressed: true })).toHaveText(/14/);
  await expect(tabs.getByRole('link')).toHaveCount(3);
  await expect(page.locator('[data-ui="usage-summary"]')).toBeVisible();
  await expect.poll(() => requests.some(url => url.includes('runtime-telemetry?') && url.includes('recent_minutes=20160') && url.includes('site_id=site-a'))).toBe(true);
  await page.screenshot({ path: testInfo.outputPath('runtime-1440.png'), fullPage: true, animations: 'disabled' });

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
  expect(requests.some(url => url.includes('plugin-observability/history?'))).toBe(false); // History loads only in its active view.
  await page.reload();
  await expect(period.getByRole('button', { pressed: true })).toHaveText(/30/);
  await page.goBack();
  await expect(period.getByRole('button', { pressed: true })).toHaveText(/14/);
  await page.goForward();
  await expect(period.getByRole('button', { pressed: true })).toHaveText(/30/);

  expect(requests.some(url => url.includes('editor-assist-quality'))).toBe(false);
  await expect(tabs.locator('a[href*="view=quality"]')).toHaveCount(0);
  await page.route('**/api/admin/runtime-telemetry?*', route => route.fulfill({ status: 503, json: {} }));
  await page.getByRole('button', { name: /^(Refresh|刷新)$/ }).click();
  const summary = page.locator('[data-ui="usage-summary"]');
  await expect(summary.getByRole('alert')).toContainText(/Failures are unknown|失败情况未知/);
  await expect(summary).not.toContainText(/0 failed|0 次失败/);
  await page.screenshot({ path: testInfo.outputPath('runtime-error-1440.png'), fullPage: true, animations: 'disabled' });
  await writeAdminVisualReceipt({ page, testInfo, route: '/admin/usage-statistics', pageModel: 'diagnostic', testedStates: ['ready', 'filtered', 'partial_error'], pageTitle: page.getByRole('heading', { name: /Runtime observation|运行观测/, exact: true }), workingSurface: page.locator('[data-ui="usage-summary"]'), browserEvidence: evidence, dataMode: 'mocked', humanAcceptance: 'pending', expectedConsoleErrors: [/503/], routeRuleResults: [
    { id: 'single-primary-action', status: 'not_applicable', evidence: 'read-only observation views' },
    { id: 'textual-status', status: 'pass', evidence: 'runtime summary reports unknown on 503' },
    { id: 'action-object-proximity', status: 'pass', evidence: 'shared period above active evidence' },
    { id: 'distinct-interaction-states', status: 'pass', evidence: 'one current navigation link and one pressed period' },
    { id: 'dialog-focus-recovery', status: 'not_applicable', evidence: 'no dialog' },
    { id: 'context-stability', status: 'pass', evidence: 'period/site survive tab switch, reload and history; no retired query' },
  ], interactionResults: [{ id: 'shared-scope', status: 'pass', evidence: 'runtime, media and vector views, 14/30 day queries, site filters and history verified' }] });
});
