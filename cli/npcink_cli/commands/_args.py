from __future__ import annotations

from ..specs import ArgSpec

LIMIT = ArgSpec("limit", "int", help="maximum records (1-100)", minimum=1, maximum=100)
SITE_ID = ArgSpec("site_id", help="site id filter")
RECENT_MINUTES = ArgSpec(
    "recent_minutes", "int", help="recent window in minutes", minimum=1, maximum=129600
)
CAPABILITY = ArgSpec("capability", help="runtime capability filter")
SINCE = ArgSpec(
    "since",
    help="RFC3339 lower bound within --recent-minutes (default 60); use --from/--to for history",
)
