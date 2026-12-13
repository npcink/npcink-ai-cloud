from __future__ import annotations

import os
from collections.abc import Mapping
from ipaddress import ip_address
from urllib.parse import urlsplit

from .errors import EXIT_USAGE, CliError

BASE_URL_ENV = "NPCINK_CLOUD_API_BASE_URL"
DEFAULT_BASE_URL = "http://127.0.0.1:18010"


def is_loopback_host(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host or "").is_loopback
    except ValueError:
        return False


def resolve_base_url(
    value: str = "",
    *,
    environ: Mapping[str, str] | None = None,
) -> str:
    environment = os.environ if environ is None else environ
    raw = str(value or environment.get(BASE_URL_ENV, "")).strip() or DEFAULT_BASE_URL
    try:
        parsed = urlsplit(raw)
        host = parsed.hostname
        _ = parsed.port
    except ValueError:
        parsed = None
        host = None
    if (
        parsed is None
        or parsed.scheme not in {"http", "https"}
        or not host
        or parsed.username is not None
        or parsed.query
        or parsed.fragment
        or any(c.isspace() or not c.isprintable() or c in '\"\\' for c in raw)
    ):
        raise CliError(EXIT_USAGE, "cli.base_url_invalid", "invalid Cloud API URL")
    return raw.rstrip("/")
