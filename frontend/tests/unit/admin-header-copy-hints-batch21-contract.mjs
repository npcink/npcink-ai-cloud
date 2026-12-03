import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const repositoryRoot = fromFrontendRoot('..');
const specSource = readFileSync(`${repositoryRoot}/docs/admin-ui-spec.md`, 'utf8');
const standardSource = readFileSync(`${repositoryRoot}/docs/cloud-admin-ui-standard-v1.md`, 'utf8');
const headerSource = readFileSync(fromFrontendRoot('src/components/backoffice/BackofficeScaffold.tsx'), 'utf8');
const supplierSource = readFileSync(fromFrontendRoot('src/app/admin/ai-resources/page.tsx'), 'utf8');
const economicsSource = readFileSync(fromFrontendRoot('src/app/admin/economics/page.tsx'), 'utf8');
const vectorSource = readFileSync(fromFrontendRoot('src/app/admin/vector-settings/page.tsx'), 'utf8');
const historySource = readFileSync(fromFrontendRoot('src/features/admin/observability/PluginHistory.tsx'), 'utf8');
const accessSource = readFileSync(fromFrontendRoot('src/features/admin/accounts/CustomerAccessPanel.tsx'), 'utf8');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const i18nSource = readFileSync(fromFrontendRoot('src/lib/i18n.ts'), 'utf8');
const subscriptionsSource = readFileSync(fromFrontendRoot('src/app/admin/subscriptions/page.tsx'), 'utf8');

