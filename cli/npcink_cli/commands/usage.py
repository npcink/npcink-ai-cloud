from __future__ import annotations

from ..specs import CommandSpec
from ._args import CAPABILITY, LIMIT, RECENT_MINUTES, SINCE, SITE_ID, WINDOW

DOMAIN = "usage"
SUMMARY = "Usage and editorial quality"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "runtime",
        "/admin/runtime-telemetry",
        "Runtime usage telemetry",
        (RECENT_MINUTES, LIMIT, SITE_ID, CAPABILITY, SINCE),
    ),
    CommandSpec(
        "quality",
        "/admin/editor-assist-quality",
        "Editor assist quality evidence",
        (WINDOW, SITE_ID, LIMIT),
    ),
)
