import { expect, type Page } from '@playwright/test';
import type { SupplierConnection } from '../../src/features/admin/ai-resources/types';
import { test } from './helpers/critical-network-fixture';
import {
  buildAdminApiEnvelope,
  buildAdminApiErrorEnvelope,
  installAdminMocks,
} from './helpers/admin-operator-fixture';
import {
  observeAdminBrowserEvidence,
  writeAdminVisualReceipt,
} from './helpers/admin-visual-receipt';

const modelPresets = [
  { id: 'deepseek', kind: 'openai_compatible', base_url: 'https://deepseek.example.test/v1' },
  { id: 'qwen', kind: 'openai_compatible', base_url: 'https://dashscope.example.test/v1' },
  { id: 'siliconflow', kind: 'siliconflow', base_url: 'https://siliconflow.example.test/v1' },
  { id: 'ollama', kind: 'openai_compatible', base_url: 'http://localhost:11434/v1' },
];

const connections = [
  {
    connection_id: 'model_attention',
    provider_id: 'minimax',
    display_name: 'MiniMax',
    kind: 'minimax',
    enabled: true,
    configured: false,
    status: 'missing_secret',
    configuration_status: 'missing_secret',
    verification_status: 'failed',
    attention_required: true,
    attention_reasons: ['missing_secret', 'last_test_failed'],
    base_url: 'https://api.minimax.io/v1',
    capability_ids: ['text_generation'],
    runtime_profile_ids: ['cloud.text-runtime'],
    model_ids: ['MiniMax-M2.1'],
    last_tested_at: '2026-07-10T08:00:00Z',
    managed_by: 'cloud_provider_connections',
    metadata: {},
  },
  {
    connection_id: 'model_ready',
    provider_id: 'openai',
    display_name: 'MQZJ',
    kind: 'openai_compatible',
    enabled: true,
    configured: true,
    status: 'ready',
    configuration_status: 'ready',
    verification_status: 'passed',
    attention_required: false,
    attention_reasons: [],
    base_url: 'https://new-api.example.test/v1',
    capability_ids: ['text_generation', 'image_generation'],
    runtime_profile_ids: ['cloud.text-runtime'],
    model_ids: ['gpt-5.5', 'gpt-5.4-mini'],
    config: { image_response_format: 'b64_json' },
    last_tested_at: '2026-07-12T00:25:00Z',
    managed_by: 'cloud_provider_connections',
    metadata: { website_url: 'https://supplier.example.test', docs_url: 'https://docs.example.test', status_url: 'https://status.example.test' },
  },
  {
    connection_id: 'model_disabled',
    provider_id: 'tei',
    display_name: 'TEI',
    kind: 'tei',
    enabled: false,
    configured: true,
    status: 'disabled',
    base_url: 'https://tei.example.test',
    capability_ids: ['text_generation'],
    runtime_profile_ids: ['cloud.text-runtime'],
    model_ids: ['bge-m3'],
    managed_by: 'cloud_provider_connections',
    metadata: {},
  },
  {
    connection_id: 'search_ready',
    provider_id: 'deepseek_search',
    display_name: 'DeepSeek Search',
    kind: 'web_search_provider',
    enabled: true,
    configured: true,
    status: 'ready',
    base_url: 'https://api.deepseek.com',
    capability_ids: ['web_search'],
    runtime_profile_ids: ['web-search.managed'],
    last_tested_at: '2026-07-12T01:00:00Z',
    managed_by: 'cloud_provider_connections',
    metadata: {},
  },
  {
    connection_id: 'vector_attention',
    provider_id: 'qdrant',
    display_name: 'Qdrant',
    kind: 'vector_store_provider',
    enabled: true,
    configured: false,
    status: 'missing_secret',
    base_url: 'https://qdrant.example.test',
    capability_ids: ['vector_store'],
    runtime_profile_ids: ['vector.ai'],
    managed_by: 'cloud_provider_connections',
    metadata: {},
  },
  {
    connection_id: 'embedding_ready',
    provider_id: 'siliconflow',
    display_name: 'SiliconFlow Embedding',
    kind: 'embedding_provider',
    enabled: true,
    configured: true,
    status: 'ready',
    base_url: 'https://api.siliconflow.cn/v1',
    capability_ids: ['embedding'],
    runtime_profile_ids: ['embed.default'],
    managed_by: 'cloud_provider_connections',
    metadata: {},
  },
];

const providerModelHealth24hRows = [
  {
    provider_id: 'openai',
    model_id: 'gpt-5.5',
    status: 'healthy',
    call_count: 412,
    success_count: 410,
    error_count: 2,
    success_rate: 0.995,
    avg_latency_ms: 1804,
    p95_latency_ms: 4120,
    tokens_in: 12000,
    tokens_out: 34000,
    cost: 0.8621,
    retry_count: 1,
    fallback_count: 2,
    last_error_code: '',
    last_observed_at: '2026-09-18T06:00:00Z',
  },
  {
    provider_id: 'minimax',
    model_id: 'MiniMax-M2.1',
    status: 'degraded',
    call_count: 31,
    success_count: 28,
    error_count: 3,
    success_rate: 0.903,
    avg_latency_ms: 6200,
    p95_latency_ms: 11400,
    tokens_in: 900,
    tokens_out: 2100,
    cost: 0.1201,
    retry_count: 0,
    fallback_count: 5,
    last_error_code: 'provider.timeout',
    last_observed_at: '2026-09-18T05:40:00Z',
  },
];

const providerModelHealthFixture = {
  source: 'provider_call_records',
  content_exposed: false,
  recent_call_limit: 200,
  default_window_id: 'last_24h',
  windows: [
    {
      window_id: 'last_24h',
      label: 'Last 24h',
      hours: 24,
      rows: providerModelHealth24hRows,
    },
    {
      window_id: 'last_7d',
      label: 'Last 7d',
      hours: 168,
      rows: [
        ...providerModelHealth24hRows,
        {
          provider_id: 'openai',
          model_id: 'gpt-5.4-mini',
          status: 'error',
          call_count: 12,
          success_count: 3,
          error_count: 9,
          success_rate: 0.25,
          avg_latency_ms: null,
          p95_latency_ms: 21000,
          tokens_in: 0,
          tokens_out: 400,
          cost: 0.004,
          retry_count: 3,
          fallback_count: 9,
          last_error_code: 'provider.upstream_unavailable',
          last_observed_at: '2026-09-17T21:10:00Z',
        },
      ],
    },
  ],
};

async function installProviderDirectoryHarness(
  page: Page,
  options: { deleteConflict?: boolean; auditUnavailable?: boolean; connections?: SupplierConnection[] } = {}
) {
  await installAdminMocks(page);
  const fixtureConnections = options.connections || connections;
  let requestCount = 0;
  let deletePreflightCount = 0;
  let deletePayload: unknown = null;
  await page.route('**/api/admin/ai-resources', async (route) => {
    if (route.request().method() !== 'GET') {
      await route.fallback();
      return;
    }
    requestCount += 1;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(
        buildAdminApiEnvelope({
          surface: 'admin_ai_resources',
          connections: fixtureConnections,
          model_presets: modelPresets,
          provider_model_health: providerModelHealthFixture,
          capabilities: [],
          capability_matrix: [],
          runtime_resolution: [],
          feature_model_usage: [],
          runtime_profiles: [],
          boundary: {
            direct_wordpress_write: false,
            final_writes: 'excluded',
            secret_exposure: 'masked',
            not_a_control_plane: true,
          },
        })
      ),
    });
  });
  await page.route('**/api/admin/provider-connections/*/test', async (route) => {
    const connectionId = decodeURIComponent(new URL(route.request().url()).pathname.split('/').at(-2) || '');
    const connection = fixtureConnections.find((item) => item.connection_id === connectionId);
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(
        buildAdminApiEnvelope({
          connection_id: connectionId,
          provider_id: connection?.provider_id || 'unknown',
          kind: connection?.kind || 'unknown',
          status: 'ready',
          stage: 'config_preflight',
          ok: true,
          error_code: '',
          message: 'provider runtime configuration is present',
          tested_at: '2026-07-12T02:00:00Z',
          receipt: {
            event_kind: 'provider_connection.test',
            scope_kind: 'provider_connection',
            scope_id: connectionId,
            outcome: 'succeeded',
          },
        })
      ),
    });
  });
  await page.route('**/api/admin/provider-connections', async (route) => {
    if (route.request().method() !== 'POST') {
      await route.fallback();
      return;
    }
    const payload = route.request().postDataJSON() as { connection_id?: string; provider_id?: string };
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(
        buildAdminApiEnvelope({
          connection_id: payload.connection_id,
          provider_id: payload.provider_id || 'openai',
          receipt: {
            event_kind: 'provider_connection.save',
            scope_kind: 'provider_connection',
            scope_id: payload.connection_id,
            outcome: 'succeeded',
          },
        })
      ),
    });
  });
  await page.route('**/api/admin/provider-connections/**', async (route) => {
    const request = route.request();
    const pathname = new URL(request.url()).pathname;
    const pathParts = pathname.split('/');
    if (request.method() === 'GET' && pathname.endsWith('/delete-preflight')) {
      const connectionId = decodeURIComponent(pathParts.at(-2) || '');
      const connection = connections.find((item) => item.connection_id === connectionId);
      deletePreflightCount += 1;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(buildAdminApiEnvelope({
          surface: 'admin_provider_connection_delete_preflight',
          connection: {
            connection_id: connectionId,
            provider_id: connection?.provider_id || 'unknown',
            display_name: connection?.display_name || connectionId,
            enabled: connection?.enabled ?? false,
            configuration_status: connection?.configuration_status || connection?.status || 'unknown',
          },
          expected_updated_at: '2026-07-12T00:25:00Z',
          impact: {
            risk_level: 'high',
            runtime_profile_ids: connection?.runtime_profile_ids || [],
            uncovered_runtime_profile_ids: connection?.runtime_profile_ids || [],
            capability_ids: connection?.capability_ids || [],
            model_count: connection?.model_ids?.length || 0,
            alternative_connections: [],
          },
          requires_confirmation: true,
          boundary: {
            direct_wordpress_write: false,
            final_writes: 'excluded',
          },
        })),
      });
      return;
    }
    if (request.method() === 'DELETE') {
      const connectionId = decodeURIComponent(pathParts.at(-1) || '');
      deletePayload = request.postDataJSON();
      if (options.deleteConflict) {
        await route.fulfill({
          status: 409,
          contentType: 'application/json',
          body: JSON.stringify(buildAdminApiErrorEnvelope(
            'provider connection changed after delete preflight',
            'provider_connection.delete_conflict'
          )),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(buildAdminApiEnvelope({
          connection_id: connectionId,
          receipt: {
            event_kind: 'provider_connection.delete',
            scope_kind: 'provider_connection',
            scope_id: connectionId,
            outcome: 'succeeded',
            effective_summary: `Provider connection ${connectionId} was deleted.`,
            audit_state: options.auditUnavailable ? 'unavailable' : 'persisted',
          },
        })),
      });
      return;
    }
    await route.fallback();
  });
  return {
    getRequestCount: () => requestCount,
    getDeletePreflightCount: () => deletePreflightCount,
    getDeletePayload: () => deletePayload,
  };
}

test('model supplier table keeps PC operations and filters in one workspace', async ({ page }, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1440, height: 1050 });
  const harness = await installProviderDirectoryHarness(page);
  await page.goto('/admin/ai-resources');

  await expect(page.locator('[data-ui="backoffice-page-header"]')).toBeVisible();
  await expect(page.locator('[data-ui="model-supplier-directory"] [data-connection-id]')).toHaveCount(3);
  await expect(page.locator('[data-connection-id="embedding_ready"]')).toHaveCount(0);
  await expect(page.locator('[data-ui="model-supplier-table"]')).toBeVisible();
  await expect(page.locator('[data-ui="supplier-inspector"]')).toHaveCount(0);
  await expect(page.locator('aside.admin-sidebar')).toHaveCSS('width', '208px');
  await expect(page.locator('[data-ui="model-supplier-directory"]')).toHaveScreenshot('admin-provider-table-pc.png', {
    animations: 'disabled',
    caret: 'hide',
    scale: 'css',
    maxDiffPixelRatio: 0.015,
  });
  // Dev-mode React StrictMode double-mounts the directory query, so the
  // initial load may legitimately fetch twice on a dev server; production
  // serves one request per mount. The invariant under test is that the
  // workspace performs its initial load and never enters a request loop.
  expect(harness.getRequestCount()).toBeGreaterThanOrEqual(1);
  expect(harness.getRequestCount()).toBeLessThan(3);
  await testInfo.attach('p4-e03-admin-provider-runtime', {
    body: await page.screenshot({ fullPage: true }),
    contentType: 'image/png',
  });

  const readyRow = page.locator('[data-connection-id="model_ready"]');
  await expect(readyRow.locator('[data-ui="supplier-name"]')).toHaveText('MQZJ');
  await expect(readyRow.getByRole('button', { name: 'MQZJ', exact: true })).toHaveCount(0);
  await readyRow.getByRole('button', { name: /^Configure$|^配置$/i }).click();
  await expect(page).toHaveURL(/focus=model_ready/);
  await page.keyboard.press('Escape');
  await page.reload();
  await expect(page.locator('[data-connection-id="model_ready"]')).toHaveAttribute('data-selected', 'true');

  await expect(page.getByLabel(/^Status$|^状态$/i)).toHaveValue('all');
  await page.getByLabel(/^Status$|^状态$/i).selectOption('ready');
  await expect(page).toHaveURL(/status=ready/);
  await expect(page.locator('[data-ui="model-supplier-directory"] [data-connection-id]')).toHaveCount(1);
  await expect(page.locator('[data-connection-id="model_ready"]')).toBeVisible();
  expect(await page.locator('[data-ui="model-supplier-directory"]').evaluate((element) => element.getBoundingClientRect().top)).toBeLessThan(420);

  await page.getByLabel(/^Status$|^状态$/i).selectOption('attention');
  await expect(page).toHaveURL(/status=attention/);
  await expect(page.locator('[data-connection-id="model_attention"]')).toBeVisible();

  await page.getByLabel(/^Status$|^状态$/i).selectOption('missing_secret');
  await page.getByPlaceholder(/Name, provider, model, capability|名称、provider、模型、能力/i).fill('no-such-provider');
  await expect(page.locator('[data-ui="admin-empty-state"]')).toBeVisible();
  await page.getByRole('button', { name: /Clear filters|清除筛选/i }).click();
  await expect(page.locator('[data-ui="model-supplier-directory"] [data-connection-id]')).toHaveCount(3);
});

test('model supplier workspace does not expose capability-service controls', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await installProviderDirectoryHarness(page);
  await page.goto('/admin/ai-resources');

  await expect(page.getByRole('button', { name: /Add model supplier|添加模型供应商/i })).toBeVisible();
  await expect(page.getByRole('button', { name: /Add capability supplier|添加能力供应商/i })).toHaveCount(0);
  await expect(page.getByRole('tab', { name: /Capability suppliers|能力供应商/i })).toHaveCount(0);
  await expect(page.locator('[data-ui="capability-supplier-directory"]')).toHaveCount(0);
  await expect(page.locator('[data-connection-id="search_ready"]')).toHaveCount(0);
});

test('replacing only the credential tests without publishing models', async ({ page }) => {
  await installProviderDirectoryHarness(page);
  await page.goto('/admin/ai-resources');
  const dialog = await openReadySupplier(page);
  await dialog.getByRole('button', { name: /Replace credential|替换凭据|更换 Key/ }).click();
  await dialog.getByLabel(/API Key|Credential|凭据/).fill('fixture-replacement');
  await page.route('**/api/admin/provider-connections/model_ready', async route => {
    expect(route.request().method()).toBe('PATCH');
    expect(route.request().postDataJSON().credential).toBe('fixture-replacement');
    await route.fulfill({ json: buildAdminApiEnvelope({ connection_id: 'model_ready' }) });
  });
  const probe = page.waitForRequest('**/api/admin/provider-connections/model_ready/test');
  await dialog.getByRole('button', { name: /Save supplier|保存供应商/i }).click();
  expect((await probe).postData()).toBeNull();
  await expect(dialog).toHaveCount(0);
});

