import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { chmodSync, mkdtempSync, mkdirSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { editorFlow, loadBrowser, main, privateSessionPath, readSession, RequestBoundary,
  restPath, targetConfig, validateDraft } from '../../scripts/remote-editor-acceptance.mjs';

const target = targetConfig({ site_url: 'https://wordpress.example.test', post_id: 42,
  expected_slug: 'npcink-acceptance-fixture', target_marker: 'NPCINK_ACCEPTANCE_TARGET' });
const ability = target.site_url + '/wp-json/wp-abilities/v1/abilities/ai/content-resizing/run';
const save = target.site_url + '/wp-json/wp/v2/posts/42';
const input = { input: { post_id: 42, action: 'rephrase' } };

test('target cannot contain secrets, another path or an ordinary article slug', () => {
  for (const change of [{ site_url: 'http://wordpress.example.test' }, { site_url: target.site_url + '/wp-admin/' },
    { site_url: 'https://user:secret@wordpress.example.test' }, { post_id: 0 },
    { expected_slug: 'ordinary-article' }, { target_marker: 'private source text' }, { password: 'secret' }]) {
    assert.throws(() => targetConfig({ ...target, ...change }));
  }
});

test('preflight blocks model requests, saves, batch writes and external traffic', () => {
  const p = new RequestBoundary(target, 'preflight');
  for (const [url, method, body] of [[ability, 'POST', input], [ability, 'GET'], [save, 'POST', {}],
    [target.site_url + '/wp-json/batch/v1', 'POST', {}], ['https://provider.example.test/v1/chat', 'POST', {}],
    [target.site_url + '/wp-json/npcink/v1/runtime/execute', 'GET']]) assert.equal(p.allow(url, method, body), false);
  assert.equal(p.abilityRequests, 0); assert.equal(p.saveRequests, 0);
});

test('WordPress REST schema probe and GET/HEAD OPTIONS do not authorize writes', () => {
  const p = new RequestBoundary(target, 'preflight');
  const origin = { origin: target.site_url };
  const probe = target.site_url + '/wp-json/wp/v2/posts/?context=edit&_locale=user';
  assert.equal(p.allow(probe, 'OPTIONS', null, origin), true);
  const plain = target.site_url + '/?rest_route=%2Fwp%2Fv2%2Fposts%2F&context=edit';
  assert.equal(p.allow(plain, 'OPTIONS', null, origin), true);
  for (const method of ['GET', 'HEAD']) {
    assert.equal(p.allow(save, 'OPTIONS', null, { ...origin, 'access-control-request-method': method }), true);
  }
  assert.equal(p.violations, 0);
  assert.equal(p.allow(save, 'POST', { id: 42, content: 'reviewed' }), false);
  assert.equal(p.abilityRequests, 0);
  assert.equal(p.saveRequests, 0);
});

test('OPTIONS stays fail-closed outside read routes and never permits preflights for writes', () => {
  const p = new RequestBoundary(target, 'execute');
  p.phase = 'saving';
  const origin = { origin: target.site_url };
  const read = { ...origin, 'access-control-request-method': 'GET' };
  const probe = target.site_url + '/wp-json/wp/v2/posts/?context=edit';
  const denied = [
    [save, null, { ...origin, 'access-control-request-method': 'POST' }],
    [ability, null, read],
    [target.site_url + '/wp-json/wp-abilities/v1/abilities/example/generate', null, read],
    [target.site_url + '/wp-json/npcink/v1/editor/content-support', null, read],
    [target.site_url + '/wp-admin/admin-ajax.php', null, read],
    ['https://other.example.test/wp-json/wp/v2/posts/', null, read],
    [probe, null, { origin: 'https://other.example.test' }],
    [probe, null, { ...origin, 'X-HTTP-Method-Override': 'POST' }],
    [probe + '&_method=POST', null, origin],
    [probe, 'unexpected body', origin],
    [save, null, origin],
  ];
  for (const [url, body, headers] of denied) assert.equal(p.allow(url, 'OPTIONS', body, headers), false);
  assert.equal(p.violations, denied.length);
  assert.equal(p.abilityRequests, 0);
  assert.equal(p.saveRequests, 0);
});

test('execution admits one exact rephrase and blocks retries or other abilities', () => {
  const p = new RequestBoundary(target, 'execute');
  assert.equal(p.allow(ability, 'POST', input), false);
  p.phase = 'generating';
  assert.equal(p.allow(ability, 'POST', { input: { ...input.input, post_id: 43 } }), false);
  assert.equal(p.allow(ability, 'POST', { input: { ...input.input, action: 'expand' } }), false);
  assert.equal(p.allow(ability.replace('content-resizing', 'title-generation'), 'POST', input), false);
  assert.equal(p.allow(ability, 'POST', input), true);
  assert.equal(p.allow(ability, 'POST', input), false);
  assert.equal(p.abilityRequests, 1);
});

test('read-only navigation blocks administrative GET mutations and URL credentials', () => {
  const p = new RequestBoundary(target, 'preflight');
  for (const path of ['/wp-admin/post.php?post=42&action=trash',
    '/wp-admin/post.php?post=43&action=edit', '/wp-admin/edit.php?action2=trash',
    '/wp-admin/admin-post.php?action=plugin_operation', '/wp-admin/admin-ajax.php',
    '/wp-admin/post-new.php', '/wp-admin/admin.php?page=unrelated_plugin',
    '/wp-admin/post-new.php/extra', '/wp-admin/post.php?post=42&post=43&action=edit',
    '/wp-admin/post.php?post=42&action=edit&action=trash', '/wp-admin/post.php?post=43',
    '/wp-login.php?action=logout']) assert.equal(p.allow(target.site_url + path, 'GET'), false);
  assert.equal(p.allow('https://user:secret@wordpress.example.test/wp-admin/', 'GET'), false);
  assert.equal(p.allow(target.site_url + '/wp-admin/post.php?post=42&action=edit', 'GET'), true);
  assert.equal(p.allow(save + '?_method=DELETE', 'GET'), false);
  assert.equal(p.allow(save, 'GET', null, { 'X-HTTP-Method-Override': 'DELETE' }), false);
  assert.equal(p.allow(target.site_url + '/?rest_route=/wp/v2/posts/42&rest_route=/other', 'GET'), false);
});

test('optional WordPress avatar remains blocked without failing an otherwise safe preflight', () => {
  const p = new RequestBoundary(target, 'preflight');
  const avatar = 'https://secure.gravatar.com/avatar/' + 'a'.repeat(64) + '?s=26&d=mm&r=g';
  assert.equal(p.allow(avatar, 'GET', null, {}, 'image'), false);
  assert.equal(p.blocked, 1); assert.equal(p.violations, 0);
  for (const [url, method, type] of [[avatar, 'POST', 'image'], [avatar, 'GET', 'script'],
    [avatar + '&_method=POST', 'GET', 'image'], ['https://untrusted.example/avatar.png', 'GET', 'image']]) {
    const q = new RequestBoundary(target, 'preflight');
    assert.equal(q.allow(url, method, null, {}, type), false);
    assert.equal(q.violations, 1);
  }
});

test('save cannot publish, change title, save another post, autosave or save twice', () => {
  const p = new RequestBoundary(target, 'execute');
  p.phase = 'saving'; p.saveContent = 'reviewed'; p.saveTitle = 'unchanged';
  assert.equal(p.allow(save, 'POST', { content: 'reviewed' }, { 'x-http-method-override': 'DELETE' }), false);
  for (const [url, body] of [[save, { content: 'unreviewed' }], [save, { content: 'reviewed', status: 'publish' }],
    [save, { content: 'reviewed', title: 'changed' }], [save + '/autosaves', { content: 'reviewed' }],
    [save, { content: 'reviewed', author: 99 }], [save, { content: 'reviewed', meta: { hidden: true } }],
    [save, { content: 'reviewed', id: 43 }],
    [save.replace('/42', '/43'), { content: 'reviewed' }]]) assert.equal(p.allow(url, 'POST', body), false);
  assert.equal(p.allow(save, 'POST', { content: 'reviewed', status: 'draft', title: 'unchanged' }), true);
  assert.equal(p.allow(save, 'POST', { content: 'reviewed' }), false);
  assert.equal(p.saveRequests, 1);
});

test('save admits Gutenberg PUT override only for the exact reviewed draft update', () => {
  const p = new RequestBoundary(target, 'execute');
  p.phase = 'saving'; p.saveContent = 'reviewed'; p.saveTitle = 'unchanged';
  assert.equal(p.allow(save + '?_locale=user', 'POST',
    { id: 42, content: 'reviewed' }, { 'x-http-method-override': 'PUT' }), true);
  assert.equal(p.saveRequests, 1); assert.equal(p.violations, 0);
  assert.equal(p.allow(save, 'POST', { id: 42, content: 'reviewed' }, { 'x-http-method-override': 'PUT' }), false);

  const cases = [
    ['DELETE', { id: 42, content: 'reviewed' }, save + '?_locale=user'],
    ['PUT', { id: 42, content: 'reviewed', status: 'publish' }, save + '?_locale=user'],
    ['PUT', { id: 43, content: 'reviewed' }, save + '?_locale=user'],
    ['PUT', { id: 42, content: 'reviewed' }, save + '?_locale=user&_locale=admin'],
    ['PUT', { id: 42, content: 'reviewed' }, save + '?_method=DELETE'],
    ['PUT', { id: 42, content: 'reviewed' }, ability],
    ['PUT', { id: 42, content: 'unreviewed' }, save],
  ];
  for (const [override, body, url] of cases) {
    const q = new RequestBoundary(target, 'execute');
    q.phase = 'saving'; q.saveContent = 'reviewed'; q.saveTitle = 'unchanged';
    assert.equal(q.allow(url, 'POST', body, { 'x-http-method-override': override }), false);
    assert.equal(q.saveRequests, 0); assert.equal(q.violations, 1);
  }
  const q = new RequestBoundary(target, 'preflight');
  q.phase = 'saving'; q.saveContent = 'reviewed';
  assert.equal(q.allow(save, 'POST', { id: 42, content: 'reviewed' }, { 'x-http-method-override': 'PUT' }), false);
});

test('plain permalinks use the same ability boundary', () => {
  const url = target.site_url + '/?rest_route=' + encodeURIComponent('/wp-abilities/v1/abilities/ai/content-resizing/run');
  assert.equal(restPath(url), '/wp-abilities/v1/abilities/ai/content-resizing/run');
  const p = new RequestBoundary(target, 'preflight');
  assert.equal(p.allow(url, 'POST', input), false);
});

test('login only allows a same-origin login and cannot post drafts or register users', () => {
  const p = new RequestBoundary(target, 'login');
  assert.equal(p.allow(target.site_url + '/wp-login.php', 'POST'), true);
  assert.equal(p.allow(target.site_url + '/wp-login.php?action=register', 'POST'), false);
  assert.equal(p.allow(save, 'POST', {}), false);
});

test('draft admission rejects wrong identity, published or dirty content and missing markers', () => {
  const blocks = [0, 1, 2].map(() => ({ name: 'core/paragraph', attributes: { content: 'fixture' } }));
  const valid = { id: 42, status: 'draft', slug: target.expected_slug, dirty: false,
    targetId: 'block-1', editorBlocks: blocks, persistedBlocks: blocks };
  assert.doesNotThrow(() => validateDraft(valid, target));
  for (const change of [{ id: 43 }, { status: 'publish' }, { dirty: true }, { targetId: null },
    { slug: 'ordinary' }, { editorBlocks: blocks.slice(1) }, { persistedBlocks: [] }]) {
    assert.throws(() => validateDraft({ ...valid, ...change }, target));
  }
});

test('private session cannot be tracked or placed in a new unignored Git directory', () => {
  const dir = mkdtempSync(join(tmpdir(), 'npcink-session-test-'));
  try {
    execFileSync('git', ['init', '-q', dir]);
    assert.throws(() => privateSessionPath(join(dir, 'new', 'session.json'), true));
    writeFileSync(join(dir, '.gitignore'), '.private/\n');
    mkdirSync(join(dir, '.private'));
    const path = join(dir, '.private', 'session.json');
    assert.equal(privateSessionPath(path, true), path);
    writeFileSync(path, JSON.stringify({ cookies: [], origins: [] }), { mode: 0o600 });
    assert.deepEqual(readSession(path, target), { cookies: [], origins: [] });
    chmodSync(path, 0o644); assert.throws(() => readSession(path, target)); chmodSync(path, 0o600);
    const link = join(dir, '.private', 'link.json'); symlinkSync(path, link);
    assert.throws(() => readSession(link, target));
    writeFileSync(path, JSON.stringify({ cookies: [{ domain: 'cloud.example.test' }], origins: [] }));
    assert.throws(() => readSession(path, target));
    execFileSync('git', ['-C', dir, 'add', '-f', '.private/session.json']);
    assert.throws(() => privateSessionPath(path));
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test('default CLI mode from another directory only prints a plan without browser dependencies', () => {
  const dir = mkdtempSync(join(tmpdir(), 'npcink-default-plan-'));
  try {
    const path = join(dir, 'target.json'); writeFileSync(path, JSON.stringify(target));
    const output = execFileSync(process.execPath, [
      fileURLToPath(new URL('../../scripts/remote-editor-acceptance.mjs', import.meta.url)),
      '--target', path,
    ], { cwd: dir, encoding: 'utf8' });
    const plan = JSON.parse(output);
    assert.equal(plan.mode, 'plan'); assert.equal(plan.real_provider_workflow, 'not_run');
    assert.equal(plan.wordpress_write, 'not_run'); assert.equal(plan.production_accepted, false);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test('missing execution authorizations fail before browser loading or session reads', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'npcink-plan-test-'));
  try {
    const path = join(dir, 'target.json'); writeFileSync(path, JSON.stringify(target));
    await assert.rejects(main(['--target', path, '--execute', '--allow-origin', target.site_url]),
      /separate real-workflow/);
    await assert.rejects(main(['--target', path, '--execute', '--allow-real-workflow', '--allow-draft-write']),
      /allow-origin/);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

// Opt-in local DOM fixture; every admitted request is fulfilled in-process.
// No WordPress, Cloud, Provider, SSH, M4 or production connection is made.
if (process.env.NPCINK_EDITOR_TEST_PLAYWRIGHT_ROOT) {
  test('browser substitute proves the loop and stops on wrong drafts, missing controls, save failure or retry', async (t) => {
    const { chromium, env } = await loadBrowser(process.env.NPCINK_EDITOR_TEST_PLAYWRIGHT_ROOT);
    const browser = await chromium.launch({ env });
    try {
      for (const scenario of ['preflight', 'preflight-avatar', 'preflight-slow-resource',
        'preflight-document-timeout', 'preflight-parser-timeout',
        'execute', 'wrong-draft', 'no-ai-control', 'ability-http-failure', 'save-failure', 'repeat']) {
        await t.test(scenario, async () => {
          let abilities = 0, writes = 0;
          let releaseResource;
          const blocks = [
            { name: 'core/paragraph', attributes: { content: 'Sentinel before' }, innerBlocks: [] },
            { name: 'core/paragraph', attributes: { content: 'NPCINK_ACCEPTANCE_TARGET original paragraph.' }, innerBlocks: [] },
            { name: 'core/paragraph', attributes: { content: 'Sentinel after' }, innerBlocks: [] },
          ];
          let post = { id: 42, slug: scenario === 'wrong-draft' ? 'ordinary' : target.expected_slug,
            status: 'draft', title: { raw: 'Fixture' }, content: { raw: JSON.stringify(blocks) }, modified_gmt: 'fixture-before' };
          const context = await browser.newContext({ serviceWorkers: 'block' });
          const transport = async (route) => {
            const path = restPath(route.request().url());
            if (path === '/wp-admin/post.php') {
              if (scenario === 'preflight-document-timeout') await new Promise((done) => { releaseResource = done; });
              let html = readFileSync(new URL('../fixtures/business-editor.html', import.meta.url), 'utf8');
              if (scenario === 'no-ai-control') html = html.replace('class="ai-content-resizing-toolbar__icon"', 'class="fixture-absent"');
              if (scenario === 'preflight-avatar') html += '<img src="https://secure.gravatar.com/avatar/' + 'a'.repeat(64) + '">';
              if (scenario === 'preflight-slow-resource') html += '<img src="/slow-avatar.png">';
              if (scenario === 'preflight-parser-timeout') html = html.replace('<body>', '<script src="/held-parser.js"></script><body>');
              return route.fulfill({ contentType: 'text/html', body: html }).catch(() => {});
            }
            if (['/slow-avatar.png', '/held-parser.js'].includes(path)) {
              await new Promise((done) => { releaseResource = done; });
              return route.fulfill({ status: 204 }).catch(() => {});
            }
            if (path === '/wp-abilities/v1/abilities/ai/content-resizing/run') {
              abilities += 1;
              if (scenario === 'ability-http-failure') {
                return route.fulfill({ status: 503, json: { message: 'Private fixture response body' } });
              }
              return route.fulfill({ json: { output: 'One clear rewritten paragraph.', retry: scenario === 'repeat' } });
            }
            assert.equal(path, '/wp/v2/posts/42', 'Unexpected fixture request');
            if (route.request().method() === 'POST') {
              writes += 1; const body = route.request().postDataJSON();
              assert.equal(route.request().headers()['x-http-method-override'], 'PUT');
              if (scenario === 'save-failure') return route.fulfill({ status: 503, json: { code: 'fixture_failure' } });
              post = { ...post, content: { raw: body.content }, modified_gmt: 'fixture-after' };
            }
            return route.fulfill({ json: post });
          };
          try {
            if (scenario === 'wrong-draft') {
              await assert.rejects(editorFlow(context, target, 'execute', { transport }), /dedicated draft/);
            } else if (['preflight-document-timeout', 'preflight-parser-timeout'].includes(scenario)) {
              await assert.rejects(editorFlow(context, target, 'preflight', { transport, timeoutMs: 350 }), (error) => {
                assert.equal(error.acceptanceEvidence.stage, 'open_editor');
                assert.equal(error.acceptanceEvidence.failure_code,
                  scenario === 'preflight-document-timeout' ? 'navigation_timeout_before_response' : 'navigation_timeout_after_response');
                assert.equal(error.acceptanceEvidence.document_status, scenario === 'preflight-document-timeout' ? undefined : 200);
                assert(!JSON.stringify(error.acceptanceEvidence).includes('Call log'));
                return true;
              });
            } else if (scenario === 'no-ai-control') {
              await assert.rejects(editorFlow(context, target, 'preflight', { transport, timeoutMs: 1200 }), (error) => {
                assert.equal(error.acceptanceEvidence.stage, 'open_ai_menu');
                assert.equal(error.acceptanceEvidence.failure_code, 'required_editor_control_unavailable');
                return /unavailable/.test(error.message);
              });
            } else if (scenario === 'ability-http-failure') {
              await assert.rejects(editorFlow(context, target, 'execute', { transport, timeoutMs: 2000 }), (error) => {
                const receipt = error.acceptanceEvidence;
                assert.equal(receipt.stage, 'review');
                assert.equal(receipt.failure_code, 'ability_http_error');
                assert.equal(receipt.ability_http_status, 503);
                assert.equal(receipt.ability_requests, 1);
                assert.equal(receipt.draft_save_requests, 0);
                assert.equal(receipt.boundary_violations, 0);
                assert(!JSON.stringify(receipt).includes('Private fixture response body'));
                return true;
              });
            } else if (['save-failure', 'repeat'].includes(scenario)) {
              await assert.rejects(editorFlow(context, target, 'execute', { transport, timeoutMs: 1200 }));
            } else {
              const result = await editorFlow(context, target,
                scenario.startsWith('preflight') ? 'preflight' : scenario,
                { transport, ...(scenario === 'preflight-slow-resource' ? { timeoutMs: 1500 } : {}) });
              assert.equal(result.complete, true); assert.equal(result.production_accepted, false);
              assert.equal(result.evidence_kind, 'browser_dom_stub');
              assert.equal(result.real_provider_workflow, 'not_run');
              assert.equal(result.ability_requests, abilities); assert.equal(result.draft_save_requests, writes);
              assert.equal(result.ability_http_status, scenario === 'execute' ? 200 : undefined);
              if (scenario === 'preflight-avatar') {
                assert.equal(result.optional_assets_blocked, 1); assert.equal(result.boundary_violations, 0);
              }
              if (scenario === 'preflight-slow-resource') {
                assert.equal(typeof releaseResource, 'function', 'The resource really is still in flight');
                assert.equal(result.document_status, 200);
                assert(result.timings_ms.paragraph_ready >= result.timings_ms.editor_store_ready);
              }
            }
            assert.equal(abilities, ['execute', 'ability-http-failure', 'save-failure', 'repeat'].includes(scenario) ? 1 : 0);
            assert.equal(writes, ['execute', 'save-failure'].includes(scenario) ? 1 : 0);
            assert.equal(post.status, 'draft');
            assert.equal(JSON.parse(post.content.raw)[0].attributes.content, 'Sentinel before');
            assert.equal(JSON.parse(post.content.raw)[2].attributes.content, 'Sentinel after');
          } finally { releaseResource?.(); await context.close(); }
        });
      }
    } finally { await browser.close(); }
  });
}
