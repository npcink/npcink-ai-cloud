import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const read = (path) => readFileSync(resolve(process.cwd(), path), 'utf8');
const pageSource = read('src/app/admin/ai-resources/page.tsx');
const externalServicesSource = read('src/app/admin/external-services/page.tsx');
const vectorSettingsSource = read('src/app/admin/vector-settings/page.tsx');
const layoutSource = read('src/app/admin/layout.tsx');
const toolbarSource = read('src/components/admin/SupplierToolbar.tsx');
const tablesSource = read('src/components/admin/SupplierConnectionTables.tsx');
const actionMenuSource = read('src/components/admin/AdminActionMenu.tsx');
const tableFrameSource = read('src/components/admin/AdminDataTableFrame.tsx');
const providerWorkbenchStateSource = read(
  'src/features/admin/ai-resources/provider-workbench-state.ts'
);
const providerPresetsSource = read(
  'src/features/admin/ai-resources/provider-presets.ts'
);
const directorySource = read('src/features/admin/ai-resources/directory.ts');
const i18nSource = read('src/lib/i18n.ts');
const aiResourcesTranslationSource = i18nSource
  .split('\n')
  .filter((line) => line.includes("'admin.ai_resources."))
  .join('\n');

const navigationSource = read('src/features/admin/navigation.ts');
const externalCapabilityTabsSource = navigationSource.slice(
  navigationSource.indexOf('externalCapabilityTabs'),
  navigationSource.indexOf('systemSettingsTabs')
);
const aiResourcesNavIndex = layoutSource.indexOf("href: '/admin/ai-resources'");
const externalServicesNavIndex = externalCapabilityTabsSource.indexOf("href: '/admin/external-services'");
const vectorSettingsNavIndex = externalCapabilityTabsSource.indexOf("href: '/admin/vector-settings'");
const diagnosticsNavIndex = layoutSource.indexOf("href: '/admin/troubleshooting'");
const runtimeProfilesNavIndex = layoutSource.indexOf("href: '/admin/runtime-profiles'");
const configurationGroupIndex = layoutSource.indexOf('admin.nav_group_configuration');
const aiResourcesTabIndex = externalCapabilityTabsSource.indexOf("href: '/admin/ai-resources'");

assert.match(externalCapabilityTabsSource, /href: '\/admin\/external-services\?category=agent'/);
assert.ok(aiResourcesNavIndex >= 0, 'Model suppliers must have a primary admin navigation entry');
assert.ok(aiResourcesTabIndex >= 0, 'Model suppliers must lead the external capability tabs');
assert.ok(externalServicesNavIndex > aiResourcesTabIndex, 'Search and images must follow model suppliers');
assert.ok(vectorSettingsNavIndex > externalServicesNavIndex, 'Vector settings must follow search and images');
assert.ok(runtimeProfilesNavIndex > aiResourcesNavIndex, 'Hosted runtime profiles must follow external capabilities');
assert.ok(configurationGroupIndex > diagnosticsNavIndex, 'Configuration must stay a separate group after runtime observation and diagnostics');
assert.match(layoutSource, /href: '\/admin\/ai-resources'[\s\S]*fallback: 'External capabilities'/);
assert.match(navigationSource, /href: '\/admin\/external-services'[\s\S]*fallback: 'Search & images'/);
assert.match(i18nSource, /'admin\.nav_ai_resources': '模型供应商'/);
assert.match(i18nSource, /'admin\.workspace_tab_external_services': '搜索与图片'/);
assert.match(i18nSource, /'admin\.ai_resources\.title': '模型供应商'/);

