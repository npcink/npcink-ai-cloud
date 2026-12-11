from __future__ import annotations

from ..specs import CommandModule
from . import audit, diagnostics, overview

DOMAINS: tuple[CommandModule, ...] = (overview, diagnostics, audit)
