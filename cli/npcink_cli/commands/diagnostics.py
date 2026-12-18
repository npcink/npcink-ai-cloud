from __future__ import annotations

from ..specs import ArgSpec, CommandSpec
from ._args import CAPABILITY, LIMIT, RECENT_MINUTES, SINCE, SITE_ID

DOMAIN = "diagnostics"
SUMMARY = "Runtime and feedback diagnostics"

MAX_WINDOW_DAYS = 90
_TELEMETRY_ARGS = (
    RECENT_MINUTES,
    LIMIT,
    SITE_ID,
    CAPABILITY,
    SINCE,
    ArgSpec(
        "from",
        help=f"RFC3339 with timezone; pair with --to (increasing, at most "
        f"{MAX_WINDOW_DAYS} days, no future); incompatible with --since or --recent-minutes",
        requires="to",
        conflicts=("since", "recent_minutes"),
        query_name="since",
    ),
    ArgSpec(
        "to", help="RFC3339 with timezone; requires --from", requires="from", query_name="until"
    ),
)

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
            ArgSpec(
                "issue_code",
                help="match affected runs for this runtime anomaly",
                choices=(
                    "hosted_model.failed_runs",
                    "hosted_model.provider_errors",
                    "hosted_model.provider_call_gap",
                    "hosted_model.unmetered_runs",
                ),
            ),
            ArgSpec(
                "evidence_scope",
                help="affected (default); context compares recorded calls for provider-call gaps",
                requires="issue_code",
                choices=("affected", "context"),
            ),
        ),
    ),
    CommandSpec(
        "feedback",
        "/admin/agent-feedback",
        "Aggregated Agent feedback quality evidence",
        (
            ArgSpec(
                "window_hours",
                "int",
                minimum=1,
                maximum=168,
                help="feedback window in hours (1-168; default 24)",
            ),
            SITE_ID,
        ),
    ),
)
