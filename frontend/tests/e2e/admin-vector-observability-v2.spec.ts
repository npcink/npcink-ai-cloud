import { expect, test, type Page } from '@playwright/test';
import {
  buildAdminApiEnvelope,
  buildAdminApiErrorEnvelope,
  installAdminMocks,
} from './helpers/admin-operator-fixture';

const vectorData = {
  generated_at: '2026-07-12T12:00:00Z',
  window: { hours: 24, start_at: '2026-07-11T12:00:00Z', end_at: '2026-07-12T12:00:00Z' },
  totals: {
    index_jobs_total: 12,
    index_succeeded_total: 11,
    index_failed_total: 1,
    index_success_rate: 0.9167,
    indexed_documents_total: 320,
    indexed_chunks_total: 1280,
    failed_documents_total: 1,
    avg_index_duration_ms: 840,
    p95_index_duration_ms: 1450,
    search_queries_total: 48,
    search_succeeded_total: 45,
    search_failed_total: 3,
    search_success_rate: 0.9375,
    no_hit_total: 14,
    no_hit_rate: 0.2917,
    avg_search_latency_ms: 92,
    p95_search_latency_ms: 210,
    avg_top1_score: 0.742,
    indexed_site_count: 2,
    current_document_count: 320,
    current_chunk_count: 1280,
  },
  health: { status: 'warning', score: 71, summary: 'No-hit rate requires review.' },
  timeline: [{ bucket_start_at: '2026-07-12T11:00:00Z', index_jobs_total: 12, indexed_chunks_total: 1280, search_queries_total: 48, no_hit_total: 14, failed_total: 4 }],
  intents: [{ intent: 'product_support', queries_total: 48, no_hit_total: 14, no_hit_rate: 0.2917, avg_top1_score: 0.742, avg_latency_ms: 92 }],
  sites: [{ site_id: 'site_mvp', queries_total: 48, no_hit_total: 14, no_hit_rate: 0.2917, avg_top1_score: 0.742, avg_latency_ms: 92, last_search_finished_at: '2026-07-12T11:58:00Z', document_count: 320, chunk_count: 1280, last_indexed_at: '2026-07-12T11:40:00Z' }],
  index_snapshots: [{ site_id: 'site_mvp', document_count: 320, chunk_count: 1280, post_type_counts: { post: 320 }, source_type_counts: { wordpress: 320 }, last_indexed_at: '2026-07-12T11:40:00Z', embedding_provider: 'openai', embedding_model: 'text-embedding-3-small', embedding_dimensions: 1536, vector_backend: 'pgvector', captured_at: '2026-07-12T11:40:00Z' }],
  errors: [{ error_code: 'vector_search_timeout', count: 3, last_seen_at: '2026-07-12T11:58:00Z' }],
};

async function installVectorHarness(page: Page, responseData: unknown = vectorData) {
  await installAdminMocks(page);
  const urls: string[] = [];
  let failNext = false;
  await page.route('**/api/admin/vector-observability?*', async (route) => {
    urls.push(route.request().url());
    if (failNext) {
      failNext = false;
      await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify(buildAdminApiErrorEnvelope('temporary vector telemetry failure')) });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(buildAdminApiEnvelope(responseData)) });
  });
  return { urls: () => urls, failNextRequest: () => { failNext = true; } };
}

test('vector observability keeps scope and selected error URL-backed', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const harness = await installVectorHarness(page);
  await page.goto('/admin/vector-observability');

  await expect(page.locator('[data-ui="admin-primary-nav"] a[href="/admin/usage-statistics"]')).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('[data-ui="backoffice-page-header"]')).toContainText(/Vector Observability|向量观测/);

  await expect(page.locator('[data-ui="vector-observability-metrics"]')).toContainText(/失败 4|Failures 4/);
  const row = page.locator('[data-ui="vector-error-item"]');
  await expect(row).toHaveCount(1);
  await expect(row).not.toContainText('vector_search_timeout');
  await expect(page.locator('#vector-error-inspector')).toHaveCount(0);
  await row.getByRole('button', { name: /排查|Investigate/ }).press('Enter');
  await expect(page).toHaveURL(/focus=search%3Avector_search_timeout/);
  await expect(page.locator('#vector-error-inspector')).toContainText('vector_search_timeout');
  await expect(page.locator('#vector-error-inspector a[href="/admin/vector-settings"]')).toHaveCount(0);

  await page.getByRole('button', { name: /^14 天$|^14 days$/ }).click();
  await expect(page).toHaveURL(/window=336/);
  await expect.poll(() => harness.urls().some((url) => url.includes('window_hours=336'))).toBe(true);
  await page.getByLabel(/Filter by site ID|按站点 ID 筛选/i).fill('site_mvp');
  await page.getByRole('button', { name: /^Apply$|^应用$/i }).click();
  await expect(page).toHaveURL(/site=site_mvp/);

  const advanced = page.locator('details').filter({ hasText: /Advanced index snapshots|高级索引快照/i });
  await expect(advanced).not.toHaveAttribute('open', '');

  await row.getByRole('button', { name: /排查|Investigate/ }).click();
  await expect(page.locator('#vector-error-inspector')).toBeVisible();
  harness.failNextRequest();
  await page.getByRole('button', { name: /^Refresh$|^刷新$/i }).click();
  await expect(page.getByText(/last successfully loaded vector snapshot|最近一次成功加载的向量观测快照/i)).toBeVisible();
  await expect(page.locator('[data-ui="vector-error-item"]')).toHaveCount(1);

  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(100);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});

