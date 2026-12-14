import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const FRONTEND_ROOT = resolve(fileURLToPath(new URL('../..', import.meta.url)));
const readSource = (path) => readFileSync(resolve(FRONTEND_ROOT, path), 'utf8');

const layoutSource = readSource('src/app/admin/layout.tsx');
const pluginSource = readSource('src/app/admin/plugin-observability/page.tsx');
const troubleshootingSource = readSource('src/app/admin/troubleshooting/page.tsx');
const exactRunSource = readSource('src/features/admin/observability/useRuntimeRunEvidence.ts');

assert.match(
  layoutSource,
  /error instanceof ApiError[\s\S]*error\.statusCode === 401[\s\S]*error\.statusCode === 403[\s\S]*window\.location\.replace/,
  'Admin session bootstrap must redirect only for explicit authentication or authorization failures'
);
assert.match(
  layoutSource,
  /if \(!cancelled\) \{\s*setAdminSessionReady\(true\);\s*\}/,
  'Admin session bootstrap must preserve the current route after a non-auth transport failure'
);

for (const [label, source] of [
  ['plugin observability', pluginSource],
]) {
  assert.match(
    source,
    /requestAbortRef\.current\?\.abort\(\)[\s\S]*new AbortController\(\)[\s\S]*signal: controller\.signal/,
    `${label} must cancel the obsolete request before starting its replacement`
  );
  assert.match(
    source,
    /sequence !== requestSequenceRef\.current[\s\S]*return/,
    `${label} must reject stale responses even when cancellation races with completion`
  );
  assert.match(
    source,
    /return \(\) => \{\s*requestSequenceRef\.current \+= 1;\s*requestAbortRef\.current\?\.abort\(\);\s*\}/,
    `${label} cleanup must invalidate and abort the active request`
  );
}

for (const [label, source] of [
  ['runtime summary', troubleshootingSource],
  ['exact runtime lookup', exactRunSource],
]) {
  assert.match(source, /new AbortController\(\)[\s\S]*signal: controller\.signal/, `${label} sends an abortable request`);
  assert.match(source, /if \(controller\.signal\.aborted\) return;/, `${label} must ignore results after cancellation`);
  assert.match(source, /return \(\) => controller\.abort\(\)/, `${label} aborts the obsolete effect before replacement`);
}
assert.match(troubleshootingSource, /snapshot\?\.scope === scope \? snapshot\.data : null/,
  'summary snapshot is visible only in its original scope');
assert.match(exactRunSource, /snapshot\?\.key === key \? snapshot : null/,
  'exact evidence is visible only for the current scoped attempt');

console.log('frontend_request_context_contract: ok');
