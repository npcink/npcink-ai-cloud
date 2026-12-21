from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from time import perf_counter

from sqlalchemy import delete, func, select

from app.adapters.repositories.rollup_stats_repository import RollupStatsRepository
from app.adapters.repositories.stats_repository import StatsRepository
from app.core.db import get_session
from app.core.models import HealthSnapshot, RunRecord, UsageRollup
from app.domain.usage.service import UsageService

DAILY_SCOPE = "runtime_daily_v1"
DAILY_FIELDS = (
    "runs",
    "succeeded",
    "failed",
    "canceled",
    "pending",
    "fallback_runs",
    "active_sites",
)
GLOBAL_SITE_SCOPE = "__global__"
USAGE_ROLLUP_WRITE_BATCH_SIZE = 256


class UsageRollupService:
    def __init__(
        self,
        database_url: str,
        now_factory: Callable[[], datetime] | None = None,
    ) -> None:
        self.database_url = database_url
        self.now_factory = now_factory or (lambda: datetime.now(UTC))
        self.usage_service = UsageService(database_url, now_factory=self.now_factory)

    def record_previous_day(self) -> str:
        """One UTC snapshot, not an archive of individual sites or calls."""
        end = self.now_factory().astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        start = end - timedelta(days=1)
        day = start.date().isoformat()
        key = self._build_rollup_key(GLOBAL_SITE_SCOPE, DAILY_SCOPE, day)
        with get_session(self.database_url) as session:
            existing = session.get(UsageRollup, key)
            if existing and existing.payload_json.get("pending") == 0:
                return day
            status = RunRecord.status
            counts = session.execute(
                select(
                    func.count(),
                    func.count().filter(status == "succeeded"),
                    func.count().filter(status == "failed"),
                    func.count().filter(status == "canceled"),
                    func.count().filter(status.in_(("queued", "running"))),
                    func.count().filter(RunRecord.fallback_used.is_(True)),
                    func.count(func.distinct(RunRecord.site_id)),
                ).where(RunRecord.started_at >= start, RunRecord.started_at < end)
            ).one()
            StatsRepository(session).upsert_usage_rollup(
                rollup_key=key,
                site_scope=GLOBAL_SITE_SCOPE,
                scope_kind=DAILY_SCOPE,
                scope_id=day,
                payload_json=dict(zip(DAILY_FIELDS, counts, strict=True)),
            )
            session.commit()
        return day

    def daily_history(self, days: int, retention_days: int) -> dict[str, object]:
        if not 1 <= days <= 270:
            raise ValueError("history must be 1..270 days")
        now = self.now_factory().astimezone(UTC)
        dates = [(now.date() - timedelta(days=i)).isoformat() for i in range(days, 0, -1)]
        with get_session(self.database_url) as session:
            rows = session.execute(
                select(UsageRollup.scope_id, UsageRollup.payload_json).where(
                    UsageRollup.scope_kind == DAILY_SCOPE,
                    UsageRollup.site_scope == GLOBAL_SITE_SCOPE,
                    UsageRollup.scope_id.in_(dates),
                    UsageRollup.scope_id
                    >= (now.date() - timedelta(days=retention_days)).isoformat(),
                )
            )
            by_day = {
                day: {k: values[k] for k in DAILY_FIELDS}
                for day, values in rows
                if isinstance(values, dict)
                and all(type(values.get(k)) is int and values[k] >= 0 for k in DAILY_FIELDS)
            }
        missing = [d for d in dates if d not in by_day]
        return {
            "history_days": days,
            "scope": "global",
            "timezone": "UTC",
            "generated_at": now.isoformat(),
            "missing_days": missing,
            "limited": bool(missing),
            "days": [{"day": d, **by_day[d]} for d in dates if d in by_day],
        }

    def cleanup_expired_rollups(
        self,
        *,
        retention_days: int = 270,
        now: datetime | None = None,
        limit: int = 5000,
    ) -> dict[str, object]:
        current_time = (now or self.now_factory()).astimezone(UTC)
        bounded_days = max(1, int(retention_days or 270))
        bounded_limit = max(1, min(int(limit or 5000), 5000))
        cutoff_at = (current_time - timedelta(days=bounded_days)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        expired = (
            UsageRollup.scope_kind == DAILY_SCOPE,
            UsageRollup.site_scope == GLOBAL_SITE_SCOPE,
            UsageRollup.scope_id < cutoff_at.date().isoformat(),
        )

        with get_session(self.database_url) as session:
            keys = list(
                session.scalars(
                    select(UsageRollup.rollup_key)
                    .where(*expired)
                    .order_by(UsageRollup.scope_id.asc(), UsageRollup.rollup_key.asc())
                    .limit(bounded_limit)
                )
            )
            deleted = 0
            if keys:
                result = session.execute(
                    delete(UsageRollup).where(*expired, UsageRollup.rollup_key.in_(keys))
                )
                deleted = int(getattr(result, "rowcount", 0) or 0)
                session.commit()

        return {
            "purged_rollups": deleted,
            "retention_days": bounded_days,
            "cutoff_at": cutoff_at.isoformat().replace("+00:00", "Z"),
            "batch_limit": bounded_limit,
            "batch_full": len(keys) == bounded_limit,
        }

    def generate_rollups(
        self,
        *,
        site_ids: list[str] | None = None,
        include_global: bool = True,
        write_batch_size: int = USAGE_ROLLUP_WRITE_BATCH_SIZE,
    ) -> dict[str, object]:
        if (
            isinstance(write_batch_size, bool)
            or not isinstance(write_batch_size, int)
            or not 1 <= write_batch_size <= USAGE_ROLLUP_WRITE_BATCH_SIZE
        ):
            raise ValueError("rollup write batch size must be between 1 and 256")
        started = perf_counter()
        now = self.now_factory()
        statistics_seconds = 0.0
        write_seconds = 0.0
        with get_session(self.database_url) as session:
            repository = StatsRepository(session)
            resolved_site_ids = site_ids or repository.list_site_ids()
            profiles = repository.list_profiles()
            instances = repository.list_instances()
            bindings = repository.list_routing_bindings()
            sites_total = repository.count_sites()

            # These records are site-independent. Keep both legacy tie choices,
            # and keep the reader local so another invocation always reads afresh.
            health_started = perf_counter()
            health_snapshots = {
                earliest: repository.list_latest_health_snapshots(
                    [instance.instance_id for instance in instances], earliest_on_tie=earliest
                )
                for earliest in (False, True)
            }
            health_read_seconds = perf_counter() - health_started

            def read_health(instance_ids: list[str] | None, earliest: bool) -> list[HealthSnapshot]:
                snapshots = health_snapshots[earliest]
                if instance_ids is None:
                    return snapshots
                selected = set(instance_ids)
                return [item for item in snapshots if item.instance_id in selected]

            prepare_seconds = perf_counter() - started

            site_scopes = list(resolved_site_ids)
            if include_global:
                site_scopes = [GLOBAL_SITE_SCOPE, *site_scopes]

            counts = {
                "summary": 0,
                "profile": 0,
                "instance": 0,
            }
            pending_rollups: list[UsageRollup] = []

            def buffer_rollup(
                *,
                rollup_key: str,
                site_scope: str,
                scope_kind: str,
                scope_id: str,
                payload_json: dict[str, object],
            ) -> None:
                pending_rollups.append(
                    UsageRollup(
                        rollup_key=rollup_key,
                        site_scope=site_scope,
                        scope_kind=scope_kind,
                        scope_id=scope_id,
                        payload_json=payload_json,
                    )
                )
                if len(pending_rollups) == write_batch_size:
                    repository.upsert_usage_rollups(pending_rollups)
                    pending_rollups.clear()

            for site_scope in site_scopes:
                site_id = None if site_scope == GLOBAL_SITE_SCOPE else site_scope
                statistics_started = perf_counter()
                statistics_repository = RollupStatsRepository(
                    session,
                    site_id=site_id,
                    windows=self.usage_service._build_windows(now),
                    instances=instances,
                    profiles=profiles,
                    bindings=bindings,
                    sites_total=sites_total,
                )
                usage_service = UsageService(
                    self.database_url,
                    now_factory=lambda: now,
                    health_snapshot_reader=read_health,
                    statistics_repository=statistics_repository,
                )
                statistics_seconds += perf_counter() - statistics_started
                statistics_started = perf_counter()
                summary_payload = usage_service.get_usage_summary(site_id=site_id)
                statistics_seconds += perf_counter() - statistics_started
                write_started = perf_counter()
                buffer_rollup(
                    rollup_key=self._build_rollup_key(site_scope, "summary", "__summary__"),
                    site_scope=site_scope,
                    scope_kind="summary",
                    scope_id="__summary__",
                    payload_json=summary_payload,
                )
                write_seconds += perf_counter() - write_started
                counts["summary"] += 1

                for profile in profiles:
                    statistics_started = perf_counter()
                    profile_payload = usage_service.get_profile_stats(
                        profile.profile_id,
                        site_id=site_id,
                    )
                    statistics_seconds += perf_counter() - statistics_started
                    write_started = perf_counter()
                    buffer_rollup(
                        rollup_key=self._build_rollup_key(
                            site_scope,
                            "profile",
                            profile.profile_id,
                        ),
                        site_scope=site_scope,
                        scope_kind="profile",
                        scope_id=profile.profile_id,
                        payload_json=profile_payload,
                    )
                    write_seconds += perf_counter() - write_started
                    counts["profile"] += 1

                for instance in instances:
                    statistics_started = perf_counter()
                    instance_payload = usage_service.get_instance_stats(
                        instance.instance_id,
                        site_id=site_id,
                    )
                    statistics_seconds += perf_counter() - statistics_started
                    write_started = perf_counter()
                    buffer_rollup(
                        rollup_key=self._build_rollup_key(
                            site_scope,
                            "instance",
                            instance.instance_id,
                        ),
                        site_scope=site_scope,
                        scope_kind="instance",
                        scope_id=instance.instance_id,
                        payload_json=instance_payload,
                    )
                    write_seconds += perf_counter() - write_started
                    counts["instance"] += 1
                write_started = perf_counter()
                repository.upsert_usage_rollups(pending_rollups)
                pending_rollups.clear()
                write_seconds += perf_counter() - write_started
                del usage_service, statistics_repository

            write_started = perf_counter()
            session.commit()
            write_seconds += perf_counter() - write_started

        return {
            "generated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            "site_scopes": site_scopes,
            "counts": counts,
            "rollups_total": sum(counts.values()),
            "sites_total": len(resolved_site_ids),
            "profile_rollups_total": counts["profile"],
            "instance_rollups_total": counts["instance"],
            "health_snapshot_reads": len(health_snapshots),
            "timings_ms": {
                "total": round((perf_counter() - started) * 1000, 3),
                "prepare": round(prepare_seconds * 1000, 3),
                "health_read": round(health_read_seconds * 1000, 3),
                "statistics": round(statistics_seconds * 1000, 3),
                "write": round(write_seconds * 1000, 3),
            },
        }

    def _build_rollup_key(
        self,
        site_scope: str,
        scope_kind: str,
        scope_id: str,
    ) -> str:
        return f"{site_scope}:{scope_kind}:{scope_id}"
