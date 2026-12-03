import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const scaffoldSource = readFileSync(fromFrontendRoot('src/components/backoffice/BackofficeScaffold.tsx'), 'utf8');
const overviewSource = readFileSync(fromFrontendRoot('src/app/admin/page.tsx'), 'utf8');
const aiResourcesSource = readFileSync(fromFrontendRoot('src/app/admin/ai-resources/page.tsx'), 'utf8');
const runtimeProfilesSource = readFileSync(fromFrontendRoot('src/app/admin/runtime-profiles/page.tsx'), 'utf8');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');

assert.match(
  specSource,
  /2026-11-27 操作者授权第七批：.*§2\.9/,
  'admin UI spec status must record the seventh-batch authorization'
);
assert.match(
  specSource,
  /## 2\.9 概览默认页头横向构图/,
  'admin UI spec must add §2.9 for overview header horizontal composition'
);
const specBatch = specSource.slice(specSource.indexOf('## 2.9'), specSource.indexOf('## 3.'));
assert.match(specBatch, /结论（「平台仍在承载流量…」/, 'spec §2.9 keeps the conclusion on the left');
assert.match(specBatch, /整组移到右侧/, 'spec §2.9 moves the readiness group to the right');
assert.match(specBatch, /不得用 `justify-between` \/ `flex-1` \/ `xl:text-right` 拉满/, 'spec §2.9 keeps packed counts unstretched');
assert.match(specBatch, /不要改共享默认密度页头/, 'spec §2.9 must not retarget the shared default header');
assert.match(specBatch, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 7 must leave the commercial freeze hint untouched');
assert.match(specSource, /## 2\.8 默认密度页头纵向节奏/, 'prior §2.8 vertical rhythm stays in force');

assert.match(
  standardSource,
  /### 2\.8 Overview Default Page-Header Horizontal Composition/,
  'UI standard must record overview header horizontal composition'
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
assert.match(defaultBranch, /className="space-y-1"/, 'shared default-density vertical rhythm stays space-y-1');
assert.match(
  defaultBranch,
  /text-\[length:var\(--admin-font-title\)\]/,
  'shared default header keeps the 22px title token'
);
assert.match(
  defaultBranch,
  /flex flex-wrap items-center justify-between gap-x-4 gap-y-2/,
  'shared title-row actions stay on the right'
);
assert.match(
  defaultBranch,
  /descriptionDisplay === 'visible' \? <p className="max-w-\[80ch\] text-sm leading-5/,
  'shared visible description leading stays tight'
);

const compactBranch = headerFn.match(/data-density="compact"[\s\S]*?<BackofficePageHeaderSummary[\s\S]*?\/>/)?.[0] ?? '';
assert.match(compactBranch, /className="space-y-2"/, 'compact queue headers are not crushed further');
assert.match(
  compactBranch,
  /text-\[length:var\(--admin-font-title-compact\)\]/,
  'compact headers keep the 20px title token'
);

const summary = scaffoldSource.match(
  /function BackofficePageHeaderSummary\([\s\S]*?\n\}\n/
)?.[0] ?? '';
assert.match(
  summary,
  /className="inline-flex w-fit max-w-full flex-wrap items-center gap-x-4 gap-y-2"/,
  'shared summary row stays a left-aligned wrapping group'
);
assert.doesNotMatch(summary, /pt-1|justify-between|flex-1|xl:text-right/, 'shared summary must not stretch or reopen extra top padding');

const context = scaffoldSource.match(
  /function BackofficePageContext\([\s\S]*?\n\}\n/
)?.[0] ?? '';
assert.match(
  context,
  /data-ui="backoffice-page-context" className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1/,
  'shared page context still places scope on the left and the right slot on the right'
);
assert.match(context, /data-ui="backoffice-page-scope"/, 'shared scope slot remains');
assert.match(context, /data-ui="backoffice-page-freshness"/, 'shared freshness/right slot remains');

const headerStart = overviewSource.indexOf('<BackofficePageHeader');
const readinessAt = overviewSource.indexOf('admin-overview-readiness', headerStart);
const headerEnd = overviewSource.indexOf('/>', readinessAt);
const overviewHeader = headerStart >= 0 && headerEnd > headerStart
  ? overviewSource.slice(headerStart, headerEnd + 2)
  : '';
assert.match(
  overviewHeader,
  /scope=\{\(\s*<p role="status" data-ui="admin-overview-conclusion"/,
  'overview conclusion stays in the left scope slot'
);
assert.match(
  overviewHeader,
  /freshness=\{\([\s\S]*data-ui="admin-overview-readiness" className="space-y-0\.5"/,
  'overview readiness group is passed in the right-side freshness slot'
);
const scopeProp = overviewHeader.match(/scope=\{\([\s\S]*?\)\}/)?.[0] ?? '';
assert.match(scopeProp, /admin-overview-conclusion/, 'scope prop contains the conclusion');
assert.doesNotMatch(
  scopeProp,
  /admin-overview-readiness/,
  'overview readiness must not remain stacked inside the left scope'
);
assert.match(
  overviewHeader,
  /data-ui="admin-overview-readiness"[\s\S]*admin\.hierarchy\.readiness_scope[\s\S]*admin\.overview_metrics_unknown/,
  'readiness label and the metrics helper stay visible in the same tighter group'
);
assert.match(
  overviewHeader,
  /secondaryAction=\{<AdminRefreshButton[\s\S]*primaryAction=\{\(/,
  'overview keeps refresh and the primary runtime action on the title-row right'
);
assert.match(overviewHeader, /summaryItems=\{primaryMetrics/, 'overview still uses the shared packed summary counts');
assert.doesNotMatch(
  overviewHeader,
  /justify-between|flex-1|xl:text-right/,
  'overview header usage must not re-stretch the packed counts'
);

assert.doesNotMatch(
  aiResourcesSource,
  /freshness=\{/,
  'ai-resources must not pick up the overview-only freshness composition'
);
assert.doesNotMatch(
  runtimeProfilesSource,
  /freshness=\{/,
  'runtime-profiles must not pick up the overview-only freshness composition'
);
assert.match(
  runtimeProfilesSource,
  /<BackofficeConfigurationHeader/,
  'runtime profiles still uses the shared configuration header'
);

console.log('admin overview header composition batch 7 contract passed');
