import { buildRuntimeTelemetryFixture, buildRuntimeRunsFixture } from './helpers/runtime-telemetry-fixture';
import { expect, test, type Locator } from '@playwright/test';
import { readFileSync } from 'node:fs';
import {
  buildAdminApiEnvelope,
  buildAdminApiErrorEnvelope,
  installAdminMocks,
} from './helpers/admin-operator-fixture';
import {
  observeAdminBrowserEvidence,
  writeAdminVisualReceipt,
} from './helpers/admin-visual-receipt';

async function countQualityTrendAccentPixels(panel: Locator): Promise<number> {
  return panel.locator('canvas').evaluate((canvas) => {
    const context = canvas.getContext('2d');
    if (!context) return 0;
    const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
    let accentPixels = 0;
    for (let index = 0; index < pixels.length; index += 4) {
      const red = pixels[index];
      const green = pixels[index + 1];
      const blue = pixels[index + 2];
      const alpha = pixels[index + 3];
      const pixelX = (index / 4) % canvas.width;
      const matchesAdoption = Math.abs(red - 5) < 24
        && Math.abs(green - 150) < 24
        && Math.abs(blue - 105) < 24;
      const matchesRepeat = Math.abs(red - 217) < 24
        && Math.abs(green - 119) < 24
        && Math.abs(blue - 6) < 24;
      if (
        pixelX > canvas.width * 0.65
        && alpha > 100
        && (matchesAdoption || matchesRepeat)
      ) {
        accentPixels += 1;
      }
    }
    return accentPixels;
  });
}

test('editorial quality detail remains available on the dedicated statistics view', async ({ page }) => {
  await installAdminMocks(page);
  await page.goto('/admin/troubleshooting?site=site-alpha');
  await expect(page.locator('[data-ui="editor-assist-quality-panel"]')).toHaveCount(0);
  await page.getByRole('main').getByRole('link', { name: /^(Runtime observation|运行观测)$/ }).click();
  const qualityRequest = page.waitForRequest((request) => request.url().includes('/api/admin/editor-assist-quality') && request.url().includes('site_id=site-alpha'));
  await page.locator('[data-ui="admin-observability-tabs"] a[href*="view=quality"]').click();
  await qualityRequest;
  await expect(page).toHaveURL(/view=quality/);
  await expect(page).toHaveURL(/site=site-alpha/);
  const qualityPanel = page.locator('[data-ui="editor-assist-quality-panel"]');
  await expect(qualityPanel).toBeVisible();
  await expect(qualityPanel).toContainText(/Exact adoption|精确采纳率/i);
  await expect(qualityPanel.locator('[data-ui="editor-assist-quality-candidate-table"]')).toBeVisible();
  const qualityTrend = qualityPanel.locator('[data-ui="editor-quality-trend-samples"]');
  await expect(qualityTrend).not.toHaveAttribute('open', '');
  await expect(qualityPanel.locator('[data-ui="editor-assist-quality-candidate-table"] tbody tr').first()).toBeInViewport();
  await qualityTrend.locator('summary').press('Enter');
  await expect.poll(() => countQualityTrendAccentPixels(qualityPanel)).toBeGreaterThan(20);
  let releaseTask!: () => void;
  const taskPending = new Promise<void>(resolve => { releaseTask = resolve; });
  await page.route('**/api/admin/editor-assist-quality?*', async route => {
    if (new URL(route.request().url()).searchParams.get('task_key') === 'content_summary') await taskPending;
    await route.fallback();
  });
  await qualityPanel.getByLabel(/Task|任务/i).selectOption('content_summary');
  await expect(qualityPanel.locator('[data-ui="editor-assist-quality-export"]')).toBeDisabled();
  await expect(page).toHaveURL(/task=content_summary/);
  releaseTask();
  await expect(qualityPanel.locator('[data-ui="editor-assist-quality-export"]')).toBeEnabled();
  const qualityReference = qualityPanel.locator('[data-ui="editor-quality-reference"]');
  await expect(qualityReference).not.toHaveAttribute('open', '');
  await qualityReference.locator('summary').press('Enter');
  const downloadEvent = page.waitForEvent('download');
  await qualityPanel.getByRole('button', { name: /Export JSON|导出 JSON/i }).click();
  const download = await downloadEvent;
  expect(download.suggestedFilename()).toBe('npcink-editor-assist-quality-content_summary-336h-2026-04-08.json');
  const exported = JSON.parse(readFileSync((await download.path())!, 'utf8'));
  expect(exported.contract_version).toBe('editor_assist_quality.v2');
  expect(exported.filters).toEqual({ task_key: 'content_summary', window_hours: 336 });
  expect(exported.read_only).toBe(true);
});

