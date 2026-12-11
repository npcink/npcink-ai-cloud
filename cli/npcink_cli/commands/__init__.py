from __future__ import annotations

from ..specs import CommandModule
from . import advisor, audit, diagnostics, overview

DOMAINS: tuple[CommandModule, ...] = (overview, diagnostics, audit, advisor)
