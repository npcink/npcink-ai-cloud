from __future__ import annotations

from datetime import UTC, datetime

from app.domain.observability.plugin_event_projection import (
    _format_datetime,
    _is_safe_scalar,
    _parse_datetime,
)


def test_datetime_projection_normalizes_utc_and_invalid_values() -> None:
    value = datetime(2026, 9, 9, 12, 34, tzinfo=UTC)
    assert _parse_datetime('2026-09-09T20:34:00+08:00') == value
    assert _format_datetime(value) == '2026-09-09T12:34:00Z'
    assert _parse_datetime('invalid') is None


def test_scalar_helpers_keep_telemetry_contract() -> None:
    assert _is_safe_scalar(None)
    assert _is_safe_scalar('ok')
    assert _is_safe_scalar(3)
    assert not _is_safe_scalar({'raw': 'payload'})