assert.match(
  specSource,
  /2026-11-30 操作者授权第二十一批：.*§2\.23/,
  'admin UI spec status must record the twenty-first-batch authorization without adding a new ZH section number'
);
assert.match(specSource, /## 2\.23 管理后台标题旁提示的通用文案密度/, 'the generalized rule remains ZH §2.23');
assert.match(specSource, /## 2\.22 运行诊断检查器标题与样本范围提示/, 'prior §2.22 stays in force; do not renumber it');
assert.ok(specSource.indexOf('## 2.23 管理后台标题旁提示的通用文案密度') < specSource.indexOf('## 2.24 '), 'ZH §2.23 stays in place; later batches may add §2.24 after it');

const specBatch = specSource.slice(specSource.indexOf('## 2.23'), specSource.indexOf('## 3.'));
assert.match(specBatch, /同一标题旁只保留一个 ⓘ/, '§2.23 requires exactly one title-adjacent hint');
assert.match(specBatch, /supplier_scope[\s\S]{0,80}既有页头描述提示/, '§2.23 folds supplier_scope into the existing description hint');
assert.match(specBatch, /snapshot_note[\s\S]{0,80}admin\.economics\.scope/, '§2.23 folds snapshot_note into the existing scope hint');
assert.match(specBatch, /vector-configuration-next-step/, '§2.23 names the vector-settings next-step cluster');
assert.match(specBatch, /retrieval_pending/, '§2.23 folds retrieval_pending into a hint');
assert.match(specBatch, /请先完成连接配置和检测/, '§2.23 keeps the vector next-step sentence visible');
assert.match(specBatch, /production_validation_desc/, '§2.23 leaves the lower vector section description visible');
assert.match(specBatch, /PluginHistory/, '§2.23 names the plugin-history sample-scope fold');
assert.match(specBatch, /未上报或已清理的数据不在范围内/, '§2.23 folds the plugin-history sample-scope line');
assert.match(specBatch, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'commercial freeze hint stays untouched');
assert.match(specBatch, /这不代表欠费或服务已受阻/, 'subscription queue row reasons stay on the row');

assert.match(standardSource, /### 2\.22 Admin Header Hint Copy Density/, 'the generalized rule remains EN §2.22');
assert.match(standardSource, /### 2\.21 Troubleshooting Inspector Header and Sample-Scope Hints/, 'prior English §2.21 stays in force; do not renumber it');
assert.ok(standardSource.indexOf('### 2.22 Admin Header Hint Copy Density') < standardSource.indexOf('### 2.23 Quiet Table Rules and Hidden Technical IDs'), 'EN §2.22 stays in place; later batches may add §2.23 after it');
const standardBatch = standardSource.slice(standardSource.indexOf('### 2.22 Admin Header Hint Copy Density'));
assert.match(standardBatch, /exactly one title-adjacent/, 'EN §2.22 requires exactly one title-adjacent hint');
assert.match(standardBatch, /retrieval_pending/, 'EN §2.22 folds retrieval_pending');
assert.match(standardBatch, /PluginHistory/, 'EN §2.22 folds the plugin-history sample-scope line');
assert.match(
  standardSource,
  /diagnostic-model routes may pass[\s\S]*`BackofficeConfigurationHeader` remains the/,
  'governance header wording stays intact'
);

assert.match(
  headerSource,
  /const combinedHintDetail = descriptionIsHint && titleHint \? `\$\{description\} \$\{titleHint\}` : null;/,
  'shared page header combines titleHint with a hint-mode description'
);
assert.match(
  headerSource,
  /if \(density === 'compact'\) \{[\s\S]*descriptionDisplay === 'visible'[\s\S]*<BackofficeInfoHint detail=\{description\} \/>/,
  'compact header still inlines the typography-batch-1 description hint'
);
assert.match(
  headerSource,
  /data-density="default"[\s\S]*<BackofficeInfoHint detail=\{description\}/,
  'default header still inlines the governance description hint'
);
assert.match(
  headerSource,
  /combinedHintDetail[\s\S]*<BackofficeInfoHint detail=\{combinedHintDetail\} \/>[\s\S]*data-density="default"|data-density="default"[\s\S]*combinedHintDetail[\s\S]*<BackofficeInfoHint detail=\{combinedHintDetail\} \/>/,
  'default or compact header renders the combined hint when both sources are present'
);

assert.match(supplierSource, /titleHint=\{t\('admin\.hierarchy\.supplier_scope'\)\}/, 'supplier_scope is still supplied as titleHint for the shared merge');
assert.match(supplierSource, /description=\{aiText\('description'/, 'supplier page description remains for the shared merge');
assert.match(supplierSource, /action_add_model_supplier/, '添加模型供应商 stays a visible action');
assert.doesNotMatch(supplierSource, /scope=\{t\('admin\.hierarchy\.supplier_scope'\)\}/, 'supplier count qualifier must not occupy visible scope');

assert.match(economicsSource, /description=\{t\('admin\.economics\.scope'\)\}/, 'economics scope remains the existing hint source');
assert.match(economicsSource, /titleHint=\{t\('admin\.economics\.snapshot_note'\)\}/, 'snapshot_note is supplied as titleHint for the shared merge');
assert.doesNotMatch(economicsSource, /<p className="text-xs text-slate-500">\{t\('admin\.economics\.snapshot_note'\)\}<\/p>/, 'economics snapshot note must not remain a visible paragraph');
assert.match(economicsSource, /local_scope/, 'local-bills 仅本地估算 tip remains');

const nextStep = vectorSource.slice(
  vectorSource.indexOf('data-ui="vector-configuration-next-step"'),
  vectorSource.indexOf('data-testid="vector-runtime-profile"') === -1
    ? vectorSource.indexOf('vector-runtime-profile')
    : vectorSource.indexOf('data-testid="vector-runtime-profile"')
);
assert.match(
  nextStep,
  /production_validation_title[\s\S]*status\.description/,
  'vector next-step keeps the visible first sentence'
);
assert.match(
  nextStep,
  /data-ui="vector-retrieval-pending-hint"[\s\S]*retrieval_pending/,
  'retrieval_pending lives in the next-step title-adjacent hint'
);
assert.doesNotMatch(
  nextStep,
  /<p>\{copy\('admin\.vector_settings\.retrieval_pending'/,
  'retrieval_pending must not remain a stacked visible paragraph in the next-step cluster'
);
assert.match(
  vectorSource,
  /admin\.vector_settings\.production_validation_desc[\s\S]{0,200}不代表上方本地运行环境/,
  'lower vector section description stays visible'
);
assert.match(vectorSource, /查看向量诊断|view_vector_diagnostics|vector_obs/, 'vector diagnostics action remains in source');

assert.match(
  historySource,
  /data-ui="plugin-history-scope-hint"[\s\S]*historyScopeNote/,
  'plugin history sample-scope lives in the 插件事件 title hint'
);
assert.doesNotMatch(
  historySource,
  /<p className="w-full text-slate-500">\{c\('所选时段的已留存上报，每页 20 项；未上报或已清理的数据不在范围内。'/,
  'plugin history sample-scope must not remain an always-visible footer paragraph'
);
assert.match(
  historySource,
  /共 \$\{result\.total\} \$\{groups \? '组' : '条'\} · 第 \$\{result\.page\} \/ \$\{result\.pages\} 页/,
  'plugin history keeps page position visible'
);
assert.match(
  historySource,
  /快照[\s\S]{0,80}formatDateTime\(result\.snapshot\.at/,
  'plugin history keeps snapshot time visible'
);

assert.match(loginSource, /text-\[length:var\(--admin-font-title\)\]/, 'login typography stays on the batch 18 token');
assert.match(i18nSource, /admin\.commercial_freeze_hint/, 'commercial freeze hint key remains in i18n and is not deleted');
assert.match(accessSource, /admin\.account_detail\.access_boundary/, 'access action boundary stays a visible playbook line');
assert.match(
  subscriptionsSource,
  /reason_snapshot_|这不代表欠费|does not mean overdue|不代表欠费/,
  'subscription queue row reasons remain in the list source'
);

console.log('admin header copy-hints batch 21 contract passed');
