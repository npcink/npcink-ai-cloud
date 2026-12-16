from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import and_, or_, select, text
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.adapters.providers.base import (
    ProviderExecutionError,
    ProviderExecutionRequest,
    require_request_context_budget,
)
from app.adapters.providers.compatibility import (
    DEFAULT_OUTPUT_TOKEN_BUDGET,
    OUTPUT_TOKEN_LIMIT_KEYS,
    TEXT_ENDPOINTS,
    NormalizedProviderUsage,
    estimate_provider_input_tokens,
    estimate_token_cost,
)
from app.adapters.providers.registry import EXECUTION_PROVIDER_SOURCE_ROLES
from app.core.db import build_postgres_advisory_lock_material
from app.core.error_taxonomy import PROVIDER_BUDGET_DISPATCH_REPLAYED
from app.core.models import (
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderCallRecord,
    ProviderConnection,
    RunRecord,
    ServiceSetting,
)
from app.domain.catalog.pricing import (
    TEXT_PRICE_CNY,
    CnyTextCostEstimate,
    cny_text_rates,
    estimate_cny_text_cost,
    read_text_price_cny,
)
from app.domain.commercial.currency import CNY_AMOUNT_DECIMAL_PLACES, cny_amount
from app.domain.provider_connections.model_identity import connection_runtime_provider_id
from app.domain.routing.models import FROZEN_TEXT_ROUTES
from app.domain.runtime.provider_budget_policy import (
    CONNECTION_SPEND_BUDGET,
    has_cny_budget_marker,
    invalid_native_budget_container,
    resolve_native_budget_policy,
)

SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET = "provider_account_spend_budget"
DEFAULT_CONSERVATIVE_UNPRICED_COST_USD = 0.05
DEFAULT_WARNING_RATIO = 0.8
DEFAULT_REQUIRE_PROVIDER_CONFIGURATION = True
_USD = "USD"
_CNY = "CNY"


def has_saved_text_price_cny(policy: dict[str, object]) -> bool:
    candidates = policy.get("routing_candidates")
    return isinstance(candidates, list) and any(
        isinstance(item, dict) and TEXT_PRICE_CNY in item for item in candidates
    )


@dataclass(frozen=True, slots=True)
class ProviderBudgetClaimReceipt:
    claim_ids: tuple[str, ...]
    estimated_cost_usd: float
    warning: bool
    replayed: bool = False


@dataclass(frozen=True, slots=True)
class NativeTextBudgetAttempt:
    provider_id: str
    model_id: str
    instance_id: str
    retry_count: int


@dataclass(frozen=True, slots=True)
class NativeTextBudgetClaimReceipt:
    claim_ids: tuple[str, ...]
    estimated_cost_cny: float
    warning: bool
    replayed: bool = False  # an existing receipt is not a new dispatch permit
    dispatch_request: ProviderExecutionRequest | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class NativeTextBudgetSettlement:
    day_claim_id: str
    estimate: CnyTextCostEstimate | None
    replayed: bool
    _consume: Callable[[NativeTextBudgetSettlement, Session, ProviderCallRecord], None] | None = (
        field(default=None, init=False, repr=False, compare=False)
    )

    def consume(self, session: Session, provider_call: ProviderCallRecord) -> CnyTextCostEstimate:
        """Use the original settlement once, inside its call transaction."""
        if self._consume is None or self.estimate is None:
            raise ValueError("native CNY metering requires a live dispatched settlement")
        self._consume(self, session, provider_call)
        return self.estimate


