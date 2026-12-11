import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';

import { fromFrontendRoot } from './_paths.mjs';

const pageSource = readFileSync(
  fromFrontendRoot('src/app/admin/runtime-profiles/page.tsx'),
  'utf8'
);

assert.match(
  pageSource,
  /createApiClient\(\{ idempotencyPrefix: 'runtime_profiles' \}\)[\s\S]*\.request<RuntimeProfilesData>\('\/api\/admin\/runtime-profiles'\)/,
  'hosted runtime profiles must load through the shared ApiClient'
);

assert.match(
  pageSource,
  /\.request<RuntimeProfilesData>\('\/api\/admin\/runtime-profiles', \{[\s\S]*method: 'PATCH'[\s\S]*body: \{[\s\S]*contract_version: 'cloud-hosted-runtime-profiles\.v1'[\s\S]*platform_kind: 'wordpress'[\s\S]*connector_id: 'wordpress_ai_connector'[\s\S]*operation_contract_version: 'wordpress_operation\.v1'[\s\S]*profiles:/,
  'hosted runtime profile saves must use PATCH with all four contract identity fields'
);

const supersededConnectorContractField = ['connector', 'contract', 'version'].join('_');
const supersededConnectorContractMarker = ['wp_ai_connector', 'runtime.v1'].join('_');
assert.equal(
  pageSource.includes(supersededConnectorContractField),
  false,
  'hosted runtime profiles must not retain the superseded connector contract field'
);
assert.equal(
  pageSource.includes(supersededConnectorContractMarker),
  false,
  'hosted runtime profiles must not retain the superseded connector contract marker'
);
assert.match(
  pageSource,
  /const SUPERSEDED_CONNECTOR_CONTRACT_FIELD = \['connector', 'contract', 'version'\]\.join\('_'\);[\s\S]*if \(SUPERSEDED_CONNECTOR_CONTRACT_FIELD in data\)[\s\S]*throw new TypeError\('Hosted runtime profile contract contains superseded connector contract identity\.'/,
  'hosted runtime profile responses must reject the superseded field instead of accepting a dual contract identity'
);

assert.doesNotMatch(pageSource, /\bfetch\s*\(/, 'hosted runtime profiles must not use raw fetch');

assert.match(
  pageSource,
  /data-ui="media-recognition-policy"[\s\S]*mediaRecognitionStatusLabel[\s\S]*savedMediaRecognitionPolicy.window_start[\s\S]*media_recognition_daily_limit_summary/,
  'the permanent media summary must retain status and saved window and daily-limit context'
);

assert.match(
  pageSource.match(/<BackofficeConfigurationHeader[\s\S]*?\n      \/>/)?.[0] ?? '',
  /secondaryAction=\{\([\s\S]*action_open_suppliers[\s\S]*action_technical_info[\s\S]*data-ui="media-recognition-policy"[\s\S]*setMediaRecognitionExpanded\(true\)/,
  'the media policy summary must sit as a compact header-right block under the title-row links with a nearby configure action'
);
assert.doesNotMatch(
  pageSource.match(/<BackofficeConfigurationHeader[\s\S]*?\n      \/>/)?.[0] ?? '',
  /summaryAside=/,
  'the media policy summary must not remain in the page-header aside'
);
assert.doesNotMatch(
  pageSource,
  /<\/AdminDataTableFrame>[\s\S]*data-ui="media-recognition-policy"/,
  'the media policy summary must not remain below the hosted profile directory'
);
assert.doesNotMatch(
  (pageSource.split('data-ui="media-recognition-policy"')[1] || '').slice(0, 4000),
  /mediaRecognitionPrimary|media_recognition_model_short/,
  'the compact policy summary must not duplicate model names from the usage directory and policy editor'
);
assert.doesNotMatch(
  pageSource,
  /<section data-ui="media-recognition-policy"/,
  'the media policy must not return as a separate full-width section below the directory'
);

assert.match(
  pageSource,
  /!mediaRecognitionExpanded \? mediaRecognitionFeedback[\s\S]*<AdminWorkbenchDialog[\s\S]*open=\{mediaRecognitionExpanded\}[\s\S]*media_recognition_draft_notice[\s\S]*mediaRecognitionFeedback/,
  'media feedback must follow its active surface and closing the editor must retain the draft'
);

assert.match(
  pageSource,
  /service_settings\.media_recognition_profile_unavailable[\s\S]*media_recognition_profile_unavailable_error/,
  'media recognition profile failures must map the backend error code to localized operator copy'
);

for (const contractLiteral of [
  'cloud-hosted-runtime-profiles.v1',
  'admin_hosted_runtime_profiles',
  'hosted_runtime_profile_configuration',
  'cloud_runtime',
  'wordpress',
  'wordpress_ai_connector',
  'wordpress_operation.v1',
]) {
  assert.ok(pageSource.includes(contractLiteral), `hosted runtime profile page must retain ${contractLiteral}`);
}

assert.match(
  pageSource,
  /available_instances: \{[\s\S]*text: RuntimeInstance\[\][\s\S]*vision: RuntimeInstance\[\][\s\S]*image_generation: RuntimeInstance\[\][\s\S]*audio_generation: RuntimeInstance\[\]/,
  'hosted runtime profiles must consume the bounded cross-media instance projection'
);

assert.match(
  pageSource,
  /const expectedIdentity: Record<string, string> = \{[\s\S]*contract_version: 'cloud-hosted-runtime-profiles\.v1'[\s\S]*surface: 'admin_hosted_runtime_profiles'[\s\S]*projection_kind: 'hosted_runtime_profile_configuration'[\s\S]*owner: 'cloud_runtime'[\s\S]*platform_kind: 'wordpress'[\s\S]*connector_id: 'wordpress_ai_connector'[\s\S]*operation_contract_version: 'wordpress_operation\.v1'[\s\S]*for \(const \[field, expected\] of Object\.entries\(expectedIdentity\)\)[\s\S]*if \(data\[field\] !== expected\)[\s\S]*throw new TypeError\(`Hosted runtime profile contract identity mismatch:/,
  'all seven response identity fields must fail closed on mismatch'
);

assert.match(
  pageSource,
  /operation_contract_version[\s\S]*Operation contract/,
  'hosted runtime profile contract details must label the operation contract identity'
);

assert.doesNotMatch(
  pageSource,
  /data-ui="automatic-runtime-profile"|setReferenceView\('automatic'\)|action_view_candidates/,
  'automatic candidate metadata must not reappear as a separate runtime-profile section'
);

assert.match(
  pageSource,
  /if \(!data\.available_instances \|\| typeof data\.available_instances !== 'object' \|\| Array\.isArray\(data\.available_instances\)\)[\s\S]*throw new TypeError\('Hosted runtime profile contract requires available_instances object\.'/,
  'available_instances must be a required object instead of silently becoming empty'
);

assert.match(
  pageSource,
  /const requiredInstanceKinds = \['text', 'vision', 'image_generation', 'audio_generation'\] as const;[\s\S]*for \(const kind of requiredInstanceKinds\)[\s\S]*if \(!Array\.isArray\(available\[kind\]\)\)[\s\S]*throw new TypeError\(`Hosted runtime profile contract requires available_instances\.\$\{kind\} array\./,
  'all four available instance kinds must be required arrays'
);

assert.match(
  pageSource,
  /if \(!Array\.isArray\(data\.profiles\)\)[\s\S]*throw new TypeError\('Hosted runtime profile contract requires profiles array\.'/,
  'profiles must be a required array instead of silently becoming empty'
);

assert.match(
  pageSource,
  /function normalizeRuntimeProfile[\s\S]*throw new TypeError\('Hosted runtime profile must be an object\.'/,
  'malformed profile items must fail closed'
);

for (const requiredProfileGuard of [
  /item\.platform_kind !== 'wordpress' \|\| item\.connector_id !== 'wordpress_ai_connector'[\s\S]*throw new TypeError\('Hosted runtime profile identity does not match/,
  /if \(!profileId\)[\s\S]*throw new TypeError\('Hosted runtime profile requires a non-empty profile_id\.'/,
  /!Array\.isArray\(item\.tasks\) \|\| !Array\.isArray\(item\.candidate_instance_ids\)[\s\S]*throw new TypeError\(`Hosted runtime profile \$\{profileId\} requires tasks and candidate_instance_ids arrays\./,
  /item\.tasks\.some[\s\S]*requires non-empty string task identifiers/,
  /const validIds[\s\S]*ids\.length <= 2[\s\S]*typeof id === 'string' && id\.trim\(\)/,
  /!validIds\(configuredIds\) \|\| !validIds\(item\.candidate_instance_ids\)/,
  /!SUPPORTED_EXECUTION_KINDS\.has\(executionKind\)[\s\S]*unsupported execution_kind/,
  /if \(profileIds\.has\(profile\.profile_id\)\)[\s\S]*throw new TypeError\(`Hosted runtime profile_id is duplicated:/,
]) {
  assert.match(pageSource, requiredProfileGuard, `profile validation must retain ${requiredProfileGuard}`);
}

assert.match(
  pageSource,
  /function clearCandidate[\s\S]*position === 0[\s\S]*\? \[\][\s\S]*candidate_instance_ids\.slice\(0, 1\)/,
  'candidate editing must support an explicit empty chain and independent fallback removal'
);

assert.match(
  pageSource,
  /const selectionBlocked = [^;]*tone === 'error';[\s\S]*disabled=\{selectionBlocked\}[\s\S]*disabled=\{selectionBlocked \|\| primary \|\| !editingProfile\.candidate_instance_ids\[0\]\}/,
  'unavailable models must be disabled and a fallback cannot be selected before the primary candidate exists'
);

assert.match(
  pageSource,
  /function normalizeRuntimeInstance[\s\S]*throw new TypeError\('Hosted runtime instance must be an object\.'[\s\S]*if \(!instanceId \|\| !providerId \|\| !modelId\)[\s\S]*throw new TypeError\('Hosted runtime instance requires instance_id, provider_id, and model_id\.'/,
  'runtime instances must reject malformed items and missing routing identity'
);

for (const silentFallback of [
  /const item = value && typeof value === 'object' \? value as Record<string, unknown> : \{\}/,
  /const available = data\.available_instances[^;]*: \{\}/,
  /const list = \(key: string\) => Array\.isArray\(available\[key\]\)[\s\S]*: \[\]/,
  /profiles: Array\.isArray\(data\.profiles\)[\s\S]*: \[\]/,
  /\.filter\(\(item\) => item\.instance_id\)|\.filter\(\(profile\) => profile\.profile_id\)/,
]) {
  assert.doesNotMatch(pageSource, silentFallback, `contract validation must not silently coerce invalid data with ${silentFallback}`);
}

assert.match(
  pageSource,
  /function instanceLabel[\s\S]*provider_display_name \|\| instance\.provider_id[\s\S]*instance\.upstream_model_id[\s\S]*function configuredModel[\s\S]*instanceLabel\(instance\)[\s\S]*runtime-profile-selected-notes[\s\S]*configuredModel\(editingProfile, index, true\)/,
  'selected candidate summaries must preserve the supplier and model route label'
);

assert.match(
  pageSource,
  /function profileTone[\s\S]*instanceTone\(instance, requiredProbe\(profile\)\)[\s\S]*function instanceTone[\s\S]*modelStatus !== 'available' \|\| healthStatus === 'unhealthy'[\s\S]*requiresCapabilityVerification/,
  'profile and candidate readiness must share health and capability evidence'

);

const dialogIndex = pageSource.indexOf('<AdminWorkbenchDialog');
const candidateRowsIndex = pageSource.indexOf('candidates.map', dialogIndex);
assert.ok(dialogIndex >= 0, 'hosted runtime profile editing must use the shared admin workbench');
assert.ok(candidateRowsIndex > dialogIndex, 'model candidates must only render inside the edit dialog');
assert.equal(pageSource.indexOf('candidates.map', candidateRowsIndex + 1), -1, 'model candidates must not be duplicated outside the dialog');

assert.match(
  pageSource,
  /AdminDataTableFrame[\s\S]*dataUi="runtime-profile-table"[\s\S]*<table[\s\S]*<thead[\s\S]*<tbody/,
  'the runtime profile directory must use the shared semantic table frame'
);

assert.match(
  pageSource,
  /<th className="px-3 py-2">\{copy\('primary_model', 'Primary model'\)\}<\/th><th className="px-3 py-2">\{copy\('fallback_model', 'Fallback model'\)\}<\/th>[\s\S]*<td className="break-words px-3 py-3 align-top">\{profile\.candidate_instance_ids\[1\] \? configuredModel\(profile, 1\) : instanceLabel\(undefined\)\}<\/td>/,
  'the runtime profile directory must expose the configured fallback model as its own column'
);

assert.match(
  pageSource,
  /<AdminWorkbenchDialog[\s\S]*data-ui="runtime-profile-model-toolbar"[\s\S]*clearCandidate\(editingProfile\.profile_id, 0\)[\s\S]*clearCandidate\(editingProfile\.profile_id, 1\)[\s\S]*data-ui="runtime-profile-candidate-table"[\s\S]*type="radio"[\s\S]*name=\{`runtime-primary-[\s\S]*type="radio"[\s\S]*name=\{`runtime-fallback-/,
  'the candidate workbench must keep draft clear actions in the toolbar and primary and fallback radio columns'
);
assert.doesNotMatch(pageSource, /rowId="runtime-(primary|fallback)-model"|<details data-ui="runtime-profile-excluded-models"/,
  'the candidate editor must not duplicate the selection table or show a default exclusion inventory');

assert.match(
  pageSource,
  /<AdminDataTableFrame[\s\S]*dataUi="runtime-profile-table"[\s\S]*density="compact"/,
  'the runtime profile directory must opt into the shared compact table density'
);

assert.match(
  pageSource,
  /<AdminWorkbenchDialog[\s\S]*density="compact"[\s\S]*<AdminConfigurationTable[\s\S]*density="compact"/,
  'the runtime profile workbench and policy table must use one compact density'
);

assert.doesNotMatch(
  pageSource,
  /line-clamp-2|mt-1 block truncate font-mono text-\[11px\]/,
  'compact runtime profile tables must not spend a second line on routine labels or instance identifiers'
);

assert.match(
  pageSource,
  /contentMode=\{profileAdvancedOpen \|\| readOnlyEditingProfile \? 'scroll' : 'contained'\}[\s\S]*section className="flex min-h-0 flex-1 flex-col gap-2\.5 pt-1"[\s\S]*runtime-profile-model-toolbar" className="flex shrink-0 flex-wrap[\s\S]*select[\s\S]*className="input w-40"[\s\S]*aria-label=\{copy\('provider_filter'[\s\S]*input[\s\S]*className="input w-64"[\s\S]*aria-label=\{copy\('model_search'[\s\S]*runtime-profile-candidate-table" className="min-h-0 flex-1 overflow-auto overscroll-contain \[scrollbar-gutter:stable\]"[\s\S]*min-w-\[760px\] table-auto[\s\S]*w-\[18%\][\s\S]*w-\[36%\][\s\S]*w-\[14%\][\s\S]*w-\[10%\][\s\S]*w-\[10%\][\s\S]*w-\[12%\][\s\S]*whitespace-nowrap/,
  'candidate context and self-labelled compact controls must share one balanced toolbar above the workbench sole vertical scroll region'
);

assert.match(
  pageSource,
  /<th className="min-w-24 whitespace-nowrap px-3 py-1\.5 text-center" scope="col">\{t\('common\.actions'\)\}<\/th>[\s\S]*<td className="min-w-24 whitespace-nowrap px-3 py-2 text-center align-middle">/,
  'the candidate action column must reserve enough width for a single-line localized label and verification action'
);

assert.doesNotMatch(
  pageSource,
  /<span>\{copy\('(provider_filter|model_search)'/,
  'compact filter controls must not repeat visible labels already expressed by their value and placeholder'
);

assert.doesNotMatch(
  pageSource,
  /runtime-profile-candidate-table" className="[^"]*\bborder\b/,
  'the compact candidate table must not add an outer decorative border'
);

assert.doesNotMatch(pageSource, /createPortal|useDialogKeyboard/, 'runtime profile editing must not retain a route-local dialog implementation');

assert.match(
  pageSource,
  /setReceipt\(next\.receipt \|\| null\)[\s\S]*<AdminMutationReceipt receipt=\{receipt\}/,
  'successful saves must surface the backend mutation receipt'
);

assert.match(
  pageSource,
  /capability-probes\/summary\?window_minutes=10080&limit=5[\s\S]*setReferenceView\('probes'\)[\s\S]*<AdminContextDrawer[\s\S]*runtime-probe-history/,
  'runtime profiles must expose the metadata-only capability probe summary through the named verification-records drawer'
);

assert.match(
  pageSource,
  /async function verifyInstance[\s\S]*setProbeError\(''\)[\s\S]*requestCapabilityProbe[\s\S]*catch \(cause\)[\s\S]*setProbeError\(probeFailureMessage/,
  'capability verification failures must use dialog-local error state'
);

const saveSource = pageSource.slice(pageSource.indexOf('  async function saveProfiles()'), pageSource.indexOf('  async function saveMediaRecognitionPolicy()'));
assert.doesNotMatch(saveSource, /requestCapabilityProbe/, 'saving must never implicitly dispatch a media probe');
assert.match(saveSource, /explicit_verification_required/, 'saving must explain missing evidence');
assert.match(saveSource, /profiles: \[\{[\s\S]*profile_id: profile.profile_id/, 'only the dialog usage may be submitted');
assert.match(pageSource, /onClose=\{\(\) => \{ if \(profileAdvancedOpen\) \{ returnToCandidateChain\(\); return; \} setEditingProfile\(null\)/, 'closing advanced settings returns to the chain; closing the chain discards its draft');
assert.match(pageSource, /onSubmit=\{\(\) => void saveProfiles\(\)\}/, 'the usage save still uses the original immediate commit handler');
assert.match(saveSource, /if \(profileAdvancedOpen\) \{ returnToCandidateChain\(\); return; \}/, 'submitting advanced settings returns to the draft without a request');
assert.doesNotMatch(pageSource, /<BackofficeDisclosure summary=\{copy\('advanced_settings'/, 'advanced settings must not restore the large disclosure bar');
assert.match(pageSource, /data-ui="runtime-profile-advanced-trigger"[\s\S]*onClick=\{openAdvancedSettings\}/, 'advanced settings use a named text action beside the dialog title');
assert.match(saveSource, /if \(advancedValidationError\) \{ setAdvancedValidationAttempted\(true\); openAdvancedSettings\(\); return; \}/, 'invalid hidden advanced values must be corrected before any save request');

assert.match(
  pageSource,
  /function applyCapabilityEvidence[\s\S]*setData[\s\S]*capability_evidence[\s\S]*async function verifyInstance[\s\S]*applyCapabilityEvidence/,
  'row verification must update evidence without reloading and discarding the page draft'
);

assert.doesNotMatch(
  pageSource,
  /verifyInstance[\s\S]{0,800}await loadProfiles\(\)/,
  'row verification must not reload and erase unsaved candidate selections'
);

assert.match(
  pageSource,
  /role="alert"[\s\S]*data-ui="runtime-profile-probe-error"[\s\S]*\{probeError\}[\s\S]*className="btn btn-secondary btn-sm min-w-16 whitespace-nowrap"/,
  'capability verification errors and stable single-line actions must render inside the workbench'
);

assert.match(
  pageSource,
  /useAdminNavigationGuard\([\s\S]*dirty, setPendingNavigationHref/,
  'dirty profiles must use the shared unload, link and history guard'
);

const navigationGuard = readFileSync(fromFrontendRoot('src/hooks/useAdminNavigationGuard.ts'), 'utf8');
assert.match(navigationGuard, /beforeunload[\s\S]*closest\('a\[href\]'\)/);
assert.match(navigationGuard, /addEventListener\('popstate'[\s\S]*stopImmediatePropagation\(\)[\s\S]*history.go\(-delta\)/);
assert.match(pageSource, /confirmNavigation\(href\)/);

assert.match(
  pageSource,
  /<ConfirmModal[\s\S]*isOpen=\{Boolean\(pendingNavigationHref\)\}[\s\S]*unsaved_leave_title[\s\S]*unsaved_leave_desc[\s\S]*discard_and_leave[\s\S]*onClose=\{cancelNavigation\}[\s\S]*setEditingProfile\(null\)[\s\S]*confirmNavigation\(href\)/,
  'dirty navigation must use the shared ConfirmModal and only discard the draft on confirmation'
);

assert.doesNotMatch(pageSource, /window\.confirm/, 'dirty navigation must not use a browser-native confirmation dialog');

assert.doesNotMatch(
  pageSource,
  /ability-models|runtime-binding|runtime-projection|plugin-routing|embedding|audio-jobs|audio preview/i,
  'the new page must not retain the retired ability-model, embedding binding, or audio preview surfaces'
);

console.log('admin_runtime_profiles_dialog_contract: ok');
