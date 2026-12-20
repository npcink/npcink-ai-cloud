"""Expire terminal runtime evidence, separately from short-lived result cleanup."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, exists, or_, select, text
from sqlalchemy.orm import aliased

from app.core.db import begin_sqlite_write, get_session
from app.core.models import (
    MediaArtifact,
    MediaDerivativeBatchItem,
    MediaDerivativeJobMetric,
    ProviderBudgetClaim,
    ProviderCallRecord,
    RunRecord,
    SiteKnowledgeIndexJobMetric,
    SiteKnowledgeSearchMetric,
)

DETAIL_DAYS = 180


def cleanup_runtime_details(
    database_url: str,
    *,
    limit: int,
    now: datetime | None = None,
) -> dict[str, object]:
    if not 1 <= limit <= 1000:
        raise ValueError("runtime cleanup batch must be 1..1000")
    current = (now or datetime.now(UTC)).astimezone(UTC)
    cutoff = current - timedelta(days=DETAIL_DAYS)
    child = aliased(RunRecord)
    # Filter before limiting so an old asset or retry cannot starve the queue.
    candidates = (
        select(RunRecord.run_id)
        .where(
            RunRecord.status.in_(("succeeded", "failed", "canceled")),
            RunRecord.started_at < cutoff,
            RunRecord.finished_at < cutoff,
            RunRecord.callback_status.in_(("not_requested", "delivered", "failed")),
            RunRecord.callback_next_attempt_at.is_(None),
            or_(
                RunRecord.retention_expires_at.is_(None), RunRecord.retention_expires_at <= current
            ),
            ~exists().where(
                child.canonical_run_id == RunRecord.run_id, child.run_id != RunRecord.run_id
            ),
            ~exists().where(
                ProviderBudgetClaim.run_id == RunRecord.run_id,
                ProviderBudgetClaim.reconciled_at.is_(None),
            ),
            ~exists().where(
                ProviderCallRecord.run_id == RunRecord.run_id,
                ProviderCallRecord.created_at >= cutoff,
            ),
            *(
                ~exists().where(model.run_id == RunRecord.run_id)
                for model in (
                    MediaArtifact,
                    MediaDerivativeBatchItem,
                    MediaDerivativeJobMetric,
                    SiteKnowledgeIndexJobMetric,
                    SiteKnowledgeSearchMetric,
                )
            ),
        )
        .order_by(RunRecord.finished_at, RunRecord.run_id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    deleted_calls = 0
    with get_session(database_url) as session:
        begin_sqlite_write(session)
        if session.get_bind().dialect.name == "postgresql":
            session.execute(text("SET LOCAL statement_timeout='10s'"))
            session.execute(text("SET LOCAL lock_timeout='1s'"))
        ids = list(session.scalars(candidates))
        if ids:
            calls = session.execute(
                delete(ProviderCallRecord).where(
                    ProviderCallRecord.run_id.in_(ids),
                    ProviderCallRecord.created_at < cutoff,
                )
            )
            deleted_calls = int(getattr(calls, "rowcount", 0))
            parents = session.execute(delete(RunRecord).where(RunRecord.run_id.in_(ids)))
            if getattr(parents, "rowcount", 0) != len(ids):
                raise RuntimeError("runtime cleanup lost a selected run")
            session.commit()
    return {
        "retention_days": DETAIL_DAYS,
        "cutoff_at": cutoff.isoformat(),
        "deleted_runs": len(ids),
        "deleted_provider_calls": deleted_calls,
        "batch_full": len(ids) == limit,
    }
