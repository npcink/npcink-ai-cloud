from __future__ import annotations

from ..specs import ArgSpec, CommandSpec
from ._args import SITE_ID, WINDOW

DOMAIN = "advisor"
SUMMARY = "Read-only operations advisor"

_ADVISOR_ARGS = (SITE_ID, WINDOW)

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec("runtime", "/advisor/runtime", "Runtime advisor", _ADVISOR_ARGS),
    CommandSpec("commercial", "/advisor/commercial", "Commercial advisor", _ADVISOR_ARGS),
    CommandSpec("routing", "/advisor/routing", "Routing review candidates", _ADVISOR_ARGS),
    CommandSpec(
        "site-diagnostics",
        "/advisor/site-diagnostics",
        "Site diagnostics advisor",
        _ADVISOR_ARGS,
    ),
    CommandSpec("operations", "/advisor/operations", "Operations attention items", _ADVISOR_ARGS),
    CommandSpec(
        "ops-summary",
        "/advisor/ops-summary",
        "On-call operations summary",
        (
            ArgSpec(
                "view",
                help="preview, history, or value",
                choices=("preview", "history", "value"),
            ),
        ),
        alternate_path="/advisor/ops-summary-{view}",
        alternate_when="view",
    ),
)
