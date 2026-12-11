from __future__ import annotations

from ..specs import ArgSpec, CommandSpec

DOMAIN = "runtime-profiles"
SUMMARY = "Hosted runtime profile reads"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "list",
        "/admin/runtime-profiles",
        "List hosted runtime profiles",
    ),
    CommandSpec(
        "probes",
        "/admin/runtime-profiles/capability-probes/summary",
        "Capability probe summary",
        (
            ArgSpec("window_minutes", "int", help="probe window in minutes"),
            ArgSpec("limit", "int", help="maximum records"),
        ),
    ),
)
