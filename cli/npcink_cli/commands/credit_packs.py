from __future__ import annotations

from ..specs import CommandSpec

DOMAIN = "credit-packs"
SUMMARY = "Credit pack catalog reads"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec("list", "/admin/credit-packs", "List credit pack catalog"),
)
