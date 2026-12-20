# Payment Gateway Contract v1

Status: active

This contract defines the boundary between Npcink AI Cloud payment orders and
external payment providers.

The code truth is `app/domain/commercial/payment_gateways.py`.

## Boundary

The gateway layer owns provider-specific order creation, payment callback
verification, refund creation, refund query/reconciliation, and refund callback
verification.

The commercial service still owns:

- payment order persistence;
- subscription activation;
- purchased credit grants;
- refund adjustments;
- audit events;
- credit ledger writes.

For a credit purchase, the service also owns the remaining paid-credit grant.
The payment order is sale truth, the grant is spendable-balance truth, and the
credit ledger is immutable usage/evidence truth. Runtime quota must not treat a
positive ledger entry by itself as usable headroom.

Do not let Alipay, WeChat Pay, SDK callback payloads, or signing details leak
into credit ledger or entitlement logic.

## Provider Contract

Every provider must implement:

- `create_order(request)`: returns `external_order_no`, optional `checkout_url`,
  and provider metadata.
- `verify_payment_callback(payload)`: returns normalized order number, trade
  number, event id, amount, status, and occurred time.
- `create_refund(request)`: returns `external_refund_no` and provider metadata.
- `query_refund(request)`: queries the same stable external refund number and
  returns `succeeded` only after the provider response is signed, matched to the
  original order, stable refund number, exact amount, and `REFUND_SUCCESS`
  status; unsupported, delayed, malformed or rejected
  queries return `unknown`.
- `verify_refund_callback(payload)`: returns normalized refund number, provider
  refund number, event id, amount, status, and occurred time.

Supported provider keys are:

- `alipay`
- `wechat_pay`
- `manual`

`wechat` and `wxpay` are accepted aliases for `wechat_pay`.

## Current Provider Mode

Providers run in simulated mode by default.

Alipay can run in real page-pay mode only when the operator saves the
`payment_alipay` service setting through the Cloud Admin service settings
surface. App id, RSA private key, Alipay RSA public key, gateway URL, notify
URL, and return URL are stored in Cloud runtime storage; private/public key
material is saved in the encrypted service-setting secret store and is not
read from deployment environment variables. Real Alipay mode signs
`alipay.trade.page.pay` orders with RSA2 and verifies asynchronous notify
callbacks before any payment order is marked paid.

The configured Alipay browser return endpoint redirects with HTTP 303 to
`/portal/account?payment_return=alipay&out_trade_no=…&trade_status=…#payment-orders`.
The account payment-order section polls the canonical order and refreshes the
session, account entitlements, and order history. Terminal results remove the
return query and stay at `/portal/account#payment-orders`. Legacy Portal billing
return links redirect to this account section; package upgrades remain on the
Package page. Browser return fields never settle an order or grant entitlement.

Deployment environment variables are not a payment gateway configuration
source. If `payment_alipay` is missing, disabled, incomplete, or fails key
validation, public Alipay callbacks must fail closed and checkout orders must
not depend on stale `.env` values.

WeChat Pay remains simulated/reserved in this phase.

Real provider integration must stay behind this contract. It must not change
the payment order, credit grant, subscription, entitlement, or credit ledger
state machine.

Real Alipay refunds use `alipay.trade.refund` with a stable
`out_request_no`. Cloud verifies the signed synchronous response, payment
order number, and refund amount before recording provider success or changing
entitlement. A timeout or malformed response is an unknown result, not a
failed refund: the same stable refund number must be reconciled before any
retry. Verification uses the exact response-object text in the gateway JSON,
including whitespace and escapes; duplicate keys are rejected. A success must
include the matching order number and a finite, positive, exact refund amount.
Only a verified explicit business rejection is failed; missing/invalid signatures,
missing fields, mismatches, transport failures, and system errors remain unknown.
A late gateway error cannot downgrade an already confirmed success.

