from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.core.config import Settings, get_settings
from app.core.db import require_database_connection, worker_database_connection_retries
from app.core.logging import configure_logging, get_logger
from app.core.worker_shutdown import idle_wait, stop_requested, worker_signals
from app.domain.commercial.service import CommercialService, ServiceAuditContext
from app.domain.customer_journey.service import CustomerJourneyService
from app.domain.observability.editor_assist_quality import EditorAssistQualityService
from app.domain.observability.plugin_events import PluginObservabilityService
from app.domain.observability.retention import cleanup_operational_evidence
from app.domain.runtime.detail_retention import cleanup_runtime_details
from app.domain.runtime.service import RuntimeService
from app.domain.site_knowledge.metrics import cleanup_site_knowledge_observability
from app.domain.usage.rollup import UsageRollupService
from app.workers.alert_provider_degradation import run_once as run_alert_provider_degradation
from app.workers.heartbeat import WorkerHeartbeat
from app.workers.latency_probe_summary import run_once as run_latency_probe_summary
from app.workers.provider_healthcheck import run_once as run_provider_healthcheck
from app.workers.router_diagnostics_summary import run_once as run_router_diagnostics_summary
from app.workers.support import coerce_int, dict_value

CADENCE_SCOPE_KIND = "ops_cadence"
CADENCE_SCOPE_ID = "managed"


@dataclass(frozen=True)
class CadenceTaskSpec:
    task_id: str
    event_kind: str
    interval_seconds: Callable[[Settings], int] | None
    runner: Callable[[Settings], dict[str, object]]


def _run_retention_cleanup(settings: Settings) -> dict[str, object]:
    runtime_service = RuntimeService(
        settings.database_url,
        settings=settings,
    )
    purged_runs = runtime_service.cleanup_expired_run_results(
        limit=settings.retention_cleanup_batch_size,
    )
    remaining_due_runs = runtime_service.count_expired_run_results()
    portal_auth = CommercialService(
        settings.database_url,
        settings=settings,
    ).cleanup_expired_portal_auth_evidence(
        retention_days=settings.portal_auth_retention_days,
    )
    customer_journey = CustomerJourneyService(settings.database_url).cleanup_expired_events(
        retention_days=settings.customer_journey_retention_days
    )
    operational_evidence = cleanup_operational_evidence(
        settings.database_url,
        health_days=settings.health_snapshot_retention_days,
        heartbeat_days=max(settings.worker_heartbeat_retention_days,
                           settings.audit_retention_days_default),
        batch_size=settings.operational_evidence_cleanup_batch_size,
    )
    usage_rollups = UsageRollupService(settings.database_url).cleanup_expired_rollups(
        retention_days=settings.usage_rollup_retention_days,
        limit=settings.retention_cleanup_batch_size,
    )
    return {
        "purged_runs": purged_runs,
        "retention_batch_limit": settings.retention_cleanup_batch_size,
        "retention_remaining_due_runs": remaining_due_runs,
        "retention_partial": remaining_due_runs > 0,
        "portal_auth": portal_auth,
        "customer_journey": customer_journey,
        "operational_evidence": operational_evidence,
        "usage_rollups": usage_rollups,
        "runtime_details": cleanup_runtime_details(
            settings.database_url, limit=settings.retention_cleanup_batch_size,
        ),
    }


def _run_plugin_observability_cleanup(settings: Settings) -> dict[str, object]:
    return PluginObservabilityService(settings.database_url).cleanup_expired_events(
        retention_days=settings.plugin_observability_retention_days,
    )


def _run_site_knowledge_observability_cleanup(settings: Settings) -> dict[str, object]:
    result = cleanup_site_knowledge_observability(
        settings.database_url,
        retention_days=settings.site_knowledge_observability_retention_days,
        batch_size=settings.retention_cleanup_batch_size,
    )
    return {str(key): value for key, value in result.items()}


def _run_usage_rollup(settings: Settings) -> dict[str, object]:
    service = UsageRollupService(settings.database_url)
    result = service.generate_rollups()
    return {
        "runtime_day_utc": service.record_previous_day(),
        "rollups_total": coerce_int(result.get("rollups_total")),
        "sites_total": coerce_int(result.get("sites_total")),
        "profile_rollups_total": coerce_int(result.get("profile_rollups_total")),
        "instance_rollups_total": coerce_int(result.get("instance_rollups_total")),
        "health_snapshot_reads": coerce_int(result.get("health_snapshot_reads")),
        "timings_ms": dict_value(result.get("timings_ms")),
    }


