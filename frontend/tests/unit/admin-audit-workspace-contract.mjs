import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const workspace = readFileSync(
  fromFrontendRoot('src/features/admin/audit/AdminAuditWorkspace.tsx'),
  'utf8'
);
const api = readFileSync(fromFrontendRoot('src/features/admin/audit/api.ts'), 'utf8');
const queries = readFileSync(fromFrontendRoot('src/features/admin/audit/queries.ts'), 'utf8');
const pagination = readFileSync(fromFrontendRoot('src/features/admin/audit/pagination.ts'), 'utf8');
const receipt = readFileSync(fromFrontendRoot('src/components/admin/AdminMutationReceipt.tsx'), 'utf8');
const troubleshooting = readFileSync(fromFrontendRoot('src/app/admin/troubleshooting/page.tsx'), 'utf8');
const troubleshootingCatalog = readFileSync(
  fromFrontendRoot('src/features/admin/observability/runtimeIssueCatalog.ts'),
  'utf8'
);

assert.match(workspace, /useSearchParams[\s\S]*FILTER_KEYS[\s\S]*offset/, 'audit filters and pagination must remain URL-owned');
assert.match(queries, /useQuery[\s\S]*keepPreviousData[\s\S]*retry: false/, 'audit remote state must use the existing bounded Admin query layer');
assert.match(api, /\/api\/admin\/audit-events\?\$\{requestKey\}/, 'the workspace must consume the governed Admin audit proxy');
assert.match(workspace, /include_payload[\s\S]*false/, 'the browser workspace must request the metadata-only audit projection');
assert.match(workspace, /generated_at[\s\S]*query_duration_ms/, 'the workspace must expose bounded server-owned freshness and query evidence');
assert.match(pagination, /is_out_of_range[\s\S]*last_offset/, 'deep-page recovery must use the server-owned pagination boundary');
assert.match(workspace, /AdminDataTableFrame[\s\S]*AdminInspectorDrawer/, 'audit evidence must use a semantic directory and shared inspector');
assert.match(workspace, /payload values are intentionally excluded/, 'audit payload values must stay outside the Admin workspace');
assert.doesNotMatch(workspace, /item\.payload|JSON\.stringify\([^)]*payload/, 'the audit workspace must not render audit payload values');
assert.match(receipt, /\/admin\/audit\?/, 'mutation receipts must navigate into the persistent audit workspace');
assert.match(troubleshootingCatalog, /id: 'audit'[\s\S]*href: '\/admin\/audit'/, 'runtime diagnostics must expose the bounded audit evidence lane');
assert.match(troubleshooting, /from '@\/features\/admin\/observability\/runtimeIssueCatalog'/, 'runtime diagnostics must render the shared evidence-lane catalog');


assert.match(workspace, /audit_workspace\.title[\s\S]*data \? ` · \$\{formatNumber\(total\)\}`/, 'the Audit evidence title may use a matching-total suffix');
assert.doesNotMatch(workspace, /admin\.audit_workspace\.visible|admin\.audit_workspace\.returned_count|admin\.audit_workspace\.directory_result/, 'audit must not repeat visible/matching/returned counts in the header, mid-line, or table result label');
assert.match(workspace, /filterCount > 0[\s\S]*admin\.audit_workspace\.filters/, 'Active filters must hide when the count is 0');
assert.match(workspace, /data-ui="admin-audit-query-evidence"[\s\S]*admin\.audit_workspace\.query_duration/, 'query duration may remain as a meta line that does not restate the count');
assert.match(workspace, /data-ui="admin-audit-pagination"[\s\S]*admin\.audit_workspace\.page_range/, 'the footer page range must remain the list count');
assert.match(workspace, /admin\.audit_workspace\.apply_filters[\s\S]*Apply filters/, 'Apply filters must stay visible');

console.log('admin_audit_workspace_contract: ok');
