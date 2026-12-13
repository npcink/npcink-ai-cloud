from __future__ import annotations

from ..specs import ArgSpec, CommandSpec
from ._args import CAPABILITY, LIMIT, RECENT_MINUTES, SINCE, SITE_ID

DOMAIN = "diagnostics"
SUMMARY = "Runtime diagnostics"

_TELEMETRY_ARGS = (RECENT_MINUTES, LIMIT, SITE_ID, CAPABILITY, SINCE)

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "runtime",
        "/admin/runtime-telemetry",
        "Runtime telemetry diagnostics",
        _TELEMETRY_ARGS,
    ),
    CommandSpec(
        "runs",
        "/admin/runtime-telemetry/runs",
        "Runtime telemetry runs",
        (
            *_TELEMETRY_ARGS,
            ArgSpec("run_id", help="exact run ID (requires --site-id)", requires="site_id"),
        ),
    ),
)
