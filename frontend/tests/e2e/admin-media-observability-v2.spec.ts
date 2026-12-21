import { expect, test, type Page } from '@playwright/test';
import {
  buildAdminApiEnvelope,
  buildAdminApiErrorEnvelope,
  installAdminMocks,
} from './helpers/admin-operator-fixture';

const mediaData = {
  contract_version: 'magick-media-observability-summary-v2',
  generated_at: '2026-07-12T12:00:00Z',
  workflow_metadata: {},
  window: { hours: 24, start_at: '2026-07-11T12:00:00Z', end_at: '2026-07-12T12:00:00Z' },
  totals: {
    jobs_total: 18,
    succeeded_total: 16,
    failed_total: 2,
    success_rate: 0.8889,
    avg_processing_duration_ms: 680,
    p95_processing_duration_ms: 1320,
    avg_queue_wait_ms: 110,
    source_bytes_total: 18000000,
    output_bytes_total: 9000000,
    bytes_saved_total: 9000000,
    compression_ratio: 0.5,
    delivery_started_count: 7,
    delivery_stream_completed_count: 6,
    delivery_acknowledged_count: 5,
    stream_completion_rate: 0.8571,
    acknowledgement_rate: 0.8333,
    last_finished_at: '2026-07-12T11:58:00Z',
    active_site_count: 2,
    active_account_count: 1,
    watermark_job_count: 3,
    active_artifact_count: 5,
    active_artifact_bytes: 2400000,
  },
  health: { status: 'warning', score: 74, summary: 'Media failures require review.' },
  timeline: [
    { bucket_start_at: '2026-07-12T10:00:00Z', jobs_total: 8, failed_total: 1, bytes_saved_total: 4000000 },
    { bucket_start_at: '2026-07-12T11:00:00Z', jobs_total: 10, failed_total: 1, bytes_saved_total: 5000000 },
  ],
  formats: [{ target_format: 'webp', jobs_total: 18, succeeded_total: 16, failed_total: 2, success_rate: 0.8889, source_bytes_total: 18000000, output_bytes_total: 9000000, bytes_saved_total: 9000000, compression_ratio: 0.5, avg_processing_duration_ms: 680 }],
  sites: [{ site_id: 'site_mvp', jobs_total: 18, succeeded_total: 16, failed_total: 2, success_rate: 0.8889, source_bytes_total: 18000000, output_bytes_total: 9000000, bytes_saved_total: 9000000, compression_ratio: 0.5, avg_processing_duration_ms: 680, last_finished_at: '2026-07-12T11:58:00Z' }],
  errors: [{ error_code: 'image_decode_failed', count: 2, last_seen_at: '2026-07-12T11:58:00Z' }],
  recent_failures: [{ run_id: 'media_run_1', site_id: 'site_mvp', target_format: 'webp', error_code: 'image_decode_failed', source_bytes: 4200000, queue_wait_ms: 120, processing_duration_ms: 780, finished_at: '2026-07-12T11:58:00Z' }],
};

async function installMediaHarness(page: Page) {
  await installAdminMocks(page);
  const urls: string[] = [];
  let failNext = false;
  await page.route('**/api/admin/media-observability?*', async (route) => {
    urls.push(route.request().url());
    if (failNext) {
      failNext = false;
      await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify(buildAdminApiErrorEnvelope('temporary media telemetry failure')) });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(buildAdminApiEnvelope(mediaData)) });
  });
  return { urls: () => urls, failNextRequest: () => { failNext = true; } };
}