def _run_editor_assist_quality_detection(settings: Settings) -> dict[str, object]:
    summary = EditorAssistQualityService(settings.database_url).get_summary(window_hours=168)
    raw_candidates = summary.get("issue_candidates")
    candidates = (
        [item for item in raw_candidates if isinstance(item, dict)]
        if isinstance(raw_candidates, list)
        else []
    )
    totals = dict_value(summary.get("totals"))
    return {
        "contract_version": str(summary.get("contract_version") or ""),
        "window_hours": 168,
        "session_total": coerce_int(totals.get("session_total")),
        "resolved_session_total": coerce_int(totals.get("resolved_session_total")),
        "sample_stage": str(totals.get("sample_stage") or "insufficient"),
        "issue_candidate_total": len(candidates),
        "sustained_issue_candidate_total": sum(
            1 for item in candidates if item.get("persistence") == "sustained"
        ),
        "actionable_issue_candidate_total": sum(
            1 for item in candidates if item.get("actionable") is True
        ),
        "candidate_refs": [
            {
                "code": str(item.get("code") or ""),
                "task_key": str(item.get("task_key") or ""),
                "confidence": str(item.get("confidence") or ""),
                "persistence": str(item.get("persistence") or ""),
                "sample_size": coerce_int(item.get("sample_size")),
            }
            for item in candidates
        ],
        "read_only": True,
        "production_mutation": False,
        "automatic_evaluation_trigger": False,
        "content_storage": "omitted_metadata_only",
    }


def _run_router_diagnostics_summary(settings: Settings) -> dict[str, object]:
    result = run_router_diagnostics_summary(settings)
    return {
        "sites_total": int(result.get("sites_total") or 0),
        "stored_batches_total": int(result.get("stored_batches_total") or 0),
        "callback_attempted_total": int(result.get("callback_attempted_total") or 0),
        "callback_delivered_total": int(result.get("callback_delivered_total") or 0),
        "callback_failed_total": int(result.get("callback_failed_total") or 0),
        "callback_skipped_total": int(result.get("callback_skipped_total") or 0),
        "rollup_scope_kind": str(result.get("rollup_scope_kind") or ""),
    }


def _run_latency_probe_summary(settings: Settings) -> dict[str, object]:
    result = run_latency_probe_summary(settings)
    return {
        "sites_total": int(result.get("sites_total") or 0),
        "stored_batches_total": int(result.get("stored_batches_total") or 0),
        "instances_total": int(result.get("instances_total") or 0),
        "ready_total": int(result.get("ready_total") or 0),
        "healthy_total": int(result.get("healthy_total") or 0),
        "rollup_scope_kind": str(result.get("rollup_scope_kind") or ""),
    }


def _run_alert_provider_degradation_summary(settings: Settings) -> dict[str, object]:
    # Cover the configured schedule without doubling old 15-minute overrides.
    # Keep the existing 24-hour query-window bound even for longer schedules.
    window_minutes = min(
        1440,
        max(
            settings.alert_worker_window_minutes,
            (settings.alert_provider_degradation_interval_seconds + 59) // 60,
        ),
    )
    effective_settings = settings.model_copy(update={"alert_worker_window_minutes": window_minutes})
    result = run_alert_provider_degradation(effective_settings)
    return {
        "window_minutes": window_minutes,
        "sites_total": int(result.get("sites_total") or 0),
        "stored_batches_total": int(result.get("stored_batches_total") or 0),
        "events_total": int(result.get("events_total") or 0),
        "rollup_scope_kind": str(result.get("rollup_scope_kind") or ""),
    }


def _run_provider_health_scan(settings: Settings) -> dict[str, object]:
    result = run_provider_healthcheck(settings)
    return {
        "providers_total": len(list(result.get("providers") or [])),
        "scanned_count": int(result.get("scanned_count") or 0),
        "status_counts": dict(result.get("status_counts") or {}),
    }


def _run_artifact_cleanup(settings: Settings) -> dict[str, object]:
    from app.domain.media_artifacts import build_artifact_store
    from app.domain.media_artifacts.lifecycle import MediaArtifactLifecycleService

    result = MediaArtifactLifecycleService(
        settings.database_url,
        artifact_store=build_artifact_store(settings),
    ).cleanup_expired_artifacts()
    evidence: dict[str, object] = {
        "claimed": result["claimed"],
        "purged": result["purged"],
        "retry_scheduled": result["retry_scheduled"],
        "stale_claims_reclaimed": result["stale_claims_reclaimed"],
        "superseded_finalizations": result["superseded_finalizations"],
    }
    return evidence


