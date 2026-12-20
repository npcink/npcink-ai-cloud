from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.core.db import get_session
from app.core.models import (
    MediaArtifact,
    ProviderBudgetClaim,
    ProviderCallRecord,
    RunRecord,
    UsageMeterEvent,
)
from app.domain.runtime.detail_retention import cleanup_runtime_details
from tests.api import test_media_observability_admin as media

SITE = "site-media-001"


def _call(key: str, when: datetime) -> ProviderCallRecord:
    return ProviderCallRecord(
        run_id=key,
        provider_id="fixture",
        model_id="model",
        instance_id="fixture",
        region="test",
        latency_ms=3,
        created_at=when,
    )


def test_runtime_batch_respects_cutoff_and_live_dependencies(tmp_path: Path) -> None:
    db, _ = media._build_client(tmp_path)
    media._seed_media_metrics(db)
    now = datetime.now(UTC) + timedelta(days=182)
    cutoff = now - timedelta(days=180)
    old = cutoff - timedelta(days=1)
    with get_session(db) as session:
        for key in (
            "a",
            "b",
            "boundary",
            "recent_call",
            "callback",
            "budget",
            "parent",
            "retry",
            "active",
            "ttl",
        ):
            run = media._run_record(key, SITE, status="succeeded", now=old)
            if key == "boundary":
                run.finished_at = cutoff
            if key == "callback":
                run.callback_status = "pending"
            if key == "active":
                run.status = "running"
            if key == "retry":
                run.canonical_run_id = "parent"
                run.finished_at = now
            if key == "ttl":
                run.retention_expires_at = now + timedelta(hours=1)
            if key == "b":
                run.status = "failed"
            session.add(run)
        session.flush()
        session.add_all(
            [
                _call("a", old),
                _call("a", old),
                _call("recent_call", old),
                _call("recent_call", cutoff),
                _call("run-media-001", old),
            ]
        )
        session.add(
            ProviderBudgetClaim(
                claim_id="test",
                dispatch_key="test",
                scope_key="test",
                run_id="budget",
                provider_id="fixture",
                account_class="test",
                period_kind="day",
                unit="CNY",
            )
        )
        session.add(
            UsageMeterEvent(
                run_id="a", site_id=SITE, event_kind="meter", meter_key="runs", dedupe_key="test"
            )
        )
        session.commit()
    first = cleanup_runtime_details(db, limit=1, now=now)
    assert (
        first["batch_full"] and first["deleted_runs"] == 1 and first["deleted_provider_calls"] == 2
    )
    second = cleanup_runtime_details(db, limit=10, now=now)
    assert second["deleted_runs"] == 1 and not second["batch_full"]
    assert cleanup_runtime_details(db, limit=10, now=now)["deleted_runs"] == 0
    with get_session(db) as session:
        assert set(session.scalars(select(RunRecord.run_id))) == {
            "run-media-001",
            "run-media-002",
            "run-media-003",
            "boundary",
            "recent_call",
            "callback",
            "budget",
            "parent",
            "retry",
            "active",
            "ttl",
        }
        assert session.get(MediaArtifact, "art-media-001")
        assert session.scalar(select(UsageMeterEvent.run_id)) == "a"
        assert sorted(session.scalars(select(ProviderCallRecord.run_id))) == [
            "recent_call",
            "recent_call",
            "run-media-001",
        ]


def test_parent_delete_failure_rolls_back_calls(tmp_path: Path) -> None:
    db, _ = media._build_client(tmp_path)
    old = datetime.now(UTC) - timedelta(days=181)
    with get_session(db) as session:
        session.add(media._run_record("old", SITE, status="canceled", now=old))
        session.flush()
        session.add(_call("old", old))
        session.execute(
            text(
                "CREATE TRIGGER stop_delete BEFORE DELETE ON run_records "
                "BEGIN SELECT RAISE(ABORT, 'blocked'); END"
            )
        )
        session.commit()
    with pytest.raises(IntegrityError):
        cleanup_runtime_details(db, limit=100)
    with get_session(db) as session:
        assert session.get(RunRecord, "old") is not None
        assert session.scalar(select(ProviderCallRecord.run_id)) == "old"
