import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const guidanceSource = readFileSync(fromFrontendRoot('src/components/admin/AdminActionGuidance.tsx'), 'utf8');
const loginSource = readFileSync(fromFrontendRoot('src/app/admin/login/page.tsx'), 'utf8');
const supportSource = readFileSync(fromFrontendRoot('src/features/admin/support-requests/SupportRequestsWorkspace.tsx'), 'utf8');
const auditSource = readFileSync(fromFrontendRoot('src/features/admin/audit/AdminAuditWorkspace.tsx'), 'utf8');

// Route-specific inspector assertions are superseded by the one-table diagnostics contracts.
assert.match(
  guidanceSource,
  /titleHint\?: ReactNode;/,
  'AdminActionGuidance accepts an optional title-adjacent hint without requiring it'
);
assert.match(
  guidanceSource,
  /titleHint \? <span className="inline-flex items-center">\{title\}\{titleHint\}<\/span> : title/,
  'the title hint is page-opt-in and does not change callers that omit it'
);

assert.match(loginSource, /text-\[length:var\(--admin-font-title\)\]/, 'login page title uses the default admin title token (unparked in batch 18)');
assert.doesNotMatch(loginSource, /text-3xl/, 'login page title no longer uses text-3xl');
assert.match(
  supportSource,
  /view-pill|data-ui="support-view"|admin.support_requests_view/,
  'support workspace file still exists for the view-pill contract to stay out of this batch'
);
assert.match(
  auditSource,
  /<button\b[^>]*type="submit"[^>]*>\s*\{t\('admin\.audit_workspace\.apply_filters'/,
  'audit Apply filters stays a visible labeled control'
);
assert.match(
  auditSource,
  /<Link\b[^>]*href=\{pathname\}[^>]*>\s*\{t\('admin\.audit_workspace\.clear_filters'/,
  'audit 清除筛选 stays a Link'
);

console.log('admin troubleshooting guidance batch 16 contract passed');
