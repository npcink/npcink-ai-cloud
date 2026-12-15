import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { frontendRoot } from './_paths.mjs';

const page = readFileSync(resolve(frontendRoot, 'src/app/admin/subscriptions/[subscriptionId]/page.tsx'), 'utf8');
const returnContext = readFileSync(resolve(frontendRoot, 'src/lib/admin-return-context.ts'), 'utf8');

assert.match(page, /normalizeAdminReturnTo[\s\S]*ADMIN_QUEUE_PATHNAMES\.subscriptions[\s\S]*admin\.back_to_subscriptions/, 'subscription detail must use the shared safe return path contract');
assert.match(returnContext, /allowedPathnames[\s\S]*parsed\.pathname !== rawPathname[\s\S]*parsed\.hash/, 'shared return context must exact-match caller-allowed queues and reject fragments');
assert.doesNotMatch(returnContext, /\bwindow\b|useRouter|usePathname|useSearchParams|permission|capability/, 'shared return context must remain a pure navigation contract without router, browser, or authorization ownership');
assert.doesNotMatch(page, /normalizeSubscriptionReturnTo/, 'subscription detail must not restore a route-local return normalizer');
const commercialCopy = readFileSync(resolve(frontendRoot, 'src/lib/admin-commercial-copy.ts'), 'utf8');
const i18n = readFileSync(resolve(frontendRoot, 'src/lib/i18n.ts'), 'utf8');
const auditSummary = readFileSync(resolve(frontendRoot, 'src/components/admin/AdminAuditSummaryPanel.tsx'), 'utf8');

assert.match(page, /conclusionTitle[\s\S]*conclusionDescription[\s\S]*accountCoverageHref/, 'subscription detail must derive one current conclusion and one bounded next destination');
assert.match(page, /admin\.subscription_detail\.current_follow_up[\s\S]*needsCustomerCoverage && accountCoverageHref[\s\S]*admin\.subscription_detail\.open_customer_coverage_action[\s\S]*hasSnapshotFollowUp/, 'service coverage must stay ahead of statistics maintenance in the first-screen actions');
assert.match(page, /className=\{needsCustomerCoverage \? 'btn btn-secondary' : 'btn btn-primary'\}/, 'statistics refresh is secondary while customer coverage needs attention');
assert.match(page, /BackofficePageHeader[\s\S]*secondaryAction=\{\([\s\S]*admin\.back_to_subscriptions[\s\S]*summaryItems=\{\[/, 'the shared page header must preserve one compact return action and factual summary');
assert.match(page, /data-ui="subscription-summary-card"[\s\S]*admin\.subscription_detail\.basic_information[\s\S]*<dl/, 'subscription facts must fill the top summary beside the current conclusion');
assert.match(page, /data-ui="subscription-operational-grid"[\s\S]*xl:grid-cols-2[\s\S]*2xl:grid-cols-[\s\S]*admin\.subscription_detail\.usage_title[\s\S]*admin\.subscription_detail\.covered_sites_label/, 'usage, sites, and audit must share one responsive operational grid');
assert.match(page, /AdminAuditSummaryPanel[\s\S]*display="table"/, 'subscription audit evidence must use the compact table presentation');
assert.match(page, /BackofficeDisclosure[\s\S]*admin\.subscription_detail\.advanced_operational_evidence[\s\S]*admin\.subscription_detail\.route_hint[\s\S]*BackofficeIdentifier/, 'boundary copy and support identifiers must remain behind the advanced disclosure');
assert.doesNotMatch(page, /BackofficeMetricStrip|BackofficeStackCard/, 'subscription detail must not regress to a repeated metric-card mosaic');
const costDisplay = readFileSync(resolve(frontendRoot, 'src/components/admin/AdminProviderCostCny.tsx'), 'utf8');
assert.match(page, /recordedCost: readMeterCostCny\(usage\)[\s\S]*data-ui="cost-snapshot-completeness"[\s\S]*<AdminProviderCostCny cost=\{normalized.recordedCost\}/, 'render recorded ledger coverage and CNY evidence in the existing usage cell');
assert.match(costDisplay, /admin\.provider_cost_cny\.subtotal[\s\S]*admin\.provider_cost_cny\.coverage[\s\S]*admin\.provider_cost_cny\.legacy_gap/, 'known subtotal, priced coverage and legacy gaps remain visible together');
assert.match(page, /BackofficeDiagnosticNotice[\s\S]*setLoadVersion/, 'initial read failures must preserve the route shell and provide bounded retry');
assert.doesNotMatch(page, /window\.location\.reload/, 'retry must not reload the entire admin application');
assert.match(auditSummary, /eventTotal > 0[\s\S]*AdminInspectorDrawer[\s\S]*trailItems\.map/, 'audit action must appear only for non-empty evidence and open a human-readable drawer');
assert.doesNotMatch(auditSummary, /<Link[^>]+href=\{trailHref\}|target="_blank"/, 'audit evidence must never navigate an operator directly to the JSON API');

for (const text of [
  'Read current status and grace posture first.',
  'Use site detail and filtered audit evidence to confirm whether snapshot posture and impact are aligned.',
  'Open site detail for runtime and entitlement impact.',
]) {
  assert.ok(commercialCopy.includes(`'${text}'`), `known backend copy must be localized: ${text}`);
}

for (const key of [
  'admin.subscription_detail.load_error_title',
  'admin.subscription_detail.current_follow_up',
  'admin.subscription_detail.follow_up_focus',
  'admin.subscription_detail.conclusion_snapshot_title',
  'admin.subscription_detail.conclusion_coverage_title',
  'admin.subscription_detail.open_customer_coverage_action',
  'admin.subscription_detail.advanced_operational_evidence',
  'admin.provider_cost_cny.legacy_gap',
]) {
  const occurrences = Array.from(i18n.matchAll(new RegExp(`'${key.replaceAll('.', '\\.')}':`, 'g'))).length;
  assert.equal(occurrences, 2, `${key} must exist in English and Simplified Chinese`);
}

assert.doesNotMatch(
  page,
  /data-ui="subscription-summary-card"[\s\S]*admin\.subscription_detail\.covered_sites_label[\s\S]*siteCountValue/,
  'subscription facts must not repeat the covered-sites count already shown in the page header'
);
assert.doesNotMatch(page, /relatedSiteCountLabel/, 'the covered-sites card must not keep a count chip');

console.log('admin_subscription_detail_pc_v2_contract: ok');
