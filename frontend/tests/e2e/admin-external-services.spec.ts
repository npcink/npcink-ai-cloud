import { expect, test, type Page } from '@playwright/test';
import { buildAdminApiEnvelope, buildAdminApiErrorEnvelope, installAdminMocks } from './helpers/admin-operator-fixture';

const connections = [
  {
    connection_id: 'search_deepseek',
    provider_id: 'deepseek_search',
    provider_type: 'web_search_provider',
    kind: 'web_search_provider',
    display_name: 'DeepSeek Search',
    enabled: true,
    configured: true,
    status: 'ready',
    base_url: 'https://api.deepseek.com',
    source_role: 'execution_source',
    capability_ids: ['web_search'],
    runtime_profile_ids: ['web-search.managed'],
    config: { query_price_cny: { unit: 'CNY/query', amount: 0, provider_id: 'deepseek_search', base_url: 'https://api.deepseek.com' } },
    priced_search_sources: ['deepseek_search'],
    metadata: {},
    runtime_effective: true,
    runtime_effective_reason: 'primary',
    runtime_selection_slot: 'web_search_deepseek_search',
  },
];

const agentEndpoint = 'https://agent-api.bigmodel.cn/api/agent/managed/v1/';

async function installExternalServicesHarness(page: Page, development = false) {
  await installAdminMocks(page);
  if (development) await page.route('**/admin/session', route => route.fulfill({ json: buildAdminApiEnvelope({
    principal_id: 'platform:operator-e2e', identity_type: 'platform_admin', role: 'platform_admin',
    deployment: { environment: 'development' },
  }) }));
  const writes: Array<Record<string, unknown>> = [];
  let currentConnections: Array<Record<string, unknown>> = connections.map((connection) => ({ ...connection }));
  await page.route('**/api/admin/provider-connections**', async (route) => {
    const request = route.request();
    const pathname = new URL(request.url()).pathname;
    if (request.method() === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(buildAdminApiEnvelope({ connections: currentConnections, managed_agent_endpoint: development ? agentEndpoint : undefined })),
      });
      return;
    }
    if (request.method() === 'POST' && pathname.endsWith('/test')) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(buildAdminApiEnvelope({ ok: true })),
      });
      return;
    }
    if (request.method() === 'POST' || request.method() === 'PATCH') {
      const payload = request.postDataJSON() as Record<string, unknown>;
      writes.push(payload);
      const existingIndex = currentConnections.findIndex(
        (connection) => connection.provider_id === payload.provider_id && connection.kind === payload.kind
      );
      const nextConnection = {
        connection_id: String(payload.connection_id),
        provider_id: String(payload.provider_id),
        provider_type: String(payload.provider_type),
        kind: String(payload.kind),
        display_name: String(payload.display_name),
        enabled: Boolean(payload.enabled),
        configured: payload.credential === '' ? false : Boolean(payload.credential) || existingIndex >= 0,
        status: Boolean(payload.enabled) ? 'ready' : 'disabled',
        base_url: String(payload.base_url),
        source_role: String(payload.source_role),
        capability_ids: payload.capability_ids as string[],
        runtime_profile_ids: payload.runtime_profile_ids as string[],
        config: payload.config as Record<string, unknown>,
        metadata: payload.metadata as Record<string, unknown>,
      };
      currentConnections = existingIndex >= 0
        ? currentConnections.map((connection, index) => index === existingIndex ? nextConnection : connection)
        : [...currentConnections, nextConnection];
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(buildAdminApiEnvelope({})),
      });
      return;
    }
    await route.fallback();
  });
  return writes;
}