test('supplier row keeps test feedback nearby and deletion under more actions', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1440, height: 1050 });
  const harness = await installProviderDirectoryHarness(page);
  await page.goto('/admin/ai-resources?focus=model_ready');

  const supplierRow = page.locator('[data-connection-id="model_ready"]');
  await supplierRow.getByRole('button', { name: /More actions|更多操作/i }).click();
  const probe = page.waitForRequest('**/api/admin/provider-connections/model_ready/test');
  await page.getByRole('menuitem', { name: /^Test$|^测试$/i }).click();
  expect((await probe).postData()).toBeNull();
  const feedbackRow = page.locator('[data-feedback-for="model_ready"]');
  await expect(feedbackRow.getByRole('status').filter({ hasText: /Test passed|连接测试通过/i })).toBeVisible();

  const rowHeightBefore = await supplierRow.evaluate((element) => element.getBoundingClientRect().height);
  const moreButton = supplierRow.getByRole('button', { name: /More actions|更多操作/i });
  await moreButton.click();
  const actionMenu = page.getByRole('menu');
  await expect(actionMenu).toBeVisible();
  expect(Math.abs((await supplierRow.boundingBox())!.height - rowHeightBefore)).toBeLessThan(1);
  const [triggerBox, menuBox] = await Promise.all([moreButton.boundingBox(), actionMenu.boundingBox()]);
  expect(triggerBox).not.toBeNull();
  expect(menuBox).not.toBeNull();
  expect(menuBox!.x).toBeGreaterThanOrEqual(8);
  expect(menuBox!.y).toBeGreaterThanOrEqual(8);
  expect(menuBox!.x + menuBox!.width).toBeLessThanOrEqual(1432);
  expect(menuBox!.y + menuBox!.height).toBeLessThanOrEqual(1042);
  expect(Math.abs((menuBox!.x + menuBox!.width) - (triggerBox!.x + triggerBox!.width))).toBeLessThanOrEqual(12);
  await page.keyboard.press('Escape');
  await expect(page.getByRole('menu')).toHaveCount(0);
  await expect(moreButton).toBeFocused();

  await moreButton.click();
  await expect(page.getByRole('menuitem')).toHaveCount(5);
  await page.getByRole('menuitem', { name: /Delete connection|删除连接/i }).click();
  await expect(feedbackRow.getByRole('alert')).toContainText(/2 models|2 个模型/i);
  await expect(feedbackRow.getByRole('alert')).toContainText(/cloud\.text-runtime/);
  expect(harness.getDeletePreflightCount()).toBe(1);
  await expect(feedbackRow.getByRole('button', { name: /Confirm delete|确认删除/i })).toBeVisible();
  await feedbackRow.getByRole('button', { name: /Confirm delete|确认删除/i }).click();
  await expect.poll(() => harness.getDeletePayload()).toEqual({
    expected_updated_at: '2026-07-12T00:25:00Z',
  });
});

test('stale provider deletion refreshes the row and clears confirmation', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const harness = await installProviderDirectoryHarness(page, { deleteConflict: true });
  await page.goto('/admin/ai-resources?focus=model_ready');

  const supplierRow = page.locator('[data-connection-id="model_ready"]');
  await supplierRow.getByRole('button', { name: /More actions|更多操作/i }).click();
  await page.getByRole('menuitem', { name: /Delete connection|删除连接/i }).click();
  const feedbackRow = page.locator('[data-feedback-for="model_ready"]');
  await feedbackRow.getByRole('button', { name: /Confirm delete|确认删除/i }).click();

  const deleteError = feedbackRow.locator('[data-ui="provider-delete-error"]');
  await expect(deleteError).toHaveRole('alert');
  await expect(deleteError).toContainText(/changed after the deletion check|删除检查后.*发生变化/i);
  await expect(page.locator('[data-ui="toast-container-admin"]')).not.toContainText(/changed after the deletion check|删除检查后.*发生变化/i);
  await expect(feedbackRow.getByRole('button', { name: /Confirm delete|确认删除/i })).toHaveCount(0);
  await expect(supplierRow).toBeVisible();
  expect(harness.getRequestCount()).toBeGreaterThan(1);
});

test('successful provider mutation does not claim unavailable audit evidence', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1440, height: 1050 });
  await installProviderDirectoryHarness(page, { auditUnavailable: true });
  await page.goto('/admin/ai-resources?focus=model_ready');

  const supplierRow = page.locator('[data-connection-id="model_ready"]');
  await supplierRow.getByRole('button', { name: /More actions|更多操作/i }).click();
  await page.getByRole('menuitem', { name: /Delete connection|删除连接/i }).click();
  await page.locator('[data-feedback-for="model_ready"]')
    .getByRole('button', { name: /Confirm delete|确认删除/i })
    .click();

  await page.getByRole('button', { name: /Latest operation|最近操作/i }).click();
  const receipt = page.locator('[data-audit-state="unavailable"]');
  await expect(receipt).toBeVisible();
  await expect(receipt.getByRole('alert')).toContainText(
    /operation record is unavailable|变更记录暂不可用/i
  );
  await expect(receipt.getByRole('link', { name: /View change record|查看变更记录/i })).toHaveCount(0);
  await receipt.locator('summary').click();
  await expect(receipt.getByRole('button', { name: /Copy details|复制详情/i })).toBeVisible();
});

test('unsaved provider draft reopens before deletion preflight', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const harness = await installProviderDirectoryHarness(page);
  await page.goto('/admin/ai-resources?focus=model_ready');

  const supplierRow = page.locator('[data-connection-id="model_ready"]');
  await supplierRow.getByRole('button', { name: /^Configure$|^配置$/i }).click();
  const dialog = page.getByRole('dialog');
  const displayName = dialog.getByLabel(/Display name|显示名称/i);
  await displayName.fill('MQZJ unsaved');
  await dialog.getByRole('button', { name: /^Close$|^关闭$/i }).click();
  await expect(dialog).toHaveCount(0);

  await supplierRow.getByRole('button', { name: /More actions|更多操作/i }).click();
  await page.getByRole('menuitem', { name: /Delete connection|删除连接/i }).click();

  await expect(dialog).toBeVisible();
  await expect(displayName).toHaveValue('MQZJ unsaved');
  await expect(page.getByText(/Save or discard the unsaved provider draft|保存或放弃.*未保存/i).first()).toBeVisible();
  expect(harness.getDeletePreflightCount()).toBe(0);
});

test('detected provider image host stays contextual and requires evidence-bound approval', async ({ page }, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1440, height: 1050 });
  await installProviderDirectoryHarness(page);
  let approved = false;
  let approvalPayload: unknown = null;
  await page.route('**/api/admin/ai-resources', async (route) => {
    if (route.request().method() !== 'GET') {
      await route.fallback();
      return;
    }
    const repairConnections = connections.map((connection) => (
      connection.connection_id === 'model_ready'
        ? {
          ...connection,
          config: approved
            ? { image_response_format: 'url', image_output_hosts: ['images.provider.example'] }
            : connection.config,
          image_delivery_repair: approved ? { status: 'approved' } : {
            status: 'pending',
            reason_code: 'host_not_allowlisted',
            detected_host: 'images.provider.example',
            run_id: 'run_image_host_review',
            observed_at: '2026-08-11T00:00:00Z',
          },
        }
        : connection
    ));
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(buildAdminApiEnvelope({ connections: repairConnections })),
    });
  });
  await page.route('**/api/admin/provider-connections/model_ready/approve-image-host', async (route) => {
    approvalPayload = route.request().postDataJSON();
    approved = true;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(buildAdminApiEnvelope({
        approved_image_output_host: 'images.provider.example',
        receipt: {
          event_kind: 'provider_connection.image_host_approve',
          scope_kind: 'provider_connection',
          scope_id: 'model_ready',
          outcome: 'succeeded',
        },
      })),
    });
  });
  await page.goto('/admin/ai-resources?focus=model_ready');

  const repair = page.locator('[data-ui="provider-image-host-repair"]');
  await expect(repair).toContainText('images.provider.example');
  const approvalButton = repair.getByRole('button', { name: /Approve this exact host|批准此精确域名/i });
  await expect(approvalButton).toBeVisible();
  await approvalButton.click();

  await expect(repair).toHaveCount(0);
  expect(approvalPayload).toEqual({ evidence_run_id: 'run_image_host_review' });
  await expect(page.getByText(/Exact image host approved|精确图片域名已批准/i)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  await testInfo.attach('provider-image-host-approval', {
    body: await page.screenshot({ fullPage: true }),
    contentType: 'image/png',
  });
});

for (const locale of ['en', 'zh-CN']) {
  test(`supplier image delivery settings do not run verification in ${locale}`, async ({ page }, testInfo) => {
    const browserEvidence = observeAdminBrowserEvidence(page);
    await page.addInitScript(value => localStorage.setItem('locale', value), locale);
    await page.setViewportSize({ width: 1440, height: 1050 });
    await installProviderDirectoryHarness(page);
    let calls = 0;
    await page.route('**/api/admin/provider-connections/model_ready/image-delivery-probes', async route => {
      calls += 1;
      await route.abort();
    });
    await page.route('**/api/admin/provider-connections/model_ready', async route => {
      await route.fulfill({ status: 503, json: buildAdminApiErrorEnvelope('image settings save failed', 'provider_connection.update_failed') });
    });
    await page.goto('/admin/ai-resources');
    await page.getByLabel(/^Status$|^状态$/i).selectOption('ready');
    await expect(page).toHaveURL(/status=ready/);
    await expect(page.locator('[data-ui="model-supplier-directory"] [data-connection-id]')).toHaveCount(1);
    const configure = page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /^Configure$|^配置$/i });
    await configure.click();
    const dialog = page.getByRole('dialog');
    const delivery = dialog.locator('[data-configuration-row="image-delivery"]');
    await expect(dialog.getByRole('button', { name: /Generate test image|生成测试图/i })).toHaveCount(0);
    await expect(delivery).toContainText(/Base64 image|Base64 图片/i);
    await expect(dialog.locator('[data-configuration-row="image-response-format"]')).not.toBeVisible();
    await dialog.getByRole('button', { name: /Image delivery · Advanced settings|图片交付 · 高级设置/i }).click();
    const format = dialog.getByLabel(/Provider image response|服务商图片返回方式/i);
    await format.selectOption('url');
    await expect(dialog.locator('[data-configuration-row="image-output-hosts"]')).toBeVisible();
    await dialog.getByRole('button', { name: /Back to connection settings|返回连接设置/i }).click();
    await expect(delivery).toContainText(/Image URL|图片 URL/i);
    await expect(delivery).toContainText(/Missing image download hosts|缺少图片下载域名/i);
    await dialog.getByRole('button', { name: /Image delivery · Advanced settings|图片交付 · 高级设置/i }).click();
    const reopenedFormat = dialog.getByLabel(/Provider image response|服务商图片返回方式/i);
    await reopenedFormat.selectOption('b64_json');
    await dialog.getByRole('button', { name: /Back to connection settings|返回连接设置/i }).click();
    await expect(delivery).toContainText(/Base64 image|Base64 图片/i);
    expect(calls).toBe(0);
    for (const notification of await page.getByRole('button', { name: 'Close notification', exact: true }).all()) await notification.click();
    await dialog.getByRole('button', { name: /Image delivery · Advanced settings|图片交付 · 高级设置/i }).click();
    await dialog.getByLabel(/Provider image response|服务商图片返回方式/i).selectOption('url');
    for (const width of [1440, 1056, 900]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
      await page.screenshot({ path: testInfo.outputPath(`image-advanced-${locale}-${width}.png`) });
    }
    await dialog.getByRole('button', { name: /Back to connection settings|返回连接设置/i }).click();
    await expect(dialog.getByRole('button', { name: /Image delivery · Advanced settings|图片交付 · 高级设置/i })).toBeFocused();
    await page.screenshot({ path: testInfo.outputPath(`image-connection-${locale}-900.png`) });
    await dialog.getByRole('button', { name: /Save supplier|保存供应商/i }).click();
    await expect(dialog.getByRole('alert')).toContainText(/Failed to save provider connection|保存 provider 连接失败/);
    await expect(delivery).toContainText(/Image URL|图片 URL/i);
    expect(calls).toBe(0);
    await writeAdminVisualReceipt({
      page, testInfo, route: '/admin/ai-resources', pageModel: 'queue', dataMode: 'mocked',
      testedStates: ['ready', 'selected', 'filtered', 'dialog', 'unsaved', 'advanced', 'operation_error', locale],
      humanAcceptance: 'pending', browserEvidence,
      expectedConsoleErrors: [/image settings save failed/, /Failed to load resource.*503/],
      pageTitle: page.locator('main h1'), workingSurface: delivery,
      routeRuleResults: [
        { id: 'single-primary-action', status: 'pass', evidence: 'Save supplier is primary; no generation action remains' },
        { id: 'textual-status', status: 'pass', evidence: 'Image response format and missing URL hosts are visible' },
        { id: 'action-object-proximity', status: 'pass', evidence: 'Advanced settings are beside the image response format' },
        { id: 'distinct-interaction-states', status: 'pass', evidence: 'URL and Base64 expose different host configuration states' },
        { id: 'dialog-focus-recovery', status: 'pass', evidence: 'Returning from advanced settings restores focus to its trigger' },
        { id: 'context-stability', status: 'pass', evidence: 'Changing panels preserves the image settings draft' },
      ],
      interactionResults: [
        { id: 'no-supplier-probe', status: 'pass', evidence: 'No old probe requests; verification is in Runtime Profiles' },
      ],
    });
    await page.setViewportSize({ width: 1056, height: 800 });
    expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
    await testInfo.attach(`image-delivery-narrow-${locale}`, { body: await page.screenshot({ path: testInfo.outputPath(`capabilities-${locale}-${page.viewportSize()?.width}.png`) }), contentType: 'image/png' });
  });
}

test('failed supplier test keeps its canonical error and audit receipt', async ({ page }) => {
  await installProviderDirectoryHarness(page);
  await page.route('**/api/admin/provider-connections/model_attention/test', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(
        buildAdminApiErrorEnvelope(
          'provider credential is missing',
          'provider_connection.missing_secret',
          {
            connection_id: 'model_attention',
            provider_id: 'minimax',
            kind: 'minimax',
            status: 'missing_secret',
            stage: 'config_preflight',
            ok: false,
            error_code: 'provider_connection.missing_secret',
            message: 'provider credential is missing',
            tested_at: '2026-07-12T02:00:00Z',
            receipt: {
              event_kind: 'provider_connection.test',
              scope_kind: 'provider_connection',
              scope_id: 'model_attention',
              outcome: 'error',
            },
          }
        )
      ),
    });
  });
  await page.goto('/admin/ai-resources?focus=model_attention');

  const supplierRow = page.locator('[data-connection-id="model_attention"]');
  await supplierRow.getByRole('button', { name: /More actions|更多操作/i }).click();
  await page.getByRole('menuitem', { name: /^Test$|^测试$/i }).click();
  await expect(page.locator('[data-feedback-for="model_attention"]').getByRole('alert')).toContainText(/provider credential is missing|供应商凭据缺失/i);
  await expect(page.getByText(/provider credential is missing|供应商凭据缺失/i).first()).toBeVisible();
  await page.getByRole('button', { name: /Latest operation|最近操作/i }).click();
  const receipt = page.locator('[data-ui="admin-mutation-receipt"]');
  await expect(receipt.getByRole('alert')).toContainText(/connection test failed|连接测试失败/i);
  await expect(receipt).toHaveAttribute('data-outcome', 'error');
  await expect(receipt.getByText('provider_connection.test', { exact: true })).toBeHidden();
});

test('provider configuration dialog supports PC keyboard entry, focus loop, and Escape recovery', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1440, height: 1050 });
  await installProviderDirectoryHarness(page);
  await page.goto('/admin/ai-resources');

  const addButton = page.getByRole('button', { name: /Add model supplier|添加模型供应商/i });
  await addButton.click();
  const dialog = page.getByRole('dialog', { name: /Add model supplier|添加模型供应商|Add provider|添加供应商/i });
  await expect(dialog).toBeVisible();

  const closeButton = dialog.getByRole('button', { name: /^Close$|^关闭$/i });
  await expect(closeButton).toBeFocused();
  await page.keyboard.press('Shift+Tab');
  await expect(dialog.locator('[data-ui="admin-help-tip-trigger"]')).toBeFocused();
  await expect(page.getByRole('tooltip')).toBeVisible();
  await page.keyboard.press('Shift+Tab');
  await expect(dialog.getByRole('button', { name: /Save supplier|保存供应商/i })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(dialog.locator('[data-ui="admin-help-tip-trigger"]')).toBeFocused();

  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(addButton).toBeFocused();

});

test('retired connections retain the disable action without legacy runtime editing', async ({ page }) => {
  await installProviderDirectoryHarness(page, { connections: [{
    ...connections[1], kind: 'litellm', status: 'unsupported', metadata: { provider_preset: 'custom' },
  }] });
  await page.goto('/admin/ai-resources');
  await page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /^Configure$|^配置$/i }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText(/Disable this connection|关闭运行开关/);
  await expect(dialog.locator('[data-ui="advanced-runtime-settings-trigger"]')).toHaveCount(0);
  const enabled = dialog.locator('[data-configuration-row="runtime-enabled"]').getByRole('checkbox');
  await enabled.uncheck();
  await expect(enabled).not.toBeChecked();
});

