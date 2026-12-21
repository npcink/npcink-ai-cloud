import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const page = readFileSync(fromFrontendRoot('src/app/admin/vector-settings/page.tsx'), 'utf8');

assert.match(page, /data-page-model="configuration"/);
assert.match(page, /AdminConfigurationTable[\s\S]*rowId="zilliz-endpoint"[\s\S]*rowId="zilliz-token"/);
assert.match(page, /mode: 'article_draft'/);
assert.match(page, /useAdminNavigationGuard/);
assert.match(page, /pending.current \|\| unknown \|\| !articleDraft/);
assert.match(page, /href="\/admin\/ai-resources"/);
assert.doesNotMatch(page, /SiliconFlow API Key|bge-m3|index-rebuilds|site_knowledge_zh_v1|provider-key/i);
