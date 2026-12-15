"""Payload-free evidence states shared by diagnostic counts and run records."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.core.models import RunRecord, SiteKnowledgeIndexJobMetric, UsageMeterEvent
from app.domain.site_knowledge.contracts import SITE_KNOWLEDGE_SYNC_ABILITY

NON_AI_ZERO_CREDIT_EXECUTION_KINDS = frozenset({"media_upload"})
NON_AI_ABILITY_NAMES = frozenset({"npcink-cloud/site-knowledge-status"})
PENDING_PROVIDER_EVIDENCE_STATUSES = frozenset({"queued", "running"})


def capability_condition(capability: str) -> ColumnElement[bool]:
    return or_(
        RunRecord.ability_family == capability,
        RunRecord.ability_name == capability,
        RunRecord.profile_id == capability,
    )


def observed_runs(
    *, since: datetime, until: datetime, site_id: str | None, capability: str | None,
) -> ColumnElement[bool]:
    conditions = [RunRecord.started_at >= since, RunRecord.started_at <= until]
    if site_id:
        conditions.append(RunRecord.site_id == site_id)
    if capability:
        conditions.append(capability_condition(capability))
    return and_(*conditions)


def metered_runs(session: Session, run_ids: list[str]) -> set[str]:
    """All matched associations count, regardless of the event display window."""
    ids = session.scalars(
        select(UsageMeterEvent.run_id).where(UsageMeterEvent.run_id.in_(run_ids)).distinct()
    )
    return {run_id for run_id in ids if run_id}


def requires_ai_evidence(run: RunRecord) -> bool:
    return (
        run.execution_kind not in NON_AI_ZERO_CREDIT_EXECUTION_KINDS
        and run.ability_name not in NON_AI_ABILITY_NAMES
    )


def ai_evidence_condition() -> ColumnElement[bool]:
    return and_(
        RunRecord.execution_kind.not_in(NON_AI_ZERO_CREDIT_EXECUTION_KINDS),
        RunRecord.ability_name.not_in(NON_AI_ABILITY_NAMES),
    )


def confirmed_index_cleanup_condition() -> ColumnElement[bool]:
    """Use durable index metrics, not purgable run payloads, to confirm cleanup."""
    return and_(
        RunRecord.ability_name == SITE_KNOWLEDGE_SYNC_ABILITY,
        RunRecord.status == "succeeded",
        exists().where(
            SiteKnowledgeIndexJobMetric.run_id == RunRecord.run_id,
            SiteKnowledgeIndexJobMetric.site_id == RunRecord.site_id,
            SiteKnowledgeIndexJobMetric.status == "succeeded",
            SiteKnowledgeIndexJobMetric.sync_mode == "delete",
            SiteKnowledgeIndexJobMetric.indexed_documents == 0,
            SiteKnowledgeIndexJobMetric.indexed_chunks == 0,
        ),
    )


def observation_since(now: datetime, recent_minutes: int, since: datetime | None) -> datetime:
    lower = now - timedelta(minutes=max(1, recent_minutes))
    if since is None:
        return lower
    aware = since.replace(tzinfo=UTC) if since.tzinfo is None else since.astimezone(UTC)
    return min(now, max(lower, aware))


def provider_evidence_state(
    run: RunRecord, call_count: int, *, confirmed_index_cleanup: bool = False
) -> str:
    if not requires_ai_evidence(run):
        return "not_required"
    if call_count:
        return "recorded"
    if confirmed_index_cleanup:
        return "not_required"
    if run.status in PENDING_PROVIDER_EVIDENCE_STATUSES:
        return "pending"
    if run.status == "failed":
        return "failed_without_call"
    if run.status == "canceled":
        return "canceled_without_call"
    return "missing"
