from __future__ import annotations

from ..specs import ArgSpec, CommandSpec

DOMAIN = "economics"
SUMMARY = "Unit economics reads"

_MONTH = ArgSpec("month", help="YYYY-MM month")

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "usage",
        "/admin/economics/usage-by-family",
        "Usage by capability family",
        (_MONTH,),
    ),
    CommandSpec(
        "revenue",
        "/admin/economics/revenue",
        "Revenue for the month",
        (_MONTH,),
    ),
)
