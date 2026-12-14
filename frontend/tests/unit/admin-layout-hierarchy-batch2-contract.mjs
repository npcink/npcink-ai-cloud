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

assert.match(overviewSource, /<tr key=\{[^\n]+data-ui="admin-overview-action"/, 'overview projects a single table row per task');
assert.match(overviewSource, /whitespace-nowrap px-4 py-2 text-right align-top tabular-nums/, 'overview counts stay in a compact numeric column');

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

assert.match(
  troubleshootingSource,
  /toolbarControls=\{<AdminObservationWindow/,
  'the header observation window remains the current-window control'
);

assert.match(specSource, /## 2\.4 页眉平铺、待办密度与指标收紧/, 'admin UI spec records the layout-hierarchy authorization');
assert.match(standardSource, /### 2\.3 Layout Hierarchy/, 'UI standard records the layout-hierarchy rules');

console.log('admin layout hierarchy batch-2 contract passed');
