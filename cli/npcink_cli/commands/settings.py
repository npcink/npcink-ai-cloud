from __future__ import annotations

from ..specs import CommandSpec

DOMAIN = "settings"
SUMMARY = "Service settings reads"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "get",
        "/admin/service-settings",
        "Service settings with secret status only",
    ),
)
