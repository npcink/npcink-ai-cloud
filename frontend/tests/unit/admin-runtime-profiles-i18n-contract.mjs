import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';

import { fromFrontendRoot } from './_paths.mjs';

const i18nSource = readFileSync(fromFrontendRoot('src/lib/i18n.ts'), 'utf8');
const pageSource = readFileSync(fromFrontendRoot('src/app/admin/runtime-profiles/page.tsx'), 'utf8');
const zhStart = i18nSource.indexOf("'zh-CN': {");

assert.ok(zhStart > 0, 'i18n dictionary must contain a Simplified Chinese section');

const enSource = i18nSource.slice(0, zhStart);
const zhSource = i18nSource.slice(zhStart);
const pageKeys = [...pageSource.matchAll(/copy\('([^']+)'/g)].map((match) => match[1]);

assert.ok(pageKeys.length > 0, 'hosted runtime profiles must declare localized operator copy');
for (const key of new Set(pageKeys)) {
  const pattern = new RegExp(`'admin\\.runtime_profiles\\.${key.replaceAll('.', '\\.')}':`);
  assert.match(enSource, pattern, `admin.runtime_profiles.${key} must exist in English translations`);
  assert.match(zhSource, pattern, `admin.runtime_profiles.${key} must exist in Simplified Chinese translations`);
}

assert.match(zhSource, /'admin\.runtime_profiles\.candidate_status_pending': '待验证'/);
assert.doesNotMatch(zhSource, /'admin\.runtime_profiles\.candidate_status_pending': '待确认'/);
assert.match(enSource, /'admin\.runtime_profiles\.profile_vision_understanding': 'Vision understanding'/);
assert.match(zhSource, /'admin\.runtime_profiles\.profile_vision_understanding': '视觉理解'/);
assert.match(pageSource, /'cloud\.vision-runtime': 'profile_vision_understanding'/);

const routingSource = readFileSync(fromFrontendRoot('../app/domain/wordpress_ai_connector/routing_profiles.py'), 'utf8');
const specs = routingSource.split(/\bWordPressAIConnectorProfileSpec\(\s*profile_id=/).slice(1);
assert.deepEqual(specs.map(spec => spec.split(',')[0].trim()).sort(), [
  'TEXT_MODEL_SOURCE_PROFILE_ID', 'TEXT_RUNTIME_PROFILE_ID', 'VISION_RUNTIME_PROFILE_ID',
  'WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID', 'WP_AI_CONNECTOR_IMAGE_EDITING_PROFILE_ID',
].sort(), 'cover each active runtime specification exactly once');
const tasks = specs.flatMap(spec => {
  const match = spec.match(/tasks=\(([^)]*)\),/);
  assert.ok(match, 'each profile declares its tasks, including the empty model source');
  return [...match[1].matchAll(/"([^"]+)"/g)].map(item => item[1]);
});
assert.ok(tasks.includes('smart_ask') && tasks.includes('content_summary'));
for (const task of new Set(tasks)) {
  assert.ok(pageSource.includes(`${task}: copy('task_${task}',`), `${task} must have an operator-readable localized task name`);
}
assert.doesNotMatch(pageSource, /editingProfile\.tasks\.join\(/, 'applicable tasks must not render a raw identifier string');
assert.match(pageSource, /Object\.hasOwn\(labels, task\)[\s\S]*task_unknown[\s\S]*\{ task \}/, 'unrecognized tasks must remain identifiable without inventing a known meaning');

assert.doesNotMatch(
  i18nSource,
  /admin\.nav_ability_models|admin\.ai_resources\.ability_model_|配置能力模型路由|Configure ability-model route/,
  'visible localization must not retain the retired ability-model workspace'
);

console.log('admin_runtime_profiles_i18n_contract: ok');
