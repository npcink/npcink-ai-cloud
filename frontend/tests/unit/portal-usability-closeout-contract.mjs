import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const read = (path) => readFileSync(resolve(path), 'utf8');
const account = read('src/app/portal/account/page.tsx');
const audit = read('src/app/portal/audit/PortalAuditClient.tsx');
const billing = read('src/app/portal/billing/page.tsx');
const accountCommerce = read('src/components/portal/PortalAccountCommercePanels.tsx');
const portalCss = read('src/app/portal/portal.css');
const globals = read('src/app/globals.css');
const layout = read('src/app/portal/layout.tsx');
const monitoringRedirectPath = resolve('src/app/portal/monitoring/page.tsx');
const sitesRedirectPath = resolve('src/app/portal/sites/page.tsx');
const siteServiceStatus = read('src/components/portal/PortalSiteServiceStatus.tsx');
const siteKnowledge = read('src/components/portal/PortalSiteKnowledgePanel.tsx');
const packagePanel = read('src/components/portal/PortalPackageChangePanel.tsx');
const creditPurchaseDialog = read('src/components/portal/PortalCreditPurchaseDialog.tsx');
const paymentOrderHistory = read('src/components/portal/PortalPaymentOrderHistory.tsx');
const scaffold = read('src/components/backoffice/BackofficeScaffold.tsx');
const portalScaffold = read('src/components/portal/PortalScaffold.tsx');
const workspaceHeader = read('src/components/portal/PortalWorkspaceHeader.tsx');
const home = read('src/app/portal/page.tsx');
const siteRecord = read('src/app/portal/sites/[siteId]/page.tsx');
const support = read('src/app/portal/support/page.tsx');
const supportDetail = read('src/app/portal/support/[requestId]/page.tsx');
const usage = read('src/app/portal/usage/page.tsx');
const siteUsageDialog = read('src/components/portal/PortalSiteUsageDialog.tsx');
const modal = read('src/components/ui/Modal.tsx');

