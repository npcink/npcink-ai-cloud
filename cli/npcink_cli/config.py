from __future__ import annotations

import os
from collections.abc import Mapping
from urllib.parse import urlsplit

from .errors import EXIT_USAGE, CliError

BASE_URL_ENV = "NPCINK_CLOUD_API_BASE_URL"


def resolve_base_url(
    value: str = "",
    *,
    environ: Mapping[str, str] | None = None,
) -> str:
    environment = os.environ if environ is None else environ
    raw = str(value or environment.get(BASE_URL_ENV, "")).strip()
    if not raw:
        raise CliError(
            EXIT_USAGE,
            "cli.base_url_missing",
            f"pass --base-url or set {BASE_URL_ENV}",
        )
    parsed = urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise CliError(
            EXIT_USAGE,
            "cli.base_url_invalid",
            "base URL must be an absolute http(s) URL",
        )
    if parsed.query or parsed.fragment:
        raise CliError(
            EXIT_USAGE,
            "cli.base_url_invalid",
            "base URL must not include a query string or fragment",
        )
    return raw.rstrip("/")
