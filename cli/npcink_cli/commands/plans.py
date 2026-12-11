from __future__ import annotations

from ..specs import ArgSpec, CommandSpec

DOMAIN = "plans"
SUMMARY = "Plan catalog reads"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec("list", "/admin/plans", "List plan catalog"),
    CommandSpec(
        "get",
        "/admin/plans/{plan_id}",
        "Plan detail with versions",
        (ArgSpec("plan_id", required=True, help="plan id"),),
    ),
)