test('editing a provider separates dense connection settings from model management', async ({ page }, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1440, height: 1050 });
  await installProviderDirectoryHarness(page);
  await page.goto('/admin/ai-resources?focus=model_ready');

  const supplierRow = page.locator('[data-connection-id="model_ready"]');
  await supplierRow.getByRole('button', { name: /^Configure$|^配置$/i }).click();

  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('.admin-workbench-dialog')).toHaveCSS('max-width', '1152px');
  const configurationTable = dialog.getByRole('table', { name: /MQZJ configuration|MQZJ 配置/i });
  await expect(configurationTable).toBeVisible();
  await expect(configurationTable.locator('tbody tr')).toHaveCount(7);
  await expect(dialog.locator('[data-configuration-row="image-response-format"]')).not.toBeVisible();
  await dialog.getByRole('button', { name: /Image delivery · Advanced settings|图片交付 · 高级设置/i }).click();
  await expect(dialog.locator('[data-configuration-row="image-response-format"]')).toBeVisible();
  await expect(dialog.locator('[data-configuration-row="image-output-hosts"]')).toHaveCount(0);
  await dialog.getByLabel(/Provider image response|服务商图片返回方式/i).selectOption('url');
  await expect(dialog.locator('[data-configuration-row="image-output-hosts"]')).toBeVisible();
  await dialog.getByLabel(/Provider image response|服务商图片返回方式/i).selectOption('b64_json');
    await dialog.getByRole('button', { name: /Back to connection settings|返回连接设置/i }).click();
  await expect(dialog.getByLabel(/Provider type|服务商类型/i)).toHaveCount(0);
  await expect(dialog.locator('details[data-ui="provider-connection-settings"]')).toHaveCount(0);
  await expect(dialog.locator('details[data-ui="image-delivery-settings"]')).toHaveCount(0);
  await expect(dialog.getByRole('heading', { name: /Model visibility|模型可见性/i })).toHaveCount(0);
  await dialog.getByRole('tab', { name: /Model management|模型管理/i }).click();
  await expect(configurationTable).toHaveCount(0);
  await expect(dialog.getByRole('heading', { name: /Model management|模型管理/i })).toBeVisible();
  await expect(dialog.locator('[data-ui="model-visibility-toolbar"]')).toBeVisible();
  await expect(dialog.locator('[data-ui="model-sync-primary"]')).toBeVisible();
  await expect(dialog.getByRole('option', { name: /All visibility|全部可见性/i })).toHaveCount(1);
  await expect(dialog.getByRole('option', { name: /All capabilities|全部能力/i })).toHaveCount(1);
  await expect(dialog.locator('[data-ui="model-metadata-gap-filter"]')).toBeHidden();
  await expect(dialog.locator('[data-ui="manual-model-add"]')).toBeHidden();
  await expect(dialog.locator('[data-ui="model-visibility-pagination"]')).toHaveCount(0);
  await expect(dialog.getByText(/Include historical\/deprecated|含历史\/废弃/i)).toBeHidden();
  await expect(dialog.getByRole('button', { name: /More filters|更多筛选/i })).toHaveCount(0);
  const maintenanceDisclosure = dialog.locator('[data-ui="model-maintenance-table"]');
  await expect(maintenanceDisclosure).toBeVisible();
  await expect(dialog.locator('.admin-workbench-dialog')).toHaveScreenshot('admin-provider-workbench-pc.png', {
    animations: 'disabled',
    caret: 'hide',
    scale: 'css',
    maxDiffPixelRatio: 0.015,
  });

  await dialog.getByRole('tab', { name: /Reference information|参考资料/i }).click();
  await expect(dialog.locator('[data-ui="model-reference-panel"]')).toBeVisible();
  await expect(dialog.getByRole('switch')).toHaveCount(0);
  await expect(dialog.locator('[data-ui="model-clear-all-request"]')).toHaveCount(0);

  await dialog.getByRole('tab', { name: /Connection settings|连接设置/i }).click();
  const replaceCredentialButton = dialog.getByRole('button', { name: /Replace credential|替换凭据/i });
  await expect(replaceCredentialButton).toBeVisible();
  await expect(dialog.getByLabel(/API Key|Credential|凭据/i)).toHaveCount(0);
  await replaceCredentialButton.click();
  await expect(dialog.getByLabel(/API Key|Credential|凭据/i)).toBeVisible();

  await testInfo.attach('provider-workbench-dialog', {
    body: await page.screenshot({ fullPage: true }),
    contentType: 'image/png',
  });
});

test('switching directory presets clears the key and keeps the address locked', async ({ page }, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1056, height: 800 });
  await installProviderDirectoryHarness(page);
  const writes: string[] = [];
  page.on('request', request => {
    if (request.url().includes('/api/admin/provider-connections') && ['POST', 'PATCH', 'DELETE'].includes(request.method())) writes.push(request.url());
  });
  await page.goto('/admin/ai-resources');

  await page.getByRole('button', { name: /Add model supplier|添加模型供应商/i }).click();
  const dialog = page.getByRole('dialog');
  const preset = dialog.getByLabel(/Provider type|服务商类型/i);
  await preset.selectOption('deepseek');
  const prices = dialog.locator('a[href="/admin/external-services"]');
  await expect(prices).toHaveAttribute('target', '_blank');
  await expect(dialog.locator('a[href="/admin/service-settings?tab=provider-budget"]')).toHaveAttribute('target', '_blank');
  await page.screenshot({ path: testInfo.outputPath('supplier-deepseek.png') });
  const key = dialog.getByLabel(/API Key|Credential|凭据/i);
  await key.fill('fixture-only');
  await preset.selectOption('qwen');
  await expect(prices).toHaveCount(0);
  await expect(key).toHaveValue('');
  const address = dialog.locator('[data-configuration-row="base-url"]');
  await expect(address).toContainText(modelPresets[1].base_url);
  await expect(address.locator('input')).toHaveCount(0);
  await expect(dialog.getByRole('button', { name: /Edit advanced settings|编辑高级设置/i })).toHaveCount(0);
  for (const width of [1440, 1056, 900]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`supplier-qwen-${width}.png`) });
  }
  expect(writes).toEqual([]);
});

test('large model directories render one bounded page and reset pagination when searched', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1440, height: 1050 });
  await installProviderDirectoryHarness(page);
  const referenceCheckedAt = new Date().toISOString();
  const referenceItems = Array.from({ length: 60 }, (_, index) => ({
    source_id: 'models.dev',
    source_label: 'models.dev',
    provider_id: 'openai',
    provider_label: 'OpenAI',
    model_id: `catalog-model-${String(index + 1).padStart(2, '0')}`,
    display_name: `Catalog model ${index + 1}`,
    family: 'catalog',
    feature: 'text',
    status: 'active',
    modalities: { input: ['text'], output: ['text'] },
    capability_flags: {},
    context_window: 128000,
    output_limit: 8192,
    source_updated_at: '2026-07-12T00:00:00Z',
    synced_at: referenceCheckedAt,
    is_deprecated: false,
    override_present: false,
  }));
  await page.route('**/api/admin/model-references?**', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(buildAdminApiEnvelope({
        items: referenceItems,
        total: referenceItems.length,
        source_summary: [{
          source_id: 'models.dev',
          display_name: 'models.dev',
          source_url: 'https://models.dev',
          status: 'active',
          last_synced_at: referenceCheckedAt,
          last_error_code: '',
          last_error_message: '',
        }],
      })),
    });
  });
  await page.goto('/admin/ai-resources?focus=model_ready');
  const supplierRow = page.locator('[data-connection-id="model_ready"]');
  await supplierRow.getByRole('button', { name: /^Configure$|^配置$/i }).click();

  const dialog = page.getByRole('dialog');
  await dialog.getByRole('tab', { name: /Model management|模型管理/i }).click();
  await expect(dialog.locator('[data-content-mode="contained"]')).toBeVisible();
  const directory = dialog.locator('[data-ui="model-visibility-directory"]');
  await expect(directory.locator('tbody tr')).toHaveCount(2);
  await expect(dialog.locator('[data-ui="model-maintenance-table"]')).toBeVisible();
  await dialog.getByRole('tab', { name: /Reference information|参考资料/i }).click();
  await dialog.locator('[data-ui="model-reference-browse"] > summary').click();
  const otherReferences = dialog.locator('[data-ui="model-reference-browse"]');
  await expect(otherReferences.locator('[data-ui="reference-record"]')).toHaveCount(25);
  await expect(otherReferences.locator('[data-ui="reference-pagination"]')).toContainText('1 / 3');
  await otherReferences.getByRole('button', { name: /^Next$|^下一页$/i }).click();
  await expect(otherReferences.locator('[data-ui="reference-pagination"]')).toContainText('2 / 3');
  await otherReferences.getByRole('textbox').fill('catalog-model-60');
  await expect(otherReferences.locator('[data-ui="reference-record"]')).toHaveCount(1);
  await expect(otherReferences.locator('[data-ui="reference-pagination"]')).toHaveCount(0);
  await expect(otherReferences.getByRole('switch')).toHaveCount(0);
  await dialog.getByRole('tab', { name: /Model management|模型管理/i }).click();
  await expect(directory.locator('tbody tr')).toHaveCount(2);
  await page.route('**/api/admin/provider-connections/preview-catalog', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(buildAdminApiEnvelope({
        models: referenceItems.map((item) => ({
          model_id: item.model_id, feature: item.feature, family: item.family,
          status: item.status, is_deprecated: false, runtime_supported: true,
          verified: false, capability_tags: ['text_generation'],
        })),
        model_ids: referenceItems.map((item) => item.model_id),
        model_count: referenceItems.length,
      })),
    });
  });
  await dialog.locator('[data-ui="model-sync-primary"]').click();
  await expect(directory.locator('tbody tr')).toHaveCount(25);
  const verticalScrollOwners = await dialog.evaluate((element) => [element, ...Array.from(element.querySelectorAll<HTMLElement>('*'))]
    .filter(candidate => /(auto|scroll)/.test(window.getComputedStyle(candidate).overflowY) && candidate.scrollHeight > candidate.clientHeight + 1)
    .map(candidate => candidate.dataset.ui || candidate.tagName.toLowerCase()));
  expect(verticalScrollOwners).toEqual(['model-visibility-scroll']);
  await dialog.getByRole('button', { name: /^Next$|^下一页$/i }).click();
  await expect(dialog.locator('[data-ui="model-visibility-pagination"]')).toContainText(/2 \/ 3|第 2 \/ 3 页/);
  await dialog.getByPlaceholder(/model, family, provider|模型、系列、供应商/i).fill('catalog-model-60');
  await expect(directory.locator('tbody tr')).toHaveCount(1);
  await expect(dialog.locator('[data-ui="model-visibility-pagination"]')).toHaveCount(0);
  await expect(dialog.locator('[data-ui="model-filtered-enable-request"]')).toBeEnabled();
  await dialog.locator('[data-ui="model-filtered-enable-request"]').click();
  await expect(dialog.getByText(/enabled total will become 3|已启用总数为 3/i)).toBeVisible();
  await dialog.locator('[data-ui="model-filtered-batch-confirm"]').click();
  await expect(directory.locator('tbody tr').first()).toContainText(/Enabled|已启用/i);

  await dialog.locator('[data-ui="model-filtered-disable-request"]').click();
  await expect(dialog.getByText(/enabled total will become 2|已启用总数为 2/i)).toBeVisible();
  await dialog.locator('[data-ui="model-filtered-batch-confirm"]').click();
  await expect(directory.locator('tbody tr').first()).toContainText(/Not enabled|未启用/i);
});

test('model reference loading continues past the API page limit', async ({ page }) => {
  await installProviderDirectoryHarness(page);
  const referenceCheckedAt = new Date().toISOString();
  const referenceItems = Array.from({ length: 1001 }, (_, index) => ({
    source_id: 'models.dev',
    source_label: 'models.dev',
    provider_id: 'openai',
    provider_label: 'OpenAI',
    model_id: `catalog-model-${String(index + 1).padStart(4, '0')}`,
    display_name: `Catalog model ${index + 1}`,
    family: 'catalog',
    feature: 'text',
    status: 'active',
    modalities: { input: ['text'], output: ['text'] },
    capability_flags: {},
    context_window: 128000,
    output_limit: 8192,
    source_updated_at: '2026-07-12T00:00:00Z',
    synced_at: referenceCheckedAt,
    is_deprecated: false,
    override_present: false,
  }));
  const requestedOffsets: number[] = [];
  await page.route('**/api/admin/model-references?**', async (route) => {
    const requestUrl = new URL(route.request().url());
    const offset = Number(requestUrl.searchParams.get('offset') || 0);
    const limit = Number(requestUrl.searchParams.get('limit') || 500);
    requestedOffsets.push(offset);
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(buildAdminApiEnvelope({
        items: referenceItems.slice(offset, offset + limit),
        total: referenceItems.length,
        source_summary: [{ source_id: 'models.dev', display_name: 'models.dev', source_url: 'https://models.dev', status: 'active', last_synced_at: referenceCheckedAt, last_error_code: '', last_error_message: '' }],
      })),
    });
  });

  await page.goto('/admin/ai-resources');
  const supplierRow = page.locator('[data-connection-id="model_ready"]');
  await supplierRow.getByRole('button', { name: /^Configure$|^配置$/i }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('tab', { name: /Reference information|参考资料/i }).click();
  await dialog.locator('[data-ui="model-reference-browse"] > summary').click();
  await expect(dialog.locator('[data-ui="model-reference-browse"] [data-ui="reference-record"]')).toHaveCount(25);
  await expect.poll(() => requestedOffsets).toEqual([0, 500, 1000]);

  await dialog.getByPlaceholder(/model, family, provider|模型、系列、供应商/i).fill('catalog-model-1001');
  await expect(dialog.locator('[data-ui="model-reference-browse"] [data-ui="reference-record"]')).toHaveCount(1);
  await expect(dialog.locator('[data-ui="model-reference-browse"] [data-ui="reference-record"]')).toContainText('catalog-model-1001');
});

test('save uses one compact toast, actionable next step, and no automatic test success row', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1440, height: 1050 });
  await installProviderDirectoryHarness(page);
  await page.goto('/admin/ai-resources');

  await page.getByRole('button', { name: /Add model supplier|添加模型供应商/i }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel(/API Key|Credential|凭据/i).fill('test-secret');
  const sync = page.waitForRequest('**/api/admin/provider-connections/*/test');
  await dialog.getByRole('button', { name: /Save supplier|保存供应商/i }).click();
  expect((await sync).postDataJSON()).toEqual({ sync_catalog: true });

  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole('status').filter({ hasText: /Supplier saved\.|供应商已保存。/ })).toHaveCount(1);
  await expect(page.locator('[data-ui="supplier-next-step"]')).toContainText(/Enable an account model|先启用账户模型/i);
  await expect(page.locator('[data-ui="supplier-next-step"]')).not.toContainText(/Connection saved|连接已保存/i);
  await expect(page.locator('[data-feedback-for] [role="status"]')).toHaveCount(0);
  await expect(page.locator('[data-ui="supplier-next-step"]')).toBeVisible();
  await expect(page.getByRole('button', { name: /Latest operation|最近操作/i })).toBeVisible();
});

test('save and test clears the transient testing message when the test fails', async ({ page }) => {
  await installProviderDirectoryHarness(page);
  let catalogAttempts = 0;
  await page.route('**/api/admin/provider-connections/*/test', async (route) => {
    catalogAttempts += 1;
    if (catalogAttempts > 1) { await route.fallback(); return; }
    await route.fulfill({
      status: 502,
      contentType: 'application/json',
      body: JSON.stringify(
        buildAdminApiErrorEnvelope(
          'provider connection catalog request failed',
          'provider_connection.upstream_error',
          {
            connection_id: 'deepseek',
            provider_id: 'deepseek',
            kind: 'openai_compatible',
            status: 'upstream_error',
            stage: 'catalog_fetch',
            ok: false,
            error_code: 'provider_connection.upstream_error',
            message: 'provider connection catalog request failed',
          }
        )
      ),
    });
  });
  await page.goto('/admin/ai-resources');

  await page.getByRole('button', { name: /Add model supplier|添加模型供应商/i }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel(/API Key|Credential|凭据/i).fill('test-secret');
  await dialog.getByRole('button', { name: /Save supplier|保存供应商/i }).click();

  await expect(dialog).toHaveCount(0);
  await expect(page.locator('[data-ui="supplier-next-step"]')).toContainText(/Connection saved; catalog sync failed|连接已保存；目录同步失败/i);
  await expect(page.getByText(/Provider connection saved\. Running connection test now\.|Provider 连接已保存，正在运行连接测试/i)).toHaveCount(0);
  await expect(page.getByRole('button', { name: /Retry catalog sync|重试目录同步/i })).toBeEnabled();
  await expect(page.getByRole('alert').filter({ hasText: /catalog sync failed|目录同步失败/ })).toHaveCount(1);
  await page.getByRole('button', { name: /Retry catalog sync|重试目录同步/i }).click();
  await expect(page.locator('[data-ui="supplier-next-step"]')).not.toContainText(/catalog sync failed|目录同步失败/);
  await expect(page.getByRole('button', { name: /Retry catalog sync|重试目录同步/i })).toHaveCount(0);
  await expect(page.locator('[data-feedback-for] [role="status"]')).toHaveCount(0);
  expect(catalogAttempts).toBe(2);
});

test('catalog sync reaches a terminal state and can run again', async ({ page }) => {
  await installProviderDirectoryHarness(page);
  let previewCount = 0;
  let releasePreview!: () => void;
  const previewPending = new Promise<void>((resolve) => { releasePreview = resolve; });
  await page.route('**/api/admin/provider-connections/preview-catalog', async (route) => {
    previewCount += 1;
    if (previewCount === 1) await previewPending;
    await route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify(buildAdminApiEnvelope({ models: [], model_ids: [], model_count: 0 })),
    });
  });
  await page.goto('/admin/ai-resources?focus=model_ready');
  await page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /^Configure$|^配置$/i }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('tab', { name: /Model management|模型管理/i }).click();
  const sync = dialog.locator('[data-ui="model-sync-primary"]');
  await expect(sync).toBeEnabled();
  await sync.click();
  await expect(sync).toBeDisabled();
  releasePreview();
  await expect(sync).toBeEnabled();
  await sync.click();
  await expect.poll(() => previewCount).toBe(2);
  await expect(sync).toBeEnabled();
  await expect(sync).not.toContainText(/Syncing|同步中/i);
});

