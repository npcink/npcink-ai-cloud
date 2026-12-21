import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const source = path => readFileSync(resolve(process.cwd(), 'src', path), 'utf8');
const display = source('lib/portal-monitoring-display.ts');
const status = source('components/portal/PortalSiteServiceStatus.tsx');
const client = source('lib/portal-client.ts');
const i18n = source('lib/i18n.ts');

assert.match(client, /\/monitoring-overview/);
assert.doesNotMatch(client, /\/(?:plugin|media)-observability|Portal(?:Plugin|Media)Observability/);
assert.match(display, /getPortalCustomerIssueTitle[\s\S]*customer_issue_general/);
assert.match(display, /getPortalCustomerIssueDetail[\s\S]*customer_issue_detail/);
assert.doesNotMatch(display, /return item\.(?:title|detail|suggested_action)\b/);
assert.doesNotMatch(status, /\{item\.(?:title|detail|suggested_action)\}/);
assert.match(status, /hasPortalRuntimeSuccessWithoutPluginReports[\s\S]*reporting_gap_runtime_ok/);
for (const key of ['customer_issue_general', 'customer_issue_detail', 'reporting_gap_runtime_ok']) {
  const [en, zh] = i18n.split("'zh-CN': {");
  for (const locale of [en, zh]) assert.ok(locale.includes(`'portal.monitoring.${key}':`), key);
}

console.log('portal_monitoring_customer_copy_contract: ok');
