import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { fromFrontendRoot, frontendRoot } from './_paths.mjs';

const repoRoot = resolve(frontendRoot, '..');
const runtime = readFileSync(fromFrontendRoot('src/app/admin/runtime-profiles/page.tsx'), 'utf8');
const aiResources = readFileSync(fromFrontendRoot('src/app/admin/ai-resources/page.tsx'), 'utf8');
const pluginObs = readFileSync(fromFrontendRoot('src/app/admin/plugin-observability/page.tsx'), 'utf8');
const toastSource = readFileSync(fromFrontendRoot('src/components/ui/Toast.tsx'), 'utf8');
const packageSource = readFileSync(resolve(repoRoot, 'package.json'), 'utf8');
const specSource = readFileSync(resolve(repoRoot, 'docs/admin-ui-spec.md'), 'utf8');
const standardSource = readFileSync(resolve(repoRoot, 'docs/cloud-admin-ui-standard-v1.md'), 'utf8');

assert.match(
  specSource,
  /2026-12-07 操作者授权第四十二批：.*§2\.41/,
  'admin UI spec status must record the forty-second-batch authorization'
);
assert.match(
  specSource,
  /## 2\.41 Toast 与对话框告警分层/,
  'admin UI spec must add §2.41 for toast / in-dialog alert stacking'
);
assert.match(
  specSource,
  /## 2\.40 管理后台登录页文案与密钥可见性/,
  'prior §2.40 stays in force'
);
assert.match(
  standardSource,
  /### 2\.40 Toast and In-Dialog Alert Stacking/,
  'UI standard must record toast stacking rules as EN §2.40'
);
assert.match(
  standardSource,
  /### 2\.39 Admin Login Copy and Key Visibility/,
  'prior English §2.39 stays in force'
);
assert.match(
  packageSource,
  /admin-toast-stacking-batch42-contract\.mjs/,
  'check:admin-ui must hook the batch 42 toast stacking contract'
);

const verifyMatch = runtime.match(/async function verifyInstance\([\s\S]*?\n  \}/);
assert.ok(verifyMatch, 'verifyInstance must remain in runtime-profiles page');
const verifyBody = verifyMatch[0];
assert.doesNotMatch(
  verifyBody,
  /toast\.success/,
  'verifyInstance success must not fire toast.success (row already shows 能力已验证)'
);
assert.doesNotMatch(
  verifyBody,
  /probe_success/,
  'verifyInstance must not reference probe_success toast copy'
);
assert.match(
  verifyBody,
  /setProbeError\(probeFailureMessage/,
  'failed probe must keep writing the in-dialog probeError slot'
);
assert.match(
  runtime,
  /data-ui=["']runtime-profile-probe-error["']/,
  'in-dialog probeError alert marker must remain'
);

assert.match(
  toastSource,
  /usePathname/,
  'ToastContainer must be path-aware'
);
assert.match(
  toastSource,
  /toast-container-admin/,
  'admin toast container must expose data-ui toast-container-admin'
);
assert.match(
  toastSource,
  /toast-container-public/,
  'public toast container must keep data-ui toast-container-public'
);
assert.match(
  toastSource,
  /pathname === '\/admin' \|\| pathname\.startsWith\('\/admin\/'\)/,
  'admin surface detection must only cover /admin paths'
);
assert.match(
  toastSource,
  /fixed right-4 top-16 z-\[70\].*sm:right-4 sm:translate-x-0/,
  'admin ToastContainer placement must be top-right'
);
assert.match(
  toastSource,
  /sm:left-1\/2 sm:right-auto sm:w-full sm:max-w-sm sm:-translate-x-1\/2/,
  'public/site ToastContainer placement must stay centered'
);

const preflightMatch = aiResources.match(
  /async function requestProviderConnectionDelete\([\s\S]*?\n  \}/
);
assert.ok(preflightMatch, 'requestProviderConnectionDelete must remain');
assert.doesNotMatch(
  preflightMatch[0],
  /toast\.error/,
  'delete preflight failure must not duplicate toast.error beside setError'
);
assert.match(
  preflightMatch[0],
  /setError\(preflightMessage\)/,
  'delete preflight failure must keep page/in-flow setError'
);

const deleteMatch = aiResources.match(
  /async function deleteProviderConnection\([\s\S]*?\n  \}/
);
assert.ok(deleteMatch, 'deleteProviderConnection must remain');
assert.doesNotMatch(
  deleteMatch[0],
  /toast\.error/,
  'delete failure must not duplicate toast.error beside setError'
);
assert.match(
  deleteMatch[0],
  /setError\(deleteMessage\)/,
  'delete failure must keep page/in-flow setError'
);
assert.match(
  deleteMatch[0],
  /toast\.success/,
  'delete success toast after confirm closes must remain'
);

const attentionCatch = pluginObs.match(
  /catch \(err\) \{\s*const message = resolveUiErrorMessage\(err, t\('error\.failed_load'\)\);\s*setError\(message\);(?:\s*toast\.error\([^;]+;\s*)?\s*\} finally \{\s*setAttentionActionKey\(''\)/
);
assert.ok(
  attentionCatch,
  'plugin-obs attention failure catch must remain identifiable'
);
assert.doesNotMatch(
  attentionCatch[0],
  /toast\.error/,
  'plugin-obs attention failure must not duplicate toast.error beside setError'
);
assert.match(
  pluginObs,
  /toast\.success\(\s*t\('admin\.plugin_obs_attention_state_updated'/,
  'plugin-obs attention success toast after reload must remain'
);

console.log('admin-toast-stacking-batch42-contract: ok');