test('catalog success with reference failure remains retryable', async ({ page }) => {
  await installProviderDirectoryHarness(page);
  await page.route('**/api/admin/provider-connections/preview-catalog', async (route) => {
    await route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify(buildAdminApiEnvelope({ models: [], model_ids: [], model_count: 0 })),
    });
  });
  await page.route('**/api/admin/model-references/sync', async (route) => {
    await route.fulfill({
      status: 503, contentType: 'application/json',
      body: JSON.stringify(buildAdminApiErrorEnvelope('reference unavailable', 'service.unavailable')),
    });
  });
  await page.goto('/admin/ai-resources?focus=model_ready');
  await page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /^Configure$|^配置$/i }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('tab', { name: /Model management|模型管理/i }).click();
  const sync = dialog.locator('[data-ui="model-sync-primary"]');
  await sync.click();
  await expect(dialog.locator('[data-ui="account-reference-status"]')).toContainText(/failed|失败/i);
  await expect(sync).toBeEnabled();
  await dialog.getByRole('tab', { name: /Reference information|参考资料/i }).click();
  const reference = dialog.locator('[data-ui="model-reference-retry"]');
  await reference.click();
  await expect(dialog.locator('[data-ui="model-reference-panel"]')).toContainText(/reference|参考/i);
  await expect(reference).toBeEnabled();
  await dialog.getByRole('tab', { name: /Model management|模型管理/i }).click();
  await expect(sync).toBeEnabled();
  await expect(sync).not.toContainText(/Syncing|同步中/i);
});

test('model supplier pilot emits the risk-tiered Admin visual receipt', async ({ page }, testInfo) => {
  const browserEvidence = observeAdminBrowserEvidence(page);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1440, height: 1050 });
  await installProviderDirectoryHarness(page);
  await page.route('**/api/admin/provider-connections/model_attention/test', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(
        buildAdminApiErrorEnvelope(
          'provider credential is missing',
          'provider_connection.missing_secret',
          {
            connection_id: 'model_attention',
            provider_id: 'minimax',
            kind: 'minimax',
            status: 'missing_secret',
            stage: 'config_preflight',
            ok: false,
            error_code: 'provider_connection.missing_secret',
            message: 'provider credential is missing',
            tested_at: '2026-07-12T02:00:00Z',
            receipt: {
              event_kind: 'provider_connection.test',
              scope_kind: 'provider_connection',
              scope_id: 'model_attention',
              outcome: 'error',
            },
          }
        )
      ),
    });
  });
  await page.goto('/admin/ai-resources');

  const directory = page.locator('[data-ui="model-supplier-directory"]');
  const readyRow = page.locator('[data-connection-id="model_ready"]');
  const attentionRow = page.locator('[data-connection-id="model_attention"]');
  await expect(directory).toBeVisible();
  await expect(page.getByRole('button', { name: /Add model supplier|添加模型供应商/i })).toHaveCount(1);
  await expect(readyRow).toContainText(/Catalog fetched|目录已获取/i);
  await expect(readyRow.getByRole('button', { name: /^Test$|^测试$/i })).toHaveCount(0);
  expect((await readyRow.boundingBox())!.height).toBeLessThan(80);
  const help = readyRow.locator('[data-ui="admin-help-tip-trigger"]');
  await help.focus();
  await expect(page.getByRole('tooltip')).toContainText('https://new-api.example.test/v1');
  await page.keyboard.press('Escape');
  await expect(attentionRow.getByRole('button', { name: /^Configure$|^配置$/i })).toBeVisible();
  await expect(attentionRow.getByRole('button', { name: /Retry test|重试测试/i })).toBeVisible();

  await expect(readyRow.locator('[data-ui="supplier-name"]')).toHaveText('MQZJ');
  await expect(readyRow.getByRole('button', { name: 'MQZJ', exact: true })).toHaveCount(0);
  await readyRow.getByRole('button', { name: /^Configure$|^配置$/i }).click();
  await expect(readyRow).toHaveAttribute('data-selected', 'true');
  await page.keyboard.press('Escape');
  await page.reload();
  await expect(readyRow).toHaveAttribute('data-selected', 'true');
  await expect(page).toHaveURL(/focus=model_ready/);
  await page.getByLabel(/^Status$|^状态$/i).selectOption('ready');
  await expect(page).toHaveURL(/status=ready/);
  await page.reload();
  await expect(page.getByLabel(/^Status$|^状态$/i)).toHaveValue('ready');

  await page.goto('/admin/ai-resources?focus=model_attention');
  await expect(attentionRow).toBeVisible();
  await attentionRow.getByRole('button', { name: /More actions|更多操作/i }).click();
  await page.getByRole('menuitem', { name: /^Test$|^测试$/i }).click();
  await expect(page.locator('[data-feedback-for="model_attention"]').getByRole('alert')).toContainText(
    /provider credential is missing|供应商凭据缺失/i
  );

  const addButton = page.getByRole('button', { name: /Add model supplier|添加模型供应商/i });
  await addButton.click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('button', { name: /^Close$|^关闭$/i })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(addButton).toBeFocused();

  await writeAdminVisualReceipt({
    page,
    testInfo,
    route: '/admin/ai-resources',
    pageModel: 'queue',
    testedStates: ['ready', 'selected', 'filtered', 'operation_error', 'dialog'],
    humanAcceptance: 'not_required',
    pageTitle: page.locator('main h1').filter({ hasText: /^Model providers$|^模型供应商$/i }),
    workingSurface: directory,
    browserEvidence,
    expectedConsoleErrors: [/^provider credential is missing$/],
    routeRuleResults: [
      { id: 'single-primary-action', status: 'pass', evidence: 'one Add model supplier header action is visible' },
      { id: 'textual-status', status: 'pass', evidence: 'supplier rows expose Configured and missing-credential text labels' },
      { id: 'action-object-proximity', status: 'pass', evidence: 'Configure stays in the row; Test is reachable through its More menu' },
      { id: 'distinct-interaction-states', status: 'pass', evidence: 'selected supplier uses data-selected and the status filter retains its value' },
      { id: 'dialog-focus-recovery', status: 'pass', evidence: 'Escape closes the provider dialog and returns focus to Add model supplier' },
      { id: 'context-stability', status: 'pass', evidence: 'focus survives reload before filtering and the status filter survives its own reload' },
    ],
    interactionResults: [
      { id: 'filter-and-focus', status: 'pass', evidence: 'URL-backed focus and status were each verified across reload' },
      { id: 'row-operation-error', status: 'pass', evidence: 'failed provider test stayed next to the affected row' },
      { id: 'dialog-keyboard-recovery', status: 'pass', evidence: 'dialog closed with Escape and restored focus' },
    ],
  });
});

test('provider model health stays a collapsed read-only evidence panel', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1440, height: 1050 });
  await installProviderDirectoryHarness(page);
  await page.goto('/admin/ai-resources');

  const healthPanel = page.locator('[data-ui="provider-model-health"]');
  await expect(healthPanel).toBeAttached();
  await expect(healthPanel.locator('table')).toBeHidden();
  await expect(healthPanel.getByText(/No provider call evidence|该窗口暂无 Provider 调用证据/i)).toHaveCount(0);

  await healthPanel.locator('summary').click();
  await expect(healthPanel.locator('table')).toBeVisible();
  await expect(healthPanel.locator('tbody tr')).toHaveCount(2);
  await expect(healthPanel.locator('[data-ui="backoffice-status-badge"]').first()).toBeVisible();
  await expect(healthPanel.getByText(/Read-only evidence|只读证据/i)).toBeVisible();
  await expect(
    healthPanel.getByRole('button', { name: /Save|保存|Test|测试|Delete|删除|Configure|配置/i })
  ).toHaveCount(0);

  await healthPanel.getByRole('button', { name: /Last 7d|Last 7 days|最近 7 天|近 7 天/i }).click();
  await expect(healthPanel.locator('tbody tr')).toHaveCount(3);
  await expect(healthPanel.getByText(/gpt-5\.4-mini/)).toBeVisible();
  await page.goto('/admin/ai-resources#provider-model-health');
  await expect(healthPanel).toHaveAttribute('open', '');
  await expect(healthPanel.locator('table')).toBeVisible();
});

test('a model evidence link keeps the exact supplier and model scope across windows', async ({ page }, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1440, height: 1050 });
  await page.addInitScript(() => localStorage.setItem('locale', 'zh-CN'));
  await installProviderDirectoryHarness(page);
  await page.goto('/admin/ai-resources?evidence_provider=openai&evidence_model=gpt-5.4-mini#provider-model-health');

  const healthPanel = page.locator('[data-ui="provider-model-health"]');
  await expect(healthPanel).toHaveAttribute('open', '');
  await expect(healthPanel.getByRole('combobox', { name: '供应商' })).toHaveValue('openai');
  await expect(healthPanel.getByRole('searchbox', { name: '搜索模型' })).toHaveValue('gpt-5.4-mini');
  await expect(healthPanel.getByText('精确匹配：gpt-5.4-mini')).toBeVisible();
  await expect(healthPanel.getByText(/最多 200 条近期供应商调用/)).toBeVisible();
  await expect(healthPanel.getByText('当前样本没有该模型的调用记录，不代表调用失败。')).toBeVisible();
  await expect(healthPanel.locator('tbody tr')).toHaveCount(0);

  await healthPanel.getByRole('button', { name: /最近 7 天|近 7 天/i }).click();
  await expect(healthPanel.locator('tbody tr')).toHaveCount(1);
  await expect(healthPanel.locator('tbody tr')).toContainText('gpt-5.4-mini');
  await expect(healthPanel.getByText('gpt-5.5', { exact: true })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath('provider-health-scoped-1440.png') });

  await page.goto('/admin/ai-resources?evidence_provider=minimax&evidence_model=gpt-5.4-mini#provider-model-health');
  await healthPanel.getByRole('button', { name: /最近 7 天|近 7 天/i }).click();
  await expect(healthPanel.getByText('当前样本没有该模型的调用记录，不代表调用失败。')).toBeVisible();
});

test('model health filters can be changed and cleared without changing the supplier directory', async ({ page }, testInfo) => {
  const evidence = observeAdminBrowserEvidence(page);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1056, height: 800 });
  await page.addInitScript(() => localStorage.setItem('locale', 'zh-CN'));
  await installProviderDirectoryHarness(page);
  await page.goto('/admin/ai-resources?q=MQZJ&evidence_provider=openai&evidence_model=gpt-5.4-mini#provider-model-health');
  const panel = page.locator('[data-ui="provider-model-health"]');
  const supplier = panel.getByRole('combobox', { name: '供应商' });
  const model = panel.getByRole('searchbox', { name: '搜索模型' });
  const rows = panel.locator('tbody tr');
  const empty = '当前样本没有符合筛选条件的调用记录，不代表调用失败。';

  await model.fill('  GPT-5  ');
  await model.press('Enter');
  await expect(model).toHaveValue('GPT-5');
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText('gpt-5.5');
  await expect(page).toHaveURL((url) => url.searchParams.get('evidence_q') === 'GPT-5' && !url.searchParams.has('evidence_model'));
  await page.reload();
  await expect(panel).toHaveAttribute('open', '');
  await expect(model).toHaveValue('GPT-5');
  await expect(supplier).toHaveValue('openai');

  await supplier.selectOption('minimax');
  await expect(panel.getByText(empty)).toBeVisible();
  await expect(rows).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('provider-health-filters-empty-1056.png'), animations: 'disabled' });
  await model.fill('M2.1');
  await panel.getByRole('button', { name: '搜索', exact: true }).click();
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText('MiniMax-M2.1');
  await page.screenshot({ path: testInfo.outputPath('provider-health-filters-result-1056.png'), animations: 'disabled' });

  const sevenDays = panel.getByRole('button', { name: '近 7 天' });
  await sevenDays.click();
  await panel.getByRole('button', { name: '清除筛选' }).click();
  await expect(supplier).toHaveValue('');
  await expect(model).toHaveValue('');
  await expect(sevenDays).toHaveAttribute('aria-pressed', 'true');
  await expect(rows).toHaveCount(3);
  await expect(page).toHaveURL((url) => url.search === '?q=MQZJ' && url.hash === '#provider-model-health');
  await expect(page.locator('[data-ui="supplier-directory-toolbar"] input')).toHaveValue('MQZJ');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(evidence.consoleErrors).toEqual([]);
  expect(evidence.networkFailures.filter((failure) => !failure.endsWith(' - net::ERR_ABORTED'))).toEqual([]);
});

test('provider failures show one localized reason near the affected row', async ({ page }, testInfo) => {
  const pageErrors: string[] = [];
  page.on('pageerror', (error) => pageErrors.push(error.message));
  await page.setViewportSize({ width: 1440, height: 1050 });
  await page.addInitScript(() => localStorage.setItem('locale', 'zh-CN'));
  await installProviderDirectoryHarness(page);
  let errorCode = 'provider.auth_invalid';
  await page.route('**/api/admin/provider-connections/model_ready/test', async (route) => {
    await route.fulfill({
      status: 502,
      contentType: 'application/json',
      body: JSON.stringify(buildAdminApiErrorEnvelope('provider catalog request failed', errorCode, {
        connection_id: 'model_ready', provider_id: 'openai', kind: 'openai_compatible',
        status: 'failed', stage: 'catalog_fetch', ok: false, error_code: errorCode,
        message: 'provider catalog request failed',
        receipt: { event_kind: 'provider_connection.test', outcome: 'error' },
      })),
    });
  });
  await page.goto('/admin/ai-resources');
  for (const [code, text] of [
    ['provider.budget_exceeded', '本次请求将超出供应商预算'],
    ['provider.budget_configuration_missing', '供应商预算配置不完整'],
    ['provider.budget_dispatch_replayed', '未重复发送'],
    ['web_search.unsupported_source', '不支持此搜索来源'],
    ['web_search.source_unavailable', '当前搜索来源不可用'],
    ['provider.auth_invalid', '供应商认证失败'],
    ['provider.network_error', '无法连接供应商'],
    ['provider.timeout', '供应商请求超时'],
    ['provider.rate_limited', '供应商请求受到限流'],
    ['client.network_error', '无法连接云端服务'],
    ['client.request_timeout', '云端服务请求超时'],
    ['provider.unknown', '测试 provider 连接失败'],
  ]) {
    errorCode = code;
    await page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /More actions|更多操作/i }).click();
    await page.getByRole('menuitem', { name: /^Test$|^测试$/i }).click();
    await expect(page.locator('[data-feedback-for="model_ready"]').getByRole('alert')).toContainText(text);
    await expect(page.getByRole('alert').filter({ hasText: text })).toHaveCount(1);
    if (code === 'provider.auth_invalid') {
      await testInfo.attach('localized-provider-failure-pc', { body: await page.screenshot({ fullPage: true }), contentType: 'image/png' });
    }
    await expect(page.getByText('provider catalog request failed', { exact: false })).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  }
  expect(pageErrors, 'handled provider failures must not escape the row action').toEqual([]);
});