test('fixed service directory uses a table and one configuration workbench', async ({ page }, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1440, height: 1050 });
  const writes = await installExternalServicesHarness(page);
  await page.goto('/admin/external-services');
  const pageHeader = page.locator('[data-ui="backoffice-page-header"]');
  await expect(pageHeader).toBeVisible();
  const headerScreenshotPath = testInfo.outputPath('admin-external-services-unified-header-pc.png');
  await pageHeader.screenshot({ path: headerScreenshotPath });
  await testInfo.attach('admin-external-services-unified-header-pc', {
    path: headerScreenshotPath,
    contentType: 'image/png',
  });

  await expect(page.locator('[data-ui="external-service-table"]')).toBeVisible();
  await expect(page.locator('[data-external-service-id="deepseek_search"]')).toBeVisible();
  await expect(page.locator('[data-external-service-id="deepseek_search"]')).toContainText(/Search enabled and priced|通搜已启用并报价/i);
  await expect(page.locator('[data-external-service-id="zhihu"]')).toBeVisible();
  await expect(page.locator('[data-external-service-id]')).toHaveCount(2);
  await expect(page.locator('[data-external-service-id="deepseek_search"]')).toContainText(/Page: missing price|单页缺有效报价/);
  await expect(page.getByRole('button', { name: /Add|添加/i })).toHaveCount(0);
  await expect(page.locator('aside.admin-sidebar')).toHaveCSS('width', '208px');
  await expect(page.locator('[data-ui="external-service-directory"]')).toHaveScreenshot('admin-external-services-table-pc.png', {
    animations: 'disabled',
    caret: 'hide',
    scale: 'css',
    maxDiffPixelRatio: 0.015,
  });
  const pageScreenshotPath = testInfo.outputPath('admin-external-services-page-pc.png');
  await page.screenshot({ path: pageScreenshotPath, fullPage: true, animations: 'disabled' });
  await testInfo.attach('admin-external-services-page-pc', {
    path: pageScreenshotPath,
    contentType: 'image/png',
  });

  await page.setViewportSize({ width: 1056, height: 733 });
  const serviceTable = page.locator('[data-ui="external-service-table"]');
  expect(await serviceTable.evaluate(element => element.scrollWidth <= element.clientWidth + 1)).toBe(true);
  const configure = page.locator('[data-external-service-id="deepseek_search"]').getByRole('button', { name: /Configure|配置/i });
  const configureBox = await configure.boundingBox();
  expect(configureBox!.x + configureBox!.width).toBeLessThanOrEqual(1056);
  await configure.click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await page.screenshot({ path: testInfo.outputPath('external-services-1056.png'), fullPage: true, animations: 'disabled' });
  await page.setViewportSize({ width: 1440, height: 1050 });

  await page.getByRole('tab', { name: /Image sources|图库来源/i }).click();
  await expect(page.locator('[data-external-service-id="unsplash"]')).toBeVisible();
  await expect(page.locator('[data-external-service-id="pixabay"]')).toBeVisible();
  await expect(page.locator('[data-external-service-id="pexels"]')).toBeVisible();

  const unsplash = page.locator('[data-external-service-id="unsplash"]');
  await unsplash.getByRole('button', { name: /Configure|配置/i }).click();
  const dialog = page.getByRole('dialog', { name: /Configure Unsplash|配置 Unsplash/i });
  await expect(dialog).toBeVisible();
  const unsplashCredentialLink = dialog.locator('[data-external-credential-link="unsplash"]');
  await expect(unsplashCredentialLink).toHaveText(/Get Access Key|获取 Access Key/);
  await expect(unsplashCredentialLink).toHaveAttribute('href', 'https://unsplash.com/oauth/applications');
  await expect(unsplashCredentialLink).toHaveAttribute('target', '_blank');
  await expect(unsplashCredentialLink).toHaveAttribute('rel', 'noreferrer noopener');
  await dialog.getByLabel(/API key|API Key|Token/i).fill('test-image-key');
  await dialog.getByLabel(/Enable for runtime calls|启用于运行时调用/i).check();
  await page.keyboard.press('Escape');
  const discardDialog = page.getByRole('dialog', { name: /Discard unsaved changes|放弃未保存的修改/i });
  await expect(discardDialog).toBeVisible();
  await expect(discardDialog).toContainText(/will not affect the saved service settings|已保存的服务设置不会受影响/i);
  await discardDialog.getByRole('button', { name: /Keep editing|继续编辑/i }).click();
  await expect(dialog).toBeVisible();
  await expect(dialog.getByLabel(/API key|API Key|Token/i)).toHaveValue('test-image-key');
  await expect(dialog.getByLabel(/Enable for runtime calls|启用于运行时调用/i)).toBeChecked();
  await expect(dialog.locator('[data-width="compact"]')).toHaveScreenshot('admin-external-services-workbench-pc.png', {
    animations: 'disabled',
    caret: 'hide',
    scale: 'css',
    maxDiffPixelRatio: 0.015,
  });
  await testInfo.attach('admin-external-services-workbench', {
    body: await page.screenshot({ fullPage: true }),
    contentType: 'image/png',
  });
  await dialog.getByRole('button', { name: /Save settings|保存设置|^Save$|^保存$/i }).click();

  await expect.poll(() => writes.length).toBe(1);
  expect(writes[0]).toMatchObject({
    provider_id: 'unsplash',
    kind: 'image_source_provider',
    enabled: true,
    capability_ids: ['image_source'],
    runtime_profile_ids: ['image-source.managed'],
  });
  expect(writes[0]).not.toHaveProperty('priority');
  expect(writes[0]).not.toHaveProperty('note');
  await expect(page.locator('[data-external-service-feedback="unsplash"]')).toContainText(/saved|已保存/i);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(1440);
});

