"""Commercial service: runtime authorization and policy mixin."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy.orm import Session

from app.adapters.repositories.commercial_credit_repository import CommercialCreditRepository
from app.adapters.repositories.commercial_plan_queries import CommercialPlanQueries
from app.adapters.repositories.commercial_repository import CommercialRepository
from app.adapters.repositories.commercial_subscription_queries import CommercialSubscriptionQueries
from app.core.db import get_session
from app.core.models import (
    ACCOUNT_STATUS_ACTIVE,
    CREDIT_LEDGER_EVENT_ADJUSTMENT,
    CREDIT_LEDGER_EVENT_CONSUME,
    CREDIT_LEDGER_EVENT_GRANT,
    CREDIT_LEDGER_EVENT_REFUND,
    ENTITLEMENT_SNAPSHOT_STATUS_ACTIVE,
    PLAN_STATUS_ACTIVE,
    PLAN_VERSION_STATUS_PUBLISHED,
    PLATFORM_KIND_WORDPRESS,
    SITE_API_KEY_STATUS_ACTIVE,
    SITE_STATUS_ACTIVE,
    SUBSCRIPTION_STATUS_ACTIVE,
    SUBSCRIPTION_STATUS_TRIALING,
    AccountSubscription,
    ProviderCallRecord,
    RunRecord,
    UsageMeterEvent,
)
from app.core.secrets import encrypt_site_api_signing_secret
from app.core.security import build_secret_hash
from app.domain.catalog.pricing import (
    NATIVE_BUDGET_DAY_CLAIM_ID,
    NATIVE_TEXT_COST,
)
from app.domain.commercial.credits import (
    AI_CREDIT_RATE_VERSION,
    SERVICE_MULTIPLIER,
    SITE_KNOWLEDGE_INDEX_METERING_CLASS,
    TEXT_PROVIDER_FAULTS,
    package_credit_net_delta,
    package_credit_remaining_from_net_delta,
    package_credit_used_from_net_delta,
    record_credit_ledger_component,
    usage_meter_credit_component,
)
from app.domain.commercial.currency import (
    ACCOUNTING_CURRENCY,
    cny_amount,
)
from app.domain.commercial.mixins._audit_mixin import CommercialServiceAuditMixin
from app.domain.commercial.mixins._billing_mixin import (
    DEFAULT_FREE_PLAN_ID,
    DEFAULT_FREE_PLAN_KIND,
    DEFAULT_FREE_PLAN_VERSION_ID,
    DEFAULT_RUNTIME_BUDGETS,
    DEFAULT_RUNTIME_COMMERCIAL_POLICY,
    DEFAULT_RUNTIME_CONCURRENCY,
    DEFAULT_RUNTIME_ENTITLEMENTS,
)
from app.domain.commercial.notifications import (
    build_commercial_notification_id,
    notify_unique_account_owner,
)
from app.domain.commercial.site_write import lock_member_site
from app.domain.runtime.errors import (
    RuntimeConcurrencyExceededError,
    RuntimeEntitlementDeniedError,
    RuntimeErrorBase,
    RuntimeQuotaExceededError,
    RuntimeSiteInactiveError,
    RuntimeSiteNotProvisionedError,
    RuntimeSubscriptionInactiveError,
)
from app.domain.runtime.models import RUNTIME_INLINE_RUN_LEASE_SECONDS
from app.domain.site_knowledge.contracts import (
    SITE_KNOWLEDGE_STATUS_ABILITY,
    SITE_KNOWLEDGE_SYNC_ABILITY,
)

if TYPE_CHECKING:
    from app.domain.runtime.provider_budget import NativeTextBudgetSettlement


class CommercialServiceRuntimeMixin(CommercialServiceAuditMixin):
    @staticmethod
    def _inline_active_run_lease_cutoff(now: datetime) -> datetime:
        return now - timedelta(seconds=RUNTIME_INLINE_RUN_LEASE_SECONDS)

    def provision_runtime_baseline(
        self,
        *,
        site_id: str,
        key_id: str,
        secret: str,
        site_name: str,
        scopes: list[str],
        account_id: str | None = None,
        plan_id: str = DEFAULT_FREE_PLAN_ID,
        plan_version_id: str = DEFAULT_FREE_PLAN_VERSION_ID,
        subscription_id: str | None = None,
    ) -> dict[str, object]:
        now = self.now_factory()
        resolved_account_id = account_id or f"acct_{site_id}"
        resolved_subscription_id = subscription_id or f"sub_{site_id}"

        with get_session(self.database_url) as session:
            repository = CommercialRepository(session)
            service = cast(Any, self)
            repository.upsert_account(
                account_id=resolved_account_id,
                name=resolved_account_id,
                status=ACCOUNT_STATUS_ACTIVE,
                metadata_json={"source": "seed_runtime"},
            )
            if plan_id == DEFAULT_FREE_PLAN_ID and plan_version_id == DEFAULT_FREE_PLAN_VERSION_ID:
                service._ensure_free_version_in_session(repository=repository)
            else:
                repository.upsert_plan(
                    plan_id=plan_id,
                    name=plan_id,
                    status=PLAN_STATUS_ACTIVE,
                    description="Runtime baseline commercial plan",
                    metadata_json={"source": "seed_runtime"},
                )
                repository.upsert_plan_version(
                    plan_version_id=plan_version_id,
                    plan_id=plan_id,
                    version_label="v1",
                    status=PLAN_VERSION_STATUS_PUBLISHED,
                    currency="CNY",
                    entitlements_json=cast(dict[str, object], DEFAULT_RUNTIME_ENTITLEMENTS),
                    budgets_json=DEFAULT_RUNTIME_BUDGETS,
                    concurrency_json=DEFAULT_RUNTIME_CONCURRENCY,
                    policy_json=DEFAULT_RUNTIME_COMMERCIAL_POLICY,
                    metadata_json={"source": "seed_runtime"},
                )
            lock_member_site(repository, site_id)
            site = repository.upsert_site(
                site_id=site_id,
                account_id=resolved_account_id,
                name=site_name or site_id,
                status=SITE_STATUS_ACTIVE,
                site_url="",
                platform_kind=PLATFORM_KIND_WORDPRESS,
                metadata_json=(
                    {
                        "source": "seed_runtime",
                        "tier_id": "free",
                        "package_alias": "Free",
                        "plan_kind": DEFAULT_FREE_PLAN_KIND,
                    }
                    if plan_id == DEFAULT_FREE_PLAN_ID
                    else {"source": "seed_runtime"}
                ),
                provisioned_at=now,
            )
            site.activated_at = now

            repository.upsert_site_key(
                key_id=key_id,
                site_id=site_id,
                secret_hash=build_secret_hash(secret),
                signing_secret_ciphertext=encrypt_site_api_signing_secret(
                    secret,
                    settings=self.settings,
                ),
                label="seed-runtime",
                scopes_json=scopes,
                metadata_json={"source": "seed_runtime"},
                status=SITE_API_KEY_STATUS_ACTIVE,
                rotated_from_key_id=None,
                replaced_by_key_id=None,
                expires_at=None,
                revoked_at=None,
            )
            service._bind_subscription_in_session(
                repository=repository,
                subscription_id=resolved_subscription_id,
                account_id=resolved_account_id,
                plan_id=plan_id,
                plan_version_id=plan_version_id,
                status=SUBSCRIPTION_STATUS_ACTIVE,
                current_period_start_at=now,
                current_period_end_at=now + timedelta(days=30),
                metadata_json={"source": "seed_runtime"},
            )
            session.commit()

        return {
            "site_id": site_id,
            "account_id": resolved_account_id,
            "plan_id": plan_id,
            "plan_version_id": plan_version_id,
            "subscription_id": resolved_subscription_id,
            "key_id": key_id,
            "scopes": scopes,
        }

    def authorize_runtime_request(
        self,
        *,
        session: Session,
        site_id: str,
        ability_family: str,
        channel: str,
        execution_kind: str,
        execution_tier: str,
        data_classification: str,
        execution_pattern: str = "inline",
        trace_id: str = "",
        idempotency_key: str | None = None,
        request_kind: str = "execute",
        run_id: str | None = None,
        estimated_ai_credits: float = 0.0,
    ) -> dict[str, object]:
        now = self.now_factory()
        repository = CommercialRepository(session)
        site = repository.get_site(site_id)
        if site is None:
            error: RuntimeErrorBase = RuntimeSiteNotProvisionedError(site_id)
            self._record_commercial_decision_in_session(
                repository=repository,
                account_id=None,
                site_id=site_id,
                subscription_id=None,
                plan_version_id=None,
                run_id=run_id,
                request_kind=request_kind,
                decision="deny",
                decision_code=error.error_code,
                ability_family=ability_family,
                channel=channel,
                execution_kind=execution_kind,
                execution_tier=execution_tier,
                data_classification=data_classification,
                trace_id=trace_id,
                idempotency_key=idempotency_key,
                payload_json={"reason": "site_missing"},
            )
            session.commit()
            raise error
        if site.status != SITE_STATUS_ACTIVE:
            error = RuntimeSiteInactiveError(site_id, site.status)
            self._record_commercial_decision_in_session(
                repository=repository,
                account_id=site.account_id,
                site_id=site_id,
                subscription_id=None,
                plan_version_id=None,
                run_id=run_id,
                request_kind=request_kind,
                decision="deny",
                decision_code=error.error_code,
                ability_family=ability_family,
                channel=channel,
                execution_kind=execution_kind,
                execution_tier=execution_tier,
                data_classification=data_classification,
                trace_id=trace_id,
                idempotency_key=idempotency_key,
                payload_json={"site_status": site.status},
            )
            session.commit()
            raise error

        # Sites share account credits. Hold the lock through run acceptance,
        # before reading either subscription allowance or purchased balance.
        if request_kind == "execute" and site.account_id:
            repository.lock_runtime_credit_account(site.account_id)
        subscription = repository.get_runtime_subscription(site.account_id or "")
        if subscription is None:
            error = RuntimeSubscriptionInactiveError(site_id, "missing")
            self._record_commercial_decision_in_session(
                repository=repository,
                account_id=site.account_id,
                site_id=site_id,
                subscription_id=None,
                plan_version_id=None,
                run_id=run_id,
                request_kind=request_kind,
                decision="deny",
                decision_code=error.error_code,
                ability_family=ability_family,
                channel=channel,
                execution_kind=execution_kind,
                execution_tier=execution_tier,
                data_classification=data_classification,
                trace_id=trace_id,
                idempotency_key=idempotency_key,
                payload_json={"subscription_status": "missing"},
            )
            session.commit()
            raise error

        service = cast(Any, self)
        period_renewed = False
        renewed_snapshot = None
        if subscription.status in {
            SUBSCRIPTION_STATUS_TRIALING,
            SUBSCRIPTION_STATUS_ACTIVE,
        }:
            subscription, renewed_snapshot, period_renewed = (
                service._ensure_current_subscription_period_in_session(
                    repository=repository,
                    subscription=subscription,
                    now=now,
                )
            )
        period_start_at, period_end_at = service._resolve_period(subscription, now)
        policy_actions: list[dict[str, object]] = []
        snapshot = renewed_snapshot or repository.get_active_entitlement_snapshot(
            site.account_id or "",
            subscription_id=subscription.subscription_id,
        )
        plan_version = service._resolve_current_subscription_plan_version(
            repository,
            subscription,
        )
        if snapshot is None or snapshot.status != ENTITLEMENT_SNAPSHOT_STATUS_ACTIVE:
            error = RuntimeEntitlementDeniedError(site_id, ability_family, "snapshot_missing")
            self._record_commercial_decision_in_session(
                repository=repository,
                account_id=subscription.account_id,
                site_id=site_id,
                subscription_id=subscription.subscription_id,
                plan_version_id=subscription.plan_version_id,
                run_id=run_id,
                request_kind=request_kind,
                decision="deny",
                decision_code=error.error_code,
                ability_family=ability_family,
                channel=channel,
                execution_kind=execution_kind,
                execution_tier=execution_tier,
                data_classification=data_classification,
                trace_id=trace_id,
                idempotency_key=idempotency_key,
                payload_json={"reason": "snapshot_missing"},
            )
            session.commit()
            raise error

        policy = service._normalize_commercial_policy(getattr(plan_version, "policy_json", None))
        batch_limits = service._resolve_runtime_batch_limits(
            snapshot=None,
            plan_version=plan_version,
        )

        if subscription.status not in {
            SUBSCRIPTION_STATUS_TRIALING,
            SUBSCRIPTION_STATUS_ACTIVE,
        }:
            subscription_action = self._resolve_subscription_policy_action(
                subscription=subscription,
                policy=policy,
                period_end_at=period_end_at,
                now=now,
                reason="status_not_runtime_active",
            )
            if subscription_action is None:
                error = RuntimeSubscriptionInactiveError(site_id, subscription.status)
                self._record_commercial_decision_in_session(
                    repository=repository,
                    account_id=site.account_id,
                    site_id=site_id,
                    subscription_id=subscription.subscription_id,
                    plan_version_id=subscription.plan_version_id,
                    run_id=run_id,
                    request_kind=request_kind,
                    decision="deny",
                    decision_code=error.error_code,
                    ability_family=ability_family,
                    channel=channel,
                    execution_kind=execution_kind,
                    execution_tier=execution_tier,
                    data_classification=data_classification,
                    trace_id=trace_id,
                    idempotency_key=idempotency_key,
                    payload_json={"subscription_status": subscription.status},
                )
                session.commit()
                raise error
            policy_actions.append(subscription_action)

        if period_end_at < now:
            subscription_action = self._resolve_subscription_policy_action(
                subscription=subscription,
                policy=policy,
                period_end_at=period_end_at,
                now=now,
                reason="period_expired",
            )
            if subscription_action is None:
                error = RuntimeSubscriptionInactiveError(site_id, subscription.status)
                self._record_commercial_decision_in_session(
                    repository=repository,
                    account_id=subscription.account_id,
                    site_id=site_id,
                    subscription_id=subscription.subscription_id,
                    plan_version_id=subscription.plan_version_id,
                    run_id=run_id,
                    request_kind=request_kind,
                    decision="deny",
                    decision_code=error.error_code,
                    ability_family=ability_family,
                    channel=channel,
                    execution_kind=execution_kind,
                    execution_tier=execution_tier,
                    data_classification=data_classification,
                    trace_id=trace_id,
                    idempotency_key=idempotency_key,
                    payload_json={
                        "subscription_status": subscription.status,
                        "period_end_at": self._serialize_datetime(period_end_at),
                    },
                )
                session.commit()
                raise error
            if not any(
                action.get("kind") == subscription_action.get("kind") for action in policy_actions
            ):
                policy_actions.append(subscription_action)

        entitlement_source = plan_version or snapshot
        if not self._entitlements_allow(
            entitlement_source,
            ability_family=ability_family,
            channel=channel,
            execution_kind=execution_kind,
            execution_tier=execution_tier,
            data_classification=data_classification,
        ):
            error = RuntimeEntitlementDeniedError(site_id, ability_family, "entitlement_miss")
            self._record_commercial_decision_in_session(
                repository=repository,
                account_id=subscription.account_id,
                site_id=site_id,
                subscription_id=subscription.subscription_id,
                plan_version_id=subscription.plan_version_id,
                run_id=run_id,
                request_kind=request_kind,
                decision="deny",
                decision_code=error.error_code,
                ability_family=ability_family,
                channel=channel,
                execution_kind=execution_kind,
                execution_tier=execution_tier,
                data_classification=data_classification,
                trace_id=trace_id,
                idempotency_key=idempotency_key,
                payload_json={
                    "reason": "entitlement_miss",
                    "entitlements": service._normalize_entitlements(
                        getattr(entitlement_source, "entitlements_json", None)
                    ),
                },
            )
            session.commit()
            raise error

        concurrency_patterns = (
            ("inline",)
            if execution_pattern == "inline"
            else ("step_offload", "whole_run_offload")
        )
        active_runs = repository.count_active_runs(
            site_id,
            execution_patterns=concurrency_patterns,
            active_lease_cutoff=(
                self._inline_active_run_lease_cutoff(now)
                if "inline" in concurrency_patterns
                else None
            ),
        )
        concurrency = service._normalize_concurrency(
            getattr(entitlement_source, "concurrency_json", None)
        )
        max_active_runs = self._coerce_int(concurrency.get("max_active_runs"))
        if request_kind == "execute" and max_active_runs > 0 and active_runs >= max_active_runs:
            error = RuntimeConcurrencyExceededError(site_id, max_active_runs)
            self._record_commercial_decision_in_session(
                repository=repository,
                account_id=subscription.account_id,
                site_id=site_id,
                subscription_id=subscription.subscription_id,
                plan_version_id=subscription.plan_version_id,
                run_id=run_id,
                request_kind=request_kind,
                decision="deny",
                decision_code=error.error_code,
                ability_family=ability_family,
                channel=channel,
                execution_kind=execution_kind,
                execution_tier=execution_tier,
                data_classification=data_classification,
                trace_id=trace_id,
                idempotency_key=idempotency_key,
                payload_json={
                    "active_runs": active_runs,
                    "execution_pattern": execution_pattern,
                    "max_active_runs": max_active_runs,
                    "active_run_lease_seconds": (
                        RUNTIME_INLINE_RUN_LEASE_SECONDS
                        if "inline" in concurrency_patterns
                        else 0
                    ),
                },
            )
            session.commit()
            raise error

        budgets = service._resolve_effective_subscription_budgets(
            plan_version=plan_version,
            subscription=subscription,
            snapshot=snapshot,
        )
        credit_entries = repository.list_runtime_credit_facts(
            account_id=subscription.account_id,
            subscription_id=subscription.subscription_id,
            event_types=[
                CREDIT_LEDGER_EVENT_CONSUME,
                CREDIT_LEDGER_EVENT_GRANT,
                CREDIT_LEDGER_EVENT_ADJUSTMENT,
                CREDIT_LEDGER_EVENT_REFUND,
            ],
            since=period_start_at,
            until=period_end_at,
        )
        package_net_delta = package_credit_net_delta(credit_entries)
        used_ai_credits = package_credit_used_from_net_delta(package_net_delta)
        paid_credit = service._paid_credit_balance_in_session(
            repository,
            account_id=subscription.account_id,
            now=now,
        )
        package_credit_limit = self._coerce_float(
            budgets.get("max_ai_credits_per_period")
        )
        package_remaining = (
            package_credit_remaining_from_net_delta(
                package_credit_limit,
                package_net_delta,
            )
            if package_credit_limit > 0
            else 0.0
        )
        bonus = repository.available_connection_bonus(subscription.account_id, now)
        bonus_remaining = bonus.remaining if bonus else 0.0
        paid_credit_remaining = self._coerce_float(paid_credit.get("remaining"))
        # Zero is the unlimited sentinel; prior usage must not turn it into a finite limit.
        effective_ai_credit_limit = (
            0.0
            if package_credit_limit <= 0
            else round(
                used_ai_credits + package_remaining + bonus_remaining + paid_credit_remaining,
                6,
            )
        )
        projected_ai_credits = (
            max(0.0, service._coerce_float(estimated_ai_credits))
            if request_kind == "execute"
            else 0.0
        )
        if projected_ai_credits > 0 and package_credit_limit > 0:
            projected_ai_credits += repository.count_pending_credit_runs(
                subscription.subscription_id, self._inline_active_run_lease_cutoff(now),
                (SITE_KNOWLEDGE_STATUS_ABILITY, SITE_KNOWLEDGE_SYNC_ABILITY),
            )
        budget_checks = (
            (
                "ai_credits",
                used_ai_credits,
                effective_ai_credit_limit,
                projected_ai_credits,
            ),
        )
        for meter_key, current_total, budget_value, projected_quantity in budget_checks:
            limit = self._coerce_float(budget_value)
            request_projection = (
                max(0.0, self._coerce_float(projected_quantity))
                if request_kind == "execute"
                else 0.0
            )
            projected_total = round(self._coerce_float(current_total) + request_projection, 6)
            if limit <= 0 or projected_total <= limit:
                continue
            budget_action = self._resolve_budget_policy_action(
                repository=repository,
                subscription=subscription,
                policy=policy,
                meter_key=meter_key,
                current_total=projected_total,
                limit=limit,
                period_start_at=period_start_at,
                request_kind=request_kind,
            )
            if budget_action is None:
                error = RuntimeQuotaExceededError(meter_key, limit)
                self._record_commercial_decision_in_session(
                    repository=repository,
                    account_id=subscription.account_id,
                    site_id=site_id,
                    subscription_id=subscription.subscription_id,
                    plan_version_id=subscription.plan_version_id,
                    run_id=run_id,
                    request_kind=request_kind,
                    decision="deny",
                    decision_code=error.error_code,
                    ability_family=ability_family,
                    channel=channel,
                    execution_kind=execution_kind,
                    execution_tier=execution_tier,
                    data_classification=data_classification,
                    trace_id=trace_id,
                    idempotency_key=idempotency_key,
                    payload_json={
                        "meter_key": meter_key,
                        "current_total": round(float(current_total), 6),
                        "projected_quantity": round(float(request_projection), 6),
                        "projected_total": round(float(projected_total), 6),
                        "limit": round(float(limit), 6),
                    },
                )
                if (
                    meter_key == "ai_credits"
                    and period_start_at is not None
                    and period_end_at is not None
                ):
                    notify_unique_account_owner(
                        session=session,
                        account_id=subscription.account_id,
                        notification_id=build_commercial_notification_id(
                            "pnotif_ai_credits_denied",
                            subscription.account_id,
                            subscription.subscription_id,
                            period_start_at.isoformat(),
                            period_end_at.isoformat(),
                        ),
                        event_type="runtime.ai_credits_denied",
                        title="AI 积分不足",
                        body="本订阅周期的 AI 积分额度不足，本次执行未开始。",
                        link_href="/portal/usage",
                    )
                session.commit()
                raise error
            policy_actions.append(budget_action)
            break

        effective_runtime_policy_overrides: dict[str, object] = {}
        for action in policy_actions:
            effective_runtime_policy_overrides = self._merge_runtime_policy_overrides(
                effective_runtime_policy_overrides,
                action.get("runtime_policy_overrides"),
            )

        decision_code = self._resolve_allow_decision_code(policy_actions)
        decision = {
            "account_id": subscription.account_id,
            "site_id": site_id,
            "subscription_id": subscription.subscription_id,
            "plan_version_id": subscription.plan_version_id,
            "period_start_at": period_start_at,
            "period_end_at": period_end_at,
            "period_renewed": period_renewed,
            "entitlements": service._normalize_entitlements(
                getattr(plan_version, "entitlements_json", None)
            ),
            "budgets": budgets,
            "ai_credit_budget": {
                "used": used_ai_credits,
                "estimated_request": projected_ai_credits,
                "limit": effective_ai_credit_limit,
                "package_limit": package_credit_limit,
                "package_remaining": round(package_remaining, 6),
                **({"bonus_remaining": bonus_remaining} if bonus else {}),
                "paid_remaining": round(paid_credit_remaining, 6),
                "paid_grant_count": int(paid_credit.get("grant_count") or 0),
                "remaining_before_request": round(
                    package_remaining + bonus_remaining + paid_credit_remaining,
                    6,
                ),
            },
            "concurrency": concurrency,
            "batch_limits": batch_limits,
            "policy": policy,
            "policy_actions": policy_actions,
            "runtime_policy_overrides": effective_runtime_policy_overrides,
            "decision_code": decision_code,
        }
        self._record_commercial_decision_in_session(
            repository=repository,
            account_id=subscription.account_id,
            site_id=site_id,
            subscription_id=subscription.subscription_id,
            plan_version_id=subscription.plan_version_id,
            run_id=run_id,
            request_kind=request_kind,
            decision="allow",
            decision_code=decision_code,
            ability_family=ability_family,
            channel=channel,
            execution_kind=execution_kind,
            execution_tier=execution_tier,
            data_classification=data_classification,
            trace_id=trace_id,
            idempotency_key=idempotency_key,
            payload_json={
                "period_start_at": self._serialize_datetime(period_start_at),
                "period_end_at": self._serialize_datetime(period_end_at),
                "period_renewed": period_renewed,
                "budgets": budgets,
                "ai_credit_budget": {
                    "used": used_ai_credits,
                    "estimated_request": projected_ai_credits,
                    "limit": effective_ai_credit_limit,
                    "package_remaining": round(package_remaining, 6),
                    **({"bonus_remaining": bonus_remaining} if bonus else {}),
                    "paid_remaining": round(paid_credit_remaining, 6),
                },
                "concurrency": concurrency,
                "batch_limits": batch_limits,
                "active_runs": active_runs,
                "execution_pattern": execution_pattern,
                "policy": policy,
                "policy_actions": policy_actions,
                "runtime_policy_overrides": effective_runtime_policy_overrides,
            },
        )
        return decision

    def record_runtime_failure(self, session: Session, run: RunRecord) -> None:
        if (
            run.status == "failed" and run.execution_kind == "text"
            and run.error_code in TEXT_PROVIDER_FAULTS
        ):
            CommercialRepository(session).reverse_text_acceptance(run)

    def record_run_acceptance(
        self,
        *,
        session: Session,
        run: RunRecord,
        quantity: float = 1.0,
    ) -> None:
        repository = CommercialRepository(session)
        event, inserted = repository.record_usage_meter_event(
            account_id=run.account_id,
            site_id=run.site_id,
            subscription_id=run.subscription_id,
            plan_version_id=run.plan_version_id,
            run_id=run.run_id,
            provider_call_id=None,
            event_kind="run",
            meter_key="runs",
            quantity=quantity,
            ability_family=run.ability_family,
            channel=run.channel,
            execution_kind=run.execution_kind,
            execution_tier=run.execution_tier,
            data_classification=run.data_classification,
            currency=None,
            dedupe_key=f"run:{run.run_id}:runs",
            payload_json=self._runtime_usage_meter_context(run, {"status": run.status}),
        )
        if inserted:
            self._record_credit_for_usage_meter_event(repository=repository, event=event)

    def record_provider_call_usage(
        self,
        *,
        session: Session,
        run: RunRecord,
        provider_call: ProviderCallRecord,
        usage_context: dict[str, object] | None = None,
        native_settlement: NativeTextBudgetSettlement | None = None,
    ) -> None:
        """Record meters for a new call; native evidence comes from its live settlement."""
        # Native settlement already locked the account before its budget counters.
        repository = CommercialRepository(session)
        if native_settlement is None and run.account_id:
            repository.lock_runtime_credit_account(run.account_id)
        native_estimate = None
        native_amount = None
        if native_settlement is not None:
            if provider_call.cost != 0:
                raise ValueError("native CNY metering cannot include USD cost")
            if provider_call.run_id != run.run_id:
                raise ValueError("native CNY metering requires the matching parent run")
            native_estimate = native_settlement.consume(session, provider_call)
            if native_estimate.amount_cny is not None:
                native_amount = float(cny_amount(native_estimate.amount_cny))
        base_payload = self._runtime_usage_meter_context(
            run,
            {
                "provider_id": provider_call.provider_id,
                "model_id": provider_call.model_id,
                "instance_id": provider_call.instance_id,
                "retry_count": provider_call.retry_count,
                "error_code": provider_call.error_code,
            },
        )
        normalized_usage_context = usage_context if isinstance(usage_context, dict) else {}
        # Only a consumed settlement can supply monetary evidence.
        reserved_fields = {
            "ability_name", "metering_class", NATIVE_TEXT_COST,
            "error_code", "platform_absorbed_text_fault", "billable_rate_version",
            "cost", "cost_usd", "cost_cny", "accounting_fx",
        }
        if native_estimate is not None:
            reserved_fields.add("cost_estimate_mode")
        for key, value in normalized_usage_context.items():
            if key in reserved_fields or value is None or value == "" or value == [] or value == {}:
                continue
            if isinstance(value, str | int | float | bool):
                base_payload[str(key)] = value

        # Derive from the persisted attempt, never provider metadata or retry ordinal.
        if run.execution_kind == "text" and provider_call.error_code in TEXT_PROVIDER_FAULTS:
            base_payload["platform_absorbed_text_fault"] = True

        def record_metric(
            meter_key: str, quantity: float, currency: str | None, payload: dict[str, object],
        ) -> bool:
            event, inserted = repository.record_usage_meter_event(
                account_id=run.account_id,
                site_id=run.site_id,
                subscription_id=run.subscription_id,
                plan_version_id=run.plan_version_id,
                run_id=run.run_id,
                provider_call_id=provider_call.id,
                event_kind="provider_call",
                meter_key=meter_key,
                quantity=quantity,
                ability_family=run.ability_family,
                channel=run.channel,
                execution_kind=run.execution_kind,
                execution_tier=run.execution_tier,
                data_classification=run.data_classification,
                currency=currency,
                dedupe_key=f"provider_call:{provider_call.id}:{meter_key}",
                payload_json=payload,
            )
            if inserted and meter_key == "cost_cny":
                self._record_credit_for_usage_meter_event(repository=repository, event=event)
            return inserted

        call_payload = base_payload
        if native_settlement is not None and native_estimate is not None:
            call_payload = {**base_payload, NATIVE_TEXT_COST: {
                "estimate_mode": native_estimate.mode,
                NATIVE_BUDGET_DAY_CLAIM_ID: native_settlement.day_claim_id,
            }}
        if not record_metric("provider_calls", 1.0, None, call_payload):
            # Call, meters and credits commit together. Do not retry pricing (or
            # backfill a missing historical CNY snapshot) for an already metered ID.
            return

        for meter_key, quantity in (
            ("tokens_in", provider_call.tokens_in),
            ("tokens_out", provider_call.tokens_out),
            ("tokens_total", provider_call.tokens_in + provider_call.tokens_out),
        ):
            if quantity > 0:
                record_metric(meter_key, float(quantity), None, base_payload)

        if native_amount is not None:
            # Zero is a known amount; unknown costs have no monetary event.
            cost_payload = dict(base_payload)
            if (
                native_amount > 0 and run.execution_kind != "managed_agent"
                and run.ability_name not in (
                    SITE_KNOWLEDGE_SYNC_ABILITY, SITE_KNOWLEDGE_STATUS_ABILITY,
                )
                and not base_payload.get("platform_absorbed_text_fault")
            ):
                cost_payload["billable_rate_version"] = AI_CREDIT_RATE_VERSION
            record_metric("cost_cny", native_amount, ACCOUNTING_CURRENCY, cost_payload)

        for meter_key in ("input_tokens_uncached", "cache_read_tokens", "cache_write_tokens"):
            token_quantity = self._coerce_float(normalized_usage_context.get(meter_key))
            if token_quantity > 0:
                record_metric(meter_key, token_quantity, None, base_payload)

    @staticmethod
    def _runtime_usage_meter_context(
        run: RunRecord,
        payload: dict[str, object],
    ) -> dict[str, object]:
        context = {**payload, "ability_name": run.ability_name}
        if run.ability_name == SITE_KNOWLEDGE_SYNC_ABILITY:
            context["metering_class"] = SITE_KNOWLEDGE_INDEX_METERING_CLASS
        return context

    def _record_credit_for_usage_meter_event(
        self,
        *,
        repository: CommercialRepository,
        event: UsageMeterEvent,
    ) -> None:
        payload_json = event.payload_json or {}
        if event.meter_key == "cost_cny":
            if payload_json.get("billable_rate_version") != AI_CREDIT_RATE_VERSION:
                return
            prior = repository.prior_billable_cny(event, AI_CREDIT_RATE_VERSION)
            component = usage_meter_credit_component(event, prior_cny=prior)
        else:
            component = usage_meter_credit_component(event)
        if component is None:
            return
        event_id = event.id
        if event_id is None:
            return
        source_type = str(component.get("source_type") or "")
        metadata_json: dict[str, object] = {
            "usage_meter_event_id": event_id,
            "meter_key": event.meter_key or "",
            "event_kind": event.event_kind or "",
            "ability_family": event.ability_family or "",
            "execution_kind": event.execution_kind or "",
            "credit_component": source_type,
        }
        if source_type == "provider_usage":
            metadata_json["service_multiplier"] = str(SERVICE_MULTIPLIER)
            metadata_json["run_basis_cny"] = str(prior + cny_amount(event.quantity))
        for key in (
            "provider",
            "provider_id",
            "provider_mode",
            "requested_provider",
            "source_type",
            "managed_source",
            "intent",
            "cache_status",
            "result_count",
        ):
            value = payload_json.get(key)
            if value is None or value == "" or value == [] or value == {}:
                continue
            if isinstance(value, str | int | float | bool):
                metadata_json[key] = value
        ledger_entry = record_credit_ledger_component(
            repository=repository,
            account_id=event.account_id,
            site_id=event.site_id,
            subscription_id=event.subscription_id,
            plan_version_id=event.plan_version_id,
            run_id=event.run_id,
            provider_call_id=event.provider_call_id,
            component=component,
            source_id=str(event_id),
            idempotency_key=f"usage_meter_event:{event_id}",
            metadata_json=metadata_json,
            created_at=event.created_at,
        )
        # A pre-cutover idempotency hit can lack package allocation metadata.
        if getattr(ledger_entry, "rate_version", None) == AI_CREDIT_RATE_VERSION:
            self.allocate_runtime_credit(repository, ledger_entry)

    def allocate_runtime_credit(
        self, repository: CommercialCreditRepository, ledger_entry: object | None
    ) -> None:
        """Apply a newly recorded debit to package, connection bonus and paid grants."""
        if ledger_entry is None or not getattr(ledger_entry, "account_id", None):
            return
        entry = cast(Any, ledger_entry)
        entry_metadata = getattr(entry, "metadata_json", None)
        entry_metadata = dict(entry_metadata) if isinstance(entry_metadata, dict) else {}
        # Allocation commits with the debit. A replay after the account has spent more
        # must not reassign an earlier package-only or bonus-only debit to a paid grant.
        if "package_credit_consumed" in entry_metadata or "paid_credit_consumed" in entry_metadata:
            return
        subscription_id = str(getattr(entry, "subscription_id", "") or "")
        subscription = (
            CommercialSubscriptionQueries(repository.session).get_subscription(subscription_id)
            if subscription_id
            else None
        )
        if subscription is None:
            return
        now = cast(Any, self)._normalize_datetime(
            getattr(entry, "created_at", None) or cast(Any, self).now_factory()
        )
        period_start_at, period_end_at = cast(Any, self)._resolve_period(subscription, now)
        plan_version = CommercialPlanQueries(repository.session).get_plan_version(
            subscription.plan_version_id
        )
        budgets = cast(Any, self)._resolve_effective_subscription_budgets(
            plan_version=plan_version,
            subscription=subscription,
        )
        package_limit = self._coerce_float(budgets.get("max_ai_credits_per_period"))
        current_credits = max(
            0.0,
            -self._coerce_float(getattr(entry, "ai_credit_delta", 0.0)),
        )
        if package_limit <= 0:
            entry_metadata["paid_credit_consumed"] = 0.0
            entry_metadata["package_credit_consumed"] = round(current_credits, 6)
            entry.metadata_json = entry_metadata
            return
        bonus = repository.available_connection_bonus(str(entry.account_id), now, for_update=True)
        period_entries = repository.list_runtime_credit_facts(
            account_id=str(entry.account_id),
            subscription_id=subscription.subscription_id,
            event_types=[
                CREDIT_LEDGER_EVENT_CONSUME,
                CREDIT_LEDGER_EVENT_GRANT,
                CREDIT_LEDGER_EVENT_ADJUSTMENT,
                CREDIT_LEDGER_EVENT_REFUND,
            ],
            since=period_start_at,
            until=period_end_at,
        )
        package_net_after = package_credit_net_delta(period_entries)
        package_net_before = package_net_after + current_credits
        package_remaining_before = package_credit_remaining_from_net_delta(
            package_limit,
            package_net_before,
        )
        paid_credits = round(max(0.0, current_credits - package_remaining_before), 6)
        if paid_credits <= 0:
            entry_metadata["package_credit_consumed"] = current_credits
            entry.metadata_json = entry_metadata
            return
        bonus_used = 0.0
        if bonus is not None:
            bonus_used = round(min(paid_credits, bonus.remaining), 6)
            bonus.remaining = round(bonus.remaining - bonus_used, 6)
            paid_credits = round(paid_credits - bonus_used, 6)
            entry_metadata["connection_bonus_consumed"] = bonus_used
            if paid_credits <= 0:
                entry_metadata["package_credit_consumed"] = round(current_credits - bonus_used, 6)
                entry.metadata_json = entry_metadata
                repository.session.flush()
                return
        cast(Any, self)._ensure_paid_credit_grants_from_ledger_in_session(
            repository,
            account_id=str(entry.account_id),
        )
        allocations: dict[str, float] = {}
        allocated = repository.consume_paid_credit_grants(
            account_id=str(entry.account_id),
            ai_credits=paid_credits,
            now=now,
            allocations=(
                allocations
                if entry.source_type == "runs" and entry_metadata.get("execution_kind") == "text"
                else None
            ),
        )
        if allocations:
            entry_metadata["paid_grant_allocations"] = allocations
        entry_metadata["paid_credit_consumed"] = round(allocated, 6)
        entry_metadata["package_credit_consumed"] = round(
            max(0.0, current_credits - allocated - bonus_used),
            6,
        )
        entry.metadata_json = entry_metadata

    def _resolve_budget_policy_action(
        self,
        *,
        repository: CommercialRepository,
        subscription: AccountSubscription,
        policy: dict[str, object],
        meter_key: str,
        current_total: float,
        limit: float,
        period_start_at: datetime,
        request_kind: str,
    ) -> dict[str, object] | None:
        budgets_policy = policy.get("budgets")
        budgets_policy = budgets_policy if isinstance(budgets_policy, dict) else {}
        meter_policy = budgets_policy.get(meter_key)
        meter_policy = meter_policy if isinstance(meter_policy, dict) else {}
        grace_requests = max(0, self._coerce_int(meter_policy.get("grace_requests")))
        if grace_requests <= 0:
            return None

        used_grace_requests = repository.count_commercial_decision_events(
            subscription_id=subscription.subscription_id,
            decision="allow",
            decision_code=f"commercial.quota_grace.{meter_key}",
            request_kind="execute",
            since=period_start_at,
        )
        if request_kind == "execute" and used_grace_requests >= grace_requests:
            return None

        remaining_after_request = max(
            0,
            grace_requests - used_grace_requests - (1 if request_kind == "execute" else 0),
        )
        return {
            "kind": "budget_grace",
            "decision_code": (
                f"commercial.quota_grace.{meter_key}"
                if request_kind == "execute"
                else f"commercial.quota_soft_limit.{meter_key}"
            ),
            "meter_key": meter_key,
            "current_total": round(float(current_total), 6),
            "limit": round(float(limit), 6),
            "grace_requests": grace_requests,
            "used_grace_requests": used_grace_requests,
            "remaining_grace_requests": remaining_after_request,
            "runtime_policy_overrides": self._normalize_runtime_policy_overrides(
                meter_policy.get("downgrade_policy")
            ),
        }

    def _merge_runtime_policy_overrides(
        self,
        base: object,
        incoming: object,
    ) -> dict[str, object]:
        left = base if isinstance(base, dict) else {}
        right = incoming if isinstance(incoming, dict) else {}
        merged: dict[str, object] = dict(left)
        for key, value in right.items():
            if (
                key == "task_backend"
                and isinstance(merged.get(key), dict)
                and isinstance(value, dict)
            ):
                task_backend = self._sanitize_payload_dict(merged.get(key)) or {}
                task_backend.update(value)
                merged[key] = task_backend
                continue
            merged[key] = value
        return merged

    def _resolve_allow_decision_code(self, policy_actions: list[dict[str, object]]) -> str:
        for action in policy_actions:
            decision_code = str(action.get("decision_code") or "")
            if decision_code.startswith("commercial.quota_grace."):
                return decision_code
        for action in policy_actions:
            decision_code = str(action.get("decision_code") or "")
            if decision_code.startswith("commercial.quota_soft_limit."):
                return decision_code
        for action in policy_actions:
            decision_code = str(action.get("decision_code") or "")
            if decision_code:
                return decision_code
        return "commercial.allowed"

    def _entitlements_allow(
        self,
        entitlement_source: object | None,
        *,
        ability_family: str,
        channel: str,
        execution_kind: str,
        execution_tier: str,
        data_classification: str,
    ) -> bool:
        entitlements = cast(Any, self)._normalize_entitlements(
            getattr(entitlement_source, "entitlements_json", None)
        )
        checks = (
            (entitlements.get("ability_families"), ability_family),
            (entitlements.get("channels"), channel),
            (entitlements.get("execution_kinds"), execution_kind),
            (entitlements.get("execution_tiers"), execution_tier),
            (entitlements.get("data_classifications"), data_classification),
        )
        for allowed, actual in checks:
            allowed_values = [str(value).strip() for value in allowed or [] if str(value).strip()]
            if not allowed_values or "*" in allowed_values:
                continue
            if actual not in allowed_values:
                return False
        return True

    def _assert_budget(self, meter_key: str, current_total: float, budget_value: object) -> None:
        limit = self._coerce_float(budget_value)
        if limit <= 0:
            return
        if current_total < limit:
            return
        raise RuntimeQuotaExceededError(meter_key, limit)

    def _normalize_runtime_terminal_callback(
        self,
        callback: dict[str, object] | None,
    ) -> dict[str, object]:
        raw = callback or {}
        callback_url = str(raw.get("callback_url") or raw.get("url") or "").strip()
        key_id = str(raw.get("key_id") or "").strip()
        secret = str(raw.get("secret") or "").strip()
        registration_id = str(raw.get("registration_id") or "").strip()
        return {
            "enabled": bool(raw.get("enabled")),
            "callback_url": callback_url,
            "key_id": key_id,
            "secret": secret,
            "registration_id": registration_id,
        }
