import { test } from './helpers/critical-network-fixture';
import { expect, type Page } from '@playwright/test';
import { installAdminMocks } from './helpers/admin-operator-fixture';
import { execFileSync } from 'node:child_process';
import { writeFileSync } from 'node:fs';
import { observeAdminBrowserEvidence } from './helpers/admin-visual-receipt';

const primaryInstance = {
  instance_id: 'text.primary',
  provider_id: 'provider_text',
  provider_display_name: 'Text Provider',
  adapter_type: 'openai_compatible',
  model_id: 'text-model-v1',
  endpoint_variant: 'responses',
  region: 'global',
  health_status: 'healthy',
  weight: 100,
  capability_tags: ['text'],
  model_status: 'available',
  model_feature: 'text_generation',
  catalog_source: 'provider_api',
  upstream_status: 'current',
  capability_evidence: {},
};

const fallbackInstance = {
  ...primaryInstance,
  instance_id: 'text.backup',
  provider_id: 'provider_backup',
  provider_display_name: 'Text Backup',
  model_id: 'text-model-v2',
  weight: 90,
};

const unavailableInstance = {
  ...primaryInstance,
  instance_id: 'text.unavailable',
  provider_id: 'provider_retired',
  provider_display_name: 'Retired Provider',
  model_id: 'text-model-retired',
  health_status: 'unknown',
  model_status: 'disabled',
  weight: 0,
};

const configuredVisionCandidate = {
  ...primaryInstance,
  instance_id: 'text.configured-vision-candidate',
  provider_id: 'provider_gateway',
  provider_display_name: 'Gateway Provider',
  model_id: 'gpt-5.6-sol',
  health_status: 'unknown',
  catalog_source: 'configured_selection',
  upstream_status: 'missing_from_latest_catalog',
  capability_tags: ['text', 'configured_candidate', 'upstream_missing'],
};

const initialProfiles = [
  {
    platform_kind: 'wordpress',
    connector_id: 'wordpress_ai_connector',
    profile_id: 'route.short_text',
    group_id: 'content',
    routing_intent: 'content.short_text',
    label: 'Short text suggestions',
    description: 'Shared hosted route for short text suggestions.',
    execution_kind: 'text',
    tasks: ['text_generation', 'workspace_readonly'],
    candidate_instance_ids: ['text.primary'],
    timeout_ms: 30000,
    max_timeout_ms: 60000,
    allow_fallback: true,
    max_retries: 1,
    revision: 'rev-1',
    updated_at: '2026-07-12T08:00:00Z',
    status: 'active',
  },
  {
    platform_kind: 'wordpress',
    connector_id: 'wordpress_ai_connector',
    profile_id: 'route.classification',
    group_id: 'content',
    routing_intent: 'content.classification',
    label: 'Content classification',
    description: 'Shared hosted route for classification.',
    execution_kind: 'text',
    tasks: ['editorial_notes'],
    candidate_instance_ids: ['text.primary'],
    timeout_ms: 25000,
    max_timeout_ms: 60000,
    allow_fallback: false,
    max_retries: 0,
    revision: 'rev-2',
    updated_at: '2026-07-12T08:00:00Z',
    status: 'active',
  },
];

type CapturedWrite = {
  method: string;
  idempotencyKey: string;
  body: Record<string, unknown>;
};

function envelope(data: unknown, message = 'Hosted runtime profiles loaded') {
  return {
    status: 'ok',
    error_code: '',
    message,
    data,
    meta: { trace_id: 'trace_runtime_profiles_e2e', revision: 'm6' },
  };
}

function projection(profiles: typeof initialProfiles, receipt?: Record<string, unknown>) {
  return {
    contract_version: 'cloud-hosted-runtime-profiles.v1',
    surface: 'admin_hosted_runtime_profiles',
    projection_kind: 'hosted_runtime_profile_configuration',
    owner: 'cloud_runtime',
    platform_kind: 'wordpress',
    connector_id: 'wordpress_ai_connector',
    operation_contract_version: 'wordpress_operation.v1',
    available_instances: {
      text: [primaryInstance, fallbackInstance, unavailableInstance],
      vision: [],
      image_generation: [],
    },
    profiles,
    read_only_profiles: [{ profile_id: 'cloud.text-runtime', selection_mode: 'automatic', candidates: [primaryInstance, fallbackInstance] }],
    boundary: {
      public_runtime_accepts_raw_model_instance: false,
      results_write_posture: 'suggestion_only',
      admin_surface: 'platform_admin_only',
      direct_wordpress_write: false,
    },
    ...(receipt ? { receipt } : {}),
  };
}

type RuntimeProjection = ReturnType<typeof projection> & { unavailable_models?: unknown[] };

async function installRuntimeProfilesHarness(page: Page, options: {
  profiles?: typeof initialProfiles;
  additionalInstances?: typeof primaryInstance[];
  decorateProjection?: (result: RuntimeProjection) => void;
} = {}) {
  await installAdminMocks(page);
  const writes: CapturedWrite[] = [];
  let profiles = structuredClone(options.profiles || initialProfiles);
  const currentProjection = (receipt?: Record<string, unknown>) => {
    const result = projection(structuredClone(profiles), receipt);
    result.available_instances.text.push(...(options.additionalInstances || []));
    const text = result.profiles.find((profile) => profile.profile_id === 'cloud.text-model-source');
    if (text) {
      for (const profile of result.profiles) {
        if (profile.profile_id === 'cloud.text-runtime') {
          profile.candidate_instance_ids = [...text.candidate_instance_ids];
        }
      }
    }
    options.decorateProjection?.(result);
    return result;
  };

  await page.route('**/api/admin/service-settings**', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(envelope({
        settings: {
          media_recognition_policy: {
            setting_id: 'media_recognition_policy',
            enabled: false,
            status: 'disabled',
            config: {
              window_start: '01:00',
              window_end: '06:00',
              daily_limit: 100,
            },
          },
          platform_preferences: {
            setting_id: 'platform_preferences',
            enabled: true,
            status: 'ready',
            config: { timezone: 'Asia/Shanghai' },
          },
        },
      })),
    });
  });

  await page.route('**/api/admin/runtime-profiles', async (route) => {
    const request = route.request();
    if (request.method() === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(envelope(currentProjection())),
      });
      return;
    }

    if (request.method() !== 'PATCH') {
      await route.fulfill({
        status: 404,
        contentType: 'application/json',
        body: JSON.stringify({
          status: 'error',
          error_code: 'proxy.admin_route_not_allowed',
          message: 'Admin route is not available.',
          data: {},
          meta: { trace_id: '', revision: 'm6' },
        }),
      });
      return;
    }

    const body = request.postDataJSON() as Record<string, unknown>;
    writes.push({
      method: request.method(),
      idempotencyKey: request.headers()['idempotency-key'] || '',
      body,
    });
    profiles = profiles.map((previous) => {
      const profile = (body.profiles as typeof initialProfiles).find((item) => item.profile_id === previous.profile_id);
      return profile ? {
        ...previous,
        ...profile,
        revision: 'runtime-profiles-e2e-saved',
        status: profile.candidate_instance_ids.length ? 'configured' : 'needs_candidates',
      } : previous;
    });
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(envelope(currentProjection({
        audit_event_id: 721,
        event_kind: 'runtime_profiles.update',
        scope_kind: 'runtime_profile_catalog',
        scope_id: 'wordpress_ai_connector',
        outcome: 'succeeded',
        effective_summary: 'Hosted runtime profiles were updated.',
        audit_filters: { event_kind: 'runtime_profiles.update' },
      }), 'Hosted runtime profiles saved')),
    });
  });

  await page.route('**/api/admin/runtime-profiles/capability-probes/summary**', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(envelope({
        window_minutes: 10080,
        generated_at: '2026-08-26T00:00:00Z',
        totals: { attempts: 0, verified: 0, failed: 0, success_rate: 0 },
        by_capability: [],
        by_instance: [],
        recent_failures: [],
      })),
    });
  });

  return writes;
}

function profileRow(page: Page, profileId: string) {
  return page.locator(`[data-profile-id="${profileId}"]`);
}

test('default model groups show text, vision and image generation on PC', async ({ page }, testInfo) => {
  const evidence = observeAdminBrowserEvidence(page);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const writes = await installRuntimeProfilesHarness(page, {
    profiles: [
      { ...initialProfiles[0], profile_id: 'cloud.text-model-source', tasks: ['text_generation'] },
      { ...initialProfiles[0], profile_id: 'wp-ai.image-generation', execution_kind: 'image_generation', tasks: ['image_generation'], candidate_instance_ids: [] },
      { ...initialProfiles[0], profile_id: 'cloud.vision-runtime', execution_kind: 'vision', tasks: ['alt_text_suggest'], candidate_instance_ids: [] },
      { ...initialProfiles[1], profile_id: 'cloud.text-runtime' },
    ],
  });
  await page.goto('/admin/runtime-profiles');
  const table = page.locator('[data-ui="runtime-profile-table"]');
  await expect(page.getByRole('heading', { level: 1 })).toHaveCount(1);
  await expect(table.getByRole('row')).toHaveCount(4);
  await expect(profileRow(page, 'cloud.vision-runtime')).toContainText(/Vision understanding|视觉理解/);
  await expect(profileRow(page, 'cloud.text-model-source')).toContainText(/Text model|文本模型/);
  await expect(profileRow(page, 'wp-ai.image-generation')).toContainText(/Unconfigured|未配置/);
  const compatibility = table.getByRole('button', { name: /Show compatibility uses|展开兼容用途/ });
  await expect(compatibility).toContainText('· 1');
  await expect(page.getByRole('heading', { level: 1 })).toContainText('· 4');
  await expect(table.getByRole('columnheader')).toHaveCount(4);
  await expect(profileRow(page, 'cloud.text-model-source')).toContainText(/Needs verification|待验证/);
  await expect(compatibility).toHaveAttribute('aria-expanded', 'false');
  const screenshotPaths = [];
  for (const width of [1440, 1056]) {
    await page.setViewportSize({ width, height: 1200 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    expect((await table.boundingBox())!.y).toBeLessThan(1200);
    const path = testInfo.outputPath(`default-model-groups-${width}.png`);
    await table.screenshot({ path, animations: 'disabled' });
    screenshotPaths.push(path);
  }
  await compatibility.focus();
  await page.keyboard.press('Enter');
  await expect(profileRow(page, 'cloud.text-runtime')).toBeVisible();
  await expect(profileRow(page, 'cloud.text-runtime')).toContainText(/Text runtime|文本执行/);
  await expect(profileRow(page, 'cloud.text-runtime')).toContainText(/summary, rewrite|摘要、改写/);
  const configure = profileRow(page, 'cloud.text-runtime').getByRole('button', { name: /View usage|查看用途/ });
  await configure.click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(configure).toBeFocused();
  await page.reload();
  await expect(profileRow(page, 'cloud.text-runtime')).toHaveAttribute('data-selected', 'true');
  expect(writes).toHaveLength(0);
  const networkFailures = evidence.networkFailures.filter((failure) => !(
    failure.startsWith('GET ') && failure.includes('_rsc=') && failure.endsWith(' - net::ERR_ABORTED')
  ));
  expect(evidence.consoleErrors).toEqual([]);
  expect(networkFailures).toEqual([]);
  writeFileSync(testInfo.outputPath('default-model-groups-receipt.json'), JSON.stringify({
    route: '/admin/runtime-profiles', page_model: 'configuration', environment: 'local-fixture',
    source_revision: execFileSync('git', ['rev-parse', 'HEAD'], { encoding: 'utf8' }).trim(),
    source_status: execFileSync('git', ['status', '--porcelain'], { encoding: 'utf8' }).trimEnd(),
    viewports: ['1440x1200', '1056x1200'], screenshot_paths: screenshotPaths,
    tested_states: ['default', 'unconfigured image', 'expanded compatibility', 'dialog', 'linked profile'],
    interaction_results: ['Enter opens compatibility', 'Escape restores trigger', 'reload honors profile link', 'no writes'],
    console_errors: evidence.consoleErrors, network_failures: networkFailures,
    review_required_items: ['operator scan and real account configuration'], human_acceptance: 'pending',
  }, null, 2));
});

function candidateRow(page: Page, instanceId: string) {
  return page.locator(`[data-instance-id="${instanceId}"]`);
}

test('verification belongs to each slot even when only the fallback is verified', async ({ page }) => {
  const writes = await installRuntimeProfilesHarness(page, {
    profiles: [
      { ...initialProfiles[0], profile_id: 'cloud.text-model-source', candidate_instance_ids: ['text.primary', 'text.backup'] },
      { ...initialProfiles[0], profile_id: 'wp-ai.image-generation', execution_kind: 'image_generation', candidate_instance_ids: ['missing.image'] },
    ],
    decorateProjection(result) {
      result.available_instances.text[0].capability_evidence = { text: { state: 'failed', error_code: 'probe_failed' } };
      result.available_instances.text[1].capability_evidence = { text: { state: 'verified', error_code: '' } };
    },
  });
  await page.goto('/admin/runtime-profiles');
  const slots = profileRow(page, 'cloud.text-model-source').getByRole('cell');
  await expect(slots.nth(0)).toContainText(/Text · Verification failed|文本 · 验证失败/);
  await expect(slots.nth(1)).toContainText(/Text · Verified|文本 · 已验证/);
  await expect(profileRow(page, 'wp-ai.image-generation')).toContainText(/Image generation · Unknown|生图 · 未知/);
  expect(writes).toHaveLength(0);
});

test('text runtime follows its source while vision keeps its own slots', async ({ page }, testInfo) => {
  await page.addInitScript(() => localStorage.setItem('locale', 'en'));
  const profiles = [
    { ...initialProfiles[0], profile_id: 'cloud.text-model-source', tasks: ['text_generation'], candidate_instance_ids: ['text.primary'] },
    { ...initialProfiles[1], profile_id: 'cloud.text-runtime', tasks: ['smart_ask', 'content_summary', 'content_rewrite', 'article_review'], candidate_instance_ids: ['text.primary'] },
    { ...initialProfiles[0], profile_id: 'cloud.vision-runtime', execution_kind: 'vision', tasks: ['alt_text_suggest'], candidate_instance_ids: ['text.primary'] },
    { ...initialProfiles[0], profile_id: 'wp-ai.image-generation', execution_kind: 'image_generation', tasks: ['image_generation'], candidate_instance_ids: ['image.primary'] },
  ];
  const writes = await installRuntimeProfilesHarness(page, {
    profiles,
    decorateProjection: (result) => {
      result.available_instances.text.forEach((instance) => {
        instance.capability_evidence = { text: {
          state: 'verified', source: 'e2e', revision: 'fixture',
          checked_at: '2026-12-10T00:00:00Z', error_code: '',
        } };
      });
    },
  });
  await page.goto('/admin/runtime-profiles');
  await page.getByRole('button', { name: /Show compatibility uses|展开兼容用途/ }).click();

  await expect(profileRow(page, 'cloud.text-model-source')).toContainText(/Text model|文本模型/);
  for (const profileId of ['cloud.text-runtime']) {
    const row = profileRow(page, profileId);
    await expect(row).toContainText(/Uses the Text model|使用文本模型/);
    await expect(row.getByRole('button', { name: /View usage|查看用途/ })).toBeVisible();
  }
  await expect(profileRow(page, 'wp-ai.image-generation')).not.toContainText(/Uses the Text model|使用文本模型/);
  await expect(page.locator('[data-ui="runtime-profile-sharing"]')).toHaveCount(0);

  await profileRow(page, 'cloud.text-runtime').getByRole('button', { name: /View usage|查看用途/ }).click();
  const inheritedDialog = page.getByRole('dialog', { name: /View usage|查看用途/ });
  await expect(inheritedDialog).toContainText(/Uses the Text model|使用文本模型/);
  await expect(inheritedDialog).toContainText('Text Provider · text-model-v1');
  await expect(inheritedDialog).toContainText(/Smart Ask|智能提问/);
  await expect(inheritedDialog).not.toContainText(/Unrecognized task|未识别任务/);
  await expect(inheritedDialog.locator('input[type="radio"]')).toHaveCount(0);
  await expect(inheritedDialog.locator('button.btn-secondary')).toBeVisible();
  await expect(inheritedDialog.getByRole('button', { name: /Save usage|保存用途/ })).toHaveCount(0);
  await expect(inheritedDialog.getByRole('button', { name: /Advanced settings|高级设置/ })).toHaveCount(0);
  await page.keyboard.press('Escape');

  await profileRow(page, 'cloud.text-model-source').getByRole('button', { name: /Configure|配置/ }).click();
  const dialog = page.getByRole('dialog', { name: /Configure candidate chain|配置候选链/ });
  await expect(dialog.getByRole('checkbox', { name: /Share|共享/ })).toHaveCount(0);
  const verifyVision = dialog.getByRole('button', { name: 'Verify vision capability' });
  await expect(verifyVision).toHaveCount(0);
  await expect(dialog.locator('[data-ui="capability-verification-notice"]')).toContainText('plain text and JSON only, not images');
  await expect(dialog.locator('[data-ui="capability-verification-notice"]')).toContainText('up to 2 live requests per model');
  await candidateRow(page, fallbackInstance.instance_id).getByRole('radio').last().check();
  await expect(verifyVision).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('shared-slots-1440.png') });
  await dialog.getByRole('button', { name: /Save usage|保存用途/ }).click();
  await expect(dialog).toHaveCount(0);
  expect(writes).toHaveLength(1);
  expect(writes[0].body.profiles).toEqual([{
    profile_id: 'cloud.text-model-source', candidate_instance_ids: ['text.primary', fallbackInstance.instance_id],
    allow_fallback: true, timeout_ms: 30000, max_retries: 1, note: '',
  }]);
  await expect(profileRow(page, 'cloud.vision-runtime')).not.toContainText(fallbackInstance.model_id);
  await expect(profileRow(page, 'wp-ai.image-generation')).not.toContainText(fallbackInstance.model_id);
  const runtimeRow = profileRow(page, 'cloud.text-runtime');
  await expect(runtimeRow).toContainText(/Text runtime|文本执行/);
  await expect(runtimeRow).toContainText(/Smart Ask|智能提问/);

  await profileRow(page, 'cloud.text-model-source').getByRole('button', { name: /Configure|配置/ }).click();
  await dialog.getByRole('button', { name: /Clear candidate chain|清空候选链/i }).click();
  await dialog.getByRole('button', { name: /Save usage|保存用途/ }).click();
  await expect(runtimeRow).toContainText(/Unconfigured|未配置/);
  await expect(runtimeRow).toContainText(/Uses the Text model|使用文本模型/);
  await expect(runtimeRow.getByRole('button', { name: /View usage|查看用途/ })).toBeVisible();
  expect(writes).toHaveLength(2);
});

