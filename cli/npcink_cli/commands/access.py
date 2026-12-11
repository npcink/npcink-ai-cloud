from __future__ import annotations

from ..specs import ArgSpec, CommandSpec
from ._args import LIMIT

DOMAIN = "access"
SUMMARY = "Portal access principals"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "list",
        "/admin/portal-users",
        "List portal access principals",
        (ArgSpec("q", help="free-text query"), LIMIT),
    ),
    CommandSpec(
        "audit",
        "/admin/portal-users/{principal_id}/audit",
        "Principal access audit",
        (
            ArgSpec("principal_id", required=True, help="principal id"),
            LIMIT,
        ),
    ),
)
