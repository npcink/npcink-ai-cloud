"""Allowlisted operational facts; no arbitrary model, columns, payloads or network calls."""

import math
import re
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import Select, and_, case, select

from app.core.db import get_session
from app.core.models import (
    HealthSnapshot,
    MediaDerivativeJobMetric,
    PluginObservabilityEvent,
    ProviderCallRecord,
    RunRecord,
    SiteKnowledgeIndexJobMetric,
    SiteKnowledgeSearchMetric,
    UsageMeterEvent,
)
from app.domain.media_derivatives.contracts import (
    ALLOWED_SOURCE_MEDIA_TYPES,
    ALLOWED_TARGET_FORMATS,
)
from app.domain.site_knowledge.contracts import ALLOWED_SEARCH_INTENTS

EventDataset = Literal[
    "meters", "provider-calls", "plugins", "health", "knowledge-index", "knowledge-search", "media"
]
# Only operational quantities, not balances, currency, feedback, or commercial payloads.
METER_KEYS = ("runs", "provider_calls", "tokens_in", "tokens_out", "tokens_total")


def _projection(dataset: EventDataset) -> tuple[Select[Any], Any, Any, Any]:
    """Statement, stable numeric key, time axis, optional authenticated site column."""
    if dataset == "health":
        h = HealthSnapshot
        return (
            select(h.id, h.provider_id, h.instance_id, h.status, h.measured_at),
            h.id,
            h.measured_at,
            None,
        )
    if dataset == "plugins":
        p = PluginObservabilityEvent
        query: Select[Any] = (
            select(
                p.id,
                p.site_id,
                p.plugin_slug,
                p.plugin_version,
                p.event_kind,
                p.status,
                p.error_code,
                p.latency_ms,
                p.source,
                p.method,
                p.status_code,
                p.emitted_at,
                p.captured_at,
                p.received_at,
                case((p.ability_id == RunRecord.ability_name, RunRecord.ability_name)).label(
                    "ability_id"
                ),
                case(
                    (
                        and_(
                            p.plugin_slug == "npcink-abilities-toolkit",
                            p.source == "local",
                            p.event_kind == "abilities.callback.failed",
                            p.status.in_(("error", "failed")),
                            p.correlation_id.is_(None),
                        ),
                        p.ability_id,
                    )
                ).label("_local_ability"),
                RunRecord.run_id,
            )
            .outerjoin(
                RunRecord,
                and_(
                    RunRecord.run_id == p.correlation_id,
                    RunRecord.site_id == p.site_id,
                ),
            )
            .where(
                p.event_kind != "validation.technical_monitoring_only",
                ~p.event_kind.startswith("addon.editor_assist.", autoescape=True),
            )
        )
        return query, p.id, p.received_at, p.site_id
    if dataset == "provider-calls":
        c = ProviderCallRecord
        query = select(
            c.id,
            c.created_at,
            RunRecord.site_id,
            c.run_id,
            c.provider_id,
            c.instance_id,
            c.model_id,
            c.latency_ms,
            c.tokens_in,
            c.tokens_out,
            c.retry_count,
            c.fallback_used,
            c.error_code,
        ).join(RunRecord, RunRecord.run_id == c.run_id)
        return query, c.id, c.created_at, RunRecord.site_id
    if dataset == "meters":
        m = UsageMeterEvent
        query = (
            select(
                m.id,
                m.created_at,
                m.site_id,
                RunRecord.run_id,
                ProviderCallRecord.id.label("provider_call_id"),
                m.event_kind,
                m.meter_key,
                m.quantity,
            )
            .outerjoin(
                RunRecord, and_(RunRecord.run_id == m.run_id, RunRecord.site_id == m.site_id)
            )
            .outerjoin(
                ProviderCallRecord,
                and_(
                    ProviderCallRecord.id == m.provider_call_id,
                    ProviderCallRecord.run_id == RunRecord.run_id,
                ),
            )
            .where(m.meter_key.in_(METER_KEYS), m.event_kind.in_(("run", "provider_call")))
        )
        return query, m.id, m.created_at, m.site_id
    if dataset == "knowledge-index":
        i = SiteKnowledgeIndexJobMetric
        query = select(
            i.id,
            i.created_at,
            i.site_id,
            RunRecord.run_id,
            i.status,
            i.error_code,
            i.accepted_documents,
            i.indexed_documents,
            i.indexed_chunks,
            i.failed_documents,
            i.deleted_entries,
            i.sync_mode,
            i.embedding_provider,
            i.embedding_model,
            i.embedding_dimensions,
            i.vector_backend,
            i.duration_ms,
            i.finished_at,
        ).outerjoin(RunRecord, and_(RunRecord.run_id == i.run_id, RunRecord.site_id == i.site_id))
        return query, i.id, i.created_at, i.site_id
    if dataset == "knowledge-search":
        s = SiteKnowledgeSearchMetric
        query = select(
            s.id,
            s.created_at,
            s.site_id,
            RunRecord.run_id,
            s.status,
            s.error_code,
            s.intent,
            s.result_count,
            s.no_hit,
            s.query_chars,
            s.max_results,
            s.top1_score,
            s.avg_score,
            s.embedding_provider,
            s.embedding_model,
            s.embedding_dimensions,
            s.vector_backend,
            s.latency_ms,
            s.finished_at,
        ).outerjoin(RunRecord, and_(RunRecord.run_id == s.run_id, RunRecord.site_id == s.site_id))
        return query, s.id, s.created_at, s.site_id
    if dataset == "media":
        j = MediaDerivativeJobMetric
        query = select(
            j.id,
            j.created_at,
            j.site_id,
            RunRecord.run_id,
            j.status,
            j.error_code,
            j.target_format,
            j.output_format,
            j.source_media_type,
            j.source_bytes,
            j.output_bytes,
            j.source_width,
            j.source_height,
            j.output_width,
            j.output_height,
            j.compression_ratio,
            j.queue_wait_ms,
            j.processing_duration_ms,
            j.total_duration_ms,
            j.watermark_applied,
            j.warnings_count,
            j.artifact_expires_at,
            j.finished_at,
        ).outerjoin(RunRecord, and_(RunRecord.run_id == j.run_id, RunRecord.site_id == j.site_id))
        return query, j.id, j.created_at, j.site_id
    raise ValueError("unsupported event dataset")