test('reference models are separate from account models and catalog fetch preserves explicit enabled choices', async ({ page }) => {
  await installProviderDirectoryHarness(page);
  const reference = {
    source_id: 'models.dev', source_label: 'models.dev', provider_id: 'deepseek', provider_label: 'DeepSeek',
    model_id: 'reference-only', display_name: 'Reference only', family: 'reference', feature: 'text', status: 'active',
    modalities: { input: ['text'], output: ['text'] }, capability_flags: {},
    source_updated_at: '', synced_at: new Date().toISOString(), is_deprecated: false, override_present: false,
  };
  await page.route('**/api/admin/model-references?**', async (route) => {
    await route.fulfill({ json: buildAdminApiEnvelope({ items: [reference], total: 1, source_summary: [{ source_id: 'models.dev', display_name: 'models.dev', source_url: 'https://models.dev', status: 'error', last_synced_at: reference.synced_at, last_error_code: '', last_error_message: '' }] }) });
  });
  let preview: Record<string, unknown> | undefined;
  let previews = 0;
  let referenceRefreshes = 0;
  let submitted: Record<string, unknown> | undefined;
  await page.route('**/api/admin/model-references/sync', async (route) => {
    referenceRefreshes += 1;
    await route.fulfill({ status: 503, json: buildAdminApiErrorEnvelope('reference refresh unavailable') });
  });
  await page.route('**/api/admin/provider-connections/preview-catalog', async (route) => {
    previews += 1;
    preview = route.request().postDataJSON();
    await route.fulfill({ json: buildAdminApiEnvelope({
      provider_id: 'deepseek', model_count: 2, model_ids: ['account-one', 'account-two'],
      models: ['account-one', 'account-two'].map(model_id => ({ model_id, family: 'text', feature: 'text', status: 'active', capability_tags: ['text'], verified: true, runtime_supported: true, is_deprecated: false })),
    }) });
  });
  await page.route('**/api/admin/provider-connections', async (route) => {
    if (route.request().method() === 'POST') submitted = route.request().postDataJSON();
    await route.fallback();
  });
  await page.goto('/admin/ai-resources');
  await page.getByRole('button', { name: /Add model supplier|添加模型供应商/ }).click();
  const dialog = page.getByRole('dialog');
  const modelsTab = dialog.getByRole('tab', { name: /Model management|模型管理/ });
  await modelsTab.click();
  await expect(dialog).toContainText(/Account catalog 0|账户目录 0/);
  await expect(dialog.getByRole('row').filter({ hasText: 'reference-only' })).toHaveCount(0);
  await dialog.getByRole('tab', { name: /Reference information|参考资料/ }).click();
  await dialog.locator('[data-ui="model-reference-browse"] > summary').click();
  await dialog.getByRole('checkbox', { name: /Show historical|显示历史/ }).check();
  const referenceRow = dialog.locator('[data-ui="reference-record"]').filter({ hasText: 'reference-only' });
  await expect(referenceRow).toBeVisible();
  await expect(referenceRow.getByRole('switch')).toHaveCount(0);
  await modelsTab.click();
  const catalog = dialog.locator('[data-ui="model-sync-primary"]');
  await expect(catalog).toHaveText(/Enter API Key first|先填写 API Key/);
  await catalog.click();
  await expect(dialog.getByRole('tab', { name: /Connection settings|连接设置/ })).toHaveAttribute('aria-selected', 'true');
  expect(previews).toBe(0);
  await modelsTab.click();
  await expect(dialog.locator('[data-ui="manual-model-add"]')).toHaveCount(0);
  await dialog.getByRole('tab', { name: /Connection settings|连接设置/ }).click();
  await dialog.getByLabel(/API Key|Credential|凭据/).fill('fixture-account-key');
  await modelsTab.click();
  await catalog.click();
  await expect(dialog).toContainText(/Enabled 0 · Account catalog 2|已启用 0 · 账户目录 2/);
  await expect(dialog.locator('[data-ui="model-visibility-directory"] tbody tr')).toHaveCount(2);
  await expect(page.getByRole('status').filter({ hasText: /Fetched 2 account models|已获取 2 个账户型号/ })).toHaveCount(1);
  await expect.poll(() => referenceRefreshes).toBe(1);
  await expect(dialog.locator('[data-ui="account-reference-status"]')).toContainText(/failed|失败/i);
  await dialog.getByRole('switch', { name: /account-one/ }).check();
  await dialog.getByRole('tab', { name: /Reference information|参考资料/ }).click();
  await dialog.locator('[data-ui="model-reference-retry"]').click();
  await expect.poll(() => referenceRefreshes).toBe(2);
  await expect(dialog.getByRole('alert')).toContainText(/failed|失败/i);
  await modelsTab.click();
  await expect(catalog).toBeEnabled();
  await expect(dialog).toContainText(/Account catalog 2|账户目录 2/);
  await expect(dialog.getByRole('switch', { checked: true })).toHaveCount(1);
  await dialog.getByRole('button', { name: /Save supplier|保存供应商/ }).click();
  await expect(dialog).toHaveCount(0);
  expect(preview).toMatchObject({ provider_id: 'deepseek', kind: modelPresets[0].kind, base_url: modelPresets[0].base_url, config: { model_ids: [] }, metadata: { ui_source: 'ai_resources_catalog_preview' } });
  expect(preview?.metadata).not.toHaveProperty('model_catalog_preview');
  for (const field of ['connection_id', 'provider_id', 'kind', 'base_url', 'source_role', 'capability_ids', 'runtime_profile_ids']) {
    expect(submitted?.[field]).toEqual(preview?.[field]);
  }
  expect(submitted).toMatchObject({
    config: { model_ids: ['account-one'] },
    metadata: { ui_source: 'ai_resources_channel_form', model_ids: ['account-one'] },
  });
});

for (const recent of [true, false]) {
  test(`account catalog ${recent ? 'reuses recent reference data' : 'refreshes stale reference data once'}`, async ({ page }) => {
    await installProviderDirectoryHarness(page);
    let referenceRefreshes = 0;
    const source = () => ({ source_id: 'models.dev', display_name: 'models.dev', source_url: 'https://models.dev', status: 'active',
      last_synced_at: recent || referenceRefreshes ? new Date().toISOString() : '2026-01-01T00:00:00Z', last_error_code: '', last_error_message: '' });
    await page.route('**/api/admin/model-references?**', route => route.fulfill({ json: buildAdminApiEnvelope({ items: [], total: 0, source_summary: [source()] }) }));
    await page.route('**/api/admin/model-references/sync', route => {
      referenceRefreshes += 1;
      return route.fulfill({ json: buildAdminApiEnvelope({ model_count: 0 }) });
    });
    await page.route('**/api/admin/provider-connections/preview-catalog', route => route.fulfill({ json: buildAdminApiEnvelope({
      model_count: 1, model_ids: ['exact-model'], models: [{ model_id: 'exact-model', feature: 'text', runtime_supported: true }],
    }) }));
    await page.goto('/admin/ai-resources');
    await page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /^Configure$|^配置$/ }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByRole('tab', { name: /Model management|模型管理/ }).click();
    await dialog.locator('[data-ui="model-sync-primary"]').click();
    await expect(dialog.locator('[data-ui="model-visibility-directory"] tbody tr')).toHaveCount(3);
    await dialog.getByRole('tab', { name: /Reference information|参考资料/ }).click();
    await expect(dialog.locator('[data-ui="model-reference-panel"]')).toContainText(/within 24 hours|24 小时内/);
    expect(referenceRefreshes).toBe(recent ? 0 : 1);
    await dialog.getByRole('tab', { name: /Model management|模型管理/ }).click();
    await dialog.locator('[data-ui="model-sync-primary"]').click();
    await expect(dialog.locator('[data-ui="model-sync-primary"]')).toBeEnabled();
    await dialog.locator('[data-ui="model-reference-details"] > summary').first().click();
    await expect(dialog.locator('[data-ui="model-reference-details"]').first()).toContainText(/unavailable|暂无可用的最新参考资料/);
    expect(referenceRefreshes).toBe(recent ? 0 : 1);
  });
}

test('a fresh source cannot make a retained old record current again', async ({ page }, testInfo) => {
  await installProviderDirectoryHarness(page);
  const checkedAt = new Date().toISOString();
  const records = ['current-account-model', 'old-account-model'].map((model_id, index) => ({
    source_id: 'models.dev', source_label: 'models.dev', provider_id: 'openai', provider_label: 'OpenAI', model_id,
    display_name: model_id, family: 'text', feature: 'text', status: 'reference', modalities: {}, capability_flags: {},
    context_window: index ? 64000 : 128000, output_limit: 8192,
    synced_at: index ? '2000-01-01T00:00:00Z' : checkedAt, source_updated_at: '', is_deprecated: false, override_present: false,
  }));
  await page.route('**/api/admin/model-references?**', route => route.fulfill({ json: buildAdminApiEnvelope({ items: records, total: 2,
    source_summary: [{ source_id: 'models.dev', display_name: 'models.dev', source_url: 'https://models.dev', status: 'active', last_synced_at: checkedAt, last_error_code: '', last_error_message: '' }],
  }) }));
  await page.route('**/api/admin/provider-connections/preview-catalog', route => route.fulfill({ json: buildAdminApiEnvelope({
    model_count: 2, model_ids: records.map(record => record.model_id), models: records.map(record => ({ model_id: record.model_id, feature: 'text', runtime_supported: true })),
  }) }));
  await page.clock.install({ time: new Date(checkedAt) });
  await page.goto('/admin/ai-resources');
  await page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('tab', { name: /Model management|模型管理/ }).click();
  await dialog.locator('[data-ui="model-sync-primary"]').click();
  const oldModel = dialog.getByRole('row').filter({ hasText: 'old-account-model' });
  await oldModel.locator('summary').click();
  await expect(oldModel).toContainText(/unavailable|暂无可用的最新参考资料/);
  await expect(oldModel.locator('[title="64,000 / 8,192 tokens"]')).toHaveCount(0);
  await dialog.getByRole('tab', { name: /Reference information|参考资料/ }).click();
  await expect(dialog.locator('[data-ui="account-model-references"] [data-ui="reference-record"]')).toHaveCount(1);
  await dialog.locator('[data-ui="model-reference-browse"] > summary').click();
  await expect(dialog.locator('[data-ui="model-reference-browse"] [data-ui="reference-record"]')).toHaveCount(0);
  await dialog.getByRole('checkbox', { name: /Show historical|显示历史/ }).check();
  const historical = dialog.locator('[data-ui="model-reference-browse"] [data-ui="reference-record"]');
  await expect(historical).toContainText(/Absent from the latest|最新来源未再返回/);
  await expect(historical).toContainText('64K / 8.2K');
  await expect(historical).toContainText('models.dev');
  await expect(dialog.locator('[data-ui="account-model-references"]')).toContainText('128K / 8.2K');
  await expect(dialog.locator('[data-ui="model-reference-panel"]')).not.toContainText(/Reference price|参考价|[$¥]/i);
  await page.screenshot({ path: testInfo.outputPath('references-1440.png') });
  await expect(historical.getByRole('switch')).toHaveCount(0);
  await dialog.getByRole('tab', { name: /Model management|模型管理/ }).click();
  const currentModel = dialog.getByRole('row').filter({ hasText: 'current-account-model' });
  await currentModel.locator('summary').click();
  const context = currentModel.locator('[title="128,000 / 8,192 tokens"]');
  await expect(context).toBeVisible();
  await expect(currentModel).not.toContainText(/Reference price|参考价|[$¥]/i);
  await page.setViewportSize({ width: 1056, height: 900 });
  await expect(context).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath('model-details-1056.png') });
  await page.clock.fastForward(24 * 60 * 60 * 1000 + 60_000);
  await expect(currentModel).toContainText(/unavailable|暂无可用的最新参考资料/);
  await expect(context).toHaveCount(0);
});

test('a delayed reference failure does not leak into another supplier workbench', async ({ page }) => {
  await installProviderDirectoryHarness(page);
  let finish: (() => void) | undefined;
  const gate = new Promise<void>(resolve => { finish = resolve; });
  let syncing = false;
  await page.route('**/api/admin/model-references/sync', async route => {
    syncing = true;
    await gate;
    await route.fulfill({ status: 503, json: buildAdminApiErrorEnvelope('old supplier reference failed') });
  });
  await page.route('**/api/admin/provider-connections/preview-catalog', route => route.fulfill({ json: buildAdminApiEnvelope({ models: [], model_count: 0 }) }));
  await page.goto('/admin/ai-resources');
  await page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('tab', { name: /Model management|模型管理/ }).click();
  await dialog.locator('[data-ui="model-sync-primary"]').click();
  await expect.poll(() => syncing).toBe(true);
  await page.keyboard.press('Escape');
  await page.locator('[data-connection-id="model_attention"]').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  await dialog.getByRole('tab', { name: /Reference information|参考资料/ }).click();
  finish!();
  await expect(dialog.locator('[data-ui="model-reference-retry"]')).toBeEnabled();
  await expect(dialog.locator('[data-ui="model-reference-panel"]')).not.toContainText('old supplier reference failed');
});

test('existing supplier uses PATCH without replacing the Key and keeps the next action visible at 1056px', async ({ page }) => {
  await installProviderDirectoryHarness(page, { connections: connections.map((connection) => connection.connection_id === 'model_ready'
    ? { ...connection, catalog_handoff: { state: 'synced', configurable_model_count: 2 } } : connection) });
  let submitted: Record<string, unknown> | undefined;
  await page.route('**/api/admin/provider-connections/model_ready', async (route) => {
    expect(route.request().method()).toBe('PATCH');
    submitted = route.request().postDataJSON();
    await route.fulfill({ json: buildAdminApiEnvelope({ connection_id: 'model_ready' }) });
  });
  await page.setViewportSize({ width: 1056, height: 900 });
  await page.goto('/admin/ai-resources');
  const row = page.locator('[data-connection-id="model_ready"]');
  const action = row.getByRole('button', { name: /^Configure$|^配置$/ });
  const box = await action.boundingBox();
  expect(box).not.toBeNull();
  expect(box!.x + box!.width).toBeLessThanOrEqual(1056);
  await row.getByRole('button', { name: /More actions|更多操作/ }).click();
  await page.getByRole('menuitem', { name: /^Test$|^测试$/ }).click();
  const feedback = page.locator('[data-feedback-for="model_ready"]');
  await expect(feedback).toContainText(/no model request was sent|未发起模型调用/);
  await action.click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByLabel(/API Key|Credential|凭据/)).toHaveCount(0);
  await dialog.getByRole('button', { name: /Save supplier|保存供应商/ }).click();
  await expect(dialog).toHaveCount(0);
  expect(submitted).not.toHaveProperty('credential');
  await expect(feedback).toHaveCount(0);
  await expect(page.getByRole('status').filter({ hasText: /Supplier saved\.|供应商已保存。/ })).toHaveCount(1);
  await expect(page.getByRole('link', { name: /Configure usage|配置用途/ })).toHaveAttribute('href', '/admin/runtime-profiles?provider=openai');
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(1056);
});


test('duplicate create explains recovery and a new display name submits a new ID without losing the draft', async ({ page }) => {
  await installProviderDirectoryHarness(page);
  const ids: string[] = [];
  await page.route('**/api/admin/provider-connections', async (route) => {
    if (route.request().method() !== 'POST') { await route.fallback(); return; }
    ids.push(route.request().postDataJSON().connection_id);
    if (ids.length === 1) {
      await route.fulfill({ status: 409, json: buildAdminApiErrorEnvelope('internal diagnostic', 'provider_connection.already_exists') });
    } else await route.fallback();
  });
  await page.setViewportSize({ width: 1056, height: 900 });
  await page.goto('/admin/ai-resources');
  await page.getByRole('button', { name: /Add model supplier|添加模型供应商/ }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel(/API Key|Credential|凭据/).fill('fixture-key');
  const name = dialog.getByRole('textbox', { name: /Display name|显示名称/ });
  await name.fill('第一个模型供应商');
  await dialog.getByRole('button', { name: /Save supplier|保存供应商/ }).click();
  await expect(dialog.getByRole('alert')).toContainText(/already exists|供应商已存在/);
  await expect(dialog.getByRole('alert')).not.toContainText('internal diagnostic');
  await expect(dialog.getByLabel(/API Key|Credential|凭据/)).toHaveValue('fixture-key');
  await name.fill('第二个模型供应商');
  await dialog.getByRole('button', { name: /Save supplier|保存供应商/ }).click();
  await expect(dialog).toHaveCount(0);
  expect(ids).toHaveLength(2);
  expect(ids[0]).not.toBe(ids[1]);
  await expect(page.locator('[data-ui="supplier-next-step"]')).toBeVisible();
});

for (const width of [1056, 1440]) {
  test(`provider save blockers keep their details and draft visible at PC ${width}`, async ({ page }) => {
    await installProviderDirectoryHarness(page);
    await page.setViewportSize({ width, height: 1050 });
    const missingModelId = `unavailable-${'m'.repeat(150)}`;
    await page.route('**/api/admin/provider-connections', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback();
      await route.fulfill({ status: 409, json: buildAdminApiErrorEnvelope(
        'private provider diagnostic', 'provider_connection.provider_id_conflict',
        { conflicting_connection_id: 'existing-gateway' },
      ) });
    });
    await page.route('**/api/admin/provider-connections/model_ready', async (route) => {
      if (route.request().method() !== 'PATCH') return route.fallback();
      await route.fulfill({ status: 400, json: buildAdminApiErrorEnvelope(
        'private provider diagnostic', 'provider_connection.rotation_models_unavailable',
        { missing_model_ids: [missingModelId], missing_model_count: 1 },
      ) });
    });
    await page.goto('/admin/ai-resources');
    const dialog = page.getByRole('dialog');
    const key = dialog.getByLabel(/API Key|Credential|凭据/);
    const save = dialog.getByRole('button', { name: /Save supplier|保存供应商/ });
    await page.getByRole('button', { name: /Add model supplier|添加模型供应商/ }).click();
    await dialog.getByRole('textbox', { name: /Display name|显示名称/ }).fill('Test gateway');
    await key.fill('fixture-new-key');
    await save.click();
    await expect(dialog.getByRole('alert')).toContainText('existing-gateway');
    await expect(key).toHaveValue('fixture-new-key');
    await page.goto('/admin/ai-resources');
    await page.locator('[data-connection-id="model_ready"]')
      .getByRole('button', { name: /^Configure$|^配置$/ }).click();
    await dialog.getByRole('button', { name: /Replace credential|更换凭据|替换凭据|更换 Key/ }).click();
    await key.fill('fixture-replacement-key');
    await save.click();
    const alert = dialog.getByRole('alert');
    await expect(alert).toContainText(missingModelId);
    await expect(alert).not.toContainText('private provider diagnostic');
    expect(await alert.evaluate((element) => element.scrollWidth)).toBe(
      await alert.evaluate((element) => element.clientWidth),
    );
    await expect(save).toBeInViewport();
    await expect(key).toHaveValue('fixture-replacement-key');
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  });
}

test('a removed supplier explains refresh recovery and retains its editing draft', async ({ page }) => {
  await installProviderDirectoryHarness(page);
  await page.route('**/api/admin/provider-connections/model_ready', async (route) => {
    if (route.request().method() !== 'PATCH') { await route.fallback(); return; }
    await route.fulfill({ status: 404, json: buildAdminApiErrorEnvelope('internal diagnostic', 'provider_connection.not_found') });
  });
  await page.goto('/admin/ai-resources');
  await page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('textbox', { name: /Display name|显示名称/ }).fill('Edited name');
  await dialog.getByRole('button', { name: /Save supplier|保存供应商/ }).click();
  await expect(dialog.getByRole('alert')).toContainText(/no longer exists|供应商已不存在/);
  await expect(dialog.getByRole('alert')).toContainText(/refresh|刷新/);
  await expect(dialog.getByRole('textbox', { name: /Display name|显示名称/ })).toHaveValue('Edited name');
});