def _run_artifact_inventory_reconciliation(settings: Settings) -> dict[str, object]:
    from app.domain.media_artifacts import build_artifact_store
    from app.domain.media_artifacts.orphan_reconciliation import (
        MediaArtifactOrphanReconciliationError,
        MediaArtifactOrphanReconciliationService,
    )

    try:
        result = MediaArtifactOrphanReconciliationService(
            settings.database_url,
            artifact_store=build_artifact_store(settings),
        ).reconcile(
            safety_window_seconds=settings.artifact_reconciliation_safety_window_seconds,
            page_size=settings.artifact_reconciliation_page_size,
            pass_lease_seconds=settings.artifact_reconciliation_lease_seconds,
            cleanup_enabled=settings.artifact_orphan_cleanup_enabled,
            cleanup_batch_size=settings.artifact_orphan_cleanup_batch_size,
            claim_lease_seconds=settings.artifact_orphan_claim_lease_seconds,
            retry_base_seconds=settings.artifact_orphan_retry_base_seconds,
            retry_max_seconds=settings.artifact_orphan_retry_max_seconds,
        )
    except Exception:
        raise MediaArtifactOrphanReconciliationError() from None
    return dict(result.as_dict())


def _run_payment_order_expiration(settings: Settings) -> dict[str, object]:
    return CommercialService(
        settings.database_url,
        settings=settings,
    ).expire_pending_payment_orders()


def _run_payment_refund_reconciliation(settings: Settings) -> dict[str, object]:
    return CommercialService(
        settings.database_url,
        settings=settings,
    ).reconcile_payment_refunds(
        limit=settings.payment_refund_reconciliation_batch_size,
    )


def cadence_task_specs() -> list[CadenceTaskSpec]:
    return [
        CadenceTaskSpec(
            task_id="retention_cleanup",
            event_kind="runtime.retention_cleanup.cadence",
            interval_seconds=lambda settings: settings.retention_cleanup_interval_seconds,
            runner=_run_retention_cleanup,
        ),
        CadenceTaskSpec(
            task_id="plugin_observability_cleanup",
            event_kind="plugin_observability.retention_cleanup.cadence",
            interval_seconds=lambda settings: (
                settings.plugin_observability_cleanup_interval_seconds
            ),
            runner=_run_plugin_observability_cleanup,
        ),
        CadenceTaskSpec(
            task_id="usage_rollup",
            event_kind="usage.rollup_cadence",
            interval_seconds=lambda settings: settings.usage_rollup_interval_seconds,
            runner=_run_usage_rollup,
        ),
        CadenceTaskSpec(
            task_id="site_knowledge_observability_cleanup",
            event_kind="site_knowledge.observability_retention_cleanup.cadence",
            interval_seconds=lambda settings: (
                settings.plugin_observability_cleanup_interval_seconds
            ),
            runner=_run_site_knowledge_observability_cleanup,
        ),
        CadenceTaskSpec(
            task_id="editor_assist_quality_detection",
            event_kind="editor_assist.quality_detection.cadence",
            interval_seconds=None,
            runner=_run_editor_assist_quality_detection,
        ),
        CadenceTaskSpec(
            task_id="router_diagnostics_summary",
            event_kind="router.diagnostics_summary_cadence",
            interval_seconds=lambda settings: settings.router_diagnostics_interval_seconds,
            runner=_run_router_diagnostics_summary,
        ),
        CadenceTaskSpec(
            task_id="latency_probe_summary",
            event_kind="latency.probe_summary_cadence",
            interval_seconds=lambda settings: settings.latency_probe_interval_seconds,
            runner=_run_latency_probe_summary,
        ),
        CadenceTaskSpec(
            task_id="alert_provider_degradation",
            event_kind="alert.provider_degradation_cadence",
            interval_seconds=lambda settings: settings.alert_provider_degradation_interval_seconds,
            runner=_run_alert_provider_degradation_summary,
        ),
        CadenceTaskSpec(
            task_id="provider_health_scan",
            event_kind="provider.health_scan_cadence",
            interval_seconds=lambda settings: settings.provider_health_scan_interval_seconds,
            runner=_run_provider_health_scan,
        ),
        CadenceTaskSpec(
            task_id="artifact_cleanup",
            event_kind="runtime.artifact_cleanup.cadence",
            interval_seconds=lambda s: s.artifact_cleanup_interval_seconds,
            runner=_run_artifact_cleanup,
        ),
        CadenceTaskSpec(
            task_id="artifact_inventory_reconciliation",
            event_kind="runtime.artifact_inventory_reconciliation.cadence",
            interval_seconds=lambda s: s.artifact_reconciliation_interval_seconds,
            runner=_run_artifact_inventory_reconciliation,
        ),
        CadenceTaskSpec(
            task_id="payment_order_expiration",
            event_kind="payment.order_expiration.cadence",
            interval_seconds=lambda _settings: 60,
            runner=_run_payment_order_expiration,
        ),
        CadenceTaskSpec(
            task_id="payment_refund_reconciliation",
            event_kind="payment.refund_reconciliation.cadence",
            interval_seconds=lambda settings: (
                settings.payment_refund_reconciliation_interval_seconds
            ),
            runner=_run_payment_refund_reconciliation,
        ),
    ]