# Failed requests can persist unvalidated input even in typed metric columns.
_EVENT_VALUES = {
    "source": {"local", "cloud"},
    "method": {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"},
    "sync_mode": {"refresh", "delete"},
    "intent": ALLOWED_SEARCH_INTENTS,
    "embedding_provider": {"deterministic", "siliconflow"},
    "vector_backend": {"postgres_json", "zilliz_cloud", "milvus", "local"},
    "source_media_type": ALLOWED_SOURCE_MEDIA_TYPES,
    "target_format": ALLOWED_TARGET_FORMATS,
    "output_format": ALLOWED_TARGET_FORMATS - {"original"},
}


def _safe_row(row: dict[str, Any]) -> dict[str, Any]:
    for key, value in row.items():
        if isinstance(value, datetime):
            row[key] = (
                value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
            ).isoformat()
        elif key in _EVENT_VALUES:
            if value not in _EVENT_VALUES[key]:
                row[key] = None
        elif key == "status_code":
            if not isinstance(value, int) or not 100 <= value <= 599:
                row[key] = None
        elif key in ("embedding_model", "ability_id") and isinstance(value, str):
            # Allow one namespace, not URLs, paths or query strings.
            if len(value) > 191 or not re.fullmatch(
                r"[A-Za-z0-9_-][A-Za-z0-9._-]*(?:/[A-Za-z0-9_-][A-Za-z0-9._-]*)?", value
            ):
                row[key] = None
        elif key in (
            "plugin_slug",
            "plugin_version",
            "event_kind",
            "error_code",
            "status",
        ) and isinstance(value, str):
            if not re.fullmatch(r"[A-Za-z0-9._:+-]{1,128}", value):
                row[key] = None
        elif (
            key in ("top1_score", "avg_score", "compression_ratio")
            and isinstance(value, float)
            and not math.isfinite(value)
        ):
            row[key] = None
    if "no_hit" in row:
        # The writer stores placeholder zeros even when no score exists.
        if row["status"] != "succeeded":
            row["no_hit"] = row["result_count"] = None
        if not row["result_count"] or row["no_hit"]:
            row["top1_score"] = row["avg_score"] = None
    return row


def event_page(
    database_url: str,
    *,
    dataset: EventDataset,
    since: datetime,
    until: datetime,
    site_id: str | None,
    after_id: int,
    limit: int,
    run_id: str | None = None,
) -> dict[str, object]:
    query, key, clock, site = _projection(dataset)
    if site_id is not None:
        if site is None or not site_id.strip():
            raise ValueError("invalid site filter")
        query = query.where(site == site_id)
    if run_id is not None:
        if site_id is None or not run_id.strip():
            raise ValueError("invalid run filter")
        # Only a verified same-site join counts, never a raw client correlation ID.
        query = query.where(RunRecord.run_id == run_id)
    # Descending IDs exclude concurrent inserts on later pages. Late commits and
    # retention can still change membership: never present this as an MVCC snapshot.
    if after_id:
        query = query.where(key < after_id)
    query = query.where(clock >= since, clock <= until).order_by(key.desc()).limit(limit + 1)
    with get_session(database_url) as session:
        rows = session.execute(query).mappings().all()
    # Compare unverified names only within this site and page. Never export the
    # name, a persistent fingerprint, or a link to a Cloud run for these reports.
    groups: dict[tuple[str, str], int] = {}
    items = []
    for result in rows[:limit]:
        row = dict(result)
        local = row.pop("_local_ability", None)
        if local and local.strip():
            row["local_ability_page_group"] = groups.setdefault((row["site_id"], local), row["id"])
        items.append(_safe_row(row))
    more = len(rows) > limit
    return {
        "dataset": dataset,
        "window": {"since": since.isoformat(), "until": until.isoformat()},
        "site_id": site_id,
        "run_id": run_id,
        "after_id": after_id,
        "limit": limit,
        "items": items,
        "has_more": more,
        "next_after_id": items[-1]["id"] if more else None,
        "order": "id_desc",
        "snapshot": False,
        "retained_only": True,
        "generated_at": datetime.now(UTC).isoformat(),
    }
