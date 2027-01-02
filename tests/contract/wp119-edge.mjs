// No network or live grants. Exercise the actual routing module with a private directory.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'edge-'));
const source = fs.readFileSync(new URL('../../deploy/wp119/articles.js', import.meta.url), 'utf8');
// Keep the optional preview listener narrower than the existing rehearsal gateway.
const connect = fs.readFileSync(new URL('../../deploy/wp119/preview-connect.conf', import.meta.url), 'utf8');
assert.deepEqual(connect.match(/listen [^;]+;/g), ['listen unix:/entry/connect.sock;']);
assert.match(connect, /proxy_pass_request_headers off;/);
assert.match(connect, /proxy_next_upstream off;/);
assert.match(connect, /proxy_hide_header Set-Cookie;/);
assert.match(connect, /location \/ \{ return 403; \}/);
assert.equal(connect.match(/\blocation\s/g).length, 4);
assert.equal(connect.match(/\bproxy_pass\s/g).length, 3);
for (const [method, route] of [
  ['GET', '/health/live'], ['POST', '/portal/v1/addon-connections/exchange'], ['GET', '/v1/entitlements/current'],
]) {
  const block = connect.split(`location = ${route} {`)[1]?.split('\n    }')[0];
  assert.ok(block?.includes(`if ($request_method != ${method}) { return 403; }`));
  assert.ok(block.includes(`proxy_pass http://unix:/cloud/preview.sock:${route};`));
}
const daily = path.join(dir, 'daily.key');
const code = source
  .replace('/run/wp119-daily.key', daily)
  .replace('/run/wp119-workspace/', dir + '/workspace-')
  .replace('/run/wp119-review/', dir + '/review-')
  .replaceAll('/run/wp119-selector/', dir + '/')
  .replace("from 'fs'", "from 'node:fs'")
  .replace("from 'crypto'", "from 'node:crypto'");