test('editor quality keeps sample sufficiency separate from candidate status', async ({ page }, testInfo) => {
  await installAdminMocks(page);
  await page.route('**/api/admin/editor-assist-quality*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(buildAdminApiEnvelope({
        generated_at: '2026-04-08T10:00:00Z',
        totals: {
          session_total: 5,
          resolved_session_total: 3,
          repeat_session_rate: 0,
          exact_saved_rate: 0,
          unmatched_saved_rate: 0,
          expired_without_save_rate: 0,
          sample_stage: 'insufficient',
        },
        trend: [],
        issue_candidates: [],
      })),
    });
  });

  await page.goto('/admin/usage-statistics?view=quality&window=336');
  const qualityPanel = page.locator('[data-ui="editor-assist-quality-panel"]');
  await expect(qualityPanel).toContainText(/Too few samples to assess quality|样本不足，暂不能判断效果/i);
  await expect(qualityPanel).toContainText(/insufficient|样本不足/i);
  await expect(qualityPanel).not.toContainText(/No review candidate|无复核候选/i);
  await expect(qualityPanel.getByText(/No interval trend evidence returned|当前样本未返回区间趋势证据/)).toBeVisible();
  await expect(qualityPanel.getByText(/No editor-assist sessions in this window|当前时间窗没有编辑辅助会话/)).toHaveCount(0);
  const sampleLimit = qualityPanel.locator('[data-ui="editor-quality-sample-limit"]');
  await expect(sampleLimit).toBeVisible();
  const rates = qualityPanel.locator('[data-ui="editor-quality-rate"]');
  await expect(rates.first()).toBeVisible();
  expect((await sampleLimit.boundingBox())!.y).toBeLessThan((await rates.first().boundingBox())!.y);
  for (const width of [1440, 900]) {
    await page.setViewportSize({ width, height: 1050 });
    for (const theme of ['light', 'dark']) {
      await page.evaluate(value => document.documentElement.classList.toggle('dark', value === 'dark'), theme);
      await expect(sampleLimit).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
      await page.screenshot({ path: testInfo.outputPath(`quality-sample-${theme}-${width}.png`), fullPage: true, animations: 'disabled' });
    }
  }

});


const anomalyCode = 'hosted_model.provider_call_gap';
const since = '2026-10-27T09:00:00Z';
const lastSeen = '2026-10-27T10:42:00.123456Z';
const snapshotAt = '2026-10-27T12:00:00Z';
const diagnostics = '[data-ui="runtime-anomaly-workspace"]';
const anomalyTable = '[data-ui="runtime-anomaly-table"]';
const exactRun = '[data-ui="runtime-exact-run"]';
const copyAi = /^(Copy for AI|复制给 AI)$/;
const refresh = /^(Refresh|刷新)$/;

function telemetry(params: URLSearchParams, extra: Record<string, unknown> = {}) {
  return buildRuntimeTelemetryFixture({
    generated_at: snapshotAt,
    issue_last_seen_at: { [anomalyCode]: lastSeen, 'hosted_model.provider_errors': null },
    totals: { runs: 10, provider_evidence_pending_runs: 1 },
    alert_summary: { status: 'warning', alerts: [
      { code: anomalyCode, severity: 'warning', count: 2, capabilities: ['text'] },
      { code: 'hosted_model.provider_errors', severity: 'warning', count: 3, capabilities: ['text'] },
    ] },
    ...extra,
  }, params);
}

function copyContext(text: string) {
  const [prompt, json] = text.split('\n');
  return { prompt, data: JSON.parse(json) };
}

function urlScope(url: string) {
  return new URL(url).searchParams;
}