for (const width of [1440, 1056]) test(`shared model key and per-source quotes at ${width}px`, async ({ page }, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width, height: width === 1440 ? 1050 : 733 });
  const writes = await installExternalServicesHarness(page);
  await page.goto('/admin/external-services');
  await expect(page.locator('a[href="/admin/service-settings?tab=provider-budget"]')).toBeVisible();
  const row = page.locator('[data-external-service-id="deepseek_search"]');
  await expect(row.locator('a')).toHaveAttribute('href', '/admin/ai-resources?q=deepseek');
  await page.screenshot({ animations: 'disabled', path: testInfo.outputPath(`directory-${width}.png`) });
  await row.getByRole('button', { name: /Configure|配置/ }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.locator('input:not([type="checkbox"]):not([inputmode="decimal"])')).toHaveCount(0);
  await expect(dialog.getByRole('button', { name: /Replace|Clear|替换|清除/ })).toHaveCount(0);
  await expect(dialog.getByRole('link')).toHaveAttribute('href', '/admin/ai-resources?q=deepseek');
  const configurationTable = dialog.locator('[data-ui="admin-configuration-table"]');
  await expect(configurationTable).toBeVisible();
  await expect(configurationTable).toHaveAttribute('data-boundary', 'header-only');
  await expect(configurationTable).toHaveCSS('border-top-width', '0px');
  await expect(configurationTable.locator('[data-configuration-row="service-url"]')).toHaveCSS('border-top-width', '0px');
  await expect(dialog.locator('[data-ui="admin-workbench-close"]')).toHaveCSS('border-top-width', '0px');
  await expect(dialog.locator('[data-configuration-row="service-url"]')).toContainText('https://api.deepseek.com');
  const search = dialog.getByRole('checkbox', { name: /^(通搜|Search)$/ });
  await expect(search).toBeChecked();
  await search.uncheck();
  await search.check();
  const fetch = dialog.getByRole('checkbox', { name: /^(单页|Page)$/ });
  await expect(fetch).not.toBeChecked();
  await fetch.check();
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: /Keep editing|继续编辑/ }).click();
  await expect(fetch).toBeChecked();
  await expect(dialog).toContainText('¥0.005');
  expect(writes).toHaveLength(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  await page.screenshot({ path: testInfo.outputPath(`deepseek-${width}.png`) });
  const save = dialog.getByRole('button', { name: /^(Save|保存)$/ });
  await save.click();
  await expect(dialog).toHaveCount(0);
  expect(writes[0]).not.toHaveProperty('credential');
  expect(writes[0].config).toEqual({ ...connections[0].config,
    page_price_cny: { provider_id: 'deepseek_search', base_url: 'https://api.deepseek.com', unit: 'CNY/page', amount: 0.005 } });
  const zhihu = page.locator('[data-external-service-id="zhihu"]');
  await zhihu.getByRole('button', { name: /Configure|配置/ }).click();
  await dialog.getByLabel(/Access Secret/).fill('synthetic');
  await expect(dialog.getByRole('checkbox', { checked: true })).toHaveCount(0);
  for (const box of await dialog.getByRole('checkbox').all()) await box.check();
  await page.screenshot({ path: testInfo.outputPath(`zhihu-${width}.png`) });
  await save.click();
  await expect(dialog).toHaveCount(0);
  const quote = { provider_id: 'zhihu', base_url: 'https://developer.zhihu.com', unit: 'CNY/query' };
  expect(writes[1]).toMatchObject({ provider_id: 'zhihu', credential: 'synthetic', enabled: true,
    config: { query_prices_cny: { zhihu_search: { ...quote, amount: 0.02 }, zhihu_hot_list: { ...quote, amount: 0.01 } } } });
  await zhihu.getByRole('button', { name: /Configure|配置/ }).click();
  await expect(dialog.getByText(/Current saved credential remains unchanged|保留当前已保存凭据/i)).toBeVisible();
  await expect(dialog.locator('[data-external-credential-link="zhihu"]')).toHaveText(/Manage Access Secret|管理 Access Secret/);
  await expect(dialog.locator('[data-external-credential-link="zhihu"]')).toHaveAttribute('href', 'https://developer.zhihu.com/docs');
  await expect(dialog.getByLabel(/Access Secret/i)).toHaveCount(0);
  await dialog.getByRole('button', { name: /Replace credential|替换凭据/i }).click();
  await expect(dialog.getByLabel(/Access Secret/i)).toBeVisible();
  await dialog.getByRole('button', { name: /Cancel replacement|取消替换/i }).click();
  await expect(dialog.getByLabel(/Access Secret/i)).toHaveCount(0);

  await dialog.getByRole('button', { name: /Clear credential and disable|清除凭据并停用/ }).click();
  await expect(save).toHaveCount(0);
  await dialog.getByRole('button', { name: /Clear and disable|确认清除并停用/ }).click();
  await expect(dialog).toHaveCount(0);
  expect(writes[2]).toMatchObject({ enabled: false, credential: '', config: writes[1].config });
});

