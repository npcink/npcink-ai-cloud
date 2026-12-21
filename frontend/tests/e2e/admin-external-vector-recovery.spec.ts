import { expect, type Page } from '@playwright/test';
import { test } from './helpers/critical-network-fixture';
import { buildAdminApiEnvelope as ok, installAdminMocks } from './helpers/admin-operator-fixture';

const installedPages = new WeakSet<Page>();
async function installOnce(page: Page) {
  if (installedPages.has(page)) return;
  await installAdminMocks(page);
  installedPages.add(page);
}

function connection(provider = 'deepseek_search') {
  return { connection_id: `external_${provider}`, provider_id: provider, provider_type: 'web_search_provider', kind: 'web_search_provider', display_name: provider, enabled: true, configured: true, status: 'ready', base_url: 'https://example.test', source_role: 'execution_source', capability_ids: ['web_search'], runtime_profile_ids: ['web-search.managed'], config: {}, metadata: {} };
}
async function capture(page: Page, path: string, fullPage = true) {
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }));
  await page.screenshot({ path, fullPage });
}
const configure = async (page: Page, provider = 'deepseek_search') => {
  await page.locator(`[data-external-service-id="${provider}"]`).getByRole('button', { name: /^(Configure|配置)$/ }).click();
  return page.getByRole('dialog');
};
async function externalHarness(page: Page) {
  await installOnce(page);
  const state = { connections: [connection()] as unknown, writes: [] as Record<string, unknown>[] };
  await page.route('**/api/admin/provider-connections**', async route => {
    if (route.request().method() === 'GET') { await route.fulfill({ json: ok({ connections: state.connections }) }); return; }
    const body = route.request().postDataJSON();
    state.writes.push(body);
    state.connections = [connection(), { ...connection(String(body.provider_id)), ...body, configured: true }];
    await route.fulfill({ json: ok({}) });
  });
  return state;
}

test('S01 Zhihu keeps its independent search role', async ({ page }) => {
  const state = await externalHarness(page);
  await page.goto('/admin/external-services');
  let dialog = await configure(page, 'zhihu');
  await dialog.getByLabel(/Access Secret/).fill('synthetic');
  await dialog.getByLabel(/Allow this supplier|允许该供应商/).check();
  await dialog.getByRole('button', { name: /^(Save|保存)$/ }).click();
  await expect(dialog).toHaveCount(0);
  dialog = await configure(page, 'zhihu');
  await dialog.getByLabel(/Allow this supplier|允许该供应商/).uncheck();
  await dialog.getByRole('button', { name: /^(Save|保存)$/ }).click();
  await expect(dialog).toHaveCount(0);
  expect(state.writes.map(body => body.enabled)).toEqual([true, false]);
  for (const body of state.writes) expect(body).toMatchObject({ source_role: 'execution_source', capability_ids: ['web_search'], runtime_profile_ids: ['web-search.managed'], metadata: { service_role: 'primary' } });
});

test('S02 service draft survives cancelled refresh, history and link navigation', async ({ page }, testInfo) => {
  await vectorHarness(page);
  const state = await externalHarness(page);
  state.connections = [connection('zhihu')];
  await page.goto('/admin/vector-settings');
  await page.getByRole('link', { name: /^(Search & images|搜索与图片)$/ }).click();
  const dialog = await configure(page, 'zhihu');
  await dialog.getByRole('button', { name: /^(Replace credential|替换凭据)$/ }).click();
  await dialog.getByLabel(/Access Secret/).fill('test-unsaved-key');
  let native = 0;
  page.on('dialog', async item => { native++; await item.dismiss(); });
  await page.reload({ waitUntil: 'commit', timeout: 3000 }).catch(() => {});
  expect(native).toBe(1);
  await expect(dialog.getByLabel(/Access Secret/)).toHaveValue('test-unsaved-key');
  await page.goBack({ waitUntil: 'commit' });
  const confirmation = page.getByRole('dialog', { name: /Discard unsaved changes|放弃未保存的修改/ });
  await expect(confirmation).toBeVisible();
  await capture(page, testInfo.outputPath('external-draft-navigation-confirmation.png'), false);
  await confirmation.getByRole('button', { name: /Keep editing|继续编辑/ }).click();
  await expect(dialog.getByLabel(/Access Secret/)).toHaveValue('test-unsaved-key');
  await page.keyboard.press('Escape');
  await expect(confirmation).toBeVisible();
  await confirmation.getByRole('button', { name: /Keep editing|继续编辑/ }).click();
  await dialog.getByRole('button', { name: /^(Cancel replacement|取消替换)$/ }).click();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await page.getByRole('link', { name: /^(Site vector|站点向量)$/ }).click();
  await expect(page).toHaveURL(/vector-settings/);
  expect(state.writes).toEqual([]);
});

for (const replacement of [false, true]) test(`S03 Zhihu rejects blank ${replacement ? 'replacement' : 'new'} credentials before any write`, async ({ page }) => {
  const state = await externalHarness(page);
  if (replacement) state.connections = [connection('zhihu')];
  await page.goto('/admin/external-services');
  const dialog = await configure(page, 'zhihu');
  if (replacement) await dialog.getByRole('button', { name: /Replace credential|替换凭据/ }).click();
  await dialog.getByLabel(/Access Secret/).fill('   ');
  await dialog.getByLabel(/Allow this supplier|允许该供应商/).check();
  await dialog.getByRole('button', { name: /^(Save|保存)$/ }).click();
  await expect(dialog.getByRole('alert')).toContainText(/whitespace|空白/);
  expect(state.writes).toEqual([]);
});

for (const record of [null, { ...connection(), configured: undefined }]) test(`S04 malformed directory ${record ? 'missing field' : 'null entry'} stays recoverable`, async ({ page }) => {
  const state = await externalHarness(page);
  state.connections = [record];
  await page.goto('/admin/external-services');
  await expect(page.getByRole('heading', { name: /Search & images|搜索与图片/ })).toBeVisible();
  await expect(page.getByRole('button', { name: /Retry|重试/ })).toBeVisible();
  await expect(page.locator('[data-ui="external-service-table"]')).toHaveCount(0);
  state.connections = [connection()];
  await page.getByRole('button', { name: /Retry|重试/ }).click();
  await expect(page.locator('[data-external-service-id="deepseek_search"]')).toBeVisible();
  expect(state.writes).toEqual([]);
});