assert.match(account, /href="\/portal\/audit"/);
assert.doesNotMatch(account, /href="\/portal\/login"/);
assert.doesNotMatch(account, /PortalBreadcrumb/, 'Account top-level page must not show a Service breadcrumb');
assert.doesNotMatch(account, /portal\.account\.breadcrumb/);
assert.doesNotMatch(account, /portal\.account\.settings_eyebrow/);
assert.match(account, /function AccountPageFallback[\s\S]*t\('common\.loading'/);
assert.doesNotMatch(account, /Loading Account Center/);
assert.match(audit, /data-portal-account-deeplink="audit"/);
assert.doesNotMatch(audit, /portal\.audit\.records_title/);

assert.equal(existsSync(monitoringRedirectPath), false);
assert.equal(existsSync(sitesRedirectPath), false);
assert.match(siteServiceStatus, /portal\.monitoring\.recorded_errors/);
assert.match(siteServiceStatus, /portal\.monitoring\.recorded_errors_present/);
assert.match(siteServiceStatus, /errorCount > 0/, 'Explicit errors row gated on count > 0');
assert.match(siteServiceStatus, /data-portal-site="service-status-evidence"/);
assert.doesNotMatch(siteServiceStatus, /min-w-\[720px\]/);
assert.doesNotMatch(siteServiceStatus, /getPortalCustomerIssueTitle/);
assert.doesNotMatch(siteServiceStatus, /headerOwnsAttentionCategory/);
assert.match(siteServiceStatus, /data-portal-site="attention-focus"/, 'Primary attention lives inside #service-status');
assert.match(siteServiceStatus, /attention-cta/, 'Attention CTA must be a visible text control');
assert.match(siteServiceStatus, /btn btn-secondary btn-sm/, 'Attention / support CTAs use text buttons, not icon-only');
assert.match(siteServiceStatus, /portal\.site_attention_contact_support/);
assert.doesNotMatch(siteServiceStatus, /sm:justify-between/, 'Evidence rows must be left-aligned compact clusters');
assert.match(siteServiceStatus, /data-portal-site="view-plan"/);
assert.doesNotMatch(siteServiceStatus, /normal_summary|服务正常/);

assert.doesNotMatch(siteRecord, /max-w-\[(?:56|65|80)rem\]/, 'Site detail must inherit the shared 56rem shell band like home (no page-local width)');
assert.doesNotMatch(siteRecord, /data-portal-site="attention-focus"/, 'Site detail must not float attention between header and cards');
assert.doesNotMatch(siteRecord, /contextPanel=/);
assert.match(siteRecord, /titleAccessory=[\s\S]*metadata=/);
assert.doesNotMatch(siteRecord, /site_record_current_title|lg:grid-cols-2/);
assert.match(siteRecord, /PortalRowActions[\s\S]*portal\.site_other_actions/);
assert.match(siteRecord, /data-portal-site="other-actions"/);
assert.doesNotMatch(siteRecord, /<details>[\s\S]*portal\.site_other_actions/);
assert.doesNotMatch(siteRecord, /contactStatusLabel/);
assert.match(siteRecord, /getPortalSiteUrlDisplay/, 'Site detail metadata must use short URL display');
assert.match(siteRecord, /data-portal-site="rename"/, 'Site detail title row must expose rename');
assert.match(siteRecord, /PortalBreadcrumb/, 'Site detail shows a breadcrumb above the title');
assert.match(supportDetail, /PortalBreadcrumb/, 'Ticket detail keeps a Tickets / title breadcrumb');
assert.doesNotMatch(supportDetail, /PortalBreadcrumb[\s\S]*portal\.nav_service[\s\S]*portal\.support_requests_title/, 'Ticket detail must not nest under Service');
assert.doesNotMatch(audit, /PortalBreadcrumb[\s\S]*portal\.nav_service[\s\S]*portal\.account\.title/, 'Recent activity must not nest under Service');
assert.match(audit, /PortalBreadcrumb/, 'Recent activity keeps an Account / activity breadcrumb');
assert.match(audit, /PortalBreadcrumb[\s\S]*portal\.account\.title[\s\S]*href: '\/portal\/account'/, 'Recent activity trail starts at Account');
assert.match(supportDetail, /PortalBreadcrumb[\s\S]*portal\.support_requests_title[\s\S]*href: '\/portal\/support'/, 'Ticket detail trail starts at Tickets');
assert.match(siteRecord, /href:\s*'\/portal#sites'/, 'My sites crumb links to /portal#sites');
assert.match(siteRecord, /PortalActionIcon id="rename"/);
assert.match(
  siteRecord,
  /nativeEvent\.isComposing|[\s\S]*keyCode === 229/,
  'site rename Enter must ignore IME composition so CJK input is not interrupted'
);
assert.match(siteRecord, /updateSiteName/);
assert.match(siteRecord, /attention=\{[\s\S]*attentionAction/, 'Page passes attention props into service status');

assert.match(siteRecord, /isPortalPluginMissingAction|getPortalCustomerIssueDetail/, 'Site detail maps plugin_missing to customer detail copy');
assert.match(siteRecord, /secondaryAction:\s*attentionSecondaryAction/, 'plugin_missing keeps Recheck as secondary action');
assert.match(siteServiceStatus, /data-portal-site="attention-detail"/, 'Attention detail is visible, not tooltip-only');
assert.match(siteServiceStatus, /showServiceOperationRow = !attention/, 'Attention owns its status; do not render a duplicate service row');
assert.doesNotMatch(siteServiceStatus, /portal\.monitoring\.service_explained_above/, 'Do not replace the duplicate row with See note above');
assert.match(siteKnowledge, /hardUpdateFailure|softUpdateIssue/, 'Knowledge uses graded severity, not always Update failed');
assert.match(siteKnowledge, /portal\.vector_obs\.status_usable|portal\.vector_obs\.soft_update_note/);
assert.match(siteKnowledge, /data-portal-site="knowledge-help"/, 'Knowledge intro goes in ⓘ near title');
assert.match(siteKnowledge, /knowledge-last-updated-help|knowledge-soft-note-help/, 'Soft sync note (if any) goes in 最近更新 ⓘ');
assert.match(siteServiceStatus, /hasContent[\s\S]*return null/, 'Empty 服务状态 card must not render');

assert.match(siteKnowledge, /layout="grid"/, 'Knowledge metrics fill width via grid');
assert.match(siteKnowledge, /detailDisplay: 'hint'/);
assert.match(siteKnowledge, /data-portal-site="knowledge-refresh"/);
assert.doesNotMatch(siteKnowledge, /btn btn-secondary btn-sm[\s\S]*common\.refresh/, 'Knowledge refresh is icon-only');

assert.match(globals, /@media \(max-width: 639px\)[\s\S]*\.portal-shell \.input[\s\S]*font-size: 1rem/);
assert.match(globals, /\.portal-shell \.btn-primary[\s\S]*background: #0066cc[\s\S]*box-shadow: none/);
assert.match(globals, /\.portal-shell \.btn:active:not\(:disabled\)[\s\S]*scale\(0\.98\)/);
assert.match(globals, /\.portal-shell \.portal-commercial-dialog[\s\S]*border-radius: 18px/);
assert.match(layout, /bg-\[#f5f5f7\][\s\S]*portal-content[\s\S]*--portal-content-max-width/);
assert.match(layout, /import '\.\/portal\.css'/);
assert.match(portalCss, /--portal-content-max-width:\s*56rem/);
assert.match(portalCss, /--portal-header-min-height:\s*5rem/);
assert.match(portalCss, /--portal-row-min-height:\s*4rem/);
assert.match(portalCss, /--portal-btn-height:\s*2\.75rem/);
assert.doesNotMatch(layout, /radial-gradient/);
assert.match(scaffold, /variant === 'portal'[\s\S]*rounded-\[18px\][\s\S]*bg-white[\s\S]*shadow-none/);
assert.match(
  workspaceHeader,
  /hasHeaderAside[\s\S]*lg:grid-cols-\[minmax\(0,1fr\)_auto\][\s\S]*variant="header"/,
  'Portal page headers must enable dual-column only when aside content exists (no empty fr reserve)'
);
assert.match(
  workspaceHeader,
  /hasRenderableNode/,
  'Portal headers must treat null/empty aside slots as absent'
);
assert.doesNotMatch(
  workspaceHeader,
  /minmax\(22rem,0\.75fr\)/,
  'Portal headers must not reserve a fixed 22rem+ empty right column'
);
assert.match(
  portalScaffold,
  /variant\?: 'default' \| 'portal' \| 'header'[\s\S]*divide-y[\s\S]*md:divide-x/,
  'Portal header metrics must render as one compact summary rail instead of separate tall cards'
);
assert.match(
  portalScaffold,
  /portalMetricColumnsClassName|columnsClassName \?\? portalMetricColumnsClassName/,
  'Portal metric strips must adapt columns to item count instead of padding empty cells'
);
assert.match(
  portalScaffold,
  /function portalMetricColumnsClassName\(count: number\)/,
  'Portal metric column helper must compute from count'
);
assert.match(
  read('src/components/portal/PortalRowActions.tsx'),
  /export function PortalRowActions/,
  'PortalRowActions primitive must exist for compact row primary/secondary/overflow actions'
);
assert.match(
  read('src/components/portal/PortalStatusBadge.tsx'),
  /isPortalNormalStatus[\s\S]*return null/,
  'Portal status badges must hide normal/connected-ok states'
);
assert.match(
  read('src/components/portal/PortalPageState.tsx'),
  /export function PortalPageState/,
  'PortalPageState must cover loading/empty/error/ready without blank space'
);

for (const [name, source] of [
  ['home', home],
  ['account', account],
  ['billing', billing],
  ['support', support],
]) {
  assert.match(source, /<PortalWorkspaceHeader/, `${name} must use the shared Portal workspace header`);
}
assert.match(paymentOrderHistory, /role="tab"[\s\S]*inline-flex h-7[\s\S]*rounded-full/, 'PC payment status filters use compact pills');
assert.match(billing, /resolvePackageStatusDetail/);
assert.match(billing, /<PortalEntitlementUsage/);
assert.doesNotMatch(billing, /PortalBreadcrumb/, 'Package top-level page must not show a Service breadcrumb');
assert.doesNotMatch(billing, /portal\.billing\.breadcrumb/);
assert.match(billing, /metricsPlacement="title-end"/);
assert.match(billing, /data-portal-billing="attention"/);
assert.doesNotMatch(billing, /contextPanel=/);
assert.doesNotMatch(billing, /const paymentOrdersCard =/);
assert.match(billing, /PortalAccountCommercePanels[\s\S]*surface="billing"/);
assert.match(accountCommerce, /surface === 'billing'[\s\S]*id="package-options"/);
assert.match(accountCommerce, /paymentOrdersCard/);
assert.doesNotMatch(accountCommerce, /data-portal-account="package-summary"|data-portal-account="upgrade-package"/);
assert.match(accountCommerce, /activeCommercialDialog === 'package'[\s\S]*\{packageOptions\}/);
assert.match(accountCommerce, /<PortalCreditPurchaseDialog[\s\S]*onConfirm=\{handleCreateCreditPurchaseOrder\}/);
assert.match(accountCommerce, /activeCommercialDialog === 'trial'[\s\S]*\{trialOptions\}/);
assert.match(account, /PortalAccountCommercePanels/);
assert.match(packagePanel, /role="radiogroup"[\s\S]*aria-checked=\{selected\}[\s\S]*onConfirm/);
assert.match(creditPurchaseDialog, /canPay[\s\S]*onConfirm\(quantity\)/);
assert.match(packagePanel, /border-2 bg-white[\s\S]*focus-visible:ring-\[#0071e3\]/);
assert.match(accountCommerce, /size="3xl"\s+className="portal-commercial-dialog /, 'package change dialog must use the Modal 3xl size');
assert.doesNotMatch(accountCommerce + creditPurchaseDialog + siteUsageDialog, /portal-commercial-dialog max-w-|size="xl"\s+className="[^"]*max-w-/, 'portal dialogs must not override Modal width with className');
assert.match(modal, /'2xl': 'max-w-4xl'[\s\S]*'3xl': 'max-w-3xl'/, 'Modal must expose the formal site-usage size and the narrowed package size');
assert.match(siteUsageDialog, /size="2xl"/, 'site usage dialog must use the Modal 2xl size');
assert.match(paymentOrderHistory, /portal\.usage\.payment_order_credit_snapshot/);
assert.match(paymentOrderHistory, /portal\.usage\.payment_order_purchase_amount/);
assert.match(paymentOrderHistory, /<details[\s\S]*portal\.usage\.payment_orders_title[\s\S]*<\/details>/);
assert.match(paymentOrderHistory, /<details[\s\S]*\sopen\s+data-portal-account="payment-orders"/, 'Existing account payment orders remain visible initially');

assert.doesNotMatch(support, /<h2[^>]*>[\s\S]*portal\.support_request_list_title[\s\S]*<\/h2>/);
assert.doesNotMatch(support, /PortalBreadcrumb/, 'Tickets list top-level page must not show a Service breadcrumb');
assert.doesNotMatch(support, /data-portal-support="ticket-guide"[\s\S]*rounded-xl border border-slate-200\/80 bg-slate-50/);
assert.match(siteUsageDialog, /const creditEventPageSize = 20/);
assert.doesNotMatch(siteUsageDialog, /setCreditLedger\(bundle\.creditLedger\)/);
assert.match(usage, /router\.replace\(`\/portal\/billing/, 'legacy usage route must redirect into the package page');

assert.match(
  workspaceHeader,
  /data-portal-header-layout=\{hasHeaderAside \? 'split' : 'stack'\}/,
  'Portal workspace header must only split columns when a real context panel exists'
);
assert.match(
  workspaceHeader,
  /description \? <p className="mt-2 w-full max-w-none/,
  'Portal workspace header description must span content width (no max-w-2xl empty right)'
);

assert.match(
  portalScaffold,
  /layout\?: 'grid' \| 'rail'[\s\S]*data-portal-metrics="rail"/,
  'PortalMetricStrip must support a compact rail layout for home without changing grid pages'
);
assert.match(
  portalCss,
  /--portal-content-max-width:\s*56rem/,
  'Portal content max-width is the shared 56rem band (Spec §2); pages must not narrow or widen it locally'
);

console.log('portal_usability_closeout_contract: ok');