test('one anomaly table keeps scope visible and hands off a precise read-only AI query', async ({ page, context }, testInfo) => {
  await page.addInitScript(() => localStorage.setItem('locale', 'en'));
  await installAdminMocks(page);
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  const browserEvidence = observeAdminBrowserEvidence(page);
  const reads: URLSearchParams[] = [];
  const runReads: string[] = [];
  let stale = false;
  page.on('request', request => {
    if (new URL(request.url()).pathname === '/api/admin/runtime-telemetry/runs') runReads.push(request.url());
  });
  await page.route('**/api/admin/runtime-telemetry?*', async route => {
    const params = urlScope(route.request().url());
    reads.push(params);
    await route.fulfill(stale
      ? { status: 503, json: buildAdminApiErrorEnvelope('synthetic read failure') }
      : { json: buildAdminApiEnvelope(telemetry(params)) });
  });
  await page.goto(`/admin/troubleshooting?window=720&site=site-alpha&function=text&since=${since}&focus=${anomalyCode}&evidence=context`);
  const workspace = page.locator(diagnostics);
  const table = page.locator(anomalyTable);
  const gap = table.getByRole('row').filter({ hasText: /Call records missing|调用记录缺失/ });
  const providerError = table.getByRole('row').filter({ hasText: /Provider call errors|供应商调用错误/ });
  const scope = page.locator('[data-ui="runtime-diagnostic-scope-filters"]');
  await expect(workspace.getByRole('table')).toHaveCount(1);
  await expect(workspace.getByRole('tab')).toHaveCount(0);
  await expect(table.getByRole('columnheader')).toHaveCount(6);
  await expect(table.getByRole('columnheader', { name: /Last seen|最近发生/ })).toBeVisible();
  await expect(gap.locator('time')).toHaveAttribute('datetime', lastSeen);
  await expect(gap).toContainText(/Run failure is not confirmed|不能据此判定运行失败/);
  await expect(gap).toContainText(/Warning|警告/);
  await expect(providerError).toContainText(/Unknown|未知/);
  await expect(gap.getByRole('rowheader')).toBeVisible();
  await expect(gap).toHaveAttribute('aria-current', 'true');
  await expect(workspace.locator('[data-ui="runtime-focus-selected"]')).toContainText(/Comparison records|对照记录/);
  await expect(scope).toContainText(/site-alpha|Alpha Site/);
  await expect(scope).toContainText(/Text|文本/i);
  await expect(workspace).toContainText(/Recovery not verified|恢复尚未验证/);
  await expect(gap).toContainText(/2 runs|2 次运行/);
  await expect(providerError).toContainText(/3 calls|3 次调用/);
  await expect(table).not.toContainText('hosted_model.');
  await expect(page.getByRole('main').getByRole('link', { name: /^(Runtime observation|运行观测)$/ })).toHaveAttribute('href',
    `/admin/usage-statistics?window=720&from=troubleshooting&since=${encodeURIComponent(since)}&group=sites&site=site-alpha&function=text`);
  expect(Object.fromEntries(reads.at(-1)!)).toEqual({ recent_minutes: '43200', limit: '25', site_id: 'site-alpha', capability: 'text', since });

  const button = gap.getByRole('button', { name: copyAi });
  await button.focus();
  await expect(button).toBeFocused();
  await button.press('Enter');
  await expect(gap.getByRole('status')).toContainText(/Copied|已复制/);
  const copied = copyContext(await page.evaluate(() => navigator.clipboard.readText()));
  expect(copied.prompt).toContain('read-only Npcink Cloud Admin CLI');
  expect(copied.data).toEqual({ cloud_origin: new URL(page.url()).origin, issue_code: anomalyCode, site_id: 'site-alpha',
    observed_count: 2, count_unit: 'runs', severity: 'warning', last_seen_at: lastSeen, sample_limited: false, pending_evidence_runs: 1,
    capability: 'text', evidence_scope: 'context', recent_minutes: 43200, since, observed_from: '2026-10-27T09:00:00.000Z', snapshot_at: snapshotAt });
  await page.reload();
  await expect(gap).toHaveAttribute('aria-current', 'true');
  stale = true;
  await page.getByRole('button', { name: refresh }).click();
  await expect(workspace.getByRole('alert')).toContainText(/previous snapshot|上次快照/);
  await expect(gap).toHaveAttribute('aria-current', 'true');
  await gap.getByRole('button', { name: copyAi }).click();
  await expect(gap.getByRole('status')).toBeVisible();
  expect(copyContext(await page.evaluate(() => navigator.clipboard.readText())).data.snapshot_state).toBe('stale');

  expect(runReads).toEqual([]);
  await writeAdminVisualReceipt({
    page, testInfo, route: '/admin/troubleshooting', pageModel: 'diagnostic',
    testedStates: ['ready', 'selected', 'partial_error', 'handoff'],
    pageTitle: page.getByRole('heading', { name: /^(Runtime diagnostics|运行诊断)$/ }),
    workingSurface: table, browserEvidence, expectedConsoleErrors: [/status of 503/], environment: 'local', dataMode: 'mocked',
    routeRuleResults: [
      { id: 'single-primary-action', status: 'pass', evidence: 'one table, with copy on each affected row' },
      { id: 'textual-status', status: 'pass', evidence: 'review uncertainty and stale snapshot are visible text' },
      { id: 'action-object-proximity', status: 'pass', evidence: 'keyboard copy on the selected row sends its exact anomaly and scope' },
      { id: 'distinct-interaction-states', status: 'pass', evidence: 'URL focus, clipboard success and stale warning are separately visible' },
      { id: 'dialog-focus-recovery', status: 'not_applicable', evidence: 'handoff is inline without a modal' },
      { id: 'context-stability', status: 'pass', evidence: 'reload and same-scope refresh failure preserve selection' },
    ],
    interactionResults: [{ id: 'read-only-handoff', status: 'pass', evidence: 'keyboard copy keeps the scoped anomaly and snapshot; no run-list request' }],
  });
  await page.getByRole('button', { name: /^(Clear focus|清除定位)$/ }).click();
  await expect(gap).not.toHaveAttribute('aria-current', 'true');
  expect(urlScope(page.url()).has('evidence')).toBe(false);
  expect(urlScope(page.url()).has('focus')).toBe(false);
  expect(urlScope(page.url()).get('site')).toBe('site-alpha');
  expect(urlScope(page.url()).get('window')).toBe('720');
  expect(runReads).toEqual([]);
  await page.setViewportSize({ width: 1024, height: 768 });
  await expect(table.getByRole('table')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1024);
  await page.screenshot({ path: testInfo.outputPath('diagnostics-1024.png'), animations: 'disabled' });
});

