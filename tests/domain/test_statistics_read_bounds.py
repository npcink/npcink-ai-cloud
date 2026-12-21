from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.core.db import dispose_engine, get_session, init_schema
from app.core.models import (
    CatalogInstance,
    CatalogModel,
    CatalogProvider,
    HealthSnapshot,
    ProviderCallRecord,
    RunRecord,
    Site,
)
from app.domain.catalog.service import CatalogService
from app.domain.health.scoring import assess_instance_health

NOW = datetime(2026, 11, 12, 8, tzinfo=UTC)


def _database_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'read-bounds.sqlite3'}"


@pytest.fixture
def statistics_database(tmp_path: Path):
    database_url = _database_url(tmp_path)
    init_schema(database_url)
    with get_session(database_url) as session:
        session.add(CatalogProvider(provider_id="p", display_name="P", adapter_type="fake"))
        session.flush()
        session.add(
            CatalogModel(
                model_id="m",
                provider_id="p",
                family="text",
                feature="text",
                status="active",
                revision="test",
            )
        )
        session.flush()
        for instance_id in ("a", "b", "empty"):
            session.add(
                CatalogInstance(
                    instance_id=instance_id,
                    model_id="m",
                    provider_id="p",
                    endpoint_variant="default",
                    region="test",
                )
            )
        session.add_all([Site(site_id="alpha", name="Alpha"), Site(site_id="beta", name="Beta")])
        session.flush()
        for run_id, site_id in (
            ("first", "alpha"),
            ("second", "alpha"),
            ("historical", "alpha"),
            ("other", "beta"),
        ):
            session.add(
                RunRecord(
                    run_id=run_id,
                    site_id=site_id,
                    ability_name="test/edit",
                    channel="openapi",
                    execution_kind="text",
                    profile_id="text.test",
                    trace_id=run_id,
                    status="succeeded",
                    started_at=NOW - timedelta(days=5),
                    policy_json={"preset_id": run_id},
                    result_json={"large": "x" * 65536},
                    execution_input_ciphertext="unused" * 1000,
                )
            )
        session.commit()
    try:
        yield database_url
    finally:
        dispose_engine(database_url)


def _call(
    at: datetime, *, run_id: str = "first", instance_id: str = "a", error_code: str | None = None
) -> ProviderCallRecord:
    return ProviderCallRecord(
        run_id=run_id,
        provider_id="p",
        model_id="m",
        instance_id=instance_id,
        region="test",
        latency_ms=2000 if error_code else 80,
        error_code=error_code,
        created_at=at,
    )


def test_health_scan_loads_only_its_inclusive_24_hour_window(statistics_database, monkeypatch):
    database_url = statistics_database
    lower = NOW - timedelta(hours=24)
    calls = [
        _call(lower),
        _call(NOW, error_code="provider.timeout"),
        _call(
            NOW - timedelta(minutes=1),
            instance_id="b",
            error_code="provider.output_quality_rejected",
        ),
        *[_call(lower - timedelta(microseconds=1)) for _ in range(150)],
        _call(NOW + timedelta(microseconds=1)),
    ]
    expected = {
        instance_id: assess_instance_health(
            [call for call in calls if call.instance_id == instance_id], now=NOW
        )
        for instance_id in ("a", "b", "empty")
    }
    with get_session(database_url) as session:
        session.add_all(calls)
        session.commit()

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr("app.domain.catalog.service.datetime", FixedDatetime)
    loaded = []

    def track_load(session, instance):
        if isinstance(instance, ProviderCallRecord):
            loaded.append(instance.id)

    event.listen(Session, "loaded_as_persistent", track_load)
    try:
        result = CatalogService(database_url, providers={}).scan_provider_health()
    finally:
        event.remove(Session, "loaded_as_persistent", track_load)
    with get_session(database_url) as session:
        snapshots = list(session.scalars(select(HealthSnapshot)))
    assert result["scanned_count"] == 3
    assert {row.instance_id: (row.status, row.reason) for row in snapshots} == {
        key: (value.status, value.reason) for key, value in expected.items()
    }
    assert len(loaded) == 3, "Health scans must not materialize old or future call history"
