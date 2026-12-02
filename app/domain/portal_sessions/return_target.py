"""Shared Portal OAuth return-target rules for state issuance and callbacks."""

from __future__ import annotations

from posixpath import normpath
from urllib.parse import quote, unquote, urlsplit, urlunsplit

_PORTAL_ROOT = "/portal"
_MAX_RETURN_TARGET_LENGTH = 255


def _has_control(value: str) -> bool:
    return any(ord(char) < 32 or ord(char) == 127 for char in value)


def sanitize_portal_return_to(value: str) -> str:
    """Return only a canonical path within the Portal, with safe query and fragment."""
    raw = value.strip()
    if (
        not raw.startswith("/")
        or raw.startswith("//")
        or "://" in raw
        or "\\" in raw
        or len(raw) > _MAX_RETURN_TARGET_LENGTH
        or _has_control(raw)
    ):
        return _PORTAL_ROOT

    parsed = urlsplit(raw)
    if parsed.scheme or parsed.netloc:
        return _PORTAL_ROOT

    # Decode just the path for validation. Never allow a decoded delimiter to
    # turn back into query/fragment syntax or leave escapes for another layer.
    decoded = parsed.path
    try:
        for _ in range(4):
            if "%" not in decoded:
                break
            next_decoded = unquote(decoded, errors="strict")
            if next_decoded == decoded:
                break
            decoded = next_decoded
    except UnicodeError:
        return _PORTAL_ROOT
    if (
        decoded.startswith("//")
        or any(char in decoded for char in "%\\?#")
        or _has_control(decoded)
    ):
        return _PORTAL_ROOT

    path = normpath(decoded)
    if path != _PORTAL_ROOT and not path.startswith(f"{_PORTAL_ROOT}/"):
        return _PORTAL_ROOT
    canonical_path = quote(path, safe="/:@!$&'()*+,;=-._~")
    target = urlunsplit(("", "", canonical_path, parsed.query, parsed.fragment))
    return target if len(target) <= _MAX_RETURN_TARGET_LENGTH else _PORTAL_ROOT
