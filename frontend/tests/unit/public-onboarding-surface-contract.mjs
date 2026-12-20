import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const read = (path) => readFileSync(resolve(process.cwd(), path), 'utf8');
const home = read('src/app/page.tsx');
const login = read('src/app/portal/login/page.tsx');
const loginLayout = read('src/app/portal/login/layout.tsx');
const register = read('src/app/portal/register/page.tsx');
const health = read('src/app/api/health/route.ts');
const publicShell = read('src/components/public/PublicSiteShell.tsx');
const publicNavigation = read('src/lib/public-navigation.ts');
const help = read('src/app/help/page.tsx');
const publicHeaderNavigation = publicNavigation
  .split('export const PUBLIC_HEADER_NAV_ITEMS = ')[1]
  .split('export const PUBLIC_FOOTER_NAV_ITEMS = ')[0];
const publicFooterNavigation = publicNavigation.split('export const PUBLIC_FOOTER_NAV_ITEMS = ')[1];
const publicStatus = read('src/components/public/PublicStatusSummary.tsx');
const statusPage = read('src/app/status/page.tsx');
const legacyFooter = read('src/components/ui/Footer.tsx');
const legacyNavbar = read('src/components/ui/Navbar.tsx');
const proxy = read('src/proxy.ts');

for (const [name, source] of [
  ['home', home],
  ['public shell', publicShell],
  ['legacy footer', legacyFooter],
  ['legacy navbar', legacyNavbar],
]) {
  assert.doesNotMatch(
    source,
    /href=["']\/admin\/login["']/,
    `${name} must not advertise the operator login on a public surface`
  );
}

assert.doesNotMatch(home, /<QqLoginButton/, 'home must keep one primary CTA instead of duplicating the login form');
assert.match(home, /href="\/portal\/register"/, 'home must keep a clear registration CTA');
assert.match(
  home,
  /验证成功即可获得 Free 服务[\s\S]*Npcink Cloud Addon/,
  'home must explain verified-registration Free before WordPress site connection'
);
for (const slug of ['npcink-cloud-addon', 'ai']) {
  assert.ok(help.includes(`href="https://wordpress.org/plugins/${slug}/"`), `help links to ${slug}`);
}
const registrationDescriptions = read('src/lib/i18n.ts').split('\n').filter(line => line.includes("'portal.register.desc':"));
assert.equal(registrationDescriptions.length, 2);
for (const source of [home, register, ...registrationDescriptions]) {
  assert.doesNotMatch(source, /支持 QQ 快捷登录|可使用 QQ 或邮箱|Use QQ or email|Registration supports QQ/);
}
assert.match(login, /<QqLoginButton/, 'login must expose the QQ login entry');
assert.match(register, /<QqLoginButton/, 'registration must expose the QQ login entry');
assert.match(
  loginLayout,
  /npcink-portal-activation-contract['"]:\s*['"]registration-verified-free-activation-v2/,
  'portal login metadata must expose a server-rendered activation contract for release smoke'
);
assert.match(proxy, /X-Robots-Tag[\s\S]*noindex/, 'admin responses must opt out of indexing');

assert.match(health, /status: 'healthy'/, 'machine health must retain a stable status field');
assert.match(
  health,
  /fetch\(buildBackendUrl\('\/health\/live'\)[\s\S]*AbortSignal\.timeout\(3_000\)/,
  'public health must verify the Cloud API entry with a bounded probe'
);
assert.match(health, /status: 'degraded'/, 'public health must fail visibly when the Cloud API entry is unavailable');
assert.match(health, /checked_at:/, 'machine health must expose its check time');
assert.match(
  health,
  /NPCINK_CLOUD_FRONTEND_REVISION[\s\S]*revision/,
  'machine health must expose the exact frontend source revision'
);
assert.match(
  health,
  /X-Npcink-Frontend-Revision/,
  'machine health must return the frontend source revision as an inspectable response header'
);
assert.match(
  health,
  /backend_revision:[\s\S]*X-Npcink-Backend-Revision/,
  'machine health must project the backend revision in its body and response headers'
);
assert.match(
  health,
  /deployment:[\s\S]*release[\s\S]*frontend_revision[\s\S]*backend_release[\s\S]*backend_revision[\s\S]*backend_source_dirty/,
  'machine health must expose distinct frontend and backend deployment identity'
);
assert.match(
  health,
  /const release = String\(process\.env\.NPCINK_CLOUD_DEPLOYMENT_RELEASE/,
  'machine health must source the frontend release from the frontend container environment'
);
assert.match(
  health,
  /backendRelease = backendDeployment\.release/,
  'machine health must project the backend release separately'
);
assert.match(
  health,
  /'X-Npcink-Backend-Release': backendRelease[\s\S]*'X-Npcink-Release': release/,
  'machine health must expose separate frontend and backend release headers'
);
assert.doesNotMatch(
  health,
  /release = backendDeployment\.release/,
  'machine health must not overwrite the frontend release with the backend release'
);
assert.match(home, /<PublicStatusSummary/, 'home must expose a public service-status summary');
assert.match(publicStatus, /fetch\('\/api\/health'/, 'home status must reuse the minimal public health endpoint');
assert.match(publicStatus, /AbortSignal\.timeout\(5_000\)/, 'home status must not remain checking forever');
assert.match(publicStatus, /href="\/status"/, 'home status must link to the full status page');
assert.match(publicStatus, /aria-busy=/, 'home status must expose its checking state without changing layout');
assert.match(
  statusPage,
  /setState\('checking'\);\s*setCheckedAt\(''\);/,
  'status rechecks must clear stale check timestamps before a new result exists'
);
assert.match(publicNavigation, /href: '\/status'/, 'public navigation must link to the full status page');
assert.match(publicHeaderNavigation, /href: '\/help'/, 'header navigation must retain the frequently used help link');
assert.doesNotMatch(publicHeaderNavigation, /href: '\/status'/, 'header navigation must leave secondary status in the footer');
assert.match(publicFooterNavigation, /href: '\/status'/, 'footer navigation must retain the operational status link');
assert.doesNotMatch(publicFooterNavigation, /href: '\/help'/, 'footer navigation must not duplicate the header help link');
assert.match(help, /<details key=\{item\.question\}/, 'help FAQs must use native disclosure semantics');
assert.match(help, /<summary[\s\S]*item\.question/, 'each FAQ question must be the full disclosure trigger');
assert.doesNotMatch(help, /<details[^>]* open/, 'help FAQs must be collapsed by default');
assert.match(publicShell, /PUBLIC_HEADER_NAV_ITEMS/, 'desktop and mobile navigation must use the shared header config');
assert.match(publicShell, /PUBLIC_FOOTER_NAV_ITEMS/, 'footer navigation must use the shared footer config');
assert.match(publicShell, /portalClient\.getSession\(\)/, 'public shell must discover an existing Portal session');
assert.match(publicShell, /portalAuthenticated \? ['"]\/portal['"] : ['"]\/portal\/login['"]/, 'public shell must route authenticated visitors to the Portal');
assert.match(publicShell, /进入服务中心/, 'public shell must label the authenticated Portal entry in Chinese');
assert.match(
  publicShell,
  /data-public-desktop-nav[\s\S]*lg:flex/,
  'tablet widths must keep the compact public navigation instead of squeezing desktop links'
);
assert.match(
  publicShell,
  /data-public-mobile-menu[\s\S]*lg:hidden/,
  'the compact public navigation trigger must remain available below the desktop breakpoint'
);
assert.doesNotMatch(publicShell, /const navItems =/, 'public navigation must not drift into a page-local menu');
assert.doesNotMatch(
  publicNavigation,
  /\/admin|\/api|fetch\(/,
  'public navigation config must remain fixed frontend detail, not a control-plane registry'
);
assert.doesNotMatch(
  health,
  /process\.uptime|npm_package_version|NODE_ENV/,
  'public machine health must not expose runtime internals'
);

console.log('public_onboarding_surface_contract: ok');
