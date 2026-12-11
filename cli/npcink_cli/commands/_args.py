from __future__ import annotations

from ..specs import ArgSpec

LIMIT = ArgSpec("limit", "int", help="maximum records")
SITE_ID = ArgSpec("site_id", help="site id filter")
RECENT_MINUTES = ArgSpec("recent_minutes", "int", help="recent window in minutes")
CAPABILITY = ArgSpec("capability", help="runtime capability filter")
SINCE = ArgSpec("since", help="RFC3339 lower bound")
