import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { fromFrontendRoot, frontendRoot } from './_paths.mjs';

const repoRoot = resolve(frontendRoot, '..');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const iconSource = readFileSync(fromFrontendRoot('src/components/admin/AdminIcon.tsx'), 'utf8');
const i18nSource = readFileSync(fromFrontendRoot('src/lib/i18n.ts'), 'utf8');
const packageSource = readFileSync(resolve(repoRoot, 'package.json'), 'utf8');
const specSource = readFileSync(resolve(repoRoot, 'docs/admin-ui-spec.md'), 'utf8');
const standardSource = readFileSync(resolve(repoRoot, 'docs/cloud-admin-ui-standard-v1.md'), 'utf8');
const supportSource = readFileSync(fromFrontendRoot('src/features/admin/support-requests/SupportRequestsWorkspace.tsx'), 'utf8');
const auditSource = readFileSync(fromFrontendRoot('src/features/admin/audit/AdminAuditWorkspace.tsx'), 'utf8');

assert.match(
  specSource,
  /2026-12-07 操作者授权第四十一批：.*§2\.40/,
  'admin UI spec status must record the forty-first-batch authorization'
);
assert.match(
  specSource,
  /## 2\.40 管理后台登录页文案与密钥可见性/,
  'admin UI spec must add §2.40 for login Quiet packing'
);
assert.match(specSource, /## 2\.39 运行配置、订阅详情、网站合规资料与客户站点的计数收紧/, 'prior §2.39 stays in force');
assert.match(
  standardSource,
  /### 2\.39 Admin Login Copy and Key Visibility/,
  'UI standard must record the login Quiet packing rules'
);
assert.match(
  standardSource,
  /### 2\.38 Admin Count Density Follow-through/,
  'prior English §2.38 stays in force'
);
assert.match(
  packageSource,
  /admin-login-quiet-batch41-contract\.mjs/,
  'check:admin-ui must hook the batch 41 login contract'
);

assert.match(
  i18nSource,
  /'admin\.login_desc': 'For platform administrators only\.'/,
  'English login_desc must keep only the platform-admin sentence'
);
assert.match(
  i18nSource,
  /'admin\.login_desc': '仅限平台管理员。'/,
  'Chinese login_desc must keep only the platform-admin sentence'
);
assert.doesNotMatch(
  i18nSource,
  /Enter the current Cloud admin key\./,
  'i18n must drop the Enter-the-key sentence from login_desc'
);
assert.doesNotMatch(
  i18nSource,
  /请输入当前 Cloud 管理员密钥。/,
  'i18n must drop the enter-key sentence from Chinese login_desc'
);
assert.match(
  i18nSource,
  /'admin\.login_show_key': 'Show key'[\s\S]*'admin\.login_hide_key': 'Hide key'/,
  'English show/hide strings become accessible names'
);
assert.match(
  i18nSource,
  /'admin\.login_show_key': '显示密钥'[\s\S]*'admin\.login_hide_key': '隐藏密钥'/,
  'Chinese show/hide strings become accessible names'
);
assert.match(
  i18nSource,
  /'admin\.login_token_help': 'The key is used only to establish the current admin session\.'/,
  'English token help stays available for the title-adjacent hint'
);
assert.match(
  i18nSource,
  /'admin\.login_token_help': '管理员密钥只用于建立当前后台会话。'/,
  'Chinese token help stays available for the title-adjacent hint'
);

assert.match(iconSource, /'eye' \| 'eyeOff'|eyeOff/, 'AdminIcon exposes eye and eyeOff');
assert.match(iconSource, /eye: \([\s\S]*circle cx="12" cy="12"/, 'eye icon uses the shared outline glyph');
assert.match(iconSource, /eyeOff: \([\s\S]*m4 4 16 16/, 'eyeOff icon uses the shared outline slash glyph');
assert.match(iconSource, /ADMIN_ICON_STROKE_WIDTH = 1\.75/, 'icon stroke stays 1.75');

assert.match(loginSource, /BackofficeInfoHint detail=\{tokenHelp\}/, 'login title uses BackofficeInfoHint for token help');
assert.match(loginSource, /data-ui="admin-login-title-hint"/, 'login title hint is marked for capture');
assert.match(
  loginSource,
  /t\('admin\.login_desc', \{\}, 'For platform administrators only\.'\)/,
  'login page description fallback is the short sentence only'
);
assert.doesNotMatch(
  loginSource,
  /Enter the current Cloud admin key\./,
  'login page must not keep the enter-key sentence as visible copy'
);
assert.doesNotMatch(
  loginSource,
  /<p id="admin-login-token-help"/,
  'login page must not keep a visible paragraph under the field for token help'
);
assert.match(
  loginSource,
  /id="admin-login-token-help" className="sr-only"/,
  'login page keeps #admin-login-token-help as sr-only for aria-describedby'
);
assert.match(
  loginSource,
  /aria-describedby=\{error \? 'admin-login-token-help admin-login-error' : 'admin-login-token-help'\}/,
  'admin key field keeps the described-by relationship'
);
assert.match(
  loginSource,
  /data-ui="admin-login-key-visibility"[\s\S]*aria-pressed=\{isKeyVisible\}[\s\S]*aria-label=\{keyVisibilityLabel\}[\s\S]*title=\{keyVisibilityLabel\}/,
  'key visibility control exposes pressed state, accessible name, and tooltip'
);
assert.match(
  loginSource,
  /AdminIcon name=\{isKeyVisible \? 'eyeOff' : 'eye'\} size=\{16\}/,
  'key visibility control uses the shared eye / eyeOff icon'
);
assert.doesNotMatch(
  loginSource,
  /\{isKeyVisible \? t\('admin\.login_hide_key'\) : t\('admin\.login_show_key'\)\}/,
  'key visibility control must not render a visible text label'
);
assert.match(loginSource, /className="input h-12 rounded-xl pr-12 font-mono"/, 'input right padding is tightened for the icon button');
assert.doesNotMatch(loginSource, /pr-20/, 'login input must not keep pr-20 for the old text button');
assert.match(loginSource, /t\('admin\.open_admin_with_key'\)/, 'primary action stays a labeled text button');
assert.match(loginSource, /t\('admin\.login_portal_prompt'\)/, 'portal footer prompt stays visible');
assert.match(loginSource, /id="admin-login-error" role="alert"/, 'error alerts stay visible when present');

assert.match(
  supportSource,
  /view-pill|data-ui="support-view"|admin.support_requests_view/,
  'Support view-pill stays out of this batch'
);
assert.match(
  auditSource,
  /<button type="submit" className="btn btn-primary">\s*\{t\('admin\.audit_workspace\.apply_filters'/,
  'audit Apply filters stays a visible labeled control'
);
assert.match(
  i18nSource,
  /admin\.commercial_freeze_hint/,
  'commercial freeze hint key remains and is not deleted'
);

console.log('admin-login-quiet-batch41-contract: pass');
