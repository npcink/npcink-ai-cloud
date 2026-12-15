from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Integer,
    Select,
    String,
    and_,
    case,
    cast,
    column,
    distinct,
    func,
    select,
    values,
)
from sqlalchemy.orm import Session, load_only

from app.adapters.repositories.provider_cost_query import (
    provider_cost_cny_aggregates,
    with_provider_cost_cny,
)
from app.core.models import (
    CatalogInstance,
    CatalogModel,
    HealthSnapshot,
    ProviderCallRecord,
    RoutingBinding,
    RoutingProfile,
    RunRecord,
    Site,
    UsageRollup,
)
from app.domain.commercial.provider_cost import provider_cost_cny
from app.domain.wordpress_ai_connector.routing_profiles import runtime_candidate_source_profile_id


class StatsRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _normalize_site_ids(self, site_ids: list[str] | None) -> list[str] | None:
        if site_ids is None:
            return None
        return sorted({str(site_id).strip() for site_id in site_ids if str(site_id).strip()})

    def get_instance(self, instance_id: str) -> CatalogInstance | None:
        return self.session.get(CatalogInstance, instance_id)

    def get_model(self, model_id: str) -> CatalogModel | None:
        return self.session.get(CatalogModel, model_id)

    def list_instances(self) -> list[CatalogInstance]:
        statement = select(CatalogInstance).order_by(
            CatalogInstance.provider_id.asc(),
            CatalogInstance.instance_id.asc(),
        )
        return list(self.session.scalars(statement))

    def list_instances_by_ids(self, instance_ids: list[str]) -> list[CatalogInstance]:
        if not instance_ids:
            return []

        statement = select(CatalogInstance).where(CatalogInstance.instance_id.in_(instance_ids))
        instances_by_id = {
            instance.instance_id: instance for instance in self.session.scalars(statement)
        }
        return [
            instances_by_id[instance_id]
            for instance_id in instance_ids
            if instance_id in instances_by_id
        ]

    def list_models_by_ids(self, model_ids: list[str]) -> list[CatalogModel]:
        if not model_ids:
            return []

        statement = select(CatalogModel).where(CatalogModel.model_id.in_(model_ids))
        models_by_id = {model.model_id: model for model in self.session.scalars(statement)}
        return [models_by_id[model_id] for model_id in model_ids if model_id in models_by_id]

    def get_profile(self, profile_id: str) -> RoutingProfile | None:
        return self.session.get(RoutingProfile, profile_id)

    def list_profiles(self) -> list[RoutingProfile]:
        statement = select(RoutingProfile).order_by(RoutingProfile.profile_id.asc())
        return list(self.session.scalars(statement))

    def get_routing_binding(self, profile_id: str) -> RoutingBinding | None:
        return self.session.get(RoutingBinding, runtime_candidate_source_profile_id(profile_id))

    def list_routing_bindings(self) -> list[RoutingBinding]:
        """Return only bindings that can participate in current runtime routing.

        Retired text-consumer rows remain stored for history, but their candidate
        chains are ignored at runtime in favor of the canonical Text model row.
        Diagnostics must not count those retained rows as separately routed work.
        """
        statement = select(RoutingBinding).order_by(RoutingBinding.profile_id.asc())
        bindings: list[RoutingBinding] = []
        for binding in self.session.scalars(statement):
            if runtime_candidate_source_profile_id(binding.profile_id) != binding.profile_id:
                continue
            bindings.append(binding)
        return bindings

    def list_site_ids(self) -> list[str]:
        statement = select(Site.site_id).order_by(Site.site_id.asc())
        return [site_id for site_id in self.session.scalars(statement)]

    def count_sites(self) -> int:
        statement = select(func.count()).select_from(Site)
        return int(self.session.scalar(statement) or 0)

    def count_profiles(self) -> int:
        statement = select(func.count()).select_from(RoutingProfile)
        return int(self.session.scalar(statement) or 0)

    def list_runs(
        self,
        site_id: str | None = None,
        *,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
    ) -> list[RunRecord]:
        statement = select(RunRecord)
        if site_id:
            statement = statement.where(RunRecord.site_id == site_id)
        statement = self._apply_run_window_filters(
            statement,
            start_at=start_at,
            end_at=end_at,
        )
        statement = statement.order_by(RunRecord.started_at.asc(), RunRecord.run_id.asc())
        return list(self.session.scalars(statement))

    def list_runs_for_profile(
        self,
        profile_id: str,
        site_id: str | None = None,
        *,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
    ) -> list[RunRecord]:
        statement = select(RunRecord).where(RunRecord.profile_id == profile_id)
        if site_id:
            statement = statement.where(RunRecord.site_id == site_id)
        statement = self._apply_run_window_filters(
            statement,
            start_at=start_at,
            end_at=end_at,
        )
        statement = statement.order_by(RunRecord.started_at.asc(), RunRecord.run_id.asc())
        return list(self.session.scalars(statement))

    def list_provider_calls(
        self,
        site_id: str | None = None,
        *,
        site_ids: list[str] | None = None,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
    ) -> list[ProviderCallRecord]:
        normalized_site_ids = self._normalize_site_ids(site_ids)
        if normalized_site_ids is not None and not normalized_site_ids:
            return []
        statement = select(ProviderCallRecord)
        if site_id or normalized_site_ids is not None:
            statement = statement.join(RunRecord, RunRecord.run_id == ProviderCallRecord.run_id)
        if normalized_site_ids is not None:
            statement = statement.where(RunRecord.site_id.in_(normalized_site_ids))
        if site_id:
            statement = statement.where(RunRecord.site_id == site_id)
        statement = self._apply_provider_call_window_filters(
            statement,
            start_at=start_at,
            end_at=end_at,
        )
        statement = statement.order_by(
            ProviderCallRecord.created_at.asc(),
            ProviderCallRecord.id.asc(),
        )
        return list(self.session.scalars(statement))

    @contextmanager
    def stream_router_performance_runs(
        self,
        *,
        site_id: str,
        start_at: datetime,
        end_at: datetime,
    ) -> Iterator[Iterator[RunRecord]]:
        # Select by call time, not run start: delayed calls still belong here.
        matching_runs = select(ProviderCallRecord.run_id).where(
            ProviderCallRecord.created_at >= start_at,
            ProviderCallRecord.created_at < end_at,
        )
        statement = (
            select(RunRecord)
            .where(RunRecord.run_id.in_(matching_runs))
            .options(
                load_only(
                    RunRecord.ability_name,
                    RunRecord.channel,
                    RunRecord.policy_json,
                    RunRecord.input_json,
                    RunRecord.error_code,
                    raiseload=True,
                ),
            )
            .execution_options(yield_per=128)
        )
        if site_id:
            statement = statement.where(RunRecord.site_id == site_id)
        result = self.session.scalars(statement)
        try:
            yield iter(result)
        finally:
            result.close()

    @contextmanager
    def stream_router_performance_calls(
        self,
        *,
        site_id: str,
        start_at: datetime,
        end_at: datetime,
    ) -> Iterator[Iterator[ProviderCallRecord]]:
        statement = (
            select(ProviderCallRecord)
            .join(RunRecord, RunRecord.run_id == ProviderCallRecord.run_id)
            .where(
                ProviderCallRecord.created_at >= start_at,
                ProviderCallRecord.created_at < end_at,
            )
            .options(
                load_only(
                    ProviderCallRecord.run_id,
                    ProviderCallRecord.created_at,
                    ProviderCallRecord.instance_id,
                    ProviderCallRecord.error_code,
                    ProviderCallRecord.latency_ms,
                    raiseload=True,
                )
            )
            .order_by(ProviderCallRecord.created_at.asc(), ProviderCallRecord.id.asc())
            .execution_options(yield_per=128)
        )
        if site_id:
            statement = statement.where(RunRecord.site_id == site_id)
        result = self.session.scalars(statement)
        try:
            yield iter(result)
        finally:
            result.close()

    def list_recent_provider_instance_ids(
        self,
        *,
        site_id: str,
        since_at: datetime,
        limit: int,
    ) -> list[str]:
        if limit < 1:
            raise ValueError("recent instance limit must be positive")
        statement = (
            select(ProviderCallRecord.instance_id)
            .join(RunRecord, RunRecord.run_id == ProviderCallRecord.run_id)
            .where(RunRecord.site_id == site_id, ProviderCallRecord.created_at >= since_at)
            .order_by(ProviderCallRecord.created_at.desc(), ProviderCallRecord.id.desc())
            .execution_options(yield_per=128)
        )
        # A call-row LIMIT could hide older distinct instances behind duplicates.
        # Stream just IDs and close the server cursor even when we stop early.
        recent_ids: list[str] = []
        seen: set[str] = set()
        result = self.session.scalars(statement)
        try:
            for raw_instance_id in result:
                instance_id = str(raw_instance_id or "").strip()
                if not instance_id or instance_id in seen:
                    continue
                recent_ids.append(instance_id)
                seen.add(instance_id)
                if len(recent_ids) >= limit:
                    break
        finally:
            result.close()
        return recent_ids

    def list_provider_calls_for_instance(
        self,
        instance_id: str,
        site_id: str | None = None,
        *,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
    ) -> list[ProviderCallRecord]:
        statement = select(ProviderCallRecord).where(ProviderCallRecord.instance_id == instance_id)
        if site_id:
            statement = statement.join(RunRecord, RunRecord.run_id == ProviderCallRecord.run_id)
            statement = statement.where(RunRecord.site_id == site_id)
        statement = self._apply_provider_call_window_filters(
            statement,
            start_at=start_at,
            end_at=end_at,
        )
        statement = statement.order_by(
            ProviderCallRecord.created_at.asc(),
            ProviderCallRecord.id.asc(),
        )
        return list(self.session.scalars(statement))

    def list_provider_calls_for_instances(
        self,
        instance_ids: list[str],
        site_id: str | None = None,
        *,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
    ) -> list[ProviderCallRecord]:
        if not instance_ids:
            return []

        statement = select(ProviderCallRecord).where(
            ProviderCallRecord.instance_id.in_(instance_ids)
        )
        if site_id:
            statement = statement.join(RunRecord, RunRecord.run_id == ProviderCallRecord.run_id)
            statement = statement.where(RunRecord.site_id == site_id)
        statement = self._apply_provider_call_window_filters(
            statement,
            start_at=start_at,
            end_at=end_at,
        )
        statement = statement.order_by(
            ProviderCallRecord.created_at.asc(),
            ProviderCallRecord.id.asc(),
        )
        return list(self.session.scalars(statement))

    def aggregate_provider_calls_window(
        self,
        *,
        start_at: datetime,
        end_at: datetime,
        site_id: str | None = None,
        site_ids: list[str] | None = None,
        instance_id: str | None = None,
        instance_ids: list[str] | None = None,
        constrain_run_started: bool = False,
    ) -> dict[str, object]:
        normalized_site_ids = self._normalize_site_ids(site_ids)
        if normalized_site_ids is not None and not normalized_site_ids:
            return self._empty_provider_call_metrics()
        joins_run_record = bool(site_id) or normalized_site_ids is not None or constrain_run_started
        statement = self._provider_call_metrics_statement()
        if joins_run_record:
            statement = statement.join_from(
                ProviderCallRecord, RunRecord,
                RunRecord.run_id == ProviderCallRecord.run_id,
            )
        if normalized_site_ids is not None:
            statement = statement.where(RunRecord.site_id.in_(normalized_site_ids))
        if site_id:
            statement = statement.where(RunRecord.site_id == site_id)
        if instance_id:
            statement = statement.where(ProviderCallRecord.instance_id == instance_id)
        if instance_ids is not None:
            if not instance_ids:
                return self._empty_provider_call_metrics()
            statement = statement.where(ProviderCallRecord.instance_id.in_(instance_ids))
        if constrain_run_started:
            statement = statement.where(
                RunRecord.started_at.is_not(None),
                RunRecord.started_at >= start_at,
                RunRecord.started_at <= end_at,
            )
        statement = self._apply_provider_call_window_filters(
            statement,
            start_at=start_at,
            end_at=end_at,
        )
        row = self.session.execute(statement).one()
        return self._provider_call_metrics_from_row(row)

    def _provider_call_metrics_statement(self) -> Select:
        statement, ticks = with_provider_cost_cny(select(
            func.count(ProviderCallRecord.id),
            func.sum(case((ProviderCallRecord.error_code.is_(None), 1), else_=0)),
            func.sum(case((ProviderCallRecord.fallback_used.is_(True), 1), else_=0)),
            func.avg(ProviderCallRecord.latency_ms),
            func.sum(ProviderCallRecord.tokens_in),
            func.sum(ProviderCallRecord.tokens_out),
            func.sum(ProviderCallRecord.cost),
            func.max(ProviderCallRecord.created_at),
        ))
        return statement.add_columns(*provider_cost_cny_aggregates(ticks))

    def _provider_call_metrics_from_row(self, row: Any) -> dict[str, object]:
        return {
            "calls_total": int(row[0] or 0),
            "success_total": int(row[1] or 0),
            "fallback_total": int(row[2] or 0),
            "avg_latency_ms": int(round(float(row[3] or 0))),
            "tokens_in_total": int(row[4] or 0),
            "tokens_out_total": int(row[5] or 0),
            "cost_total": round(float(row[6] or 0.0), 6),
            "last_seen_at": row[7],
            "provider_cost_cny": provider_cost_cny(
                int(row[8] or 0), known=int(row[9] or 0), samples=int(row[0] or 0),
                legacy_missing=int(row[10] or 0),
            ),
        }

    def list_provider_call_latency_values_window(
        self,
        *,
        start_at: datetime,
        end_at: datetime,
        site_id: str | None = None,
        site_ids: list[str] | None = None,
        instance_id: str | None = None,
        instance_ids: list[str] | None = None,
        constrain_run_started: bool = False,
    ) -> list[int]:
        normalized_site_ids = self._normalize_site_ids(site_ids)
        if normalized_site_ids is not None and not normalized_site_ids:
            return []
        joins_run_record = bool(site_id) or normalized_site_ids is not None or constrain_run_started
        statement = select(ProviderCallRecord.latency_ms).where(
            ProviderCallRecord.latency_ms.is_not(None)
        )
        if joins_run_record:
            statement = statement.select_from(ProviderCallRecord).join(
                RunRecord,
                RunRecord.run_id == ProviderCallRecord.run_id,
            )
        if normalized_site_ids is not None:
            statement = statement.where(RunRecord.site_id.in_(normalized_site_ids))
        if site_id:
            statement = statement.where(RunRecord.site_id == site_id)
        if instance_id:
            statement = statement.where(ProviderCallRecord.instance_id == instance_id)
        if instance_ids is not None:
            if not instance_ids:
                return []
            statement = statement.where(ProviderCallRecord.instance_id.in_(instance_ids))
        if constrain_run_started:
            statement = statement.where(
                RunRecord.started_at.is_not(None),
                RunRecord.started_at >= start_at,
                RunRecord.started_at <= end_at,
            )
        statement = self._apply_provider_call_window_filters(
            statement,
            start_at=start_at,
            end_at=end_at,
        ).order_by(ProviderCallRecord.created_at.asc(), ProviderCallRecord.id.asc())
        latency_values: Iterable[Any] = self.session.scalars(statement)
        return [int(value or 0) for value in latency_values]

    def aggregate_runs_window(
        self,
        *,
        start_at: datetime,
        end_at: datetime,
        site_id: str | None = None,
        site_ids: list[str] | None = None,
        profile_id: str | None = None,
    ) -> dict[str, object]:
        normalized_site_ids = self._normalize_site_ids(site_ids)
        if normalized_site_ids is not None and not normalized_site_ids:
            return {
                "runs_total": 0,
                "success_total": 0,
                "fallback_total": 0,
                "last_seen_at": None,
                "active_sites_total": 0,
                "avg_latency_ms": 0,
            }
        statement = self._run_metrics_statement()
        if normalized_site_ids is not None:
            statement = statement.where(RunRecord.site_id.in_(normalized_site_ids))
        if site_id:
            statement = statement.where(RunRecord.site_id == site_id)
        if profile_id:
            statement = statement.where(RunRecord.profile_id == profile_id)
        statement = self._apply_run_window_filters(
            statement,
            start_at=start_at,
            end_at=end_at,
        )
        row = self.session.execute(statement).one()
        return self._run_metrics_from_row(row)

    def _run_metrics_statement(self) -> Select:
        run_latency_ms = self._run_latency_ms_expression()
        return select(
            func.count(RunRecord.run_id),
            func.sum(case((RunRecord.status == "succeeded", 1), else_=0)),
            func.sum(case((RunRecord.fallback_used.is_(True), 1), else_=0)),
            func.max(func.coalesce(RunRecord.finished_at, RunRecord.started_at)),
            func.count(distinct(RunRecord.site_id)),
            func.avg(run_latency_ms) if run_latency_ms is not None else func.null(),
        )

    def _run_metrics_from_row(self, row: Any) -> dict[str, object]:
        return {
            "runs_total": int(row[0] or 0),
            "success_total": int(row[1] or 0),
            "fallback_total": int(row[2] or 0),
            "last_seen_at": row[3],
            "active_sites_total": int(row[4] or 0),
            "avg_latency_ms": int(round(float(row[5] or 0))),
        }

    def list_run_latency_values_window(
        self,
        *,
        start_at: datetime,
        end_at: datetime,
        site_id: str | None = None,
        site_ids: list[str] | None = None,
        profile_id: str | None = None,
    ) -> list[int]:
        normalized_site_ids = self._normalize_site_ids(site_ids)
        if normalized_site_ids is not None and not normalized_site_ids:
            return []
        run_latency_ms = self._run_latency_ms_expression()
        if run_latency_ms is None:
            return []
        statement = select(run_latency_ms).where(
            RunRecord.started_at.is_not(None),
            RunRecord.finished_at.is_not(None),
        )
        if normalized_site_ids is not None:
            statement = statement.where(RunRecord.site_id.in_(normalized_site_ids))
        if site_id:
            statement = statement.where(RunRecord.site_id == site_id)
        if profile_id:
            statement = statement.where(RunRecord.profile_id == profile_id)
        statement = self._apply_run_window_filters(
            statement,
            start_at=start_at,
            end_at=end_at,
        ).order_by(RunRecord.started_at.asc(), RunRecord.run_id.asc())
        latency_values: Iterable[Any] = self.session.scalars(statement)
        return [int(value or 0) for value in latency_values]

    def list_health_snapshots(
        self,
        instance_ids: list[str] | None = None,
    ) -> list[HealthSnapshot]:
        statement = select(HealthSnapshot).order_by(
            HealthSnapshot.measured_at.asc(),
            HealthSnapshot.id.asc(),
        )
        if instance_ids is not None:
            if not instance_ids:
                return []
            statement = statement.where(HealthSnapshot.instance_id.in_(instance_ids))
        return list(self.session.scalars(statement))

    def list_latest_health_snapshots(
        self,
        instance_ids: list[str] | None = None,
        *,
        earliest_on_tie: bool = False,
    ) -> list[HealthSnapshot]:
        """Select one row per instance; preserve legacy first-row ties when requested."""
        if instance_ids is not None and not instance_ids:
            return []

        if instance_ids is not None:
            # The caller already knows the scope. Seek within each instance's
            # ordered index rather than aggregate its entire health history.
            requested = values(column("instance_id", String(191))).data(
                [(instance_id,) for instance_id in dict.fromkeys(instance_ids)]
            ).cte("requested_health_instances")
            latest = HealthSnapshot.__table__.alias("latest_health_time")
            candidate = HealthSnapshot.__table__.alias("latest_health_candidate")
            latest_time = (
                select(func.max(latest.c.measured_at))
                .where(latest.c.instance_id == requested.c.instance_id)
                .correlate(requested)
                .scalar_subquery()
            )
            chosen_id = (
                select(candidate.c.id)
                .where(
                    candidate.c.instance_id == requested.c.instance_id,
                    candidate.c.measured_at == latest_time,
                )
                .order_by(candidate.c.id.asc() if earliest_on_tie else candidate.c.id.desc())
                .limit(1)
                .correlate(requested)
                .scalar_subquery()
            )
            statement = (
                select(HealthSnapshot)
                .where(HealthSnapshot.id.in_(select(chosen_id).select_from(requested)))
                .order_by(HealthSnapshot.instance_id.asc(), HealthSnapshot.id.asc())
            )
            return list(self.session.scalars(statement))

        # None retains the all-history contract, including orphan instances.
        latest_timestamps_statement = select(
            HealthSnapshot.instance_id.label("instance_id"),
            func.max(HealthSnapshot.measured_at).label("measured_at"),
        ).where(HealthSnapshot.instance_id.is_not(None))
        latest_timestamps = latest_timestamps_statement.group_by(
            HealthSnapshot.instance_id
        ).subquery()

        selected_id = (
            func.min(HealthSnapshot.id) if earliest_on_tie else func.max(HealthSnapshot.id)
        )
        latest_ids = (
            select(selected_id)
            .join(
                latest_timestamps,
                and_(
                    HealthSnapshot.instance_id == latest_timestamps.c.instance_id,
                    HealthSnapshot.measured_at == latest_timestamps.c.measured_at,
                ),
            )
            .group_by(HealthSnapshot.instance_id)
        )
        statement = (
            select(HealthSnapshot)
            .where(HealthSnapshot.id.in_(latest_ids))
            .order_by(HealthSnapshot.instance_id.asc(), HealthSnapshot.id.asc())
        )
        return list(self.session.scalars(statement))

    def upsert_usage_rollup(
        self,
        *,
        rollup_key: str,
        site_scope: str,
        scope_kind: str,
        scope_id: str,
        payload_json: dict[str, object],
    ) -> UsageRollup:
        rollup = self.session.get(UsageRollup, rollup_key)
        if rollup is None:
            rollup = UsageRollup(
                rollup_key=rollup_key,
                site_scope=site_scope,
                scope_kind=scope_kind,
                scope_id=scope_id,
                payload_json=payload_json,
            )
            self.session.add(rollup)
        else:
            rollup.site_scope = site_scope
            rollup.scope_kind = scope_kind
            rollup.scope_id = scope_id
            rollup.payload_json = payload_json

        self.session.flush()
        return rollup

    def upsert_usage_rollups(self, rollups: list[UsageRollup]) -> None:
        """Save one bounded, distinct-key batch without committing the round.

        Keep ORM dirty checking and defaults: an unchanged payload must not
        acquire a new generated_at, and concurrent insert conflicts still fail.
        """
        if not rollups:
            return
        keys = [item.rollup_key for item in rollups]
        if len(set(keys)) != len(keys):
            raise ValueError("rollup batch requires distinct keys")
        existing = {
            item.rollup_key: item
            for item in self.session.scalars(
                select(UsageRollup).where(UsageRollup.rollup_key.in_(keys))
            )
        }
        for item in rollups:
            stored = existing.get(item.rollup_key)
            if stored is None:
                self.session.add(item)
            else:
                stored.site_scope = item.site_scope
                stored.scope_kind = item.scope_kind
                stored.scope_id = item.scope_id
                stored.payload_json = item.payload_json
        self.session.flush()

    def list_usage_rollups(
        self,
        *,
        site_scope: str | None = None,
        scope_kind: str | None = None,
    ) -> list[UsageRollup]:
        statement = select(UsageRollup).order_by(
            UsageRollup.site_scope.asc(),
            UsageRollup.scope_kind.asc(),
            UsageRollup.scope_id.asc(),
        )
        if site_scope is not None:
            statement = statement.where(UsageRollup.site_scope == site_scope)
        if scope_kind is not None:
            statement = statement.where(UsageRollup.scope_kind == scope_kind)
        return list(self.session.scalars(statement))

    def _apply_run_window_filters(
        self,
        statement: Select,
        *,
        start_at: datetime | None,
        end_at: datetime | None,
    ) -> Select:
        if start_at is not None:
            statement = statement.where(
                RunRecord.started_at.is_not(None), RunRecord.started_at >= start_at
            )
        if end_at is not None:
            statement = statement.where(
                RunRecord.started_at.is_not(None), RunRecord.started_at <= end_at
            )
        return statement

    def _apply_provider_call_window_filters(
        self,
        statement: Select,
        *,
        start_at: datetime | None,
        end_at: datetime | None,
    ) -> Select:
        if start_at is not None:
            statement = statement.where(
                ProviderCallRecord.created_at.is_not(None),
                ProviderCallRecord.created_at >= start_at,
            )
        if end_at is not None:
            statement = statement.where(
                ProviderCallRecord.created_at.is_not(None),
                ProviderCallRecord.created_at <= end_at,
            )
        return statement

    def _run_latency_ms_expression(self) -> ColumnElement | None:
        bind = self.session.get_bind()
        dialect_name = bind.dialect.name if bind is not None else ""
        if dialect_name == "sqlite":
            return cast(
                (func.julianday(RunRecord.finished_at) - func.julianday(RunRecord.started_at))
                * 86400000.0,
                Integer,
            )
        if dialect_name in {"postgresql", "postgres"}:
            return cast(
                func.extract("epoch", RunRecord.finished_at - RunRecord.started_at) * 1000.0,
                Integer,
            )
        return None

    def _empty_provider_call_metrics(self) -> dict[str, object]:
        return {
            "calls_total": 0,
            "success_total": 0,
            "fallback_total": 0,
            "avg_latency_ms": 0,
            "tokens_in_total": 0,
            "tokens_out_total": 0,
            "cost_total": 0.0,
            "last_seen_at": None,
            "provider_cost_cny": provider_cost_cny(0, known=0, samples=0),
        }