test('runtime configuration keeps PC action and dialog context with a structured receipt', async ({ page }, testInfo) => {
  const browserEvidence = observeAdminBrowserEvidence(page);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1440, height: 1050 });
  await installRuntimeProfilesHarness(page);
  await page.goto('/admin/runtime-profiles');
  const surface = page.locator('[data-ui="runtime-profile-table"]');
  await expect(surface).toBeVisible();
  await expect(page.getByRole('heading', { level: 1 })).toHaveCount(1);
  expect((await surface.boundingBox())!.y).toBeLessThan(1050);
  await expect(profileRow(page, 'route.short_text')).toContainText(/configured|已配置/i);
  const screenshotPaths = [testInfo.outputPath('runtime-configuration-1440.png'), testInfo.outputPath('runtime-dialog-900.png')];
  await page.screenshot({ path: screenshotPaths[0], fullPage: true, animations: 'disabled' });
  const trigger = profileRow(page, 'route.short_text').getByRole('button');
  await trigger.click();
  await page.setViewportSize({ width: 900, height: 1050 });
  await candidateRow(page, fallbackInstance.instance_id).getByRole('radio').first().check();
  await expect(candidateRow(page, fallbackInstance.instance_id).getByRole('radio').first()).toBeChecked();
  await expect(candidateRow(page, unavailableInstance.instance_id).locator('input[type=radio]').first()).toBeDisabled();
  await expect(page.getByRole('dialog').getByRole('button', { name: /Save usage|保存用途/i })).toBeEnabled();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: screenshotPaths[1], fullPage: true, animations: 'disabled' });
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(trigger).toBeFocused();
  await expect(profileRow(page, 'route.short_text')).toContainText('Text Provider · text-model-v1');
  expect(browserEvidence.consoleErrors).toEqual([]);
  // Resizing the navigation cancels Next's speculative page reads. Keep that
  // evidence separate; cancelled API calls and other network errors still fail.
  const cancelledPrefetches = browserEvidence.networkFailures.filter((failure) => {
    if (!failure.startsWith('GET ') || !failure.endsWith(' - net::ERR_ABORTED')) return false;
    const url = new URL(failure.split(' ')[1]);
    return url.pathname.startsWith('/admin') && url.searchParams.has('_rsc');
  });
  const networkFailures = browserEvidence.networkFailures.filter((failure) => !cancelledPrefetches.includes(failure));
  expect(networkFailures).toEqual([]);
  const rules = {
    'declared-page-model': 'configuration route retains the profile directory and workbench',
    'pc-viewport': '1440x1050 page and 900x1050 dialog checked',
    'horizontal-overflow': 'no whole-page overflow at the narrow PC width; candidate table scrolls internally',
    'single-page-title': 'exactly one level-one heading',
    'working-surface-first-viewport': 'profile directory starts above the first viewport bottom',
    'single-primary-action': 'dialog has one Save usage action; directory actions stay secondary',
    'textual-status': 'configured status is expressed with text',
    'action-object-proximity': 'Configure stays in its profile row and radio selection stays in its model row',
    'distinct-interaction-states': 'checked candidate, disabled retired model, and enabled save exercised',
    'dialog-focus-recovery': 'Escape closes the dialog and restores Configure focus',
    'context-stability': 'cancel discards the candidate draft and preserves the saved profile',
    'browser-runtime-errors': 'no unexplained console or failed network requests',
  };
  const dirtyPaths = execFileSync('git', ['status', '--porcelain', '--untracked-files=all'], { encoding: 'utf8' }).trimEnd().split('\n').filter(Boolean).map((line) => line.slice(3));
  writeFileSync(testInfo.outputPath('runtime-visual-receipt.json'), JSON.stringify({
    schema_version: 1, route: '/admin/runtime-profiles', page_model: 'configuration',
    source_revision: execFileSync('git', ['rev-parse', 'HEAD'], { encoding: 'utf8' }).trim(),
    source_dirty: dirtyPaths.length > 0, source_dirty_paths: dirtyPaths,
    environment: 'local', viewport: { width: 1440, height: 1050 }, tested_states: ['ready', 'dialog', 'dirty', 'cancelled'],
    rule_results: Object.entries(rules).map(([id, evidence]) => ({ id, evidence, status: 'pass' })),
    screenshot_paths: screenshotPaths,
    interaction_results: [{ id: 'cancel-preserves-saved-profile', status: 'pass', evidence: 'saved primary remains after cancelling a different radio selection' }],
    console_errors: browserEvidence.consoleErrors, network_failures: networkFailures,
    cancelled_prefetch_requests: cancelledPrefetches,
    review_required_items: ['PC grouping, abnormal-state emphasis and five-second scan require human judgment'],
    human_acceptance: 'pending', generated_at: new Date().toISOString(),
  }, null, 2));
});

test('runtime read failure leaves directory counts unknown', async ({ page }) => {
  await installRuntimeProfilesHarness(page);
  await page.route('**/api/admin/runtime-profiles', async (route) => {
    await route.fulfill({ status: 503, json: { status: 'error', error_code: 'runtime.unavailable', message: 'unavailable', data: {}, meta: {} } });
  });
  await page.goto('/admin/runtime-profiles');
  const workspace = page.getByRole('main');
  const loadError = workspace.getByRole('alert').filter({ hasText: /Failed to load hosted runtime profiles|加载托管运行配置失败/i });
  await expect(loadError).toBeVisible();
  await expect(loadError.getByRole('button', { name: /^Retry$|^重试$/i })).toBeVisible();
  await expect(workspace).not.toContainText(/Configured\s*0|已配置\s*0/);
});

test('runtime save locks all candidate edits until the submitted profile is confirmed', async ({ page }) => {
  await installRuntimeProfilesHarness(page);
  let release: (() => void) | undefined;
  await page.route('**/api/admin/runtime-profiles', async (route) => {
    if (route.request().method() === 'GET') { await route.fallback(); return; }
    await new Promise<void>((resolve) => { release = resolve; });
    await route.fallback();
  });
  await page.goto('/admin/runtime-profiles');
  await profileRow(page, 'route.short_text').getByRole('button').click();
  await candidateRow(page, fallbackInstance.instance_id).getByRole('radio').first().check();
  await page.getByRole('button', { name: /Save usage|保存用途/i }).click();
  await expect.poll(() => Boolean(release)).toBe(true);
  try { await expect(candidateRow(page, primaryInstance.instance_id).getByRole('radio').first()).toBeDisabled(); }
  finally { release?.(); }
  await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('unavailable media policy stays unknown and cannot overwrite saved settings', async ({ page }) => {
  await installRuntimeProfilesHarness(page);
  await page.route('**/api/admin/service-settings**', async (route) => {
    await route.fulfill({ status: 503, json: { status: 'error', error_code: 'settings.unavailable', message: 'unavailable', data: {}, meta: {} } });
  });
  await page.goto('/admin/runtime-profiles');
  const policy = page.locator('[data-ui="media-recognition-policy"]');
  await expect(policy.getByRole('alert')).toBeVisible();
  await expect(policy.getByRole('spinbutton')).toHaveCount(0);
  await expect(policy).toContainText(/Unknown|未知/);
  await expect(policy.getByRole('button', { name: /^Retry$|^重试$/i })).toBeVisible();
});

test('malformed media policy recovers only through GET and the model link opens the independent vision workbench', async ({ page }) => {
  await installRuntimeProfilesHarness(page, { profiles: [...initialProfiles, {
    ...initialProfiles[0], profile_id: 'cloud.vision-runtime', execution_kind: 'vision', label: 'Vision understanding',
  }, { ...initialProfiles[0], profile_id: 'cloud.text-model-source', execution_kind: 'text' }] });
  let invalid = true;
  const methods: string[] = [];
  await page.route('**/api/admin/service-settings**', async (route) => {
    methods.push(route.request().method());
    if (!invalid) { await route.fallback(); return; }
    await route.fulfill({ json: envelope({ settings: { media_recognition_policy: {}, platform_preferences: {} } }) });
  });
  await page.goto('/admin/runtime-profiles');
  const policy = page.locator('[data-ui="media-recognition-policy"]');
  await expect(policy).toContainText(/Unknown|未知/);
  await expect(policy.getByRole('spinbutton')).toHaveCount(0);
  invalid = false;
  await policy.getByRole('button', { name: /^Retry$|^重试$/i }).click();
  await policy.getByRole('button', { name: /^Configure$|^配置$/ }).click();
  const editor = page.getByRole('dialog', { name: /Site media recognition|站内媒体识别/ });
  await expect(editor.getByRole('spinbutton')).toHaveValue('100');
  expect(methods).toEqual(['GET', 'GET']);
  await editor.getByRole('link', { name: /Configure and verify model|配置并验证模型/i }).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.getByRole('dialog')).toContainText(/Vision understanding|视觉理解/i);
});

test('capability history comparison stays compact and preserves counts on PC', async ({ page }, testInfo) => {
  await installRuntimeProfilesHarness(page);
  await page.route('**/api/admin/runtime-profiles/capability-probes/summary**', route => route.fulfill({ json: envelope({
    window_minutes: 10080, generated_at: '2026-11-05T00:00:00Z',
    totals: { attempts: 10, verified: 7, failed: 3, success_rate: 0.7 },
    by_capability: [{ capability: 'text', attempts: 10, verified: 7, failed: 3, success_rate: 0.7 }],
    by_instance: [], recent_failures: [],
  }) }));
  await page.goto('/admin/runtime-profiles');
  await page.getByRole('button', { name: /Verification records|验证记录/ }).click();
  const summary = page.getByRole('dialog', { name: /Capability verification history|能力验证历史/i });
  const table = page.locator('[data-ui="probe-summary-comparison"]');
  await expect(table.locator('tbody td')).toHaveText(['10', '7', '3']);
  for (const width of [1440, 900]) {
    await page.setViewportSize({ width, height: 900 });
    expect((await table.boundingBox())!.width).toBeLessThan(600);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
    await page.screenshot({ path: testInfo.outputPath(`probe-summary-${width}.png`), fullPage: true, animations: 'disabled' });
  }
});

test('retrying a failed profile read preserves the already loaded probe summary', async ({ page }) => {
  await installRuntimeProfilesHarness(page);
  let reads = 0;
  await page.route('**/api/admin/runtime-profiles', async (route) => {
    reads += 1;
    if (reads > 1) { await route.fallback(); return; }
    await route.fulfill({ status: 503, json: { status: 'error', error_code: 'runtime.unavailable', message: 'unavailable', data: {}, meta: {} } });
  });
  const summaryReady = page.waitForResponse((response) => response.url().includes('/capability-probes/summary'));
  await page.goto('/admin/runtime-profiles');
  await summaryReady;
  await page.getByRole('button', { name: /^Retry$|^重试$/i }).click();
  await expect(page.locator('[data-ui="runtime-profile-table"]')).toBeVisible();
  await page.getByRole('button', { name: /Verification records|验证记录/ }).click();
  const summary = page.getByRole('dialog', { name: /Capability verification history|能力验证历史/i });
  await expect(summary).toContainText(/No capability probes|还没有能力验证/i);
  await expect(summary).not.toContainText(/0%/);
});

test('malformed probe history stays unavailable and retries independently of configuration', async ({ page }) => {
  await installRuntimeProfilesHarness(page);
  let invalid = true;
  await page.route('**/api/admin/runtime-profiles/capability-probes/summary**', async (route) => {
    if (!invalid) { await route.fallback(); return; }
    await route.fulfill({ json: envelope({}) });
  });
  await page.goto('/admin/runtime-profiles');
  await page.getByRole('button', { name: /Verification records|验证记录/ }).click();
  const summary = page.getByRole('dialog', { name: /Capability verification history|能力验证历史/i });
  await expect(summary).toContainText(/unavailable|无法加载/i);
  await expect(summary).not.toContainText('0%');
  invalid = false;
  await summary.getByRole('button', { name: /^Retry$|^重试$/i }).click();
  await expect(summary).toContainText(/No capability probes|还没有能力验证/i);
});

test('hosted runtime profiles are URL-backed, boundary-focused, and fit a narrow PC window', async ({ page }, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await installRuntimeProfilesHarness(page);
  await page.goto('/admin/runtime-profiles');

  await expect(page.getByRole('heading', { name: /Runtime Profiles|运行配置/i })).toBeVisible();
  await expect(profileRow(page, 'route.short_text')).toBeVisible();
  await expect(page.getByText('Text Provider · text-model-v1').first()).toBeVisible();
  await expect(page.locator('main input')).toHaveCount(0);
  const mediaRecognitionDisclosure = page.locator('[data-ui="media-recognition-policy"]');
  await expect(page.getByRole('dialog', { name: /Site media recognition|站内媒体识别/ })).toHaveCount(0);
  await expect(mediaRecognitionDisclosure.locator('xpath=ancestor::*[@data-ui="backoffice-page-header"]')).toHaveCount(1);
  await expect(mediaRecognitionDisclosure).toContainText(/Site media recognition|站内媒体识别/i);
  await expect(mediaRecognitionDisclosure).toContainText(/01:00-06:00/i);
  await expect(page.getByRole('spinbutton', { name: /Daily image limit|每日图片上限/i })).not.toBeVisible();
  const pageScreenshotPath = testInfo.outputPath('admin-runtime-profiles-page-pc.png');
  await page.screenshot({ path: pageScreenshotPath, fullPage: true, animations: 'disabled' });
  await testInfo.attach('admin-runtime-profiles-page-pc', {
    path: pageScreenshotPath,
    contentType: 'image/png',
  });
  await mediaRecognitionDisclosure.getByRole('button', { name: /^Configure$|^配置$/ }).click();
  await expect(page.getByRole('dialog', { name: /Site media recognition|站内媒体识别/ })).toBeVisible();
  await expect(page.getByRole('spinbutton', { name: /Daily image limit|每日图片上限/i })).toHaveValue('100');
  await expect(page.getByRole('switch', { name: /Enable background media recognition|启用后台媒体识别/i })).toBeDisabled();
  await expect(page.getByText(/Verify models in Vision understanding|请先在「视觉理解」中验证模型/i)).toBeVisible();
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: /Technical information|技术信息/i }).click();
  await expect(page.getByText(/Operation contract|操作合同/i)).toBeVisible();
  await expect(page.getByText('wordpress_operation.v1')).toBeVisible();
  await page.keyboard.press('Escape');

  await profileRow(page, 'route.classification').getByRole('button', { name: /^Configure$|^配置$/i }).click();
  await expect(page).toHaveURL(/profile=route\.classification/);
  await page.keyboard.press('Escape');
  await page.reload();
  await expect(profileRow(page, 'route.classification')).toHaveAttribute('data-selected', 'true');

  await expect(page.getByText(/Cloud runtime dependencies|Cloud 运行依赖/i)).toHaveCount(0);
  await expect(page.getByText(/embedding|向量模型/i)).toHaveCount(0);
  await expect(page.getByText(/audio preview|音频预览/i)).toHaveCount(0);

  await page.setViewportSize({ width: 1056, height: 900 });
  await page.waitForTimeout(100);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(1056);
});