test('Chinese anomaly snapshots distinguish legacy, invalid and limited evidence', async ({ page, context }, testInfo) => {
  await page.addInitScript(() => localStorage.setItem('locale', 'zh-CN'));
  await installAdminMocks(page);
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await page.setViewportSize({ width: 1024, height: 768 });
  let legacy = true;
  await page.route('**/api/admin/runtime-telemetry?*', async route => {
    const data = telemetry(urlScope(route.request().url()), {
      issue_last_seen_at: legacy ? undefined : { [anomalyCode]: 'invalid', 'hosted_model.provider_errors': lastSeen },
      evidence_limits: { provider_calls_truncated: true },
    });
    await route.fulfill({ json: buildAdminApiEnvelope(data) });
  });
  await page.goto('/admin/troubleshooting');
  const table = page.locator(anomalyTable);
  await expect(table.getByRole('cell', { name: '未知' })).toHaveCount(2);
  legacy = false;
  await page.getByRole('button', { name: refresh }).click();
  const provider = table.getByRole('row').filter({ hasText: '供应商调用错误' });
  await expect(provider.locator('time')).toHaveAttribute('datetime', lastSeen);
  await expect(table.getByRole('cell', { name: '未知' })).toHaveCount(1);
  await expect(page.locator(diagnostics)).toContainText(/样本.*上限/);
  await provider.getByRole('button', { name: copyAi }).click();
  await expect(provider.getByRole('status')).toBeVisible();
  const copied = copyContext(await page.evaluate(() => navigator.clipboard.readText()));
  expect(copied.prompt).toContain('只读');
  expect(copied.data).toMatchObject({ observed_count: 3, count_unit: 'calls', sample_limited: true,
    last_seen_at: lastSeen, snapshot_state: 'incomplete' });
  await page.screenshot({ path: testInfo.outputPath('diagnostics-zh-1024.png'), animations: 'disabled' });
});

test('exact-run handoff stays site-bound and offers manual copy when clipboard is denied', async ({ page }) => {
  await installAdminMocks(page);
  await page.addInitScript(() => Object.defineProperty(navigator, 'clipboard', {
    configurable: true, value: { writeText: async () => { throw new Error('clipboard denied by fixture'); } },
  }));
  const lookups: URLSearchParams[] = [];
  await page.route('**/api/admin/runtime-telemetry/runs?*', async route => {
    lookups.push(urlScope(route.request().url()));
    await route.fulfill({ json: buildAdminApiEnvelope(buildRuntimeRunsFixture({ items: [{
      run_id: 'run-copy', site_id: 'site-alpha', started_at: '2026-10-27T10:00:00Z',
      ability_name: 'title.generate', ability_family: 'text', profile_id: 'text.ai', status: 'succeeded',
      error_code: 'internal.raw_code', provider_call_count: 0, has_meter_event: true,
    }] })) });
  });
  await page.goto('/admin/troubleshooting?run_id=run-copy');
  const run = page.locator(exactRun);
  await expect(run).toContainText(/missing a site|链接缺少站点/);
  await expect(run.getByRole('button', { name: copyAi })).toHaveCount(0);
  expect(lookups).toEqual([]);
  await page.goto(`/admin/troubleshooting?window=720&site=site-alpha&function=text&since=${since}&run_id=run-copy`);
  await expect(run).toContainText('title.generate');
  await expect(run).toContainText(/Succeeded|成功/);
  await expect(run).toContainText(/call evidence missing|缺少调用证据/);
  await expect(run).not.toContainText('internal.raw_code');
  const expected = { run_id: 'run-copy', site_id: 'site-alpha', recent_minutes: '43200', limit: '1', since };
  expect(Object.fromEntries(lookups.at(-1)!)).toEqual(expected);
  await run.getByRole('button', { name: copyAi }).click();
  const fallback = run.getByRole('textbox', { name: /Copy failed|复制失败/ });
  await expect(fallback).toBeVisible();
  await expect(fallback).not.toBeEditable();
  expect(copyContext(await fallback.inputValue()).data).toEqual({ cloud_origin: new URL(page.url()).origin,
    run_id: 'run-copy', site_id: 'site-alpha', started_at: '2026-10-27T10:00:00Z', recent_minutes: 43200, since });
  const scopedRequestCount = lookups.length;
  await page.getByRole('button', { name: /Clear site filter|清除站点筛选/ }).click();
  await expect(run).toHaveCount(0);
  expect(urlScope(page.url()).has('run_id')).toBe(false);
  expect(urlScope(page.url()).has('site')).toBe(false);
  expect(urlScope(page.url()).get('function')).toBe('text');
  expect(lookups).toHaveLength(scopedRequestCount);
  for (const lookup of lookups) expect(Object.fromEntries(lookup)).toEqual(expected);
});