test('media observability keeps scoped filters and failure evidence URL-backed', async ({ page }, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const harness = await installMediaHarness(page);
  await page.goto('/admin/media-observability');

  await expect(page.locator('[data-ui="admin-primary-nav"] a[href="/admin/usage-statistics"]')).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('[data-ui="backoffice-page-header"]')).toContainText(/Media Processing Observability|媒体处理观测/);

  await expect(page.locator('[data-ui="media-failure-item"]')).toHaveCount(1);
  await expect(page.locator('#media-failure-inspector')).toHaveCount(0);
  const investigate = page.getByRole('button', { name: /^排查$|^Investigate$/ });
  await investigate.focus();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/focus=media_run_1/);
  await expect(page.locator('#media-failure-inspector')).toContainText('media_run_1');
  await expect(page.locator('#media-failure-inspector')).toContainText('image_decode_failed');
  await expect(page.getByRole('link', { name: /查看此运行|Inspect this run/ })).toHaveAttribute('href', /site=site_mvp&run_id=media_run_1/);
  await page.getByRole('button', { name: /^收起$|^Close$/ }).click();
  await expect(page.locator('#media-failure-inspector')).toHaveCount(0);
  await page.getByRole('button', { name: /^14 天$|^14 days$/ }).click();
  await expect(page).toHaveURL(/window=336/);
  await expect.poll(() => harness.urls().some((url) => url.includes('window_hours=336'))).toBe(true);
  await page.getByRole('button', { name: /^WebP$/i }).click();
  await expect(page).toHaveURL(/format=webp/);
  await page.getByLabel(/Filter by site ID|按站点 ID 筛选/i).fill('site_mvp');
  await page.getByRole('button', { name: /^Apply$|^应用$/i }).click();
  await expect(page).toHaveURL(/site=site_mvp/);

  const advanced = page.locator('details').filter({
    hasText: /Advanced workflow and error evidence|高级工作流与错误证据/i,
  });
  await expect(advanced).not.toHaveAttribute('open', '');
  await testInfo.attach('p4-e03-admin-media-observability', {
    body: await page.screenshot({ fullPage: true }),
    contentType: 'image/png',
  });

  harness.failNextRequest();
  await page.getByRole('button', { name: /^Refresh$|^刷新$/i }).click();
  await expect(page.getByText(/last successfully loaded media snapshot|最近一次成功加载的媒体观测快照/i)).toBeVisible();
  await expect(page.locator('[data-ui="media-failure-item"]')).toHaveCount(1);

  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(100);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});

test('media observability exits initial loading with a scoped retry when the API fails', async ({ page }) => {
  await installAdminMocks(page);
  await page.route('**/api/admin/media-observability?*', async (route) => {
    await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify(buildAdminApiErrorEnvelope('media diagnostics unavailable')) });
  });
  await page.goto('/admin/media-observability');

  await expect(page.getByRole('heading', { name: /Media Processing Observability|媒体处理观测/i })).toBeVisible();
  await expect(page.locator('[role="alert"]').filter({ hasText: /media diagnostics unavailable|Failed to load media processing diagnostics|加载媒体处理诊断失败/i })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Retry$|^重试$/i })).toBeVisible();
  await expect(page.locator('[data-ui="media-failure-item"]')).toHaveCount(0);
});


test('media surfaces evidence gaps and combines only matching failure samples', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 1050 });
  await installAdminMocks(page);
  const first = { ...mediaData.recent_failures[0], error_code: 'media_derivative.source_decode_failed' };
  const earlier = { ...first, run_id: 'media_run_2', finished_at: '2026-07-12T11:50:00Z' };
  const crossSite = { ...earlier, run_id: 'media_run_3', site_id: 'site_other' };
  const crossFormat = { ...earlier, run_id: 'media_run_4', target_format: 'png' };
  const otherCode = { ...earlier, run_id: 'media_run_5', error_code: 'unknown-error' };
  const anotherUnknown = { ...earlier, run_id: 'media_run_6', error_code: 'another-unknown-error' };
  const browserErrors: string[] = [];
  page.on('pageerror', (error) => browserErrors.push(error.message));
  page.on('console', (message) => { if (message.type() === 'error') browserErrors.push(message.text()); });
  await page.route('**/api/admin/media-observability?*', (route) => route.fulfill({ json: buildAdminApiEnvelope({
    ...mediaData, totals: { ...mediaData.totals, failed_total: 7 }, recent_failures: [first, earlier, crossSite, crossFormat, otherCode, anotherUnknown],
  }) }));
  await page.goto('/admin/media-observability');
  const summary = page.locator('[data-ui="media-delivery-summary"]');
  await expect(summary).toContainText(/未判定失败|failure is not established/);
  await expect(page.locator('[data-ui="media-problems"]')).toContainText(/最近 6 条失败样本|6 most recent failure samples/);
  const rows = page.locator('[data-ui="media-failure-item"]');
  await expect(rows).toHaveCount(4);
  await expect(rows.first().getByRole('cell').nth(3)).toHaveText('2');
  await expect(rows.last().getByRole('cell').nth(3)).toHaveText('2');
  await expect(rows.first()).not.toContainText('media_derivative.source_decode_failed');
  await expect(rows.first()).toBeInViewport();
  await expect(page.locator('[data-ui="media-delivery-evidence"]')).toBeHidden();
  await expect(page.locator('[data-ui="media-observability-metrics"]')).toBeHidden();
  await page.screenshot({ path: testInfo.outputPath('media-problems-1440.png'), animations: 'disabled' });
  await page.setViewportSize({ width: 1056, height: 640 });
  await page.reload();
  await expect(rows.first()).toBeInViewport();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(1056);
  await page.screenshot({ path: testInfo.outputPath('media-problems-1056.png'), animations: 'disabled' });
  await rows.first().getByRole('button', { name: /排查|Investigate/ }).click();
  await page.getByLabel(/失败样本|Failure sample/).selectOption('media_run_2');
  await expect(page).toHaveURL(/focus=media_run_2/);
  const inspectRun = page.getByRole('link', { name: /查看此运行|Inspect this run/ });
  await expect(inspectRun).toHaveAttribute('href', /site=site_mvp&run_id=media_run_2$/);
  await page.reload();
  await expect(page.getByLabel(/失败样本|Failure sample/)).toHaveValue('media_run_2');
  await expect(inspectRun).toHaveAttribute('href', /site=site_mvp&run_id=media_run_2$/);
  await rows.last().getByRole('button', { name: /排查|Investigate/ }).click();
  await page.getByLabel(/失败样本|Failure sample/).selectOption('media_run_6');
  await expect(page.locator('[data-ui="media-failure-error-kind"]')).toHaveText('another-unknown-error');
  expect(browserErrors).toEqual([]);
});

