"""Postgres transaction locks shared by the pilot's batch and single-image workers."""

from datetime import datetime

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.db import build_postgres_advisory_lock_material
from app.core.models import MediaDerivativeBatchItem, RunRecord
from app.domain.media_derivatives.batch_contract import BATCH_KIND


def lock_media_admission(session: Session, site_id: str) -> None:
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": build_postgres_advisory_lock_material("media-admission", site_id)},
    )


def try_lock_media_execution(session: Session, site_id: str) -> bool:
    return bool(
        session.scalar(
            text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": build_postgres_advisory_lock_material("media-execution", site_id)},
        )
    )


def count_active_batch_items(session: Session, site_id: str, now: datetime) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(MediaDerivativeBatchItem)
            .join(RunRecord, RunRecord.run_id == MediaDerivativeBatchItem.run_id)
            .where(
                RunRecord.site_id == site_id,
                RunRecord.execution_kind == BATCH_KIND,
                RunRecord.status == "running",
                MediaDerivativeBatchItem.status == "running",
                MediaDerivativeBatchItem.lease_until > now,
            )
        )
        or 0
    )


def count_queued_batch_items(session: Session, site_id: str) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(MediaDerivativeBatchItem)
            .join(RunRecord, RunRecord.run_id == MediaDerivativeBatchItem.run_id)
            .where(
                RunRecord.site_id == site_id,
                RunRecord.execution_kind == BATCH_KIND,
                RunRecord.status.in_(("queued", "running")),
                MediaDerivativeBatchItem.status == "queued",
            )
        )
        or 0
    )
