from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.core.db import get_session, init_schema
from app.core.models import PluginObservabilityEvent
from app.domain.observability.plugin_events import (
    PluginObservabilityService,
)


def _db(tmp_path: Path) -> str:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'latency-health.sqlite3'}"
    init_schema(database_url)
    return database_url


def _add_event(
    database_url: str,
    *,
    dedupe: str,
    event_kind: str,
    latency_ms: int,
    status: str = "ok",
    received_at: datetime | None = None,
) -> None:
    now = received_at or datetime.now(UTC)
    with get_session(database_url) as session:
        session.add(
            PluginObservabilityEvent(
                dedupe_key=dedupe,
                site_id="site-latency-001",
                key_id="key_default",
                schema_version="2026-06-01",
                plugin_slug="npcink-cloud-addon",
                plugin_version="0.1.0",
                source="local",
                event_kind=event_kind,
                event_id=dedupe,
                status=status,
                latency_ms=latency_ms,
                captured_at=now,
                received_at=now,
            )
        )
        session.commit()


def test_sparse_reports_are_not_connection_health(tmp_path: Path) -> None:
    db = _db(tmp_path)
    service = PluginObservabilityService(db)
    now = datetime.now(UTC)
    for i, (kind, status) in enumerate(
        [
            ("expired", "error"),
            ("addon.monitoring.state_projected", "ok"),
            ("abilities.callback.failed", "failed"),
            ("addon.editor_assist.completed", "ok"),
        ]
    ):
        _add_event(
            db,
            dedupe=str(i),
            event_kind=kind,
            latency_ms=9000,
            status=status,
            received_at=now if i else now - timedelta(hours=25),
        )
        summary = service.get_summary(site_id="site-latency-001", now=now)
        assert set(summary) == {"contract_version", "generated_at", "window", "totals"}
        totals = summary["totals"]
        assert isinstance(totals, dict)
        assert set(totals) == {"events_total", "error_total", "last_seen_at"}
        assert totals["events_total"] == i
        assert totals["error_total"] == int(i >= 2)
        assert bool(totals["last_seen_at"]) == bool(i)