assert.match(pageSource, /<BackofficePageHeader[\s\S]*primaryAction=\{\([\s\S]*summaryItems=\{\[/);
assert.match(pageSource, /openNewProviderConnection[\s\S]*action_add_model_supplier/);
assert.match(pageSource, /<ModelSupplierTable[\s\S]*toolbar=\{\([\s\S]*<SupplierToolbar/);
assert.doesNotMatch(pageSource, /<SupplierSummaryCards/);
assert.match(pageSource, /<ModelSupplierTable[\s\S]*connections=\{aiSupplierConnections\}/);
assert.match(pageSource, /data-ui="supplier-next-step"[\s\S]*href=\{`\/admin\/runtime-profiles\?provider=[\s\S]*action_configure_usage/);
assert.match(pageSource, /modelFeatureLabel/);
assert.match(read('src/app/admin/runtime-profiles/page.tsx'), /Cloud-hosted candidate chain/);
assert.doesNotMatch(pageSource, /abilityModelFeatureLabel|ability-model routing|new routing choices/i);
assert.doesNotMatch(
  aiResourcesTranslationSource,
  /ability-model routing|能力-模型路由|能力路由只能|模型路由和 WordPress|新的路由选择/i,
  'Model suppliers copy must use hosted runtime profile vocabulary instead of the retired ability-model routing boundary'
);
assert.match(pageSource, /supplierCategory\(connection\) === 'ai'/);
assert.match(pageSource, /connection\.kind === 'embedding_provider'/);
assert.doesNotMatch(pageSource, /connection\.capability_ids\.includes\('embedding'\)/);
assert.doesNotMatch(pageSource, /CAPABILITY_PROVIDER_TEMPLATES|CapabilityProviderTemplate|CapabilitySupplierTable/);
assert.doesNotMatch(pageSource, /isCapabilityProviderForm|capabilityAddDialogOpen|supplierTypeFilter/);
assert.doesNotMatch(pageSource, /action_add_capability_supplier|capability_channel_form|capability_diagnostics/);
assert.doesNotMatch(pageSource, /runtime-telemetry|RuntimeTelemetrySummary|capability_matrix/);
assert.match(
  pageSource,
  /<details data-ui="provider-model-health"/,
  'Provider model health evidence stays behind a default-collapsed read-only disclosure'
);
assert.match(
  pageSource,
  /ProviderModelHealthPanel/,
  'Provider model health renders through the bounded read-only panel'
);
assert.match(
  pageSource,
  /provider_health_boundary/,
  'Provider model health must state its read-only boundary'
);
assert.doesNotMatch(
  pageSource,
  /provider-model-health[\s\S]{0,400}(saveProviderConnection|runProviderConnectionTest|deleteProviderConnection)/,
  'Provider model health stays read-only and never wires supplier mutation handlers'
);
assert.match(
  directorySource,
  /normalizeProviderModelHealth/,
  'Directory normalization must own the provider_model_health projection shape'
);
assert.match(
  i18nSource,
  /'admin\.ai_resources\.provider_health_boundary': '只读证据，来自 provider_call_records/
);
assert.doesNotMatch(pageSource, /providerConnectionForm\.(priority|note)|field_channel_priority|field_channel_note/);
assert.match(pageSource, /buildProviderConnectionForm\(connection\)/);
assert.match(pageSource, /setSavedSupplier[\s\S]*directoryError: syncCatalog \? testErrorMessage : ''[\s\S]*setError\(syncCatalog \? '' : testErrorMessage\)/, 'only catalog failures retain a directory retry; failed probes must report a connection error');
assert.match(
  pageSource,
  /useState<AsyncOperationState>\(IDLE_ASYNC_OPERATION\)/,
  'Provider async actions must use the shared status model'
);
assert.doesNotMatch(
  pageSource,
  /set(?:TestingConnectionId|ProbingImageDeliveryConnectionId|ApprovingImageHostConnectionId|PreflightingDeleteConnectionId|DeletingConnectionId)\(/,
  'Provider async actions must not regress to operation-id setters'
);
assert.doesNotMatch(
  pageSource,
  /\[(?:savingConnection|fetchingProviderCatalog|loadingModelReferences|syncingModelReferences|autoSyncingModelReferences)\s*,[^\]]+\]\s*=\s*useState\((?:false|true)/,
  'Provider async actions must not regress to boolean or operation-id state'
);
assert.match(
  pageSource,
  /setLoadingModelReferences\(IDLE_ASYNC_OPERATION\)/,
  'Switching away from model references must clear the prior loading operation'
);
const catalogFetch = pageSource.slice(pageSource.indexOf('  async function fetchProviderCatalogPreview()'), pageSource.indexOf('  async function syncModelReferences()'));
assert.doesNotMatch(catalogFetch, /setProviderModelIds/, 'directory fetch never auto-enables models');
assert.match(catalogFetch, /ensureFreshModelReferences\(modelReferenceProviderId\)/, 'catalog fetch checks reference freshness independently');
assert.match(catalogFetch, /setFetchingProviderCatalog\(succeedAsyncOperation\(\)\)/, 'catalog success must settle independently');
assert.match(providerWorkbenchStateSource, /imageResponseFormat: String\(connection\.config\?\.image_response_format \|\| ''\)/);
assert.match(providerWorkbenchStateSource, /imageOutputHosts: Array\.isArray\(connection\.config\?\.image_output_hosts\)/);
assert.match(pageSource, /image_response_format: providerConnectionForm\.imageResponseFormat/);
assert.match(pageSource, /image_output_hosts: imageOutputHosts/);
assert.doesNotMatch(pageSource, /providerConnectionForm\.imageResponseFormat === 'url' && !imageOutputHosts\.length/);
assert.match(pageSource, /imageOutputHostsAreExact\(imageOutputHosts\)/);
assert.doesNotMatch(pageSource, /image-delivery-probes|Generate test image/);
assert.match(pageSource, /Verify the model in Runtime Profiles/);
assert.match(pageSource, /evidence_probe_id: evidenceProbeId/);
assert.match(pageSource, /Manual exact hosts \(advanced\)/);
assert.match(pageSource, /data-ui="model-visibility-toolbar"/);
assert.match(pageSource, /data-ui="model-maintenance-table"/);
assert.match(pageSource, /providerWorkbenchSection === 'connection'/);
assert.match(pageSource, /role="tab"[\s\S]*workbench_connection_tab/);
assert.match(pageSource, /role="tab"[\s\S]*workbench_models_tab/);
assert.match(pageSource, /providerFormMode === 'edit'[\s\S]*provider_type_locked_hint/);
assert.match(pageSource, /providerConnectionForm\.imageResponseFormat === 'url'[\s\S]*rowId="image-output-hosts"/);
assert.doesNotMatch(pageSource, /modelMoreFiltersOpen|action_more_filters/);
assert.match(pageSource, /field_visibility_filter[\s\S]*filter_all_visibility/);
assert.match(pageSource, /field_feature_filter[\s\S]*filter_all_features/);
assert.match(pageSource, /<div data-ui="model-maintenance-table"/);
assert.doesNotMatch(pageSource, /<details data-ui="(?:model-maintenance-table|model-filters|image-capability-fields)"/);
assert.match(pageSource, /sourceScope: 'account'/);
assert.match(pageSource, /<ModelReferencePanel/);
assert.doesNotMatch(pageSource, /data-ui="model-(?:clear-all|metadata-gap-filter|list-scope)/);
assert.match(pageSource, /data-ui="model-filtered-enable-request"/);
assert.match(pageSource, /data-ui="model-filtered-disable-request"/);
assert.match(pageSource, /filtered_models_batch_confirmation[\s\S]*data-ui="model-filtered-batch-confirm"/);
assert.match(pageSource, /model_reference_compact_synced/);
assert.match(pageSource, /model_details[\s\S]*data-ui="model-reference-details"/);
assert.match(pageSource, /role="switch"[\s\S]*aria-checked=\{row\.selected\}/);
assert.match(directorySource, /modelPresets: normalizeModelPresets\(value.model_presets\)/);
assert.doesNotMatch(providerPresetsSource, /PROVIDER_PRESETS|inferProviderPreset/);
assert.match(providerWorkbenchStateSource, /baseUrl: preset.base_url/);
assert.match(providerWorkbenchStateSource, /text_generation, embedding, image_generation/);
assert.match(providerPresetsSource, /connection\.metadata\?\.website_url/);
assert.doesNotMatch(pageSource, /model_visibility_more_operations[\s\S]*sm:absolute sm:right-0 sm:z-30/);
assert.match(i18nSource, /'admin\.ai_resources\.field_image_output_hosts': '精确图片下载域名'/);
assert.match(i18nSource, /文本或模型目录连接测试通过，不代表生成图片一定可以交付/);
assert.match(i18nSource, /不能包含协议、路径、端口或通配符/);

assert.doesNotMatch(toolbarSource, /action_add_model_supplier|onAddModelSupplier/);
assert.match(toolbarSource, /data-ui="supplier-directory-toolbar"/);
assert.match(toolbarSource, /w-72 min-w-\[16rem\]/);
assert.match(toolbarSource, /justify-start/);
assert.doesNotMatch(toolbarSource, /justify-end/);
assert.doesNotMatch(toolbarSource, /SupplierTypeFilter|supplierTypeFilter|action_add_capability_supplier/);
assert.match(tablesSource, /export function ModelSupplierTable/);
assert.match(tablesSource, /headerActions=\{toolbar\}/);
assert.match(tablesSource, /headerPack="start"/);
assert.match(tablesSource, /model_directory_title[\s\S]*connections\.length/);
assert.doesNotMatch(tablesSource, /resultLabel=\{translate\('directory_result_count'/);
assert.match(tableFrameSource, /headerPack\?: 'between' \| 'start'/);
assert.match(tablesSource, /className="btn btn-secondary btn-sm shrink-0 whitespace-nowrap"/);
assert.match(tablesSource, /connection\.verification_status === 'passed'/);
assert.match(tablesSource, /connection\.attention_reasons/);
assert.match(tablesSource, /data-ui="provider-image-host-repair"[\s\S]*onApproveImageHost\(connection\)/);
assert.match(pageSource, /approve-image-host[\s\S]*evidence_run_id: evidenceRunId/);
assert.match(pageSource, /approve-image-host[\s\S]*evidence_probe_id: evidenceProbeId/);
assert.match(i18nSource, /'admin\.ai_resources\.image_host_repair_action': '批准此精确域名'/);
assert.match(tablesSource, /action_delete_connection[\s\S]*<AdminActionMenu/);
assert.match(actionMenuSource, /item\.tone === 'danger'[\s\S]*role="menuitem"/);
assert.doesNotMatch(tablesSource, /TABLE_DELETE_BUTTON_CLASS/);
assert.doesNotMatch(tablesSource, /CapabilitySupplierTable|capability-supplier-directory|CapabilityProviderCategory/);
assert.match(tableFrameSource, /headerActions\?: ReactNode/);
assert.doesNotMatch(pageSource, /overview_supplier_total/, 'the page header must not repeat the directory supplier total');


for (const providerId of ['tavily', 'bocha', 'doubao_search', 'apify', 'anysearch', 'jina_reader']) {
  assert.doesNotMatch(externalServicesSource, new RegExp(`id: '${providerId}'`));
}
assert.doesNotMatch(externalServicesSource, /platform\.deepseek\.com/);
assert.match(externalServicesSource, /ai-resources\?q=deepseek/);
for (const [providerId, credentialName, credentialHelpUrl] of [
  ['zhihu', 'Access Secret', 'https://developer.zhihu.com/docs'],
  ['unsplash', 'Access Key', 'https://unsplash.com/oauth/applications'],
  ['pixabay', 'API Key', 'https://pixabay.com/api/docs/'],
  ['pexels', 'API Key', 'https://www.pexels.com/api/key/'],
]) {
  assert.ok(
    externalServicesSource.includes(
      `{ id: '${providerId}', category: `
    ) &&
      externalServicesSource
        .split('\n')
        .some(
          (line) =>
            line.includes(`{ id: '${providerId}', category: `) &&
            line.includes(`credentialName: '${credentialName}'`) &&
            line.includes(`credentialHelpUrl: '${credentialHelpUrl}'`)
        ),
    `${providerId} must keep its verified ${credentialName} management URL`
  );
}
assert.match(externalServicesSource, /type ServiceCategory = 'search' \| 'image'/);
assert.match(externalServicesSource, /role: 'primary'/);
assert.doesNotMatch(externalServicesSource, /role: 'enhancer'|secretless: true/);
assert.match(externalServicesSource, /role: 'selectable'/);
assert.doesNotMatch(externalServicesSource, /One primary \+ Reader enhancement/);
assert.match(externalServicesSource, /One source per search/);
assert.match(externalServicesSource, /Restricted by configuration/);
assert.doesNotMatch(externalServicesSource, /并行来源|Enabled sources in parallel/);
assert.match(externalServicesSource, /data-external-service-id=\{option\.id\}/);
assert.match(externalServicesSource, /AdminDataTableFrame[\s\S]*dataUi="external-service-directory"/);
assert.match(
  externalServicesSource,
  /<BackofficePageHeader[\s\S]*secondaryAction=\{<Link href="\/admin\/troubleshooting"[\s\S]*summaryItems=\{category === 'agent' \? \[[\s\S]*?Development only[\s\S]*?\] : \[[\s\S]*?Connection tests passed/,
  'External services must keep diagnostics and status in a compact operational header'
);
assert.match(externalServicesSource, /AdminWorkbenchDialog[\s\S]*width="compact"/);
assert.match(externalServicesSource, /AdminConfigurationTable[\s\S]*AdminConfigurationRow/);
assert.match(externalServicesSource, /rowId="service-url"[\s\S]*editingOption\.baseUrl/);
assert.match(externalServicesSource, /AdminCredentialField/);
assert.match(externalServicesSource, /data-external-credential-link=\{editingOption\.id\}/);
assert.match(externalServicesSource, /target="_blank"/);
assert.match(externalServicesSource, /rel="noreferrer noopener"/);
assert.doesNotMatch(externalServicesSource, /AdminSettingsDisclosure/);
assert.match(externalServicesSource, /Clear credential and disable/);
assert.match(externalServicesSource, /Clear and disable/);
assert.match(externalServicesSource, /\/api\/admin\/provider-connections/);
assert.match(externalServicesSource, /metadata: option\.category === 'agent' \? \{\} : existing\?\.metadata \?\? \{ ui_source: 'external_services', service_role: option\.role \}/);
assert.doesNotMatch(externalServicesSource, /priority|channel_note|Add capability supplier|Delete supplier/);

assert.match(vectorSettingsSource, /admin\.vector_settings\.configuration_table/);
assert.match(vectorSettingsSource, /AdminConfigurationTable[\s\S]*AdminCredentialField/);
assert.match(vectorSettingsSource, /site-knowledge-vector-profile\/vector-store/);
assert.doesNotMatch(vectorSettingsSource, /site_knowledge_zh_v1/);
assert.doesNotMatch(vectorSettingsSource, /rerank_provider|Result reranking|结果重排/);
assert.doesNotMatch(vectorSettingsSource, /field_channel_priority|field_channel_note/);

for (const retiredKey of [
  'action_add_capability_supplier',
  'capability_add_dialog_title',
  'capability_channel_form_title',
  'capability_directory_title',
  'supplier_filter_capability',
]) {
  assert.doesNotMatch(i18nSource, new RegExp(`admin\\.ai_resources\\.${retiredKey}`), `${retiredKey} must not remain in translations`);
}

for (const retiredPage of ['web-search', 'image-sources', 'wordpress-ai-routing']) {
  assert.equal(
    existsSync(resolve(process.cwd(), `src/app/admin/${retiredPage}/page.tsx`)),
    false,
    `${retiredPage} must not return as a parallel admin configuration surface`
  );
}

console.log('admin_ai_resources_contract: ok');