test('runtime profile readiness fails closed for unknown and unhealthy primary models', async ({ page }) => {
  await installAdminMocks(page);
  const unknownInstance = {
    ...primaryInstance,
    instance_id: 'text.unknown',
    model_id: 'text-model-unknown',
    health_status: 'unknown',
  };
  const unhealthyInstance = {
    ...primaryInstance,
    instance_id: 'text.unhealthy',
    model_id: 'text-model-unhealthy',
    health_status: 'unhealthy',
  };
  const readinessProfiles = structuredClone(initialProfiles);
  readinessProfiles[0].candidate_instance_ids = [unknownInstance.instance_id];
  readinessProfiles[1].candidate_instance_ids = [unhealthyInstance.instance_id];
  const readinessProjection = projection(readinessProfiles);
  readinessProjection.available_instances.text = [unknownInstance, unhealthyInstance];

  await page.route('**/api/admin/runtime-profiles', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(envelope(readinessProjection)),
    });
  });
  await page.goto('/admin/runtime-profiles');

  const unknownProfile = profileRow(page, 'route.short_text');
  await expect(unknownProfile).toContainText(/Usage configured|用途已配置/i);
  await expect(unknownProfile).not.toContainText(/Ready|就绪/i);

  const unhealthyProfile = profileRow(page, 'route.classification');
  await expect(unhealthyProfile).toContainText(/Configuration error|配置异常/i);
});

test('enabled models missing from the latest upstream catalog remain visible for text model verification', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1056, height: 900 });
  await installAdminMocks(page);
  let probeAttempts = 0;
  let visionAttempts = 0;
  let saved: ReturnType<typeof projection> | undefined;
  const writes: Array<Record<string, unknown>> = [];
  const policyWrites: Array<Record<string, unknown>> = [];
  let failNextPolicySave = false;
  const visionProfiles = [
    ...structuredClone(initialProfiles),
    {
      ...structuredClone(initialProfiles[0]),
      profile_id: 'cloud.text-model-source',
      group_id: 'short_text',
      routing_intent: 'content.short_text',
      label: 'Text model',
      description: 'Text and image-to-text requests.',
      execution_kind: 'text',
      tasks: ['text_generation'],
      candidate_instance_ids: [],
      revision: 'rev-3',
      updated_at: '2026-08-26T08:00:00Z',
      status: 'needs_candidates',
    },
  ];
  visionProfiles.push({ ...visionProfiles[visionProfiles.length - 1], profile_id: 'cloud.vision-runtime', execution_kind: 'vision', candidate_instance_ids: [configuredVisionCandidate.instance_id] });
  const visionProjection = projection(visionProfiles);
  visionProjection.available_instances.text.push(configuredVisionCandidate);
  await page.route('**/api/admin/service-settings**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/admin/service-settings' && route.request().method() === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(envelope({
          settings: {
            media_recognition_policy: {
              setting_id: 'media_recognition_policy',
              enabled: false,
              status: 'disabled',
              config: {
                window_start: '01:00',
                window_end: '06:00',
                daily_limit: 100,
              },
            },
            platform_preferences: {
              setting_id: 'platform_preferences',
              enabled: true,
              status: 'ready',
              config: { timezone: 'Asia/Shanghai' },
            },
          },
        })),
      });
      return;
    }
    if (url.pathname === '/api/admin/service-settings/media-recognition-policy' && route.request().method() === 'PATCH') {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      policyWrites.push(body);
      if (failNextPolicySave) {
        failNextPolicySave = false;
        await route.fulfill({
          status: 409,
          contentType: 'application/json',
          body: JSON.stringify({
            status: 'error',
            error_code: 'service_settings.media_recognition_profile_unavailable',
            message: 'No verified text model is available for image understanding.',
            data: {},
            meta: { trace_id: 'trace_policy_error', revision: 'test' },
          }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(envelope({
          setting_id: 'media_recognition_policy',
          enabled: Boolean(body.enabled),
          status: body.enabled ? 'ready' : 'disabled',
          config: {
            window_start: String(body.window_start || '01:00'),
            window_end: String(body.window_end || '06:00'),
            daily_limit: Number(body.daily_limit || 100),
          },
        })),
      });
      return;
    }
    await route.fallback();
  });
  await page.route('**/api/admin/runtime-profiles', async (route) => {
    if (route.request().method() === 'PATCH') {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      writes.push(body);
      const payloadProfiles = body.profiles as Array<Record<string, unknown>>;
      const savedProfiles = visionProfiles.map((profile) => ({
        ...profile,
        ...(payloadProfiles.find((item) => item.profile_id === profile.profile_id) || {}),
        profile_id: profile.profile_id,
        revision: 'runtime-profiles-auto-verified',
        status: 'configured',
      }));
      const savedProjection = projection(savedProfiles);
      savedProjection.available_instances.text.push({
        ...configuredVisionCandidate,
        capability_evidence: {
          text: {
            state: 'verified',
            source: 'provider_probe',
            revision: 'verified-revision',
            checked_at: '2026-08-26T09:30:00Z',
            error_code: '',
          },
        },
      });
      saved = savedProjection;
      const vision = saved.profiles.find(item => item.profile_id === 'cloud.vision-runtime')!;
      Object.assign(vision, { configured_candidate_instance_ids: vision.candidate_instance_ids, candidate_instance_ids: [],
        blocked_candidates: [{ instance_id: configuredVisionCandidate.instance_id, reason: 'capability_unverified' }] });
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(envelope(savedProjection, 'Hosted runtime profiles saved')),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(envelope(saved ?? visionProjection)),
    });
  });
  await page.route('**/api/admin/runtime-profiles/capability-probe', async (route) => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    if (body.capability === 'vision') {
      visionAttempts += 1;
      expect(body).toEqual({ capability: 'vision', instance_id: configuredVisionCandidate.instance_id, timeout_ms: 120000 });
      const evidence = { capability: 'vision', state: 'verified', source: 'provider_probe', revision: 'vision', checked_at: new Date().toISOString(), error_code: '' };
      if (visionAttempts === 1) {
        await route.fulfill({ status: 409, json: { ...envelope({ ...evidence, state: 'failed', error_code: 'provider.budget_exceeded' }), status: 'error', error_code: 'provider.budget_exceeded' } });
        return;
      }
      const instance = saved!.available_instances.text.find(item => item.instance_id === body.instance_id)!;
      Object.assign(instance.capability_evidence, { vision: evidence });
      Object.assign(saved!.profiles.find(item => item.profile_id === 'cloud.vision-runtime')!, { candidate_instance_ids: [body.instance_id], blocked_candidates: [] });
      await route.fulfill({ json: envelope(evidence) });
      return;
    }
    probeAttempts += 1;
    expect(body).toMatchObject({
      capability: 'text',
      instance_id: configuredVisionCandidate.instance_id,
      timeout_ms: 120000,
    });
    if (probeAttempts > 1) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(envelope({
          capability: 'text',
          state: 'verified',
          source: 'provider_probe',
          revision: 'verified-revision',
          checked_at: '2026-08-26T09:30:00Z',
          error_code: '',
        }, 'Capability verification succeeded.')),
      });
      return;
    }
    await route.fulfill({
      status: 400,
      contentType: 'application/json',
      body: JSON.stringify({
        status: 'error',
        error_code: 'runtime_profiles.capability_probe_failed',
        message: 'Capability verification did not succeed.',
        data: {
          capability: 'text',
          state: 'verification_failed',
          source: 'provider_probe',
          revision: 'failed-revision',
          checked_at: '2026-08-26T09:29:00Z',
          error_code: 'provider.access_denied',
        },
        meta: { trace_id: 'trace_probe_failure', revision: 'm6' },
      }),
    });
  });
  await page.goto('/admin/runtime-profiles');

  await profileRow(page, 'cloud.text-model-source').getByRole('button', { name: /^Configure$|^配置$/i }).click();
  const dialog = page.getByRole('dialog', { name: /Configure candidate chain|配置候选链/i });
  const candidate = candidateRow(page, configuredVisionCandidate.instance_id);
  const retained = dialog.locator('[data-ui="runtime-profile-other-candidates"]');
  await expect(candidate).not.toBeVisible();
  await retained.locator('summary').click();
  await expect(candidate).toBeVisible();
  await expect(candidate).toContainText(/catalog unconfirmed|目录未确认/i);
  await expect(candidate).toContainText(/Needs verification|待验证/i);
  const verifyButton = candidate.getByRole('button', { name: /^Verify text model$|^验证文本模型$/i });
  await expect(verifyButton).toBeVisible();
  await expect(dialog.locator('[data-ui="capability-verification-notice"]')).toContainText(/live requests|真实请求/);
  await expect(dialog.locator('[data-ui="capability-verification-notice"]')).toContainText(/charge|费用/);
  await expect(verifyButton).toHaveCSS('white-space', 'nowrap');
  const actionHeader = retained.getByRole('columnheader', { name: /^Actions$|^操作$/i });
  await expect(actionHeader).toHaveCSS('white-space', 'nowrap');
  const [verifyButtonBox, actionHeaderBox] = await Promise.all([
    verifyButton.boundingBox(),
    actionHeader.boundingBox(),
  ]);
  expect(verifyButtonBox?.width).toBeGreaterThanOrEqual(64);
  expect(verifyButtonBox?.height).toBeGreaterThanOrEqual(32);
  expect(actionHeaderBox?.width).toBeGreaterThanOrEqual(96);
  expect(actionHeaderBox?.height).toBeLessThan(40);
  await expect(candidate.getByRole('radio', { name: /fallback|兜底/i })).toBeDisabled();

  await candidate.getByRole('radio', { name: /primary|主模型/i }).check();
  await dialog.getByRole('button', { name: /Save usage|保存用途/i }).click();
  await expect(dialog.locator('[data-ui="runtime-profile-probe-error"]')).toContainText(/Verify capability|验证能力/i);
  expect(probeAttempts).toBe(0);
  expect(writes).toHaveLength(0);
  await verifyButton.click();

  const reopenedDialog = page.getByRole('dialog', { name: /Configure candidate chain|配置候选链/i });
  const probeAlert = reopenedDialog.locator('[data-ui="runtime-profile-probe-error"]');
  await expect(probeAlert).toContainText(/The provider denied this capability probe\.|提供方拒绝了这次能力验证。/i);
  await expect(probeAlert).toBeVisible();
  await expect(candidateRow(page, configuredVisionCandidate.instance_id)).toContainText(/Verification failed|验证失败/i);
  expect(writes).toHaveLength(0);
  const [dialogBox, alertBox] = await Promise.all([reopenedDialog.boundingBox(), probeAlert.boundingBox()]);
  expect(dialogBox).not.toBeNull();
  expect(alertBox).not.toBeNull();
  expect(alertBox!.x).toBeGreaterThanOrEqual(dialogBox!.x);
  expect(alertBox!.y).toBeGreaterThanOrEqual(dialogBox!.y);
  expect(alertBox!.x + alertBox!.width).toBeLessThanOrEqual(dialogBox!.x + dialogBox!.width);
  expect(alertBox!.y + alertBox!.height).toBeLessThanOrEqual(dialogBox!.y + dialogBox!.height);

  await candidateRow(page, configuredVisionCandidate.instance_id).getByRole('button', { name: /Verify text model|验证文本模型/i }).click();
  await expect(candidateRow(page, configuredVisionCandidate.instance_id)).toContainText(/Text verified|文本已验证/i);
  await reopenedDialog.getByRole('button', { name: /Save usage|保存用途/i }).click();
  await expect.poll(() => probeAttempts).toBe(2);
  await expect.poll(() => writes.length).toBe(1);
  expect((writes[0].profiles as Array<Record<string, unknown>>).find((profile) => profile.profile_id === 'cloud.text-model-source')).toMatchObject({
    candidate_instance_ids: [configuredVisionCandidate.instance_id],
  });
  await expect(reopenedDialog).toHaveCount(0);

  const mediaRecognitionDisclosure = page.locator('[data-ui="media-recognition-policy"]');
  await expect(page.getByRole('dialog', { name: /Site media recognition|站内媒体识别/ })).toHaveCount(0);
  await mediaRecognitionDisclosure.getByRole('button', { name: /^Configure$|^配置$/ }).click();
  const recognitionSwitch = page.getByRole('switch', { name: /Enable background media recognition|启用后台媒体识别/i });
  await expect(recognitionSwitch).toBeDisabled();
  expect(visionAttempts).toBe(0);
  await page.getByRole('dialog').getByRole('link', { name: /Configure and verify model|配置并验证模型/ }).click();
  const verifyVision = candidate.getByRole('button', { name: /Verify vision capability|验证视觉理解/ });
  await expect(verifyVision).toBeEnabled();
  await verifyVision.click();
  await expect(probeAlert).toContainText('provider.budget_exceeded');
  await expect(candidate).toContainText(/Vision verification failed|视觉验证失败/);
  await page.screenshot({ path: testInfo.outputPath('vision-budget-1056.png') });
  await verifyVision.click();
  await expect(candidate).toContainText(/Vision verified|视觉已验证/);
  await expect(reopenedDialog.getByRole('button', { name: /Save usage|保存用途/ })).toBeEnabled();
  await page.keyboard.press('Escape');
  expect(visionAttempts).toBe(2);
  expect(probeAttempts).toBe(2);
  expect(writes).toHaveLength(1);
  await mediaRecognitionDisclosure.getByRole('button', { name: /^Configure$|^配置$/ }).click();
  await expect(recognitionSwitch).toBeEnabled();
  await expect(page.locator('[data-configuration-row="media-recognition-timezone"]')).toContainText(/Platform timezone|平台时区/i);
  await expect(page.locator('[data-configuration-row="media-recognition-timezone"] a')).toHaveAttribute('href', '/admin/service-settings?tab=system');
  await recognitionSwitch.click();
  const dailyLimit = page.getByRole('spinbutton', { name: /Daily image limit|每日图片上限/i });
  await dailyLimit.clear();
  await expect(page.getByRole('dialog').getByRole('alert')).toHaveCount(0);
  await page.getByRole('dialog').getByRole('heading').click();
  await expect(page.getByRole('dialog').getByRole('alert')).toBeVisible();
  await dailyLimit.fill('25');
  const savePolicy = page.getByRole('button', { name: /Save recognition policy|保存识别策略/i });
  failNextPolicySave = true;
  await savePolicy.click();
  await expect(page.getByRole('dialog', { name: /Site media recognition|站内媒体识别/ })).toBeVisible();
  await expect(mediaRecognitionDisclosure).toContainText(/Needs verification|需验证/i);
  await expect(page.getByText(/Background recognition requires vision verification|后台识别需要视觉验证/i)).toBeVisible();
  await expect(page.getByRole('link', { name: /Configure and verify model|配置并验证模型/i }).first()).toBeVisible();
  await expect(page.getByRole('spinbutton', { name: /Daily image limit|每日图片上限/i })).toHaveValue('25');
  await savePolicy.click();
  await expect.poll(() => policyWrites.length).toBe(2);
  expect(policyWrites[1]).toEqual({
    enabled: true,
    window_start: '01:00',
    window_end: '06:00',
    daily_limit: 25,
  });
  expect(policyWrites[1]).not.toHaveProperty('model_id');
  expect(policyWrites[1]).not.toHaveProperty('timezone');
  await expect(page.getByRole('dialog', { name: /Site media recognition|站内媒体识别/ })).toHaveCount(0);
  await expect(mediaRecognitionDisclosure).toContainText(/Enabled|已启用/i);
  await expect(mediaRecognitionDisclosure).toContainText(/25 images\/day|25 张\/日/i);
});

