import { expect, test, type Page } from '@playwright/test';
import { quotaFixture } from '../fixtures/admin-account-evidence';
import {
  buildAdminApiEnvelope,
  buildAdminApiErrorEnvelope,
  installAdminMocks,
  LONG_ACCOUNT_ID,
} from './helpers/admin-operator-fixture';

async function installAccountSiteRuntimeFailure(page: Page) {
  await installAdminMocks(page);
  let failSiteRead = true;
  let siteRequestCount = 0;

  await page.route('**/api/admin/sites/site_mvp', async (route) => {
    siteRequestCount += 1;
    if (failSiteRead) {
      await route.fulfill({
        status: 403,
        contentType: 'application/json',
        body: JSON.stringify(
          buildAdminApiErrorEnvelope('runtime evidence unavailable')
        ),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(
        buildAdminApiEnvelope({
          runtime_summary: {
            total_runs: 12,
            failed_runs: 0,
            last_run_at: '2026-07-29T09:00:00Z',
          },
          commercial_policy: {
            site_id: 'site_mvp',
            usage_totals: {
              cost_cny: 18.5, cost_cny_known_count: 7, cost_cny_unknown_count: 1, cost_cny_snapshot_missing_count: 1,
              tokens_total: 2500,
              provider_calls: 8,
            },
            entitlement_snapshot: { site_limit: 3 },
          },
          coverage: {
            subscription_status: 'active',
            coverage_state: 'covered',
            display_package_label: 'Pro',
          },
          site_keys: [{ status: 'active' }],
        })
      ),
    });
  });

  return {
    getSiteRequestCount: () => siteRequestCount,
    recoverSiteRead: () => {
      failSiteRead = false;
    },
  };
}

test('account runtime diagnostics show unavailable evidence and recover through the bounded retry', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 1050 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const runtime = await installAccountSiteRuntimeFailure(page);

  await page.goto(`/admin/accounts/${LONG_ACCOUNT_ID}`);
  await page.getByRole('tab', { name: /Audit|审计|稽核/i }).click();

  const diagnostics = page.locator(
    '[data-ui="account-site-runtime-diagnostics"]'
  );
  await expect(diagnostics).toBeVisible();
  await diagnostics.locator('summary').click();
  // Unknown admin API failures surface the localized load-failure copy; the
  // backend prose stays diagnostic data and is not product copy.
  await expect(
    diagnostics.locator('[data-ui="account-site-runtime-error"]')
  ).toContainText(/Failed to load data|加载数据失败/i);
  await expect(
    diagnostics.locator('[data-ui="account-site-runtime-card"]')
  ).toHaveCount(0);
  expect(runtime.getSiteRequestCount()).toBe(1);

  runtime.recoverSiteRead();
  await diagnostics.getByRole('button', { name: /Retry|重试|重試/i }).click();

  const siteCard = diagnostics.locator(
    '[data-ui="account-site-runtime-card"][data-site-id="site_mvp"]'
  );
  await expect(siteCard).toBeVisible();
  await expect(siteCard).toContainText(/Healthy|健康|正常/i);
  await expect(siteCard.locator('[data-ui=provider-cost-cny]')).toContainText('¥18.50');
  await expect(siteCard.locator('[data-ui=provider-cost-cny]')).toContainText('7/8');
  await expect(
    diagnostics.locator('[data-ui="account-site-runtime-error"]')
  ).toHaveCount(0);
  expect(runtime.getSiteRequestCount()).toBe(2);
});


test('account advanced quota reads account ledger cost separately from the site diagnostic subtotal', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 950 });
  const quota = { ...quotaFixture(LONG_ACCOUNT_ID),
    internal_limits: [{ key: 'cost', unit: 'cny', used: 80, limit: 90, remaining: 10, usage_ratio: 80 / 90, unlimited: false, status: 'near_limit' }],
    totals: { cost_cny: 1e-9, cost_cny_known_count: 1, cost_cny_unknown_count: 0, cost_cny_snapshot_missing_count: 0 } };
  const writes: string[] = [];
  page.on('request', request => { if (request.method() !== 'GET' && request.url().includes('/api/admin/')) writes.push(request.method()); });
  const runtime = await installAccountSiteRuntimeFailure(page);
  runtime.recoverSiteRead();
  await page.route(`**/api/admin/accounts/${LONG_ACCOUNT_ID}/quota-summary`, route => route.fulfill({ json: buildAdminApiEnvelope(quota) }));
  await page.goto(`/admin/accounts/${LONG_ACCOUNT_ID}`);
  await page.getByRole('tab', { name: /Credits and usage|积分与用量/ }).click();
  await page.getByRole('button', { name: /View quota details|查看额度详情/ }).click();
  const dialog = page.getByRole('dialog', { name: /Quota details|额度详情/ });
  await dialog.getByRole('tab', { name: /Advanced|高级/ }).click();
  const advanced = dialog.locator('[data-ui=account-advanced-quota]');
  await expect(advanced.locator('[data-ui=provider-cost-cny]')).toHaveText('¥0.000000001');
  await expect(advanced).toContainText('¥90.00');
  await expect(advanced).not.toContainText('¥80.00');
  await expect(advanced).not.toContainText('¥18.50');
  expect(runtime.getSiteRequestCount()).toBe(0);
  await page.keyboard.press('Escape');
  await page.getByRole('tab', { name: /Audit|审计|稽核/i }).click();
  const diagnostics = page.locator('[data-ui=account-site-runtime-diagnostics]');
  await diagnostics.locator('summary').click();
  const siteCost = diagnostics.locator('[data-ui=account-site-runtime-card] [data-ui=provider-cost-cny]');
  await expect(siteCost).toContainText('¥18.50');
  await expect(siteCost).not.toContainText('¥0.000000001');
  expect(runtime.getSiteRequestCount()).toBe(1);
  quota.internal_limits[0].unit = 'usd';
  quota.internal_limits[0].limit = 3.457;
  await page.reload();
  await page.getByRole('tab', { name: /Credits and usage|积分与用量/ }).click();
  await page.getByRole('button', { name: /View quota details|查看额度详情/ }).click();
  await dialog.getByRole('tab', { name: /Advanced|高级/ }).click();
  await expect(advanced.locator('[data-ui=provider-cost-cny]')).toHaveText('¥0.000000001');
  await expect(advanced).toContainText(/Limit: N\/A|限制: 不适用|限制: 不可用/);
  await expect(advanced).not.toContainText(/限制: 3|Limit: 3/);
  expect(writes).toEqual([]);
});
