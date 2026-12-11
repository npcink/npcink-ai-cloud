from __future__ import annotations

from ..specs import ArgSpec, CommandSpec

DOMAIN = "models"
SUMMARY = "Model reference reads"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "references",
        "/admin/model-references",
        "Read model reference catalog",
        (
            ArgSpec("q", help="free-text query"),
            ArgSpec("limit", "int", help="maximum records"),
        ),
    ),
)