test('candidate editing saves only the current usage with an auditable PATCH receipt', async ({ page }, testInfo) => {
  const writes = await installRuntimeProfilesHarness(page);
  await page.goto('/admin/runtime-profiles?profile=route.classification');
  await expect(profileRow(page, 'route.classification')).toBeVisible();
  await expect(page.locator('main input:visible')).toHaveCount(0);
  await expect(page.locator('[data-ui="runtime-profile-table"]').getByText('Text Backup · text-model-v2')).toHaveCount(0);

  const configureButton = profileRow(page, 'route.classification').getByRole('button', { name: /^Configure$|^配置$/i });
  await configureButton.click();
  const dialog = page.getByRole('dialog', { name: /Configure candidate chain|配置候选链/i });
  await expect(dialog).toBeVisible();
  const backupRow = candidateRow(page, 'text.backup');
  await expect(backupRow).toContainText('Text Backup');
  await expect(backupRow).toContainText('text-model-v2');
  await backupRow.getByRole('radio', { name: /Use text-model-v2 as fallback|将 text-model-v2 设为兜底模型/i }).check();
  await expect(dialog.getByRole('button', { name: /Clear fallback|清除兜底/ })).toBeVisible();
  await expect(backupRow.getByRole('radio', { name: /Use text-model-v2 as fallback|将 text-model-v2 设为兜底模型/i })).toBeChecked();

  await dialog.getByRole('button', { name: /Save usage|保存用途/i }).click();
  await expect(dialog).toHaveCount(0);
  await expect.poll(() => writes.length).toBe(1);
  expect(writes[0].method).toBe('PATCH');
  expect(writes[0].idempotencyKey).toMatch(/^runtime_profiles_/);
  expect(writes[0].body).toMatchObject({
    contract_version: 'cloud-hosted-runtime-profiles.v1',
    platform_kind: 'wordpress',
    connector_id: 'wordpress_ai_connector',
    operation_contract_version: 'wordpress_operation.v1',
  });
  expect(writes[0].body).not.toHaveProperty(['connector', 'contract', 'version'].join('_'));
  const savedProfiles = writes[0].body.profiles as Array<Record<string, unknown>>;
  expect(savedProfiles.find((profile) => profile.profile_id === 'route.classification')).toMatchObject({
    candidate_instance_ids: ['text.primary', 'text.backup'],
  });
  const receipt = page.locator('[data-ui="admin-mutation-receipt"]');
  await expect(receipt.getByRole('status')).toContainText(/Usage configuration saved|用途配置已保存/);
  await expect(page.getByRole('status').filter({ hasText: /Usage configuration saved|用途配置已保存/ })).toHaveCount(1);
  await expect(receipt.getByText('Hosted runtime profiles were updated.')).toBeHidden();
  await expect(receipt.getByText('runtime_profiles.update', { exact: true })).toBeHidden();
  await expect(receipt.getByRole('link', { name: /View change record|查看变更记录/ })).toHaveAttribute('href', /event_id=721/);
  await receipt.locator('summary').click();
  await expect(receipt.getByText('runtime_profiles.update', { exact: true })).toBeVisible();
  await expect(receipt.getByRole('button', { name: /Copy details|复制详情/ })).toBeVisible();
  await receipt.locator('summary').click();
  for (const width of [1440, 1056]) {
    await page.setViewportSize({ width, height: 1050 });
    expect((await receipt.boundingBox())?.height).toBeLessThan(115);
    await expect(profileRow(page, 'route.classification').getByRole('button', { name: /^Configure$|^配置$/ })).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  await page.screenshot({ path: testInfo.outputPath('receipt-light-narrow.png'), fullPage: true });
  await page.getByRole('button', { name: /Toggle theme|切换主题/ }).click();
  await expect(page.locator('html')).toHaveClass(/dark/);
  await expect(receipt.getByRole('status')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('receipt-dark-narrow.png'), fullPage: true });
});

test('candidate editing can save an explicit empty fail-closed chain', async ({ page }) => {
  const writes = await installRuntimeProfilesHarness(page);
  await page.goto('/admin/runtime-profiles?profile=route.classification');

  await profileRow(page, 'route.classification').getByRole('button', { name: /^Configure$|^配置$/i }).click();
  const dialog = page.getByRole('dialog', { name: /Configure candidate chain|配置候选链/i });
  await dialog.getByRole('button', { name: /Clear candidate chain|清空候选链/i }).click();
  expect(writes).toHaveLength(0);
  await dialog.getByRole('button', { name: /Save usage|保存用途/i }).click();

  await expect.poll(() => writes.length).toBe(1);
  const savedProfiles = writes[0].body.profiles as Array<Record<string, unknown>>;
  expect(savedProfiles.find((profile) => profile.profile_id === 'route.classification')).toMatchObject({
    candidate_instance_ids: [],
  });
  await expect(profileRow(page, 'route.classification')).toContainText(/Unconfigured|未配置/i);
});

test('candidate toolbar keeps filtered selections visible and clearing fallback changes only the draft', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1056, height: 800 });
  const profiles = structuredClone(initialProfiles);
  profiles[0].candidate_instance_ids = [primaryInstance.instance_id, fallbackInstance.instance_id];
  const writes = await installRuntimeProfilesHarness(page, { profiles });
  await page.goto('/admin/runtime-profiles');
  const row = profileRow(page, 'route.short_text');
  const configure = row.getByRole('button', { name: /^Configure$|^配置$/ });
  await configure.click();
  const dialog = page.getByRole('dialog');
  const toolbar = dialog.locator('[data-ui="runtime-profile-model-toolbar"]');
  const notes = dialog.locator('[data-ui="runtime-profile-selected-notes"]');
  const search = toolbar.getByRole('searchbox');
  const supplier = toolbar.getByRole('combobox');
  await expect(notes).toHaveCount(0);
  await search.fill(fallbackInstance.model_id);
  await expect(notes).toContainText(/Primary model|主模型/);
  await expect(notes).toContainText(primaryInstance.model_id);
  await expect(notes).toContainText(/Hidden by current filters|当前筛选未显示/);
  await expect(candidateRow(page, fallbackInstance.instance_id).getByRole('radio').last()).toBeChecked();
  await search.clear();
  await supplier.selectOption(primaryInstance.provider_id);
  await expect(notes).toContainText(/Fallback model|兜底模型/);
  await expect(notes).toContainText(fallbackInstance.model_id);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await dialog.screenshot({ path: testInfo.outputPath('runtime-candidate-filtered-1056.png') });
  await toolbar.getByRole('button', { name: /Clear fallback|清除兜底/ }).click();
  await expect(notes).toHaveCount(0);
  await expect(candidateRow(page, primaryInstance.instance_id).getByRole('radio').first()).toBeChecked();
  expect(writes).toHaveLength(0);
  await page.keyboard.press('Escape');
  await configure.click();
  await expect(candidateRow(page, fallbackInstance.instance_id).getByRole('radio').last()).toBeChecked();
  await toolbar.getByRole('button', { name: /Clear fallback|清除兜底/ }).click();
  await dialog.getByRole('button', { name: /Save usage|保存用途/ }).click();
  await expect(dialog).toHaveCount(0);
  expect(writes).toHaveLength(1);
  expect(writes[0].body.profiles).toEqual([expect.objectContaining({
    candidate_instance_ids: [primaryInstance.instance_id],
  })]);
});

test('an invalid hosted runtime contract fails closed instead of rendering an empty workspace', async ({ page }) => {
  await installAdminMocks(page);
  await page.route('**/api/admin/runtime-profiles', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(envelope({
        ...projection(initialProfiles),
        platform_kind: 'typecho',
      })),
    });
  });

  await page.goto('/admin/runtime-profiles');

  const contractAlert = page.getByRole('alert').filter({
    hasText: /加载托管运行配置失败|Failed to load hosted runtime profiles\./,
  });
  await expect(contractAlert).toBeVisible();
  await expect(page.getByText('Hosted runtime profile contract identity mismatch: platform_kind.', { exact: true })).toHaveCount(0);
  await expect(page.getByText(/No hosted runtime profiles|暂无托管运行配置/i)).toHaveCount(0);
  await expect(page.getByRole('heading', { name: /Hosted profile directory|托管配置目录/i })).toHaveCount(0);
  await expect(page.getByRole('button', { name: /Configure candidate chain|配置候选链/i })).toHaveCount(0);
});

test('a superseded connector contract field is rejected instead of accepting dual identity', async ({ page }) => {
  await installAdminMocks(page);
  await page.route('**/api/admin/runtime-profiles', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(envelope({
        ...projection(initialProfiles),
        [['connector', 'contract', 'version'].join('_')]: 'superseded',
      })),
    });
  });

  await page.goto('/admin/runtime-profiles');

  await expect(page.getByRole('alert').filter({
    hasText: /加载托管运行配置失败|Failed to load hosted runtime profiles\./,
  })).toBeVisible();
  await expect(page.getByRole('heading', { name: /Hosted profile directory|托管配置目录/i })).toHaveCount(0);
});

test('cancel and close discard only the dialog draft without writing', async ({ page }) => {
  const writes = await installRuntimeProfilesHarness(page);
  await page.goto('/admin/runtime-profiles?profile=route.classification');
  const selectionNavigations: string[] = [];
  page.on('request', (request) => {
    const url = new URL(request.url());
    if (url.pathname === '/admin/runtime-profiles' && request.headers().rsc === '1'
      && url.searchParams.has('profile')) selectionNavigations.push(url.pathname + url.search);
  });
  const configure = profileRow(page, 'route.classification').getByRole('button', { name: /^Configure$|^配置$/i });
  for (const close of ['cancel', 'escape']) {
    await configure.click();
    const dialog = page.getByRole('dialog');
    await candidateRow(page, 'text.backup').getByRole('radio', { name: /as fallback|设为兜底模型/i }).check();
    if (close === 'cancel') await dialog.getByRole('button', { name: /^Cancel$|^取消$/i }).click();
    else await page.keyboard.press('Escape');
    expect(writes).toHaveLength(0);
    await configure.click();
    await expect(candidateRow(page, 'text.backup').getByRole('radio', { name: /as fallback|设为兜底模型/i })).not.toBeChecked();
    await page.keyboard.press('Escape');
  }
  expect(selectionNavigations, 'dialog selection must not enqueue server navigations').toEqual([]);
  await page.getByRole('main').getByRole('link', { name: /Model suppliers|模型供应商/i }).click();
  await expect(page).toHaveURL(/\/admin\/ai-resources$/);
});