test('historical model visibility is a browser preference and survives reopening and refresh without saving the supplier', async ({ page }) => {
  await installProviderDirectoryHarness(page);
  let writes = 0;
  await page.route('**/api/admin/provider-connections/model_ready', async route => {
    if (route.request().method() === 'PATCH') writes += 1;
    await route.fallback();
  });
  await page.goto('/admin/ai-resources');
  const openReferences = async () => {
    await page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /^Configure$|^配置$/ }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByRole('tab', { name: /Reference information|参考资料/ }).click();
    await dialog.locator('[data-ui="model-reference-browse"] > summary').click();
    return dialog;
  };
  let dialog = await openReferences();
  const preference = () => page.getByRole('checkbox', { name: /Show historical|显示历史/ });
  await expect(preference()).not.toBeChecked();
  await preference().check();
  await expect(dialog.getByRole('button', { name: /Save supplier|保存供应商/ })).toHaveCount(0);
  await dialog.locator('[data-ui="model-reference-browse"]').getByRole('textbox').press('Enter');
  await expect(dialog).toBeVisible();
  expect(writes).toBe(0);
  await dialog.getByRole('button', { name: /^Manage models$|^管理模型$/ }).click();
  await expect(dialog.getByRole('button', { name: /Save supplier|保存供应商/ })).toBeEnabled();
  expect(writes).toBe(0);
  await dialog.getByRole('tab', { name: /Reference information|参考资料/ }).click();
  await dialog.getByRole('button', { name: /^Cancel$|^取消$/ }).click();
  dialog = await openReferences();
  await expect(preference()).toBeChecked();
  await dialog.getByRole('button', { name: /^Cancel$|^取消$/ }).click();
  await page.reload();
  dialog = await openReferences();
  await expect(preference()).toBeChecked();
  await preference().uncheck();
  await dialog.getByRole('button', { name: /^Cancel$|^取消$/ }).click();
  await page.reload();
  await openReferences();
  await expect(preference()).not.toBeChecked();
  expect(writes).toBe(0);
});


test('model switches and direct tools fit the narrow PC preview in dark mode', async ({ page }, testInfo) => {
  await installProviderDirectoryHarness(page);
  await page.setViewportSize({ width: 1056, height: 733 });
  await page.goto('/admin/ai-resources');
  await page.getByRole('button', { name: /Toggle theme|切换主题/i }).click();
  await expect(page.locator('html')).toHaveClass(/dark/);
  await page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /^Configure$|^配置$/i }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('tab', { name: /Model management|模型管理/i }).click();
  await expect(dialog.getByRole('switch', { checked: true })).toHaveCount(2);
  await expect(dialog.locator('[data-ui="manual-model-add"]')).toBeHidden();
  const directory = dialog.locator('[data-ui="model-visibility-directory"]');
  const box = await directory.boundingBox();
  expect(box!.height).toBeGreaterThan(200);
  expect(box!.x + box!.width).toBeLessThanOrEqual(1056);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(1056);
  const save = await dialog.getByRole('button', { name: /Save supplier|保存供应商/i }).boundingBox();
  expect(save!.y + save!.height).toBeLessThanOrEqual(733);
  await page.screenshot({ path: testInfo.outputPath('models-dark-1056.png'), animations: 'disabled' });
  await expect(dialog.locator('[data-ui="model-maintenance-table"]')).toBeVisible();
  await dialog.getByRole('tab', { name: /Reference information|参考资料/i }).click();
  await expect(dialog.locator('[data-ui="model-reference-panel"]')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(1056);
  await page.screenshot({ path: testInfo.outputPath('references-dark-1056.png'), animations: 'disabled' });
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
});

test('supplier model names hide only the system namespace and expose saved model impact', async ({ page }, testInfo) => {
  await installProviderDirectoryHarness(page);
  const supplier = {
    ...connections[1], connection_id: 'deepseek', provider_id: 'deepseek', display_name: 'DeepSeek',
    model_ids: ['deepseek-v4-flash', 'deepseek-v4-pro'],
    model_usage_references: [{ model_id: 'deepseek/deepseek-v4-pro', profile_id: 'cloud.text-model-source', role: 'primary' }, { model_id: 'deepseek/already-disabled', profile_id: 'vision.default', role: 'primary' }],
    metadata: { model_catalog_preview: {
      provider_id: 'deepseek', model_count: 2, model_ids: ['deepseek/deepseek-flash', 'deepseek/deepseek-v4-pro'],
      models: [
        { model_id: 'deepseek/deepseek-flash', upstream_model_id: 'deepseek-flash', feature: 'vision', runtime_supported: true },
        { model_id: 'deepseek/deepseek-v4-pro', upstream_model_id: 'deepseek-v4-pro', feature: 'text', runtime_supported: true },
      ],
    } },
  };
  await page.route('**/api/admin/ai-resources', route => route.fulfill({ json: buildAdminApiEnvelope({ surface: 'admin_ai_resources', connections: [supplier], capabilities: [], capability_matrix: [], runtime_resolution: [], feature_model_usage: [], runtime_profiles: [] }) }));
  await page.setViewportSize({ width: 1056, height: 900 });
  await page.goto('/admin/ai-resources');
  await page.getByRole('button', { name: /^Configure$|^配置$/ }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('tab', { name: /Model management|模型管理/ }).click();
  await expect(dialog.getByRole('alert')).toHaveCount(0);
  const flash = dialog.getByRole('row').filter({ hasText: 'deepseek-flash' });
  await expect(flash.getByText('deepseek-flash', { exact: true })).toBeVisible();
  await expect(flash.getByText(/^(Text · vision|文本 · 视觉)$/i).first()).toBeVisible();
  await expect(flash.getByText(/^(Account returned|账户返回)$/)).toBeVisible();
  const internalId = flash.getByText(/^(Internal ID|内部 ID): deepseek\/deepseek-flash$/);
  await expect(internalId).toBeAttached();
  await expect(internalId).toBeHidden();
  await flash.locator('summary').click();
  await expect(internalId).toBeVisible();
  const old = dialog.getByRole('row').filter({ hasText: 'deepseek-v4-flash' });
  await expect(old).toContainText(/Saved; not returned|已保存，目录未返回/);
  const pro = dialog.getByRole('row').filter({ hasText: 'deepseek-v4-pro' });
  await expect(pro.getByRole('link')).toBeVisible();
  await pro.getByRole('switch').uncheck();
  await expect(dialog.getByRole('alert')).toContainText(/unavailable|无法再使用/);
  await expect(dialog.getByRole('button', { name: /Save supplier|保存供应商/ })).toBeInViewport();
  await testInfo.attach('supplier-identity-narrow-pc', { body: await page.screenshot({ path: testInfo.outputPath('supplier-identity-narrow-pc.png') }), contentType: 'image/png' });
  await dialog.getByRole('button', { name: /^Cancel$|^取消$/ }).click();
});


test('unsupported gateway can be disabled without changing its original identity', async ({ page }, testInfo) => {
  const legacy = {
    ...connections[1], kind: 'vllm', provider_id: 'qwen-local', display_name: 'Local model',
    source_role: 'diagnostic_source', config: { secretless: true, model_ids: ['local'] },
    model_ids: ['local'], enabled: true, status: 'unsupported',
  };
  await installProviderDirectoryHarness(page, { connections: [legacy] });
  await page.route('**/api/admin/ai-resources', route => route.fulfill({ json: buildAdminApiEnvelope({ connections: [legacy] }) }));
  let submitted: Record<string, unknown> | undefined;
  await page.route('**/api/admin/provider-connections/model_ready', async route => {
    submitted = route.request().postDataJSON();
    await route.fulfill({ json: buildAdminApiEnvelope({ connection_id: 'model_ready' }) });
  });
  await page.goto('/admin/ai-resources');
  await expect(page.getByRole('button', { name: /Add model supplier|添加模型供应商/ })).toBeDisabled();
  await expect(page.getByText(/No model suppliers are available|服务端未提供可新增/)).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('supplier-no-presets.png') });
  await page.getByRole('button', { name: /^Configure$|^配置$/ }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByText(/This provider or address|不再支持此供应商或地址/)).toBeVisible();
  await dialog.locator('[data-configuration-row="runtime-enabled"] input').uncheck();
  await expect(dialog.locator('[data-configuration-row="provider-type"]')).toContainText('vLLM');
  await expect(dialog.locator('[data-configuration-row="base-url"]')).toContainText(legacy.base_url);
  await expect(dialog.locator('[data-ui="advanced-runtime-settings-trigger"]')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('supplier-existing-vllm-1440.png') });
  await dialog.getByRole('button', { name: /Save supplier|保存供应商/ }).click();
  await expect(dialog).toHaveCount(0);
  expect(submitted).toMatchObject({
    kind: 'vllm', provider_id: 'qwen-local', base_url: legacy.base_url, enabled: false, source_role: 'diagnostic_source',
    config: { secretless: true, model_ids: ['local'] },
  });
  expect(submitted).not.toHaveProperty('credential');
  expect(submitted?.metadata).not.toHaveProperty('provider_preset');
});

test('supported custom settings preserve draft and focus', async ({ page }) => {
  const custom = {
    ...connections[1], provider_id: 'deepseek', base_url: modelPresets[0].base_url,
    metadata: { provider_preset: 'custom' },
  };
  await installProviderDirectoryHarness(page, { connections: [custom] });
  await page.goto('/admin/ai-resources');
  await page.getByRole('button', { name: /^Configure$|^配置$/ }).click();
  const dialog = page.getByRole('dialog');
  const advanced = dialog.getByRole('button', { name: /Edit advanced settings|编辑高级设置/ });
  await advanced.click();
  await expect(dialog.locator('.admin-workbench-dialog-compact')).toHaveCSS('max-width', '960px');
  await expect(dialog.getByText('deepseek', { exact: true })).toBeVisible();
  await dialog.getByLabel(/Capabilities|能力/).fill('text_generation, embedding');
  await dialog.getByRole('button', { name: /Back to connection settings|返回连接设置/ }).click();
  await expect(advanced).toBeFocused();
  await advanced.click();
  await expect(dialog.getByLabel(/Capabilities|能力/)).toHaveValue('text_generation, embedding');
  await page.keyboard.press('Escape');
  await expect(advanced).toBeFocused();
});

test('supplier presets never preselect model IDs', async ({ page }) => {
  await installProviderDirectoryHarness(page);
  await page.goto('/admin/ai-resources');
  await page.getByRole('button', { name: /Add model supplier|添加模型供应商/ }).click();
  const dialog = page.getByRole('dialog');
  const connectionTab = dialog.getByRole('tab', { name: /Connection settings|连接设置/ });
  const modelsTab = dialog.getByRole('tab', { name: /Model management|模型管理/ });
  const preset = dialog.getByLabel(/Provider type|服务商类型/);
  const ids = await preset.locator('option').evaluateAll(options => options.map(option => (option as HTMLOptionElement).value));
  expect(ids).toEqual(modelPresets.map(preset => preset.id));
  for (const id of ids) {
    await connectionTab.click();
    await preset.selectOption(id);
    await expect(dialog.locator('[data-configuration-row="base-url"]')).toContainText(modelPresets.find(p => p.id === id)!.base_url);
    await modelsTab.click();
    await expect(dialog).toContainText(/Enabled 0 · Account catalog 0|已启用 0 · 账户目录 0/);
    await expect(dialog.getByRole('switch', { checked: true })).toHaveCount(0);
    await expect(dialog.locator('[data-ui="manual-model-add"]')).toHaveCount(0);
  }
});

for (const width of [1056, 1440]) {
  test(`exact-model test preserves supplier draft and supports failure retry at PC ${width}`, async ({ page }, testInfo) => {
    await page.addInitScript(value => localStorage.setItem('locale', value), width === 1056 ? 'zh-CN' : 'en');
    await page.setViewportSize({ width, height: width === 1440 ? 1050 : 733 });
    await installProviderDirectoryHarness(page);
    let patches = 0;
    const calls: Array<Record<string, unknown>> = [];
    await page.route('**/api/admin/provider-connections/model_ready', async route => {
      if (route.request().method() === 'PATCH') patches += 1;
      await route.fallback();
    });
    await page.route('**/api/admin/provider-connections/preview-catalog', route => route.fulfill({ json: buildAdminApiEnvelope({
      provider_id: 'openai', model_count: 3, model_ids: ['gpt-5.5', 'new-unsaved', 'gpt-5.4-mini'],
      models: [
        { model_id: 'gpt-5.5', feature: 'text', capability_tags: ['text', 'vision'] },
        { model_id: 'new-unsaved', feature: 'text', capability_tags: ['text'] },
        { model_id: 'gpt-5.4-mini', feature: 'vision', capability_tags: ['vision'] },
      ].map(model => ({ ...model, status: 'available', runtime_supported: true, is_deprecated: false })),
    }) }));
    await page.route('**/api/admin/provider-connections/model_ready/model-tests', async route => {
      calls.push(route.request().postDataJSON());
      if (calls.length === 1) return route.fulfill({ status: 502, json: buildAdminApiErrorEnvelope('private upstream details', 'model_test.failed') });
      if (calls.length === 2) return route.fulfill({ status: 409, json: buildAdminApiErrorEnvelope('blocked', 'model_test.native_pricing_unavailable', { test_id: 'test_blocked' }) });
      if (calls.length === 3) return route.fulfill({ status: 502, json: buildAdminApiErrorEnvelope('blocked', 'provider.budget_exceeded') });
      await route.fulfill({ json: buildAdminApiEnvelope({ test_id: 'model_test_browser', provider_id: 'openai', model_id: 'gpt-5.5', output_text: '**A clear model answer**\n\n- First\n- Second\n\n```js\nconst answer = 42;\n```\n\n| Input | Output |\n| - | - |\n| 18 | 8 |\n\n![tracking](https://tracker.invalid/pixel)\n\n[unsafe](javascript:alert%281%29)\n\n<script>window.injected = true</script>', latency_ms: 1234, tokens_in: 18, tokens_out: 8, finish_reason: 'stop' }) });
    });
    await page.goto('/admin/ai-resources');
    await page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /^Configure$|^配置$/ }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByLabel(/^Display name$|^显示名称$/).fill('Retained draft');
    await dialog.getByRole('tab', { name: /Model management|模型管理/ }).click();
    await dialog.locator('[data-ui="model-sync-primary"]').click();
    const vision = dialog.getByRole('row').filter({ hasText: 'gpt-5.4-mini' });
    await vision.locator('summary').click();
    await expect(vision.getByRole('button', { name: /^Test |^测试 / })).toHaveCount(0);
    await vision.locator('summary').click();
    const unsaved = dialog.getByRole('row').filter({ hasText: 'new-unsaved' });
    await unsaved.getByRole('switch').click();
    await expect(unsaved.getByRole('button', { name: /^Test |^测试 / })).toHaveCount(0);
    await dialog.getByRole('row').filter({ hasText: 'gpt-5.5' }).locator('[data-ui="model-reference-details"] > summary').click();
    await dialog.getByRole('button', { name: /^Test gpt-5.5$|^测试 gpt-5.5$/ }).click();
    await expect(page.getByRole('dialog')).toHaveCount(1);
    await expect(dialog.getByRole('heading', { name: /^Model test$|^模型测试$/ })).toBeVisible();
    await expect(dialog.locator('select, input[type="file"]')).toHaveCount(0);
    await expect(dialog).toContainText(/verified Responses text route, CNY pricing and a CNY budget|已验证的 Responses 文本线路，需配置人民币报价和预算/);
    await expect(dialog.getByLabel(/^Test input$|^测试输入$/)).toHaveAttribute('maxlength', '4000');
    await dialog.getByLabel(/^Test input$|^测试输入$/).fill('Keep my input after failure');
    const run = dialog.getByRole('button', { name: /^Run test$|^开始测试$/ });
    await expect(run).toBeInViewport();
    await run.click();
    await expect(dialog.getByRole('alert')).toBeVisible();
    await expect(dialog.getByRole('alert')).not.toContainText('private upstream details');
    await expect(dialog.getByLabel(/^Test input$|^测试输入$/)).toHaveValue('Keep my input after failure');
    await run.click();
    await expect(dialog.getByRole('alert')).toContainText(/No request was sent|未向供应商发送请求/);
    await expect(dialog).toContainText('test_blocked');
    await run.click();
    await expect(dialog.getByRole('alert')).toContainText(/daily and monthly limits|日限额和月限额/);
    await expect(dialog.getByLabel(/^Test input$|^测试输入$/)).toHaveValue('Keep my input after failure');
    await page.screenshot({ path: testInfo.outputPath(`model-test-budget-${width}.png`) });
    await run.click();
    const output = dialog.locator('[data-ui="model-test-output"]');
    await expect(output.locator('strong')).toHaveText('A clear model answer');
    await expect(output.locator('li')).toHaveCount(2);
    await expect(output.locator('pre code')).toContainText('const answer = 42');
    await expect(output.locator('table')).toBeVisible();
    await expect(output.locator('img, script, a')).toHaveCount(0);
    await expect(dialog.locator('[data-ui="model-test-cost"]')).toHaveCount(0);
    await expect(dialog).not.toContainText(/Cost basis|费用依据|models\.dev|supplier’s bill|供应商账单/);
    expect(await output.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
    await expect(dialog).toContainText('model_test_browser');
    await expect(run).toBeInViewport();
    expect(calls).toHaveLength(4);
    for (const call of calls) expect(call).toEqual({ model_id: 'gpt-5.5', capability: 'text', prompt: 'Keep my input after failure' });
    expect(patches).toBe(0);
    const rect = await dialog.boundingBox();
    expect(rect?.x).toBeGreaterThanOrEqual(0);
    expect((rect?.x || 0) + (rect?.width || 0)).toBeLessThanOrEqual(width);
    const screenshotPath = testInfo.outputPath(`model-test-PC-${width}.png`);
    await page.screenshot({ path: screenshotPath });
    await testInfo.attach(`model-test-PC-${width}`, { path: screenshotPath, contentType: 'image/png' });
    await dialog.getByLabel(/^Test input$|^测试输入$/).fill('   ');
    await expect(run).toBeDisabled();
    await expect(dialog.locator('[data-ui="model-test-output"]')).toHaveCount(0);
    await page.keyboard.press('Escape');
    await expect(dialog.getByRole('tab', { name: /Model management|模型管理/ })).toBeVisible();
    await dialog.getByRole('tab', { name: /Connection settings|连接设置/ }).click();
    await expect(dialog.getByLabel(/^Display name$|^显示名称$/)).toHaveValue('Retained draft');
    expect(patches).toBe(0);
  });
}

