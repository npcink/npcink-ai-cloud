import { createHash } from 'node:crypto';
import { test, expect, type Page } from '@playwright/test';
import installer from '../../src/features/admin/cli-tokens/macos-installer.json' with { type: 'json' };
import { installRouteAcceptanceMocks } from './helpers/admin-route-fixtures';
import { buildAdminApiEnvelope, installAdminMocks } from './helpers/admin-operator-fixture';

test.use({ viewport: { width: 1440, height: 1050 } });

async function navigationMocks(page: Page) {
  await installAdminMocks(page);
  await installRouteAcceptanceMocks(page, '/admin/media-observability');
  await installRouteAcceptanceMocks(page, '/admin/vector-observability');
  await page.route('**/api/admin/agent-feedback?*', route => route.fulfill({ json: buildAdminApiEnvelope({ generated_at: '2026-10-07T06:00:00Z', totals: { events_total: 0 }, timeline: [], sites: [], workflows: [], steps: [], recent_events: [] }) }));
  const branch = {
    scope: 'operations_analysis', headline: 'Operations diagnosis', operator_summary: 'Review failed runs', status: 'attention', severity: 'warning',
    source_context: { advisor: {
      scope: 'operations_analysis', confidence: 'high', summary: 'Review failed runs',
      recommended_actions: [{ action: 'inspect_failed_runs_by_site_and_ability', requires_operator: true }],
      evidence: [{ kind: 'runtime', label: 'runtime-evidence-' + 'x'.repeat(160), ref: 'request-' + 'a'.repeat(180) }],
      signals: [{ code: 'ops.runtime_quality', failed_runs: 3, total_runs: 100 }],
    } },
  };
  await page.route('**/api/admin/advisor/ops-summary-preview?*', route => route.fulfill({ json: buildAdminApiEnvelope({ baseline: branch, ai: branch, comparison: { ai_used: false, ai_called: false } }) }));
}

async function expectParent(page: Page, href: string) {
  const active = page.locator('[data-ui="admin-primary-nav"] a[aria-current="page"]');
  await expect(active).toHaveCount(1);
  await expect(active).toHaveAttribute('href', href);
  await expect(page.locator('[data-ui="admin-route-breadcrumb"]')).toHaveCount(0);
}

test('CLI tokens are directly reachable from the Configuration sidebar', async ({ page }, testInfo) => {
  await installAdminMocks(page);
  await installRouteAcceptanceMocks(page, '/admin/cli-tokens');
  await page.goto('/admin/service-settings');
  const link = page.locator('[data-ui="admin-primary-nav"]')
    .getByRole('link', { name: /^(CLI 令牌|CLI tokens)$/i });
  await expect(link).toBeVisible();
  await expect(page.locator('[data-admin-secondary-navigation] a[href="/admin/cli-tokens"]')).toHaveCount(0);
  for (const width of [1440, 1056]) {
    await page.setViewportSize({ width, height: 1050 });
    await link.click();
    await expect(page).toHaveURL(/\/admin\/cli-tokens$/);
    await expectParent(page, '/admin/cli-tokens');
    await expect(page.getByRole('heading', { name: /^(CLI 令牌|CLI tokens)$/i, level: 1 })).toBeVisible();
    await expect(page.getByRole('button', { name: /签发令牌|Issue token/i })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`cli-tokens-sidebar-${width}.png`), animations: 'disabled' });
    await page.getByRole('button', { name: /打开快速跳转|Open quick switcher/i }).click();
    await expect(page.getByRole('dialog').locator('a[href="/admin/cli-tokens"]')).toHaveCount(1);
    await page.keyboard.press('Escape');
    await page.goBack();
    await expectParent(page, '/admin/service-settings');
  }
});