test('runtime profile table and workbench keep the accepted PC density', async ({ page }, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1440, height: 1050 });
  const densityProfiles = structuredClone(initialProfiles);
  densityProfiles[0].candidate_instance_ids = ['text.primary', 'text.backup'];
  densityProfiles[0].tasks = ['text_generation', 'workspace_readonly', 'editorial_notes', 'alt_text_suggest', 'image_generation', 'image_editing'];
  await installRuntimeProfilesHarness(page, { profiles: densityProfiles });
  await page.goto('/admin/runtime-profiles?profile=route.classification');

  const profileTable = page.locator('[data-ui="runtime-profile-table"]');
  await expect(profileTable).toBeVisible();
  await expect(profileTable.getByRole('columnheader')).toHaveCount(5);
  await expect(profileTable.getByRole('columnheader').nth(2)).toHaveText(/Fallback model|兜底模型/i);
  await expect(profileRow(page, 'route.short_text').getByRole('cell').nth(0)).toHaveText('Text Provider · text-model-v1');
  await expect(profileRow(page, 'route.short_text').getByRole('cell').nth(1)).toHaveText('Text Backup · text-model-v2');
  await expect(profileRow(page, 'route.classification').getByRole('cell').nth(1)).toHaveText(/Not assigned|未分配/i);
  await profileTable.screenshot({ path: testInfo.outputPath('runtime-profile-table-1440.png'), animations: 'disabled' });
  await expect(profileTable).toHaveScreenshot('admin-runtime-profiles-table-pc.png', {
    animations: 'disabled',
    caret: 'hide',
    maxDiffPixelRatio: 0.015,
  });

  await profileRow(page, 'route.classification').getByRole('button', { name: /^Configure$|^配置$/i }).click();
  const workbench = page.getByRole('dialog', { name: /Configure candidate chain|配置候选链/i });
  await expect(workbench.locator('[data-ui="admin-configuration-table"]')).toHaveCount(0);
  await expect(workbench.locator('[data-ui="runtime-profile-selected-notes"]')).toHaveCount(0);
  await expect(workbench.locator('[data-ui="runtime-profile-candidate-table"]')).toBeVisible();
  await expect(workbench).toHaveCSS('overflow-y', 'hidden');
  await expect(workbench.locator('[data-content-mode="contained"]')).toBeVisible();
  const modelToolbar = workbench.locator('[data-ui="runtime-profile-model-toolbar"]');
  const candidateTable = workbench.locator('[data-ui="runtime-profile-candidate-table"]');
  const providerFilter = modelToolbar.getByRole('combobox', { name: /Supplier|供应商/i });
  const modelSearch = modelToolbar.getByRole('searchbox', { name: /Search models|搜索模型/i });
  const [toolbarBox, candidateTableBox, providerBox, searchBox] = await Promise.all([
    modelToolbar.boundingBox(),
    candidateTable.boundingBox(),
    providerFilter.boundingBox(),
    modelSearch.boundingBox(),
  ]);
  if (!toolbarBox || !candidateTableBox || !providerBox || !searchBox) {
    throw new Error('Compact model toolbar controls must be visible for geometry validation.');
  }
  expect(toolbarBox.height).toBeLessThanOrEqual(40);
  expect(providerBox.height).toBe(32);
  expect(searchBox.height).toBe(32);
  expect(Math.abs(providerBox.y - searchBox.y)).toBeLessThanOrEqual(1);
  expect(candidateTableBox.y - (toolbarBox.y + toolbarBox.height)).toBeGreaterThanOrEqual(9);
  expect(candidateTableBox.y - (toolbarBox.y + toolbarBox.height)).toBeLessThanOrEqual(11);
  const runtimeScrollOwners = await workbench.evaluate((element) => [element, ...Array.from(element.querySelectorAll<HTMLElement>('*'))]
    .filter((candidate) => {
      const style = window.getComputedStyle(candidate);
      return /(auto|scroll)/.test(style.overflowY) && candidate.scrollHeight > candidate.clientHeight + 1;
    })
    .map((candidate) => candidate.dataset.ui || candidate.tagName.toLowerCase()));
  expect(runtimeScrollOwners.every((owner) => owner === 'runtime-profile-candidate-table')).toBe(true);
  expect(runtimeScrollOwners.length).toBeLessThanOrEqual(1);
  await expect(workbench.getByRole('radio')).toHaveCount(4);
  await expect(candidateRow(page, 'text.unavailable')).not.toBeVisible();
  await workbench.locator('.admin-workbench-dialog').screenshot({ path: testInfo.outputPath('runtime-candidate-normal-1440.png') });
  await workbench.locator('[data-ui="runtime-profile-other-candidates"] > summary').click();
  await expect(workbench.getByRole('radio')).toHaveCount(6);
  await expect(candidateRow(page, 'text.unavailable')).toContainText(/Unavailable|不可用/i);
  await expect(candidateRow(page, 'text.unavailable').getByRole('radio').first()).toBeDisabled();
  await expect(candidateRow(page, 'text.unavailable').getByRole('radio').last()).toBeDisabled();
  await expect(workbench.locator('.admin-workbench-dialog')).toHaveCSS('max-width', '1152px');
  await expect(workbench.locator('.admin-workbench-dialog')).toHaveScreenshot('admin-runtime-profiles-workbench-pc.png', {
    animations: 'disabled',
    caret: 'hide',
    maxDiffPixelRatio: 0.015,
  });
  await page.keyboard.press('Escape');
  for (const width of [1056, 900]) {
    await page.setViewportSize({ width, height: 1050 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await expect(profileRow(page, 'route.short_text').getByRole('button')).toBeInViewport();
    await profileTable.screenshot({ path: testInfo.outputPath(`runtime-profile-table-${width}.png`), animations: 'disabled' });
  }
  const longModel = 'npcink-text:qwen35-9b-instruct-32k-v1';
  const longLabelProjection = projection(densityProfiles);
  longLabelProjection.available_instances.text[1] = { ...fallbackInstance, model_id: longModel };
  await page.route('**/api/admin/runtime-profiles', route => route.fulfill({ json: envelope(longLabelProjection) }));
  await page.reload();
  const fallbackCell = profileRow(page, 'route.short_text').getByRole('cell').nth(1);
  await expect(fallbackCell).toHaveText(`Text Backup · ${longModel}`);
  expect(await fallbackCell.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await profileTable.screenshot({ path: testInfo.outputPath('runtime-profile-table-long-model-900.png'), animations: 'disabled' });
  await profileRow(page, 'route.short_text').getByRole('button').click();
  const tasks = page.locator('[data-ui="runtime-profile-tasks"]');
  await expect(tasks).toBeVisible();
  await expect(tasks.locator('summary')).toHaveCount(0);
  for (const name of [/Generate text|生成文本/, /AI Workspace|AI 工作区/, /Suggest editorial improvements|内容审校建议/, /Suggest image alternative text|生成图片替代文字/, /Generate an image|生成图片/, /Edit an image with a reference|使用参考图编辑图片/]) {
    await expect(tasks).toContainText(name);
  }
  await expect(tasks).not.toContainText(/text_generation|workspace_readonly|audio_summary_script/);
  for (const width of [900, 1440]) {
    await page.setViewportSize({ width, height: 1050 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.getByRole('dialog').screenshot({ path: testInfo.outputPath(`runtime-task-names-${width}.png`), animations: 'disabled' });
  }
  await page.keyboard.press('Escape');
  longLabelProjection.profiles[1].tasks = ['custom_future_task'];
  await page.reload();
  await profileRow(page, 'route.classification').getByRole('button').click();
  await expect(tasks).toContainText(/Unrecognized task: custom_future_task|未识别的任务：custom_future_task/);
});

for (const [locale, width] of [['en', 1440], ['zh-CN', 1056]] as const) {
  test(`selected image model verifies delivery and retries after exact-host approval (${locale})`, async ({ page }, testInfo) => {
    await page.addInitScript(value => localStorage.setItem('locale', value), locale);
    await page.setViewportSize({ width, height: 1050 });
    const writes = await installRuntimeProfilesHarness(page);
    const image = { ...primaryInstance, instance_id: 'image.selected', model_id: 'image-model', model_feature: 'image_generation', endpoint_variant: 'image_generations' };
    const other = { ...image, instance_id: 'image.other', model_id: 'other-image-model' };
    const profile = { ...initialProfiles[0], profile_id: 'wp-ai.image-generation', execution_kind: 'image_generation', candidate_instance_ids: [], tasks: ['image_generation'] };
    const data = projection([...initialProfiles, profile]);
    const repair = { instance_id: image.instance_id, connection_id: 'supplier_image', probe_id: 'probe-image-selected', detected_host: 'images.provider.example', status: 'pending' };
    let probes = 0;
    let approvals = 0;
    const evidence = { capability: 'image_generation', source: 'provider_probe', revision: 'probe', checked_at: new Date().toISOString() };
    await page.route('**/api/admin/runtime-profiles', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback();
      await route.fulfill({ json: envelope({ ...data, available_instances: { ...data.available_instances, image_generation: [
        { ...image, image_host_repair: probes === 1 ? repair : null }, other,
      ] } }) });
    });
    await page.route('**/api/admin/runtime-profiles/capability-probe', async (route) => {
      probes += 1;
      expect(route.request().postDataJSON()).toMatchObject({ capability: 'image_generation', instance_id: image.instance_id });
      if (probes === 1) {
        const error_code = 'runtime_profiles.image_host_approval_required';
        await route.fulfill({ status: 409, json: { ...envelope({ ...evidence, state: 'verification_failed', error_code, image_host_repair: repair }), status: 'error', error_code } });
      } else {
        expect(approvals).toBe(1);
        await route.fulfill({ json: envelope({ ...evidence, state: 'verified', error_code: '', image_host_repair: null }) });
      }
    });
    await page.route('**/api/admin/provider-connections/supplier_image/approve-image-host', async (route) => {
      approvals += 1;
      expect(route.request().postDataJSON()).toEqual({ evidence_probe_id: repair.probe_id });
      await route.fulfill({ json: envelope({ approved_image_output_host: repair.detected_host }) });
    });
    await page.goto('/admin/runtime-profiles');
    const configure = profileRow(page, profile.profile_id).getByRole('button', { name: /^Configure$|^配置$/ });
    await configure.click();
    const dialog = page.getByRole('dialog');
    const selected = candidateRow(page, image.instance_id);
    const verify = selected.getByRole('button', { name: /Verify image generation|验证图片生成/ });
    await expect(dialog.locator('[data-ui="capability-verification-notice"]')).toContainText(/charge|费用/);
    await expect(verify).toBeDisabled();
    await selected.getByRole('radio', { name: /image-model/ }).first().check();
    await verify.click();
    await expect(selected).toContainText(repair.detected_host);
    await expect(candidateRow(page, other.instance_id)).not.toContainText(repair.detected_host);
    await expect(selected).toContainText(/Host approval required|待批准图片域名/);
    await expect(dialog.getByRole('button', { name: /Save usage|保存用途/ })).toBeEnabled();
    await dialog.getByRole('button', { name: /Save usage|保存用途/ }).click();
    expect(writes).toHaveLength(0);
    expect(probes).toBe(1);
    expect(await dialog.evaluate(node => node.scrollWidth <= node.clientWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`image-host-pending-${width}.png`) });
    await selected.getByRole('button', { name: /Approve this exact host|批准此精确域名/ }).click();
    await expect(selected).toContainText(/Host approved|域名已批准/);
    expect(probes).toBe(1);
    await verify.click();
    await expect(selected).toContainText(/Capability verified|能力已验证/);
    expect(probes).toBe(2);
    expect(writes).toHaveLength(0);
    await page.screenshot({ path: testInfo.outputPath(`image-host-verified-${width}.png`) });
  });
}

test('dual purpose image model excludes the editing endpoint from generation while editing remains read-only', async ({ page }) => {
  const writes = await installRuntimeProfilesHarness(page);
  const generated = {
    ...primaryInstance, instance_id: 'image.generate', model_id: 'gpt-image-2.5-flare',
    model_feature: 'image_generation', endpoint_variant: 'image_generations',
  };
  const editable = {
    ...generated, instance_id: 'image.edit',
    endpoint_variant: 'image_edits',
  };
  const profiles = [...structuredClone(initialProfiles), {
    ...initialProfiles[0], profile_id: 'wp-ai.image-editing', execution_kind: 'image_generation',
    label: 'Image editing', availability_state: 'paused', candidate_instance_ids: [editable.instance_id], tasks: ['image_editing'],
  }, {
    ...initialProfiles[0], profile_id: 'wp-ai.image-generation', execution_kind: 'image_generation',
    label: 'Image generation', candidate_instance_ids: [], tasks: ['image_generation'],
  }];
  const data = projection(profiles);
  await page.route('**/api/admin/runtime-profiles', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    await route.fulfill({ json: envelope({ ...data, available_instances: {
      ...data.available_instances, image_generation: [generated, editable],
    } }) });
  });
  let probes = 0;
  await page.route('**/api/admin/runtime-profiles/capability-probe', async (route) => {
    probes += 1;
    await route.abort();
  });
  await page.goto('/admin/runtime-profiles');
  await profileRow(page, 'wp-ai.image-editing').getByRole('button', { name: /View usage|查看用途/ }).click();
  const detail = page.getByRole('dialog', { name: /View usage|查看用途/ });
  await expect(detail).toContainText(/Paused|暂停/);
  await expect(detail.locator('input[type="radio"]')).toHaveCount(0);
  await expect(detail.getByRole('button', { name: /Verify|验证/ })).toHaveCount(0);
  await page.keyboard.press('Escape');
  await profileRow(page, 'wp-ai.image-generation').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  await expect(candidateRow(page, generated.instance_id)).toBeVisible();
  await expect(candidateRow(page, editable.instance_id)).toHaveCount(0);
  expect(probes).toBe(0);
  expect(writes).toHaveLength(0);
});

// Saving text must never dispatch an unrelated, previously failed media probe.
test('text edits save independently of failed image capability and preserve unchanged profiles', async ({ page }) => {
  const writes = await installRuntimeProfilesHarness(page);
  const image = {
    ...primaryInstance,
    instance_id: 'image.kolors',
    model_id: 'Kwai-Kolors/Kolors',
    model_feature: 'image_generation',
    capability_evidence: {
      image_generation: { state: 'failed', source: 'provider_probe', revision: 'failed', checked_at: '2026-10-17T06:00:00Z', error_code: 'provider.budget_configuration_missing' },
    },
  };
  const profiles = [...structuredClone(initialProfiles), {
    ...initialProfiles[0], profile_id: 'wp-ai.image-generation', execution_kind: 'image_generation',
    label: 'Image generation', candidate_instance_ids: [image.instance_id],
  }];
  const data = { ...projection(profiles), available_instances: { ...projection(profiles).available_instances, image_generation: [image] } };
  await page.route('**/api/admin/runtime-profiles', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    await route.fulfill({ json: envelope(data) });
  });
  let probes = 0;
  await page.route('**/api/admin/runtime-profiles/capability-probe', async (route) => {
    probes += 1;
    await route.fulfill({ status: 409, json: { status: 'error', error_code: 'provider.budget_configuration_missing', message: 'budget missing', data: {} } });
  });
  await page.goto('/admin/runtime-profiles');
  await expect(profileRow(page, 'wp-ai.image-generation')).toContainText(/Configuration error|配置异常/);
  await profileRow(page, 'wp-ai.image-generation').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  await expect(candidateRow(page, image.instance_id)).toContainText(/Verification failed|验证失败/);
  await page.keyboard.press('Escape');
  await profileRow(page, 'route.classification').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  await candidateRow(page, 'text.backup').getByRole('radio', { name: /as fallback|设为兜底模型/ }).check();
  await page.getByRole('dialog').getByRole('button', { name: /Save usage|保存用途/ }).click();
  await expect.poll(() => writes.length).toBe(1);
  expect(probes).toBe(0);
  expect(writes[0].body.profiles).toEqual([expect.objectContaining({ profile_id: 'route.classification', candidate_instance_ids: ['text.primary', 'text.backup'] })]);
});