test('provider workspace tabs expose panels and support roving keyboard navigation', async ({ page }) => {
  await installProviderDirectoryHarness(page);
  await page.goto('/admin/ai-resources');
  await page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /Configure|配置/ }).click();
  const dialog = page.getByRole('dialog');
  const connection = dialog.getByRole('tab', { name: /Connection settings|连接设置/ });
  const models = dialog.getByRole('tab', { name: /Model management|模型管理/ });
  const references = dialog.getByRole('tab', { name: /Reference information|参考资料/ });
  await connection.focus();
  await connection.press('ArrowRight');
  await expect(models).toBeFocused();
  await expect(models).toHaveAttribute('tabindex', '0');
  await expect(connection).toHaveAttribute('tabindex', '-1');
  await expect(dialog.getByRole('tabpanel')).toHaveAttribute('id', 'provider-panel-models');
  await models.press('End');
  await expect(references).toBeFocused();
  await expect(dialog.getByRole('tabpanel')).toHaveAttribute('aria-labelledby', 'provider-tab-references');
  await references.press('ArrowRight');
  await expect(connection).toBeFocused();
  await expect(connection).toHaveAttribute('aria-selected', 'true');
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
});

// Audit M01–M07: writes and provider calls are intercepted; no shared configuration changes.
async function openReadySupplier(page: Page) {
  await page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  return page.getByRole('dialog');
}