test('CLI tokens guide setup and upgrades and hide inactive history until requested', async ({ page }, testInfo) => {
  await installAdminMocks(page);
  await page.addInitScript(() => {
    const attempts = { token: 0, setup: 0 };
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: async (value: string) => {
        const kind = value === 'fixture-only-plaintext' ? 'token' : 'setup';
        if (++attempts[kind] === 1) throw new Error('test clipboard denial');
        sessionStorage.setItem(`test-clipboard-${kind}`, value);
      } },
    });
  });
  const row = {
    token_id: 'admintok_existing', label: 'Mac read-only', status: 'active', scope: 'read_only',
    created_at: '2026-12-01T10:00:00Z', expires_at: '2026-12-31T10:00:00Z', created_by: 'platform:fixture',
    last_used_at: null, last_used_ip: null, revoked_at: null, revoked_by: null,
  };
  const issued = { ...row, token_id: 'admintok_new', label: 'New Mac CLI' };
  let tokens = [row, { ...row, token_id: 'admintok_old', label: 'Old revoked Mac', status: 'revoked' },
    { ...row, token_id: 'admintok_expired', label: 'Expired Mac', status: 'expired' }];
  let failList = false;
  await page.route('**/api/admin/cli-tokens', async (route) => {
    if (route.request().method() === 'POST') {
      expect(route.request().postDataJSON()).toEqual({ label: issued.label });
      tokens = [issued, ...tokens];
      await route.fulfill({ status: 201, json: buildAdminApiEnvelope({ ...issued, token: 'fixture-only-plaintext' }) });
    } else if (failList) {
      await route.fulfill({ status: 503, body: 'fixture unavailable' });
    } else {
      await route.fulfill({ json: buildAdminApiEnvelope({ tokens }) });
    }
  });
  await page.route('**/api/admin/cli-tokens/admintok_existing/revoke', async (route) => {
    expect(route.request().method()).toBe('POST');
    tokens = tokens.map((token) => token.token_id === row.token_id ? { ...token, status: 'revoked' } : token);
    failList = true;
    await route.fulfill({ json: buildAdminApiEnvelope({ token_id: row.token_id, status: 'revoked' }) });
  });

  await page.goto('/admin/cli-tokens');
  const setup = page.locator('[data-ui="admin-cli-agent-setup"]');
  const copySetup = setup.getByRole('button', { name: /^(Copy for local AI|复制给本地 AI)$/i });
  await expect(copySetup).toBeEnabled();
  await expect(setup.getByText(/Enter the token only in Terminal|只在 Mac 终端输入令牌/i)).toBeVisible();
  const active = page.locator('[data-ui="admin-cli-active-tokens"]');
  const history = page.locator('[data-ui="admin-cli-token-history"]');
  await expect(active.getByRole('row')).toHaveCount(2);
  await expect(history.getByText('Old revoked Mac')).toBeHidden();
  await expect(active.getByText(row.token_id)).toBeHidden();
  await active.locator('summary').click();
  await expect(active.getByText(row.token_id)).toBeVisible();
  await active.locator('summary').click();
  for (const width of [1440, 1056]) {
    await page.setViewportSize({ width, height: 900 });
    await page.reload();
    await expect(active.getByRole('heading')).toHaveText(/^(Active tokens \(1\)|有效令牌（1）)$/i);
    await expect(history.locator(':scope > summary')).toHaveText(/\(2\)|（2）/);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`cli-tokens-active-${width}.png`), animations: 'disabled' });
  }
  const installGuide = page.locator('[data-ui="admin-cli-install-guide"]');
  const installCommand = installGuide.locator('pre').filter({ hasText: installer.sha256 });
  await expect(installGuide.locator('summary')).toBeVisible();
  await expect(installCommand).toBeHidden();
  await installGuide.locator('summary').focus();
  await page.keyboard.press('Enter');
  await expect(installCommand).toBeVisible();
  await expect(installGuide.locator('pre').filter({ hasText: /npcink" login --base-url/ })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath('cli-tokens-install-guide-1056.png'), animations: 'disabled' });
  await installGuide.locator('summary').click();
  await expect(installCommand).toBeHidden();
  await history.locator(':scope > summary').click();
  await expect(history.getByText('Old revoked Mac')).toBeVisible();
  await expect(history.getByText('Expired Mac')).toBeVisible();
  await expect(history.getByRole('button', { name: /^(Revoke|吊销)$/i })).toHaveCount(0);
  await history.locator(':scope > summary').click();

  const issue = page.getByRole('button', { name: /^(Issue token|签发令牌)$/i });
  await issue.click();
  const issueDialog = page.getByRole('dialog');
  await issueDialog.getByRole('textbox').fill(issued.label);
  await issueDialog.getByRole('button', { name: /^(Issue token|签发令牌)$/i }).click();
  await expect(issueDialog).toBeHidden();
  const plaintext = page.locator('[data-ui="admin-cli-token-plaintext"]');
  await expect(plaintext.getByText('fixture-only-plaintext')).toBeVisible();
  await expect(issue).toBeDisabled();
  await copySetup.click();
  const promptFallback = setup.getByRole('textbox');
  await expect(promptFallback).toBeVisible();
  await expect(promptFallback).not.toHaveValue(/fixture-only-plaintext/);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await copySetup.click();
  await expect(promptFallback).toBeHidden();
  await expect(setup.getByRole('status')).toHaveText(/No token was included|不含令牌/i);
  const prompt = await page.evaluate(() => sessionStorage.getItem('test-clipboard-setup'));
  expect(prompt).toContain(`${new URL(page.url()).origin}${installer.path}`);
  expect(prompt).toContain(installer.sha256);
  expect(prompt).toContain('if supports_diagnostics "$managed"; then');
  expect(prompt).toContain('path_cli=$(type -P npcink) && supports_diagnostics "$path_cli"');
  expect(prompt).toContain('diagnostics runs --help');
  expect(prompt).toContain('diagnostics feedback --help');
  expect(prompt).toContain('diagnostics runtime --recent-minutes 1440');
  expect(prompt).toContain(`diagnostics runs --issue-code 'ISSUE_CODE' --recent-minutes 1440 --base-url '${new URL(page.url()).origin}'`);
  expect(prompt).not.toContain('fixture-only-plaintext');
  expect(prompt).not.toContain('admintok_new');
  await plaintext.getByRole('button', { name: /^(Copy|复制)$/i }).click();
  await expect(plaintext.getByRole('alert')).toBeVisible();
  await plaintext.getByRole('button', { name: /^(Copy|复制)$/i }).click();
  await expect(plaintext.getByRole('button', { name: /^(Copied|已复制)$/i })).toBeVisible();
  await plaintext.getByRole('button', { name: /^(Close|关闭)$/i }).click();
  await expect(plaintext).toHaveCount(0);

  await active.getByRole('row', { name: /Mac read-only/ }).getByRole('button', { name: /^(Revoke|吊销)$/i }).click();
  const confirmation = page.getByRole('dialog');
  await expect(confirmation.getByText(row.token_id)).toBeVisible();
  await expect(confirmation.getByText(/Mac read-only/)).toBeVisible();
  await confirmation.getByRole('button', { name: /^(Revoke|吊销)$/i }).click();
  await expect(active.getByRole('alert')).toBeVisible();
  await expect(active.getByRole('table')).toHaveCount(0);
  failList = false;
  await active.getByRole('button', { name: /Retry|重试/i }).click();
  await expect(active.getByText(issued.label)).toBeVisible();
  await expect(active.getByText(row.label)).toHaveCount(0);
  await expect(history.getByText(row.label)).toBeHidden();
  await history.locator(':scope > summary').click();
  await expect(history.getByText(row.label)).toBeVisible();
});

test('CLI tokens ship the advertised installer without an Admin session', async ({ request }) => {
  const download = await request.get(installer.path, { maxRedirects: 0 });
  expect(download.status()).toBe(200);
  expect(download.headers()['content-disposition']).toContain('attachment;');
  expect(createHash('sha256').update(await download.body()).digest('hex')).toBe(installer.sha256);
  const unknown = await request.get('/downloads/npcink/unknown.sh', { maxRedirects: 0 });
  expect(unknown.status()).toBe(404);
});

test('all observation pages expose one shared family with the correct parent', async ({ page }, testInfo) => {
  await navigationMocks(page);
  const pluginRequests: string[] = [];
  page.on('request', request => { if (request.url().includes('/api/admin/plugin-observability?')) pluginRequests.push(request.url()); });
  const routes = ['/admin/usage-statistics', '/admin/plugin-observability', '/admin/media-observability', '/admin/vector-observability', '/admin/usage-statistics?view=quality'];
  for (const route of routes) {
    await page.goto(`${route}${route.includes('?') ? '&' : '?'}window=720&site=site_mvp`);
    await expectParent(page, '/admin/usage-statistics');
    const nav = page.locator('[data-ui="admin-observability-tabs"]');
    await expect(nav.getByRole('link')).toHaveCount(5);
    const active = nav.locator('[aria-current="page"]');
    await expect(active).toHaveCount(1);
    await expect(active).toHaveAttribute('href', `${route}${route.includes('?') ? '&' : '?'}window=720&site=site_mvp`);
    await expect(nav.locator('a[href="/admin/plugin-observability?window=720&site=site_mvp"]')).toBeVisible();
    if (route === '/admin/plugin-observability') {
      await expect(page.locator('[data-ui="admin-observation-window"]').getByRole('button', { name: /^30 天$|^30 days$/i })).toHaveAttribute('aria-pressed', 'true');
      await expect.poll(() => pluginRequests.some(url => url.includes('window_hours=720') && url.includes('site_id=site_mvp'))).toBe(true);
    }
    await page.screenshot({ path: testInfo.outputPath(`${route.split('/').at(-1)!.replace('?', '-')}-1440.png`), fullPage: true });
  }
});

test('observation links and parent return preserve scope through browser history', async ({ page }) => {
  await navigationMocks(page);
  await page.goto('/admin/usage-statistics?window=720&site=site_mvp');
  await page.locator('[data-ui="admin-observability-tabs"] a[href^="/admin/plugin-observability"]').click();
  await expect(page).toHaveURL(/\/admin\/plugin-observability\?window=720&site=site_mvp$/);
  await expect(page.getByRole('heading', { name: /^插件观测$|^Plugin Observability$/i })).toBeVisible();
  await page.locator('[data-ui="admin-observability-tabs"] a[href^="/admin/media-observability"]').click();
  await expect(page).toHaveURL(/\/admin\/media-observability\?window=720&site=site_mvp$/);
  await page.goBack();
  await expect(page).toHaveURL(/\/admin\/plugin-observability\?window=720&site=site_mvp$/);
  await page.reload();
  await expectParent(page, '/admin/usage-statistics');
  await page.locator('[data-ui="admin-observability-tabs"] a[href^="/admin/usage-statistics?"]').first().click();
  await expect(page).toHaveURL(/\/admin\/usage-statistics\?window=720&site=site_mvp$/);
});

test('observation navigation wraps on mobile and remains keyboard reachable', async ({ page }, testInfo) => {
  await navigationMocks(page);
  const requests: string[] = [];
  page.on('request', request => { if (request.url().includes('/api/admin/plugin-observability?')) requests.push(request.url()); });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/admin/plugin-observability?window=336');
  await expect(page.locator('[data-ui="admin-observation-window"]').getByRole('button', { name: /^14 天$|^14 days$/i })).toHaveAttribute('aria-pressed', 'true');
  await expect.poll(() => requests.some(url => url.includes('window_hours=336'))).toBe(true);
  const nav = page.locator('[data-ui="admin-observability-tabs"]');
  await expect(nav.getByRole('link')).toHaveCount(5);
  for (const link of await nav.getByRole('link').all()) {
    const box = await link.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.height).toBeGreaterThanOrEqual(32);
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(390);
  }
  await nav.getByRole('link').first().focus();
  await page.keyboard.press('Tab');
  await expect(nav.locator('a[href^="/admin/plugin-observability"]')).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath('plugin-navigation-mobile.png'), fullPage: true });
});