test('failed usage save keeps input and successful save survives reload without changing another usage', async ({ page }) => {
  const writes = await installRuntimeProfilesHarness(page);
  let fail = true;
  await page.route('**/api/admin/runtime-profiles', async (route) => {
    if (route.request().method() === 'PATCH' && fail) {
      fail = false;
      await route.fulfill({ status: 409, json: { ...envelope({}), status: 'error', error_code: 'runtime_profiles.conflict', message: 'Please retry this usage save.' } });
    } else await route.fallback();
  });
  await page.goto('/admin/runtime-profiles?provider=provider_backup');
  await profileRow(page, 'route.classification').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('combobox', { name: /Supplier|供应商/ })).toHaveValue('provider_backup');
  await candidateRow(page, 'text.backup').getByRole('radio', { name: /as fallback|设为兜底模型/ }).check();
  await dialog.getByText(/Advanced settings|高级设置/, { exact: true }).click();
  await dialog.getByRole('spinbutton', { name: /Timeout|超时/ }).fill('40');
  await dialog.getByRole('button', { name: /Back to candidate chain|返回候选链/ }).click();
  await dialog.getByRole('button', { name: /Save usage|保存用途/ }).click();
  await expect(dialog.getByRole('alert')).toBeVisible();
  await expect(candidateRow(page, 'text.backup').getByRole('radio', { name: /as fallback|设为兜底模型/ })).toBeChecked();
  await dialog.getByRole('button', { name: /Save usage|保存用途/ }).click();
  await expect(dialog).toHaveCount(0);
  expect(writes).toHaveLength(1);
  expect(writes[0].body.profiles).toEqual([expect.objectContaining({ timeout_ms: 40000 })]);
  await page.reload();
  await expect(profileRow(page, 'route.classification')).toContainText('text-model-v2');
  await expect(profileRow(page, 'route.short_text')).not.toContainText('text-model-v2');
  await expect(page.locator('[data-ui="automatic-runtime-profile"]')).toHaveCount(0);
  await expect(page.getByText(/Automatic model selection|自动选模/)).toHaveCount(0);
});

test('text usage can choose an image-input text model without starting capability verification', async ({ page }) => {
  await installRuntimeProfilesHarness(page);
  let probes = 0;
  const multimodal = { ...primaryInstance, instance_id: 'deepseek.flash', provider_id: 'deepseek', provider_display_name: 'DeepSeek', model_id: 'deepseek/deepseek-flash', upstream_model_id: 'deepseek-flash', model_feature: 'vision', capability_tags: ['vision'], capability_evidence: {} };
  const data = { ...projection(initialProfiles), available_instances: { ...projection(initialProfiles).available_instances, vision: [multimodal] } };
  await page.route('**/api/admin/runtime-profiles', route => route.fulfill({ json: envelope(data) }));
  await page.route('**/api/admin/runtime-profiles/capability-probe', async route => { probes += 1; await route.abort(); });
  await page.setViewportSize({ width: 1056, height: 900 });
  await page.goto('/admin/runtime-profiles');
  await profileRow(page, 'route.short_text').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  const dialog = page.getByRole('dialog');
  const row = dialog.getByRole('row').filter({ hasText: 'deepseek-flash' });
  await expect(row).toBeVisible();
  await expect(row).not.toHaveText('deepseek/deepseek-flash');
  await row.getByRole('radio', { name: /Use .* as primary|设为主模型|用作主模型/ }).check();
  await expect(dialog.getByRole('button', { name: /Save usage|保存用途/ })).toBeEnabled();
  expect(probes).toBe(0);
  await dialog.getByRole('button', { name: /^Cancel$|^取消$/ }).click();
});

for (const width of [1056, 1440]) {
  test(`candidate disclosure preserves selected problems and text eligibility at PC ${width}`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: width === 1056 ? 733 : 1050 });
    const profiles = structuredClone(initialProfiles);
    profiles[1].candidate_instance_ids = ['text.unavailable'];
    const writes = await installRuntimeProfilesHarness(page, { profiles, additionalInstances: [configuredVisionCandidate] });
    await page.goto('/admin/runtime-profiles');
    await profileRow(page, 'route.classification').getByRole('button', { name: /^Configure$|^配置$/ }).click();
    const dialog = page.getByRole('dialog');
    const current = dialog.locator('[data-ui="runtime-profile-current-candidates"]');
    const retained = dialog.locator('[data-ui="runtime-profile-other-candidates"]');
    await expect(current.locator('[data-instance-id="text.unavailable"]')).toBeVisible();
    await expect(current.locator('[data-instance-id="text.unavailable"]')).toContainText(/Unavailable|不可用/);
    await expect(candidateRow(page, configuredVisionCandidate.instance_id)).not.toBeVisible();
    await expect(dialog.getByRole('button', { name: /Save usage|保存用途/ })).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`candidates-default-${width}.png`) });
    await retained.locator('summary').click();
    await expect(retained.getByRole('link', { name: /Manage suppliers|管理供应商/ })).toHaveAttribute('href', '/admin/ai-resources');
    const primary = candidateRow(page, configuredVisionCandidate.instance_id).getByRole('radio', { name: /as primary|设为主模型/ });
    await expect(primary).toBeEnabled();
    await primary.check();
    await expect(current.locator(`[data-instance-id="${configuredVisionCandidate.instance_id}"]`)).toBeVisible();
    await expect(current.locator(`[data-instance-id="${configuredVisionCandidate.instance_id}"]`)).toContainText(/Catalog unconfirmed|目录未确认/);
    await page.screenshot({ path: testInfo.outputPath(`candidates-expanded-${width}.png`) });
    await dialog.getByRole('button', { name: /Save usage|保存用途/ }).click();
    await expect(dialog).toHaveCount(0);
    expect(writes).toHaveLength(1);
    expect(writes[0].body.profiles).toMatchObject([{ profile_id: 'route.classification', candidate_instance_ids: [configuredVisionCandidate.instance_id] }]);
    expect(writes[0].body.profiles).toHaveLength(1);
    await page.reload();
    await expect(profileRow(page, 'route.classification')).toContainText('gpt-5.6-sol');
  });
}

test('browser back confirmation handles Escape above the runtime draft', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 1050 });
  const writes = await installRuntimeProfilesHarness(page);
  await page.goto('/admin');
  await page.locator('a[href="/admin/runtime-profiles"]').first().click();
  await page.setViewportSize({ width: 900, height: 1050 });
  await profileRow(page, 'route.classification').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  await candidateRow(page, 'text.backup').getByRole('radio', { name: /as fallback|设为兜底模型/ }).check();
  await page.evaluate(() => window.history.back());
  const confirmation = page.getByRole('dialog', { name: /Leave with unsaved changes|放弃未保存/ });
  await expect(confirmation).toBeVisible();
  await confirmation.getByRole('button', { name: /^Cancel$|^取消$/ }).focus();
  await page.keyboard.press('Tab');
  expect(await confirmation.evaluate((element) => element.contains(document.activeElement))).toBe(true);
  await page.screenshot({ path: testInfo.outputPath('runtime-history-confirmation-pc-900.png') });
  await page.keyboard.press('Escape');
  await expect(confirmation).toBeHidden();
  await expect(page.getByRole('dialog')).toHaveCount(1);
  await expect(candidateRow(page, 'text.backup').getByRole('radio', { name: /as fallback|设为兜底模型/ })).toBeChecked();
  await expect(page).toHaveURL(/\/admin\/runtime-profiles/);
  await page.evaluate(() => window.history.back());
  await confirmation.getByRole('button', { name: /Discard and leave|放弃并离开/ }).click();
  await expect(page).toHaveURL(/\/admin$/);
  expect(writes).toHaveLength(0);
});

for (const failure of ['network', 'timeout', 'malformed'] as const) {
  test(`runtime recovery reads without replay after ${failure} save and retains draft`, async ({ page }, testInfo) => {
    await installRuntimeProfilesHarness(page);
    await page.setViewportSize({ width: failure === 'network' ? 1056 : 1440, height: 900 });
    let profiles = structuredClone(initialProfiles);
    let failReads = false;
    let writes = 0;
    let reads = 0;
    await page.route('**/api/admin/runtime-profiles', async (route) => {
      if (route.request().method() === 'GET') {
        reads += 1;
        await route.fulfill({ status: failReads ? 503 : 200, json: failReads
          ? { ...envelope({}), status: 'error', error_code: 'test.read_unavailable' }
          : envelope(projection(profiles)) });
        return;
      }
      writes += 1;
      const submitted = route.request().postDataJSON().profiles;
      expect(submitted).toHaveLength(1);
      profiles = profiles.map((profile) => ({ ...profile, ...submitted.find((item: { profile_id: string }) => item.profile_id === profile.profile_id) }));
      failReads = true;
      if (failure === 'network') await route.abort('failed');
      if (failure === 'malformed') await route.fulfill({ json: envelope({ profiles: null }) });
      // A held response exercises the real API client's 12-second deadline.
    });
    await page.goto('/admin/runtime-profiles');
    await profileRow(page, 'route.short_text').getByRole('button', { name: /^Configure$|^配置$/ }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByText(/Advanced settings|高级设置/, { exact: true }).click();
    const timeout = dialog.getByRole('spinbutton', { name: /Timeout|超时/ });
    await timeout.fill('40');
    await dialog.getByRole('button', { name: /Back to candidate chain|返回候选链/ }).click();
    await dialog.getByRole('button', { name: /Save usage|保存用途/ }).click();
    const recover = dialog.getByRole('button', { name: /Read latest state|读取最新状态/ });
    await expect(recover).toBeEnabled({ timeout: 18000 });
    await dialog.getByRole('button', { name: /Advanced settings|高级设置/ }).click();
    await expect(timeout).toHaveValue('40');
    await expect(timeout).toBeDisabled();
    await expect(dialog.getByRole('button', { name: /Back to candidate chain|返回候选链/ })).toBeFocused();
    await page.keyboard.press('Escape');
    await recover.click();
    await expect.poll(() => reads).toBe(3);
    await expect(recover).toBeEnabled();
    expect(writes).toBe(1);
    await page.screenshot({ path: testInfo.outputPath(`runtime-recovery-${failure}.png`) });
    failReads = false;
    await recover.click();
    await dialog.getByRole('button', { name: /Advanced settings|高级设置/ }).click();
    await expect(timeout).toBeEnabled();
    await expect(timeout).toHaveValue('40');
    await dialog.getByRole('button', { name: /Back to candidate chain|返回候选链/ }).click();
    await expect(dialog).toContainText(/Latest state read|已读取最新状态/);
    await dialog.getByRole('button', { name: /Save usage|保存用途/ }).click();
    await expect(dialog).toHaveCount(0);
    expect(writes).toBe(1);
  });
}

test('policy recovery only reads, retains its draft, and validates each required time', async ({ page }, testInfo) => {
  await installRuntimeProfilesHarness(page);
  let writes = 0;
  let failReads = false;
  const policy = { enabled: false, status: 'disabled', config: { window_start: '01:00', window_end: '06:00', daily_limit: 100 } };
  await page.route('**/api/admin/service-settings**', async (route) => {
    if (route.request().method() === 'PATCH') {
      writes += 1;
      Object.assign(policy.config, route.request().postDataJSON());
      failReads = true;
      await route.abort('failed');
      return;
    }
    await route.fulfill({ status: failReads ? 503 : 200, json: failReads
      ? { ...envelope({}), status: 'error', error_code: 'test.read_unavailable' }
      : envelope({ settings: { media_recognition_policy: policy, platform_preferences: { config: { timezone: 'Asia/Shanghai' } } } }) });
  });
  await page.goto('/admin/runtime-profiles');
  await page.locator('[data-ui="media-recognition-policy"]').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  const section = page.getByRole('dialog', { name: /Site media recognition|站内媒体识别/ });
  // Wait for the dialog's initial focus before asserting validation during editing.
  await expect(section.locator('[data-ui="admin-workbench-close"]')).toBeFocused();
  const start = section.getByLabel(/Window start|开始时间/);
  const end = section.getByLabel(/Window end|结束时间/);
  const save = section.getByRole('button', { name: /Save recognition policy|保存识别策略/ });
  await start.fill('');
  await expect(section.getByRole('alert')).toHaveCount(0);
  await end.focus();
  await expect(save).toBeDisabled();
  await expect(section).toContainText(/start time in HH:mm|HH:mm 格式的开始时间/);
  await start.fill('02:00');
  await end.fill('');
  await expect(section.getByRole('alert')).toHaveCount(0);
  await start.focus();
  await expect(save).toBeDisabled();
  await expect(section).toContainText(/end time in HH:mm|HH:mm 格式的结束时间/);
  await end.fill('02:00');
  await expect(save).toBeDisabled();
  await end.fill('06:00');
  await expect(save).toBeEnabled(); // Disabled policy does not require a model.
  expect(writes).toBe(0);
  await save.click();
  const recover = section.getByRole('button', { name: /Read latest state|读取最新状态/ });
  await expect(recover).toBeEnabled();
  await expect(start).toBeDisabled();
  await section.getByRole('button', { name: /^Retry$|^重试$/ }).click();
  await expect(recover).toBeEnabled();
  expect(writes).toBe(1);
  await page.screenshot({ path: testInfo.outputPath('policy-recovery.png'), fullPage: true });
  await page.keyboard.press('Escape');
  const overview = page.locator('[data-ui="media-recognition-policy"]');
  await expect(overview).toContainText(/Unknown|未知/);
  await expect(overview).toContainText(/save result is unknown|保存结果待确认/);
  await overview.getByRole('button', { name: /^Configure$|^配置$/ }).click();
  await expect(start).toHaveValue('02:00');
  failReads = false;
  await recover.click();
  await expect(start).toBeEnabled();
  await expect(start).toHaveValue('02:00');
  await expect(save).toBeDisabled();
  expect(writes).toBe(1);
});

test('runtime explicit rejection retains an editable draft without reconciliation', async ({ page }) => {
  await installRuntimeProfilesHarness(page);
  let writes = 0;
  await page.route('**/api/admin/runtime-profiles', async (route) => {
    if (route.request().method() === 'GET') { await route.fallback(); return; }
    writes += 1;
    await route.fulfill({ status: 409, json: { ...envelope({}), status: 'error', error_code: 'runtime_profiles.invalid_candidate' } });
  });
  await page.goto('/admin/runtime-profiles');
  await profileRow(page, 'route.short_text').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByText(/Advanced settings|高级设置/, { exact: true }).click();
  const timeout = dialog.getByRole('spinbutton', { name: /Timeout|超时/ });
  await timeout.fill('40');
  await dialog.getByRole('button', { name: /Back to candidate chain|返回候选链/ }).click();
  await dialog.getByRole('button', { name: /Save usage|保存用途/ }).click();
  await expect(dialog.getByRole('alert')).toBeVisible();
  await dialog.getByRole('button', { name: /Advanced settings|高级设置/ }).click();
  await expect(dialog.getByRole('alert')).toBeVisible();
  await expect(timeout).toBeEnabled();
  await expect(timeout).toHaveValue('40');
  await expect(page.locator('[data-ui="runtime-profile-write-recovery"]')).toHaveCount(0);
  expect(writes).toBe(1);
});


test('runtime secondary entries preserve context and the media draft across PC panels', async ({ page }, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await installRuntimeProfilesHarness(page);
  await page.goto('/admin/runtime-profiles');
  const media = page.locator('[data-ui="media-recognition-policy"]');
  const configure = media.getByRole('button', { name: /^Configure$|^配置$/ });
  const title = media.getByText(/^(Site media recognition|站内媒体识别)$/);
  for (const width of [1440, 1056, 900, 1912]) {
    await page.setViewportSize({ width, height: 1050 });
    await expect(media).toContainText('01:00-06:00');
    await expect(media).toContainText('Asia/Shanghai');
    await expect(media).not.toContainText('text-model-v1');
    await expect(configure).toBeVisible();
    const [valuesBox, configureBox, titleBox] = await Promise.all([media.locator('dl').boundingBox(), configure.boundingBox(), title.boundingBox()]);
    expect(Math.abs(titleBox!.y + titleBox!.height / 2 - configureBox!.y - configureBox!.height / 2)).toBeLessThan(2);
    expect(configureBox!.x).toBeGreaterThan(titleBox!.x + titleBox!.width);
    expect(valuesBox!.y).toBeGreaterThanOrEqual(configureBox!.y + configureBox!.height);

    await expect(media).toContainText(/100 images\/day|100 张\/日/);
    await expect(page.locator('main details')).toHaveCount(0);
    await expect(page.getByRole('tab')).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
    await page.screenshot({ path: testInfo.outputPath(`runtime-entries-${width}.png`), animations: 'disabled', fullPage: true });
  }
  const records = page.getByRole('button', { name: /Verification records|验证记录/ });
  await records.focus();
  await page.keyboard.press('Enter');
  const history = page.getByRole('dialog', { name: /Capability verification history|能力验证历史/ });
  await expect(history).toContainText(/No capability probes|还没有能力验证/);
  await page.keyboard.press('Shift+Tab');
  await expect(history.getByRole('button', { name: /Close|关闭/ })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(records).toBeFocused();
  const technical = page.getByRole('button', { name: /Technical information|技术信息/ });
  await technical.click();
  await expect(page.getByRole('dialog')).toContainText('wordpress_operation.v1');
  await page.keyboard.press('Escape');
  await expect(technical).toBeFocused();
  await configure.click();
  const editor = page.getByRole('dialog', { name: /Site media recognition|站内媒体识别/ });
  const limit = editor.getByRole('spinbutton', { name: /Daily image limit|每日图片上限/ });
  await limit.fill('25');
  await page.keyboard.press('Escape');
  await expect(configure).toBeFocused();
  await expect(media).toContainText(/Unsaved|未保存/);
  await expect(media).toContainText(/100 images\/day|100 张\/日/);
  await expect(media).not.toContainText(/25 images\/day|25 张\/日/);
  await configure.click();
  await expect(limit).toHaveValue('25');
  await page.setViewportSize({ width: 1056, height: 900 });
  await page.screenshot({ path: testInfo.outputPath('media-editor-draft-1056.png'), animations: 'disabled' });
  await page.keyboard.press('Escape');
  await expect(media).toContainText(/Unsaved|未保存/);
  await configure.click();
  await limit.fill('0');
  await page.keyboard.press('Escape');
  await expect(media.getByRole('alert')).toContainText(/1 to 10000|1–10000|1 到 10000/);
  await configure.click();
  await expect(limit).toHaveValue('0');
});


test('an empty usage directory retains its independent evidence entries', async ({ page }) => {
  await installRuntimeProfilesHarness(page, { profiles: [] });
  await page.goto('/admin/runtime-profiles');
  await expect(page.getByText(/No hosted runtime profiles|暂无托管运行配置/)).toBeVisible();
  await page.getByRole('button', { name: /Verification records|验证记录/ }).click();
  await expect(page.getByRole('dialog')).toContainText(/No capability probes|还没有能力验证/);
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: /View candidate models|查看候选模型/ })).toHaveCount(0);
});

