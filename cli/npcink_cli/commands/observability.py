from __future__ import annotations

from ..specs import ArgSpec, CommandSpec
from ._args import LIMIT, SITE_ID, WINDOW

DOMAIN = "observability"
SUMMARY = "Plugin, media, and vector observability"

_PLUGIN_ARGS = (WINDOW, ArgSpec("plugin", help="plugin filter"), SITE_ID, LIMIT)
_PIPELINE_ARGS = (WINDOW, SITE_ID, LIMIT)

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "plugin",
        "/admin/plugin-observability",
        "Plugin observability summary",
        _PLUGIN_ARGS,
    ),
    CommandSpec(
        "plugin-history",
        "/admin/plugin-observability/history",
        "Plugin observability history",
        _PLUGIN_ARGS,
    ),
    CommandSpec(
        "media",
        "/admin/media-observability",
        "Media processing observability",
        _PIPELINE_ARGS,
    ),
    CommandSpec(
        "vector",
        "/admin/vector-observability",
        "Vector index observability",
        _PIPELINE_ARGS,
    ),
)
