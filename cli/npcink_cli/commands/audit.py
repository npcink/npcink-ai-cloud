from __future__ import annotations

from ..specs import ArgSpec, CommandSpec

DOMAIN = "audit"
SUMMARY = "Service audit evidence"

_AUDIT_ARGS = (
    ArgSpec("event_id", "int", help="exact audit event id"),
    ArgSpec("site_id", help="site id filter"),
    ArgSpec("account_id", help="account id filter"),
    ArgSpec("event_kind", help="event kind filter"),
    ArgSpec("outcome", help="outcome filter"),
    ArgSpec("scope_kind", help="scope kind filter"),
    ArgSpec("scope_id", help="scope id filter"),
    ArgSpec("created_from", help="RFC3339 lower bound with timezone"),
    ArgSpec("created_to", help="RFC3339 upper bound with timezone"),
    ArgSpec("limit", "int", help="maximum records (<=200)"),
    ArgSpec("offset", "int", help="pagination offset"),
    ArgSpec("include_payload", "bool", help="include stored payload evidence"),
)

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "events",
        "/audit-events",
        "List exact service audit events",
        _AUDIT_ARGS,
    ),
    CommandSpec(
        "summary",
        "/audit-events/summary",
        "Aggregated audit event counts",
        _AUDIT_ARGS,
    ),
)
