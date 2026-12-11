from __future__ import annotations

from ..specs import ArgSpec, CommandSpec

DOMAIN = "providers"
SUMMARY = "Provider connection reads"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec("list", "/admin/provider-connections", "List provider connections"),
    CommandSpec(
        "preflight",
        "/admin/provider-connections/{connection_id}/delete-preflight",
        "Provider deletion impact preview",
        (ArgSpec("connection_id", required=True, help="provider connection id"),),
    ),
)
