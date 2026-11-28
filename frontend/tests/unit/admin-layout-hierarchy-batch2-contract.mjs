import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const scaffoldSource = readFileSync(fromFrontendRoot('src/components/backoffice/BackofficeScaffold.tsx'), 'utf8');
const overviewSource = readFileSync(fromFrontendRoot('src/app/admin/page.tsx'), 'utf8');
const coverageSource = readFileSync(fromFrontendRoot('src/app/admin/coverage/page.tsx'), 'utf8');
const troubleshootingSource = readFileSync(fromFrontendRoot('src/app/admin/troubleshooting/page.tsx'), 'utf8');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');

const defaultHeader = scaffoldSource.match(
  /if \(density === 'compact'\) \{[\s\S]*return \(\s*<div[\s\S]*?^  return \([\s\S]*?\n\}/m
)?.[0] ?? scaffoldSource.slice(scaffoldSource.indexOf("if (density === 'compact')"));

assert.match(
  scaffoldSource,
  /data-density="default"[\s\S]*text-\[length:var\(--admin-font-title\)\]/,
  'default header keeps the 22px title token'
);
assert.match(
  scaffoldSource,
  /data-density="compact"[\s\S]*text-\[length:var\(--admin-font-title-compact\)\]/,
  'compact header keeps the 20px title token'
);
assert.doesNotMatch(
  scaffoldSource,
  /data-density="default"[\s\S]*glass-panel/,
  'default page header must not wrap identity in a glass card'
);
assert.doesNotMatch(
  scaffoldSource,
  /data-density="default"[\s\S]*rounded-\[1\.6rem\]/,
  'default page header must not use an independent large rounded card'
);

const actionBlock = overviewSource.match(
  /data-ui="admin-overview-action"[\s\S]*?<\/div>\s*\)\)\}/
)?.[0] ?? '';
assert.match(actionBlock, /data-ui="admin-overview-action"/, 'overview todo rows remain marked');
assert.doesNotMatch(
  actionBlock,
  /justify-between/,
  'overview todo rows must not stretch counts with justify-between'
);
assert.match(
  actionBlock,
  /md:flex-row md:items-center md:gap-x-4/,
  'overview todo rows pack the count next to the title group'
);

assert.match(
  coverageSource,
  /freshness=\{[\s\S]*common\.updated_at[\s\S]*activeQueue\.generated_at/,
  'coverage freshness belongs in the page header'
);
assert.match(
  coverageSource,
  /data-ui="coverage-more-status-filters"[\s\S]*admin\.coverage\.more_status_filters/,
  'zero-count coverage statuses sit behind a more-statuses disclosure'
);
assert.match(
  coverageSource,
  /filter\.value === 'needs_action' \|\| filter\.value === 'all' \|\| filter\.count > 0 \|\| view === filter\.value/,
  'valued coverage statuses, needs-action, all, and the active view stay discoverable'
);

const metricsBlock = troubleshootingSource.match(
  /data-ui="runtime-diagnostic-metrics"[\s\S]*?<\/dl>/
)?.[0] ?? '';
assert.match(metricsBlock, /data-ui="runtime-diagnostic-metrics"/, 'diagnostic metrics marker remains');
assert.match(metricsBlock, /data-ui="runtime-data-integrity"/, 'completeness caveat stays on coverage metrics');
assert.doesNotMatch(
  metricsBlock,
  /grid-cols-\[minmax\(4rem/,
  'diagnostic metrics must not use the three-column metric wall'
);
assert.doesNotMatch(
  metricsBlock,
  /text-base/,
  'diagnostic metrics must not use large-numeral tile type'
);
assert.match(
  metricsBlock,
  /flex flex-wrap items-baseline/,
  'diagnostic metrics use a compact wrapping row'
);
assert.match(
  troubleshootingSource,
  /data-ui="runtime-period-assessment"[^>]*flex flex-wrap items-start/,
  'wide diagnostic conclusion and metrics pack in a compact wrapping cluster (batch 15 supersedes the mid-gap two-pane split)'
);
assert.doesNotMatch(
  troubleshootingSource,
  /data-ui="runtime-period-assessment"[\s\S]*min-\[1280px\]:grid-cols-\[minmax\(0,1fr\)_minmax\(24rem,0\.85fr\)\]/,
  'period assessment must not use the mid-gap 1fr / 0.85fr split'
);
assert.match(
  troubleshootingSource,
  /toolbarControls=\{<AdminObservationWindow/,
  'the header observation window remains the current-window control'
);

assert.match(specSource, /## 2\.4 页眉平铺、待办密度与指标收紧/, 'admin UI spec records the layout-hierarchy authorization');
assert.match(standardSource, /### 2\.3 Layout Hierarchy/, 'UI standard records the layout-hierarchy rules');

console.log('admin layout hierarchy batch-2 contract passed');
