from __future__ import annotations

from ..specs import ArgSpec, CommandSpec
from ._args import LIMIT, OFFSET

DOMAIN = "accounts"
SUMMARY = "Customer accounts"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "list",
        "/admin/accounts",
        "List customer accounts",
        (
            ArgSpec("q", help="free-text query"),
            ArgSpec("status", help="account status filter"),
            ArgSpec("expires_before", help="expiry upper bound"),
            ArgSpec("coverage_state", help="commercial coverage filter"),
            ArgSpec("package_kind", help="package kind filter"),
            ArgSpec("top_plan_id", help="top plan id filter"),
            ArgSpec("exclude_internal", "bool", help="exclude internal accounts"),
            ArgSpec("sort", help="created_at, display_name, or risk"),
            OFFSET,
            LIMIT,
        ),
    ),
    CommandSpec(
        "get",
        "/admin/accounts/{account_id}",
        "Account detail projection",
        (ArgSpec("account_id", required=True, help="account id"),),
    ),
    CommandSpec(
        "quota",
        "/admin/accounts/{account_id}/quota-summary",
        "Account quota summary",
        (ArgSpec("account_id", required=True, help="account id"),),
    ),
    CommandSpec(
        "credit-ledger",
        "/admin/accounts/{account_id}/credit-ledger",
        "Account credit ledger",
        (ArgSpec("account_id", required=True, help="account id"), LIMIT),
    ),
    CommandSpec(
        "subscription",
        "/admin/accounts/{account_id}/subscription",
        "Current account subscription",
        (ArgSpec("account_id", required=True, help="account id"),),
    ),
    CommandSpec(
        "payment-orders",
        "/admin/accounts/{account_id}/payment-orders",
        "Account payment orders",
        (ArgSpec("account_id", required=True, help="account id"), OFFSET, LIMIT),
    ),
)
