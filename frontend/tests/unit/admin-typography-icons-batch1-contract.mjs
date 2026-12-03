import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const globalStylesSource = readFileSync(fromFrontendRoot('src/app/globals.css'), 'utf8');
const iconSource = readFileSync(fromFrontendRoot('src/components/admin/AdminIcon.tsx'), 'utf8');
const scaffoldSource = readFileSync(fromFrontendRoot('src/components/backoffice/BackofficeScaffold.tsx'), 'utf8');
const badgeSource = readFileSync(fromFrontendRoot('src/components/backoffice/BackofficeStatusBadge.tsx'), 'utf8');
const tagSource = readFileSync(fromFrontendRoot('src/components/backoffice/BackofficeTag.tsx'), 'utf8');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');

function readAdmin(path) {
  return readFileSync(fromFrontendRoot(path), 'utf8');
}

const queueHeaderSources = [
  ['accounts', 'src/app/admin/accounts/page.tsx'],
  ['subscriptions', 'src/app/admin/subscriptions/page.tsx'],
  ['coverage', 'src/app/admin/coverage/page.tsx'],
  ['support', 'src/features/admin/support-requests/SupportRequestsWorkspace.tsx'],
].map(([name, path]) => [name, readAdmin(path)]);

const refreshSources = [
  ['overview', 'src/app/admin/page.tsx'],
  ['accounts', 'src/app/admin/accounts/page.tsx'],
  ['account detail', 'src/app/admin/accounts/[accountId]/page.tsx'],
  ['subscriptions', 'src/app/admin/subscriptions/page.tsx'],
  ['coverage', 'src/app/admin/coverage/page.tsx'],
  ['plans', 'src/app/admin/plans/page.tsx'],
  ['credit packs', 'src/app/admin/credit-packs/page.tsx'],
  ['agent feedback', 'src/app/admin/agent-feedback/page.tsx'],
  ['media observability', 'src/app/admin/media-observability/page.tsx'],
  ['plugin observability', 'src/app/admin/plugin-observability/page.tsx'],
  ['vector observability', 'src/app/admin/vector-observability/page.tsx'],
  ['usage statistics', 'src/app/admin/usage-statistics/page.tsx'],
  ['troubleshooting', 'src/app/admin/troubleshooting/page.tsx'],
  ['audit', 'src/features/admin/audit/AdminAuditWorkspace.tsx'],
  ['support', 'src/features/admin/support-requests/SupportRequestsWorkspace.tsx'],
  ['payment orders', 'src/features/admin/accounts/AccountPaymentOrders.tsx'],
].map(([name, path]) => [name, readAdmin(path)]);

const clearFilterSources = [
  ['accounts', 'src/app/admin/accounts/page.tsx'],
  ['subscriptions', 'src/app/admin/subscriptions/page.tsx'],
];

