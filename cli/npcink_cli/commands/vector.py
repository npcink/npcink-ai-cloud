from __future__ import annotations

from ..specs import ArgSpec, CommandSpec

DOMAIN = "vector"
SUMMARY = "Site knowledge vector reads"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "profile",
        "/admin/site-knowledge-vector-profile",
        "Site knowledge vector profile status",
        (ArgSpec("site_id", help="site id filter"),),
    ),
)