test('vector observability exits initial loading with a scoped retry', async ({ page }) => {
  await installAdminMocks(page);
  await page.route('**/api/admin/vector-observability?*', async (route) => {
    await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify(buildAdminApiErrorEnvelope('vector diagnostics unavailable')) });
  });
  await page.goto('/admin/vector-observability');

  await expect(page.getByRole('heading', { name: /Vector Observability|向量观测/i })).toBeVisible();
  await expect(page.locator('[role="alert"]').filter({ hasText: /vector diagnostics unavailable|Failed to load vector diagnostics|加载向量诊断失败/i })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Retry$|^重试$/i })).toBeVisible();
});

test('vector errors lead the PC workspace while methods and distributions are available on demand', async ({ page }, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await installVectorHarness(page);
  await page.setViewportSize({ width: 1440, height: 1050 });
  await page.goto('/admin/vector-observability');
  const queue = page.locator('[data-ui="vector-error-workspace"]');
  await expect(queue).toBeVisible();
  await expect(queue).toContainText(/部分失败没有分组明细|Group details are missing for some failures/);
  const limits = page.locator('[data-ui="vector-signal-scope"]');
  await expect(limits).toBeVisible();
  await expect(limits).toContainText(/Historical signal; current recovery is unverified|历史信号，当前恢复未核实/);
  await expect(limits).toContainText(/do not establish continued unavailability|不能说明当前仍不可用/);
  await expect(limits).toContainText(/Refresh only reloads records|刷新只重读记录/);
  const method = page.locator('details').filter({ has: page.locator('summary', { hasText: /Health scoring method|健康评分口径/ }) });
  await expect(method).not.toHaveAttribute('open', '');
  const distributions = page.locator('[data-ui="vector-distributions"]');
  await expect(distributions).not.toHaveAttribute('open', '');
  const intervals = page.locator('[data-ui="observation-interval-table"]');
  for (const [width, height] of [[1440, 1050], [1056, 640]]) {
    await page.setViewportSize({ width, height });
    await page.reload();
    await expect(queue.getByRole('row').last()).toBeInViewport();
    await expect(intervals).toBeHidden();
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
    await page.screenshot({ path: testInfo.outputPath(`vector-problems-${width}.png`) });
  }
  await page.getByText(/查看区间与计数|View intervals and counts/, { exact: true }).press('Enter');
  await expect(intervals).toHaveCount(1);
  await expect(intervals.locator('tbody td:not(:first-child)')).toHaveText(['48', '14', '12', '1,280', '4']);
  await distributions.locator('summary').press('Enter');
  await expect(distributions.getByText('site_mvp', { exact: true })).toBeVisible();
  await expect(distributions.locator('[data-ui="vector-intents"] tbody td')).toHaveText(['product_support', '48', '14']);
  await method.locator('summary').press('Enter');
  await expect(method).toContainText(/Score deductions|评分依据/);
  await expect(method).toContainText('71');
});


test('search metrics retain time and scoped diagnostic action on PC', async ({ page }) => {
  const harness = await installVectorHarness(page, {
    ...vectorData,
    window: { hours: 336, start_at: '2026-10-20T00:00:00Z', end_at: '2026-11-03T00:00:00Z' },
    totals: { ...vectorData.totals, index_failed_total: 0, search_failed_total: 0, p95_search_latency_ms: 5391, no_hit_rate: 0.12, last_search_finished_at: '2026-10-31T16:50:22Z' },
    errors: [],
    index_snapshots: [{ ...vectorData.index_snapshots[0], embedding_provider: 'ollama-m4-embedding', vector_backend: 'postgres_json' }],
  });
  await page.goto('/admin/vector-observability?window=336&site=site_mvp');
  const metrics = page.locator('[data-ui="vector-observability-metrics"]');
  await expect(metrics).toContainText('5,391 ms');
  await expect(metrics).not.toContainText(/检索较慢|Slow searches|Slow development searches/);
  await expect(metrics).toContainText(/Last search|最近检索/);
  await expect(metrics.getByRole('link')).toHaveAttribute('href', '/admin/troubleshooting?window=336&site=site_mvp');
  for (const width of [1440, 900]) {
    await page.setViewportSize({ width, height: 1050 });
    await expect(metrics.getByRole('link')).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
    await page.screenshot({ path: `/tmp/admin-vector-slow-${width}.png` });
  }
  await page.getByRole('button', { name: /Language|语言/ }).click();
  await page.getByRole('option', { name: 'English' }).click();
  await expect(metrics).toContainText('5,391 ms');
  await expect(metrics).not.toContainText(/检索较慢|Slow searches|Slow development searches/);
  expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
  await page.screenshot({ path: '/tmp/admin-vector-slow-en-900.png' });
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.screenshot({ path: '/tmp/admin-vector-slow-dark-900.png' });
  harness.failNextRequest();
  await page.getByRole('button', { name: /^Refresh$|^刷新$/i }).click();
  await expect(page.getByText(/last successfully loaded vector snapshot|最近一次成功加载的向量观测快照/i)).toBeVisible();
  await page.getByRole('button', { name: /^Refresh$|^刷新$/i }).click();
  await expect(metrics).toBeVisible();
  await metrics.getByRole('link').click();
  await expect(page).toHaveURL(/admin\/troubleshooting\?window=336&site=site_mvp/);
});

