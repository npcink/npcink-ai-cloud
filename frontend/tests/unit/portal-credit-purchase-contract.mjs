import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const read = (path) => readFileSync(fromFrontendRoot(path), 'utf8');
const billingSource = read('src/app/portal/billing/page.tsx');
const accountCommerceSource = read('src/components/portal/PortalAccountCommercePanels.tsx');
const dialogSource = read('src/components/portal/PortalCreditPurchaseDialog.tsx');
const clientSource = read('src/lib/portal-client.ts');

assert.match(accountCommerceSource, /<PortalCreditPurchaseDialog[\s\S]*onConfirm=\{handleCreateCreditPurchaseOrder\}/);
assert.doesNotMatch(billingSource, /<PortalCreditPurchaseDialog/);
assert.match(clientSource, /account\/credit-orders'[\s\S]*ai_credits: quantity, provider/);
assert.doesNotMatch(clientSource, /pack_id|credit-packs/);
assert.match(dialogSource, /portal\.credits\.terms/);
assert.match(dialogSource, /quantity \/ 100\)\.toFixed\(2\)/);
assert.match(dialogSource, /disabled=\{!canPay\}/);