test('advanced settings use a compact dialog and return to the candidate draft without writing', async ({ page }, testInfo) => {
  const evidence = observeAdminBrowserEvidence(page);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const writes = await installRuntimeProfilesHarness(page);
  await page.goto('/admin/runtime-profiles');
  await profileRow(page, 'route.short_text').getByRole('button').click();
  const dialog = page.getByRole('dialog');
  const trigger = dialog.getByRole('button', { name: /Advanced settings|高级设置/ });
  const timeout = dialog.getByRole('spinbutton', { name: /Timeout|超时/ });
  const retries = dialog.getByRole('spinbutton', { name: /Retries|重试次数/ });
  const search = dialog.getByRole('searchbox', { name: /Search models|搜索模型/ });
  await search.fill('text-model-v2');
  await candidateRow(page, 'text.backup').getByRole('radio', { name: /as fallback|设为兜底模型/ }).check();
  await expect(dialog.locator('summary').filter({ hasText: /Advanced settings|高级设置/ })).toHaveCount(0);
  for (const width of [1440, 1056, 900]) {
    await page.setViewportSize({ width, height: 1050 });
    await dialog.screenshot({ path: testInfo.outputPath(`candidate-text-action-${width}.png`), animations: 'disabled' });
    await trigger.focus();
    await page.keyboard.press('Enter');
    await expect(dialog).toHaveAccessibleName(/Advanced settings|高级设置/);
    await expect(page.getByRole('dialog')).toHaveCount(1);
    await expect(timeout).toBeFocused();
    expect((await dialog.locator('[data-width="compact"]').boundingBox())!.width).toBeLessThanOrEqual(960);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await dialog.screenshot({ path: testInfo.outputPath(`advanced-settings-${width}.png`), animations: 'disabled' });
    await timeout.fill('40');
    await retries.fill('1');
    await dialog.getByRole('checkbox').uncheck();
    await page.keyboard.press('Escape');
    await expect(dialog).toHaveAccessibleName(/Configure candidate chain|配置候选链/);
    await expect(trigger).toBeFocused();
    await expect(trigger).toContainText(/Unsaved|未保存/);
    await expect(search).toHaveValue('text-model-v2');
    await expect(candidateRow(page, 'text.backup').getByRole('radio', { name: /as fallback|设为兜底模型/ })).toBeChecked();
    expect(writes).toHaveLength(0);
  }
  await trigger.click();
  await expect(timeout).toBeFocused();
  await expect(timeout).toHaveValue('40');
  await expect(retries).toHaveValue('1');
  await expect(dialog.getByRole('checkbox')).not.toBeChecked();
  await timeout.fill('0');
  await expect(dialog.getByRole('alert')).toHaveCount(0);
  await retries.focus();
  await expect(dialog.getByRole('alert')).toContainText(/whole number|整数/);
  await page.keyboard.press('Escape');
  await expect(dialog.getByRole('alert')).toBeVisible();
  await dialog.getByRole('button', { name: /Save usage|保存用途/ }).click();
  await expect(dialog).toHaveAccessibleName(/Advanced settings|高级设置/);
  await expect(timeout).toBeFocused();
  expect(writes).toHaveLength(0);
  await timeout.fill('40');
  await retries.fill('2');
  await expect(dialog.getByRole('alert')).toHaveCount(0);
  await timeout.focus();
  await expect(dialog.getByRole('alert')).toBeVisible();
  await page.keyboard.press('Escape');
  await dialog.getByRole('button', { name: /Save usage|保存用途/ }).click();
  await expect(dialog).toHaveAccessibleName(/Advanced settings|高级设置/);
  await expect(timeout).toBeFocused();
  expect(writes).toHaveLength(0);
  await retries.fill('1');
  await expect(timeout).toHaveValue('40');
  await expect(retries).toHaveValue('1');
  await dialog.getByRole('button', { name: /Back to candidate chain|返回候选链/ }).click();
  await expect(trigger).toBeFocused();
  await dialog.getByRole('button', { name: /Cancel|取消/ }).click();
  expect(writes).toHaveLength(0);
  await profileRow(page, 'route.short_text').getByRole('button').click();
  await trigger.click();
  await expect(timeout).toBeFocused();
  await expect(timeout).toHaveValue(String(initialProfiles[0].timeout_ms / 1000));
  await timeout.fill('40');
  await retries.fill('1');
  await dialog.getByRole('checkbox').uncheck();
  await dialog.getByRole('button', { name: /Back to candidate chain|返回候选链/ }).click();
  await dialog.getByRole('button', { name: /Save usage|保存用途/ }).click();
  await expect(dialog).toHaveCount(0);
  expect(writes).toHaveLength(1);
  expect(writes[0].body.profiles).toEqual([expect.objectContaining({ timeout_ms: 40000, max_retries: 1, allow_fallback: false })]);
  expect(evidence.consoleErrors).toEqual([]);
  writeFileSync(testInfo.outputPath('advanced-settings-review.json'), JSON.stringify({
    route: '/admin/runtime-profiles', page_model: 'configuration',
    source_revision: execFileSync('git', ['rev-parse', 'HEAD'], { encoding: 'utf8' }).trim(),
    source_dirty: true, data_mode: 'mocked', viewports: [1440, 1056, 900],
    tested_states: ['candidate draft', 'advanced dialog', 'Escape return', 'invalid hidden fields', 'cancel discards', 'single usage PATCH'],
    results: { one_dialog: 'pass', focus_return: 'pass', no_overflow: 'pass', draft_preserved: 'pass', invalid_save_blocked: 'pass' },
    console_errors: evidence.consoleErrors, network_failures: evidence.networkFailures,
    human_acceptance: 'pending',
  }, null, 2));
});


for (const locale of ['en', 'zh']) {
  test(`applicable tasks stay visible beside runtime configuration in ${locale}`, async ({ page }, testInfo) => {
    const browserEvidence = observeAdminBrowserEvidence(page);
    await page.addInitScript(value => localStorage.setItem('locale', value), locale);
    const profiles = structuredClone(initialProfiles);
    await installRuntimeProfilesHarness(page, { profiles });
    await page.goto('/admin/runtime-profiles');
    await profileRow(page, 'route.short_text').getByRole('button', { name: /^Configure$|^配置$/i }).click();
    const scope = page.locator('[data-ui="runtime-profile-tasks"]');
    await expect(scope.locator('summary')).toHaveCount(0);
    await expect(scope).toContainText(/Generate text|生成文本/);
    await expect(scope).toContainText(/AI Workspace|AI 工作区/);
    await expect(scope).not.toContainText(/title_generation|生成文章标题|Generate an article title|audio_summary_script/);
    for (const width of [1440, 1056]) {
      await page.setViewportSize({ width, height: width === 1440 ? 1050 : 900 });
      await expect(scope).toBeInViewport();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
      await testInfo.attach(`task-scope-${locale}-${width}`, { body: await page.screenshot({ path: testInfo.outputPath(`task-scope-${locale}-${width}.png`) }), contentType: 'image/png' });
    }
    expect(browserEvidence.consoleErrors).toEqual([]);
    writeFileSync(testInfo.outputPath('task-scope-review.json'), JSON.stringify({
      route: '/admin/runtime-profiles', page_model: 'configuration', scope: 'task scope visibility only',
      source_revision: execFileSync('git', ['rev-parse', 'HEAD'], { encoding: 'utf8' }).trim(), source_dirty: true,
      environment: process.env.NPCINK_CLOUD_FRONTEND_BASE_URL || 'local', data_mode: 'mocked', viewports: [{ width: 1440, height: 1050 }, { width: 1056, height: 900 }],
      tested_states: ['ready', 'dialog', 'generic text and read-only workspace', 'pc-narrow'],
      results: { visible_scope: 'pass', no_toggle: 'pass', no_horizontal_overflow: 'pass', technical_update_time_retained: 'pass', human_visual_review: 'review_required' },
      screenshot_paths: [`task-scope-${locale}-1440.png`, `task-scope-${locale}-1056.png`],
      console_errors: browserEvidence.consoleErrors, network_failures: browserEvidence.networkFailures, human_acceptance: 'pending',
    }, null, 2));
  });
}

for (const failure of [
  { status: 504, code: 'proxy.admin_capability_probe_timeout' },
  { status: 502, code: 'proxy.admin_post_unreachable' },
]) {
  test(`image probe ${failure.code} keeps its result unconfirmed without retrying`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1440, height: 1050 });
    const profiles = [{
      ...initialProfiles[0], profile_id: 'image.ai', label: 'Image generation',
      execution_kind: 'image_generation', tasks: ['image_generation'],
      candidate_instance_ids: [], timeout_ms: 90000, max_timeout_ms: 120000, status: 'needs_candidates',
    }];
    const image = {
      ...primaryInstance, instance_id: 'image.candidate', model_id: 'gpt-image-2.5-flare',
      model_feature: 'image_generation', capability_tags: ['image_generation'],
    };
    const writes = await installRuntimeProfilesHarness(page, { profiles });
    const imageProjection = {
      ...projection(profiles),
      available_instances: { ...projection(profiles).available_instances, image_generation: [image] },
    };
    await page.route('**/api/admin/runtime-profiles', route => route.fulfill({
      contentType: 'application/json', body: JSON.stringify(envelope(imageProjection)),
    }));
    let probes = 0;
    await page.route('**/api/admin/runtime-profiles/capability-probe', async route => {
      probes += 1;
      expect(route.request().postDataJSON()).toMatchObject({ capability: 'image_generation', timeout_ms: 90000 });
      await route.fulfill({ status: failure.status, contentType: 'application/json', body: JSON.stringify({
        ...envelope({}, 'Capability verification response unavailable'), status: 'error', error_code: failure.code,
      }) });
    });
    await page.goto('/admin/runtime-profiles');
    await profileRow(page, 'image.ai').getByRole('button').click();
    const dialog = page.getByRole('dialog', { name: /Configure candidate chain|配置候选链/i });
    const candidate = candidateRow(page, image.instance_id);
    const primary = candidate.getByRole('radio', { name: /primary|主模型/i });
    await primary.check();
    const verify = candidate.getByRole('button', { name: /Verify image|验证图片/i });
    await verify.click();
    const alert = dialog.locator('[data-ui="runtime-profile-probe-error"]');
    await expect(alert).toContainText(image.model_id);
    await expect(alert).toContainText(failure.code);
    await expect(alert).toContainText(/result is unconfirmed|结果尚未确认/i);
    await expect(alert).toContainText(/backend may still finish|后端可能仍会完成/i);
    await expect(alert).toContainText(/latest verification status|最新验证状态/i);
    await expect(alert).not.toContainText(/Check the Provider configuration|请检查 Provider 配置/i);
    await expect(primary).toBeChecked();
    await expect(verify).toBeEnabled();
    expect(probes).toBe(1);
    expect(writes).toHaveLength(0);
    for (const width of [1440, 900]) {
      await page.setViewportSize({ width, height: 1050 });
      await expect(alert).toBeVisible();
      const [dialogBox, alertBox] = await Promise.all([dialog.boundingBox(), alert.boundingBox()]);
      expect(alertBox!.x).toBeGreaterThanOrEqual(dialogBox!.x);
      expect(alertBox!.x + alertBox!.width).toBeLessThanOrEqual(dialogBox!.x + dialogBox!.width);
      await page.screenshot({ path: testInfo.outputPath(`probe-unconfirmed-${width}.png`), fullPage: true });
    }
    expect(probes).toBe(1);
  });
}

