import { expect, test } from '@playwright/test';
import { buildAdminApiEnvelope, installAdminMocks } from './helpers/admin-operator-fixture';

const baseVectorProfile = {
  runtime: {
    environment: 'development', provider_id: 'ollama-m4-embedding',
    model_id: 'npcink-qwen3-vl-embedding:8b-q4_k_m-mmproj-q8',
    dimensions: 4096, backend: 'postgres_json', index_status: 'ready'
  },
};

test('article draft saves only an inactive Zilliz connection', async ({ page }, testInfo) => {
  await installAdminMocks(page);
  const writes: unknown[] = [];
  const endpoint = 'https://example.zillizcloud.com';
  const profile = { ...baseVectorProfile, article_draft: { endpoint: '', token_configured: false } };
  await page.route('**/api/admin/site-knowledge-vector-profile**', async route => {
    const request = route.request();
    if (request.method() !== 'GET') {
      writes.push([new URL(request.url()).pathname, request.postDataJSON()]);
      profile.article_draft = { endpoint, token_configured: true };
    }
    await route.fulfill({ json: buildAdminApiEnvelope(profile) });
  });
  await page.goto('/admin/vector-settings');
  await expect(page.getByLabel('Zilliz Endpoint')).toBeVisible();
  await expect(page.getByText(/SiliconFlow API Key|BAAI\/bge-m3|site_knowledge_zh_v1/i)).toHaveCount(0);
  await expect(page.locator('a[href="/admin/ai-resources"]').first()).toBeAttached();
  await page.screenshot({ animations: 'disabled', path: testInfo.outputPath('article-draft-1440.png') });
  await page.getByLabel('Zilliz Endpoint').fill(endpoint);
  await page.getByLabel('Zilliz Token').fill('mock-article');
  const save = page.getByRole('button', { name: /Save configuration|保存配置/i });
  await save.click();
  await expect(page.getByText(/尚未验证或启用|Not verified or enabled/)).toBeVisible();
  await expect(page.getByLabel('Zilliz Token')).toHaveCount(0);
  await page.setViewportSize({width: 1024, height: 900});
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ animations: 'disabled', path: testInfo.outputPath('article-draft-saved-1024.png') });
  await page.getByLabel('Zilliz Endpoint').fill('https://other.zillizcloud.com');
  await save.click();
  await expect(page.getByText(/请填写 Zilliz Token|Enter the Zilliz token/i)).toBeVisible();
  expect(writes).toEqual([['/api/admin/site-knowledge-vector-profile/vector-store',
    { mode: 'article_draft', endpoint, token: 'mock-article' }]]);
});

test('ambiguous save locks writes until a GET, with no automatic retry', async ({ page }) => {
  await installAdminMocks(page);
  const methods: string[] = [];
  await page.route('**/api/admin/site-knowledge-vector-profile**', async route => {
    const method = route.request().method();
    methods.push(method);
    await route.fulfill({ json: buildAdminApiEnvelope(method === 'GET' ? {
      ...baseVectorProfile, article_draft: {endpoint: '', token_configured: false}
    } : {}) });
  });
  await page.goto('/admin/vector-settings');
  await page.getByLabel('Zilliz Endpoint').fill('https://example.zillizcloud.com');
  await page.getByLabel('Zilliz Token').fill('fixture');
  const save = page.getByRole('button', { name: /Save configuration|保存配置/i });
  await save.click();
  await expect(save).toBeDisabled();
  await page.getByRole('button', {name: /^(Reload|重新读取)$/}).click();
  await expect(save).toBeEnabled();
  await expect(page.getByLabel('Zilliz Token')).toHaveValue('');
  expect(methods.slice(-2)).toEqual(['PUT', 'GET']);
  expect(methods.filter(method => method === 'PUT')).toHaveLength(1);
});
