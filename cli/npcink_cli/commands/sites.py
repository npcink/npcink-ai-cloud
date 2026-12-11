from __future__ import annotations

from ..specs import ArgSpec, CommandSpec
from ._args import LIMIT, OFFSET

DOMAIN = "sites"
SUMMARY = "Customer sites"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "list",
        "/admin/sites",
        "List sites",
        (
            ArgSpec("q", help="free-text query"),
            ArgSpec("status", help="site status filter"),
            OFFSET,
            LIMIT,
        ),
    ),
    CommandSpec(
        "get",
        "/admin/sites/{site_id}",
        "Site detail projection",
        (ArgSpec("site_id", required=True, help="site id"),),
    ),
)
