from __future__ import annotations

from ..specs import ArgSpec, CommandSpec

DOMAIN = "overview"
SUMMARY = "Operator overview"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "",
        "/internal/admin/v1/overview",
        "Operational overview and readiness summary",
        (
            ArgSpec(
                "usage_window_days",
                "int",
                minimum=1,
                maximum=90,
                help="usage window in days (1-90)",
            ),
            ArgSpec(
                "audit_window_minutes",
                "int",
                minimum=1,
                maximum=10080,
                help="audit window in minutes",
            ),
            ArgSpec(
                "runtime_recent_minutes",
                "int",
                minimum=1,
                maximum=1440,
                help="runtime window in minutes",
            ),
            ArgSpec(
                "hosted_model_recent_minutes",
                "int",
                minimum=1,
                maximum=10080,
                help="hosted model window in minutes",
            ),
        ),
    ),
)
