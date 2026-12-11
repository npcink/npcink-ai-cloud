from __future__ import annotations

from ..specs import CommandSpec
from ._args import LIMIT, SITE_ID, WINDOW

DOMAIN = "feedback"
SUMMARY = "Agent feedback quality"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "agent",
        "/admin/agent-feedback",
        "Agent feedback quality evidence",
        (WINDOW, SITE_ID, LIMIT),
    ),
    CommandSpec(
        "workflow-metadata",
        "/admin/agent-workflow-metadata",
        "Agent workflow metadata",
    ),
)
