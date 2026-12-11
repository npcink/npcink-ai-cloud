from __future__ import annotations

from ..specs import ArgSpec, CommandSpec
from ._args import LIMIT, RECENT_MINUTES, SITE_ID, WINDOW

DOMAIN = "media"
SUMMARY = "Audio jobs and image source metrics"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "audio-jobs",
        "/admin/audio-jobs/recent",
        "Recent audio jobs, or one run with --run-id",
        (
            ArgSpec("run_id", help="exact audio run id"),
            RECENT_MINUTES,
            LIMIT,
        ),
        alternate_path="/admin/audio-jobs/{run_id}",
        alternate_when="run_id",
    ),
    CommandSpec(
        "image-source-metrics",
        "/admin/image-source-metrics",
        "Image source metrics",
        (WINDOW, SITE_ID, LIMIT),
    ),
)