def _audit_context(task_id: str) -> ServiceAuditContext:
    return ServiceAuditContext(
        trace_id="",
        idempotency_key="",
        method="POST",
        path=f"/internal/workers/ops-cadence/{task_id}",
        actor_kind="system_worker",
        actor_ref="ops_cadence",
    )


def _parse_timestamp(value: object) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _latest_event(
    commercial_service: CommercialService,
    *,
    event_kind: str,
    outcome: str | None = None,
    include_payload: bool = False,
) -> dict[str, object] | None:
    result = commercial_service.list_service_audit_events(
        event_kind=event_kind,
        outcome=outcome,
        limit=1,
        include_payload=include_payload,
    )
    items = result.get("items")
    if not isinstance(items, list) or not items:
        return None
    item = items[0]
    return item if isinstance(item, dict) else None


def build_cadence_summary(
    settings: Settings,
    *,
    now: datetime | None = None,
) -> dict[str, object]:
    current_time = (now or datetime.now(UTC)).astimezone(UTC)
    commercial_service = CommercialService(settings.database_url, settings=settings)
    items: list[dict[str, object]] = []

    for spec in cadence_task_specs():
        if spec.interval_seconds is None:
            continue
        interval_seconds = max(60, int(spec.interval_seconds(settings)))
        last_event = _latest_event(commercial_service, event_kind=spec.event_kind)
        last_success = _latest_event(
            commercial_service,
            event_kind=spec.event_kind,
            outcome="succeeded",
        )
        last_error = _latest_event(
            commercial_service,
            event_kind=spec.event_kind,
            outcome="error",
            include_payload=True,
        )
        last_run_at = _parse_timestamp((last_event or {}).get("created_at"))
        age_seconds = (
            max(0, int((current_time - last_run_at).total_seconds()))
            if last_run_at is not None
            else None
        )
        if last_run_at is None:
            freshness = "missing"
        elif age_seconds is not None and age_seconds > interval_seconds * 2:
            freshness = "stale"
        elif age_seconds is not None and age_seconds > interval_seconds:
            freshness = "attention"
        else:
            freshness = "fresh"

        last_error_payload = dict_value(dict_value(last_error).get("payload"))
        last_error_at_value = str((last_error or {}).get("created_at") or "")
        last_error_message = str(last_error_payload.get("message") or "")
        last_error_code = str(last_error_payload.get("error_code") or "")
        if last_event is not None and str((last_event or {}).get("outcome") or "") == "succeeded":
            last_error_at_value = ""
            last_error_message = ""
            last_error_code = ""
        items.append(
            {
                "task_id": spec.task_id,
                "event_kind": spec.event_kind,
                "interval_seconds": interval_seconds,
                "freshness": freshness,
                "last_outcome": str((last_event or {}).get("outcome") or ""),
                "last_run_at": str((last_event or {}).get("created_at") or ""),
                "last_success_at": str((last_success or {}).get("created_at") or ""),
                "last_error_at": last_error_at_value,
                "last_error_message": last_error_message,
                "last_error_code": last_error_code,
                "age_seconds": age_seconds if age_seconds is not None else -1,
            }
        )

    stale_total = sum(1 for item in items if item["freshness"] in {"attention", "stale", "missing"})
    return {
        "generated_at": current_time.isoformat().replace("+00:00", "Z"),
        "items": items,
        "manual_tasks": [
            {"task_id": spec.task_id, "execution_mode": "manual"}
            for spec in cadence_task_specs()
            if spec.interval_seconds is None
        ],
        "totals": {
            "tasks_total": len(items),
            "fresh_total": sum(1 for item in items if item["freshness"] == "fresh"),
            "attention_total": sum(1 for item in items if item["freshness"] == "attention"),
            "stale_total": sum(1 for item in items if item["freshness"] == "stale"),
            "missing_total": sum(1 for item in items if item["freshness"] == "missing"),
            "non_fresh_total": stale_total,
        },
    }