assert.match(
  globalStylesSource,
  /--admin-font-title:\s*1\.375rem;/,
  'default page title token is 22px'
);
assert.match(
  globalStylesSource,
  /--admin-font-title-compact:\s*1\.25rem;/,
  'compact page title token is 20px'
);
assert.match(
  globalStylesSource,
  /--admin-font-title-weight:\s*600;/,
  'page title weight is semibold'
);
assert.match(
  globalStylesSource,
  /--admin-font-section:\s*1rem;/,
  'section title token is 16px'
);
assert.match(
  globalStylesSource,
  /--admin-font-body:\s*0\.875rem;/,
  'body token is 14px'
);
assert.match(
  globalStylesSource,
  /--admin-font-meta:\s*0\.75rem;/,
  'meta token is 12px'
);
assert.match(
  globalStylesSource,
  /--admin-font-meta-leading:\s*1\.25rem;/,
  'meta leading is 20px / leading-5'
);
assert.match(
  globalStylesSource,
  /--admin-icon-stroke-width:\s*1\.75;/,
  'icon stroke token is 1.75'
);
assert.match(
  globalStylesSource,
  /\.admin-shell \.glass-panel h1 \{[\s\S]*font-size:\s*var\(--admin-font-title\)/,
  'glass-panel h1 uses the shared title token'
);
assert.doesNotMatch(
  globalStylesSource,
  /\.admin-shell \.glass-panel h1 \{[\s\S]*font-size:\s*1\.55rem/,
  'glass-panel h1 must not hard-code a larger title size'
);
assert.match(
  globalStylesSource,
  /\.admin-shell \{[\s\S]*font-size:\s*var\(--admin-font-body\)/,
  'admin shell inherits the 14px body token'
);
assert.match(
  globalStylesSource,
  /\.admin-shell \.btn \{[\s\S]*font-size:\s*var\(--admin-font-body\)/,
  'admin buttons use the 14px body token'
);
assert.match(
  globalStylesSource,
  /\.admin-shell \.admin-icon-btn \{/,
  'shared icon-button class exists'
);

assert.match(
  scaffoldSource,
  /data-density="compact"[\s\S]*text-\[length:var\(--admin-font-title-compact\)\]/,
  'compact header title uses the 20px token'
);
assert.match(
  scaffoldSource,
  /data-density="default"[\s\S]*text-\[length:var\(--admin-font-title\)\]/,
  'default header title uses the 22px token'
);
assert.doesNotMatch(
  scaffoldSource,
  /md:text-\[2rem\]/,
  'page header must not enlarge titles to 32px'
);
assert.match(
  scaffoldSource,
  /if \(density === 'compact'\) \{[\s\S]*descriptionDisplay === 'visible'[\s\S]*<BackofficeInfoHint detail=\{description\} \/>/,
  'compact header treats omitted descriptionDisplay as a title hint'
);

assert.match(
  badgeSource,
  /text-\[length:var\(--admin-font-meta\)\]/,
  'status badges use the 12px meta token'
);
assert.doesNotMatch(
  badgeSource,
  /uppercase tracking-\[0\.14em\]/,
  'status badges must not keep micro uppercase tracking'
);
assert.match(
  tagSource,
  /text-\[length:var\(--admin-font-meta\)\]/,
  'tags use the 12px meta token'
);

assert.match(iconSource, /export function AdminIcon/, 'shared AdminIcon exists');
assert.match(iconSource, /export function AdminRefreshButton/, 'shared AdminRefreshButton exists');
assert.match(iconSource, /viewBox=\{ADMIN_ICON_VIEWBOX\}|viewBox="0 0 24 24"/, 'icons use a 24-pixel grid');
assert.match(iconSource, /ADMIN_ICON_STROKE_WIDTH = 1\.75/, 'default stroke width is 1.75');
assert.match(iconSource, /stroke="currentColor"/, 'icons inherit currentColor');
assert.doesNotMatch(
  iconSource,
  /from ['"]@\/components\/portal|from ['"]@\/features\/portal|portal-icons/,
  'AdminIcon must not import a Portal icon kit'
);
assert.match(
  iconSource,
  /data-ui="admin-refresh-action"[\s\S]*aria-label=\{accessibleName\}[\s\S]*title=\{accessibleName\}/,
  'refresh icon button exposes an accessible name and tooltip'
);

for (const [name, source] of queueHeaderSources) {
  assert.match(
    source,
    /<BackofficePageHeader[\s\S]{0,200}density="compact"/,
    `${name} queue uses a compact page header`
  );
}

for (const [name, source] of refreshSources) {
  assert.match(
    source,
    /<AdminRefreshButton[\s\S]*?(label=\{|label=\{c\()/,
    `${name} refresh action uses AdminRefreshButton with a visible accessible label`
  );
}

for (const [name, path] of clearFilterSources) {
  const source = readAdmin(path);
  assert.match(
    source,
    /underline-offset-2[\s\S]*common\.clear_filters/,
    `${name} clear filters remains a text link`
  );
  assert.doesNotMatch(
    source,
    /<AdminRefreshButton[\s\S]{0,200}clear_filters|<AdminIcon name="[^"]+"[\s\S]{0,120}clear_filters/,
    `${name} clear filters must not become an icon button`
  );
}

assert.match(
  specSource,
  /## 2\.3 图标、字号与队列 compact 页眉/,
  'admin UI spec records the typography and icon authorization'
);
assert.match(
  specSource,
  /清除筛选[\s\S]{0,40}保持文字链/,
  'admin UI spec keeps clear-filters as a text link'
);
assert.match(
  standardSource,
  /### 2\.1 Typography Scale/,
  'UI standard records the typography scale'
);
assert.match(
  standardSource,
  /### 2\.2 Icon System And Refresh Actions/,
  'UI standard records the icon and refresh rules'
);

console.log('admin typography and icons batch-1 contract passed');
