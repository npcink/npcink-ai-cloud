from __future__ import annotations

from ..specs import ArgSpec, CommandSpec

DOMAIN = "advisor"
SUMMARY = "Read-only operations advisor projections"

_SITE = ArgSpec("site_id", help="site id filter (required by routing/site-diagnostics)")
_SCOPE = ArgSpec("scope", help="advisor scope")
_LIMIT = ArgSpec("limit", kind="int", help="maximum records")

_OPS_SUMMARY_ARGS = (
    _SCOPE,
    _SITE,
    ArgSpec("draft_kind", help="draft kind"),
    ArgSpec("recent_minutes", kind="int", help="runtime window in minutes"),
    ArgSpec("usage_window_days", kind="int", help="usage window in days"),
    ArgSpec("audit_window_minutes", kind="int", help="audit window in minutes"),
)

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "runtime",
        "/advisor/runtime",
        "Runtime advisor projection",
        (
            _SITE,
            ArgSpec("recent_minutes", kind="int", help="runtime window in minutes"),
        ),
    ),
    CommandSpec(
        "commercial",
        "/advisor/commercial",
        "Commercial advisor projection",
        (
            ArgSpec("usage_window_days", kind="int", help="usage window in days"),
            ArgSpec("audit_window_minutes", kind="int", help="audit window in minutes"),
        ),
    ),
    CommandSpec(
        "routing",
        "/advisor/routing",
        "Routing review candidates",
        (_SITE, _LIMIT),
    ),
    CommandSpec(
        "site-diagnostics",
        "/advisor/site-diagnostics",
        "Site diagnostics advisor projection",
        (
            _SITE,
            ArgSpec("window_hours", kind="int", help="diagnostic window in hours"),
        ),
    ),
    CommandSpec(
        "operations",
        "/advisor/operations",
        "Operations attention items",
        (
            _SITE,
            ArgSpec("usage_window_days", kind="int", help="usage window in days"),
            ArgSpec("audit_window_minutes", kind="int", help="audit window in minutes"),
        ),
    ),
    CommandSpec(
        "ops-summary",
        "/advisor/ops-summary",
        "On-call operations summary",
        _OPS_SUMMARY_ARGS,
    ),
    CommandSpec(
        "ops-summary-preview",
        "/advisor/ops-summary-preview",
        "On-call operations summary preview",
        _OPS_SUMMARY_ARGS,
    ),
    CommandSpec(
        "ops-summary-history",
        "/advisor/ops-summary-history",
        "On-call operations summary history",
        (_SITE, _SCOPE, _LIMIT),
    ),
    CommandSpec(
        "ops-summary-value",
        "/advisor/ops-summary-value",
        "On-call operations value metrics",
        (
            _SITE,
            _SCOPE,
            ArgSpec("window_days", kind="int", help="value window in days"),
            _LIMIT,
        ),
    ),
)
