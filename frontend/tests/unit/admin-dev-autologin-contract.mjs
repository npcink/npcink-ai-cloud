import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import assert from 'node:assert/strict';

const adminRoutePath = resolve(process.cwd(), 'src/app/admin/dev-entry/route.ts');
const portalRoutePath = resolve(process.cwd(), 'src/app/portal/dev-entry/route.ts');
const miniDevDockPath = resolve(process.cwd(), 'src/components/dev/MiniDevDock.tsx');
const rootLayoutPath = resolve(process.cwd(), 'src/app/layout.tsx');

const adminRouteSource = readFileSync(adminRoutePath, 'utf8');
const portalRouteSource = readFileSync(portalRoutePath, 'utf8');
const rootLayoutSource = readFileSync(rootLayoutPath, 'utf8');

assert.match(
  adminRouteSource,
  /buildBackendUrl\('\/admin\/auth\/login'\)/,
  'admin dev-entry must log in through /admin/auth/login'
);
assert.match(
  adminRouteSource,
  /admin_key:\s*getDevAdminKey\(\)/,
  'admin dev-entry must send the development-only admin key'
);
assert.doesNotMatch(adminRouteSource, /admin\/auth\/bootstrap|admin_ref|getAdminBootstrap/i);
assert.match(
  adminRouteSource,
  /redirect:\s*resolveRedirectPath\(request\)/,
  'admin dev-entry must redirect into the requested admin path after bootstrap'
);
assert.match(
  adminRouteSource,
  /buildDeniedRedirect\(request,\s*'auth\.dev_entry_disabled'\)/,
  'admin dev-entry must deny when mini-dev entry is disabled'
);
assert.match(
  adminRouteSource,
  /if \(!isMiniDevEntryEnabledForHost\(request\.headers\.get\('host'\)\)\)/,
  'admin dev-entry must gate auto-login on the request Host, not the public base URL'
);
assert.match(
  adminRouteSource,
  /requestedRedirect !== '\/admin'[\s\S]*!requestedRedirect\.startsWith\('\/admin\/'\)[\s\S]*!requestedRedirect\.startsWith\('\/admin\?'\)/m,
  'admin dev-entry must only honor redirects that stay inside /admin'
);
assert.match(
  adminRouteSource,
  /buildDeniedRedirect\(request,\s*'auth\.dev_entry_unreachable'\)/,
  'admin dev-entry must surface backend-unreachable failures'
);
assert.match(
  adminRouteSource,
  /appendForwardHeaders\(response,\s*nextResponse\)/,
  'admin dev-entry must forward backend auth headers to the browser'
);
assert.match(
  adminRouteSource,
  /Origin:\s*resolvedOrigin/,
  'admin dev-entry must forward the resolved external origin'
);
assert.match(
  adminRouteSource,
  /Referer:\s*`\$\{resolvedOrigin\}\/`/,
  'admin dev-entry must forward a referer rooted at the resolved external origin'
);
assert.match(
  adminRouteSource,
  /response\.headers\.set\('Cache-Control',\s*'no-store'\)/,
  'admin dev-entry deny path must disable caching'
);
assert.match(
  adminRouteSource,
  /nextResponse\.headers\.set\('Cache-Control',\s*'no-store'\)/,
  'admin dev-entry success path must disable caching'
);

assert.match(
  portalRouteSource,
  /buildBackendUrl\('\/portal\/v1\/auth\/code\/request'\)/,
  'portal dev-entry must request a login code from /portal/v1/auth/code/request'
);
assert.match(
  portalRouteSource,
  /buildBackendUrl\('\/portal\/v1\/auth\/code\/verify'\)/,
  'portal dev-entry must verify the login code through /portal/v1/auth/code/verify'
);
assert.match(
  portalRouteSource,
  /body:\s*JSON\.stringify\(\{\s*email\s*\}\)/,
  'portal dev-entry code request must send the dev portal email'
);
assert.match(
  portalRouteSource,
  /body:\s*JSON\.stringify\(\{\s*email,\s*code\s*\}\)/,
  'portal dev-entry verify request must send the email and returned code'
);
assert.match(
  portalRouteSource,
  /'X-Npcink-Debug-Portal-Link':\s*'1'/,
  'portal dev-entry must opt into the debug portal-link flow'
);
assert.match(
  portalRouteSource,
  /if \(!codeResponse\.ok \|\| !code\)/,
  'portal dev-entry must fail closed when the login code response is unusable'
);
assert.match(
  portalRouteSource,
  /if \(!verifyResponse\.ok\)/,
  'portal dev-entry must fail closed when code verification fails'
);
assert.match(
  portalRouteSource,
  /if \(!requestedRedirect\.startsWith\('\/portal'\)\) \{\s*return '\/portal';\s*\}/m,
  'portal dev-entry must only honor redirects that stay inside /portal'
);
assert.match(
  portalRouteSource,
  /if \(!isMiniDevEntryEnabledForHost\(request\.headers\.get\('host'\)\)\)/,
  'portal dev-entry must gate auto-login on the request Host, not the public base URL'
);
assert.match(
  portalRouteSource,
  /appendForwardHeaders\(verifyResponse,\s*nextResponse\)/,
  'portal dev-entry must forward backend auth headers to the browser'
);
assert.match(
  portalRouteSource,
  /nextResponse\.headers\.set\('Cache-Control',\s*'no-store'\)/,
  'portal dev-entry success path must disable caching'
);

assert.equal(
  existsSync(miniDevDockPath),
  false,
  'Local admin/portal debugging must use the real login pages, not a floating MiniDevDock shortcut'
);
assert.doesNotMatch(
  rootLayoutSource,
  /MiniDevDock/,
  'Root layout must not mount a floating local-dev login dock'
);

// A development-server origin is not permission to auto-login.
process.env.NPCINK_CLOUD_FRONTEND_DEV_HOST_ALLOWLIST = '127.0.0.1,localhost,preview.example.test';
delete process.env.NEXT_PUBLIC_MINI_DEV_HOST_ALLOWLIST;
const defaultConfig = (await import('../../next.config.mjs?mini-dev-default')).default;
assert.ok(defaultConfig.allowedDevOrigins.includes('preview.example.test'));
assert.equal(defaultConfig.env.NEXT_PUBLIC_MINI_DEV_HOST_ALLOWLIST, '127.0.0.1,localhost,0.0.0.0');

process.env.NEXT_PUBLIC_MINI_DEV_HOST_ALLOWLIST = '127.0.0.1,localhost';
const loopbackConfig = (await import('../../next.config.mjs?mini-dev-loopback')).default;
assert.ok(loopbackConfig.allowedDevOrigins.includes('preview.example.test'));
assert.equal(loopbackConfig.env.NEXT_PUBLIC_MINI_DEV_HOST_ALLOWLIST, '127.0.0.1,localhost');

process.env.NEXT_PUBLIC_MINI_DEV_HOST_ALLOWLIST = '127.0.0.1,localhost,preview.example.test';
const optedInConfig = (await import('../../next.config.mjs?mini-dev-opt-in')).default;
assert.equal(optedInConfig.env.NEXT_PUBLIC_MINI_DEV_HOST_ALLOWLIST, '127.0.0.1,localhost,preview.example.test');
