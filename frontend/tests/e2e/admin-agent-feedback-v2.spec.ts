import { expect, test, type Page } from '@playwright/test';
import { buildAdminApiEnvelope, buildAdminApiErrorEnvelope, installAdminMocks } from './helpers/admin-operator-fixture';

const feedbackData = {
  artifact_type: 'cloud_agent_feedback_summary',
  scope: 'all_sites',
  site_id: '',
  window_hours: 24,
  generated_at: '2026-07-12T12:00:00Z',
  events_total: 40,
  quality_events_total: 36,
  engineering_events_total: 4,
  limited: true,
  max_events: 5000,
  labels: { evidence_weak: 9, wrong_next_step: 5 },
  low_quality_labels: [{ label: 'evidence_weak', count: 9 }, { label: 'wrong_next_step', count: 5 }],
  production_mutation: false,
};

async function installFeedbackHarness(page: Page) {
  await installAdminMocks(page);
  let response = 'ok';
  await page.route('**/api/admin/agent-feedback?*', async route => {
    const params = new URL(route.request().url()).searchParams;
    if (response === 'failure') {
      await route.fulfill({ status: 503, json: buildAdminApiErrorEnvelope('feedback diagnostics unavailable') });
      return;
    }
    const site = params.get('site_id') || '';
    const windowHours = Number(params.get('window_hours'));
    await route.fulfill({ json: buildAdminApiEnvelope({
      ...feedbackData,
      scope: site ? 'site' : 'all_sites',
      site_id: response === 'invalid' ? 'wrong-site' : site,
      window_hours: windowHours,
    }) });
  });
  return { setResponse: (value: string) => { response = value; } };
}

test('one feedback table keeps scope and focus and copies only a CLI query', async ({ page }) => {
  await installFeedbackHarness(page);
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: {
      writeText: async (value: string) => sessionStorage.setItem('test-feedback-handoff', value),
    } });
  });
  await page.goto('/admin/agent-feedback');
  const table = page.getByRole('main').getByRole('table');
  await expect(table).toHaveCount(1);
  await expect(page.getByRole('main').locator('details')).toHaveCount(0);
  await expect(page.locator('[data-ui="feedback-scope"]')).toContainText(/40.*36/);
  await expect(page.locator('[data-ui="feedback-scope"]')).toContainText(/Limited to 5,000|最多显示 5,000/);
  await expect(page.locator('[data-ui="feedback-quality-item"][aria-pressed="true"]')).toHaveCount(0);
  await page.getByRole('button', { name: '7d', exact: true }).click();
  await expect(page).toHaveURL(/window=168/);
  await page.getByLabel(/Filter by site ID|按站点 ID 筛选/).fill('site_mvp');
  await page.getByRole('button', { name: /^Filter$|^筛选$/ }).click();
  await expect(page).toHaveURL(/site=site_mvp/);
  await page.getByRole('button', { name: /Wrong next step|下一步错误|步骤错误/i }).click();
  await expect(page).toHaveURL(/focus=wrong_next_step/);
  await expect(page.locator('[data-ui="feedback-quality-item"][aria-pressed="true"]')).toHaveCount(1);
  await page.getByRole('button', { name: /Copy for AI|复制给 AI/ }).click();
  const clip = await page.evaluate(() => sessionStorage.getItem('test-feedback-handoff') || '');
  expect(clip).toContain('diagnostics feedback');
  expect(JSON.parse(clip.trim().split('\n').at(-1)!)).toEqual({
    cloud_origin: new URL(page.url()).origin, window_hours: 168, site_id: 'site_mvp', focus_label: 'wrong_next_step',
  });
});