class ProviderBudgetService:
    """Single pre-dispatch spend fuse for every hosted provider attempt."""

    def __init__(self, now_factory: Callable[[], datetime] | None = None) -> None:
        self.now_factory = now_factory or (lambda: datetime.now(UTC))

    def claim_for_dispatch(
        self, *, session: Session, run: RunRecord, provider_id: str, model_id: str,
        request: ProviderExecutionRequest,
    ) -> ProviderBudgetClaimReceipt | None:
        """Only a new reservation is a permit; an existing row is not proof of no send."""
        receipt = self.reserve_legacy(
            session=session, run=run, provider_id=provider_id, model_id=model_id, request=request,
        )
        if receipt is None:
            # Closing/removing a budget must not revive an already committed claim.
            # A genuinely unbudgeted attempt needs no new lock or written dedup state.
            key = self._dispatch_key(
                run, provider_id, model_id, request.retry_count, request.budget_attempt_id,
            )
            replayed = self._replay(session, key, unit=_USD, lock=False) is not None
        else:
            replayed = receipt.replayed
        if replayed:
            raise ProviderExecutionError(
                PROVIDER_BUDGET_DISPATCH_REPLAYED,
                "provider dispatch already has a budget receipt; not sent again",
            )
        return receipt

    def require_fresh_source_group(
        self, *, session: Session, run: RunRecord, provider_ids: tuple[str, ...],
    ) -> None:
        """Keep a repeat fan-out from selecting a different subset of funded sources."""
        self._lock_dispatch(session, f"source-group:{run.run_id}")
        if session.scalar(select(ProviderBudgetClaim.claim_id).where(
            ProviderBudgetClaim.run_id == run.run_id,
            ProviderBudgetClaim.provider_id.in_(provider_ids),
        ).limit(1)) is not None:
            raise ProviderExecutionError(
                PROVIDER_BUDGET_DISPATCH_REPLAYED,
                "provider dispatch already has a budget receipt; not sent again",
            )

    def reserve_legacy(
        self,
        *,
        session: Session,
        run: RunRecord,
        provider_id: str,
        model_id: str,
        request: ProviderExecutionRequest,
    ) -> ProviderBudgetClaimReceipt | None:
        """Idempotent reservation; callers that may send must use claim_for_dispatch."""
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

        dispatch_key = self._dispatch_key(
            run, provider_id, model_id, request.retry_count, request.budget_attempt_id,
        )
        prior = self._replay(session, dispatch_key, unit=_USD)
        if prior is not None:
            return ProviderBudgetClaimReceipt(*prior, warning=False, replayed=True)
        estimated_cost = self._estimate_dispatch_cost(request, config)
        with session.begin_nested():
            claim_ids, warning = self._reserve_new_dispatch(
                session=session, run=run, dispatch_key=dispatch_key, provider_id=provider_id,
                account_class=account_class, daily_limit=daily_limit, monthly_limit=monthly_limit,
                estimated_cost=estimated_cost, warning_ratio=self._warning_ratio(config), unit=_USD,
            )
        return ProviderBudgetClaimReceipt(claim_ids, estimated_cost, warning)

    def validate_native_text_chain(
        self, *, execution_kind: str, policy: dict[str, object],
        routes: Sequence[tuple[NativeTextBudgetAttempt, str, int | None]],
    ) -> None:
        """Reject mixed or altered routes before any candidate can be sent."""
        saved = policy.get("routing_candidates")
        evidence = policy.get("routing_explainability")
        frozen = policy.get(FROZEN_TEXT_ROUTES)
        order = [attempt.instance_id for attempt, _, _ in routes]
        if (
            not routes or not isinstance(saved, list) or len(saved) != len(routes)
            or not isinstance(frozen, dict) or len(frozen) != len(routes)
            or not isinstance(evidence, dict) or evidence.get("candidate_order") != order
        ):
            raise self._native_budget_error("CNY chain requires the frozen text candidate order")
        for (attempt, endpoint, context_window), snapshot in zip(routes, saved, strict=True):
            if (
                not isinstance(snapshot, dict)
                or (snapshot.get("instance_id"), snapshot.get("endpoint_variant"),
                    snapshot.get("context_window")) != (attempt.instance_id, endpoint, context_window)
            ):
                raise self._native_budget_error("CNY chain requires the frozen text candidates")
            self._native_route(execution_kind, policy, attempt)

    def native_text_limits(
        self, session: Session, provider_ids: Iterable[str],
    ) -> tuple[dict[str, dict[str, Any]], float]:
        """Resolve static policy only; occupancy is checked by the actual reservation."""
        row = session.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        config = row.config_json if row is not None and row.enabled else None
        if not isinstance(config, dict) or invalid_native_budget_container(config):
            raise self._native_budget_error("valid explicit CNY day and month limits are required")
        providers = config.get("providers", {})
        by_source: dict[str, list[tuple[object, ...]]] = {}
        provider_ids = tuple(dict.fromkeys(provider_ids))
        if any(provider_id not in providers for provider_id in provider_ids):
            # Explicit settings, including a bad value, never need their fallback read.
            connections = session.execute(select(
                ProviderConnection.connection_id,
                ProviderConnection.metadata_json,
                ProviderConnection.config_json,
            ).where(
                ProviderConnection.enabled.is_(True),
                ProviderConnection.source_role.in_(EXECUTION_PROVIDER_SOURCE_ROLES),
            )).tuples()
            by_source = self._native_connection_budget_sources(connections)
        policies = {}
        for provider_id in provider_ids:
            policy = resolve_native_budget_policy(
                providers, provider_id, by_source.get(provider_id, []),
            )
            if policy is None or policy["status"] != "ready":
                raise self._native_budget_error(
                    "valid explicit CNY day and month limits are required",
                )
            policies[provider_id] = policy
        return policies, self._warning_ratio(config)

    def claim_native_text(
        self, *, session: Session, run: RunRecord, provider_id: str,
        request: ProviderExecutionRequest,
    ) -> NativeTextBudgetClaimReceipt:
        """Isolated CNY admission seam; not called by a Provider dispatch path."""
        attempt = NativeTextBudgetAttempt(
            provider_id, request.model_id, request.instance_id, request.retry_count,
        )
        if (
            request.run_id != run.run_id or request.site_id != run.site_id
            or request.execution_kind != "text"
        ):
            raise self._native_budget_error("CNY reservation requires a matching text request")
        dispatch_key, quote, quote_tag, endpoint = self._native_identity(run, attempt)
        if request.endpoint_variant != endpoint:
            raise self._native_budget_error("CNY request does not match the frozen text protocol")
        if any(rate is not None for rate in (
            request.price_input, request.price_output, request.price_cache_read,
            request.price_cache_write,
        )) or request.budget_minimum_cost_usd != 0:
            raise self._native_budget_error("CNY text request cannot include legacy USD prices")
        dispatch_request, output_tokens = self._normalize_native_request(request)
        policies, warning_ratio = self.native_text_limits(session, (provider_id,))
        policy = policies[provider_id]
        account_class = policy["account_class"]
        daily_limit = cny_amount(policy["daily_cny"])
        monthly_limit = cny_amount(policy["monthly_cny"])
        prior = self._replay(session, dispatch_key, unit=_CNY, quote_tag=quote_tag)
        if prior is not None:
            return NativeTextBudgetClaimReceipt(*prior, warning=False, replayed=True)
        rates = cny_text_rates(quote)
        # Reserve at the worst input rate even when the vendor reports a cache hit/write.
        max_input_rate = max(
            rate for key, rate in rates.items() if key != "price_output" and rate is not None
        )
        context = require_request_context_budget(dispatch_request)
        estimated_input_tokens = (
            context.estimated_input_tokens if context is not None
            else estimate_provider_input_tokens(
                dispatch_request.input_payload,
                endpoint_variant=dispatch_request.endpoint_variant,
            )
        )
        input_tokens = max(1, estimated_input_tokens)
        usage = NormalizedProviderUsage(
            total_input_tokens=input_tokens, uncached_input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=0, cache_write_tokens=0,
        )
        estimate = estimate_cny_text_cost(usage, {**quote, "price_input": max_input_rate})
        if estimate.amount_cny is None:
            raise self._native_budget_error("CNY reservation has no exact cost estimate")
        # Only budget changes belong to this savepoint, not the outer run transaction.
        with session.begin_nested():
            claim_ids, warning = self._reserve_new_dispatch(
                session=session, run=run, dispatch_key=dispatch_key, provider_id=provider_id,
                account_class=account_class, daily_limit=daily_limit, monthly_limit=monthly_limit,
                estimated_cost=cny_amount(estimate.amount_cny),
                warning_ratio=warning_ratio,
                unit=_CNY, quote_tag=quote_tag,
            )
        return NativeTextBudgetClaimReceipt(
            claim_ids, estimate.amount_cny, warning, dispatch_request=dispatch_request,
        )

    def _replay(
        self, session: Session, dispatch_key: str, *, unit: str, quote_tag: str = "",
        lock: bool = True,
    ) -> tuple[tuple[str, ...], float] | None:
        if lock:
            self._lock_dispatch(session, dispatch_key)
        # Read after serialization: the winner may have used a different UTC period.
        prior = list(session.execute(
            select(ProviderBudgetClaim, ProviderBudgetCounter.unit)
            .outerjoin(
                ProviderBudgetCounter,
                ProviderBudgetCounter.scope_key == ProviderBudgetClaim.scope_key,
            )
            .where(ProviderBudgetClaim.dispatch_key.in_(
                (f"{dispatch_key}:day", f"{dispatch_key}:month"),
            ))
            .order_by(ProviderBudgetClaim.period_kind)
            .execution_options(populate_existing=True)
        ))
        if not prior:
            return None
        for claim, counter_unit in prior:
            self._require_unit(claim.unit, unit)
            if counter_unit is not None:
                self._require_unit(counter_unit, unit)
        if unit == _CNY and (
            len(prior) != 2 or any(
                counter_unit is None
                or claim.claim_id != self._claim_id(dispatch_key, period, quote_tag)
                for (claim, counter_unit), period in zip(prior, ("day", "month"), strict=True)
            )
        ):
            raise self._native_budget_error("CNY replay does not match the two frozen claims")
        return tuple(claim.claim_id for claim, _ in prior), max(
            float(claim.reserved_cost) for claim, _ in prior
        )

    def _reserve_new_dispatch(
        self,
        *,
        session: Session,
        run: RunRecord,
        dispatch_key: str,
        provider_id: str,
        account_class: str,
        daily_limit: float | Decimal,
        monthly_limit: float | Decimal,
        estimated_cost: float | Decimal,
        warning_ratio: float,
        unit: str,
        quote_tag: str = "",
    ) -> tuple[tuple[str, ...], bool]:
        now = self.now_factory().astimezone(UTC)
        periods = self._periods(now)

        proposed: list[tuple[ProviderBudgetCounter, float | Decimal, float | Decimal]] = []
        for (period_kind, period_start, period_end), limit in zip(
            periods, (daily_limit, monthly_limit), strict=True,
        ):
            if limit <= 0:
                continue
            scope_key = self._scope_key(
                provider_id=provider_id,
                account_class=account_class,
                period_kind=period_kind,
                period_start=period_start, unit=unit,
            )
            self._ensure_counter(
                session,
                scope_key=scope_key,
                provider_id=provider_id,
                account_class=account_class,
                period_kind=period_kind,
                period_start=period_start,
                period_end=period_end,
                limit=float(limit), unit=unit,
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
            self._require_unit(counter.unit, unit)
            occupied = float(counter.reserved_cost or 0.0)
            next_total = (
                cny_amount(occupied) + estimated_cost
                if isinstance(estimated_cost, Decimal) else occupied + estimated_cost
            )
            proposed.append((counter, next_total, limit))

        if any(total > limit for _, total, limit in proposed):
            raise ProviderExecutionError(
                "provider.budget_exceeded",
                f"provider spend budget exhausted for {provider_id}",
                retryable=False,
            )

        warning = False
        claim_ids: list[str] = []
        for counter, total, limit in proposed:
            # Policy edits apply to the current period without resetting usage.
            counter.limit_cost = float(limit)
            if isinstance(total, Decimal):
                counter.reserved_cost = self._store_cny(total)
                period_warning = total >= Decimal(str(warning_ratio)) * Decimal(str(limit))
            else:
                counter.reserved_cost = round(total, 6)
                period_warning = counter.reserved_cost / max(float(limit), 1e-9) >= warning_ratio
            warning = warning or period_warning
            if period_warning:
                counter.warning_emitted = True
            claim_id = self._claim_id(dispatch_key, counter.period_kind, quote_tag)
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
                    unit=unit,
                    reserved_cost=float(estimated_cost),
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
        return tuple(claim_ids), warning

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
        counters, claims = self._lock_claims(session, claim_ids)
        self._apply_settlement(counters, claims, unit=_USD, amount=actual_cost_usd)
        session.flush()

    @contextmanager
    def native_text_settlement(
        self, *, session: Session, run: RunRecord, attempt: NativeTextBudgetAttempt,
        claim_ids: tuple[str, ...], usage: NormalizedProviderUsage | None,
        endpoint_variant: str | None = None,
        dispatch_request: ProviderExecutionRequest | None = None, dispatched: bool = True,
    ) -> Iterator[NativeTextBudgetSettlement]:
        """Hold the attempt and its original periods through local result metering."""
        dispatch_key, quote, quote_tag, endpoint = self._native_identity(run, attempt)
        if dispatched and endpoint_variant != endpoint:
            raise self._native_budget_error("CNY result does not match the frozen text protocol")
        expected = tuple(self._claim_id(dispatch_key, period, quote_tag)
                         for period in ("day", "month"))
        if len(claim_ids) != 2 or set(claim_ids) != set(expected):
            raise self._native_budget_error(
                "CNY settlement requires the two claims for this attempt",
            )
        if not dispatched and usage is not None:
            raise ValueError("a CNY attempt with reported usage cannot be released")
        self._lock_dispatch(session, dispatch_key)
        # Begin the write transaction before the savepoint on SQLite. As in
        # admission, an outer failure receipt must not commit partial changes.
        with session.begin_nested() as transaction:
            counters, claims = self._lock_claims(session, expected)
            status = self._validate_native_pair(run, attempt, dispatch_key, counters, claims)
            terminal = "reconciled" if dispatched else "released"
            if status == terminal:
                yield NativeTextBudgetSettlement(expected[0], None, replayed=True)
                return
            if status != "claimed":
                raise self._native_budget_error("CNY attempt already has a different disposition")
            estimate = None
            if dispatched:
                # A replay can return an existing result, but cannot create the first one.
                if (
                    not isinstance(dispatch_request, ProviderExecutionRequest)
                    or dispatch_request.skip_legacy_text_cost is not True
                    or type(dispatch_request.retry_count) is not int
                    or (
                        dispatch_request.run_id, dispatch_request.site_id,
                        dispatch_request.execution_kind, dispatch_request.endpoint_variant,
                        dispatch_request.model_id, dispatch_request.instance_id,
                        dispatch_request.retry_count,
                    ) != (run.run_id, run.site_id, "text", endpoint,
                          attempt.model_id, attempt.instance_id, attempt.retry_count)
                ):
                    raise self._native_budget_error(
                        "CNY result requires a fresh matching dispatch request",
                    )
                if usage is not None and not usage.is_complete():
                    raise self._native_budget_error("invalid normalized CNY usage")
                estimate = (estimate_cny_text_cost(usage, quote) if usage is not None
                            else CnyTextCostEstimate(None, "usage_missing"))
                if estimate.mode == "invalid_quote":
                    raise self._native_budget_error(
                        "actual CNY cost exceeds exact storage capacity",
                    )
            self._apply_settlement(
                counters, claims, unit=_CNY,
                amount=estimate.amount_cny if estimate is not None else 0.0,
                status=terminal,
            )
            session.flush()
            settlement = NativeTextBudgetSettlement(expected[0], estimate, replayed=False)
            consumed = False
            if dispatched:
                identity = (
                    run.run_id, attempt.provider_id, attempt.model_id, attempt.instance_id,
                    attempt.retry_count, usage.total_input_tokens if usage is not None else 0,
                    usage.output_tokens if usage is not None else 0,
                )

                def consume(
                    proof: NativeTextBudgetSettlement, db: Session, call: ProviderCallRecord,
                ) -> None:
                    nonlocal consumed
                    if (
                        consumed or proof is not settlement or db is not session
                        or db.get_nested_transaction() is not transaction
                        or not transaction.is_active
                        or (call.run_id, call.provider_id, call.model_id,
                            call.instance_id, call.retry_count, call.tokens_in, call.tokens_out,
                        ) != identity
                    ):
                        raise ValueError(
                            "native CNY metering requires the original unused settlement",
                        )
                    consumed = True

                object.__setattr__(settlement, "_consume", consume)
            try:
                yield settlement
                if dispatched and not consumed:
                    raise ValueError("native CNY settlement completed without call metering")
            finally:
                object.__setattr__(settlement, "_consume", None)

    def release_native_text_before_dispatch(
        self, *, session: Session, run: RunRecord, attempt: NativeTextBudgetAttempt,
        claim_ids: tuple[str, ...],
    ) -> None:
        """Use only when the caller can prove there was no dispatch, not on timeout."""
        with self.native_text_settlement(
            session=session, run=run, attempt=attempt, claim_ids=claim_ids,
            usage=None, dispatched=False,
        ):
            pass

    @staticmethod
    def _lock_claims(
        session: Session, claim_ids: tuple[str, ...],
    ) -> tuple[dict[str, ProviderBudgetCounter], list[ProviderBudgetClaim]]:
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
        return counters, claims

    def _validate_native_pair(
        self, run: RunRecord, attempt: NativeTextBudgetAttempt, dispatch_key: str,
        counters: dict[str, ProviderBudgetCounter], claims: list[ProviderBudgetClaim],
    ) -> str:
        def invalid() -> ProviderExecutionError:
            return self._native_budget_error("incomplete or inconsistent CNY budget evidence")

        if len(counters) != 2 or [row.period_kind for row in claims] != ["day", "month"]:
            raise invalid()
        day, month = claims
        if (
            day.status != month.status or day.reserved_cost != month.reserved_cost
            or day.actual_cost != month.actual_cost or day.account_class != month.account_class
            or (day.status == "claimed" and day.actual_cost is not None)
            or (day.status == "released" and day.actual_cost != 0.0)
        ):
            raise invalid()
        starts = []
        for claim in claims:
            counter = counters.get(claim.scope_key)
            if counter is None or (
                claim.unit != _CNY or counter.unit != _CNY
                or claim.dispatch_key != f"{dispatch_key}:{claim.period_kind}"
                or (claim.run_id, claim.account_id) != (run.run_id, run.account_id)
                or claim.provider_id != attempt.provider_id
                or counter.provider_id != claim.provider_id
                or counter.account_class != claim.account_class
                or counter.period_kind != claim.period_kind
            ):
                raise invalid()
            start = counter.period_start_at
            start = start.astimezone(UTC) if start.tzinfo else start.replace(tzinfo=UTC)
            starts.append(start)
            if start != start.replace(hour=0, minute=0, second=0, microsecond=0) or (
                self._scope_key(provider_id=claim.provider_id, account_class=claim.account_class,
                                period_kind=claim.period_kind, period_start=start, unit=_CNY)
                != claim.scope_key
            ):
                raise invalid()
        if starts[0].replace(day=1) != starts[1]:
            raise invalid()
        return day.status

    def _apply_settlement(
        self, counters: dict[str, ProviderBudgetCounter], claims: list[ProviderBudgetClaim],
        *, unit: str, amount: float | None, status: str = "reconciled",
    ) -> None:
        # Reject the entire unit mismatch before applying either period's delta.
        for row in [*counters.values(), *claims]:
            self._require_unit(row.unit, unit)
        now = self.now_factory().astimezone(UTC)
        for claim in claims:
            if claim.status == "reconciled":
                continue
            counter = counters.get(claim.scope_key)
            if unit == _CNY:
                if counter is None:
                    raise self._native_budget_error("missing CNY budget counter")
                occupied = cny_amount(counter.reserved_cost)
                reserved = cny_amount(claim.reserved_cost)
                if occupied < reserved:
                    raise self._native_budget_error(
                        "CNY budget no longer holds the reserved amount",
                    )
                if amount is not None:
                    # No policy cap here: measured spend may exceed its estimate and limits.
                    total = occupied - reserved + cny_amount(amount)
                    counter.reserved_cost = self._store_cny(total)
                claim.actual_cost = amount
            else:
                # Preserve the frozen USD contract, including unknown and missing counter.
                actual = (float(claim.reserved_cost or 0.0) if amount is None
                          else max(0.0, float(amount)))
                if counter is not None:
                    reserved_usd = max(0.0, float(claim.reserved_cost or 0.0))
                    counter.reserved_cost = round(
                        max(0.0, float(counter.reserved_cost or 0.0) - reserved_usd + actual), 6,
                    )
                claim.actual_cost = round(actual, 6)
            claim.status = status
            claim.reconciled_at = now

    @staticmethod
    def _periods(now: datetime) -> tuple[tuple[str, datetime, datetime], ...]:
        day = datetime(now.year, now.month, now.day, tzinfo=UTC)
        month = day.replace(day=1)
        next_month = (
            month.replace(year=month.year + 1, month=1)
            if month.month == 12
            else month.replace(month=month.month + 1)
        )
        return ("day", day, day + timedelta(days=1)), ("month", month, next_month)

    def admin_projection(self, *, session: Session) -> dict[str, Any]:
        row = session.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        raw_config = row.config_json if row is not None else {}
        config = raw_config if isinstance(raw_config, dict) else {}
        enabled = bool(row is not None and row.enabled)
        now = self.now_factory().astimezone(UTC)
        periods = self._periods(now)
        connections = list(
            session.scalars(
                select(ProviderConnection).order_by(
                    ProviderConnection.connection_id,
                )
            )
        )
        by_id = {connection.connection_id: connection for connection in connections}

        native_sources = self._native_connection_budget_sources(
            (connection.connection_id, connection.metadata_json, connection.config_json)
            for connection in connections
            if connection.enabled and connection.source_role in EXECUTION_PROVIDER_SOURCE_ROLES
        )

        raw_providers = config.get("providers")
        providers = raw_providers if isinstance(raw_providers, dict) else {}
        provider_ids = set(providers) | {
            self._connection_provider_id(connection) for connection in connections
        }
        active_ids = {
            self._connection_provider_id(connection)
            for connection in connections if connection.enabled
        }
        counters = list(
            session.scalars(
                select(ProviderBudgetCounter).where(
                    or_(
                        and_(
                            ProviderBudgetCounter.period_start_at <= now,
                            ProviderBudgetCounter.period_end_at > now,
                        ),
                        *(
                            ProviderBudgetCounter.scope_key.like(
                                f"cny:%:{kind}:{start.isoformat()}"
                            )
                            for kind, start, _ in periods
                        ),
                    )
                )
            )
        )
        by_provider: dict[str, list[ProviderBudgetCounter]] = {}
        for counter in counters:
            by_provider.setdefault(counter.provider_id, []).append(counter)
        by_scope = {counter.scope_key: counter for counter in counters}
        cny_counters = {
            r.provider_id
            for r in counters
            if r.scope_key.startswith("cny:")
            and any(
                r.scope_key.endswith(f":{kind}:{start.isoformat()}") for kind, start, _ in periods
            )
        }
        provider_ids.update(cny_counters)
        warning_ratio = self._warning_ratio(config)
        items: list[dict[str, Any]] = []
        issues: list[dict[str, Any]] = []
        missing_ids: set[str] = set()
        malformed_container = invalid_native_budget_container(raw_config) and (
            bool(cny_counters) or has_cny_budget_marker(raw_config) or any(
                has_cny_budget_marker(value)
                for sources in native_sources.values() for source in sources for value in source
            )
        )
        if malformed_container:
            issues.append({"provider_id": None, "unit": _CNY, "status": "invalid_config"})

        def issue(provider_id: str, unit: str | None, status: str) -> None:
            missing_ids.add(provider_id)
            issues.append({"provider_id": provider_id, "unit": unit, "status": status})

        for provider_id in sorted(provider_ids) if not malformed_container else ():
            native = resolve_native_budget_policy(
                providers, provider_id, native_sources.get(provider_id, []),
                has_counter=provider_id in cny_counters,
            )
            if native is not None:
                if native["status"] != "ready":
                    issue(provider_id, native["unit"], native["status"])
                    continue
                policy, unit = native, _CNY
            else:
                # Preserve the old USD read fallback, but never consume a
                # CNY-marked retired or diagnostic row as a USD policy.
                legacy_policy = self._effective_budget_policy(
                    providers.get(provider_id),
                    self._stored_connection_budget_sources(by_id.get(provider_id)),
                )
                if legacy_policy is None or has_cny_budget_marker(legacy_policy):
                    if provider_id in active_ids and bool(config.get(
                        "require_provider_configuration", DEFAULT_REQUIRE_PROVIDER_CONFIGURATION,
                    )):
                        missing_ids.add(provider_id)
                    continue
                policy, unit = legacy_policy, _USD
            account_class = str(policy.get("account_class") or "paid").strip()
            for kind, start, end in periods:
                if native is not None:
                    limit = cny_amount(native["daily_cny" if kind == "day" else "monthly_cny"])
                else:
                    limit = self._positive_float(
                        policy.get("daily_usd" if kind == "day" else "monthly_usd")
                    )
                if limit <= 0:
                    if account_class == "paid":
                        missing_ids.add(provider_id)
                    continue
                scoped = by_provider.get(provider_id, [])
                if unit == _CNY:
                    scope = self._scope_key(
                        provider_id=provider_id,
                        account_class=account_class,
                        period_kind=kind,
                        period_start=start,
                        unit=unit,
                    )
                    same_period = [
                        r
                        for r in scoped
                        if r.unit == _CNY
                        and r.period_kind == kind
                        and r.account_class == account_class
                    ]
                    counter = by_scope.get(scope)
                    if (counter is None and same_period) or (
                        counter is not None
                        and (
                            (
                                counter.provider_id,
                                counter.unit,
                                counter.account_class,
                                counter.period_kind,
                            )
                            != (provider_id, unit, account_class, kind)
                            or self._budget_utc(counter.period_start_at) != start
                            or self._budget_utc(counter.period_end_at) != end
                        )
                    ):
                        issue(provider_id, unit, "invalid_counter")
                        continue
                    try:
                        reserved = cny_amount(counter.reserved_cost if counter is not None else 0)
                    except (InvalidOperation, ValueError):
                        issue(provider_id, unit, "invalid_counter")
                        continue
                else:
                    counter = next(
                        (
                            r
                            for r in scoped
                            if r.unit == _USD
                            and not r.scope_key.startswith("cny:")
                            and r.account_class == account_class
                            and r.period_kind == kind
                        ),
                        None,
                    )
                    reserved = (
                        self._positive_float(counter.reserved_cost) if counter is not None else 0.0
                    )
                digits = CNY_AMOUNT_DECIMAL_PLACES if unit == _CNY else 6
                ratio = float(reserved / limit)
                totals = {
                    "limit_cost": round(float(limit), digits),
                    "reserved_cost": round(float(reserved), digits),
                    "remaining_cost": round(float(max(0, limit - reserved)), digits),
                }
                items.append(
                    {
                        "provider_id": provider_id,
                        "account_class": account_class,
                        "period_kind": kind,
                        "period_start_at": start.isoformat()
                        if unit == _CNY
                        else (counter.period_start_at.isoformat() if counter is not None else ""),
                        "period_end_at": end.isoformat()
                        if unit == _CNY
                        else (counter.period_end_at.isoformat() if counter is not None else ""),
                        "unit": unit,
                        **{f"{name}_{unit.lower()}": val for name, val in totals.items()},
                        "utilization_ratio": round(ratio, 6),
                        "warning": enabled and ratio >= warning_ratio,
                        "exceeded": enabled and ratio >= 1,
                    }
                )
        status = "disabled" if not enabled else "ok"
        if enabled:
            if missing_ids or issues:
                status = "missing_config"
            if any(item["exceeded"] for item in items):
                status = "exceeded"
            elif any(item["warning"] for item in items) and status == "ok":
                status = "warning"
        return {
            "status": status,
            "warning_ratio": warning_ratio,
            "configured_provider_count": len(providers),
            "missing_provider_ids": sorted(missing_ids),
            "configuration_issues": issues,
            "legacy_write_allowed": not self.has_cny_budget_state(session, row, connections),
            "items": items,
            "connections": [
                {
                    "provider_id": self._connection_provider_id(connection),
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
    def _budget_utc(value: datetime) -> datetime:
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)

    @staticmethod
    def _connection_provider_id(connection: ProviderConnection) -> str:
        config = connection.config_json if isinstance(connection.config_json, dict) else {}
        return connection_runtime_provider_id(connection.connection_id, config)

    @classmethod
    def _native_connection_budget_sources(
        cls, connections: Iterable[tuple[str, object, object]],
    ) -> dict[str, list[tuple[object, ...]]]:
        by_provider: dict[str, list[tuple[object, ...]]] = {}
        for connection_id, metadata, raw_config in connections:
            config = raw_config if isinstance(raw_config, dict) else {}
            provider_id = connection_runtime_provider_id(connection_id, config)
            if provider_id:
                by_provider.setdefault(provider_id, []).append(
                    cls._connection_budget_sources(metadata, config),
                )
        return by_provider

    @staticmethod
    def _connection_budget_sources(metadata: object, config: object) -> tuple[object, ...]:
        # Distinguish a missing override from an explicitly damaged value.
        return tuple(
            value[CONNECTION_SPEND_BUDGET] for value in (metadata, config)
            if isinstance(value, dict) and CONNECTION_SPEND_BUDGET in value
        )

    @classmethod
    def _stored_connection_budget_sources(
        cls, connection: ProviderConnection | None,
    ) -> tuple[object, ...]:
        if connection is None:
            return ()
        return cls._connection_budget_sources(connection.metadata_json, connection.config_json)

    @staticmethod
    def _effective_budget_policy(
        saved: object, sources: tuple[object, ...]
    ) -> dict[str, Any] | None:
        return next((value for value in (saved, *sources) if isinstance(value, dict)), None)

    @staticmethod
    def _resolve_policy(
        session: Session,
        config: dict[str, Any],
        provider_id: str,
    ) -> dict[str, Any] | None:
        def candidates() -> Iterator[object]:
            providers = config.get("providers")
            if isinstance(providers, dict):
                yield providers.get(provider_id)
            connection = session.get(ProviderConnection, provider_id)
            yield from ProviderBudgetService._stored_connection_budget_sources(connection)

        for candidate in candidates():
            # A damaged CNY container cannot be skipped to find a legacy USD policy.
            if has_cny_budget_marker(candidate):
                raise ProviderExecutionError(
                    "provider.budget_configuration_missing",
                    "legacy provider dispatch requires a USD spend budget",
                    retryable=False,
                )
            if isinstance(candidate, dict):
                return candidate
        return None

    @staticmethod
    def has_cny_budget_state(
        session: Session,
        row: ServiceSetting | None,
        connections: list[ProviderConnection] | None = None,
    ) -> bool:
        if row is not None and has_cny_budget_marker(row.config_json):
            return True
        if connections is None:
            connections = list(session.scalars(select(ProviderConnection)))
        if any(
            has_cny_budget_marker(sources)
            for connection in connections
            for sources in ProviderBudgetService._stored_connection_budget_sources(connection)
        ):
            return True
        return bool(
            session.scalar(
                select(ProviderBudgetCounter.scope_key)
                .where(
                    or_(
                        ProviderBudgetCounter.unit == _CNY,
                        ProviderBudgetCounter.scope_key.like("cny:%"),
                    )
                )
                .limit(1)
            )
            or session.scalar(
                select(ProviderBudgetClaim.claim_id)
                .where(
                    or_(
                        ProviderBudgetClaim.unit == _CNY,
                        ProviderBudgetClaim.dispatch_key.like("cny:%"),
                    )
                )
                .limit(1)
            )
        )

    def lock_legacy_settings_row(self, session: Session) -> ServiceSetting | None:
        self._begin_sqlite_budget_write(session)

        def locked_row() -> ServiceSetting | None:
            return session.get(
                ServiceSetting,
                SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                with_for_update=True,
                populate_existing=True,
            )

        row = locked_row()
        if row is None and session.get_bind().dialect.name == "postgresql":
            # FOR UPDATE cannot lock a missing row. Serialize initial inserts on
            # the existing primary key, then re-read whoever won before checking.
            session.execute(
                postgres_insert(ServiceSetting)
                .values(
                    setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                    setting_kind="runtime",
                    enabled=False,
                    config_json={},
                    status="missing_config",
                )
                .on_conflict_do_nothing(index_elements=[ServiceSetting.setting_id])
            )
            row = locked_row()
        return row

    @staticmethod
    def _require_unit(unit: str, expected: str) -> None:
        if unit != expected:
            raise ProviderExecutionError(
                "provider.budget_configuration_missing",
                f"{expected} Provider budget cannot use a non-{expected} record",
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
        unit: str,
    ) -> None:
        values = {
            "scope_key": scope_key,
            "provider_id": provider_id,
            "account_class": account_class,
            "period_kind": period_kind,
            "period_start_at": period_start,
            "period_end_at": period_end,
            "unit": unit,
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
        output_tokens = ProviderBudgetService._output_bound(request)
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
            request.budget_minimum_cost_usd,
            float(
                config.get("conservative_unpriced_cost_usd")
                or DEFAULT_CONSERVATIVE_UNPRICED_COST_USD
            ),
        )

    @staticmethod
    def _normalize_native_request(
        request: ProviderExecutionRequest,
    ) -> tuple[ProviderExecutionRequest, int]:
        """Return one bounded request shape for context, reservation and provider wire use."""
        payload = dict(request.input_payload)
        params = payload.get("params")
        if isinstance(params, dict):
            params = dict(params)
            payload["params"] = params
        else:
            params = {}
        policy = dict(request.policy)
        output_tokens: int | None = None
        wire_key = "max_output_tokens" if request.endpoint_variant == "responses" else "max_tokens"
        for options in (payload, params, policy):
            # Arbitrary wire extras can override the only trusted bound.
            if options.get("extra") not in (None, {}) or (
                "n" in options and (type(options["n"]) is not int or options["n"] != 1)
            ):
                raise ProviderBudgetService._native_budget_error("unbounded CNY text options")
            for key in OUTPUT_TOKEN_LIMIT_KEYS:
                if key not in options:
                    continue
                value = options.pop(key)
                if type(value) is not int or not 1 <= value <= 2_147_483_647:
                    raise ProviderBudgetService._native_budget_error("invalid CNY text options")
                if output_tokens is not None and output_tokens != value:
                    raise ProviderBudgetService._native_budget_error("conflicting CNY text options")
                output_tokens = value
                if (
                    request.endpoint_variant == "chat_completions"
                    and key == "max_completion_tokens"
                ):
                    wire_key = key
        if output_tokens is None:
            output_tokens = DEFAULT_OUTPUT_TOKEN_BUDGET
        payload[wire_key] = output_tokens
        return replace(
            request, input_payload=payload, policy=policy, skip_legacy_text_cost=True,
        ), output_tokens

    @staticmethod
    def _output_bound(request: ProviderExecutionRequest) -> int:
        output_tokens = max(
            1, int(request.policy.get("max_output_tokens") or DEFAULT_OUTPUT_TOKEN_BUDGET)
        )
        params = request.input_payload.get("params")
        for options in (request.input_payload, params if isinstance(params, dict) else {}):
            for key in OUTPUT_TOKEN_LIMIT_KEYS:
                value = options.get(key)
                if isinstance(value, int) and not isinstance(value, bool):
                    output_tokens = max(output_tokens, value)
        return output_tokens

    @staticmethod
    def _native_budget_error(message: str) -> ProviderExecutionError:
        return ProviderExecutionError(
            "provider.budget_configuration_missing", message, retryable=False,
        )

    def _store_cny(self, amount: Decimal) -> float:
        try:
            return float(cny_amount(amount))
        except (InvalidOperation, ValueError):
            raise self._native_budget_error("CNY budget total cannot be stored exactly") from None

    def _native_route(
        self, execution_kind: str, policy: dict[str, object], attempt: NativeTextBudgetAttempt,
    ) -> tuple[dict[str, object], dict[str, float | None], str, str]:
        route = (attempt.provider_id, attempt.model_id, attempt.instance_id)
        if (
            execution_kind != "text" or not all(route)
            or type(attempt.retry_count) is not int or not 0 <= attempt.retry_count <= 2_147_483_647
        ):
            raise self._native_budget_error("CNY attempt requires a complete route and retry")
        saved = policy.get("routing_candidates")
        snapshots = [
            item for item in (saved if isinstance(saved, list) else [])
            if isinstance(item, dict) and item.get("instance_id") == attempt.instance_id
        ]
        if len(snapshots) != 1 or (
            snapshots[0].get("provider_id"), snapshots[0].get("model_id"),
        ) != route[:2]:
            raise self._native_budget_error("CNY attempt requires a matching frozen text candidate")
        snapshot = snapshots[0]
        endpoint = snapshot.get("endpoint_variant")
        frozen = policy.get(FROZEN_TEXT_ROUTES)
        proof = frozen.get(attempt.instance_id) if isinstance(frozen, dict) else None
        if (
            not isinstance(endpoint, str) or endpoint not in TEXT_ENDPOINTS
            or not isinstance(proof, str) or re.fullmatch(r"[0-9a-f]{64}", proof) is None
        ):
            raise self._native_budget_error("CNY attempt requires a frozen text protocol and route")
        quote = read_text_price_cny(snapshot)
        try:
            if quote is None:
                raise ValueError("missing snapshot")
            rates = cny_text_rates(quote)
            if rates["price_input"] is None or rates["price_output"] is None:
                raise ValueError("partial snapshot")
        except (InvalidOperation, OverflowError, ValueError):
            raise self._native_budget_error("missing or invalid frozen CNY text quote") from None
        return quote, rates, endpoint, proof

    def _native_identity(
        self, run: RunRecord, attempt: NativeTextBudgetAttempt,
    ) -> tuple[str, dict[str, object], str, str]:
        policy = run.policy_json if isinstance(run.policy_json, dict) else {}
        quote, rates, endpoint, proof = self._native_route(run.execution_kind, policy, attempt)
        identity = json.dumps((
            run.run_id, attempt.provider_id, attempt.model_id, attempt.instance_id,
            attempt.retry_count,
        ), ensure_ascii=False, separators=(",", ":"))
        quote_tag = self._stable_id(json.dumps(
            {
                "rates": rates, "source": quote["source"], "revision": quote["revision"],
                "unit": quote["unit"], "endpoint": endpoint, "route": proof,
            },
            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ))
        # Keep the attempt key fixed: changed route evidence is a conflict, not a second permit.
        return f"cny:{self._stable_id(identity)}", quote, quote_tag, endpoint

    def _claim_id(self, dispatch_key: str, period: str, quote_tag: str = "") -> str:
        tag = f":{quote_tag}" if quote_tag else ""
        return f"pclaim_{self._stable_id(f'{dispatch_key}:{period}{tag}')}"

    @staticmethod
    def _scope_key(
        *,
        provider_id: str,
        account_class: str,
        period_kind: str,
        period_start: datetime,
        unit: str = _USD,
    ) -> str:
        prefix = "cny:" if unit == _CNY else ""
        return f"{prefix}{provider_id}:{account_class}:{period_kind}:{period_start.isoformat()}"

    @staticmethod
    def _dispatch_key(
        run: RunRecord,
        provider_id: str,
        model_id: str,
        retry_count: int,
        budget_attempt_id: str = "",
    ) -> str:
        base = f"{run.run_id}:{provider_id}:{model_id}:{retry_count}"
        suffix = str(budget_attempt_id or "").strip()
        combined = f"{base}:{suffix}" if suffix else base
        if not suffix and len(base) <= 249:
            return base
        # Claims append :day/:month; hash the complete identity before storage
        # whenever the legacy combination or an attempt suffix could overflow.
        return f"pb-{ProviderBudgetService._stable_id(combined)}"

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