const edge = (await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'))).default;
const uuid = 'aaaaaaa1-0000-4000-8000-bbbbbbbbbbbb',
  sha = 'a'.repeat(64);
const site = {
  'X-Npcink-Site-Id': 'site_127-0-0-1_p18020',
  'X-Npcink-Key-Id': 'fixture',
  'X-Npcink-Timestamp': '1',
  'X-Npcink-Signature': 'fixture'
};
const headers = {
  ...site,
  'Content-Type': 'application/json',
  'X-Npcink-Nonce': 'nonce',
  'Idempotency-Key': 'article_' + uuid
};
const posture = { write_posture: 'suggestion_only', direct_wordpress_write: false };
const base = {
  ability_name: 'npcink-cloud/site-knowledge-search',
  contract_version: 'site_knowledge_search.v1',
  execution_pattern: 'inline',
  data_classification: 'public_site_content',
  storage_mode: 'result_only',
  retention_ttl: 86400,
  timeout_seconds: 20,
  retry_max: 0,
  policy: { allow_fallback: false }
};
const search = {
  ...base,
  input: {
    ...posture,
    contract_version: base.contract_version,
    search_surface: 'wordpress_native_articles_v1',
    query: 'test',
    intent: 'site_search',
    result_granularity: 'document',
    max_results: 5,
    filters: { post_types: ['post'], source_types: ['post'], status: ['publish'] }
  }
};
const sync = {
  ...base,
  ability_name: 'npcink-cloud/site-knowledge-sync',
  contract_version: 'site_knowledge_sync.v1',
  execution_pattern: 'whole_run_offload',
  timeout_seconds: 60
};
const change = {
  ...sync,
  input: {
    ...posture,
    contract_version: 'native_article_change.v1',
    index_surface: search.input.search_surface,
    source_revision: 1,
    sync_mode: 'refresh',
    post_ids: [2],
    documents: [],
    withdrawn_post_ids: [2]
  }
};
const media = {
  ...base,
  data_classification: 'internal',
  input: { ...posture, media_surface: 'wordpress_native_media_v1', action: 'search', query: 'test' }
};
const cleanup = {
  ...sync,
  policy: { allow_fallback: true },
  input: {
    ...posture,
    contract_version: sync.contract_version,
    source_items: [{ source_id: 1, source_type: 'media' }],
    sync_mode: 'delete'
  }
};
const status = {
  ...base,
  ability_name: 'npcink-cloud/site-knowledge-status',
  contract_version: 'site_knowledge_status.v1',
  input: {
    ...posture,
    contract_version: 'site_knowledge_status.v1',
    source_items: cleanup.input.source_items
  }
};
delete status.policy;
delete status.retention_ttl;
const coverage = {
  ...status, retention_ttl: 86400, policy: { allow_fallback: true },
  input: { ...posture, contract_version: status.contract_version, include_coverage: true, post_ids: [1,2,4] }
};
const coverageKey = 'site_knowledge_site_knowledge_status_v1_' + uuid;
const page = { ...status, input: { ...posture, contract_version: status.contract_version,
    media_source_page: { after_source_id: 0, limit: 100 } } };
const selector = {
  ...base,
  ability_name: 'npcink-toolbox/ai-content-support',
  contract_version: 'hosted_ai_content_support.v1',
  profile_id: 'cloud.text-runtime',
  execution_kind: 'text',
  storage_mode: 'no_store',
  retention_ttl: 0,
  data_classification: 'pii',
  timeout_seconds: 15,
  input: {
    params: { temperature: 0, max_tokens: 600 },
    messages: [
      { role: 'system', content: 'fixture' },
      {
        role: 'user',
        content: JSON.stringify({ question: '检查', observation: { reference: 'article_' + uuid } })
      }
    ]
  }
};
const review = {
  ...base,
  ability_name: 'npcink-toolbox/review-article',
  contract_version: 'article_review_cloud_request.v2',
  channel: 'toolbox_article_review',
  execution_kind: 'text',
  profile_id: 'cloud.text-runtime',
  data_classification: 'pii',
  storage_mode: 'no_store',
  retention_ttl: 0,
  timeout_seconds: 30,
  input: { instruction: '审阅', snapshot_sha256: sha, language: 'zh-CN', checks: ['logic'], offset_unit: 'utf16_code_units', blocks: [] }
};
const workspace = {
  site_id: site['X-Npcink-Site-Id'], ability_name: 'npcink-cloud/connector-runtime', ability_family: 'text',
  contract_version: 'cloud_connector_runtime.v1', channel: 'editor', execution_kind: 'text', execution_pattern: 'inline',
  data_classification: 'internal', storage_mode: 'no_store', retention_ttl: 0, timeout_seconds: 60, retry_max: 0,
  profile_id: 'cloud.text-model-source', input: {
    site_url: 'http://127.0.0.1:18020', platform_kind: 'wordpress', connector_id: 'npcink-cloud-addon',
    connector_version: 'fixture', suggestion_only: true, operation_contract: {
      contract_version: 'wordpress_operation.v1', task: 'workspace_readonly',
      request: { messages: [], tools: [], system_instruction: '公开文章', max_tokens: 2048 }
    }
  }
};
let checks = 0;
function check(p, expected, key = headers['Idempotency-Key'], extra = {}, overrides = {}) {
  const requestText = JSON.stringify(p);
  const r = {
    method: 'POST',
    variables: { request_uri: '/v1/runtime/execute' },
    headersIn: { ...headers, 'Idempotency-Key': key, ...extra },
    requestText,
    requestBuffer: Buffer.from(requestText),
    headersOut: {},
    return(v, body) {
      assert.equal(this.headersOut['Content-Type'], 'application/json');
      assert.deepEqual(JSON.parse(body), {error_code:'development.access_denied', message:'当前开发环境未允许此请求。'});
      return v;
    },
    internalRedirect: (v) => v,
    ...overrides
  };
  assert.equal(edge.gate(r), expected ? '@native_article_checked' : 403);
  assert.equal(r.requestText, requestText);
  checks++;
}
try {
  const fragment = fs.readFileSync(new URL('../../deploy/wp119/managed-agent.conf', import.meta.url), 'utf8');
  assert.match(fragment, /location = \/v1\/runtime\/managed-agent \{/);
  assert.match(fragment, /client_max_body_size 96k;/);
  assert.match(fragment, /js_content articles.gate;/);
  assert.doesNotMatch(fragment, /proxy_pass|listen |server \{/);
  const uri = '/v1/runtime/managed-agent';
  const request = { variables: { request_uri: uri } };
  const signed = { 'X-Npcink-Signature': sha, traceparent: '00-' + 'b'.repeat(32) + '-' + 'c'.repeat(16) + '-01' };
  const task = { action: 'poll', actor: sha, task_id: 'a'.repeat(32) };
  const id = 'ma_poll_' + sha;
  check(task, true, id, signed, request);
  check(task, false, id, signed);
  for (const name of [...Object.keys(headers), 'traceparent'])
    check(task, false, id, { ...signed, [name]: '' }, request);
  for (const extra of [{ 'X-Npcink-Site-Id': 'other' }, { 'Content-Encoding': 'gzip' },
    { 'Content-Type': 'text/plain' }, { 'X-Npcink-Signature': 'malformed' },
    { 'Idempotency-Key': 'article_' + uuid }]) check(task, false, id, { ...signed, ...extra }, request);
  for (const change of [{ method: 'GET' }, { variables: { request_uri: uri + '?x' } },
    { variables: { request_uri: uri + '/' } }, { requestBuffer: Buffer.alloc(0) },
    { requestBuffer: Buffer.alloc(96 * 1024 + 1) }]) check(task, false, id, signed, { ...request, ...change });
  const document = {
    post_id: 2, post_type: 'post', post_status: 'publish', title: 'test', content_excerpt: 'test',
    url: 'https://example.test/2', modified_gmt: '2026-12-23 00:00:00',
    taxonomies: { category: [], post_tag: [] },
    delivery_evidence: {
      contract_version: 'site_knowledge_delivery_evidence.v1', projection_version: 'wordpress_public_text_bytes.v3',
      length_basis: 'sanitized_public_text_before_byte_limit', source_bytes: 4, delivered_bytes: 4,
      source_chars: 4, delivered_chars: 4, max_bytes: 48000, truncated: false
    }
  };
  const update = (fields) => ({
    ...change, input: { ...change.input, withdrawn_post_ids: [], documents: [{ ...document, ...fields }] }
  });
  for (const source of ['admin_start', 'admin_continue', 'admin_rebuild', null]) {
    const request = update({});
    request.input.operation_source = source;
    check(request, source === 'admin_start' || source === 'admin_continue');
    check({ ...change, input: { ...change.input, operation_source: source } }, false);
  }
  for (const fields of [
    { post_status: 'draft' }, { post_type: 'attachment' }, { delivery_evidence: null },
    { taxonomies: { private: [] } }, { comment_id: 4 }, { extra: 'x' }
  ]) check(update(fields), false);
  for (const [p, k] of [
    [coverage, coverageKey],
    [page, coverageKey],
    [search],
    [change],
    [update({})],
    [update({ post_type: 'page' })],
    [cleanup, 'site_knowledge_source_' + sha],
    [status, 'site_knowledge_site_knowledge_status_v1_' + uuid],
    [media, 'pixels_search_12345678'],
    ...['index', 'withdraw'].map((action) => [
      {
        ...media,
        ability_name: sync.ability_name,
        contract_version: sync.contract_version,
        input: {
          ...posture,
          media_surface: media.input.media_surface,
          action,
          ...(action === 'index'
            ? { attachment_id: 1, sha256: sha, source_artifact_id: 'art_' + sha.slice(0, 32) }
            : { generation: 'one', items: { 1: sha } })
        }
      },
      'pixels_' + action + '_12345678'
    ])
  ]) {
    check(p, true, k);
    check({ ...p, timeout_seconds: 10 }, true, k);
    for (const timeout_seconds of [0, -1, 1.5, '10', p.timeout_seconds + 1])
      check({ ...p, timeout_seconds }, false, k);
    check({ ...p, input: { ...p.input, direct_wordpress_write: true } }, false, k);
    check({ ...p, retry_max: 1 }, false, k);
    check({ ...p, extra: 'x' }, false, k);
  }
  const pixelStatus = { ...status, input: { ...posture, contract_version: status.contract_version, media_attachment_ids: [7] } };
  const pixelIndex = { ...media, ability_name: sync.ability_name, contract_version: sync.contract_version,
    input: { ...posture, media_surface: media.input.media_surface, action: 'index',
      attachment_id: 7, sha256: sha, source_artifact_id: 'art_' + sha.slice(0, 32), generation: 'b'.repeat(32) } };
  const pixelKey = 'pixels_index_' + uuid;
  for (const [payload, key] of [[pixelStatus, coverageKey], [pixelIndex, pixelKey]]) {
    check(payload, true, key);
    check(payload, false, key, {'X-Npcink-Site-Id': 'other'});
    check({...payload, retry_max:1}, false, key);
    for (const extra of [{source_items:status.input.source_items}, {direct_wordpress_write:true}, {operation_source:'manual'}])
      check({...payload, input:{...payload.input,...extra}}, false, key);
  }
  for (const media_attachment_ids of [[], [0], [1,2], ['7'], [false], [1.5], [2147483648], 7])
    check({...pixelStatus, input:{...pixelStatus.input, media_attachment_ids}}, false, coverageKey);
  for (const generation of [null, '', 'A'.repeat(32), 'a'.repeat(31), 'b'.repeat(33), ['b'.repeat(32)]])
    check({...pixelIndex, input:{...pixelIndex.input, generation}}, false, pixelKey);
  const probe = media_source_page => ({...page, input:{...page.input, media_source_page}});
  check(probe({after_source_id:123,limit:100}),true,coverageKey);
  for (const after_source_id of [-1,'0',false,1.5,Number.MAX_SAFE_INTEGER+1,null])
    check(probe({after_source_id,limit:100}),false,coverageKey);
  for (const extra of [{limit:101},{limit:'100'},{site_id:'other'}])
    check(probe({...page.input.media_source_page,...extra}),false,coverageKey);
  for (const extra of [{source_items:status.input.source_items},{include_coverage:true},{sync_mode:'delete'}])
    check({...page,input:{...page.input,...extra}},false,coverageKey);
  check(page,false,'article_'+uuid);
  check(page,false,coverageKey,{'X-Npcink-Site-Id':'other'});
  check({...page,ability_name:sync.ability_name},false,coverageKey);
  const ids = Array.from({ length: 1000 }, (_, n) => n + 1);
  // Serialized Toolbox → Addon read, including the explicit defaults.
  const evidence = { ...coverage, input: { ...coverage.input, include_coverage: false, post_ids: [],
    media_attachment_ids: ids.slice(0, 9) } };
  for (const n of [1, 9, 20])
    check({ ...evidence, input: { ...evidence.input, media_attachment_ids: ids.slice(0, n) } }, true, coverageKey);
  for (const media_attachment_ids of [undefined, [], [0], [1,1], [1.5], ['1'], [false], [2147483648], 7, ids.slice(0, 21)])
    check({ ...evidence, input: { ...evidence.input, media_attachment_ids } }, false, coverageKey);
  for (const extra of [{post_ids:[1]}, {post_ids:undefined}, {include_coverage:true}, {include_coverage:0},
    {direct_wordpress_write:true}, {source_items:status.input.source_items}, {sync_mode:'delete'}, {site_id:'other'}])
    check({ ...evidence, input: { ...evidence.input, ...extra } }, false, coverageKey);
  for (const extra of [{policy:{allow_fallback:false}}, {retention_ttl:0}, {retry_max:1}, {ability_name:sync.ability_name}])
    check({ ...evidence, ...extra }, false, coverageKey);
  check(evidence, false, coverageKey, { 'X-Npcink-Site-Id':'other' });
  for (const name in headers) check(evidence, false, coverageKey, { [name]: '' });
  for (const post_ids of [[], ids]) check({ ...coverage, input: { ...coverage.input, post_ids } }, true, coverageKey);
  for (const post_ids of [undefined, null, {}, [0], [1,1], [1.1], ['1'], [-1], [Number.MAX_SAFE_INTEGER+1], [...ids,1001]])
    check({ ...coverage, input: { ...coverage.input, post_ids } }, false, coverageKey);
  for (const extra of [{source_items: status.input.source_items}, {include_coverage:false}, {media_attachment_ids:[2]},
    {site_id:'other'}, {query:'x'}, {contract_version:'other'}, {sync_mode:'delete'}])
    check({ ...coverage, input: { ...coverage.input, ...extra } }, false, coverageKey);
  for (const extra of [{execution_pattern:'whole_run_offload'}, {policy:{allow_fallback:true, extra:true}},
    {retention_ttl:0}, {ability_name: sync.ability_name}, {data_classification:'internal'}])
    check({ ...coverage, ...extra }, false, coverageKey);
  check(coverage, false, 'article_' + uuid);
  check(coverage, false, coverageKey, { 'X-Npcink-Site-Id': 'other' });
  for (const name in headers) check(coverage, false, coverageKey, { [name]: '' });
  for (const name in headers) check(search, false, undefined, { [name]: '' });
  check(search, false, undefined, { 'Content-Encoding': 'gzip' });
  check(search, false, undefined, {}, { method: 'GET' });
  check(search, false, undefined, {}, { variables: { request_uri: '/v1/runtime/execute?x' } });
  check(
    { ...search, input: { ...search.input, filters: { ...search.input.filters, status: ['draft'] } } },
    false
  );
  for (const key of ['article_' + uuid, 'site_knowledge_source_' + sha, 'wp_ai_connector_' + uuid]) {
    const r = {
      method: 'GET',
      variables: { request_uri: '/v1/runs/by-idempotency/' + key },
      headersIn: site,
      headersOut: {},
      return: (v) => v,
      internalRedirect: (v) => v
    };
    assert.equal(edge.receipt(r), '@native_article_checked');
    assert.equal(edge.receipt({ ...r, headersIn: headers }), 403);
    assert.equal(edge.receipt({ ...r, method: 'POST' }), 403);
    assert.equal(edge.receipt({ ...r, headersIn: {...site, 'X-Npcink-Site-Id': 'wrong'} }), 403);
    assert.equal(edge.receipt({ ...r, headersIn: {...site, 'X-Npcink-Signature': ''} }), 403);
    r.variables.request_uri += '?x';
    assert.equal(edge.receipt(r), 403);
    checks += 6;
  }
  const key = 'smart_ask_read_followup_' + uuid;
  const file = path.join(
    dir,
    crypto
      .createHash('sha256')
      .update(JSON.stringify(selector).replace('article_' + uuid, 'article_UUID'))
      .digest('hex')
  );
  check(selector, false, key);
  fs.writeFileSync(file, '');
  fs.utimesSync(file, 1, 1);
  check(selector, false, key);
  fs.utimesSync(file, new Date(), new Date());
  for (const patch of [
    { profile_id: 'other' },
    { storage_mode: 'result_only' },
    { retry_max: 1 },
    { policy: { allow_fallback: true } },
    { timeout_seconds: 16 }
  ])
    check({ ...selector, ...patch }, false, key);
  const changed = structuredClone(selector);
  changed.input.messages[1].content = changed.input.messages[1].content.replace('检查', '不同');
  check(changed, false, key);
  check(selector, false, key, {}, { requestBuffer: Buffer.alloc(3201) });
  check(selector, true, key);
  check(selector, false, key);
  const ask = structuredClone(selector);
  ask.input.messages[1].content = JSON.stringify({ question: '公开文章' });
  const direct = structuredClone(ask);
  direct.input.messages[1].content = JSON.stringify({ question: '公开文章', source_hint: '' });
  const directKey = 'smart_ask_direct_' + uuid;
  const directHeaders = { 'X-Npcink-Signature': sha, traceparent: '00-' + 'b'.repeat(32) + '-' + 'c'.repeat(16) + '-01' };
  check(direct, true, directKey, directHeaders);
  check(direct, false, 'smart_ask_' + uuid, directHeaders);
  check(direct, false, directKey, directHeaders, { requestBuffer: Buffer.alloc(8193) });
  for (const patch of [{ traceparent: '' }, { 'X-Npcink-Signature': 'bad' }, { 'X-Npcink-Nonce': '' },
    { 'X-Npcink-Site-Id': 'other' }, { 'X-Npcink-Workspace-Proof': sha }]) {
    check(direct, false, directKey, { ...directHeaders, ...patch });
  }
  for (const patch of [{ source_hint: 'site_content' }, { previous_answer: 'x' }, { question: ' ' }, { details: ['x'] }]) {
    const invalid = structuredClone(direct);
    invalid.input.messages[1].content = JSON.stringify({ question: '公开文章', source_hint: '', ...patch });
    check(invalid, false, directKey, directHeaders);
  }
  const oversize = structuredClone(direct);
  oversize.input.params.max_tokens++;
  check(oversize, false, directKey, directHeaders);
  check({ ...direct, retry_max: 1 }, false, directKey, directHeaders);
  check({ ...direct, policy: { allow_fallback: true } }, false, directKey, directHeaders);
  const answer = { ...structuredClone(workspace), profile_id: 'cloud.text-runtime', storage_mode: 'result_only', retention_ttl: 86400 };
  answer.input.operation_contract = { contract_version: 'wordpress_operation.v1', task: 'site_answer',
    request: { prompt: '公开文章', max_tokens: 2400 } };
  for (const [p, prefix] of [[ask, 'smart_ask_'], [answer, 'site_content_answer_']]) {
    const id = prefix + uuid;
    const permit = (body) => path.join(dir, 'ask-' + crypto.createHash('sha256').update(JSON.stringify(body)).digest('hex'));
    check(p, false, id);
    const large = structuredClone(p);
    (p === ask ? large.input.params : large.input.operation_contract.request).max_tokens++;
    for (const invalid of [large, { ...p, retry_max: 1 }, { ...p, profile_id: 'other' }, { ...p, retention_ttl: 1 }]) {
      fs.writeFileSync(permit(invalid), '');
      check(invalid, false, id);
      fs.unlinkSync(permit(invalid));
    }
    fs.writeFileSync(permit(p), '');
    fs.utimesSync(permit(p), 1, 1);
    check(p, false, id);
    fs.utimesSync(permit(p), new Date(), new Date());
    check(p, false, key);
    check(p, false, id, { 'X-Npcink-Workspace-Proof': sha });
    check(p, false, id, { 'X-Npcink-Site-Id': 'other' });
    check({ ...p, timeout_seconds: 10 }, false, id);
    check(p, true, id);
    check(p, false, id);
  }
  const reviewKey = 'toolbox_article_review_' + uuid;
  const grant = (p) => path.join(dir, 'review-' + crypto.createHash('sha256').update(JSON.stringify(p)).digest('hex'));
  check(review, false, reviewKey);
  fs.writeFileSync(grant(review), '');
  fs.utimesSync(grant(review), 1, 1);
  check(review, false, reviewKey);
  fs.utimesSync(grant(review), new Date(), new Date());
  check(review, false, key);
  check(review, false, reviewKey, { 'X-Npcink-Signature': '' });
  check({ ...review, input: { ...review.input, instruction: '其他' } }, false, reviewKey);
  for (const patch of [
    { retry_max: 1 }, { timeout_seconds: 31 }, { policy: { allow_fallback: true } }, { storage_mode: 'result_only' },
    { profile_id: 'other' }, { input: { ...review.input, instruction: 'a'.repeat(8193) } }
  ]) {
    const invalid = { ...review, ...patch };
    fs.writeFileSync(grant(invalid), '');
    check(invalid, false, reviewKey);
  }
  check(review, true, reviewKey);
  check(review, false, reviewKey);
  // Standard text never uses Workspace authority, even for the same site and model.
  const editorKey = 'wp_ai_connector_' + uuid;
  const text = structuredClone(workspace);
  delete text.profile_id;
  text.storage_mode = 'result_only';
  text.retention_ttl = 86400;
  text.input.operation_contract = {
    contract_version: 'wordpress_operation.v1', task: 'text_generation', request: { source_text: '公开样本' }
  };
  const secret = crypto.randomBytes(32).toString('hex');
  const signText = (payload, domain = 'editor:', key = editorKey) => ({ 'X-Npcink-Workspace-Proof': crypto.createHmac('sha256', secret)
    .update(domain + crypto.createHash('sha256').update(key + '\n' + JSON.stringify(payload)).digest('hex')).digest('hex') });
  const editorProof = signText(text);
  check(text, false, editorKey, editorProof);
  fs.writeFileSync(daily, secret);
  check(text, true, editorKey, editorProof);
  check(text, false, editorKey, { ...editorProof, 'X-Npcink-Site-Id': 'other' });
  // Re-sign each key so a bad proof cannot mask a dispatch/receipt mismatch.
  for (const [key, valid] of [
    [editorKey, true], [editorKey.replace('-8000-', '-b000-'), true],
    [editorKey.replace('-4000-', '-5000-'), false], [editorKey.replace('-8000-', '-7000-'), false],
    [editorKey.toUpperCase(), false], [editorKey + '?extra', false], ['wp_ai_workspace_' + uuid, false]
  ]) {
    check(text, valid, key, signText(text, 'editor:', key));
    const request = {
      method: 'GET', headersIn: site, headersOut: {},
      variables: { request_uri: '/v1/runs/by-idempotency/' + key },
      return: (status) => status, internalRedirect: (target) => target
    };
    assert.equal(edge.receipt(request), valid ? '@native_article_checked' : 403);
    checks++;
  }
  check(text, false, editorKey);
  check(text, false, editorKey, signText(text, ''));
  check(text, false, editorKey.replace('aaaa', 'bbbb'), editorProof);
  check(text, false, editorKey, { ...editorProof, 'X-Npcink-Signature': '' });
  check(text, false, editorKey, editorProof, {requestBuffer: Buffer.from(JSON.stringify(text) + ' ')});
  check({...text, timeout_seconds:59}, false, editorKey, editorProof);
  fs.unlinkSync(daily);
  for (const patch of [
    { site_id:'wrong' }, { profile_id:'cloud.text-model-source' }, { data_classification:'pii' },
    { execution_pattern:'whole_run_offload' }, { retry_max:1 }, { timeout_seconds:61 },
    { retention_ttl:86401 }, { storage_mode:'raw' }, { policy:{ allow_fallback:true } },
    { input:{ ...text.input, site_url:'http://127.0.0.1' } }, { input:{ ...text.input, suggestion_only:false } },
    ...[{task:'workspace_readonly'}, {task:'image_generation'}, {request:{ source_text:'x'.repeat(49152) }},
      {request:{ source_text:'x', max_tokens:2049 }}].map(change => ({input:{ ...text.input,
        operation_contract:{ ...text.input.operation_contract, ...change } }}))
  ]) {
    const invalid = {...text, ...patch};
    fs.writeFileSync(daily, secret);
    check(invalid, false, editorKey, signText(invalid));
    fs.unlinkSync(daily);
  }
  const wk = 'wp_ai_workspace_' + uuid;
  const permit = (p) => path.join(dir, 'workspace-' + crypto.createHash('sha256').update(wk + '\n' + JSON.stringify(p)).digest('hex'));
  check(workspace, false, wk);
  fs.writeFileSync(permit(workspace), '');
  fs.utimesSync(permit(workspace), 1, 1);
  check(workspace, false, wk);
  fs.utimesSync(permit(workspace), new Date(), new Date());
  check(workspace, false, wk.replace('aaaa', 'bbbb'));
  check(workspace, false, wk, { 'X-Npcink-Nonce': '' });
  check({ ...workspace, timeout_seconds: 59 }, false, wk);
  const op = workspace.input.operation_contract;
  for (const patch of [
    { retry_max: 1 }, { timeout_seconds: 61 }, { retention_ttl: 1 }, { storage_mode: 'result_only' },
    { profile_id: 'other' }, { data_classification: 'pii' }, { input: { ...workspace.input, suggestion_only: false } },
    ...[{ task: 'text_generation' }, { request: { ...op.request, max_tokens: 2049 } },
      { request: { ...op.request, system_instruction: 'x'.repeat(49152) } }].map((change) =>
      ({ input: { ...workspace.input, operation_contract: { ...op, ...change } } }))
  ]) {
    const invalid = { ...workspace, ...patch };
    fs.writeFileSync(permit(invalid), '');
    check(invalid, false, wk);
  }
  const digest = crypto.createHash('sha256').update(wk + '\n' + JSON.stringify(workspace)).digest('hex');
  const proof = { 'X-Npcink-Workspace-Proof': crypto.createHmac('sha256', secret).update(digest).digest('hex') };
  check(workspace, false, wk, proof);
  fs.writeFileSync(daily, secret);
  check(workspace, true, wk, proof);
  for (const flag of [true, false, 1, 'true', null]) {
    const final = JSON.parse(JSON.stringify(workspace));
    final.input.operation_contract.request.final_answer = flag;
    check(final, false, wk, proof);
    const hash = crypto.createHash('sha256').update(wk + '\n' + JSON.stringify(final)).digest('hex');
    check(final, flag === true, wk, { 'X-Npcink-Workspace-Proof': crypto.createHmac('sha256', secret).update(hash).digest('hex') });
  }
  check(workspace, false, wk, { 'X-Npcink-Workspace-Proof': 'a'.repeat(64) });
  check(workspace, false, wk.replace('aaaa', 'bbbb'), proof);
  check({ ...workspace, timeout_seconds: 59 }, false, wk, proof);
  check(workspace, false, wk, { ...proof, 'X-Npcink-Signature': '' });
  fs.unlinkSync(daily);
  check(workspace, false, wk, proof);
  check(workspace, true, wk);
  check(workspace, false, wk);
  console.log(checks, 'edge checks passed');
} finally {
  fs.rmSync(dir, { recursive: true, force: true });
}

const overlay = fs.readFileSync(new URL('../../deploy/wp119/preview-connect.yaml', import.meta.url), 'utf8');
assert.ok(overlay.includes("define('WP_HTTP_BLOCK_EXTERNAL',true);"));
assert.ok(overlay.includes("define('WP_ACCESSIBLE_HOSTS','127.0.0.1');"));
assert.ok(overlay.includes("define('NPCINK_CLOUD_ADDON_DEFAULT_BASE_URL','http://127.0.0.1:18010');"));
assert.ok(overlay.includes('Listen 127.0.0.1:18010'));
assert.ok(overlay.includes('source: ../../wp119/web/connect.sock'));
assert.ok(overlay.includes('read_only: true'));
assert.doesNotMatch(overlay, /preview\.sock|^\s*(ports|network_mode|privileged):/m);
