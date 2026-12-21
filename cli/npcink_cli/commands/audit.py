from __future__ import annotations

from ..specs import ArgSpec, CommandSpec
from ._args import LIMIT

DOMAIN = "audit"
SUMMARY = "Service audit metadata"

_EVENT_ARGS = (
    ArgSpec("event_id", "int", minimum=1, help="exact audit event id"),
    ArgSpec("site_id", help="site id filter"),
    ArgSpec("account_id", help="account id filter"),
    ArgSpec("event_kind", help="event kind filter"),
    ArgSpec("outcome", help="outcome filter"),
    ArgSpec(
        "run_id",
        help="Alias for --scope-kind runtime_run --scope-id ID. "
        "No matching audit event does not imply the run is absent.",
        conflicts=("scope_kind", "scope_id"),
        query_name="scope_id",
        fixed_query=(("scope_kind", "runtime_run"),),
    ),
    ArgSpec("scope_kind", help="scope kind filter"),
    ArgSpec("scope_id", help="scope id filter"),
    ArgSpec("created_from", help="RFC3339 lower bound with timezone"),
    ArgSpec("created_to", help="RFC3339 upper bound with timezone"),
    ArgSpec("limit", "int", help="maximum records (1-200)", minimum=1, maximum=200),
    ArgSpec("offset", "int", help="pagination offset", minimum=0, maximum=100000),
)

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "events",
        "/internal/service/audit-events",
        "List exact service audit events",
        _EVENT_ARGS,
    ),
    CommandSpec(
        "summary",
        "/internal/service/audit-events/summary",
        "Aggregated audit event counts",
        (
            ArgSpec("site_id", help="site id filter"),
            ArgSpec("account_id", help="account id filter"),
            ArgSpec(
                "window_minutes",
                "int",
                minimum=1,
                maximum=10080,
                help="audit window in minutes (1-10080)",
            ),
            LIMIT,
        ),
    ),
)