test('media distinguishes no delivery records from missing delivery evidence', async ({ page }) => {
  await installAdminMocks(page);
  let missing = false;
  await page.route('**/api/admin/media-observability?*', (route) => route.fulfill({ json: buildAdminApiEnvelope({
    ...mediaData,
    totals: { jobs_total: 0, failed_total: 0, ...(missing ? {} : { delivery_started_count: 0, delivery_stream_completed_count: 0, delivery_acknowledged_count: 0 }) },
    recent_failures: [],
  }) }));
  await page.goto('/admin/media-observability');
  const summary = page.locator('[data-ui="media-delivery-summary"]');
  await expect(summary).toContainText(/无交付记录|No delivery records/);
  missing = true;
  await page.getByRole('button', { name: /^刷新$|^Refresh$/ }).click();
  await expect(summary).toContainText(/交付数据缺失|Delivery data unavailable/);
  await expect(summary).not.toContainText(/无交付记录|No delivery records/);
});

test('media history keeps interval counts, signed format changes and site evidence without charts', async ({ page }) => {
  await installAdminMocks(page);
  await page.route('**/api/admin/media-observability?*', route => route.fulfill({ json: buildAdminApiEnvelope({
    ...mediaData,
    formats: [
      { target_format: 'webp', jobs_total: 15, failed_total: 2, bytes_saved_total: 9002048 },
      { target_format: 'png', jobs_total: 3, failed_total: 0, bytes_saved_total: -2048 },
    ],
  }) }));
  await page.goto('/admin/media-observability');
  await expect(page.getByText(/新衍生及优化任务已暂停|optimization jobs are paused/)).toBeVisible();
  const history = page.locator('details').filter({ hasText: /衍生历史统计|Derivative history statistics/ });
  await history.locator(':scope > summary').click();
  await expect(history).toContainText('N=18');
  await expect(page.locator('[data-ui="media-problems"]')).toContainText('2 / 18');
  await expect(history.locator('[data-ui="media-observability-metrics"] > div')).toHaveCount(4);
  await expect(history.locator('[data-ui="media-formats"] tbody td')).toHaveText([
    'webp', '15', '2', '8.6 MB', 'png', '3', '0', '-2.0 KB',
  ]);
  const site = history.locator('[data-ui="media-sites"] tbody tr');
  await expect(site).toContainText('site_mvp');
  await expect(site).toContainText('8.6 MB');
  await history.locator('details > summary').filter({ hasText: /区间与计数|intervals and counts/i }).click();
  const intervals = history.locator('[data-ui="observation-interval-table"] tbody');
  await expect(intervals).toBeVisible();
  await expect(intervals.locator('td:not(:first-child)')).toHaveText(['8', '1', '10', '1']);
  await expect(page.locator('canvas, [_echarts_instance_], [data-ui="observation-trend"]')).toHaveCount(0);
});