`requested` and `unknown` refunds are reconciled by the bounded
`payment_refund_reconciliation` `ops_cadence` task. It queries
`alipay.trade.fastpay.refund.query` with the persisted `out_request_no`, uses
exponential backoff (5 minutes up to 6 hours), and stops after the configured
attempt limit (default five). Exhaustion keeps the refund `unknown` and requires
manual review. Due-time, lease and attempt limits are filtered before the SQL
batch limit so exhausted rows cannot starve later refunds. The worker interval,
batch size and maximum attempts are configured by
`NPCINK_CLOUD_PAYMENT_REFUND_RECONCILIATION_INTERVAL_SECONDS` (default 300, minimum 60),
`NPCINK_CLOUD_PAYMENT_REFUND_RECONCILIATION_BATCH_SIZE` (default 25, 1–100), and
`NPCINK_CLOUD_PAYMENT_REFUND_RECONCILIATION_MAX_ATTEMPTS` (default 5, 1–20).
The task never calls `create_refund` and never downgrades a
callback or query success; a concurrent success wins when the state row is
locked.

Purchased credit grants with requested or unknown refunds are unavailable to runtime
admission and consumption. Consumption locks the grants, then rechecks refund
state in a separate statement; refund requests lock the same grant before checking
prior consumption. A confirmed failure releases the freeze; success atomically
reverses the grant. Partial pending refunds conservatively freeze the whole grant
until their outcome is known. No database transaction spans gateway HTTP IO.

Provider timestamps without an explicit offset must be interpreted in the
provider's documented business timezone. Alipay `gmt_*` values are interpreted
as Asia/Shanghai and normalized to UTC before persistence.

## Customer-facing Payment Subjects

New payment orders use a stable provider-facing subject that is separate from
editable internal catalog labels. The current Alipay-facing convention is:

- `Npcink AI Cloud 购买 10,000 AI 积分` for a 10,000-credit order; use the
  actual [snapshot quantity](../app/domain/commercial/payment_subjects.py) for each purchase;
- `Npcink AI Cloud Plus 月度套餐` and the equivalent paid-tier descriptor for
  monthly subscription orders.

The same subject snapshot must be sent to the payment provider and persisted on
the Cloud payment order. Existing orders keep their original subject and are
not rewritten when this convention or an internal catalog label changes.

## Portal Order History

The Portal payment-order list is a filtered customer view, not the accounting
retention source. It supports `all`, `pending`, `paid`, and `closed` status
groups with independent pagination and server-computed counts.

Account-shaped Portal payment routes are compatibility paths scoped to the
caller's selected, principal-bound site. They must not list, resolve, or cancel
a payment order for another or formerly bound site. New Portal subscription and
credit purchase orders record that selected `site_id`; an older site-less account
order is not exposed merely because the caller has account membership.

Canceled and expired unpaid orders remain visible to the customer for 7 days.
After that window they are hidden from Portal list responses, but the database
record, payment evidence, audit trail, subscription relationship, and admin
history are not deleted. Paid and refunded orders are not subject to this
7-day customer-visibility cutoff.

## Return-page Reconciliation

The browser return URL is not payment evidence. Portal resolves
`GET /portal/v1/account/payment-orders/{order_id}` for the exact internal order
and may poll while it remains pending. Only the persisted, verified order state
may produce a success message or trigger refreshed entitlement and quota data.

Payment timeliness is determined by the verified provider payment timestamp,
not callback delivery time. A payment completed inside the 30-minute checkout
window remains valid when its verified callback arrives late. Customer-canceled
orders and payments completed after the checkout deadline remain closed.

Provider notifications identify their subject only through the verified
provider order number and the persisted Cloud payment order. Extra callback
fields that resemble `account_id`, `site_id`, or `principal_id` are untrusted
payload data and cannot select or rewrite ownership.

## Package Price and Cost Budget

Paid package versions expose two deliberately separate values:

- sales price in CNY, used to synchronize the customer-facing standard offer
  and snapshotted into new payment orders;
- model cost budget in USD, used as an internal provider-cost guardrail for one
  package period.

Changing either value does not rewrite existing payment-order snapshots.
