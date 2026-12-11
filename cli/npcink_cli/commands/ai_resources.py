from __future__ import annotations

from ..specs import CommandSpec

DOMAIN = "ai-resources"
SUMMARY = "AI resource status reads"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "status",
        "/admin/ai-resources",
        "AI resource status projection",
    ),
)