test('diagnostic pages share visible entrances and retain an owning parent', async ({ page }, testInfo) => {
  await navigationMocks(page);
  for (const route of ['/admin/audit', '/admin/agent-feedback']) {
    await page.goto(route);
    await expectParent(page, '/admin/troubleshooting');
    const nav = page.locator('[data-ui="admin-diagnostic-navigation"]');
    await expect(nav.getByRole('link')).toHaveCount(3);
    await expect(nav.locator('[aria-current="page"]')).toHaveCount(1);
    await expect(nav.locator('[aria-current="page"]')).toHaveAttribute('href', route === '/admin/agent-feedback' ? `${route}?window=24` : route);
    await page.screenshot({ path: testInfo.outputPath(`${route.split('/').at(-1)}-1440.png`), fullPage: true });
  }
  await page.setViewportSize({ width: 390, height: 844 });
  const nav = page.locator('[data-ui="admin-diagnostic-navigation"]');
  for (const link of await nav.getByRole('link').all()) {
    const box = (await link.boundingBox())!;
    expect(box.x + box.width).toBeLessThanOrEqual(390);
  }
  await page.screenshot({ path: testInfo.outputPath('diagnostic-navigation-mobile.png'), fullPage: true });
});

test('audit navigation translates supported site scope and exposes a return entrance', async ({ page }) => {
  await navigationMocks(page);
  await page.goto('/admin/agent-feedback?window=168&site=site_mvp');
  const nav = page.locator('[data-ui="admin-diagnostic-navigation"]');
  await expect(nav.locator('a[href^="/admin/audit"]')).toHaveAttribute('href', '/admin/audit?site_id=site_mvp');
  await nav.locator('a[href^="/admin/audit"]').click();
  await expect(page).toHaveURL(/\/admin\/audit\?site_id=site_mvp$/);
  await expect(page.locator('input[name="site_id"]')).toHaveValue('site_mvp');
  await expect(nav.locator('a[href^="/admin/agent-feedback"]')).toHaveAttribute('href', '/admin/agent-feedback?window=24&site=site_mvp');
  await expect(nav.locator('a[href^="/admin/ai-advisor"]')).toHaveCount(0);
});

