from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import case, delete, func, select
from sqlalchemy.sql.elements import ColumnElement

from app.core.db import get_session
from app.core.models import (
    PluginObservabilityEvent,
)
from app.domain.observability.plugin_event_projection import (
    _format_datetime as _format_datetime_value,
)
from app.domain.observability.plugin_event_projection import (
    _is_safe_scalar as _is_safe_scalar_value,
)
from app.domain.observability.plugin_event_projection import (
    _optional_int as _optional_int_value,
)
from app.domain.observability.plugin_event_projection import (
    _parse_datetime as _parse_datetime_value,
)
from app.domain.observability.plugin_event_projection import (
    _rowcount as _rowcount_value,
)

ALLOWED_EVENT_FIELDS = {
    "schema_version",
    "plugin_slug",
    "plugin_version",
    "wordpress_ai_version",
    "source",
    "event_kind",
    "event_id",
    "emitted_at",
    "captured_at",
    "status",
    "status_detail",
    "error_code",
    "latency_ms",
    "ability_id",
    "proposal_id",
    "correlation_id",
    "adapter_request_id",
    "method",
    "route",
    "status_code",
    "mode",
    "deduplicated",
    "proposal_count",
    "blocked_count",
    "executed_count",
    "failed_count",
    "quality_contract",
    "quality_session_id",
    "generation_id",
    "task_key",
    "object_scope_hash",
    "actor_scope_hash",
    "outcome",
    "outcome_confidence",
    "evidence_type",
    "lifecycle_state",
    "save_kind",
    "time_to_outcome_bucket",
    "generation_sequence",
    "content_storage",
    "monitoring_state_contract",
    "monitoring_enabled",
}

MONITORING_STATE_CONTRACT_VERSION = "wordpress_monitoring_state.v1"
MONITORING_STATE_EVENT_KIND = "addon.monitoring.state_projected"
MONITORING_STATE_PLUGIN_SLUG = "npcink-cloud-addon"



type SQLAFilter = ColumnElement[bool]


