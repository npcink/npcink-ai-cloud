// Only run via test_offline_browser_replay. No persistent profile, HAR, screenshots or live origin.
const { chromium } = require('../../frontend/node_modules/@playwright/test');
const { createHash } = require('node:crypto');
const assert = require('node:assert/strict');
const port = Number(process.argv[2]);
assert(Number.isInteger(port) && port > 1024 && port <= 65535 && ![18010, 18011].includes(port));
const origin = `http://127.0.0.1:${port}`;
const deniedReads = new Set([
  '/open/plan-catalog', '/api/portal/session', '/admin/session',
  '/api/portal/auth/login-options', '/api/portal/totp/challenge/status',
]);
const assets = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));

(async () => {
  const browser = await chromium.launch({ headless: true, args: [
    '--no-proxy-server', '--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
  ] });
  try {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, serviceWorkers: 'block' });
    const loaded = new Set();
    const failures = [];
    const denied = {};
    await ctx.routeWebSocket('**/*', ws => { failures.push('websocket'); return ws.close(); });
    await ctx.route('**/*', route => {
      const req = route.request();
      if (new URL(req.url()).origin !== origin || req.method() !== 'GET') {
        failures.push('off-origin or non-GET');
        return route.abort();
      }
      return route.continue();
    });
    for (const [path, selector] of [['/', '[data-home-hero]'], ['/admin', 'input#admin_key'], ['/portal', 'input#email']]) {
      const page = await ctx.newPage();
      const checks = [];
      page.on('pageerror', () => failures.push('pageerror'));
      page.on('requestfailed', req => failures.push(`failed ${req.resourceType()}`));
      page.on('response', res => {
        const url = new URL(res.url());
        const kind = res.request().resourceType();
        const status = res.status();
        if (status === 404 && kind === 'fetch' && !url.search && deniedReads.has(url.pathname)) {
          denied.reads = (denied.reads || 0) + 1;
          return;
        }
        if (status === 404 && url.searchParams.has('_rsc') && kind === 'fetch') {
          denied.rsc = (denied.rsc || 0) + 1;
          return;
        }
        if (status !== 200 && !(status === 307 && kind === 'document')) {
          failures.push(`${kind} ${status}`);
          return;
        }
        if (res.headers()['x-npcink-preview'] !== '119-p31') failures.push('missing marker');
        if (['script', 'stylesheet'].includes(kind)) {
          checks.push(res.body().then(body => {
            if (createHash('sha256').update(body).digest('hex') !== assets[url.pathname]) failures.push('asset digest');
            else loaded.add(url.pathname);
          }).catch(() => failures.push('asset body')));
        }
      });
      const res = await page.goto(origin + path, { waitUntil: 'networkidle', timeout: 15000 });
      assert.equal(res.status(), 200);
      assert.equal(page.url(), origin + (path === '/' ? '/' : `${path}/login?redirect=%2F${path.slice(1)}`));
      const element = page.locator(selector);
      await element.waitFor({state: 'visible', timeout: 5000});
      assert(await element.isEnabled());
      await Promise.all(checks);
      assert(await page.locator('link[rel="stylesheet"]').count() > 0);
      await page.close();
    }
    assert.equal((await ctx.cookies()).length, 0);
    console.log('P3.1c pages=3 unique JS/CSS loaded=', loaded.size, 'denied=', denied, 'errors=', failures.slice(0, 10));
    assert.equal(failures.length, 0);
    assert(loaded.size >= 28);
    for (const [path, digest] of Object.entries(assets)) {
      if (loaded.has(path)) continue; // e.g. legacy-only polyfills
      assert(path.includes('/polyfills-'));
      const res = await ctx.request.get(origin + path, { maxRedirects: 0, timeout: 5000 });
      assert.equal(res.status(), 200);
      assert.equal(res.headers()['x-npcink-preview'], '119-p31');
      assert.equal(createHash('sha256').update(await res.body()).digest('hex'), digest);
    }
    await ctx.close();
  } finally {
    await browser.close();
  }
})().catch(error => { console.error('Offline browser failed:', error.name); process.exitCode = 1; });