test('plugin navigation stays available on a load error and explains short-window transitions', async ({ page }) => {
  await navigationMocks(page);
  await page.route('**/api/admin/plugin-observability?*', route => route.fulfill({ status: 503, json: {} }));
  await page.goto('/admin/plugin-observability?window=24');
  await expect(page.locator('main').getByRole('alert')).toBeVisible();
  const nav = page.locator('[data-ui="admin-observability-tabs"]');
  await expect(nav).toBeVisible();
  await expect(nav.locator('a[href^="/admin/media-observability"]')).toHaveAttribute('title', /近 14 天|last 14 days/);
  await expect(nav.locator('a[href^="/admin/media-observability"]')).toHaveAttribute('href', '/admin/media-observability?window=336');
  const change = nav.locator('[data-ui="admin-navigation-scope-change"]').first();
  await expect(change).toContainText(/近 14 天|Last 14 days/);
  await change.getByRole('button').focus();
  await expect(page.getByRole('tooltip')).toContainText(/不支持当前时间窗|does not support the current window/);
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole('tooltip')).toBeVisible();
  await expect.poll(() => page.getByRole('tooltip').evaluate(element => {
    const rect = element.getBoundingClientRect();
    return rect.left >= 0 && rect.right <= window.innerWidth;
  })).toBe(true);
  await page.setViewportSize({ width: 1440, height: 1050 });
  await page.keyboard.press('Escape');
  await expect(page.getByRole('tooltip')).toHaveCount(0);
  await change.getByRole('button').click();
  await expect(page.getByRole('tooltip')).toBeVisible();
});

