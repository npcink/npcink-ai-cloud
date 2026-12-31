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
  await expect(page.getByRole('heading', { name: /当前环境运行配置|Current runtime configuration/ })).toBeVisible();
  await expect(page.getByText(/不会创建集合或切换当前搜索|does not create a collection/)).toBeVisible();
  await expect(page.getByRole('link', { name: /模型供应商.*SiliconFlow|SiliconFlow in Model suppliers/ })).toBeVisible();
  await expect(page.getByText(/SiliconFlow API Key|BAAI\/bge-m3|site_knowledge_zh_v1/i)).toHaveCount(0);
  await expect(page.locator('a[href="/admin/ai-resources"]').first()).toBeAttached();
  await page.screenshot({ animations: 'disabled', path: testInfo.outputPath('article-draft-1440.png') });
  await page.getByLabel('Zilliz Endpoint').fill(endpoint);
  await page.getByLabel('Zilliz Token').fill('mock-article');
  const save = page.getByRole('button', { name: /Save test connection|保存测试连接/i });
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
  const save = page.getByRole('button', { name: /Save test connection|保存测试连接/i });
  await save.click();
  await expect(save).toBeDisabled();
  await page.getByRole('button', {name: /^(Reload|重新读取)$/}).click();
  await expect(save).toBeEnabled();
  await expect(page.getByLabel('Zilliz Token')).toHaveValue('');
  expect(methods.slice(-2)).toEqual(['PUT', 'GET']);
  expect(methods.filter(method => method === 'PUT')).toHaveLength(1);
});

test('delivery requires attestation and a fresh read after conflicting writes', async ({ page }, testInfo) => {
  await installAdminMocks(page);
  const off = { enabled: false, configured: false, revision: 'a'.repeat(64), blocked: '', text_price: null, image_price: null };
  const delivery = { model: 'Qwen/Qwen3-VL-Embedding-8B', blocked: '', article: off, media: { ...off, text_price: null as number | null, image_price: null as number | null } };
  const writes: unknown[] = [];
  await page.route('**/api/admin/site-knowledge-vector-profile**', async route => {
    const req = route.request();
    if (req.method() === 'GET') return route.fulfill({ json: buildAdminApiEnvelope({ runtime: { ...baseVectorProfile.runtime, environment: 'production', provider_id: 'siliconflow', model_id: delivery.model }, delivery }) });
    writes.push(req.postDataJSON());
    if (writes.length > 1) return route.fulfill({ status: 409, json: {} });
    delivery.media = { ...off, enabled: true, configured: true, revision: 'b'.repeat(64), text_price: 2, image_price: 3 };
    return route.fulfill({ json: buildAdminApiEnvelope(delivery) });
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/admin/vector-settings');
  await expect(page.getByRole('heading', { name: /正式运行配置|Production runtime configuration/ })).toBeVisible();
  await expect(page.getByText(/Zilliz/)).toHaveCount(0);
  const button = (name: RegExp) => page.getByRole('button', { name });
  await button(/启用媒体投递|Enable Media delivery/).click();
  await page.getByLabel(/查询报价|Query rate/).fill('2');
  await page.getByLabel(/图片报价|Image rate/).fill('3');
  await page.getByLabel(/验证编号|Evidence ID/).fill('1234');
  await page.screenshot({ path: testInfo.outputPath('rates-1440.png'), fullPage: true });
  await button(/核对并启用|Review and enable/).click();
  expect(writes).toHaveLength(0);
  await button(/确认更改|Confirm change/).click();
  const pause = button(/暂停媒体投递|Pause Media delivery/);
  await expect(pause).toBeEnabled();
  expect(writes).toEqual([{ enabled: true, kind: 'media', confirmed: true, revision: off.revision, evidence: '1234', text_price: 2, image_price: 3 }]);
  await page.setViewportSize({ width: 1024, height: 900 });
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath('saved-1024.png'), fullPage: true });
  await pause.click();
  await button(/确认更改|Confirm change/).click();
  const reload = button(/^(Reload|重新读取)$/);
  await expect(reload).toBeVisible();
  await expect(pause).toBeDisabled();
  await reload.click();
  await expect(pause).toBeEnabled();
  expect(writes).toHaveLength(2);
});

test('development checks each mount separately and keeps foreign policies read-only', async ({ page }, testInfo) => {
  await installAdminMocks(page);
  const off = { enabled: false, configured: false, revision: 'd'.repeat(64), blocked: '', text_price: null, image_price: null };
  const delivery = { model: 'Qwen/Qwen3-VL-Embedding-8B', blocked: '', article: { ...off, blocked: 'environment' }, media: { ...off, blocked: 'media_mount' } };
  await page.route('**/api/admin/site-knowledge-vector-profile**', route => route.fulfill({
    json: buildAdminApiEnvelope({ runtime: { ...baseVectorProfile.runtime, backend: 'zilliz_cloud' }, article_draft: { endpoint: '', token_configured: false }, delivery })
  }));
  await page.setViewportSize({ width: 1024, height: 900 });
  await page.goto('/admin/vector-settings');
  await expect(page.getByText(/开发环境缺少 Milvus|Development Milvus/)).toBeVisible();
  const media = page.getByRole('button', { name: /启用媒体投递|Enable Media delivery/ });
  await expect(media).toBeDisabled();
  await expect(page.getByRole('button', { name: /启用文章投递|Enable Article delivery/ })).toHaveCount(0);
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await expect(page.getByRole('heading', { name: /文章搜索|Article search/ })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('media-mount.png'), fullPage: true, animations: 'disabled' });
  delivery.media.blocked = '';
  delivery.article.blocked = 'article_mount';
  await page.reload();
  await expect(media).toBeEnabled();
  const article = page.getByRole('button', { name: /启用文章投递|Enable Article delivery/ });
  await expect(article).toBeDisabled();
  await expect(page.getByText(/缺少 Milvus 文章|Development Milvus article/)).toBeVisible();
  delivery.article.blocked = '';
  await page.reload();
  await expect(article).toBeEnabled();
  delivery.article = { ...off, configured: true, enabled: true, blocked: 'article_mount' };
  await page.reload();
  await expect(page.getByRole('button', { name: /暂停文章投递|Pause Article delivery/ })).toBeEnabled();
  await page.screenshot({ path: testInfo.outputPath('article-pause.png'), fullPage: true, animations: 'disabled' });
});