test('new DeepSeek only quotes Search and existing Zhihu retains its custom rate', async ({ page }) => {
  const writes = await installExternalServicesHarness(page);
  const custom = { unit: 'CNY/query', provider_id: 'zhihu', base_url: 'https://developer.zhihu.com', amount: 0.037 };
  await page.route('**/api/admin/provider-connections', route => route.request().method() !== 'GET' ? route.fallback() : route.fulfill({
    json: buildAdminApiEnvelope({ connections: [{ ...connections[0], connection_id: 'z', provider_id: 'zhihu',
      base_url: custom.base_url, priced_search_sources: ['zhihu_search'], config: { query_prices_cny: { zhihu_search: custom } } }] }),
  }));
  await page.goto('/admin/external-services');
  const dialog = page.getByRole('dialog');
  const save = dialog.getByRole('button', { name: /^(Save|保存)$/ });
  await page.locator('[data-external-service-id="deepseek_search"]').getByRole('button', { name: /Configure|配置/ }).click();
  await dialog.getByRole('checkbox', { name: /^(通搜|Search)$/ }).check();
  await dialog.getByLabel(/Allow this supplier|允许该供应商/).check();
  await save.click();
  await expect(dialog).toHaveCount(0);
  expect(writes[0]).not.toHaveProperty('credential');
  expect(writes[0].config).toEqual({ query_price_cny: { ...connections[0].config.query_price_cny, amount: 0.005 } });
  await page.locator('[data-external-service-id="zhihu"]').getByRole('button', { name: /Configure|配置/ }).click();
  await expect(dialog.getByRole('textbox', { name: /内容单价|Content price/ })).toHaveValue('0.037');
  await dialog.getByRole('checkbox', { name: /手动热榜|Manual hot list/ }).check();
  await save.click();
  await expect(dialog).toHaveCount(0);
  expect(writes[1]).not.toHaveProperty('credential');
  expect(writes[1].config).toEqual({ query_prices_cny: { zhihu_search: custom, zhihu_hot_list: { ...custom, amount: 0.01 } } });
});