test('same-scope stale evidence survives a bad response but never leaks across sites', async ({ page }) => {
  const harness = await installFeedbackHarness(page);
  await page.goto('/admin/agent-feedback?focus=missing-label');
  await expect(page.getByText(/selected label was not returned|当前范围未返回所选标签/)).toBeVisible();
  await expect(page.locator('[data-ui="feedback-quality-item"][aria-pressed="true"]')).toHaveCount(0);
  harness.setResponse('invalid');
  await page.getByRole('button', { name: /^Refresh$|^刷新$/ }).click();
  await expect(page.getByRole('main').getByRole('alert')).toContainText(/could not be verified|未能通过/);
  await expect(page.getByRole('main').getByRole('alert')).toContainText(/last successfully loaded feedback snapshot|最近一次成功加载的反馈观测快照/);
  await expect(page.locator('[data-ui="feedback-quality-item"]')).toHaveCount(2);
  harness.setResponse('failure');
  await page.getByLabel(/Filter by site ID|按站点 ID 筛选/).fill('other_site');
  await page.getByRole('button', { name: /^Filter$|^筛选$/ }).click();
  await expect(page.getByRole('main').getByRole('alert')).toBeVisible();
  await expect(page.getByRole('button', { name: /^Retry$|^重试$/ })).toBeVisible();
  await expect(page.locator('[data-ui="feedback-scope"]')).toContainText('other_site');
  await expect(page.getByRole('main').getByRole('table')).toHaveCount(0);
  await expect(page.getByText(/last successfully loaded feedback snapshot|最近一次成功加载的反馈观测快照/)).toHaveCount(0);
});

test('one PC table distinguishes thin samples and execution errors from no feedback', async ({ page }, testInfo) => {
  await installAdminMocks(page);
  await page.addInitScript(() => Object.defineProperty(navigator, 'clipboard', {
    configurable: true, value: { writeText: async () => { throw new Error('test blocked'); } },
  }));
  await page.route('**/api/admin/agent-feedback?*', async route => {
    const hours = Number(new URL(route.request().url()).searchParams.get('window_hours'));
    const empty = hours === 24;
    await route.fulfill({ json: buildAdminApiEnvelope({ ...feedbackData,
      window_hours: hours, limited: false, events_total: empty ? 0 : 7, quality_events_total: 0,
      engineering_events_total: 0, labels: {}, low_quality_labels: [],
      recommendation_quality: empty ? {} : { minimum_sample_size: 20, internal_links: { events_total: 4, impression_sessions_total: 2, apply_total: 1, saved_sessions_total: 0, orphan_event_count: 1 } },
      media_quality: empty ? {} : { minimum_sample_size: 20, search: { attempts_total: 3, completed_total: 2, runtime_error_total: 1, no_results_total: 1 }, alt: { applied_total: 1, not_saved_total: 1 } },
    }) });
  });
  await page.goto('/admin/agent-feedback?window=168');
  const table = page.getByRole('main').getByRole('table');
  await expect(page.getByText(/no eligible quality samples|没有可用于质量判断的样本/)).toBeVisible();
  await expect(table).toContainText(/no save receipt|无保存回执/);
  await expect(table).toContainText(/without a matching impression|未关联曝光/);
  await expect(table).toContainText(/runtime error|运行错误/);
  await expect(table).toContainText(/returned no results|搜索无结果/);
  await expect(table).toContainText(/minimum 20|至少 20/);
  await expect(table).not.toContainText('0.0%');
  for (const width of [1440, 1056]) {
    await page.setViewportSize({ width, height: 900 });
    for (const theme of ['light', 'dark']) {
      await page.evaluate(dark => document.documentElement.classList.toggle('dark', dark), theme === 'dark');
      await page.screenshot({ path: testInfo.outputPath(`feedback-${theme}-${width}.png`), fullPage: true, animations: 'disabled' });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    }
  }
  await page.getByRole('button', { name: /Copy for AI|复制给 AI/ }).click();
  await expect(page.getByRole('textbox', { name: /Clipboard unavailable|无法写入剪贴板/ })).toHaveValue(/diagnostics feedback/);
  await page.getByRole('button', { name: '24h', exact: true }).click();
  await expect(page.getByText(/No feedback in this window|当前窗口没有反馈/, { exact: true })).toBeVisible();
  await expect(table).not.toContainText(/runtime error|运行错误/);
});
