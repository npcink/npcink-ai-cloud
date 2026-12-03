import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const scaffoldSource = readFileSync(fromFrontendRoot('src/components/backoffice/BackofficeScaffold.tsx'), 'utf8');
const runtimeProfilesSource = readFileSync(fromFrontendRoot('src/app/admin/runtime-profiles/page.tsx'), 'utf8');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');

assert.match(
  specSource,
  /## 2\.6 页头摘要行不拉满行宽/,
  'admin UI spec must record the unstretched page-header summary-row batch'
);
const specBatch = specSource.slice(specSource.indexOf('## 2.6'), specSource.indexOf('## 3.'));
assert.match(specBatch, /justify-between/, 'spec §2.6 must forbid justify-between on the summary row');
assert.match(specBatch, /20–22px/, 'spec §2.6 must keep configuration titles at 20–22px');
assert.match(specBatch, /站内媒体识别/, 'spec §2.6 must keep site media recognition visible in the header');
assert.match(
  specBatch,
  /不重挂或删除 `admin\.commercial_freeze_hint`/,
  'batch 4 must leave the commercial freeze hint untouched'
);

assert.match(
  standardSource,
  /### 2\.5 Unstretched Page-Header Summary Rows/,
  'UI standard must record unstretched page-header summary rows'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

const helper = scaffoldSource.match(
  /function BackofficePageHeaderSummary\([\s\S]*?\n\}\n/
)?.[0] ?? '';
assert.match(helper, /data-ui="backoffice-page-header-summary"/, 'summary row is marked');
assert.match(
  helper,
  /className="inline-flex w-fit max-w-full flex-wrap items-center gap-x-4 gap-y-2"/,
  'summary row is a left-aligned compact wrapping group'
);
assert.doesNotMatch(
  helper,
  /justify-between|xl:justify-between|ml-auto|xl:text-right|justify-end|flex-1/,
  'summary row must not stretch items and aside across the full width'
);
assert.match(
  helper,
  /data-ui="backoffice-page-header-summary-aside"/,
  'summary aside is marked inside the same compact group'
);

const headerFn = scaffoldSource.match(
  /export function BackofficePageHeader\([\s\S]*?\nexport function BackofficeConfigurationHeader/
)?.[0] ?? '';
assert.match(
  headerFn,
  /data-density="compact"[\s\S]*<BackofficePageHeaderSummary summaryItems=\{summaryItems\} summaryAside=\{summaryAside\}/,
  'compact headers also render the shared unstretched summary row, including aside'
);
assert.match(
  headerFn,
  /data-density="default"[\s\S]*<BackofficePageHeaderSummary summaryItems=\{summaryItems\} summaryAside=\{summaryAside\} \/>/,
  'default headers render the shared unstretched summary row'
);
assert.match(
  headerFn,
  /data-density="default"[\s\S]*text-\[length:var\(--admin-font-title\)\]/,
  'default header keeps the 22px title token'
);
assert.match(
  headerFn,
  /data-density="compact"[\s\S]*text-\[length:var\(--admin-font-title-compact\)\]/,
  'compact header keeps the 20px title token'
);

assert.match(
  scaffoldSource,
  /export function BackofficeConfigurationHeader\(props: BackofficeConfigurationHeaderProps\) \{\n  return <BackofficePageHeader \{\.\.\.props\} \/>;/,
  'configuration header remains a passthrough of the shared page header'
);

const runtimeHeader = runtimeProfilesSource.match(
  /<BackofficeConfigurationHeader[\s\S]*?\n      \/>/
)?.[0] ?? '';
assert.doesNotMatch(
  runtimeHeader,
  /summaryAside=\{/,
  'runtime profiles must not keep media recognition in the page-header aside'
);
assert.match(
  runtimeHeader,
  /secondaryAction=\{\([\s\S]*action_open_suppliers[\s\S]*action_technical_info[\s\S]*data-ui="media-recognition-policy"/,
  'site media recognition sits as a compact header-right block under the title-row links'
);
assert.doesNotMatch(
  runtimeProfilesSource,
  /<\/AdminDataTableFrame>[\s\S]*data-ui="media-recognition-policy"/,
  'site media recognition must not remain below the directory frame'
);
assert.doesNotMatch(
  runtimeProfilesSource.slice(
    runtimeProfilesSource.indexOf('<AdminDataTableFrame'),
    runtimeProfilesSource.indexOf('</AdminDataTableFrame>') + 24,
  ),
  /data-ui="media-recognition-policy"/,
  'site media recognition must not sit inside the directory frame'
);
assert.doesNotMatch(
  (runtimeProfilesSource.split('data-ui="media-recognition-policy"')[1] || '').slice(0, 4000),
  /<details/,
  'site media recognition must not be hidden in a disclosure'
);
assert.doesNotMatch(
  runtimeProfilesSource,
  /<details[^>]*data-ui="media-recognition-policy"|<details[\s\S]{0,400}data-ui="media-recognition-policy"/,
  'site media recognition must not be wrapped in a disclosure'
);
assert.doesNotMatch(
  (runtimeProfilesSource.split('data-ui="media-recognition-policy"')[1] || '').slice(0, 4000),
  /justify-between/,
  'runtime profiles must not stretch the media-recognition cluster toward the left header counts'
);

console.log('admin page-header summary batch 4 contract passed');
