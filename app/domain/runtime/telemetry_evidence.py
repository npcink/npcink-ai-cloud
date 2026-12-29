"""Payload-free evidence states shared by diagnostic counts and run records."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.core.models import (
    CommercialDecisionEvent,
    ProviderCallRecord,
    RunRecord,
    RuntimeGuardEvent,
    SiteKnowledgeIndexJobMetric,
    SiteKnowledgeSearchMetric,
    UsageMeterEvent,
)
from app.core.security import REPLAY_SCOPE_PUBLIC_POST_SITE, RUNTIME_GUARD_SURFACE_PUBLIC
from app.domain.site_knowledge.contracts import (
    SITE_KNOWLEDGE_SEARCH_ABILITY,
    SITE_KNOWLEDGE_SYNC_ABILITY,
)

NON_AI_ZERO_CREDIT_EXECUTION_KINDS = frozenset({"media_upload"})
NON_AI_ABILITY_NAMES = frozenset({"npcink-cloud/site-knowledge-status"})
PENDING_PROVIDER_EVIDENCE_STATUSES = frozenset({"queued", "running"})


# Single-image success replaces the enqueue provider (media_processor) with
# media_derivative. This signature exempts provider evidence only, never meters.
_PILLOW_SUCCESS = {
    RunRecord.status: "succeeded",
    RunRecord.ability_name: "media_image_transform",
    RunRecord.execution_kind: "media_derivative",
    RunRecord.profile_id: "media.transform.worker",
    RunRecord.selected_provider_id: "media_derivative",
    RunRecord.selected_model_id: "pillow",
    RunRecord.selected_instance_id: "cloud-worker",
    RunRecord.fallback_used: False,
}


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


def _confirmed_index_cleanup_condition() -> ColumnElement[bool]:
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


def provider_evidence_exempt_condition() -> ColumnElement[bool]:
    # Nullable selection fields must not turn a negated gap filter into SQL UNKNOWN.
    pillow = and_(*(column == value for column, value in _PILLOW_SUCCESS.items())).is_(True)
    return or_(
        _confirmed_index_cleanup_condition(),
        and_(pillow, ~exists().where(ProviderCallRecord.run_id == RunRecord.run_id)),
    )


def observation_since(now: datetime, recent_minutes: int, since: datetime | None) -> datetime:
    lower = now - timedelta(minutes=max(1, recent_minutes))
    if since is None:
        return lower
    aware = since.replace(tzinfo=UTC) if since.tzinfo is None else since.astimezone(UTC)
    return min(now, max(lower, aware))


def provider_evidence_state(
    run: RunRecord, call_count: int, *, confirmed_exempt: bool = False
) -> str:
    if not requires_ai_evidence(run):
        return "not_required"
    if call_count:
        return "recorded"
    if confirmed_exempt or all(
        getattr(run, column.key) == value for column, value in _PILLOW_SUCCESS.items()
    ):
        return "not_required"
    if run.status in PENDING_PROVIDER_EVIDENCE_STATUSES:
        return "pending"
    if run.status == "failed":
        return "failed_without_call"
    if run.status == "canceled":
        return "canceled_without_call"
    return "missing"


def connector_quality_reason(run: RunRecord) -> str | None:
    """Never project arbitrary policy fields, even from legacy or malformed rows."""
    if run.status != "failed" or not isinstance(run.policy_json, dict):
        return None
    diagnostic = run.policy_json.get("runtime_diagnostics")
    if (
        not isinstance(diagnostic, dict)
        or diagnostic.get("contract_version") != "wordpress_ai_connector_quality.v1"
    ):
        return None
    reason = diagnostic.get("output_quality_reason")
    return (
        reason
        if isinstance(reason, str) and reason in ("output_incomplete", "normalized_text_empty")
        else None
    )


def admission_evidence(
    session: Session,
    *,
    since: datetime,
    until: datetime,
    site_id: str | None,
    capability: str | None,
) -> dict[str, object]:
    """Admission events have their own population, not a denominator of durable Runs."""
    if capability:
        return {"available": False, "reason": "capability_not_recorded"}

    def counts(rows: list[tuple[str, int]]) -> dict[str, object]:
        return {"by_code": dict(rows[:20]), "truncated": len(rows) > 20}

    decision = CommercialDecisionEvent
    query = select(decision.decision_code, func.count()).where(
        decision.request_kind == "execute",
        decision.decision == "deny",
        decision.created_at >= since,
        decision.created_at <= until,
    )
    if site_id:
        query = query.where(decision.site_id == site_id)
    denials = session.execute(
        query.group_by(decision.decision_code)
        .order_by(func.count().desc(), decision.decision_code)
        .limit(21)
    )
    result: dict[str, object] = {
        "available": True,
        "execute_denials": counts([(code, n) for code, n in denials]),
        "guard_site_scope_events": None,
    }
    # Site identifiers on failed authentication are claims, not verified ownership.
    # Count one scope only; do not combine the site/key/client fan-out.
    if not site_id:
        guard = RuntimeGuardEvent
        events = session.execute(
            select(guard.event_code, func.count())
            .where(
                guard.auth_surface == RUNTIME_GUARD_SURFACE_PUBLIC,
                guard.scope_kind == REPLAY_SCOPE_PUBLIC_POST_SITE,
                guard.method == "POST",
                guard.path == "/v1/runtime/execute",
                guard.created_at >= since,
                guard.created_at <= until,
            )
            .group_by(guard.event_code)
            .order_by(func.count().desc(), guard.event_code)
            .limit(21)
        )
        result["guard_site_scope_events"] = counts([(code, n) for code, n in events])
    return result


def search_result_counts(session: Session, runs: list[RunRecord]) -> dict[str, int]:
    """Only direct successful searches; no inferred zeros from missing evidence."""
    knowledge = [
        r.run_id
        for r in runs
        if r.status == "succeeded" and r.ability_name == SITE_KNOWLEDGE_SEARCH_ABILITY
    ]
    web = [r.run_id for r in runs if r.status == "succeeded" and r.execution_kind == "web_search"]
    counts: dict[str, int] = {}
    if knowledge:
        metric = SiteKnowledgeSearchMetric
        for key, count in session.execute(
            select(metric.run_id, metric.result_count)
            .join(
                RunRecord,
                and_(metric.run_id == RunRecord.run_id, metric.site_id == RunRecord.site_id),
            )
            .where(
                metric.run_id.in_(knowledge), metric.status == "succeeded", metric.result_count >= 0
            )
        ):
            counts[key] = count
    if web:
        meter = UsageMeterEvent
        seen: set[str] = set()
        for key, payload in session.execute(
            select(meter.run_id, meter.payload_json)
            .join(
                RunRecord,
                and_(meter.run_id == RunRecord.run_id, meter.site_id == RunRecord.site_id),
            )
            .where(
                meter.run_id.in_(web),
                meter.event_kind == "provider_call",
                meter.meter_key == "provider_calls",
            )
        ):
            if not key:
                continue
            if key in seen:
                counts.pop(key, None)
                continue
            seen.add(key)
            if not isinstance(payload, dict) or payload.get("source_type") == "deepseek_fetch":
                continue
            value = payload.get("result_count")
            if type(value) is int and value >= 0:
                counts[key] = value
    return counts


def cli_run_facts(
    run: RunRecord, timestamp: Callable[[datetime | None], str | None],
) -> dict[str, object]:
    """Stored lifecycle facts only; never project callback targets, policy or free text."""
    code = run.callback_last_error_code
    return {
        "execution_kind": run.execution_kind,
        "execution_pattern": run.execution_pattern,
        "execution_tier": run.execution_tier,
        "selected_instance_id": run.selected_instance_id or None,
        "worker_eligible_at": timestamp(run.worker_eligible_at),
        "processing_started_at": timestamp(run.processing_started_at),
        "cancel_requested_at": timestamp(run.cancel_requested_at),
        "canceled_at": timestamp(run.canceled_at),
        "callback_status": run.callback_status,
        "callback_attempt_count": run.callback_attempt_count,
        "callback_last_attempt_at": timestamp(run.callback_last_attempt_at),
        "callback_delivered_at": timestamp(run.callback_delivered_at),
        "callback_next_attempt_at": timestamp(run.callback_next_attempt_at),
        "callback_last_error_code": code if code in {
            "runtime.callback_delivery_failed", "runtime.callback_target_invalid",
            "runtime.callback_timeout", "runtime.callback_transport_error",
            "runtime.callback_config_invalid", "runtime.callback_dispatch_lease_recovered",
        } else None,
        "retention_expires_at": timestamp(run.retention_expires_at),
        "result_purged_at": timestamp(run.result_purged_at),
    }
