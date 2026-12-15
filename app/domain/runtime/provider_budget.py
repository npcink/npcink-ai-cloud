from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.adapters.providers.base import ProviderExecutionError, ProviderExecutionRequest
from app.adapters.providers.compatibility import NormalizedProviderUsage, estimate_token_cost
from app.core.db import build_postgres_advisory_lock_material
from app.core.models import (
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderConnection,
    RunRecord,
    ServiceSetting,
)

SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET = "provider_account_spend_budget"
DEFAULT_CONSERVATIVE_UNPRICED_COST_USD = 0.05
DEFAULT_WARNING_RATIO = 0.8
DEFAULT_REQUIRE_PROVIDER_CONFIGURATION = True
_USD = "USD"


@dataclass(frozen=True, slots=True)
class ProviderBudgetClaimReceipt:
    claim_ids: tuple[str, ...]
    estimated_cost_usd: float
    warning: bool


class ProviderBudgetService:
    """Single pre-dispatch spend fuse for every hosted provider attempt."""

    def __init__(self, now_factory: Callable[[], datetime] | None = None) -> None:
        self.now_factory = now_factory or (lambda: datetime.now(UTC))

    def claim_before_dispatch(
        self,
        *,
        session: Session,
        run: RunRecord,
        provider_id: str,
        model_id: str,
        request: ProviderExecutionRequest,
    ) -> ProviderBudgetClaimReceipt | None:
        row = session.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        if row is None or not row.enabled:
            return None
        config = row.config_json if isinstance(row.config_json, dict) else {}
        policy = self._resolve_policy(session, config, provider_id)
        if policy is None:
            if bool(
                config.get("require_provider_configuration", DEFAULT_REQUIRE_PROVIDER_CONFIGURATION)
            ):
                raise ProviderExecutionError(
                    "provider.budget_configuration_missing",
                    f"provider spend budget is not configured for {provider_id}",
                    retryable=False,
                )
            return None
        account_class = str(policy.get("account_class") or "").strip() or "paid"
        daily_limit = self._positive_float(policy.get("daily_usd"))
        monthly_limit = self._positive_float(policy.get("monthly_usd"))
        if account_class == "paid" and (daily_limit <= 0 or monthly_limit <= 0):
            raise ProviderExecutionError(
                "provider.budget_configuration_missing",
                f"paid provider account {provider_id} has no daily/monthly spend budget",
                retryable=False,
            )
        if daily_limit <= 0 and monthly_limit <= 0:
            return None

        dispatch_key = self._dispatch_key(run, provider_id, model_id, request.retry_count)
        self._lock_dispatch(session, dispatch_key)
        # Read after serialization: the winner may have used a different UTC period,
        # and a replay must not be rejected against a cap it already occupied.
        existing_claims = list(
            session.execute(
                select(ProviderBudgetClaim, ProviderBudgetCounter.unit)
                .outerjoin(
                    ProviderBudgetCounter,
                    ProviderBudgetCounter.scope_key == ProviderBudgetClaim.scope_key,
                )
                .where(
                    ProviderBudgetClaim.dispatch_key.in_(
                        (f"{dispatch_key}:day", f"{dispatch_key}:month")
                    )
                )
                .order_by(ProviderBudgetClaim.period_kind)
                .execution_options(populate_existing=True)
            )
        )
        if existing_claims:
            for claim, counter_unit in existing_claims:
                self._require_usd(claim.unit)
                if counter_unit is not None:
                    self._require_usd(counter_unit)
            return ProviderBudgetClaimReceipt(
                claim_ids=tuple(claim.claim_id for claim, _ in existing_claims),
                estimated_cost_usd=max(float(claim.reserved_cost) for claim, _ in existing_claims),
                warning=False,
            )
        estimated_cost = self._estimate_dispatch_cost(request, config)
        # The caller may catch an admission error and commit its run failure. Only
        # the budget changes belong to this savepoint, not that outer transaction.
        with session.begin_nested():
            return self._reserve_new_dispatch(
                session=session, run=run, dispatch_key=dispatch_key, provider_id=provider_id,
                account_class=account_class, daily_limit=daily_limit, monthly_limit=monthly_limit,
                estimated_cost=estimated_cost, warning_ratio=self._warning_ratio(config),
            )

    def _reserve_new_dispatch(
        self,
        *,
        session: Session,
        run: RunRecord,
        dispatch_key: str,
        provider_id: str,
        account_class: str,
        daily_limit: float,
        monthly_limit: float,
        estimated_cost: float,
        warning_ratio: float,
    ) -> ProviderBudgetClaimReceipt:
        now = self.now_factory().astimezone(UTC)
        periods: list[tuple[str, datetime, datetime, float]] = []
        day_start = datetime(now.year, now.month, now.day, tzinfo=UTC)
        periods.append(("day", day_start, day_start + timedelta(days=1), daily_limit))
        month_start = datetime(now.year, now.month, 1, tzinfo=UTC)
        if now.month == 12:
            next_month = datetime(now.year + 1, 1, 1, tzinfo=UTC)
        else:
            next_month = datetime(now.year, now.month + 1, 1, tzinfo=UTC)
        periods.append(("month", month_start, next_month, monthly_limit))

        counters: list[ProviderBudgetCounter] = []
        for period_kind, period_start, period_end, limit in periods:
            if limit <= 0:
                continue
            scope_key = self._scope_key(
                provider_id=provider_id,
                account_class=account_class,
                period_kind=period_kind,
                period_start=period_start,
            )
            self._ensure_counter(
                session,
                scope_key=scope_key,
                provider_id=provider_id,
                account_class=account_class,
                period_kind=period_kind,
                period_start=period_start,
                period_end=period_end,
                limit=limit,
            )
            counter = session.scalar(
                select(ProviderBudgetCounter)
                .where(ProviderBudgetCounter.scope_key == scope_key)
                .with_for_update(of=ProviderBudgetCounter)
                .execution_options(populate_existing=True)
            )
            if counter is None:
                raise ProviderExecutionError(
                    "provider.budget_configuration_missing",
                    "provider spend budget counter could not be initialized",
                    retryable=False,
                )
            self._require_usd(counter.unit)
            # Policy edits apply to the current period without resetting usage.
            counter.limit_cost = limit
            counters.append(counter)

        if any(
            float(counter.reserved_cost or 0.0) + estimated_cost
            > float(counter.limit_cost or 0.0)
            for counter in counters
        ):
            raise ProviderExecutionError(
                "provider.budget_exceeded",
                f"provider spend budget exhausted for {provider_id}",
                retryable=False,
            )

        warning = False
        claim_ids: list[str] = []
        for counter in counters:
            counter.reserved_cost = round(
                float(counter.reserved_cost or 0.0) + estimated_cost,
                6,
            )
            ratio = float(counter.reserved_cost) / max(float(counter.limit_cost), 1e-9)
            period_warning = ratio >= warning_ratio
            warning = warning or period_warning
            if period_warning:
                counter.warning_emitted = True
            claim_id = f"pclaim_{self._stable_id(dispatch_key + ':' + counter.period_kind)}"
            session.add(
                ProviderBudgetClaim(
                    claim_id=claim_id,
                    dispatch_key=f"{dispatch_key}:{counter.period_kind}",
                    scope_key=counter.scope_key,
                    run_id=run.run_id,
                    account_id=run.account_id,
                    provider_id=provider_id,
                    account_class=account_class,
                    period_kind=counter.period_kind,
                    unit=_USD,
                    reserved_cost=estimated_cost,
                    actual_cost=None,
                    status="claimed",
                )
            )
            claim_ids.append(claim_id)
        if warning:
            # The existing logging/alert pipeline can consume this structured
            # state without introducing a second notification channel.
            import logging

            logging.getLogger(__name__).warning(
                "provider spend budget reached warning threshold provider=%s account_class=%s",
                provider_id,
                account_class,
            )
        session.flush()
        return ProviderBudgetClaimReceipt(
            claim_ids=tuple(claim_ids),
            estimated_cost_usd=estimated_cost,
            warning=warning,
        )

    def reconcile(
        self,
        *,
        session: Session,
        claim_ids: tuple[str, ...],
        actual_cost_usd: float | None,
    ) -> None:
        if not claim_ids:
            return
        self._begin_sqlite_budget_write(session)
        # Match reservation's order: lock all counters (day then month, stable
        # scope order) before any claim. The scope lookup itself is non-locking.
        claim_filter = ProviderBudgetClaim.claim_id.in_(claim_ids)
        counters = {
            row.scope_key: row
            for row in session.scalars(
                select(ProviderBudgetCounter)
                .where(ProviderBudgetCounter.scope_key.in_(
                    select(ProviderBudgetClaim.scope_key).where(claim_filter)
                ))
                .order_by(ProviderBudgetCounter.period_kind, ProviderBudgetCounter.scope_key)
                .with_for_update(of=ProviderBudgetCounter)
                .execution_options(populate_existing=True)
            )
        }
        claims = list(session.scalars(
            select(ProviderBudgetClaim)
            .where(claim_filter)
            .order_by(
                ProviderBudgetClaim.period_kind, ProviderBudgetClaim.scope_key,
                ProviderBudgetClaim.claim_id,
            )
            .with_for_update(of=ProviderBudgetClaim)
            .execution_options(populate_existing=True)
        ))
        # Reject the entire unit mismatch before applying either period's delta.
        for row in [*counters.values(), *claims]:
            self._require_usd(row.unit)
        now = self.now_factory().astimezone(UTC)
        for claim in claims:
            if claim.status == "reconciled":
                continue
            counter = counters.get(claim.scope_key)
            actual = (
                float(claim.reserved_cost or 0.0)
                if actual_cost_usd is None
                else max(0.0, float(actual_cost_usd))
            )
            if counter is not None:
                reserved = max(0.0, float(claim.reserved_cost or 0.0))
                counter.reserved_cost = round(
                    max(0.0, float(counter.reserved_cost or 0.0) - reserved + actual),
                    6,
                )
            claim.actual_cost = round(actual, 6)
            claim.status = "reconciled"
            claim.reconciled_at = now
        session.flush()

    def admin_projection(self, *, session: Session) -> dict[str, Any]:
        row = session.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        config = (
            row.config_json
            if row is not None and isinstance(row.config_json, dict)
            else {}
        )
        enabled = bool(row is not None and row.enabled)
        now = self.now_factory().astimezone(UTC)
        connections = list(
            session.scalars(
                select(ProviderConnection).order_by(ProviderConnection.connection_id)
            )
        )

        def budget_provider_id(connection: ProviderConnection) -> str:
            connection_config = (
                connection.config_json if isinstance(connection.config_json, dict) else {}
            )
            return str(connection_config.get("provider_id") or connection.connection_id).strip()

        raw_providers = config.get("providers")
        provider_ids = set(raw_providers) if isinstance(raw_providers, dict) else set()
        provider_ids.update(budget_provider_id(connection) for connection in connections)
        counters = list(
            session.scalars(
                select(ProviderBudgetCounter).where(
                    ProviderBudgetCounter.unit == _USD,
                    ProviderBudgetCounter.period_start_at <= now,
                    ProviderBudgetCounter.period_end_at > now,
                )
            )
        )
        warning_ratio = self._warning_ratio(config)
        items: list[dict[str, Any]] = []
        missing_ids: list[str] = []
        active_ids = {
            budget_provider_id(connection) for connection in connections if connection.enabled
        }
        for provider_id in sorted(provider_ids):
            policy = self._resolve_policy(session, config, provider_id)
            if policy is None:
                requires_config = bool(
                    config.get(
                        "require_provider_configuration", DEFAULT_REQUIRE_PROVIDER_CONFIGURATION,
                    )
                )
                if provider_id in active_ids and requires_config:
                    missing_ids.append(provider_id)
                continue
            account_class = str(policy.get("account_class") or "paid")
            for kind, key in (("day", "daily_usd"), ("month", "monthly_usd")):
                limit = self._positive_float(policy.get(key))
                if limit <= 0:
                    if account_class == "paid" and provider_id not in missing_ids:
                        missing_ids.append(provider_id)
                    continue
                counter = next(
                    (
                        candidate
                        for candidate in counters
                        if candidate.provider_id == provider_id
                        and candidate.account_class == account_class
                        and candidate.period_kind == kind
                    ),
                    None,
                )
                reserved = (
                    self._positive_float(counter.reserved_cost)
                    if counter is not None
                    else 0.0
                )
                ratio = reserved / limit
                items.append(
                    {
                        "provider_id": provider_id,
                        "account_class": account_class,
                        "period_kind": kind,
                        "period_start_at": (
                            counter.period_start_at.isoformat() if counter is not None else ""
                        ),
                        "period_end_at": (
                            counter.period_end_at.isoformat() if counter is not None else ""
                        ),
                        "limit_cost_usd": round(limit, 6),
                        "reserved_cost_usd": round(reserved, 6),
                        "remaining_cost_usd": round(max(0.0, limit - reserved), 6),
                        "utilization_ratio": round(ratio, 6),
                        "warning": enabled and ratio >= warning_ratio,
                        "exceeded": enabled and ratio >= 1,
                    }
                )
        status = "disabled" if not enabled else "ok"
        if enabled:
            if missing_ids:
                status = "missing_config"
            if any(item["exceeded"] for item in items):
                status = "exceeded"
            elif any(item["warning"] for item in items) and status == "ok":
                status = "warning"
        return {
            "status": status,
            "warning_ratio": warning_ratio,
            "configured_provider_count": len(
                raw_providers if isinstance(raw_providers, dict) else {}
            ),
            "missing_provider_ids": sorted(missing_ids),
            "items": items,
            "connections": [
                {
                    "provider_id": budget_provider_id(connection),
                    "connection_id": connection.connection_id,
                    "display_name": connection.display_name,
                    "enabled": bool(connection.enabled),
                }
                for connection in connections
            ],
            "generated_at": now.isoformat(),
            "period_timezone": "UTC",
        }

    @staticmethod
    def _resolve_policy(
        session: Session,
        config: dict[str, Any],
        provider_id: str,
    ) -> dict[str, Any] | None:
        providers = config.get("providers")
        provider_policy = providers.get(provider_id) if isinstance(providers, dict) else None
        if not isinstance(provider_policy, dict):
            provider_row = session.get(ProviderConnection, provider_id)
            if provider_row is not None:
                metadata = (
                    provider_row.metadata_json
                    if isinstance(provider_row.metadata_json, dict)
                    else {}
                )
                provider_policy = metadata.get("spend_budget")
                if not isinstance(provider_policy, dict):
                    connection_config = (
                        provider_row.config_json
                        if isinstance(provider_row.config_json, dict)
                        else {}
                    )
                    provider_policy = connection_config.get("spend_budget")
        return provider_policy if isinstance(provider_policy, dict) else None

    @staticmethod
    def _require_usd(unit: str) -> None:
        if unit != _USD:
            raise ProviderExecutionError(
                "provider.budget_configuration_missing",
                "USD Provider budget cannot use a non-USD record",
                retryable=False,
            )

    @staticmethod
    def _begin_sqlite_budget_write(session: Session) -> None:
        connection = session.connection()
        if connection.dialect.name != "sqlite":
            return
        if not connection.connection.driver_connection.in_transaction:
            # SQLite's legacy driver mode does not start a DB transaction for a
            # SELECT or SAVEPOINT. Start the caller's write transaction explicitly
            # so releasing a savepoint cannot commit it, and serialize writers.
            connection.exec_driver_sql("BEGIN IMMEDIATE")

    def _lock_dispatch(self, session: Session, dispatch_key: str) -> None:
        if session.get_bind().dialect.name == "postgresql":
            material = build_postgres_advisory_lock_material(
                "provider-budget-dispatch.v1", dispatch_key,
            )
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:material, 0))"),
                {"material": material},
            )
        else:
            self._begin_sqlite_budget_write(session)

    @staticmethod
    def _ensure_counter(
        session: Session,
        *,
        scope_key: str,
        provider_id: str,
        account_class: str,
        period_kind: str,
        period_start: datetime,
        period_end: datetime,
        limit: float,
    ) -> None:
        values = {
            "scope_key": scope_key,
            "provider_id": provider_id,
            "account_class": account_class,
            "period_kind": period_kind,
            "period_start_at": period_start,
            "period_end_at": period_end,
            "unit": _USD,
            "limit_cost": limit,
            "reserved_cost": 0.0,
            "warning_emitted": False,
        }
        dialect = session.bind.dialect.name if session.bind is not None else ""
        statement = (
            postgres_insert(ProviderBudgetCounter).values(**values)
            if dialect == "postgresql"
            else sqlite_insert(ProviderBudgetCounter).values(**values)
        ).on_conflict_do_nothing(index_elements=[ProviderBudgetCounter.scope_key])
        session.execute(statement)

    @staticmethod
    def _estimate_dispatch_cost(
        request: ProviderExecutionRequest,
        config: dict[str, Any],
    ) -> float:
        try:
            input_tokens = max(
                1,
                int(len(json.dumps(request.input_payload, ensure_ascii=False)) / 4),
            )
        except (TypeError, ValueError):
            input_tokens = 1024
        output_tokens = max(1, int(request.policy.get("max_output_tokens") or 1024))
        # Keep the policy floor. Adapters differ in which output field they use,
        # so reserve against the largest bound carried by the dispatch payload.
        params = request.input_payload.get("params")
        for options in (request.input_payload, params if isinstance(params, dict) else {}):
            for key in ("max_output_tokens", "max_completion_tokens", "max_tokens"):
                value = options.get(key)
                if isinstance(value, int) and not isinstance(value, bool):
                    output_tokens = max(output_tokens, value)
        estimate = estimate_token_cost(
            NormalizedProviderUsage(
                total_input_tokens=input_tokens,
                output_tokens=output_tokens,
                uncached_input_tokens=input_tokens,
                cache_read_tokens=0,
                cache_write_tokens=0,
            ),
            price_input=request.price_input,
            price_output=request.price_output,
            price_cache_read=request.price_cache_read,
            price_cache_write=request.price_cache_write,
        )
        if estimate.total_cost > 0:
            return round(estimate.total_cost, 6)
        return max(
            0.000001,
            float(
                config.get("conservative_unpriced_cost_usd")
                or DEFAULT_CONSERVATIVE_UNPRICED_COST_USD
            ),
        )

    @staticmethod
    def _scope_key(
        *,
        provider_id: str,
        account_class: str,
        period_kind: str,
        period_start: datetime,
    ) -> str:
        return f"{provider_id}:{account_class}:{period_kind}:{period_start.isoformat()}"

    @staticmethod
    def _dispatch_key(
        run: RunRecord,
        provider_id: str,
        model_id: str,
        retry_count: int,
    ) -> str:
        return f"{run.run_id}:{provider_id}:{model_id}:{retry_count}"

    @staticmethod
    def _stable_id(value: str) -> str:
        import hashlib

        return hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]

    @staticmethod
    def _positive_float(value: object) -> float:
        try:
            return max(0.0, float(str(value or 0.0)))
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _warning_ratio(config: dict[str, Any]) -> float:
        try:
            return min(1.0, max(0.01, float(config.get("warning_ratio") or DEFAULT_WARNING_RATIO)))
        except (TypeError, ValueError):
            return DEFAULT_WARNING_RATIO