for (const width of [1440, 1056]) {
  test(`M01 saved supplier keeps failed readback stale and retries GET only at ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 1050 });
    await installProviderDirectoryHarness(page);
    const rows = structuredClone(connections);
    let writes = 0;
    let tests = 0;
    let unreadable = false;
    await page.route('**/api/admin/ai-resources', route => route.fulfill(unreadable
      ? { status: 503, json: buildAdminApiErrorEnvelope('directory temporarily unavailable') }
      : { json: buildAdminApiEnvelope({ connections: rows }) }));
    await page.route('**/api/admin/provider-connections/model_ready', async route => {
      writes += 1;
      rows[1].display_name = route.request().postDataJSON().display_name;
      unreadable = true;
      await route.fulfill({ json: buildAdminApiEnvelope({ connection_id: 'model_ready' }) });
    });
    await page.route('**/api/admin/provider-connections/model_ready/test', async route => {
      tests += 1;
      await route.fulfill({ json: buildAdminApiEnvelope({ connection_id: 'model_ready', ok: true }) });
    });
    await page.goto('/admin/ai-resources');
    const dialog = await openReadySupplier(page);
    await dialog.getByLabel(/Display name|显示名称/).fill('Saved readback name');
    await dialog.getByRole('button', { name: /Save supplier|保存供应商/ }).click();
    const stale = page.locator('[data-ui="supplier-directory-stale"]');
    await expect(dialog).toHaveCount(0);
    await expect(stale).toContainText(/Supplier saved;.*could not be confirmed|供应商已保存，目录回读尚未确认/);
    await expect(page.getByRole('button', { name: /Add model supplier|添加模型供应商/ })).toBeDisabled();
    await expect(page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /^Configure$|^配置$/ })).toBeDisabled();
    await expect(page.locator('[data-ui="backoffice-page-header"]').getByText('—', { exact: true })).toHaveCount(2);
    await page.screenshot({ path: testInfo.outputPath(`supplier-readback-stale-${width}.png`) });
    unreadable = false;
    await stale.getByRole('button', { name: /Retry directory read|重试读取目录/ }).click();
    await expect(stale).toHaveCount(0);
    await expect(page.locator('[data-connection-id="model_ready"]')).toContainText('Saved readback name');
    expect({ writes, tests }).toEqual({ writes: 1, tests: 1 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  });
}

test('M02 saving locks the supplier draft until the submitted result is confirmed', async ({ page }, testInfo) => {
  await installProviderDirectoryHarness(page);
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  let submitted: Record<string, unknown> | undefined;
  const rows = structuredClone(connections);
  await page.route('**/api/admin/ai-resources', route => route.fulfill({ json: buildAdminApiEnvelope({ connections: rows }) }));
  await page.route('**/api/admin/provider-connections/model_ready', async route => {
    submitted = route.request().postDataJSON();
    await gate;
    rows[1].display_name = String(submitted!.display_name);
    await route.fulfill({ json: buildAdminApiEnvelope({ connection_id: 'model_ready' }) });
  });
  await page.goto('/admin/ai-resources');
  const dialog = await openReadySupplier(page);
  const name = dialog.getByLabel(/Display name|显示名称/);
  await name.fill('Submitted name');
  await dialog.getByRole('button', { name: /Save supplier|保存供应商/ }).click();
  await expect.poll(() => submitted?.display_name).toBe('Submitted name');
  await expect(name).toBeDisabled();
  await expect(dialog.getByRole('checkbox')).toBeDisabled();
  await expect(dialog.getByRole('tab', { name: /Model management|模型管理/ })).toBeDisabled();
  await expect(dialog.getByRole('button', { name: /^Close$|^关闭$/ })).toBeDisabled();
  await page.screenshot({ path: testInfo.outputPath('supplier-save-locked.png') });
  release();
  await expect(dialog).toHaveCount(0);
  await page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  await expect(page.getByRole('dialog').getByLabel(/Display name|显示名称/)).toHaveValue('Submitted name');
});

test('existing supplier fetches account models without sending an empty key or saving the supplier', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1056, height: 850 });
  await installProviderDirectoryHarness(page);
  await page.route('**/api/admin/model-references?**', (route) => route.fulfill({ json: buildAdminApiEnvelope({
    items: [], total: 0, source_summary: [{ source_id: 'models.dev', status: 'active', last_synced_at: new Date().toISOString() }],
  }) }));
  let requestBody: Record<string, unknown> | undefined;
  let supplierWrites = 0;
  await page.route('**/api/admin/provider-connections/model_ready', (route) => {
    supplierWrites += 1;
    return route.fulfill({ status: 500, json: buildAdminApiErrorEnvelope('Unexpected supplier write') });
  });
  await page.route('**/api/admin/provider-connections/preview-catalog', (route) => {
    requestBody = route.request().postDataJSON();
    if (Object.hasOwn(requestBody!, 'credential')) {
      return route.fulfill({ status: 400, json: buildAdminApiErrorEnvelope('No credential supplied', 'provider_connection.preview_credential_required') });
    }
    const modelIds = ['gpt-5.5', 'gpt-5.4-mini', 'fixture-new-account-model'];
    return route.fulfill({ json: buildAdminApiEnvelope({
      provider_id: 'openai', model_count: modelIds.length, model_ids: modelIds,
      models: modelIds.map(model_id => ({ model_id, family: 'text', feature: 'text', status: 'active', verified: true, runtime_supported: true })),
    }) });
  });
  await page.goto('/admin/ai-resources');
  const dialog = await openReadySupplier(page);
  await dialog.getByRole('tab', { name: /Model management|模型管理/ }).click();
  await dialog.getByRole('button', { name: /Get account models|获取账户模型/ }).click();
  await expect(dialog).toContainText(/Fetched 3 account models|已获取 3 个账户型号/);
  await expect(dialog).toContainText(/Enabled 2.*Account catalog 3|已启用 2.*账户目录 3/);
  expect(requestBody).toMatchObject({ connection_id: 'model_ready', base_url: connections[1].base_url });
  expect(requestBody).not.toHaveProperty('credential');
  expect(supplierWrites).toBe(0);
  await expect(dialog.getByRole('alert')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('supplier-saved-credential-preview-1056.png'), animations: 'disabled' });
});

test('a saved address stays locked and a fresh supplier cannot reuse its key', async ({ page }) => {
  await installProviderDirectoryHarness(page);
  let previews = 0;
  await page.route('**/api/admin/provider-connections/preview-catalog', (route) => {
    previews += 1;
    return route.fulfill({ status: 500 });
  });
  await page.goto('/admin/ai-resources');
  const dialog = await openReadySupplier(page);
  await expect(dialog.locator('[data-configuration-row="base-url"] input')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: /Add model supplier|添加模型供应商/ }).click();
  await dialog.getByRole('tab', { name: /Model management|模型管理/ }).click();
  await dialog.getByRole('button', { name: /Enter API Key first|先填写 API Key/ }).click();
  await expect(dialog.getByRole('tab', { name: /Connection settings|连接设置/ })).toHaveAttribute('aria-selected', 'true');
  expect(previews).toBe(0);
});

for (const outcome of ['success', 'failure', 'credential-change'] as const) {
  test(`M03 late catalog ${outcome} stays bound to its originating draft`, async ({ page }) => {
    await installProviderDirectoryHarness(page);
    let release!: () => void;
    const gate = new Promise<void>(resolve => { release = resolve; });
    let requested = false;
    await page.route('**/api/admin/provider-connections/preview-catalog', async route => {
      requested = true;
      await gate;
      await route.fulfill(outcome === 'failure'
        ? { status: 503, json: buildAdminApiErrorEnvelope('obsolete catalog failure') }
        : { json: buildAdminApiEnvelope({ provider_id: 'openai', model_count: 1, model_ids: ['old-supplier-only'], models: [{ model_id: 'old-supplier-only', verified: true }] }) });
    });
    await page.goto('/admin/ai-resources');
    let dialog = await openReadySupplier(page);
    await dialog.getByRole('tab', { name: /Model management|模型管理/ }).click();
    await dialog.locator('[data-ui="model-sync-primary"]').click();
    await expect.poll(() => requested).toBe(true);
    if (outcome === 'credential-change') {
      await dialog.getByRole('tab', { name: /Connection settings|连接设置/ }).click();
      await dialog.getByRole('button', { name: /Replace credential|替换凭据|更换 Key/ }).click();
      await dialog.getByLabel(/API Key|Credential|凭据/).fill('fixture-replacement');
      await dialog.getByRole('tab', { name: /Model management|模型管理/ }).click();
    } else {
      await page.keyboard.press('Escape');
      await page.getByRole('button', { name: /Add model supplier|添加模型供应商/ }).click();
      dialog = page.getByRole('dialog');
      await dialog.getByRole('tab', { name: /Model management|模型管理/ }).click();
    }
    const response = page.waitForResponse('**/api/admin/provider-connections/preview-catalog');
    release();
    await (await response).finished();
    await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
    await expect(dialog).not.toContainText('old-supplier-only');
    await expect(dialog).not.toContainText(/Fetched 1 account|已获取 1 个账户模型/);
    await expect(dialog.locator('[role="alert"]')).toHaveCount(0);
    await expect(dialog.locator('[data-ui="model-sync-primary"]')).toBeEnabled();
  });
}

test('M04 supplier draft survives cancelled back navigation and only discards after confirmation', async ({ page }, testInfo) => {
  await installProviderDirectoryHarness(page);
  await page.goto('/admin');
  await page.locator('a[href="/admin/ai-resources"]').first().click();
  const dialog = await openReadySupplier(page);
  // Opening the supplier replaces the current URL asynchronously.
  const focusedSupplierUrl = /\/admin\/ai-resources\?focus=model_ready$/;
  await expect(page).toHaveURL(focusedSupplierUrl);
  await dialog.getByLabel(/Display name|显示名称/).fill('Unsaved supplier draft');
  await page.evaluate(() => window.history.back());
  const confirm = page.getByRole('dialog', { name: /Leave with unsaved changes|放弃未保存/ });
  await expect(confirm).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('supplier-leave-confirmation.png') });
  await page.keyboard.press('Escape');
  await expect(confirm).toBeHidden();
  await expect(dialog.getByLabel(/Display name|显示名称/)).toHaveValue('Unsaved supplier draft');
  await expect(page).toHaveURL(focusedSupplierUrl);
  await page.evaluate(() => window.history.back());
  await confirm.getByRole('button', { name: /Discard and leave|放弃并离开/ }).click();
  await expect(page).toHaveURL(/\/admin$/);
  await page.locator('a[href="/admin/ai-resources"]').first().click();
  await openReadySupplier(page);
  await expect(dialog.getByLabel(/Display name|显示名称/)).toHaveValue('MQZJ');
  await dialog.getByLabel(/Display name|显示名称/).fill('Refresh guard draft');
  let unloadPrompted = false;
  page.on('dialog', async event => { unloadPrompted = event.type() === 'beforeunload'; await event.dismiss(); });
  // A dismissed reload has no load event; bound Playwright's navigation wait.
  await page.reload({ timeout: 3000 }).catch(() => undefined);
  expect(unloadPrompted).toBe(true);
  await expect(dialog.getByLabel(/Display name|显示名称/)).toHaveValue('Refresh guard draft');
});

for (const readback of ['available', 'unavailable'] as const) {
  test(`M05 failed test refreshes persisted status with ${readback} readback`, async ({ page }, testInfo) => {
    const rows = structuredClone(connections);
    let tested = false;
    await installProviderDirectoryHarness(page, { connections: rows });
    await page.route('**/api/admin/ai-resources', async route => {
      if (tested && readback === 'unavailable') {
        await route.fulfill({ status: 503, json: buildAdminApiErrorEnvelope('directory unavailable after test') });
      } else await route.fulfill({ json: buildAdminApiEnvelope({ connections: rows }) });
    });
    await page.route('**/api/admin/provider-connections/model_ready/test', async route => {
      tested = true;
      Object.assign(rows[1], { status: 'ready', catalog_handoff: { state: 'synced', configurable_model_count: 1 }, verification_status: 'failed', attention_required: true, attention_reasons: ['last_test_failed'] });
      await route.fulfill({ json: buildAdminApiErrorEnvelope('provider connection catalog request failed', 'provider_connection.upstream_error', {
        connection_id: 'model_ready', provider_id: 'openai', kind: 'openai_compatible', ok: false,
        stage: 'catalog_fetch', error_code: 'provider_connection.upstream_error', message: 'catalog request failed',
        receipt: { event_kind: 'provider_connection.test', outcome: 'failed', scope_id: 'model_ready' },
      }) });
    });
    await page.goto('/admin/ai-resources');
    const row = page.locator('[data-connection-id="model_ready"]');
    await row.getByRole('button', { name: /More actions|更多操作/ }).click();
    await page.getByRole('menuitem', { name: /^Test$|^测试$/ }).click();
    await expect(page.locator('[data-feedback-for="model_ready"]').getByRole('alert')).toContainText(/upstream|供应商返回异常/);
    if (readback === 'available') {
      await expect(row).toContainText(/Last verification failed|上次验证失败/);
      await expect(row).not.toContainText(/Account catalog fetched|目录已获取|Catalog sync failed|目录同步失败/);
      await expect(row.getByRole('button', { name: /Retry test|重试测试|重新测试/ })).toBeVisible();
    } else {
      await expect(page.locator('[data-ui="supplier-directory-stale"]')).toContainText(/unknown|当前状态未知/);
      await expect(row.getByRole('button', { name: /^Configure$|^配置$/ })).toBeDisabled();
    }
    await page.screenshot({ path: testInfo.outputPath(`supplier-test-failure-${readback}.png`) });
    await expect(page.getByRole('button', { name: /Latest operation|最近操作/ })).toBeVisible();
  });
}

test('M06 saving a disabled supplier skips automatic testing and catalog retries', async ({ page }) => {
  const rows = structuredClone(connections);
  await installProviderDirectoryHarness(page, { connections: rows });
  let tests = 0;
  await page.route('**/api/admin/provider-connections/model_ready/test', async route => { tests += 1; await route.fallback(); });
  await page.route('**/api/admin/provider-connections/model_ready', async route => {
    expect(route.request().postDataJSON().enabled).toBe(false);
    Object.assign(rows[1], { enabled: false, status: 'disabled' });
    await route.fulfill({ json: buildAdminApiEnvelope({ connection_id: 'model_ready' }) });
  });
  await page.goto('/admin/ai-resources');
  const dialog = await openReadySupplier(page);
  await dialog.getByRole('checkbox').uncheck();
  await dialog.getByRole('button', { name: /Save supplier|保存供应商/ }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.locator('[data-ui="supplier-next-step"]')).toContainText(/saved and disabled|已保存并停用/);
  await expect(page.getByRole('button', { name: /Retry catalog sync|重试目录同步/ })).toHaveCount(0);
  expect(tests).toBe(0);
});

test('M07 malformed directory fails visibly instead of becoming an empty healthy directory', async ({ page }, testInfo) => {
  await installProviderDirectoryHarness(page);
  let malformed = true;
  await page.route('**/api/admin/ai-resources', route => route.fulfill({ json: buildAdminApiEnvelope({ connections: malformed ? 'invalid' : [], model_presets: [modelPresets[1]] }) }));
  await page.goto('/admin/ai-resources');
  await expect(page.locator('main').getByRole('alert')).toContainText(/Failed to load|加载供应商管理失败/);
  await expect(page.getByRole('button', { name: /Add model supplier|添加模型供应商/ })).toHaveCount(0);
  await expect(page.locator('[data-ui="model-supplier-table"]')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('supplier-malformed-directory.png') });
  malformed = false;
  await page.getByRole('button', { name: /Retry|重试/ }).click();
  await page.getByRole('button', { name: /Add model supplier|添加模型供应商/ }).click();
  const preset = page.getByLabel(/Provider type|服务商类型/);
  await expect(preset).toHaveValue('qwen');
  await expect(preset.locator('option')).toHaveCount(1);
});

for (const locale of ['en', 'zh'] as const) {
  test(`supplier unified model capabilities retain saved choices in ${locale}`, async ({ page }, testInfo) => {
    const browserEvidence = observeAdminBrowserEvidence(page);
    await page.addInitScript(value => localStorage.setItem('locale', value), locale);
    await page.setViewportSize({ width: 1440, height: 1050 });
    const modelId = 'gpt-image-2.5-flare';
    const declaration = { supported: true };
    const preview = {
      provider_id: 'openai', display_name: 'MQZJ', adapter_type: 'openai',
      model_count: 1, model_ids: [modelId], truncated: false,
      models: [{ model_id: modelId, upstream_model_id: modelId, family: 'gpt-image', feature: 'image_generation',
        status: 'available', is_deprecated: false, runtime_supported: true, verified: false,
        capability_tags: ['image_generation'], image_capability_declarations: {
          image_generation: declaration, image_editing: declaration,
        } }],
    };
    const connection = {
      ...connections[1], model_ids: [modelId],
      config: { image_response_format: 'b64_json', model_metadata_overrides: {
        [modelId]: { price_input: 5, endpoint_variants: ['image_generations', 'image_edits'], source: 'operator_previous', revision: 'v1' },
      } }, metadata: { model_catalog_preview: preview },
    };
    await installProviderDirectoryHarness(page, { connections: [connection] });
    let previewBody: Record<string, unknown> | undefined;
    await page.route('**/api/admin/provider-connections/preview-catalog', async route => {
      previewBody = route.request().postDataJSON();
      await route.fulfill({ json: buildAdminApiEnvelope(preview) });
    });
    let submitted: Record<string, unknown> | undefined;
    let saveAttempts = 0;
    await page.route('**/api/admin/provider-connections/model_ready', async route => {
      submitted = route.request().postDataJSON();
      saveAttempts += 1;
      if (saveAttempts === 1) {
        await route.fulfill({ status: 503, json: buildAdminApiErrorEnvelope('image declaration save failed', 'provider_connection.update_failed') });
        return;
      }
      await route.fulfill({ json: buildAdminApiEnvelope({ connection_id: 'model_ready' }) });
    });
    await page.goto('/admin/ai-resources?focus=model_ready&q=MQZJ');
    await expect(page.locator('[data-connection-id="model_ready"]')).toHaveAttribute('data-selected', 'true');
    const trigger = page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: /^Configure$|^配置$/ });
    await trigger.click();
    const dialog = page.getByRole('dialog');
    await dialog.getByRole('tab', { name: /Model management|模型管理/ }).click();
    const fields = dialog.locator('[data-ui="model-capability-fields"]');
    await expect(fields).toHaveCount(1);
    await expect(fields).toBeHidden();
    await dialog.locator('[data-ui="model-reference-details"] > summary').click();
    const generation = fields.getByRole('checkbox').nth(0);
    const editing = fields.getByRole('checkbox').nth(1);
    await expect(generation).toBeChecked();
    await expect(editing).toBeChecked();
    await generation.uncheck();
    const modelManagementHelp = dialog.locator('[data-ui="model-management-tab-help"]').getByRole('button');
    await modelManagementHelp.focus();
    await expect(page.getByRole('tooltip').filter({ hasText: /changes do not verify|修改不代表已验证/ })).toBeVisible();
    await modelManagementHelp.press('Tab');
    await expect(fields.getByRole('combobox')).toHaveCount(1);
    await expect(dialog.locator('[data-ui="model-filtered-enable-request"]')).toBeVisible();
    await expect(dialog.locator('[data-ui="model-filtered-enable-request"]')).toBeDisabled();
    await expect(dialog.locator('[data-ui="model-filtered-disable-request"]')).toContainText('(1)');
    await dialog.locator('[data-ui="model-sync-primary"]').click();
    await expect(generation).not.toBeChecked();
    await expect(editing).toBeChecked();
    expect((previewBody?.config as Record<string, unknown>).model_metadata_overrides).toMatchObject({
      [modelId]: { image_capabilities: { image_generation: false, image_editing: true }, price_input: 5 },
    });
    await testInfo.attach(`image-capabilities-${locale}-1440`, { body: await page.screenshot({ path: testInfo.outputPath(`capabilities-${locale}-${page.viewportSize()?.width}.png`) }), contentType: 'image/png' });
    await page.setViewportSize({ width: 1056, height: 900 });
    await expect(generation).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(1056);
    await testInfo.attach(`image-capabilities-${locale}-1056`, { body: await page.screenshot({ path: testInfo.outputPath(`capabilities-${locale}-${page.viewportSize()?.width}.png`) }), contentType: 'image/png' });
    // Closing and reopening retains the existing supplier form draft.
    await page.keyboard.press('Escape');
    await expect(dialog).toHaveCount(0);
    await trigger.click();
    await dialog.getByRole('tab', { name: /Model management|模型管理/ }).click();
    await dialog.locator('[data-ui="model-reference-details"] > summary').click();
    await expect(generation).not.toBeChecked();
    await expect(editing).toBeChecked();
    // The same editor corrects text, vision and embedding, including stale image metadata.
    const type = fields.getByRole('combobox');
    for (const feature of ['text', 'vision', 'embedding']) {
      await type.selectOption(feature);
      await expect(fields.getByRole('checkbox')).toHaveCount(0);
      await expect(type).toHaveValue(feature);
      const trial = dialog.getByRole('button', { name: /^Test gpt-image-2.5-flare$|^测试 gpt-image-2.5-flare$/ });
      if (feature === 'text') await expect(trial).toBeDisabled();
      else await expect(trial).toHaveCount(0);
    }
    await type.selectOption('image_generation');
    await expect(generation).toBeChecked();
    await expect(editing).not.toBeChecked();
    await generation.uncheck();
    await dialog.getByRole('button', { name: /Save supplier|保存供应商/ }).click();
    await expect(dialog.getByRole('alert')).toContainText(/Failed to save provider connection|保存 provider 连接失败/);
    await expect(generation).not.toBeChecked();
    await expect(editing).not.toBeChecked();
    await writeAdminVisualReceipt({
      page, testInfo, route: '/admin/ai-resources', pageModel: 'queue',
      testedStates: ['ready', 'selected', 'filtered', 'operation_error', 'dialog', 'capability-checkboxes', 'both-disabled', 'refreshed', 'dirty-reopened', 'pc-narrow'],
      pageTitle: page.locator('main h1'), workingSurface: dialog.locator('[data-ui="model-visibility-directory"]'),
      browserEvidence, expectedConsoleErrors: [/image declaration save failed/, /Failed to load resource.*503/], dataMode: 'mocked', humanAcceptance: 'pending', artifactId: `image-capabilities-${locale}`,
      routeRuleResults: [
        { id: 'single-primary-action', status: 'pass', evidence: 'supplier form retains its one save action; row disclosure adds no save' },
        { id: 'textual-status', status: 'pass', evidence: 'compact capability labels beside model; verification caveat once in toolbar' },
        { id: 'action-object-proximity', status: 'pass', evidence: 'generation and editing controls are within the model row' },
        { id: 'distinct-interaction-states', status: 'pass', evidence: 'two native checkboxes expose explicit enabled and disabled states' },
        { id: 'dialog-focus-recovery', status: 'pass', evidence: 'existing dialog Escape and reopen preserve the draft' },
        { id: 'context-stability', status: 'pass', evidence: 'catalog refresh retains choices and unrelated price override' },
      ],
      interactionResults: [{ id: 'image-capability-draft', status: 'pass', evidence: 'independent flags, both disabled, refresh and reopen checked in both languages at PC widths' }],
    });
    await dialog.getByRole('button', { name: /Save supplier|保存供应商/ }).click();
    await expect(dialog).toHaveCount(0);
    expect(submitted).not.toHaveProperty('credential');
    expect((submitted?.config as Record<string, unknown>).model_metadata_overrides).toMatchObject({
      [modelId]: { image_capabilities: { image_generation: false, image_editing: false }, price_input: 5 },
    });
  });
}

test('supplier catalog handoff survives reload and retries sync without another save', async ({ page }, testInfo) => {
  await installProviderDirectoryHarness(page);
  let synced = false;
  let count = 0;
  const connection = connections.find(item => item.connection_id === 'model_ready')!;
  await page.route('**/api/admin/ai-resources', route => route.fulfill({ json: buildAdminApiEnvelope({
    connections: [{ ...connection, verification_status: synced ? 'passed' : 'failed',
      catalog_handoff: { state: synced ? 'synced' : 'failed', configurable_model_count: synced ? 2 : 0 } }],
  }) }));
  await page.route('**/api/admin/provider-connections/model_ready/test', async route => {
    expect(route.request().method()).toBe('POST');
    expect(route.request().postDataJSON()).toEqual({ sync_catalog: true });
    synced = true;
    count += 1;
    await route.fallback();
  });
  await page.route('**/api/admin/provider-connections/model_ready', () => {
    throw new Error('Catalog recovery must not save the supplier again');
  });
  await page.setViewportSize({ width: 1056, height: 900 });
  await page.goto('/admin/ai-resources');
  await page.reload();
  const row = page.locator('[data-connection-id="model_ready"]');
  await expect(row.locator('[data-ui="supplier-catalog-handoff"]')).toContainText(/Catalog sync failed|目录同步失败/);
  await expect(row.locator('[data-ui="supplier-configurable-count"]')).toContainText('0');
  await expect(row.locator('[data-ui="supplier-configurable-count"] a')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('supplier-persistent-sync-failure-1056.png') });
  await row.getByRole('button', { name: /Sync catalog|同步目录/ }).click();
  await expect(row.locator('[data-ui="supplier-configurable-count"] a')).toHaveAttribute('href', '/admin/runtime-profiles?provider=openai');
  await expect(row.locator('[data-ui="supplier-catalog-handoff"]')).toHaveCount(0);
  expect(count).toBe(1);
});

test('exact supplier model link and last model interruption preserve the draft', async ({ page }, testInfo) => {
  const target = connections.find(item => item.connection_id === 'model_ready')!;
  await installProviderDirectoryHarness(page, { connections: [{ ...target,
    model_ids: ['gpt-5.5', 'gpt-5.5-extra'],
    metadata: { model_catalog_preview: { provider_id: 'openai', model_ids: ['gpt-5.5', 'gpt-5.5-extra'],
      model_count: 2, models: ['gpt-5.5', 'gpt-5.5-extra'].map(model_id => ({ model_id, feature: 'text', runtime_supported: true })) } },
    model_usage_references: [
      { model_id: 'gpt-5.5', profile_id: 'cloud.text-model-source', role: 'primary' },
    ],
  }] });
  const requests: Record<string, unknown>[] = [];
  await page.route('**/api/admin/provider-connections/model_ready', async route => {
    requests.push(route.request().postDataJSON());
    if (requests.length === 1) {
      await route.fulfill({ status: 409, json: buildAdminApiErrorEnvelope('candidate interruption',
        'provider_connection.last_runtime_candidate', { interrupted_profile_ids: ['cloud.text-model-source'] }) });
    } else {
      await route.fulfill({ json: buildAdminApiEnvelope({ connection_id: 'model_ready' }) });
    }
  });
  await page.setViewportSize({ width: 1440, height: 1050 });
  await page.goto('/admin/ai-resources?q=openai&supplier=openai&model=gpt-5.5');
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByPlaceholder(/model, family, provider|模型、系列、供应商/i)).toHaveValue('gpt-5.5');
  await expect(dialog.getByText('gpt-5.5-extra', { exact: true })).toHaveCount(0);
  const model = dialog.getByRole('row').filter({ hasText: 'gpt-5.5' });
  await expect(model.getByRole('link')).toHaveAttribute('href', '/admin/runtime-profiles?provider=openai&model=gpt-5.5');
  await model.getByRole('switch').uncheck();
  await dialog.getByRole('button', { name: /Save supplier|保存供应商/i }).click();
  const notice = dialog.locator('[data-ui="supplier-interrupted-usages"]');
  await expect(notice).toBeVisible();
  await expect(notice.getByRole('link')).toHaveAttribute('href', '/admin/runtime-profiles?profile=cloud.text-model-source');
  await expect(model.getByRole('switch')).not.toBeChecked();
  expect(requests[0]).not.toHaveProperty('confirm_interrupted_profile_ids');
  await page.screenshot({ path: testInfo.outputPath('supplier-runtime-interruption-1440.png') });
  const sync = page.waitForRequest('**/api/admin/provider-connections/model_ready/test');
  await notice.getByRole('button', { name: /Confirm interruption and save|确认中断并保存/ }).click();
  expect((await sync).postDataJSON()).toEqual({ sync_catalog: true });
  await expect(dialog).toBeHidden();
  expect(requests[1].confirm_interrupted_profile_ids).toEqual(['cloud.text-model-source']);
});

for (const feature of ['text', 'vision']) {
  test(`price an unverified saved Responses model without probing or resubmitting a stale write (${feature})`, async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem('locale', 'zh-CN'));
    await page.setViewportSize({ width: 1056, height: 768 });
    await installProviderDirectoryHarness(page);
    const target = { model_id: 'gpt-5.5', connection_id: 'model_ready', instance_id: 'instance', endpoint_variant: 'responses' };
    const unit = 'per_million_tokens_cny';
    let revision = 'r1';
    let reads = 0;
    let probes = 0;
    const writes: unknown[] = [];
    await page.route('**/api/admin/provider-connections/preview-catalog', route => route.fulfill({ json: buildAdminApiEnvelope({
      provider_id: 'openai', model_count: 1, model_ids: ['gpt-5.5'], models: [
        { model_id: 'gpt-5.5', feature, status: 'available', runtime_supported: true, is_deprecated: false },
      ],
    }) }));
    await page.route('**/api/admin/runtime-profiles/capability-probe', route => { probes++; return route.abort(); });
    await page.route('**/api/admin/runtime-profiles', route => {
      expect(route.request().method()).toBe('GET');
      reads++;
      const saved = revision === 'r3';
      return route.fulfill({ json: buildAdminApiEnvelope({ available_instances: { text: [], [feature]: [{
        ...target, expected_connection_updated_at: '2026-12-17T00:00:00+00:00', expected_model_revision: revision,
        text_price_cny: { unit, status: saved ? 'ready' : 'missing', rates: {
          price_input: saved ? 0 : null, price_output: saved ? 2 : null, price_cache_read: null, price_cache_write: null,
        } },
      }] } }) });
    });
    await page.route('**/api/admin/provider-connections/model_ready/text-price', route => {
      expect(route.request().method()).toBe('PUT');
      writes.push(route.request().postDataJSON());
      if (writes.length === 1) {
        revision = 'r2';
        return route.fulfill({ status: 409, json: buildAdminApiErrorEnvelope('stale', 'catalog.text_price_stale') });
      }
      revision = 'r3';
      return route.fulfill({ json: buildAdminApiEnvelope({ ...target, revision }) });
    });
    await page.goto('/admin/ai-resources');
    await page.locator('[data-connection-id="model_ready"]').getByRole('button', { name: '配置', exact: true }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByLabel('显示名称').fill('Retained draft');
    await dialog.getByRole('tab', { name: /模型管理/ }).click();
    await dialog.locator('[data-ui="model-sync-primary"]').click();
    const row = dialog.getByRole('row').filter({ hasText: 'gpt-5.5' });
    await row.locator('[data-ui="model-reference-details"] > summary').click();
    await expect(row.getByRole('button', { name: /测试 gpt-5/ })).toHaveCount(feature === 'text' ? 1 : 0);
    await row.getByRole('button', { name: '文本人民币报价' }).click();
    for (const expected_model_revision of ['r1', 'r2']) {
      await expect(dialog.getByLabel('输入价')).toHaveValue('');
      await dialog.getByLabel('输入价').fill('0');
      await dialog.getByLabel('输出价').fill('2');
      await dialog.getByRole('button', { name: '保存', exact: true }).click();
      if (expected_model_revision === 'r1') {
        await expect(dialog.getByRole('alert')).toContainText('冲突');
        await expect(dialog.getByLabel('输入价')).toHaveValue('0');
        await dialog.getByRole('button', { name: '放弃草稿并重新读取' }).click();
      } else await expect(dialog).toContainText('已保存并回查确认');
      expect(writes.at(-1)).toEqual({ model_id: 'gpt-5.5', instance_id: 'instance', endpoint_variant: 'responses',
        expected_connection_updated_at: '2026-12-17T00:00:00+00:00', expected_model_revision, unit, price_input: 0, price_output: 2 });
    }
    expect(writes).toHaveLength(2);
    expect(reads).toBeGreaterThanOrEqual(3);
    expect(probes).toBe(0);
    await page.keyboard.press('Escape');
    await dialog.getByRole('tab').first().click();
    await expect(dialog.getByLabel('显示名称')).toHaveValue('Retained draft');
  });
}
