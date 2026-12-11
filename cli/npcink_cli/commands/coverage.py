from __future__ import annotations

from ..specs import CommandSpec
from ._args import LIMIT, OFFSET

DOMAIN = "coverage"
SUMMARY = "Service status work queue"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "queue",
        "/admin/coverage-work-queue",
        "Service status work queue",
        (OFFSET, LIMIT),
    ),
)
