import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import { fromFrontendRoot } from './_paths.mjs';

const read = path => readFileSync(fromFrontendRoot(path), 'utf8');
const page = read('src/app/admin/troubleshooting/page.tsx');
const table = read('src/features/admin/observability/RuntimeAnomalyTable.tsx');
const exact = read('src/features/admin/observability/ExactRuntimeRun.tsx');
const copy = read('src/features/admin/observability/DiagnosticAiCopy.tsx');
const catalog = read('src/features/admin/observability/runtimeIssueCatalog.ts');
const i18n = read('src/lib/i18n.ts');
const zhStart = i18n.indexOf("'zh-CN': {");
assert.ok(zhStart > 0, 'i18n dictionary must contain a Simplified Chinese section');

// Collect literal keys from all route modules, including conditional and catalog keys.
const sources = [page, table, exact, copy, catalog].join('\n');
const keys = new Set(Array.from(sources.matchAll(/['`](admin\.[a-z0-9_.]+)['`]/g), match => match[1]));
for (const key of keys) {
  assert.ok(i18n.slice(0, zhStart).includes(`'${key}':`), `${key} must exist in English`);
  assert.ok(i18n.slice(zhStart).includes(`'${key}':`), `${key} must exist in Simplified Chinese`);
}

for (const key of ['window', 'site', 'function', 'since', 'focus', 'evidence', 'run_id']) {
  assert.ok(page.includes(`searchParams.get('${key}')`), `${key} stays URL-addressable`);
}
assert.match(page, /normalizeRuntimeTelemetry/);
assert.match(table, /from '.\/runtimeIssueCatalog'/);
assert.equal((table.match(/<table\b/g) ?? []).length, 1, 'diagnostics has one anomaly table');
assert.match(table, /<th scope="row"[^>]*>\{issueTitle\(row, t\)\}/, 'render the readable issue name, not the raw code');
assert.match(table, /issue_code: row\.code/, 'retain the original code in the AI context');
assert.match(table, /data-ui="runtime-diagnostic-conclusion"[\s\S]*sample_limited[\s\S]*compact_not_verified/,
  'sample limits and recovery uncertainty are visible in the conclusion');
assert.match(exact, /<DiagnosticAiCopy exact query=/, 'verified exact runs can be handed to the CLI');
assert.match(copy, /navigator\.clipboard\.writeText[\s\S]*<textarea[^>]*readOnly/, 'copy includes a manual fallback');
assert.doesNotMatch(sources, /CompactRuntimeDiagnostics|runtime-diagnostic-inspector|runtime-evidence-lane-list|createCheckout|invoice_create|wordpress_write|auto_apply|publish_to_wordpress|registerAbility|workflowRegistry|routerEditor|promptEditor/,
  'diagnostics must not restore removed workbenches or add write ownership');

console.log('admin troubleshooting i18n and one-table contract passed');