test('edited prices reject invalid decimals, allow zero and never enable untouched Fetch', async ({ page }, testInfo) => {
  const writes = await installExternalServicesHarness(page);
  await page.goto('/admin/external-services');
  await page.locator('[data-external-service-id="deepseek_search"]').getByRole('button', { name: /Configure|配置/ }).click();
  const dialog = page.getByRole('dialog');
  const search = dialog.getByRole('textbox', { name: /通搜单价|Search price/ });
  const fetch = dialog.getByRole('textbox', { name: /单页单价|Page price/ });
  await expect(search).toHaveValue('0');
  await expect(fetch).toBeDisabled();
  const save = dialog.getByRole('button', { name: /^(Save|保存)$/ });
  for (const value of ['', ' ', '-1', '1e-4', 'NaN', '0.0000000001', '4000000.000000001']) {
    await search.fill(value);
    await save.click();
    await expect(dialog.getByRole('alert')).toContainText('4000000');
    expect(writes).toHaveLength(0);
  }
  await search.fill('0.000000001');
  await save.click();
  await expect(dialog).toHaveCount(0);
  expect(writes[0].config).toEqual({ query_price_cny: { ...connections[0].config.query_price_cny, amount: 1e-9 } });
  await page.locator('[data-external-service-id="zhihu"]').getByRole('button', { name: /Configure|配置/ }).click();
  await dialog.getByLabel(/Access Secret/).fill('synthetic');
  await dialog.getByRole('checkbox', { name: /手动热榜|Manual hot list/ }).check();
  await dialog.getByRole('textbox', { name: /手动热榜单价|Manual hot list price/ }).fill('0');
  await page.screenshot({ path: testInfo.outputPath('custom-zero.png'), animations: 'disabled' });
  await save.click();
  await expect(dialog).toHaveCount(0);
  expect(writes[1].config).toEqual({ query_prices_cny: { zhihu_hot_list: {
    unit: 'CNY/query', amount: 0, provider_id: 'zhihu', base_url: 'https://developer.zhihu.com' } } });
});

test('passed probes name only general search and content search', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1056, height: 733 });
  await installExternalServicesHarness(page);
  const verified = { ...connections[0], verification_status: 'passed' };
  await page.route('**/api/admin/provider-connections', route => route.fulfill({ json: buildAdminApiEnvelope({ connections: [
    { ...verified, priced_search_sources: ['deepseek_search', 'deepseek_fetch'] },
    { ...verified, connection_id: 'z', provider_id: 'zhihu', priced_search_sources: ['zhihu_search', 'zhihu_hot_list'] },
  ] }) }));
  await page.goto('/admin/external-services');
  await expect(page.locator('[data-external-service-id="deepseek_search"]')).toContainText(/仅通搜通过|Verified: search only/);
  await expect(page.locator('[data-external-service-id="zhihu"]')).toContainText(/仅内容通过|Verified: content only/);
  await page.screenshot({ path: testInfo.outputPath('probe-scope.png'), animations: 'disabled' });
});

test('shared key missing blocks enable and a paused provider retains custom prices', async ({ page }) => {
  const writes = await installExternalServicesHarness(page);
  const config = { ...connections[0].config, page_price_cny: { ...connections[0].config.query_price_cny, unit: 'CNY/page', amount: 0.009 }, other: true };
  await page.route('**/api/admin/provider-connections', route => route.fulfill({ json: buildAdminApiEnvelope({ connections: [
    { ...connections[0], configured: false, enabled: false, runtime_effective: false, config, priced_search_sources: ['deepseek_search', 'deepseek_fetch'] },
  ] }) }));
  await page.goto('/admin/external-services');
  await page.locator('[data-external-service-id="deepseek_search"]').getByRole('button', { name: /Configure|配置/ }).click();
  const dialog = page.getByRole('dialog');
  const runtime = dialog.getByLabel(/Allow this supplier|允许该供应商/);
  await runtime.check();
  const save = dialog.getByRole('button', { name: /^(Save|保存)$/ });
  await save.click();
  await expect(dialog.getByRole('alert')).toContainText('DeepSeek');
  expect(writes).toHaveLength(0);
  await runtime.uncheck();
  await dialog.getByRole('checkbox', { name: /^(通搜|Search)$/ }).uncheck();
  await save.click();
  await expect(dialog).toHaveCount(0);
  expect(writes[0].config).toEqual({ page_price_cny: config.page_price_cny, other: true });
});

test('connection test feedback stays with the affected service row', async ({ page }) => {
  await installExternalServicesHarness(page);
  await page.goto('/admin/external-services');

  const deepseek_search = page.locator('[data-external-service-id="deepseek_search"]');
  await deepseek_search.getByRole('button', { name: /^Test search$|^测试通搜$/i }).click();
  await expect(page.locator('[data-external-service-feedback="deepseek_search"]')).toContainText(/Verified: search only|仅通搜通过/i);
});