test('blocked text slots stay visible and survive a settings-only save', async ({ page }, testInfo) => {
  await page.addInitScript(() => localStorage.setItem('locale', 'zh-CN'));
  const profiles = structuredClone(initialProfiles);
  profiles[0].candidate_instance_ids = [primaryInstance.instance_id, fallbackInstance.instance_id];
  const blocked = {
    instance_id: primaryInstance.instance_id,
    provider_id: primaryInstance.provider_id,
    provider_display_name: primaryInstance.provider_display_name,
    model_id: 'gpt-6.2-sol',
    reason: 'unhealthy',
  };
  const writes = await installRuntimeProfilesHarness(page, {
    profiles,
    additionalInstances: [
      { ...fallbackInstance, instance_id: 'text.degraded', model_id: 'degraded-model', health_status: 'degraded' },
      { ...fallbackInstance, instance_id: 'text.unknown', model_id: 'gateway/xai/model', upstream_model_id: 'xai/model', health_status: 'unknown' },
    ],
    decorateProjection(result) {
      const profile = result.profiles[0];
      result.profiles = [Object.assign({ ...profile }, {
        configured_candidate_instance_ids: profile.candidate_instance_ids,
        candidate_instance_ids: profile.candidate_instance_ids.filter((id) => id !== blocked.instance_id),
        blocked_candidates: [blocked],
      }), ...result.profiles.slice(1)];
      result.available_instances.text = result.available_instances.text
        .filter((instance) => instance.instance_id !== blocked.instance_id)
        .map((instance) => instance.instance_id === fallbackInstance.instance_id
          ? { ...instance, health_observation: 'no_recent_calls' } : instance);
      result.unavailable_models = [blocked, {
        ...blocked,
        instance_id: '',
        model_id: 'gpt-6.1-sol',
        reason: 'not_in_runtime_catalog',
      }];
    },
  });
  await page.setViewportSize({ width: 1440, height: 1050 });
  await page.goto('/admin/runtime-profiles');
  const row = profileRow(page, 'route.short_text');
  await expect(row.getByRole('cell').nth(0)).toContainText('gpt-6.2-sol');
  await expect(row.getByRole('cell').nth(0)).toContainText(/Skipped at runtime|运行时暂时跳过/i);
  await expect(row.getByRole('cell').nth(1)).toContainText(/Health unconfirmed · selectable|健康状态未确认 · 仍可选/i);
  await page.screenshot({ path: testInfo.outputPath('runtime-blocked-1440.png') });
  await row.getByRole('button', { name: /^Configure$|^配置$/ }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.locator('[data-ui="runtime-profile-model-block"]')).toBeVisible();
  await expect(dialog.locator('[data-ui="runtime-profile-excluded-models"]')).toHaveCount(0);
  await expect(dialog.getByRole('link', { name: /Runtime diagnostics|运行排障/i })).toHaveAttribute('href', `/admin/ai-resources?${new URLSearchParams({ evidence_provider: blocked.provider_id, evidence_model: blocked.model_id })}#provider-model-health`);
  const search = dialog.getByRole('searchbox', { name: /Search models|搜索模型/i });
  const fallback = candidateRow(page, fallbackInstance.instance_id);
  await expect(fallback.getByText('健康状态未确认 · 仍可选', { exact: true })).toBeVisible();
  await expect(fallback.getByRole('radio').first()).toBeEnabled();
  await expect(fallback.getByRole('radio').last()).toBeChecked();
  await expect(fallback.getByRole('link', { name: /查看近期调用/ })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('runtime-health-pending-1440.png') });
  await page.setViewportSize({ width: 1056, height: 800 });
  await search.fill('xai/model');
  const unknown = candidateRow(page, 'text.unknown');
  const recentCalls = unknown.getByRole('link', { name: /查看近期调用/ });
  await expect(unknown.getByText('健康状态未确认 · 仍可选', { exact: true })).toBeVisible();
  await expect(unknown.getByRole('radio').first()).toBeEnabled();
  const evidencePath = '/admin/ai-resources?evidence_provider=provider_backup&evidence_model=gateway%2Fxai%2Fmodel';
  await expect(recentCalls).toHaveAttribute('href', `${evidencePath}#provider-model-health`);
  await expect(recentCalls).toHaveAttribute('target', '_blank');
  const evidenceRoute = `**${evidencePath}`;
  await page.context().route(evidenceRoute, (route) => route.fulfill({ contentType: 'text/html', body: '<title>Evidence target</title>' }));
  const [evidenceTab] = await Promise.all([page.waitForEvent('popup'), recentCalls.click()]);
  await expect(evidenceTab).toHaveURL((url) => `${url.pathname}${url.search}${url.hash}` === `${evidencePath}#provider-model-health`);
  await evidenceTab.close();
  await page.context().unroute(evidenceRoute);
  await expect(dialog).toBeVisible();
  await expect(search).toHaveValue('xai/model');
  expect(writes).toHaveLength(0);
  await page.screenshot({ path: testInfo.outputPath('runtime-health-pending-1056.png') });
  await search.fill('degraded-model');
  const degraded = candidateRow(page, 'text.degraded');
  await expect(degraded.getByText(/Degraded health.*selectable|健康度下降.*仍可选/i)).toBeVisible();
  await expect(degraded.getByRole('radio').first()).toBeEnabled();
  const degradedCalls = degraded.getByRole('link', { name: /查看近期调用/ });
  await expect(degradedCalls).toBeVisible();
  await expect(degradedCalls).toHaveAttribute('href', '/admin/ai-resources?evidence_provider=provider_backup&evidence_model=degraded-model#provider-model-health');
  await expect(degradedCalls).toHaveAttribute('target', '_blank');
  await page.screenshot({ path: testInfo.outputPath('runtime-health-degraded-1056.png') });
  await search.fill('gpt-6.1-sol');
  const excluded = dialog.locator('[data-ui="runtime-profile-excluded-models"]');
  await expect(excluded.getByText('gpt-6.1-sol', { exact: false })).toBeVisible();
  await expect(excluded.getByText(/No synced runtime instance|没有对应实例/i)).toBeVisible();
  await expect(excluded.getByText(/Not selectable|^不可选$/i)).toBeVisible();
  const supplierLink = excluded.getByRole('link', { name: /Manage suppliers|管理供应商/i });
  const supplierPath = `/admin/ai-resources?${new URLSearchParams({ q: blocked.provider_id, supplier: blocked.provider_id, model: 'gpt-6.1-sol' })}`;
  await expect(supplierLink).toHaveAttribute('href', supplierPath);
  await expect(supplierLink).toHaveAttribute('target', '_blank');
  const supplierRoute = `**${supplierPath}`;
  await page.context().route(supplierRoute, (route) => route.fulfill({ body: 'Filtered supplier destination' }));
  const [supplierTab] = await Promise.all([page.waitForEvent('popup'), supplierLink.click()]);
  await expect(supplierTab).toHaveURL(url => `${url.pathname}${url.search}` === supplierPath);
  await supplierTab.close();
  await page.context().unroute(supplierRoute);
  await expect(search).toHaveValue('gpt-6.1-sol');
  expect(writes).toHaveLength(0);
  await expect(dialog.getByRole('radio')).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath('runtime-model-diagnostic-1056.png') });
  await search.fill('gpt-6.2-sol');
  await expect(excluded).toHaveCount(0);
  await expect(dialog.locator('[data-ui="runtime-profile-model-block"]').getByText(/Not selectable|^不可选$/i)).toBeVisible();
  const diagnostics = dialog.getByRole('link', { name: /Runtime diagnostics|运行排障/i });
  await expect(diagnostics).toHaveCount(1);
  await expect(diagnostics).toHaveAttribute('target', '_blank');
  await expect(dialog.getByText(/No matching candidate or exclusion record|没有匹配的候选或排除记录/i)).toHaveCount(0);
  await expect(dialog.getByRole('radio')).toHaveCount(0);
  await search.fill('gpt-6.1-sol-not-in-any-record');
  await expect(dialog.getByText(/No matching candidate or exclusion record|没有匹配的候选或排除记录/i)).toBeVisible();
  await dialog.getByRole('button', { name: /Advanced settings|高级设置/i }).click();
  await dialog.getByRole('spinbutton', { name: /Timeout|超时/i }).fill('35');
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveAccessibleName(/Configure candidate chain|配置候选链/i);
  await dialog.getByRole('button', { name: /Save usage|保存用途/i }).click();
  await expect(dialog).toHaveCount(0);
  expect(writes).toHaveLength(1);
  expect(writes[0].body.profiles).toEqual([expect.objectContaining({
    candidate_instance_ids: [primaryInstance.instance_id, fallbackInstance.instance_id],
    timeout_ms: 35000,
  })]);
  await expect(row.getByRole('cell').nth(0)).toContainText('gpt-6.2-sol');
});


test('an incompatible saved model never becomes selectable and offers a route back to compatible models', async ({ page }) => {
  const writes = await installRuntimeProfilesHarness(page, {
    decorateProjection(result) {
      const profile = result.profiles[0];
      Object.assign(profile, {
        configured_candidate_instance_ids: [primaryInstance.instance_id],
        candidate_instance_ids: [],
        blocked_candidates: [{ ...primaryInstance, reason: 'incompatible_use' }],
      });
      result.available_instances.text = [fallbackInstance];
      result.available_instances.image_generation = [{ ...primaryInstance, model_feature: 'image_generation' }];
    },
  });
  await page.goto('/admin/runtime-profiles');
  await profileRow(page, 'route.short_text').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  const dialog = page.getByRole('dialog');
  const savedBlock = dialog.locator('[data-ui="runtime-profile-model-block"]');
  await expect(savedBlock.getByText(/Not selectable|^不可选$/i)).toBeVisible();
  await expect(dialog.locator(`[data-instance-id="${primaryInstance.instance_id}"]`)).toHaveCount(0);
  const search = dialog.getByRole('searchbox');
  await search.fill(primaryInstance.model_id);
  await expect(savedBlock.getByText(/does not support this use|不支持当前用途/i)).toBeVisible();
  await expect(dialog.locator('[data-ui="runtime-profile-excluded-models"]')).toHaveCount(0);
  await expect(dialog.getByRole('radio')).toHaveCount(0);
  await savedBlock.getByRole('button', { name: /Show compatible models|查看兼容候选/i }).click();
  await expect(search).toBeFocused();
  await expect(search).toHaveValue('');
  await expect(dialog.locator(`[data-instance-id="${fallbackInstance.instance_id}"]`).getByRole('radio').first()).toBeEnabled();
  await expect(savedBlock).toBeVisible();
  expect(writes).toHaveLength(0);
});

test('supplier scope with no selectable model shows exclusion evidence without a search', async ({ page }) => {
  const writes = await installRuntimeProfilesHarness(page, {
    decorateProjection(result) {
      result.unavailable_models = [{ ...unavailableInstance, instance_id: '', reason: 'not_in_runtime_catalog' }];
    },
  });
  await page.goto('/admin/runtime-profiles');
  await profileRow(page, 'route.short_text').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  const dialog = page.getByRole('dialog');
  const excluded = dialog.locator('[data-ui="runtime-profile-excluded-models"]');
  await expect(excluded).toHaveCount(0);
  await dialog.getByRole('combobox').selectOption(unavailableInstance.provider_id);
  await expect(dialog.getByRole('searchbox')).toHaveValue('');
  await expect(excluded.getByText(/No synced runtime instance|没有对应实例/i)).toBeVisible();
  await expect(excluded.getByRole('link', { name: /Manage suppliers|管理供应商/ })).toBeVisible();
  await expect(excluded.getByRole('radio')).toHaveCount(0);
  expect(writes).toHaveLength(0);
});

test('linked supplier model opens the exact candidate and reports incompatible use', async ({ page }, testInfo) => {
  const writes = await installRuntimeProfilesHarness(page, {
    additionalInstances: [{ ...primaryInstance, instance_id: 'text.neighbor', model_id: `${primaryInstance.model_id}-neighbor` }],
    profiles: [...initialProfiles, { ...initialProfiles[0], profile_id: 'wp-ai.image-generation',
      execution_kind: 'image_generation', tasks: ['image_generation'], candidate_instance_ids: [] }],
  });
  const params = new URLSearchParams({ provider: primaryInstance.provider_id, model: primaryInstance.model_id });
  await page.setViewportSize({ width: 1056, height: 900 });
  await page.goto(`/admin/runtime-profiles?${params}`);
  const scope = page.locator('[data-ui="runtime-linked-model"]');
  await expect(scope).toContainText(primaryInstance.model_id);
  await scope.getByRole('button', { name: /Short text|短文本/ }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('searchbox')).toHaveValue(primaryInstance.model_id);
  await expect(candidateRow(page, primaryInstance.instance_id)).toBeVisible();
  await expect(candidateRow(page, 'text.neighbor')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await profileRow(page, 'wp-ai.image-generation').getByRole('button', { name: /^Configure$|^配置$/ }).click();
  await expect(dialog.locator('[data-ui="runtime-profile-excluded-models"]')).toContainText(/does not support this use|不支持当前用途/);
  await expect(dialog.getByRole('radio')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('runtime-linked-model-incompatible-1056.png') });
  expect(writes).toHaveLength(0);
});

test('runtime row separates current saved usage evidence from no sample and links an exact run', async ({ page }, testInfo) => {
  await installRuntimeProfilesHarness(page, { decorateProjection(result) {
    result.profiles = [Object.assign({ ...result.profiles[0] }, { latest_run: {
      run_id: 'run-fallback', site_id: 'site-alpha', status: 'succeeded',
      finished_at: '2026-12-04T09:30:00Z', model_id: 'fallback-result-model', fallback_used: true,
    } }), Object.assign({ ...result.profiles[1] }, { latest_run: null })];
  } });
  await page.setViewportSize({ width: 1440, height: 1050 });
  await page.goto('/admin/runtime-profiles');
  const evidence = profileRow(page, initialProfiles[0].profile_id).locator('[data-ui="profile-recent-run"]');
  await expect(evidence).toContainText('fallback-result-model');
  await expect(evidence).toContainText(/Fallback used|使用了兜底/);
  await expect(evidence.getByRole('link')).toHaveAttribute('href', '/admin/troubleshooting?window=336&site=site-alpha&run_id=run-fallback');
  await expect(profileRow(page, initialProfiles[1].profile_id).locator('[data-ui="profile-recent-run"]')).toContainText(/No completed run since save|保存后未观测到已完成的运行/);
  await page.screenshot({ path: testInfo.outputPath('runtime-usage-evidence-1440.png') });
});
