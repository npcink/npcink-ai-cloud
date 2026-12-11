from __future__ import annotations

from ..specs import ArgSpec, CommandSpec
from ._args import LIMIT, OFFSET

DOMAIN = "subscriptions"
SUMMARY = "Subscription lifecycle reads"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "list",
        "/admin/subscriptions",
        "List subscriptions",
        (
            ArgSpec("status", help="subscription status filter"),
            ArgSpec("q", help="free-text query"),
            OFFSET,
            LIMIT,
        ),
    ),
    CommandSpec(
        "get",
        "/admin/subscriptions/{subscription_id}",
        "Subscription detail",
        (ArgSpec("subscription_id", required=True, help="subscription id"),),
    ),
)
