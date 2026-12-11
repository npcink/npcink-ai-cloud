from __future__ import annotations

from ..specs import ArgSpec, CommandSpec

DOMAIN = "overview"
SUMMARY = "Operator overview"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "",
        "/admin/overview",
        "Operational overview and readiness summary",
        (
            ArgSpec("usage_window_days", "int", help="usage window in days (1-90)"),
            ArgSpec("audit_window_minutes", "int", help="audit window in minutes"),
            ArgSpec("runtime_recent_minutes", "int", help="runtime window in minutes"),
            ArgSpec(
                "hosted_model_recent_minutes",
                "int",
                help="hosted model window in minutes",
            ),
        ),
    ),
)
