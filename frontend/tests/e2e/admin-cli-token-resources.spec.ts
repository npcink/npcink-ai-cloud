import { expect, test } from '@playwright/test';
import { buildAdminApiEnvelope, installAdminMocks } from './helpers/admin-operator-fixture';

for (const width of [1056, 1440]) {
  test(`CLI token resource access requires explicit opt-in at ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 800 });
    await installAdminMocks(page);
    const legacy = {
      token_id: 'legacy', label: 'Old PC', scope: 'read_only', status: 'active', created_by: 'fixture',
      created_at: '2026-12-01T10:00:00Z', expires_at: '2026-12-31T10:00:00Z',
      last_used_at: null, last_used_ip: null, revoked_at: null, revoked_by: null,
    };
    const requests: unknown[] = [];
    const tokens: (typeof legacy & { resource_read?: boolean })[] = [legacy];
    await page.route('**/api/admin/cli-tokens', async (route) => {
      if (route.request().method() === 'POST') {
        requests.push(route.request().postDataJSON());
        const token = requests.length === 1
          ? { ...legacy, token_id: 'resources', label: 'Resources PC', resource_read: true }
          : { ...legacy, token_id: 'basic', label: 'Basic PC', resource_read: false };
        tokens.push(token);
        await route.fulfill({ status: 201, json: buildAdminApiEnvelope({ ...token, token: 'fixture-only' }) });
      } else {
        await route.fulfill({ json: buildAdminApiEnvelope({ tokens }) });
      }
    });
    await page.goto('/admin/cli-tokens');
    const basic = /仅可读取诊断数据|Diagnostics only/;
    const extended = /可读取诊断数据和资源|Diagnostics and resources/;
    await expect(page.getByRole('row', { name: /Old PC/ })).toContainText(basic);
    const name = /^(Issue token|签发令牌)$/i;
    const issue = page.getByRole('button', { name });
    const dialog = page.getByRole('dialog');
    const checkbox = dialog.getByRole('checkbox');
    await issue.click();
    await expect(checkbox).not.toBeChecked();
    await checkbox.press('Space');
    await expect(checkbox).toBeChecked();
    await page.keyboard.press('Escape');
    await issue.click();
    await expect(checkbox).not.toBeChecked();
    await checkbox.check();
    await dialog.getByRole('textbox').fill('Resources PC');
    await page.screenshot({ path: testInfo.outputPath(`issue-${width}.png`) });
    await dialog.getByRole('button', { name }).click();
    const receipt = page.locator('[data-ui="admin-cli-token-plaintext"]');
    await expect(receipt).toContainText(extended);
    await expect(page.getByRole('row', { name: /Resources PC/ })).toContainText(extended);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`receipt-${width}.png`) });
    await receipt.getByRole('button', { name: /Close|关闭/i }).click();
    await issue.click();
    await expect(checkbox).not.toBeChecked();
    await dialog.getByRole('textbox').fill('Basic PC');
    await dialog.getByRole('button', { name }).click();
    await expect(receipt).toContainText(basic);
    await expect(page.getByRole('row', { name: /Basic PC/ })).toContainText(basic);
    expect(requests).toEqual([{ label: 'Resources PC', resource_read: true }, { label: 'Basic PC' }]);
  });
}