class PluginObservabilityService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def ingest_events(
        self,
        *,
        site_id: str,
        key_id: str,
        events: list[dict[str, Any]],
        received_at: datetime | None = None,
    ) -> dict[str, object]:
        current_time = (received_at or datetime.now(UTC)).astimezone(UTC)
        normalized_events = [
            self._normalize_event(site_id=site_id, key_id=key_id, event=event) for event in events
        ]
        dedupe_keys = [event["dedupe_key"] for event in normalized_events]

        with get_session(self.database_url) as session:
            existing = set(
                session.scalars(
                    select(PluginObservabilityEvent.dedupe_key).where(
                        PluginObservabilityEvent.dedupe_key.in_(dedupe_keys)
                    )
                )
            )
            stored_count = 0
            for event in normalized_events:
                if event["dedupe_key"] in existing:
                    continue
                session.add(
                    PluginObservabilityEvent(
                        dedupe_key=str(event["dedupe_key"]),
                        site_id=site_id,
                        key_id=key_id or None,
                        schema_version=str(event.get("schema_version") or ""),
                        plugin_slug=str(event.get("plugin_slug") or ""),
                        plugin_version=str(event.get("plugin_version") or "") or None,
                        source=str(event.get("source") or "local"),
                        event_kind=str(event.get("event_kind") or ""),
                        event_id=str(event.get("event_id") or "") or None,
                        status=str(event.get("status") or "") or None,
                        status_detail=str(event.get("status_detail") or "") or None,
                        error_code=str(event.get("error_code") or "") or None,
                        latency_ms=self._optional_int(event.get("latency_ms")),
                        ability_id=str(event.get("ability_id") or "") or None,
                        proposal_id=str(event.get("proposal_id") or "") or None,
                        correlation_id=str(event.get("correlation_id") or "") or None,
                        adapter_request_id=str(event.get("adapter_request_id") or "") or None,
                        method=str(event.get("method") or "").upper() or None,
                        route=str(event.get("route") or "") or None,
                        status_code=self._optional_int(event.get("status_code")),
                        payload_json=self._payload_json(event),
                        emitted_at=self._parse_datetime(event.get("emitted_at")),
                        captured_at=self._parse_datetime(event.get("captured_at")),
                        received_at=current_time,
                    )
                )
                existing.add(str(event["dedupe_key"]))
                stored_count += 1
            session.commit()

        return {
            "accepted_count": len(normalized_events),
            "stored_count": stored_count,
            "duplicate_count": len(normalized_events) - stored_count,
            "received_at": current_time.isoformat().replace("+00:00", "Z"),
        }

    def get_summary(
        self,
        *,
        site_id: str,
        window_hours: int = 24,
        plugin_slug: str = "",
        now: datetime | None = None,
    ) -> dict[str, object]:
        current_time = (now or datetime.now(UTC)).astimezone(UTC)
        bounded_hours = min(168, max(1, int(window_hours or 24)))
        start_at = current_time - timedelta(hours=bounded_hours)

        with get_session(self.database_url) as session:
            base_conditions: list[SQLAFilter] = [
                PluginObservabilityEvent.site_id == site_id,
                PluginObservabilityEvent.received_at >= start_at,
                PluginObservabilityEvent.received_at <= current_time,
            ]
            if plugin_slug:
                base_conditions.append(PluginObservabilityEvent.plugin_slug == plugin_slug)

            totals_row = session.execute(
                select(
                    func.count(PluginObservabilityEvent.id),
                    func.sum(
                        case(
                            (PluginObservabilityEvent.status.in_(("error", "failed")), 1),
                            else_=0,
                        )
                    ),
                    func.max(PluginObservabilityEvent.received_at),
                ).where(*base_conditions)
            ).one()

        events, failures, last_seen = totals_row
        # A report is not an attempt: sampling cannot establish availability.
        return {
            "contract_version": "magick-plugin-observability-summary-v2",
            "generated_at": self._format_datetime(current_time),
            "window": {
                "hours": bounded_hours,
                "start_at": self._format_datetime(start_at),
                "end_at": self._format_datetime(current_time),
            },
            "totals": {
                "events_total": int(events),
                "error_total": int(failures or 0),
                "last_seen_at": self._format_datetime(last_seen),
            },
        }

    def cleanup_expired_events(
        self,
        *,
        retention_days: int = 180,
        now: datetime | None = None,
    ) -> dict[str, object]:
        current_time = (now or datetime.now(UTC)).astimezone(UTC)
        bounded_days = max(1, int(retention_days or 180))
        cutoff_at = current_time - timedelta(days=bounded_days)

        with get_session(self.database_url) as session:
            result = session.execute(
                delete(PluginObservabilityEvent).where(
                    PluginObservabilityEvent.received_at < cutoff_at
                )
            )
            session.commit()

        return {
            "purged_events": self._rowcount(result),
            "retention_days": bounded_days,
            "cutoff_at": self._format_datetime(cutoff_at),
        }

    def _parse_datetime(self, value: object) -> datetime | None:
        return _parse_datetime_value(value)

    def _optional_int(self, value: object) -> int | None:
        return _optional_int_value(value)

    def _rowcount(self, result: object) -> int:
        return _rowcount_value(result)

    def _is_safe_scalar(self, value: object) -> bool:
        return _is_safe_scalar_value(value)

    def _normalize_event(
        self,
        *,
        site_id: str,
        key_id: str,
        event: dict[str, Any],
    ) -> dict[str, Any]:
        normalized = {
            key: value
            for key, value in event.items()
            if key in ALLOWED_EVENT_FIELDS and self._is_safe_scalar(value)
        }
        event_id = str(normalized.get("event_id") or "")
        dedupe_fields = [
            site_id,
            key_id,
            str(normalized.get("plugin_slug") or ""),
            str(normalized.get("event_kind") or ""),
        ]
        if event_id:
            dedupe_fields.append(event_id)
        else:
            dedupe_fields.extend(
                [
                    str(normalized.get("emitted_at") or ""),
                    str(normalized.get("captured_at") or ""),
                    str(normalized.get("correlation_id") or ""),
                    str(normalized.get("adapter_request_id") or ""),
                ]
            )
        dedupe_source = "|".join(dedupe_fields)
        normalized["dedupe_key"] = hashlib.sha256(dedupe_source.encode("utf-8")).hexdigest()
        return normalized

    def _payload_json(self, event: dict[str, Any]) -> dict[str, object]:
        return {
            key: value
            for key, value in event.items()
            if key in ALLOWED_EVENT_FIELDS
            and key
            not in {
                "schema_version",
                "plugin_slug",
                "plugin_version",
                "source",
                "event_kind",
                "event_id",
                "emitted_at",
                "captured_at",
                "status",
                "status_detail",
                "error_code",
                "latency_ms",
                "ability_id",
                "proposal_id",
                "correlation_id",
                "adapter_request_id",
                "method",
                "route",
                "status_code",
            }
            and self._is_safe_scalar(value)
            and value not in ("", None)
        }









    def _format_datetime(self, value: object) -> str:
        return _format_datetime_value(value)