test('external supplier test translates network failures in row feedback', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('locale', 'zh-CN'));
  await installExternalServicesHarness(page);
  await page.route('**/api/admin/provider-connections/search_deepseek/test', async (route) => {
    await route.fulfill({ status: 502, contentType: 'application/json', body: JSON.stringify(
      buildAdminApiErrorEnvelope('web search provider request failed', 'provider.network_error')
    ) });
  });
  await page.goto('/admin/external-services');
  await page.locator('[data-external-service-id="deepseek_search"]').getByRole('button', { name: '测试通搜', exact: true }).click();
  await expect(page.locator('[data-external-service-feedback="deepseek_search"]')).toContainText('无法连接供应商');
  await expect(page.getByText('web search provider request failed')).toHaveCount(0);
});

for (const responseKind of ['unavailable', 'malformed'] as const) {
  test(`initial ${responseKind} read does not invent an empty writable configuration`, async ({ page }) => {
    const writes = await installExternalServicesHarness(page);
    let fail = true;
    await page.route('**/api/admin/provider-connections', async route => {
      if (!fail) return route.fallback();
      await route.fulfill({ status: responseKind === 'unavailable' ? 503 : 200, json: responseKind === 'unavailable'
        ? buildAdminApiErrorEnvelope('unavailable', 'provider.unavailable') : buildAdminApiEnvelope({}) });
    });
    await page.goto('/admin/external-services');
    await expect(page.getByRole('button', { name: /Retry|重试/ })).toBeVisible();
    await expect(page.locator('[data-ui="external-service-table"]')).toHaveCount(0);
    await expect(page.locator('[data-ui="backoffice-page-header"]')).not.toContainText('0/5');
    expect(writes).toHaveLength(0);
    fail = false;
    await page.getByRole('button', { name: /Retry|重试/ }).click();
    await expect(page.locator('[data-external-service-id="deepseek_search"]')).toBeVisible();
  });
}

test('saved changes with failed readback freeze the stale snapshot and retry only the read', async ({ page }) => {
  const writes = await installExternalServicesHarness(page);
  let failRead = false;
  await page.route('**/api/admin/provider-connections', async route => {
    if (route.request().method() !== 'GET' || !failRead) return route.fallback();
    await route.fulfill({ status: 503, json: buildAdminApiErrorEnvelope('unavailable', 'provider.unavailable') });
  });
  await page.goto('/admin/external-services');
  const row = page.locator('[data-external-service-id="deepseek_search"]');
  await row.getByRole('button', { name: /Configure|配置/ }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel(/Allow this supplier|允许该供应商/).uncheck();
  failRead = true;
  await dialog.getByRole('button', { name: /^Save$|^保存$/ }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.locator('[data-external-service-feedback="deepseek_search"]')).toContainText(/do not save again|无需再次保存/);
  await expect(page.locator('[data-ui="external-stale-snapshot"]')).toBeVisible();
  await expect(row.getByRole('button', { name: /Configure|配置/ })).toBeDisabled();
  await expect(row.getByRole('button', { name: /^Test search$|^测试通搜$/ })).toBeDisabled();
  expect(writes).toHaveLength(1);
  failRead = false;
  await page.getByRole('button', { name: /Retry|重试/ }).click();
  await expect(row.getByRole('button', { name: /Configure|配置/ })).toBeEnabled();
  await expect(row).toContainText(/Disabled|停用/);
  expect(writes).toHaveLength(1);
});

for (const theme of ['light', 'dark'] as const) {
test(`verification failures survive refresh and unobserved connections remain unverified in ${theme}`, async ({ page }, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.addInitScript(theme => localStorage.setItem('theme', theme), theme);
  await installExternalServicesHarness(page);
  await page.route('**/api/admin/provider-connections', async route => {
    await route.fulfill({ json: buildAdminApiEnvelope({ connections: [
      { ...connections[0], verification_status: 'failed', attention_required: true, last_error_code: 'provider.authentication_failed' },
      { ...connections[0], connection_id: 'external_zhihu', provider_id: 'zhihu', verification_status: 'not_observed' },
    ] }) });
  });
  await page.goto('/admin/external-services');
  const row = page.locator('[data-external-service-id="deepseek_search"]');
  await expect(row).toContainText(/Verification failed|验证失败/);
  await expect(row).toContainText('provider.authentication_failed');
  await expect(page.locator('[data-external-service-id="zhihu"]')).toContainText(/Not verified|未验证/);
  await page.reload();
  await expect(row).toContainText(/Verification failed|验证失败/);
  await page.screenshot({ path: testInfo.outputPath(`external-verification-${theme}.png`), fullPage: true, animations: 'disabled' });
});
}

test('service categories support URL replay, browser history and keyboard tabs on a narrow PC', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 900, height: 1000 });
  await installExternalServicesHarness(page);
  await page.goto('/admin/external-services?category=image');
  const images = page.getByRole('tab', { name: /Image sources|图库来源/ });
  const search = page.getByRole('tab', { name: /Web search|网页搜索/ });
  await expect(images).toHaveAttribute('aria-selected', 'true');
  await images.focus();
  await images.press('Home');
  await expect(search).toBeFocused();
  await expect(search).toHaveAttribute('aria-selected', 'true');
  await expect(page).toHaveURL(/category=search/);
  await search.press('End');
  await expect(images).toBeFocused();
  await expect(images).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('tabpanel')).toHaveAttribute('aria-labelledby', 'external-tab-image');
  await page.reload();
  await expect(images).toHaveAttribute('aria-selected', 'true');
  await search.click();
  await expect(page).toHaveURL(/category=search/);
  await page.goBack();
  await expect(images).toHaveAttribute('aria-selected', 'true');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath('external-categories-900.png'), fullPage: true });
});

