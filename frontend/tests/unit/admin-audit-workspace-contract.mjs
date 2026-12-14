import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const workspace = readFileSync(
  fromFrontendRoot('src/features/admin/audit/AdminAuditWorkspace.tsx'),
  'utf8'
);
const handoff = readFileSync(fromFrontendRoot('src/features/admin/audit/AuditEventHandoff.tsx'), 'utf8');
const api = readFileSync(fromFrontendRoot('src/features/admin/audit/api.ts'), 'utf8');
const queries = readFileSync(fromFrontendRoot('src/features/admin/audit/queries.ts'), 'utf8');
const pagination = readFileSync(fromFrontendRoot('src/features/admin/audit/pagination.ts'), 'utf8');
const receipt = readFileSync(fromFrontendRoot('src/components/admin/AdminMutationReceipt.tsx'), 'utf8');
const navigation = readFileSync(fromFrontendRoot('src/features/admin/navigation.ts'), 'utf8');

assert.match(workspace, /useSearchParams[\s\S]*FILTER_KEYS[\s\S]*offset/, 'audit filters and pagination must remain URL-owned');
assert.match(queries, /useQuery[\s\S]*keepPreviousData[\s\S]*retry: false/, 'audit remote state must use the existing bounded Admin query layer');
assert.match(api, /\/api\/admin\/audit-events\?\$\{requestKey\}/, 'the workspace must consume the governed Admin audit proxy');
assert.match(workspace, /include_payload[\s\S]*false/, 'the browser workspace must request the metadata-only audit projection');
assert.match(workspace, /generated_at[\s\S]*freshness=/, 'the workspace must expose server-owned evidence freshness');
assert.match(pagination, /is_out_of_range[\s\S]*last_offset/, 'deep-page recovery must use the server-owned pagination boundary');
assert.match(workspace, /AdminDataTableFrame[\s\S]*AdminInspectorDrawer/, 'audit evidence must use a semantic directory and shared inspector');
assert.match(workspace, /payload values are intentionally excluded/, 'audit payload values must stay outside the Admin workspace');
assert.doesNotMatch(workspace, /item\.payload|JSON\.stringify\([^)]*payload/, 'the audit workspace must not render audit payload values');
assert.match(receipt, /\/admin\/audit\?/, 'mutation receipts must navigate into the persistent audit workspace');
assert.match(navigation, /href: '\/admin\/audit'/, 'the shared diagnostic navigation keeps Audit evidence reachable');


assert.match(workspace, /title=\{t\('admin\.audit_workspace\.title', \{\}, 'Audit evidence'\)\}/, 'the page title must not carry a total');
assert.doesNotMatch(workspace, /admin\.audit_workspace\.(?:visible|returned_count|directory_result|query_duration)\b|admin-audit-query-evidence|filterCount/, 'audit must not show redundant counts, a filter count, or duration chrome');
assert.doesNotMatch(workspace, /data\.issues\.(?:join|map)\(/, 'audit issues must not render internal schema paths');
assert.match(workspace, /data-ui="admin-audit-pagination"[\s\S]*admin\.audit_workspace\.page_range/, 'the footer must report the matching total and current range');
assert.match(workspace, /<\/details>\s*\{activeFilters\.length[\s\S]*?data-ui="admin-audit-active-filters"/, 'applied values must stay readable outside of More filters');
assert.match(workspace, /<thead\b[^>]*>[\s\S]*?<\/thead>/, 'audit directory must keep a semantic table header');
const table = workspace.match(/<table\b[\s\S]*?<\/table>/)?.[0] ?? '';
assert.equal((table.match(/<th\b/g) ?? []).length, 5, 'audit must present only five columns');
assert.doesNotMatch(table, /audit_workspace\.actor|item\.actor_(?:kind|ref)/, 'the audit directory keeps operators in the receipt, not a column');
assert.match(workspace, /<AdminInspectorDrawer[\s\S]*?<AuditEventHandoff\b[^>]*eventId=\{selectedEventId\}/, 'the AI handoff is tied to the exact selected receipt');
for (const field of ['actor_ref', 'trace_id', 'idempotency_key']) {
  assert.ok(workspace.includes(`selectedEvent.${field}`), `${field} must stay in the exact receipt`);
}
assert.match(handoff, /data-ui="admin-audit-ai-handoff"/, 'the AI handoff has a stable marker');

console.log('admin_audit_workspace_contract: ok');