test('empty, eligible no-anomaly, capped and failed summaries do not look alike', async ({ page }) => {
  await installAdminMocks(page);
  let mode: 'failed' | 'empty' | 'healthy' | 'capped' = 'failed';
  await page.route('**/api/admin/runtime-telemetry?*', async route => {
    const params = urlScope(route.request().url());
    await route.fulfill(mode === 'failed'
      ? { status: 503, json: buildAdminApiErrorEnvelope('internal.raw_error') }
      : { json: buildAdminApiEnvelope(telemetry(params, {
        totals: { runs: mode === 'empty' ? 0 : 10 },
        alert_summary: { status: 'ok', alerts: [] },
        evidence_limits: { provider_calls_truncated: mode === 'capped' },
      })) });
  });
  const workspace = page.locator(diagnostics);
  const healthy = /No monitored anomalies in this window|所选时段未发现监测异常/;
  await page.goto('/admin/troubleshooting');
  await expect(workspace.getByRole('alert')).toBeVisible();
  await expect(workspace).not.toContainText('internal.raw_error');
  await expect(workspace.getByRole('table')).toHaveCount(0);
  mode = 'empty';
  await page.getByRole('button', { name: refresh }).click();
  await expect(workspace).toContainText(/No requests in this period|所选时段没有请求/);
  await expect(workspace).not.toContainText(healthy);
  mode = 'healthy';
  await page.getByRole('button', { name: refresh }).click();
  await expect(workspace).toContainText(healthy);
  mode = 'capped';
  await page.getByRole('button', { name: refresh }).click();
  await expect(workspace).toContainText(/No anomaly rows available for assessment|暂无可用于判断的异常记录/);
  await expect(workspace).not.toContainText(healthy);
  await expect(workspace).toContainText(/sample limit|样本.*上限/i);
});

test('changing capability scope clears the old table while the replacement is loading', async ({ page }) => {
  await installAdminMocks(page);
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/admin/runtime-telemetry?*', async route => {
    const params = urlScope(route.request().url());
    if (!params.has('capability')) await hold;
    await route.fulfill({ json: buildAdminApiEnvelope(params.has('capability') ? telemetry(params) : telemetry(params, {
      alert_summary: { status: 'ok', alerts: [] },
    })) });
  });
  await page.goto(`/admin/troubleshooting?window=720&site=site-alpha&function=text&since=${since}&focus=${anomalyCode}`);
  const workspace = page.locator(diagnostics);
  await expect(workspace.getByRole('button', { name: copyAi })).toHaveCount(2);
  try {
    await page.getByRole('button', { name: /Clear function filter|清除功能筛选/ }).click();
    await expect(workspace.getByRole('status')).toBeVisible();
    await expect(workspace.getByRole('table')).toHaveCount(0);
    expect(Object.fromEntries(urlScope(page.url()))).toEqual({ window: '720', site: 'site-alpha', since, focus: anomalyCode });
  } finally {
    release();
  }
  await expect(workspace).toContainText(/No monitored anomalies in this window|所选时段未发现监测异常/);
  await expect(workspace.locator('[data-ui="runtime-focus-absent"]')).toBeVisible();
  await expect(workspace.getByRole('button', { name: copyAi })).toHaveCount(0);
});
