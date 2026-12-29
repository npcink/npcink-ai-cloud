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
        f"{MAX_WINDOW_DAYS} days within the last 180 days, no future); "
        "incompatible with --since or --recent-minutes",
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
        "/internal/admin/v1/runtime-telemetry",
        "Runtime telemetry diagnostics",
        (
            *_TELEMETRY_ARGS,
            ArgSpec(
                "history_days",
                "int",
                minimum=1,
                maximum=270,
                help="global completed UTC days (1-270); exclusive; gaps are unknown",
                conflicts=tuple(arg.name for arg in _TELEMETRY_ARGS),
            ),
        ),
    ),
    CommandSpec(
        "runs",
        "/internal/admin/v1/runtime-telemetry/runs",
        "Runtime telemetry runs",
        (
            *_TELEMETRY_ARGS,
            ArgSpec(
                "before",
                requires="from",
                conflicts=("run_id",),
                help="next_before from prior page; repeat same --from/--to and filters",
            ),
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
        "events",
        "/internal/admin/v1/diagnostic-events",
        "Retained operational rows, newest ID first; repeat same filters with next_after_id",
        (
            ArgSpec(
                "dataset",
                choices=(
                    "meters",
                    "provider-calls",
                    "plugins",
                    "health",
                    "knowledge-index",
                    "knowledge-search",
                    "media",
                ),
                mandatory=True,
                help="technical meters only; health is global; plugin time is receipt time",
            ),
            ArgSpec(
                "from",
                query_name="since",
                mandatory=True,
                help="RFC3339 with zone, last 180 days; max span 90 days",
            ),
            ArgSpec("to", query_name="until", mandatory=True, help="inclusive RFC3339 with zone"),
            SITE_ID,
            ArgSpec(
                "run_id",
                requires="site_id",
                help="verified same-site run only; excludes unlinked rows; not for health",
            ),
            LIMIT,
            ArgSpec(
                "after_id",
                "int",
                minimum=1,
                maximum=2147483647,
                help="next_after_id from previous page, same dataset, site, run and time range",
            ),
        ),
    ),
    CommandSpec(
        "feedback",
        "/internal/admin/v1/agent-feedback",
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
