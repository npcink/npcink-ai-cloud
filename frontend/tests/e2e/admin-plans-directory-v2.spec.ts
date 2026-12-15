import { expect, test, type Page } from '@playwright/test';
import { buildAdminApiEnvelope, buildAdminApiErrorEnvelope, installAdminMocks } from './helpers/admin-operator-fixture';
import { planCatalog, planDetail } from '../fixtures/admin-plan-parameters';
import { subscriptionQueueFixture } from '../fixtures/admin-subscriptions';


async function installPlanDirectoryHarness(page: Page) {
  await installAdminMocks(page);
  let requestCount = 0;
  let failNext = false;
  await page.route('**/api/admin/plans', async (route) => {
    if (route.request().method() !== 'GET') {
      await route.fallback();
      return;
    }
    requestCount += 1;
    if (failNext) {
      failNext = false;
      await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify(buildAdminApiErrorEnvelope('temporary package catalog failure')) });
      return;
    }
    await route.fallback();
  });
  return { getRequestCount: () => requestCount, failNextRequest: () => { failNext = true; } };
}

test('package directory keeps modal focus while retaining the catalog on refresh failure', async ({ page }) => {
	await page.setViewportSize({ width: 1440, height: 1050 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const harness = await installPlanDirectoryHarness(page);
  await page.goto('/admin/plans');

  await expect(page.getByRole('heading', { name: /Standard package catalog|标准套餐目录/i })).toBeVisible();
  const primaryNav = page.locator('[data-ui="admin-primary-nav"]');
  const workspaceTabs = page.locator('[data-ui="admin-workspace-navigation"]');
  await expect(primaryNav.locator('a[href="/admin/subscriptions"]')).toHaveAttribute('aria-current', 'page');
  await expect(workspaceTabs.locator('a[href="/admin/plans"]')).toHaveAttribute('aria-current', 'page');
  await expect(workspaceTabs.locator('a[href="/admin/credit-packs"]')).not.toHaveAttribute('aria-current', 'page');
  await expect(page.getByRole('link', { name: /Open AI credit packs|打开AI 积分包/i })).toHaveCount(0);
  await expect(page.locator('[data-ui="plan-catalog-table"] table')).toBeVisible();
  await expect(page.locator('[data-ui="plan-catalog-table"] thead')).toContainText(/Package AI credits|套餐 AI 积分/i);
  await expect(page.locator('[data-ui="plan-catalog-item"]')).toHaveCount(4);
  await expect(page.locator('[data-ui="plan-catalog-table"] tbody .btn-primary')).toHaveCount(0);
  expect(harness.getRequestCount()).toBe(1);

  const rows = page.locator('[data-ui="plan-catalog-item"]');
  await expect(rows.nth(0)).toContainText('Free');
  await expect(rows.nth(1)).toContainText('Plus');
  await expect(rows.nth(2)).toContainText('Pro');
  await expect(rows.nth(3)).toContainText('Agency');
  await expect(rows.nth(0).getByText(/package has a published version|套餐已有发布版本/i)).toHaveCount(0);
  await expect(rows.nth(0).getByText(/3 core limits|3 项核心限制/i)).toHaveCount(0);
  await expect(page.locator('[data-ui="admin-workbench-dialog"]')).toHaveCount(0);

  const manage = page.getByRole('button', { name: /^Manage Free$|^管理 Free$/i });
  await manage.focus();
  await manage.press('Enter');
  await expect(page).toHaveURL(/focus=free/);
  await page.reload();
  await page.waitForLoadState('networkidle');
  const workbench = page.locator('[data-ui="admin-workbench-dialog"]');
  await expect(workbench).toContainText('Free');
  await expect(workbench.getByRole('tab', { name: /^Package parameters$|^套餐参数$/i })).toHaveAttribute('aria-selected', 'true');
  await expect(workbench.locator('input[type="number"]')).toHaveCount(9);
  await expect(workbench.getByText(/shared by all sites|所有站点共享/i).first()).toBeVisible();
  await workbench.locator('[data-ui="admin-workbench-close"]').click();
  await expect(page).toHaveURL(/\/admin\/plans$/);
  await expect(page.locator('[data-ui="admin-workbench-dialog"]')).toHaveCount(0);

  harness.failNextRequest();
  await page.getByRole('button', { name: /Refresh catalog|刷新目录/i }).click();
  await expect(page.getByText(/last successfully loaded catalog|最近一次成功加载的套餐目录/i)).toBeVisible();
  await expect(rows).toHaveCount(4);

  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(250);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});

test('package management combines readable limits, descriptions, and editing while creation stays in advanced maintenance', async ({ page }, testInfo) => {
	await page.setViewportSize({ width: 1440, height: 1050 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await installPlanDirectoryHarness(page);
  await page.goto('/admin/plans');

  await expect(page.getByRole('heading', { name: /Create package record|创建套餐记录/i })).toHaveCount(0);
  const freeRow = page.locator('[data-ui="plan-catalog-item"]').filter({ hasText: 'Free' });
  await expect(freeRow.getByText('Free', { exact: true })).toBeVisible();
  await expect(freeRow.getByText('free', { exact: true })).toHaveCount(0);
  const freeSubscriptions = freeRow.getByRole('link', { name: /All subscriptions.*Free|全部订阅.*Free/i });
  await expect(freeSubscriptions).toHaveAttribute('href', '/admin/subscriptions?plan_id=free&risk=all');
  await expect(freeSubscriptions).toContainText('›');
  await freeRow.getByRole('button', { name: /^Manage Free$|^管理 Free$/i }).click();
  const inspector = page.locator('[data-ui="admin-workbench-dialog"]');
  await expect(page).toHaveURL(/focus=free/);
  await expect(inspector.getByRole('heading', { name: /Manage Free|管理 Free/i })).toBeVisible();
  await expect(inspector.getByText(/Current package parameters|当前套餐参数/i)).toBeVisible();
  await expect(inspector.locator('input[type="number"]')).toHaveCount(9);
  await expect(inspector.getByText(/Text knowledge capacity|文字知识库容量/i).first()).toBeVisible();
  await expect(inspector.getByText(/Image knowledge capacity|图片知识库容量/i).first()).toBeVisible();
  await expect(inspector.getByText(/Customer-facing 30-day price|用户端展示并用于新支付宝订单/i)).toBeVisible();
  const costMonitoring = inspector.locator('[data-ui="plan-cost-monitoring"]');
  await expect(costMonitoring).not.toHaveAttribute('open');
  await costMonitoring.locator('summary').click();
  await expect(inspector.getByText(/Internal provider-cost monitoring threshold|Provider 成本监控阈值/i)).toBeVisible();
  await expect(inspector.getByRole('button', { name: /^Save$|^保存$/i })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  const screenshotPath = testInfo.outputPath('knowledge-capacity-admin.png');
  await inspector.screenshot({ path: screenshotPath });
  await testInfo.attach('knowledge-capacity-admin-workbench', { path: screenshotPath, contentType: 'image/png' });
  await inspector.locator('[data-ui="admin-workbench-close"]').click();

  await page.locator('#package-maintenance > summary').click();
  await expect(page.getByRole('heading', { name: /Create package record|创建套餐记录/i })).toBeVisible();
  await expect(page.getByRole('button', { name: /Create missing packages|创建缺失套餐|补齐缺失套餐/i })).toBeVisible();
});

test('package subscription drilldown labels its total separately from the active count', async ({ page }) => {
  await installPlanDirectoryHarness(page);
  const subscriptions = ['active', 'trialing', 'past_due', 'expired', 'canceled'].map(status => ({
    subscription: {
      subscription_id: `sub_free_${status}`, account_id: `acct_free_${status}`,
      plan_id: 'free', plan_version_id: 'free_v1', status,
    },
    account: { name: `Free subscription ${status}` },
  }));
  await page.route('**/api/admin/subscriptions?*', route => {
    const params = new URL(route.request().url()).searchParams;
    const items = subscriptions.filter(({ subscription }) => subscription.plan_id === params.get('plan_id')
      && (!params.get('status_group') || ['active', 'trialing', 'past_due', 'suspended'].includes(subscription.status)));
    return route.fulfill({ json: buildAdminApiEnvelope(subscriptionQueueFixture({ items, total: items.length }, params)) });
  });
  const initialCatalog = page.waitForResponse((response) => new URL(response.url()).pathname === '/api/admin/plans');
  await page.goto('/admin/plans');
  const payload = await (await initialCatalog).json();
  const free = payload.data.items.find((item: { plan: { plan_id: string } }) => item.plan.plan_id === 'free');
  free.subscription_counts = { total: 5, active: 3 };
  await page.route('**/api/admin/plans', (route) => route.fulfill({ json: payload }));
  await page.reload();
  await page.getByRole('button', { name: /语言|Language/ }).click();
  await page.getByRole('option', { name: /English/ }).click();

  const row = page.locator('[data-ui="plan-catalog-item"]').filter({ hasText: 'Free' });
  const countCell = row.locator('td').nth(2);
  const activeSubscriptions = countCell.getByRole('link', { name: /Active subscriptions.*3.*Free|活跃集合订阅.*3.*Free/ });
  await expect(activeSubscriptions).toContainText('3');
  await expect(activeSubscriptions).toHaveAttribute('href', '/admin/subscriptions?plan_id=free&risk=all&status_group=active');
  const allSubscriptions = countCell.getByRole('link', { name: /All subscriptions.*5.*Free|全部订阅.*5.*Free/ });
  await expect(allSubscriptions).toBeVisible();
  await expect(allSubscriptions).toHaveAttribute('href', '/admin/subscriptions?plan_id=free&risk=all');
  await page.setViewportSize({ width: 900, height: 1050 });
  await expect(allSubscriptions).toBeVisible();
  await expect.poll(() => allSubscriptions.evaluate((element) => {
    const link = element.getBoundingClientRect();
    const cell = element.closest('td')!.getBoundingClientRect();
    return link.left >= cell.left && link.right <= cell.right;
  })).toBe(true);
  for (const item of await page.locator('[data-ui="plan-catalog-item"]').all()) {
    for (const cellIndex of [4, 5]) {
      const cell = item.locator('td').nth(cellIndex);
      await expect.poll(() => cell.evaluate((element) => {
        const bounds = element.getBoundingClientRect();
        return [...element.querySelectorAll('p > span, button')].every((child) => {
          const content = child.getBoundingClientRect();
          return content.left >= bounds.left && content.right <= bounds.right;
        });
      })).toBe(true);
    }
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

  const queueRequest = page.waitForRequest((request) => new URL(request.url()).pathname === '/api/admin/subscriptions');
  await allSubscriptions.click();
  const query = new URL((await queueRequest).url()).searchParams;
  expect(query.get('plan_id')).toBe('free');
  expect(query.get('risk')).toBe('all');
  expect(query.has('status')).toBe(false);
  await expect(page).toHaveURL('/admin/subscriptions?plan_id=free&risk=all');
  await expect(page.locator('[data-ui="subscription-queue-item"]')).toHaveCount(5);
  await expect(page.getByText('Free subscription expired', { exact: true })).toBeVisible();
  await page.goBack();
  const activeRequest = page.waitForRequest((request) => new URL(request.url()).pathname === '/api/admin/subscriptions');
  await page.getByRole('link', { name: /Active subscriptions.*3.*Free|活跃集合订阅.*3.*Free/ }).click();
  const activeQuery = new URL((await activeRequest).url()).searchParams;
  expect(activeQuery.get('status_group')).toBe('active');
  expect(activeQuery.get('plan_id')).toBe('free');
  expect(activeQuery.get('risk')).toBe('all');
  expect(activeQuery.has('status')).toBe(false);
  await expect(page).toHaveURL(/status_group=active/);
  await expect(page.locator('[data-ui="subscription-status-filter-trigger"]')).toHaveAttribute('data-active', 'true');
  await expect(page.locator('[data-ui="subscription-queue-item"]')).toHaveCount(3);
  await expect(page.getByText('Free subscription active', { exact: true })).toBeVisible();
  await expect(page.getByText('Free subscription expired', { exact: true })).toHaveCount(0);
});

test('package initialization reports mixed results and retries only failed tiers', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 1050 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await installPlanDirectoryHarness(page);
  const planRequests: string[] = [];
  const versionRequests: string[] = [];
  let failPlusVersion = true;
  await page.route('**/api/admin/plans**', async (route) => {
    const request = route.request();
    if (request.method() === 'GET') {
      await route.fallback();
      return;
    }
    const pathname = new URL(request.url()).pathname;
    if (pathname === '/api/admin/plans') {
      planRequests.push(String(request.postDataJSON().plan_id));
    } else {
      const tierId = pathname.split('/').at(-2) || '';
      versionRequests.push(tierId);
      if (tierId === 'plus' && failPlusVersion) {
        failPlusVersion = false;
        await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify(buildAdminApiErrorEnvelope('plus version failed')) });
        return;
      }
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(buildAdminApiEnvelope({})) });
  });

  await page.goto('/admin/plans');
  const initialize = page.locator('button[aria-controls="package-maintenance"]');
  await expect(initialize).toBeInViewport();
  await page.screenshot({ path: testInfo.outputPath('package-initialization-entry-pc.png') });
  await page.setViewportSize({ width: 1056, height: 900 });
  await expect(initialize).toBeInViewport();
  await page.screenshot({ path: testInfo.outputPath('package-initialization-entry-narrow-pc.png') });
  await initialize.focus();
  await initialize.press('Enter');
  await expect(page.locator('#package-maintenance > summary')).toBeFocused();
  expect(planRequests).toHaveLength(0);
  expect(versionRequests).toHaveLength(0);
  await page.getByRole('button', { name: /Create missing packages|创建缺失套餐|补齐缺失套餐/i }).click();
  const results = page.locator('[data-ui="package-bootstrap-results"]');
  await expect(results).toContainText(/Plus.*failed/is);
  await expect(results).toContainText(/Agency.*succeeded/is);
  expect(planRequests).toEqual(['plus', 'agency']);
  expect(versionRequests).toEqual(['plus', 'agency']);

  await results.getByRole('button', { name: /Retry failed packages|重试失败套餐/i }).click();
  await expect(results).toContainText(/Plus.*succeeded/is);
  expect(planRequests).toEqual(['plus', 'agency', 'plus']);
  expect(versionRequests).toEqual(['plus', 'agency', 'plus']);
});

test('malformed parameter write keeps the submitted intent despite normal detail recovery', async ({ page }) => {
  await installPlanDirectoryHarness(page);
  let writes = 0, confirmationReads = 0;
  let failConfirmation = true;
  await page.route('**/api/admin/plans/free', async route => {
    if (route.request().method() === 'PATCH') {
      writes += 1; await route.fulfill({ json: buildAdminApiEnvelope({}) }); return;
    }
    await route.fallback();
  });
  await page.route('**/api/admin/plans/free/parameter-operations/**', async route => {
    confirmationReads += 1;
    if (failConfirmation) {
      await route.fulfill({ status: 503, json: buildAdminApiErrorEnvelope('read unavailable') }); return;
    }
    const url = new URL(route.request().url());
    await route.fulfill({ json: buildAdminApiEnvelope({ plan_id: 'free', operation_id: url.pathname.split('/').at(-1),
      action: 'parameters.update', source_revision: url.searchParams.get('source_revision'), state: 'unconfirmed', current: null, receipt: null }) });
  });
  await page.goto('/admin/plans');
  await page.locator('[data-ui="plan-catalog-item"]').filter({ hasText: /Free/ }).first().getByRole('button', { name: /Manage|管理/ }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.locator('input').first()).toBeVisible();
  await dialog.locator('input').first().fill('77');
  await dialog.getByRole('button', { name: /^Save$|^保存$/ }).click();
  const read = dialog.getByRole('button', { name: /Read operation result|读取操作结果/ });
  await expect(read).toBeEnabled();
  await expect(dialog).not.toContainText(/Write succeeded|写入已成功/);
  await read.click(); await expect(read).toBeEnabled();
  failConfirmation = false;
  await read.click(); await expect(read).toBeEnabled();
  await expect(dialog.locator('input').first()).toHaveValue('77');
  await expect(dialog.locator('input').first()).toBeDisabled();
  await expect(dialog.getByRole('button', { name: /^Save$|^保存$/ })).toBeDisabled();
  expect(writes).toBe(1); expect(confirmationReads).toBe(2);
});

for (const [locale, width] of [['zh-CN', 1024], ['en', 1440]] as const) {
  test(`package diagnostics keep the whole evidence batch at ${width}px (${locale})`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 920 });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.addInitScript(language => localStorage.setItem('locale', language), locale);
    await installAdminMocks(page);
    const cue = (code: string, severity: string, cost_currency?: string) => ({
      code: `package_fit.${code}`, severity, title: 'Untranslated raw title',
      detail: 'Claimed CNY evidence in an arbitrary raw sentence.', cost_currency,
    });
    let evidence = [
      cue('max_runs_per_period.too_conservative', 'warning'),
      cue('max_cost_cny_per_period.too_conservative', 'warning'),
      cue('shadow_cost_evidence_incomplete', 'info', 'CNY'),
    ];
    let reads = 0;
    await page.route('**/api/admin/plans', route => route.fulfill({ json: buildAdminApiEnvelope(planCatalog()) }));
    await page.route('**/api/admin/plans/pro', route => {
      reads += 1;
      expect(route.request().method()).toBe('GET');
      return route.fulfill({ json: buildAdminApiEnvelope({ ...planDetail(), package_fit_cues: evidence }) });
    });

    const dialog = page.getByRole('dialog');
    const list = dialog.getByRole('list', { name: /Package fit summary|套餐匹配情况/ });
    const rows = list.getByRole('listitem');
    const openDiagnostics = async () => {
      await dialog.getByRole('tab', { name: /^(Diagnostics|诊断)$/ }).click();
    };
    await page.goto('/admin/plans?focus=pro');
    await expect(list).toHaveCount(0);
    await openDiagnostics();
    await expect(rows).toHaveCount(3);
    await expect(rows.nth(0)).toContainText(/Run limit is below the tier baseline|运行次数上限低于档位基线/);
    await expect(rows.nth(1)).toContainText(/Internal CNY cost threshold is below the tier baseline|内部人民币成本阈值低于档位基线/);
    await expect(rows.nth(2)).toContainText(/cannot confirm headroom|不能确认是否还有余量/);
    await expect(rows.nth(0).locator('[data-ui="backoffice-status-badge"]')).toHaveText(/Warning|警告/);
    await expect(rows.nth(2).locator('[data-ui="backoffice-status-badge"]')).toHaveText(/Information|提示/);
    await expect(list).not.toContainText(/Untranslated raw title|arbitrary raw sentence/);
    await expect(dialog.locator('section[aria-labelledby="plan-diagnostics-title"]')).toContainText('pro');
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await list.screenshot({ path: testInfo.outputPath(`package-diagnostics-${locale}-${width}.png`) });
    expect(reads).toBe(1);

    evidence = [cue('shadow_cost_over_budget', 'warning'), cue('within_band', 'ok')];
    await page.reload();
    await openDiagnostics();
    await expect(rows).toHaveCount(2);
    await expect(rows.nth(0)).toContainText(/CNY cost comparison not confirmed|无法确认人民币成本比较/);
    await expect(rows.nth(1)).toContainText(/does not confirm that cost samples exist|不代表已有成本样本/);
    await expect(list).not.toContainText(/exceeds the internal threshold|已超过内部阈值|arbitrary raw sentence/);
    expect(reads).toBe(2);

    evidence = [];
    await page.reload();
    await openDiagnostics();
    await expect(dialog.locator('section[aria-labelledby="plan-diagnostics-title"]')).toBeVisible();
    await expect(list).toHaveCount(0);
    expect(reads).toBe(3);
  });
}
