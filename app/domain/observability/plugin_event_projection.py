"""Pure value and report helpers for plugin observability."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast


def _parse_datetime(value: object) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _optional_int(value: object) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(cast(Any, value))
    except (TypeError, ValueError):
        return None


def _rowcount(result: object) -> int:
    return _optional_int(getattr(result, "rowcount", 0)) or 0


def _is_safe_scalar(value: object) -> bool:
    return value is None or isinstance(value, str | int | float | bool)


def _format_datetime(value: object) -> str:
    if not isinstance(value, datetime):
        return ""
    normalized = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return normalized.isoformat().replace("+00:00", "Z")
