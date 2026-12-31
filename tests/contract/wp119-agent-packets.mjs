// Feed only synthetic Addon packets through the shipping gate, without rewriting signed bytes.
import assert from 'node:assert/strict';
import fs from 'node:fs';
const source = fs.readFileSync(new URL('../../deploy/wp119/articles.js', import.meta.url), 'utf8')
  .replace("const siteId = 'site_127-0-0-1_p18020';", "const siteId = 'site_test';")
  .replace("import fs from 'fs';", 'const fs = {};');
const edge = (await import('data:text/javascript;base64,' + Buffer.from(source).toString('base64'))).default;
const packets = JSON.parse(fs.readFileSync(0, 'utf8'));
assert.equal(packets.length, 8);
assert.equal(packets.filter(p => p.path === '/v1/runtime/managed-agent').length, 7);
assert.equal(packets.filter(p => p.path === '/v1/runtime/execute').length, 1);
for (const packet of packets) {
  let result;
  edge.gate({method: packet.method, variables: {request_uri: packet.path},
    headersIn: packet.headers, headersOut: {}, requestText: packet.body,
    requestBuffer: Buffer.from(packet.body),
    internalRedirect: target => { result = target; }, return: status => { result = status; }});
  assert.equal(result, '@native_article_checked', packet.path);
}
