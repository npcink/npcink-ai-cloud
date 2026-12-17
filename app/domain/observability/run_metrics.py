"""Shared display rules for media and site knowledge run statistics only."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def success_rate(total: int, failed: int) -> float:
    if total <= 0:
        return 0.0
    return round((total - failed) / total, 4)


def optional_avg(value: Any) -> int:
    if value is None:
        return 0
    return int(round(float(value)))


def p95(values: list[int]) -> int:
    clean_values = sorted(value for value in values if value >= 0)
    if not clean_values:
        return 0
    index = int((len(clean_values) - 1) * 0.95)
    return clean_values[index]


def to_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def format_datetime(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        normalized = to_utc(value)
        return normalized.isoformat().replace("+00:00", "Z") if normalized is not None else ""
    return str(value)


def error_summary(row: Any) -> dict[str, object]:
    return {
        "error_code": str(row[0] or ""),
        "count": int(row[1] or 0),
        "last_seen_at": format_datetime(row[2]),
    }