def run_due_tasks(
    settings: Settings,
    *,
    now: datetime | None = None,
) -> list[dict[str, object]]:
    current_time = (now or datetime.now(UTC)).astimezone(UTC)
    commercial_service = CommercialService(settings.database_url, settings=settings)
    logger = get_logger("npcink_ai_cloud.ops_cadence")
    results: list[dict[str, object]] = []

    for spec in cadence_task_specs():
        if stop_requested():
            break
        if spec.interval_seconds is None:
            continue
        interval_seconds = max(60, int(spec.interval_seconds(settings)))
        last_event = _latest_event(commercial_service, event_kind=spec.event_kind)
        last_run_at = _parse_timestamp((last_event or {}).get("created_at"))
        due = last_run_at is None or current_time >= (
            last_run_at + timedelta(seconds=interval_seconds)
        )
        if stop_requested():
            break
        if not due:
            continue

        try:
            payload = dict(spec.runner(settings))
            payload["interval_seconds"] = interval_seconds
            commercial_service.record_service_audit_event(
                audit_context=_audit_context(spec.task_id),
                event_kind=spec.event_kind,
                outcome="succeeded",
                scope_kind=CADENCE_SCOPE_KIND,
                scope_id=spec.task_id,
                payload_json=payload,
            )
            result: dict[str, object] = {
                "task_id": spec.task_id,
                "event_kind": spec.event_kind,
                "outcome": "succeeded",
                "payload": payload,
            }
            results.append(result)
            logger.info("ops cadence task succeeded: %s", result)
        except Exception as error:
            payload = {
                "interval_seconds": interval_seconds,
                "message": str(error),
                "error_code": "ops.cadence_task_failed",
            }
            commercial_service.record_service_audit_event(
                audit_context=_audit_context(spec.task_id),
                event_kind=spec.event_kind,
                outcome="error",
                scope_kind=CADENCE_SCOPE_KIND,
                scope_id=spec.task_id,
                payload_json=payload,
            )
            error_result: dict[str, object] = {
                "task_id": spec.task_id,
                "event_kind": spec.event_kind,
                "outcome": "error",
                "payload": payload,
            }
            results.append(error_result)
            logger.exception("ops cadence task failed: task_id=%s", spec.task_id)

    return results


def main() -> None:
    manual_tasks = {
        spec.task_id: spec for spec in cadence_task_specs() if spec.interval_seconds is None
    }
    parser = argparse.ArgumentParser(description="Run scheduled operations or one manual analysis.")
    parser.add_argument("--manual-task", choices=sorted(manual_tasks))
    args = parser.parse_args()
    settings = get_settings()
    configure_logging(settings.log_level)
    require_database_connection(settings.database_url)
    if args.manual_task:
        print(json.dumps(manual_tasks[args.manual_task].runner(settings), sort_keys=True))
        return
    with worker_signals():
        _run_scheduled_worker(settings)


@worker_database_connection_retries("ops_cadence")
def _run_scheduled_worker(settings: Settings) -> None:
    logger = get_logger("npcink_ai_cloud.ops_cadence")
    heartbeat = WorkerHeartbeat(
        settings=settings,
        worker_id="ops_cadence",
        interval_seconds=settings.worker_heartbeat_interval_seconds,
    )
    task_ids = [spec.task_id for spec in cadence_task_specs() if spec.interval_seconds is not None]
    logger.info(
        "ops cadence worker started (poll=%ss, tasks=%s)",
        settings.ops_cadence_poll_seconds,
        task_ids,
    )
    heartbeat.maybe_record(
        status="started",
        payload={"tasks": task_ids},
        force=True,
    )

    while not stop_requested():
        results = run_due_tasks(settings)
        heartbeat.maybe_record(
            status="processed" if results else "idle",
            payload={"tasks_executed": len(results)},
        )
        idle_wait(settings.ops_cadence_poll_seconds)


if __name__ == "__main__":
    main()
