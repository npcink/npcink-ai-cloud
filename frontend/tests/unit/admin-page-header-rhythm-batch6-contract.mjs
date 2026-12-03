import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const scaffoldSource = readFileSync(fromFrontendRoot('src/components/backoffice/BackofficeScaffold.tsx'), 'utf8');
const overviewSource = readFileSync(fromFrontendRoot('src/app/admin/page.tsx'), 'utf8');
const runtimeProfilesSource = readFileSync(fromFrontendRoot('src/app/admin/runtime-profiles/page.tsx'), 'utf8');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');

assert.match(
  specSource,
  /## 2\.8 默认密度页头纵向节奏/,
  'admin UI spec must record the default-density vertical-rhythm batch'
);
const specBatch = specSource.slice(specSource.indexOf('## 2.8'), specSource.indexOf('## 3.'));
assert.match(specBatch, /20–22px/, 'spec §2.8 must keep default titles at 20–22px');
assert.match(specBatch, /添加模型供应商/, 'spec §2.8 must keep title-row actions on the right');
assert.match(specBatch, /正式就绪检查/, 'spec §2.8 must pack the overview readiness helper group');
assert.match(
  specBatch,
  /不重挂或删除 `admin\.commercial_freeze_hint`/,
  'batch 6 must leave the commercial freeze hint untouched'
);

assert.match(
  standardSource,
  /### 2\.7 Compact Default Page-Header Vertical Rhythm/,
  'UI standard must record compact default page-header vertical rhythm'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

const headerFn = scaffoldSource.match(
  /export function BackofficePageHeader\([\s\S]*?\nexport function BackofficeConfigurationHeader/
)?.[0] ?? '';

const defaultBranch = headerFn.match(/data-density="default"[\s\S]*?<BackofficePageHeaderSummary[\s\S]*?\/>/)?.[0] ?? '';
assert.match(defaultBranch, /className="space-y-1"/, 'default-density header uses a tight vertical stack');
assert.doesNotMatch(
  defaultBranch,
  /className="space-y-[2-9]|className="space-y-1[0-9]|py-6|md:py-7/,
  'default-density header must not keep the looser stack or card-like padding'
);
assert.match(
  defaultBranch,
  /text-\[length:var\(--admin-font-title\)\]/,
  'default header keeps the 22px title token'
);
assert.match(
  defaultBranch,
  /descriptionDisplay === 'visible' \? <p className="max-w-\[80ch\] text-sm leading-5/,
  'visible default-density descriptions use tighter leading, not leading-6'
);
assert.match(
  defaultBranch,
  /flex flex-wrap items-center justify-between gap-x-4 gap-y-2/,
  'title-row actions may stay on the right'
);

const compactBranch = headerFn.match(/data-density="compact"[\s\S]*?<BackofficePageHeaderSummary[\s\S]*?\/>/)?.[0] ?? '';
assert.match(
  compactBranch,
  /text-\[length:var\(--admin-font-title-compact\)\]/,
  'compact header keeps the 20px title token'
);
assert.match(compactBranch, /className="space-y-2"/, 'compact headers keep their existing stack and are not crushed further');

const helper = scaffoldSource.match(
  /function BackofficePageHeaderSummary\([\s\S]*?\n\}\n/
)?.[0] ?? '';
assert.match(
  helper,
  /className="inline-flex w-fit max-w-full flex-wrap items-center gap-x-4 gap-y-2"/,
  'summary row stays a left-aligned wrapping group'
);
assert.doesNotMatch(
  helper,
  /pt-1|pt-2|mt-2|mt-3/,
  'summary row must not add extra top padding that reopens a sparse band'
);
assert.doesNotMatch(
  helper,
  /justify-between|flex-1/,
  'summary row must not stretch items and aside across the full width'
);

assert.match(
  overviewSource,
  /data-ui="admin-overview-readiness"[\s\S]*className="space-y-0\.5"/,
  'overview readiness and helper live in a tighter stacked group'
);
assert.match(
  overviewSource,
  /data-ui="admin-overview-readiness"[\s\S]*admin\.hierarchy\.readiness_scope[\s\S]*admin\.overview_metrics_unknown/,
  'overview readiness label and the metrics helper stay visible in the same group'
);
assert.match(
  overviewSource,
  /secondaryAction=\{<AdminRefreshButton[\s\S]*primaryAction=\{\(/,
  'overview keeps refresh and the primary runtime action on the header'
);

assert.doesNotMatch(
  runtimeProfilesSource,
  /backoffice-page-header\]>div\]:!py-3/,
  'runtime profiles must not re-loosen the shared header with a py-3 override'
);
assert.match(
  runtimeProfilesSource,
  /<BackofficeConfigurationHeader/,
  'runtime profiles still uses the shared configuration header'
);
assert.match(loginSource, /text-\[length:var\(--admin-font-title\)\]/, 'login page title uses the default admin title token (unparked in batch 18)');
assert.doesNotMatch(loginSource, /text-3xl/, 'login page title no longer uses text-3xl');

console.log('admin page-header rhythm batch 6 contract passed');
