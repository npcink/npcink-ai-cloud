from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from app.adapters.repositories.stats_repository import StatsRepository
from app.core.db import get_session
from app.core.models import (
    CatalogInstance,
    HealthSnapshot,
    ProviderCallRecord,
)
from app.domain.health.scoring import assess_instance_health
from app.domain.usage import value_helpers


def _coerce_int(value: object, default: int = 0) -> int:
    try:
        return int(cast(Any, value))
    except (TypeError, ValueError):
        return default


def _datetime_value(value: object) -> datetime | None:
    return value if isinstance(value, datetime) else None


class UsageInstanceNotFoundError(ValueError):
    def __init__(self, instance_id: str) -> None:
        super().__init__(f"instance not found: {instance_id}")
        self.instance_id = instance_id
        self.error_code = "stats.instance_not_found"
        self.message = "stats instance not found"


class UsageProfileNotFoundError(ValueError):
    def __init__(self, profile_id: str) -> None:
        super().__init__(f"profile not found: {profile_id}")
        self.profile_id = profile_id
        self.error_code = "stats.profile_not_found"
        self.message = "stats profile not found"


class UsageService:
    def __init__(
        self,
        database_url: str,
        now_factory: Callable[[], datetime] | None = None,
        *,
        health_snapshot_reader: Callable[[list[str] | None, bool], list[HealthSnapshot]]
        | None = None,
        statistics_repository: StatsRepository | None = None,
    ) -> None:
        self.database_url = database_url
        self.now_factory = now_factory or (lambda: datetime.now(UTC))
        self._health_snapshot_reader = health_snapshot_reader
        self._statistics_repository = statistics_repository

    @contextmanager
    def _statistics_scope(self) -> Iterator[StatsRepository]:
        if self._statistics_repository is not None:
            yield self._statistics_repository
        else:
            with get_session(self.database_url) as session:
                yield StatsRepository(session)

    def _read_latest_health_snapshots(
        self,
        repository: StatsRepository,
        instance_ids: list[str] | None = None,
        *,
        earliest_on_tie: bool = False,
    ) -> list[HealthSnapshot]:
        if self._health_snapshot_reader is not None:
            return self._health_snapshot_reader(instance_ids, earliest_on_tie)
        return repository.list_latest_health_snapshots(
            instance_ids, earliest_on_tie=earliest_on_tie
        )

    def _safe_rate(self, numerator: int, denominator: int) -> float:
        return value_helpers._safe_rate(numerator, denominator)

    def _normalize_datetime(self, value: datetime | None) -> datetime | None:
        return value_helpers._normalize_datetime(value)

    def _normalize_required_datetime(self, value: datetime) -> datetime:
        return value_helpers._normalize_required_datetime(value)

    def _format_datetime(self, value: datetime) -> str:
        return value_helpers._format_datetime(value)

    def _format_datetime_or_empty(self, value: datetime | None) -> str:
        return value_helpers._format_datetime_or_empty(value)

    def _calculate_percentile(self, values: list[int], percentile: float) -> int:
        return value_helpers._calculate_percentile(values, percentile)

    def get_instance_stats(
        self,
        instance_id: str,
        *,
        site_id: str | None = None,
    ) -> dict[str, Any]:
        now = self.now_factory()
        windows = self._build_windows(now)
        rolling_window = windows["rolling_24h"]

        with self._statistics_scope() as repository:
            instance = repository.get_instance(instance_id)
            if instance is None:
                raise UsageInstanceNotFoundError(instance_id)

            provider_calls = repository.list_provider_calls_for_instance(
                instance_id,
                site_id,
                start_at=rolling_window["start_at"],
                end_at=rolling_window["end_at"],
            )
            health_snapshots = self._read_latest_health_snapshots(
                repository, [instance_id], earliest_on_tie=True
            )
            today_metrics = repository.aggregate_provider_calls_window(
                start_at=windows["today"]["start_at"],
                end_at=windows["today"]["end_at"],
                site_id=site_id,
                instance_id=instance_id,
            )
            today_latencies = repository.list_provider_call_latency_values_window(
                start_at=windows["today"]["start_at"],
                end_at=windows["today"]["end_at"],
                site_id=site_id,
                instance_id=instance_id,
            )
            rolling_metrics = repository.aggregate_provider_calls_window(
                start_at=rolling_window["start_at"],
                end_at=rolling_window["end_at"],
                site_id=site_id,
                instance_id=instance_id,
            )
            rolling_latencies = repository.list_provider_call_latency_values_window(
                start_at=rolling_window["start_at"],
                end_at=rolling_window["end_at"],
                site_id=site_id,
                instance_id=instance_id,
            )

        latest_health = self._latest_health_by_instance(health_snapshots).get(instance_id)
        health_assessment = assess_instance_health(provider_calls, now=now)
        today_window = self._build_provider_window_from_metrics(
            windows["today"],
            metrics=today_metrics,
            latency_values=today_latencies,
        )
        rolling_window_payload = self._build_provider_window_from_metrics(
            rolling_window,
            metrics=rolling_metrics,
            latency_values=rolling_latencies,
        )

        return {
            "status": "ready" if today_window["calls_total"] > 0 else "empty",
            "error": "",
            "source": "logs" if rolling_window_payload["calls_total"] > 0 else "empty",
            "timezone": "UTC",
            "generated_at": self._format_datetime(now),
            "instance_id": instance.instance_id,
            "provider_id": instance.provider_id,
            "model_id": instance.model_id,
            "region": instance.region,
            "endpoint_variant": instance.endpoint_variant,
            "health_status": latest_health.status if latest_health is not None else "unknown",
            "health_reason": latest_health.reason if latest_health is not None else "",
            "health_measured_at": self._format_datetime_or_empty(
                latest_health.measured_at if latest_health is not None else None
            ),
            "health_score": health_assessment.score,
            "health_window_calls": health_assessment.calls_total,
            "today_calls": today_window["calls_total"],
            "success_rate": today_window["success_rate"],
            "avg_latency_ms": today_window["avg_latency_ms"],
            "latency_ms_p50": today_window["latency_ms_p50"],
            "latency_ms_p95": today_window["latency_ms_p95"],
            "fallback_rate": today_window["fallback_rate"],
            "windows": {
                "today": today_window,
                "rolling_24h": rolling_window_payload,
            },
        }

    def get_profile_stats(
        self,
        profile_id: str,
        *,
        site_id: str | None = None,
    ) -> dict[str, Any]:
        now = self.now_factory()
        windows = self._build_windows(now)
        rolling_window = windows["rolling_24h"]

        with self._statistics_scope() as repository:
            profile = repository.get_profile(profile_id)
            if profile is None:
                raise UsageProfileNotFoundError(profile_id)

            binding = repository.get_routing_binding(profile_id)
            candidate_instance_ids = (
                list(binding.candidate_instance_ids) if binding is not None else []
            )
            instances = repository.list_instances_by_ids(candidate_instance_ids)
            provider_calls = repository.list_provider_calls_for_instances(
                candidate_instance_ids,
                site_id,
                start_at=rolling_window["start_at"],
                end_at=rolling_window["end_at"],
            )
            health_snapshots = self._read_latest_health_snapshots(
                repository, candidate_instance_ids, earliest_on_tie=True
            )
            today_metrics = repository.aggregate_runs_window(
                start_at=windows["today"]["start_at"],
                end_at=windows["today"]["end_at"],
                site_id=site_id,
                profile_id=profile_id,
            )
            today_latencies = repository.list_run_latency_values_window(
                start_at=windows["today"]["start_at"],
                end_at=windows["today"]["end_at"],
                site_id=site_id,
                profile_id=profile_id,
            )
            rolling_metrics = repository.aggregate_runs_window(
                start_at=rolling_window["start_at"],
                end_at=rolling_window["end_at"],
                site_id=site_id,
                profile_id=profile_id,
            )
            rolling_latencies = repository.list_run_latency_values_window(
                start_at=rolling_window["start_at"],
                end_at=rolling_window["end_at"],
                site_id=site_id,
                profile_id=profile_id,
            )

        today_window = self._build_run_window_from_metrics(
            windows["today"],
            metrics=today_metrics,
            latency_values=today_latencies,
        )
        rolling_window_payload = self._build_run_window_from_metrics(
            rolling_window,
            metrics=rolling_metrics,
            latency_values=rolling_latencies,
        )
        health_summary = self._build_health_summary(
            instances,
            health_snapshots,
            provider_calls,
            now,
        )

        return {
            "status": "ready" if today_window["calls_total"] > 0 else "empty",
            "error": "",
            "source": "runs" if rolling_window_payload["calls_total"] > 0 else "empty",
            "timezone": "UTC",
            "generated_at": self._format_datetime(now),
            "profile_id": profile.profile_id,
            "execution_kind": profile.execution_kind,
            "candidate_instance_ids": candidate_instance_ids,
            "today_calls": today_window["calls_total"],
            "success_rate": today_window["success_rate"],
            "avg_latency_ms": today_window["avg_latency_ms"],
            "fallback_rate": today_window["fallback_rate"],
            "health": health_summary,
            "windows": {
                "today": today_window,
                "rolling_24h": rolling_window_payload,
            },
        }

    def get_usage_summary(
        self,
        *,
        site_id: str | None = None,
        site_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        now = self.now_factory()
        windows = self._build_windows(now)
        rolling_window = windows["rolling_24h"]
        normalized_site_ids = (
            sorted({str(item).strip() for item in site_ids if str(item).strip()})
            if site_ids is not None
            else None
        )

        with self._statistics_scope() as repository:
            instances = repository.list_instances()
            provider_calls = repository.list_provider_calls(
                site_id,
                site_ids=normalized_site_ids,
                start_at=rolling_window["start_at"],
                end_at=rolling_window["end_at"],
            )
            health_snapshots = self._read_latest_health_snapshots(
                repository, [instance.instance_id for instance in instances]
            )
            sites_total = repository.count_sites()
            profiles_total = repository.count_profiles()
            today_run_metrics = repository.aggregate_runs_window(
                start_at=windows["today"]["start_at"],
                end_at=windows["today"]["end_at"],
                site_id=site_id,
                site_ids=normalized_site_ids,
            )
            today_run_latencies = repository.list_run_latency_values_window(
                start_at=windows["today"]["start_at"],
                end_at=windows["today"]["end_at"],
                site_id=site_id,
                site_ids=normalized_site_ids,
            )
            today_provider_metrics = repository.aggregate_provider_calls_window(
                start_at=windows["today"]["start_at"],
                end_at=windows["today"]["end_at"],
                site_id=site_id,
                site_ids=normalized_site_ids,
                constrain_run_started=True,
            )
            rolling_run_metrics = repository.aggregate_runs_window(
                start_at=rolling_window["start_at"],
                end_at=rolling_window["end_at"],
                site_id=site_id,
                site_ids=normalized_site_ids,
            )
            rolling_run_latencies = repository.list_run_latency_values_window(
                start_at=rolling_window["start_at"],
                end_at=rolling_window["end_at"],
                site_id=site_id,
                site_ids=normalized_site_ids,
            )
            rolling_provider_metrics = repository.aggregate_provider_calls_window(
                start_at=rolling_window["start_at"],
                end_at=rolling_window["end_at"],
                site_id=site_id,
                site_ids=normalized_site_ids,
                constrain_run_started=True,
            )

        latest_health = self._build_health_summary(
            instances,
            health_snapshots,
            provider_calls,
            now,
        )
        today_window = self._build_usage_summary_window_from_metrics(
            windows["today"],
            run_metrics=today_run_metrics,
            provider_metrics=today_provider_metrics,
            latency_values=today_run_latencies,
        )
        rolling_window_payload = self._build_usage_summary_window_from_metrics(
            rolling_window,
            run_metrics=rolling_run_metrics,
            provider_metrics=rolling_provider_metrics,
            latency_values=rolling_run_latencies,
        )

        return {
            "timezone": "UTC",
            "generated_at": self._format_datetime(now),
            "totals": {
                "sites_total": (
                    1
                    if site_id
                    else len(normalized_site_ids)
                    if normalized_site_ids is not None
                    else sites_total
                ),
                "profiles_total": profiles_total,
                "instances_total": len(instances),
                "providers_total": len({instance.provider_id for instance in instances}),
            },
            "windows": {
                "today": today_window,
                "rolling_24h": rolling_window_payload,
            },
            "health": latest_health,
        }

    def _build_windows(self, now: datetime) -> dict[str, dict[str, datetime]]:
        today_start = datetime(now.year, now.month, now.day, tzinfo=UTC)
        rolling_start = now - timedelta(hours=24)
        return {
            "today": {
                "start_at": today_start,
                "end_at": now,
            },
            "rolling_24h": {
                "start_at": rolling_start,
                "end_at": now,
            },
        }

    def _build_provider_window_from_metrics(
        self,
        window: dict[str, datetime],
        *,
        metrics: dict[str, object],
        latency_values: list[int],
    ) -> dict[str, Any]:
        calls_total = _coerce_int(metrics.get("calls_total"))
        success_total = _coerce_int(metrics.get("success_total"))
        fallback_total = _coerce_int(metrics.get("fallback_total"))
        last_seen_at = self._normalize_datetime(_datetime_value(metrics.get("last_seen_at")))
        return {
            "start_at": self._format_datetime(window["start_at"]),
            "end_at": self._format_datetime(window["end_at"]),
            "calls_total": calls_total,
            "success_total": success_total,
            "error_total": calls_total - success_total,
            "success_rate": self._safe_rate(success_total, calls_total),
            "avg_latency_ms": _coerce_int(metrics.get("avg_latency_ms")),
            "latency_ms_p50": self._calculate_percentile(latency_values, 50.0),
            "latency_ms_p95": self._calculate_percentile(latency_values, 95.0),
            "fallback_total": fallback_total,
            "fallback_rate": self._safe_rate(fallback_total, calls_total),
            "last_seen_at": self._format_datetime_or_empty(last_seen_at),
            "provider_cost_cny": metrics["provider_cost_cny"],
        }

    def _build_run_window_from_metrics(
        self,
        window: dict[str, datetime],
        *,
        metrics: dict[str, object],
        latency_values: list[int],
    ) -> dict[str, Any]:
        calls_total = _coerce_int(metrics.get("runs_total"))
        success_total = _coerce_int(metrics.get("success_total"))
        fallback_total = _coerce_int(metrics.get("fallback_total"))
        last_seen_at = self._normalize_datetime(_datetime_value(metrics.get("last_seen_at")))
        return {
            "start_at": self._format_datetime(window["start_at"]),
            "end_at": self._format_datetime(window["end_at"]),
            "calls_total": calls_total,
            "success_total": success_total,
            "error_total": calls_total - success_total,
            "success_rate": self._safe_rate(success_total, calls_total),
            "avg_latency_ms": _coerce_int(metrics.get("avg_latency_ms")),
            "fallback_total": fallback_total,
            "fallback_rate": self._safe_rate(fallback_total, calls_total),
            "last_seen_at": self._format_datetime_or_empty(last_seen_at),
        }

    def _build_usage_summary_window_from_metrics(
        self,
        window: dict[str, datetime],
        *,
        run_metrics: dict[str, object],
        provider_metrics: dict[str, object],
        latency_values: list[int],
    ) -> dict[str, Any]:
        runs_total = _coerce_int(run_metrics.get("runs_total"))
        success_total = _coerce_int(run_metrics.get("success_total"))
        fallback_total = _coerce_int(run_metrics.get("fallback_total"))
        last_seen_at = self._normalize_datetime(_datetime_value(run_metrics.get("last_seen_at")))
        return {
            "start_at": self._format_datetime(window["start_at"]),
            "end_at": self._format_datetime(window["end_at"]),
            "runs_total": runs_total,
            "provider_calls_total": _coerce_int(provider_metrics.get("calls_total")),
            "success_total": success_total,
            "error_total": runs_total - success_total,
            "success_rate": self._safe_rate(success_total, runs_total),
            "avg_latency_ms": _coerce_int(run_metrics.get("avg_latency_ms")),
            "fallback_total": fallback_total,
            "fallback_rate": self._safe_rate(fallback_total, runs_total),
            "tokens_in_total": _coerce_int(provider_metrics.get("tokens_in_total")),
            "tokens_out_total": _coerce_int(provider_metrics.get("tokens_out_total")),
            "provider_cost_cny": provider_metrics["provider_cost_cny"],
            "active_sites_total": _coerce_int(run_metrics.get("active_sites_total")),
            "latency_ms_p50": self._calculate_percentile(latency_values, 50.0),
            "latency_ms_p95": self._calculate_percentile(latency_values, 95.0),
            "last_seen_at": self._format_datetime_or_empty(last_seen_at),
        }

    def _build_health_summary(
        self,
        instances: list[CatalogInstance],
        health_snapshots: list[HealthSnapshot],
        provider_calls: list[ProviderCallRecord],
        now: datetime,
    ) -> dict[str, Any]:
        latest_by_instance = self._latest_health_by_instance(health_snapshots)
        provider_calls_by_instance: defaultdict[str, list[ProviderCallRecord]] = defaultdict(list)
        for provider_call in provider_calls:
            provider_calls_by_instance[provider_call.instance_id].append(provider_call)
        status_counts: defaultdict[str, int] = defaultdict(int)
        last_measured_at: datetime | None = None
        scores: list[float] = []

        for instance in instances:
            snapshot = latest_by_instance.get(instance.instance_id)
            status = snapshot.status if snapshot is not None else "unknown"
            status_counts[status] += 1
            assessment = assess_instance_health(
                provider_calls_by_instance.get(instance.instance_id, []),
                now=now,
            )
            scores.append(assessment.score)
            measured_at = snapshot.measured_at if snapshot is not None else None
            normalized = self._normalize_datetime(measured_at)
            if normalized is not None and (
                last_measured_at is None or normalized > last_measured_at
            ):
                last_measured_at = normalized

        return {
            "providers_total": len({instance.provider_id for instance in instances}),
            "instances_total": len(instances),
            "healthy_total": int(status_counts["healthy"]),
            "degraded_total": int(status_counts["degraded"]),
            "unhealthy_total": int(status_counts["unhealthy"]),
            "unknown_total": int(status_counts["unknown"]),
            "avg_score": round(sum(scores) / len(scores), 4) if scores else 0.0,
            "min_score": round(min(scores), 4) if scores else 0.0,
            "scored_instances_total": len(scores),
            "last_measured_at": self._format_datetime_or_empty(last_measured_at),
        }

    def _latest_health_by_instance(
        self,
        health_snapshots: list[HealthSnapshot],
    ) -> dict[str, HealthSnapshot]:
        latest_by_instance: dict[str, HealthSnapshot] = {}
        for snapshot in health_snapshots:
            if not snapshot.instance_id:
                continue
            current = latest_by_instance.get(snapshot.instance_id)
            if current is None:
                latest_by_instance[snapshot.instance_id] = snapshot
                continue
            snapshot_measured_at = self._normalize_required_datetime(snapshot.measured_at)
            current_measured_at = self._normalize_required_datetime(current.measured_at)
            if snapshot_measured_at > current_measured_at:
                latest_by_instance[snapshot.instance_id] = snapshot
        return latest_by_instance
