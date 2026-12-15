"""Response checks after buffering. Result links are not authorization to fetch."""
from __future__ import annotations

from urllib.parse import urlsplit

import httpx


def response_too_large(response: httpx.Response, *, max_bytes: int) -> bool:
    content_length = response.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > max_bytes:
                return True
        except ValueError:
            pass
    return len(response.content) > max_bytes


def provider_result_url(value: object) -> str:
    url = str(value or "").strip()
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return url
