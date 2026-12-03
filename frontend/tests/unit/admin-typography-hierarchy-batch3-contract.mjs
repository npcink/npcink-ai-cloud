import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const scaffoldSource = readFileSync(fromFrontendRoot('src/components/backoffice/BackofficeScaffold.tsx'), 'utf8');
const overviewSource = readFileSync(fromFrontendRoot('src/app/admin/page.tsx'), 'utf8');
const accountDetailSource = readFileSync(fromFrontendRoot('src/app/admin/accounts/[accountId]/page.tsx'), 'utf8');
const accessPanelSource = readFileSync(fromFrontendRoot('src/features/admin/accounts/CustomerAccessPanel.tsx'), 'utf8');
const layoutSource = readFileSync(fromFrontendRoot('src/app/admin/layout.tsx'), 'utf8');
const globalsSource = readFileSync(fromFrontendRoot('src/app/globals.css'), 'utf8');
const economicsSource = readFileSync(fromFrontendRoot('src/app/admin/economics/page.tsx'), 'utf8');
const plansSource = readFileSync(fromFrontendRoot('src/app/admin/plans/page.tsx'), 'utf8');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');

assert.match(specSource, /## 2\.5 详情分区标题、紧凑指标与品牌重量/, 'admin UI spec must record the third typography batch');
assert.match(specSource, /density="compact"/, 'spec must require the compact metric-strip density');
assert.match(specSource, /admin\.economics\.refresh/, 'spec must keep the economics refresh copy key');
assert.match(
  specSource.slice(specSource.indexOf('## 2.5'), specSource.indexOf('## 3.')),
  /不重挂或删除 `admin\.commercial_freeze_hint`/,
  'batch 3 must leave the commercial freeze hint untouched'
);

assert.match(
  standardSource,
  /### 2\.4 Section Titles, Compact Metrics, And Brand Weight/,
  'UI standard must record section titles, compact metrics, and brand weight'
);
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

const compactStrip = scaffoldSource.match(
  /export function BackofficeMetricStrip\([\s\S]*?\n\}/
)?.[0] ?? '';
assert.match(compactStrip, /density = 'standard'/, 'metric strip accepts a density prop');
assert.match(
  compactStrip,
  /data-density=\{compact \? 'compact' : 'standard'\}/,
  'compact metric strip is marked with data-density'
);
assert.match(
  compactStrip,
  /compact\s*\n\s*\? 'font-medium text-\[length:var\(--admin-font-meta\)\]/,
  'compact labels use the meta token'
);
assert.match(
  compactStrip,
  /compact\s*\n\s*\? 'text-\[length:var\(--admin-font-section\)\]/,
  'compact values use the section token, not 1.45rem'
);
assert.match(
  compactStrip,
  /variant === 'portal'\s*\n\s*\? 'text-xs font-medium'/,
  'portal metric-strip typography stays unchanged'
);
assert.match(
  scaffoldSource,
  /admin-section-kicker/,
  'BackofficeLayer eyebrows use the shared section kicker, not wide tracking'
);

const evidence = overviewSource.slice(overviewSource.indexOf('runtimeEvidenceRef'));
assert.match(evidence, /admin-section-title/, 'overview extended evidence uses section titles');
assert.doesNotMatch(evidence, /text-xl font-semibold/, 'overview extended evidence must not keep text-xl hero titles');
assert.match(
  evidence,
  /density="compact" items=\{evidenceWindowMetrics\}/,
  'the usage snapshot metric strip is compact'
);
assert.match(
  evidence,
  /density="compact" items=\{commercialPanelMetrics\}/,
  'the commercial follow-up metric strip is compact'
);
assert.match(
  evidence,
  /density="compact" items=\{runtimeTelemetryMetrics\}/,
  'the runtime attention metric strip is compact'
);

assert.match(accessPanelSource, /admin-section-title/, 'customer access uses a section title');
assert.doesNotMatch(
  accessPanelSource,
  /text-xl font-semibold|tracking-\[0\.18em\]/,
  'customer access must not keep a hero title or wide-tracked kicker'
);
assert.doesNotMatch(
  accountDetailSource,
  /text-xl font-semibold/,
  'account detail tabs must not keep text-xl section heroes'
);
assert.doesNotMatch(
  accountDetailSource,
  /uppercase tracking-\[0\.(12|14|16|18)em\]/,
  'account detail kickers, definition labels, and table heads must drop wide uppercase tracking'
);
assert.doesNotMatch(
  accountDetailSource,
  /text-\[0\.68rem\][^\n]*tracking-\[/,
  'account detail definition labels must not keep 0.68rem tracked type'
);
assert.match(
  accountDetailSource,
  /<BackofficeMetricStrip\s+density="compact"/,
  'account-detail metric strips in scope use compact density'
);

assert.match(
  layoutSource,
  /truncate font-semibold text-\[length:var\(--admin-font-meta\)\]/,
  'sidebar wordmark uses the meta token'
);
assert.doesNotMatch(
  layoutSource,
  /tracking-\[0\.(24|3)em\]/,
  'sidebar and login wordmarks must not keep 0.24–0.3em tracking'
);
assert.doesNotMatch(
  layoutSource,
  /uppercase tracking-\[0\./,
  'brand wordmarks must not force uppercase wide tracking'
);

const brandMark = globalsSource.match(/\.brand-mark \{[\s\S]*?^\.dark \.brand-mark \{[\s\S]*?^\}/m)?.[0] ?? '';
assert.match(brandMark, /box-shadow:\s*none/, 'brand mark must drop the heavy colored shadow');
assert.doesNotMatch(
  brandMark,
  /0 8px 22px rgba\(37, 99, 235/,
  'brand mark must not keep the blue glow'
);

assert.match(
  economicsSource,
  /<AdminRefreshButton label=\{t\('admin\.economics\.refresh'\)\}/,
  'economics refresh keeps its existing copy as the accessible name'
);
assert.match(
  economicsSource,
  /data-ui="admin-refresh-action"|AdminRefreshButton/,
  'economics refresh is the shared icon button'
);
assert.doesNotMatch(
  economicsSource,
  /secondaryAction=\{<button[^>]*admin\.economics\.refresh/,
  'economics refresh must not remain a labeled text button'
);

const subscriptionCell = plansSource.match(
  /data-ui="plan-active-subscriptions-cell"[\s\S]*?<\/div>\s*<\/td>/
)?.[0] ?? '';
assert.match(subscriptionCell, /data-ui="plan-active-subscriptions-cell"/, 'plans subscription cell is marked');
assert.match(
  subscriptionCell,
  /admin\.plans\.all_subscriptions_action[\s\S]{0,300}<span aria-hidden="true">›<\/span>/,
  'the all-subscriptions action keeps its persistent link affordance'
);
assert.match(subscriptionCell, /whitespace-nowrap/, 'subscription cell links stay on one line');
assert.doesNotMatch(
  subscriptionCell,
  /formatInteger\(item\?\.subscription_counts\?\.active[^)]*\)\}<span aria-hidden="true">›<\/span>/,
  'the active count must not trail a chevron that reads like a comma'
);

console.log('admin typography hierarchy batch 3 contract passed');
