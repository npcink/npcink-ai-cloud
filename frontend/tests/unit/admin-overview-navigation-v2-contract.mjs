import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const overview = readFileSync(resolve(process.cwd(), 'src/app/admin/page.tsx'), 'utf8');
const layout = readFileSync(resolve(process.cwd(), 'src/app/admin/layout.tsx'), 'utf8');
const i18n = readFileSync(resolve(process.cwd(), 'src/lib/i18n.ts'), 'utf8');

const quickLinksStart = overview.indexOf('const quickLinks = [');
const quickLinksEnd = overview.indexOf('const primaryRow', quickLinksStart);
assert.ok(quickLinksStart > 0 && quickLinksEnd > quickLinksStart, 'overview quick destinations must remain explicit');
const quickLinksSource = overview.slice(quickLinksStart, quickLinksEnd);
assert.equal(
  Array.from(quickLinksSource.matchAll(/href: '\/admin\//g)).length,
  5,
  'overview keeps only the canonical follow-up destinations; customer search is separate'
);

assert.doesNotMatch(overview, /AdminWorkspaceSplit/, 'overview must not keep supporting evidence beside the primary work surface');
assert.doesNotMatch(overview, /secondaryActionHref|secondaryActionLabel/, 'overview header must keep one primary next action');
assert.match(overview, /const actionItems = operatorWatchItems\.map\(/, 'the first-screen action list must come from the backend operator projection');
assert.match(overview, /data-ui="admin-overview-action-list"[\s\S]*actionItems\.map/, 'the first screen must render one row per projected action');
assert.match(overview, /href: overviewActionHref\(item\.scope,[\s\S]*source\?\.code === \'runtime_telemetry\'/, 'every action row must open the queue that owns its scope');
assert.doesNotMatch(overview, /className="group block rounded-2xl border/, 'overview must not keep static destination cards above the data-driven action list');
assert.doesNotMatch(overview, /<details|home_extended_evidence_title|evidenceWindowMetrics|recentAuditSummary/, 'the duplicated analysis should be removed, not collapsed');
assert.match(overview, /<table aria-labelledby="overview-attention-title"/, 'the overview has one accessible action table');
assert.match(overview, /id: 'runtime-attention'/, 'legacy runtime deep links land on the investigation entry');
assert.match(overview, /BackofficeDiagnosticNotice/, 'overview loading failure must remain scoped and retryable');
assert.match(overview, /BackofficeLayer[\s\S]*admin\.home_loading_desc/, 'overview loading state must preserve its route shell');
assert.match(overview, /setTimeout\(\(\) => controller\.abort\(\), 12000\)/, 'overview request must not remain loading indefinitely');
assert.match(overview, /createApiClient\(\{ idempotencyPrefix: 'admin_overview' \}\)/, 'overview must use the shared strict ApiClient');
assert.doesNotMatch(overview, /\bfetch\s*\(/, 'overview must not bypass the shared strict ApiClient');
assert.doesNotMatch(overview, /platformCreditSummary|platform_credit_summary/, 'overview must not load deep platform credit detail');
assert.match(overview, /issueTitle\(alert, t\)/, 'overview watch items must localize known runtime alerts');
assert.match(overview, /issueImpact\(alert\.code, t\)/, 'overview evidence must localize known runtime summaries');
assert.match(overview, /issueCount\(\{ code: alert\.code, count: alert\.count \}, t\)/, 'use the focused issue count, not the number of alert categories');
assert.match(overview, /raw\?\.operator_projection/, 'overview must consume the backend-owned operator projection');
assert.match(overview, /admin-overview-operator-projection-v1/, 'overview must fail closed on an unknown projection revision');
assert.match(overview, /overview\.operatorProjection\.conclusionCode/, 'overview conclusion must be selected by the backend projection');
assert.match(overview, /overview\.operatorProjection\.primaryAction\.kind/, 'overview primary action must be selected by the backend projection');
assert.match(overview, /operatorPrimaryActionCandidate\.startsWith\('\/admin\/'\)/, 'overview must constrain projected actions to Admin routes');
assert.doesNotMatch(overview, /runtimeSummary\.guardEvents >= 25/, 'overview must not recreate backend operator thresholds');
assert.doesNotMatch(overview, /firstOperatorWatchScope/, 'overview must not infer action ownership from rendered watch-item order');
assert.match(overview, /admin\.home_readiness_unknown_desc/, 'overview must distinguish unavailable readiness from a ready platform');
assert.match(overview, /admin\.home_primary_action_readiness/, 'blocked readiness must lead to the diagnostic surface');
assert.match(i18n, /'admin\.home_readiness_blocked': '未达到运营就绪'/, 'formal readiness status must be localized');

for (const route of [
  '/admin/media-observability',
  '/admin/vector-observability',
  '/admin/agent-feedback',
]) {
  assert.match(layout, new RegExp(`href: '${route}'`), `${route} must be discoverable in the quick switcher`);
}
assert.doesNotMatch(layout, /href: '\/admin\/portal-users'/, 'customer identity must not remain a separate admin destination');
assert.match(layout, /admin\.nav_group_diagnostics/, 'contextual diagnostic commands must share a Diagnostics group');
assert.match(i18n, /'admin\.home_loading_desc': '正在加载当前平台结论和运营队列。'/, 'overview loading copy must be localized');
assert.match(i18n, /'admin\.home_error_desc': '无法加载平台概览，系统未执行任何运营操作。'/, 'overview error copy must be localized');