test('incomplete evidence and unknown errors retain uncertainty and scoped diagnostics', async ({ page }) => {
  await installVectorHarness(page, {
    ...vectorData,
    totals: { ...vectorData.totals, index_failed_total: null, search_failed_total: null },
    errors: [],
  });
  await page.goto('/admin/vector-observability?window=336');
  await expect(page.locator('[data-ui="vector-observability-metrics"]')).toContainText(/counts unverified|计数未核实/);
  await expect(page.getByText(/No index or search failures in this period|所选时段没有索引或搜索失败/)).toHaveCount(0);
  await expect(page.locator('[data-ui="vector-observability-metrics"] a')).toHaveAttribute('href', '/admin/troubleshooting?window=336');
  await page.unroute('**/api/admin/vector-observability?*');
  await page.route('**/api/admin/vector-observability?*', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(buildAdminApiEnvelope({ ...vectorData, errors: [{ error_code: 'future_error', count: 1, last_seen_at: '2026-07-12T11:58:00Z' }] })) }));
  await page.getByRole('button', { name: /^Refresh$|^刷新$/i }).click();
  await page.locator('[data-ui="vector-error-item"]').getByRole('button', { name: /排查|Investigate/ }).click();
  await expect(page.locator('#vector-error-inspector a[href="/admin/vector-settings"]')).toHaveCount(0);
});

test('vector combines readable issues without mixing index and search or losing exact groups', async ({ page }) => {
  await installVectorHarness(page, {
    ...vectorData,
    failure_groups: [
      { kind: 'search', error_code: 'unknown-a', count: 2, last_seen_at: '2026-07-12T11:10:00Z' },
      { kind: 'search', error_code: 'unknown-b', count: 1, last_seen_at: '2026-07-12T11:58:00Z' },
      { kind: 'index', error_code: 'unknown-a', count: 1, last_seen_at: '2026-07-12T11:30:00Z' },
    ],
  });
  await page.goto('/admin/vector-observability?window=336&site=site_mvp');
  const rows = page.locator('[data-ui="vector-error-item"]');
  await expect(rows).toHaveCount(2);
  await expect(rows.first().getByRole('cell').nth(2)).toHaveText('3');
  await expect(rows.first()).not.toContainText('unknown-');
  await rows.first().getByRole('button', { name: /排查|Investigate/ }).click();
  const original = page.getByLabel(/原始错误分组|Original error group/);
  await original.selectOption('search:unknown-b');
  await expect(page).toHaveURL(/focus=search%3Aunknown-b/);
  await page.reload();
  await expect(original).toHaveValue('search:unknown-b');
  await expect(page.locator('[data-ui="vector-error-kind"]')).toHaveText('unknown-b');
});

test('vector keeps truncation, configuration access and all returned intents', async ({ page }) => {
  await installVectorHarness(page, {
    ...vectorData,
    sites_truncated: true,
    failure_groups_truncated: true,
    failure_groups: [{ kind: 'index', error_code: 'site_knowledge.embedding_dimension_mismatch', count: 1 }],
    intents: Array.from({ length: 6 }, (_, i) => ({ intent: `intent_${i}`, queries_total: 8, no_hit_total: i })),
  });
  await page.goto('/admin/vector-observability');
  await expect(page.getByText(/前 25 个原始分组|first 25 returned groups/)).toBeVisible();
  await expect(page.getByText(/前 50 个站点|first 50 sites/)).toBeVisible();
  await page.locator('[data-ui="vector-error-item"] button').click();
  await expect(page.locator('#vector-error-inspector a[href="/admin/vector-settings"]')).toBeVisible();
  await page.locator('[data-ui="vector-distributions"] > summary').click();
  await expect(page.locator('[data-ui="vector-intents"] tbody tr').last().locator('td')).toHaveText(['intent_5', '8', '5']);
});

test('empty activity does not establish normal service', async ({ page }) => {
  await installVectorHarness(page, {
    totals: { index_jobs_total: 0, search_queries_total: 0, current_document_count: 0, current_chunk_count: 0, index_failed_total: 0, search_failed_total: 0 },
  });
  await page.goto('/admin/vector-observability');
  await expect(page.getByText(/没有业务样本|No activity samples/)).toBeVisible();
  await expect(page.getByText(/只读排查项|Read-only checks/)).toBeVisible();
  await expect(page.locator('[data-ui="vector-error-workspace"]')).toHaveCount(0);
});
