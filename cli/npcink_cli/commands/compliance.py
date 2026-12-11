from __future__ import annotations

from ..specs import CommandSpec

DOMAIN = "compliance"
SUMMARY = "Site compliance reads"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "get",
        "/admin/site-compliance",
        "Site compliance draft and published projection",
    ),
)