for (const width of [1440, 900]) {
  test(`single image source policy and pinned restrictions at ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 1000 });
    const writes = await installExternalServicesHarness(page);
    await page.route('**/api/admin/provider-connections', route => route.fulfill({ json: buildAdminApiEnvelope({
      connections: ['pexels', 'unsplash'].map(id => ({
        ...connections[0], connection_id: `external_${id}`, provider_id: id, display_name: id,
        provider_type: 'image_source_provider', kind: 'image_source_provider',
        capability_ids: ['image_source'], runtime_profile_ids: ['image-source.managed'],
        runtime_effective: id === 'unsplash', runtime_selection_slot: 'image_source',
        runtime_effective_reason: id === 'unsplash' ? 'selectable' : 'restricted',
        config: id === 'pexels' ? { provider_mode: 'unsplash' } : {},
      })),
    }) }));
    await page.goto('/admin/external-services?category=image');
    const pinned = page.locator('[data-external-service-id="unsplash"]');
    await expect(pinned).toContainText(/Available for selection|可选用/);
    await expect(page.locator('[data-external-service-id="pexels"]')).toContainText(/Restricted by configuration|受配置限制/);
    await expect(page.locator('[data-external-service-id="pixabay"]')).toContainText(/Disabled|停用/);
    await expect(page.locator('body')).toContainText(/One source per search|每次只搜索一家/);
    await expect(page.locator('body')).not.toContainText(/parallel|并行/i);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`single-${width}.png`), fullPage: true });
    await pinned.getByRole('button', { name: /Configure|配置/ }).click();
    const dialog = page.getByRole('dialog');
    await expect(dialog).toContainText(/Defaults to Pexels|未指定时默认 Pexels/);
    await page.screenshot({ path: testInfo.outputPath(`policy-${width}.png`) });
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    expect(writes).toHaveLength(0);
  });
}


test('secondary prices never authorize a probe; retired rows allow disable and clear only', async ({ page }) => {
  const writes = await installExternalServicesHarness(page);
  await page.route('**/api/admin/provider-connections', route => route.fulfill({ json: buildAdminApiEnvelope({ connections: [
    { ...connections[0], verification_status: 'passed', priced_search_sources: ['deepseek_fetch'] },
    { ...connections[0], connection_id: 'z', provider_id: 'zhihu', priced_search_sources: ['zhihu_hot_list'] },
    { ...connections[0], connection_id: 'old', provider_id: 'jina_reader', display_name: 'Jina Reader', runtime_effective: false },
  ] }) }));
  await page.goto('/admin/external-services');
  for (const id of ['deepseek_search', 'zhihu']) await expect(page.locator(`[data-external-service-id="${id}"]`).getByRole('button', { name: id === 'zhihu' ? /^(Test content search|测试内容搜索)$/ : /^(Test search|测试通搜)$/ })).toBeDisabled();
  await expect(page.locator('[data-external-service-id="deepseek_search"]')).toContainText(/未验证|Not verified/);
  const row = page.locator('[data-external-service-id="retired:old"]');
  await expect(row.getByRole('button', { name: /^(Test|测试)$/ })).toHaveCount(0);
  await row.getByRole('button', { name: /Configure|配置/i }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('checkbox')).toHaveCount(0);
  await dialog.getByRole('button', { name: /^(Disable|停用)$/ }).click();
  await expect(dialog).toHaveCount(0);
  await row.getByRole('button', { name: /Configure|配置/i }).click();
  await dialog.getByRole('button', { name: /Clear credential and disable|清除凭据并停用/i }).click();
  await dialog.getByRole('button', { name: /Clear and disable|确认清除并停用/i }).click();
  await expect.poll(() => writes.length).toBe(2);
  for (const write of writes) expect(write).toMatchObject({ connection_id: 'old', provider_id: 'jina_reader', enabled: false });
  expect(writes[0]).not.toHaveProperty('credential');
  expect(writes[1].credential).toBe('');
});

test('managed account is unavailable without the development directory', async ({ page }) => {
  const writes = await installExternalServicesHarness(page);
  await page.goto('/admin/external-services?category=agent');
  await expect(page.locator('[data-external-service-id="zhihu"]')).toBeVisible();
  await expect(page.locator('a[href="/admin/external-services?category=agent"]')).toHaveCount(0);
  expect(writes).toEqual([]);
});

test('managed account uses the existing editor without testing or routing a model', async ({ page }, testInfo) => {
  const writes = await installExternalServicesHarness(page, true);
  await page.goto('/admin/external-services');
  const nav = page.locator('[data-ui="admin-workspace-navigation"]');
  const agent = nav.getByRole('link', { name: /托管 Agent|Managed Agent/ });
  await agent.click();
  await expect(agent).toHaveAttribute('aria-current', 'page');
  await expect(nav.locator('[aria-current="page"]')).toHaveCount(1);
  await expect(page.locator('#external-tab-agent')).toHaveCount(0);
  const row = page.locator('[data-external-service-id="zhipu"]');
  const configure = row.getByRole('button', { name: /Configure|配置/i });
  await expect(page.locator('a[href="/admin/service-settings?tab=provider-budget"]')).toBeVisible();
  await configure.click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText(agentEndpoint);
  const enabled = dialog.getByRole('checkbox');
  await expect(enabled).not.toBeChecked();
  for (const width of [1440, 1056]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(dialog.getByRole('button', { name: /Save|保存/i }).last()).toBeInViewport();
    await page.screenshot({ path: testInfo.outputPath(`agent-${width}.png`) });
  }
  await dialog.getByLabel(/API key|Token/i).fill('synthetic-test-key');
  await dialog.getByRole('button', { name: /Save|保存/i }).last().click();
  await expect(dialog).toBeHidden();
  expect(writes).toEqual([{ connection_id: 'zhipu', provider_id: 'zhipu', display_name: 'Zhipu',
    provider_type: 'managed_agent_account', kind: 'managed_agent_account', enabled: false,
    source_role: 'execution_source', base_url: agentEndpoint, config: {}, metadata: {},
    capability_ids: [], runtime_profile_ids: [], credential: 'synthetic-test-key' }]);
  await configure.click();
  await enabled.check();
  await dialog.getByRole('button', { name: /Save|保存/i }).last().click();
  await expect(dialog).toBeHidden();
  expect(writes[1]).not.toHaveProperty('credential');
  await expect(row).toContainText(/未验证|Not verified/i);
  await expect(row.getByRole('button', { name: /测试|Test/i })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('agent-directory.png') });
  await configure.click();
  await dialog.getByRole('button', { name: /Clear credential|清除凭据/i }).click();
  await dialog.getByRole('button', { name: /Clear and disable|确认清除/i }).click();
  await expect(dialog).toBeHidden();
  expect(writes).toHaveLength(3);
  expect(writes[2]).toMatchObject({ enabled: false, credential: '' });
});