async function expectWholePageFits(page: Page) {
  await expect.poll(() => page.evaluate(() => ({
    width: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth),
    viewport: document.documentElement.clientWidth,
  }))).toMatchObject({ viewport: 390 });
  await expect.poll(() => page.evaluate(() => Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
}

test('every observation and diagnostic page fits the whole narrow viewport', async ({ page }, testInfo) => {
  await navigationMocks(page);
  await page.setViewportSize({ width: 390, height: 844 });
  for (const route of ['/admin/ai-advisor', '/admin/usage-statistics', '/admin/plugin-observability', '/admin/media-observability', '/admin/vector-observability', '/admin/usage-statistics?view=quality', '/admin/audit', '/admin/agent-feedback', '/admin/troubleshooting']) {
    const endpoint = route === '/admin/ai-advisor' ? '/api/admin/advisor/ops-summary-preview'
      : route === '/admin/audit' ? '/api/admin/audit-events'
        : route.includes('view=quality') ? '/api/admin/editor-assist-quality'
          : route.includes('usage-statistics') || route === '/admin/troubleshooting' ? '/api/admin/runtime-telemetry'
            : `/api${route}`;
    const loaded = route === '/admin/ai-advisor' ? Promise.resolve() : page.waitForResponse(response => new URL(response.url()).pathname === endpoint);
    await page.goto(route);
    await loaded;
    await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
    await expectParent(page, route.includes('observability') || route.includes('usage-statistics') ? '/admin/usage-statistics' : '/admin/troubleshooting');
    if (route === '/admin/ai-advisor') await expect(page.locator('[data-ui="ai-advisor-paused"]')).toBeVisible();
    await expectWholePageFits(page);
    await page.screenshot({ path: testInfo.outputPath(`${route.split('/').at(-1)!.replace('?', '-')}-390.png`), fullPage: true });
  }
});


test('summary windows match controls, URL and requests while runtime keeps 90 days', async ({ page }) => {
  await navigationMocks(page);
  const requests: string[] = [];
  page.on('request', request => requests.push(request.url()));
  for (const [route, endpoint] of [
    ['/admin/media-observability', '/api/admin/media-observability'],
    ['/admin/vector-observability', '/api/admin/vector-observability'],
    ['/admin/usage-statistics?view=quality', '/api/admin/editor-assist-quality'],
    ['/admin/plugin-observability', '/api/admin/plugin-observability'],
  ]) {
    requests.length = 0;
    await page.goto(`${route}${route.includes('?') ? '&' : '?'}window=2160`);
    await expect(page).toHaveURL(/window=720$/);
    const controls = route.includes('plugin-observability') ? page : page.locator('[data-ui="admin-observation-window"]');
    await expect(controls.getByRole('button', { name: /^(近 )?30 天$|^(Last )?30 days$/i })).toHaveAttribute('aria-pressed', 'true');
    await expect(controls.getByRole('button', { name: /90 天|90 days/i })).toHaveCount(0);
    await expect.poll(() => requests.some(url => url.includes(`${endpoint}?`) && url.includes('window_hours=720'))).toBe(true);
    expect(requests.some(url => url.includes(`${endpoint}?`) && url.includes('window_hours=2160'))).toBe(false);
  }
  await page.goto('/admin/usage-statistics?window=2160');
  await expect(page.locator('[data-ui="admin-observation-window"]').getByRole('button', { name: /90 天|90 days/i })).toHaveAttribute('aria-pressed', 'true');
  const nav = page.locator('[data-ui="admin-observability-tabs"]');
  await expect(nav.locator('a[href^="/admin/media-observability"]')).toHaveAttribute('href', '/admin/media-observability?window=720');
  await expect(nav.locator('a[href^="/admin/media-observability"]')).toHaveAttribute('title', /近 30 天|last 30 days/);
});

test('paused advisor stays readable on narrow screens without any advisor calls', async ({ page }) => {
  await navigationMocks(page);
  await page.setViewportSize({ width: 390, height: 844 });
  const requests: string[] = [];
  page.on('request', request => { if (request.url().includes('/api/admin/advisor/')) requests.push(request.url()); });
  await page.goto('/admin/ai-advisor');
  await expect(page.locator('[data-ui="ai-advisor-paused"]')).toBeVisible();
  await expectWholePageFits(page);
  expect(requests).toEqual([]);
});

test('diagnostics returns to runtime observation without dropping the supported scope', async ({ page }) => {
  await navigationMocks(page);
  await page.goto('/admin/troubleshooting?window=2160&site=site_mvp&function=text');
  const observation = page.getByRole('main').getByRole('link', { name: /^(Runtime observation|运行观测)$/ });
  await expect(observation).toHaveAttribute('href', '/admin/usage-statistics?window=2160&from=troubleshooting&group=sites&site=site_mvp&function=text');
  await observation.click();
  await expect(page).toHaveURL(/\/admin\/usage-statistics\?window=2160.*site=site_mvp&function=text/);
  const nav = page.locator('[data-ui="admin-observability-tabs"]');
  for (const route of ['/admin/plugin-observability', '/admin/media-observability', '/admin/vector-observability']) {
    await expect(nav.locator(`a[href^="${route}"]`)).toHaveAttribute('href', `${route}?window=720&site=site_mvp`);
  }
  await expect(nav.locator('a[href*="view=quality"]')).toHaveAttribute('href', '/admin/usage-statistics?view=quality&window=720&site=site_mvp');
});


test('all six Admin families use one centered PC header navigation without utility overlap', async ({ page }, testInfo) => {
  await navigationMocks(page);
  const routes = ['/admin/accounts', '/admin/subscriptions', '/admin/ai-resources', '/admin/service-settings', '/admin/vector-observability', '/admin/audit'];
  for (const route of routes) {
    await page.goto(route);
    const header = page.locator('[data-ui="admin-header-layout"]');
    const nav = page.locator('[data-admin-secondary-navigation]');
    await expect(nav).toHaveCount(1);
    await expect(nav.locator('[aria-current="page"]')).toHaveCount(1);
    await expect(page.locator('main [data-admin-secondary-navigation], main [data-ui="admin-workspace-navigation"], main [data-ui="admin-observability-tabs"], main [data-ui="admin-diagnostic-navigation"]')).toHaveCount(0);
    await expect(page.locator('[data-ui="admin-route-breadcrumb"]')).toHaveCount(0);
    for (const width of [1920, 1440, 1056]) {
      await page.setViewportSize({ width, height: 1050 });
      await expect.poll(async () => {
        const geometry = await nav.boundingBox();
        const frame = await header.boundingBox();
        return geometry && frame ? Math.abs((geometry.x + geometry.width / 2) - (frame.x + frame.width / 2)) : 999;
      }).toBeLessThan(2);
      // ResizeObserver places the menu on its own row after the viewport changes.
      // Centering alone can already pass before that placement has settled.
      await expect.poll(async () => {
        const navBox = (await nav.boundingBox())!;
        const utilityBox = (await page.getByRole('button', { name: /Open quick switcher|打开快速跳转/i }).boundingBox())!;
        return navBox.y >= utilityBox.y + utilityBox.height || navBox.x + navBox.width <= utilityBox.x;
      }).toBe(true);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    }
  }
  await page.goto('/admin/vector-observability?window=336&site=site_mvp');
  await page.setViewportSize({ width: 1920, height: 1050 });
  await expect(page.locator('[data-ui="admin-header-layout"]')).toHaveAttribute('data-navigation-layout', 'inline');
  await page.screenshot({ path: testInfo.outputPath('secondary-navigation-zh-1920.png'), fullPage: true, animations: 'disabled' });
  await page.getByRole('button', { name: '语言', exact: true }).click();
  await page.getByRole('option', { name: 'English', exact: true }).click();
  const nav = page.locator('[data-admin-secondary-navigation]');
  for (const width of [1920, 1440, 1056]) {
    await page.setViewportSize({ width, height: 1050 });
    await expect.poll(async () => {
      const box = (await nav.boundingBox())!;
      const frame = (await page.locator('[data-ui="admin-header-layout"]').boundingBox())!;
      return Math.abs(box.x + box.width / 2 - frame.x - frame.width / 2);
    }).toBeLessThan(2);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`secondary-navigation-en-${width}.png`), fullPage: true, animations: 'disabled' });
  }
  await page.getByRole('button', { name: /Collapse sidebar/i }).click();
  await expect(page.getByRole('button', { name: /Expand sidebar/i })).toBeVisible();
  await page.getByRole('button', { name: /Open quick switcher/i }).click();
  await expect(page.getByRole('dialog', { name: /Quick switcher/i })).toBeVisible();
  await page.keyboard.press('Escape');
});
