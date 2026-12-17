"""Commercial service: billing, subscription, and plan operations mixin."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from math import isfinite
from sys import float_info
from typing import Any, cast
from uuid import uuid4

from app.adapters.repositories.commercial_plan_repository import CommercialPlanRepository
from app.adapters.repositories.commercial_repository import CommercialRepository
from app.adapters.repositories.commercial_service_audit_repository import (
    CommercialServiceAuditRepository,
)
from app.adapters.repositories.commercial_subscription_lifecycle_repository import (
    CommercialSubscriptionLifecycleRepository,
)
from app.adapters.repositories.commercial_usage_queries import CommercialUsageQueries
from app.core.db import get_session
from app.core.models import (
    CREDIT_LEDGER_EVENT_GRANT,
    PLAN_STATUS_ACTIVE,
    PLAN_VERSION_STATUS_PUBLISHED,
    SITE_STATUS_ARCHIVED,
    SUBSCRIPTION_STATUS_ACTIVE,
    SUBSCRIPTION_STATUS_PAST_DUE,
    SUBSCRIPTION_STATUS_SUSPENDED,
    SUBSCRIPTION_STATUS_TRIALING,
    AccountEntitlementSnapshot,
    AccountSubscription,
    BillingSnapshot,
    Plan,
    PlanVersion,
    Site,
    UsageMeterEvent,
)
from app.domain.commercial.credits import (
    AI_CREDIT_RATE_VERSION,
    SUBSCRIPTION_TOPUP_SOURCE_TYPE,
)
from app.domain.commercial.currency import ACCOUNTING_CURRENCY
from app.domain.commercial.errors import (
    CommercialConflictError,
    CommercialNotFoundError,
    CommercialValidationError,
)
from app.domain.commercial.mixins._audit_mixin import (
    CommercialServiceAuditMixin,
    ServiceAuditContext,
)
from app.domain.commercial.plan_catalog import (
    CANONICAL_TIER_PLAN_IDS,
    DEFAULT_FREE_PLAN_ID,
    DEFAULT_FREE_PLAN_KIND,
    DEFAULT_FREE_PLAN_SOURCE,
    DEFAULT_FREE_PLAN_VERSION_ID,
    DEFAULT_PLAN_TIER_ID,
    PLAN_TIER_REGISTRY,
)
from app.domain.commercial.provider_cost import (
    CNY_COST_METER,
    CNY_TICKS_PER_YUAN,
    cny_meter_ticks,
    contradicts_ledger_call,
    ledger_call_owners,
)

ALLOWED_ABILITY_FAMILIES = {
    "text",
    "vision",
    "workflow",
    "automation",
    "mcp",
    "openclaw",
    "knowledge",
}
DEFAULT_RUNTIME_ENTITLEMENTS = {
    "ability_families": ["*"],
    "channels": ["*"],
    "execution_kinds": ["*"],
    "execution_tiers": ["cloud"],
    "data_classifications": ["*"],
}
DEFAULT_RUNTIME_BUDGETS: dict[str, object] = {
    "max_ai_credits_per_period": 0.0,
    "max_runs_per_period": 0,
    "max_tokens_per_period": 0,
    "max_cost_cny_per_period": 0.0,
}
DEFAULT_RUNTIME_CONCURRENCY: dict[str, object] = {
    "max_active_runs": 0,
}
DEFAULT_RUNTIME_COMMERCIAL_POLICY = {
    "subscription": {
        "grace_period_days": 0,
        "downgrade_policy": {},
    },
    "budgets": {
        "runs": {
            "grace_requests": 0,
            "downgrade_policy": {},
        },
        "tokens": {
            "grace_requests": 0,
            "downgrade_policy": {},
        },
        "cost": {
            "grace_requests": 0,
            "downgrade_policy": {},
        },
    },
    "reconciliation": {
        "tolerance": {
            "runs": 0.0,
            "provider_calls": 0.0,
            "tokens_total": 0.0,
            "cost": 0.0,
        }
    },
}
SHADOW_PRICING_TARIFF_VERSION = "shadow-pricing-v1"
ADMIN_SUBSCRIPTION_RISK_RANK = {
    "critical": 0,
    "warning": 1,
    "monitor": 2,
    "stable": 3,
}
# The plan directory count and its drilldown must use this exact lifecycle set.
ADMIN_ACTIVE_SUBSCRIPTION_STATUSES = (
    SUBSCRIPTION_STATUS_TRIALING,
    SUBSCRIPTION_STATUS_ACTIVE,
    SUBSCRIPTION_STATUS_PAST_DUE,
    SUBSCRIPTION_STATUS_SUSPENDED,
)
ADMIN_SUBSCRIPTION_SORTS = frozenset({"priority", "expiry", "customer"})
ADMIN_SUBSCRIPTION_RISK_FILTERS = frozenset(
    {"all", "needs_action", "critical", "warning", "monitor", "stable"}
)
ADMIN_SUBSCRIPTION_QUEUE_MAX_SUBSCRIPTIONS = 500
ADMIN_SUBSCRIPTION_QUEUE_MAX_SITES = 500
SHADOW_PRICING_TARIFF_REGISTRY: dict[str, dict[str, dict[str, float | str]]] = {
    "ability": {
        "npcink-abilities-toolkit/build-article-block-plan": {
            "tariff_class": "medium",
            "base_run_price": 0.08,
            "per_1k_tokens_price": 0.018,
        },
        "workflow/media_nightly_image_optimize": {
            "tariff_class": "high",
            "base_run_price": 0.16,
            "per_1k_tokens_price": 0.024,
        },
    },
    "ability_family": {
        "text": {
            "tariff_class": "medium",
            "base_run_price": 0.05,
            "per_1k_tokens_price": 0.014,
        },
        "vision": {
            "tariff_class": "high",
            "base_run_price": 0.18,
            "per_1k_tokens_price": 0.028,
        },
        "workflow": {
            "tariff_class": "medium",
            "base_run_price": 0.07,
            "per_1k_tokens_price": 0.016,
        },
        "automation": {
            "tariff_class": "low",
            "base_run_price": 0.03,
            "per_1k_tokens_price": 0.01,
        },
        "mcp": {
            "tariff_class": "medium",
            "base_run_price": 0.04,
            "per_1k_tokens_price": 0.012,
        },
        "openclaw": {
            "tariff_class": "high",
            "base_run_price": 0.12,
            "per_1k_tokens_price": 0.02,
        },
        "knowledge": {
            "tariff_class": "low",
            "base_run_price": 0.02,
            "per_1k_tokens_price": 0.0,
        },
    },
}
OPERATOR_MANAGED_POINTS_PACK_REGISTRY: dict[str, dict[str, object]] = {
    "pack_small": {
        "pack_id": "pack_small",
        "label": "Small pack",
        "points_label": "10,000 points equivalent",
        "points_equivalent": 10_000,
        "ai_credits_increment": 10_000,
        "display_order": 1,
        "recommended_for_tiers": ["free", "plus"],
        "active": True,
        "runs_increment": 10_000,
        "tokens_increment": 2_000_000,
        "cost_cny_increment": 99.0,
        "operator_note": "Use when the current billing period needs basic-tier-sized budget headroom without rebinding the subscription.",
    },
    "pack_medium": {
        "pack_id": "pack_medium",
        "label": "Medium pack",
        "points_label": "35,000 points equivalent",
        "points_equivalent": 35_000,
        "ai_credits_increment": 35_000,
        "display_order": 2,
        "recommended_for_tiers": ["pro", "agency"],
        "active": True,
        "runs_increment": 35_000,
        "tokens_increment": 7_000_000,
        "cost_cny_increment": 349.0,
        "operator_note": "Use when sustained workflow pressure needs materially higher current-period headroom before a package review.",
    },
    "pack_large": {
        "pack_id": "pack_large",
        "label": "Large pack",
        "points_label": "150,000 points equivalent",
        "points_equivalent": 150_000,
        "ai_credits_increment": 150_000,
        "display_order": 3,
        "recommended_for_tiers": ["agency"],
        "active": True,
        "runs_increment": 150_000,
        "tokens_increment": 30_000_000,
        "cost_cny_increment": 1_499.0,
        "operator_note": "Use when an operator needs a high-headroom current-period top-up without introducing a wallet or self-serve flow.",
    },
}

COMMERCIAL_COVERED_SUBSCRIPTION_STATUSES = {
    SUBSCRIPTION_STATUS_TRIALING,
    SUBSCRIPTION_STATUS_ACTIVE,
}


def _subscription_counts_as_covered(subscription: object | None) -> bool:
    if subscription is None:
        return False
    status = str(getattr(subscription, "status", "") or "").strip()
    plan_id = str(getattr(subscription, "plan_id", "") or "").strip()
    plan_version_id = str(getattr(subscription, "plan_version_id", "") or "").strip()
    return (
        status in COMMERCIAL_COVERED_SUBSCRIPTION_STATUSES
        and bool(plan_id)
        and bool(plan_version_id)
    )


@dataclass(frozen=True)
class _SiteMeterRead:
    period_start_at: datetime
    period_end_at: datetime
    events: list[UsageMeterEvent]
    totals: dict[str, float]
    by_family: dict[str, dict[str, float]]


class CommercialServiceBillingMixin(CommercialServiceAuditMixin):
    def upsert_plan(
        self,
        *,
        plan_id: str,
        name: str,
        status: str = PLAN_STATUS_ACTIVE,
        description: str = "",
        metadata_json: dict[str, object] | None = None,
        audit_context: ServiceAuditContext | None = None,
    ) -> dict[str, object]:
        with get_session(self.database_url) as session:
            repository = CommercialRepository(session)
            plan = repository.upsert_plan(
                plan_id=plan_id,
                name=name,
                status=status,
                description=description,
                metadata_json=metadata_json,
            )
            payload = self._serialize_plan(plan)
            self._record_service_audit_in_session(
                repository=repository,
                audit_context=audit_context,
                event_kind="plan.upsert",
                outcome="succeeded",
                plan_id=plan.plan_id,
                scope_kind="plan",
                scope_id=plan.plan_id,
                payload_json=payload,
            )
            session.commit()
            return payload

    def publish_plan_version(
        self,
        *,
        plan_id: str,
        plan_version_id: str,
        version_label: str,
        status: str = PLAN_VERSION_STATUS_PUBLISHED,
        currency: str = "CNY",
        entitlements_json: dict[str, object] | None = None,
        budgets_json: dict[str, object] | None = None,
        concurrency_json: dict[str, object] | None = None,
        policy_json: dict[str, object] | None = None,
        metadata_json: dict[str, object] | None = None,
        sales_price_cny: float | None = None,
        audit_context: ServiceAuditContext | None = None,
    ) -> dict[str, object]:
        with get_session(self.database_url) as session:
            repository = CommercialRepository(session)
            payload = self._publish_plan_version_in_session(
                repository=repository,
                plan_id=plan_id,
                plan_version_id=plan_version_id,
                version_label=version_label,
                status=status,
                currency=currency,
                entitlements_json=entitlements_json,
                budgets_json=budgets_json,
                concurrency_json=concurrency_json,
                policy_json=policy_json,
                metadata_json=metadata_json,
                sales_price_cny=sales_price_cny,
                audit_context=audit_context,
            )
            session.commit()
            return payload

    def _publish_plan_version_in_session(
        self,
        *,
        repository: CommercialRepository,
        plan_id: str,
        plan_version_id: str,
        version_label: str,
        status: str = PLAN_VERSION_STATUS_PUBLISHED,
        currency: str = "CNY",
        entitlements_json: dict[str, object] | None = None,
        budgets_json: dict[str, object] | None = None,
        concurrency_json: dict[str, object] | None = None,
        policy_json: dict[str, object] | None = None,
        metadata_json: dict[str, object] | None = None,
        sales_price_cny: float | None = None,
        audit_context: ServiceAuditContext | None = None,
        parameter_evidence: dict[str, object] | None = None,
    ) -> dict[str, object]:
        if repository.get_plan_for_update(plan_id) is None:
            raise CommercialNotFoundError(
                "service.plan_not_found",
                f"plan '{plan_id}' was not found",
            )
        label_conflict = next(
            (
                version
                for version in repository.list_plan_versions(plan_id=plan_id, limit=None)
                if version.version_label == version_label
                and version.plan_version_id != plan_version_id
            ),
            None,
        )
        if label_conflict is not None:
            raise CommercialConflictError(
                "service.plan_version_label_conflict",
                (
                    f"plan '{plan_id}' already has version label '{version_label}' "
                    f"on plan version '{label_conflict.plan_version_id}'"
                ),
            )
        plan_version = repository.upsert_plan_version(
            plan_version_id=plan_version_id,
            plan_id=plan_id,
            version_label=version_label,
            status=status,
            currency=self._normalize_plan_currency(currency),
            entitlements_json=self._normalize_entitlements(entitlements_json),
            budgets_json=self._normalize_budgets(budgets_json),
            concurrency_json=self._normalize_concurrency(concurrency_json),
            policy_json=self._normalize_commercial_policy(policy_json),
            metadata_json=metadata_json,
        )
        tier_id = self._infer_plan_tier_id(
            repository.get_plan(plan_id),
            [self._serialize_plan_version(plan_version)],
        )
        if status == PLAN_VERSION_STATUS_PUBLISHED and tier_id in {"plus", "pro"}:
            cast(Any, self)._sync_standard_plan_offer_in_session(
                repository,
                tier_id=tier_id,
                plan_id=plan_id,
                plan_version_id=plan_version.plan_version_id,
                sales_price_cny=sales_price_cny,
            )
        payload = self._serialize_plan_version(plan_version)
        if parameter_evidence is not None:
            parameter_offer = repository.get_plan_offer(f"{tier_id}_monthly_v1")
            serialized_offer = (
                cast(Any, self)._serialize_plan_offer(parameter_offer)
                if parameter_offer is not None and parameter_offer.plan_id == plan_id
                and parameter_offer.account_id is None
                and parameter_offer.purchase_mode == "self_serve" else None
            )
            payload["parameter_operation"] = {
                **parameter_evidence,
                "parameters": self._admin_plan_parameter_values(payload, serialized_offer),
            }
        self._record_service_audit_in_session(
            repository=repository,
            audit_context=audit_context,
            event_kind="plan_version.publish",
            outcome="succeeded",
            plan_id=plan_id,
            plan_version_id=plan_version.plan_version_id,
            scope_kind="plan_version",
            scope_id=plan_version.plan_version_id,
            payload_json=payload,
        )
        plan = repository.get_plan(plan_id)
        assert plan is not None
        plan.metadata_json = {**(plan.metadata_json or {}), "admin_parameters_epoch": uuid4().hex}
        return payload

    def rebuild_billing_snapshot(
        self,
        site_id: str,
        *,
        audit_context: ServiceAuditContext | None = None,
    ) -> dict[str, object]:
        with get_session(self.database_url) as session:
            repository = CommercialRepository(session)
            site = repository.get_site(site_id)
            if site is None:
                raise CommercialNotFoundError(
                    "service.site_not_found",
                    f"site '{site_id}' was not found",
                )
            subscription = repository.get_latest_account_subscription(site.account_id or "")
            if subscription is None:
                raise CommercialNotFoundError(
                    "service.subscription_not_found",
                    f"no subscription was found for site '{site_id}'",
                )
            period_start_at, period_end_at = self._resolve_period(subscription, self.now_factory())
            snapshot = self._upsert_current_period_billing_snapshot_in_session(
                repository=repository,
                site_id=site_id,
                subscription=subscription,
                period_start_at=period_start_at,
                period_end_at=period_end_at,
            )
            payload = self._serialize_billing_snapshot(snapshot)
            self._record_service_audit_in_session(
                repository=repository,
                audit_context=audit_context,
                event_kind="billing_snapshot.rebuild",
                outcome="succeeded",
                account_id=subscription.account_id,
                site_id=site_id,
                subscription_id=subscription.subscription_id,
                plan_version_id=subscription.plan_version_id,
                scope_kind="billing_snapshot",
                scope_id=snapshot.snapshot_id,
                payload_json=payload,
            )
            session.commit()
            return payload

    def _read_site_meter(
        self,
        repository: CommercialRepository,
        site_id: str,
        subscription: AccountSubscription | None,
        now: datetime,
    ) -> _SiteMeterRead:
        period_start_at, period_end_at = self._resolve_period(subscription, now)
        events = repository.list_usage_meter_events(
            site_id,
            subscription_id=subscription.subscription_id if subscription else None,
            period_start_at=period_start_at,
            period_end_at=period_end_at,
            limit=None,
        )
        by_family: dict[str, dict[str, float]] = {}
        totals = self._aggregate_meter_events(events, by_family=by_family)
        return _SiteMeterRead(period_start_at, period_end_at, events, totals, by_family)

    def _read_admin_site_billing(
        self,
        *,
        repository: CommercialRepository,
        site: Site,
        subscription: AccountSubscription | None,
        snapshot: AccountEntitlementSnapshot | None,
        now: datetime,
    ) -> dict[str, object]:
        # Share the loaded ledger cohort, not a database-wide snapshot.
        meter = self._read_site_meter(repository, site.site_id, subscription, now)
        snapshots = repository.list_billing_snapshots(site.site_id)
        plan_version = self._resolve_current_subscription_plan_version(repository, subscription)
        policy = self._normalize_commercial_policy(getattr(plan_version, "policy_json", None))
        return {
            "usage_meter": self._build_usage_meter(
                site.site_id, subscription, meter, limit=20,
            ),
            "billing_snapshots": self._serialize_billing_snapshot_list(site.site_id, snapshots),
            "billing_reconciliation": (
                self._build_site_billing_reconciliation(
                    site.site_id, subscription, meter, snapshots, policy,
                ) if subscription is not None else None
            ),
            "commercial_policy": self._build_site_commercial_policy(
                repository=repository, site=site, subscription=subscription,
                snapshot=snapshot, plan_version=plan_version, policy=policy, meter=meter, now=now,
            ),
        }

    def list_billing_snapshots(self, site_id: str) -> dict[str, object]:
        with get_session(self.database_url) as session:
            repository = CommercialRepository(session)
            if repository.get_site(site_id) is None:
                raise CommercialNotFoundError(
                    "service.site_not_found",
                    f"site '{site_id}' was not found",
                )
            snapshots = repository.list_billing_snapshots(site_id)
            return self._serialize_billing_snapshot_list(site_id, snapshots)

    def _serialize_billing_snapshot_list(
        self, site_id: str, snapshots: Sequence[BillingSnapshot],
    ) -> dict[str, object]:
        return {
            "site_id": site_id,
            "items": [self._serialize_billing_snapshot(item) for item in snapshots],
        }

    def inspect_commercial_policy(self, site_id: str) -> dict[str, object]:
        now = self.now_factory()
        with get_session(self.database_url) as session:
            repository = CommercialRepository(session)
            site = repository.get_site(site_id)
            if site is None:
                raise CommercialNotFoundError(
                    "service.site_not_found",
                    f"site '{site_id}' was not found",
                )

            subscription = repository.get_latest_account_subscription(site.account_id or "")
            snapshot = repository.get_active_entitlement_snapshot(
                site.account_id or "",
                subscription_id=subscription.subscription_id if subscription else None,
            )
            plan_version = self._resolve_current_subscription_plan_version(repository, subscription)
            policy = self._normalize_commercial_policy(getattr(plan_version, "policy_json", None))
            meter = self._read_site_meter(repository, site_id, subscription, now)
            return self._build_site_commercial_policy(
                repository=repository, site=site, subscription=subscription,
                snapshot=snapshot, plan_version=plan_version, policy=policy, meter=meter, now=now,
            )

    def _build_site_commercial_policy(
        self,
        *,
        repository: CommercialRepository,
        site: Site,
        subscription: AccountSubscription | None,
        snapshot: AccountEntitlementSnapshot | None,
        plan_version: PlanVersion | None,
        policy: dict[str, object],
        meter: _SiteMeterRead,
        now: datetime,
    ) -> dict[str, object]:
        budgets = self._resolve_effective_subscription_budgets(
            plan_version=plan_version,
            subscription=subscription,
        )
        budget_state = self._build_budget_policy_state(
            repository=repository,
            subscription=subscription,
            policy=policy,
            budgets=budgets,
            totals=meter.totals,
            period_start_at=meter.period_start_at,
        )
        batch_limits = self._resolve_runtime_batch_limits(
            snapshot=None,
            plan_version=plan_version,
        )
        pro_cloud_runtime = self._build_pro_cloud_runtime_state(
            meter.events,
            batch_limits=batch_limits,
        )
        return {
            "site_id": site.site_id,
            "generated_at": self._serialize_datetime(now),
            "site": cast(Any, self)._serialize_site(site),
            "subscription": self._serialize_subscription(subscription) if subscription else None,
            "plan_version": self._serialize_plan_version(plan_version) if plan_version else None,
            "entitlement_snapshot": (
                self._serialize_entitlement_snapshot(snapshot) if snapshot else None
            ),
            "policy": policy,
            "period_start_at": self._serialize_datetime(meter.period_start_at),
            "period_end_at": self._serialize_datetime(meter.period_end_at),
            "usage_totals": meter.totals,
            "batch_limits": batch_limits,
            "pro_cloud_runtime": pro_cloud_runtime,
            "subscription_grace": self._build_subscription_grace_state(
                subscription=subscription,
                policy=policy,
                period_end_at=meter.period_end_at,
                now=now,
            ),
            "budget_state": budget_state,
        }

    def reconcile_billing_snapshot(self, site_id: str) -> dict[str, object]:
        now = self.now_factory()
        with get_session(self.database_url) as session:
            repository = CommercialRepository(session)
            site = repository.get_site(site_id)
            if site is None:
                raise CommercialNotFoundError(
                    "service.site_not_found",
                    f"site '{site_id}' was not found",
                )

            subscription = repository.get_latest_account_subscription(site.account_id or "")
            if subscription is None:
                raise CommercialNotFoundError(
                    "service.subscription_not_found",
                    f"no subscription was found for site '{site_id}'",
                )

            meter = self._read_site_meter(repository, site_id, subscription, now)
            snapshots = repository.list_billing_snapshots(site_id)
            plan_version = self._resolve_current_subscription_plan_version(repository, subscription)
            policy = self._normalize_commercial_policy(getattr(plan_version, "policy_json", None))
            return self._build_site_billing_reconciliation(
                site_id, subscription, meter, snapshots, policy,
            )

    def _build_site_billing_reconciliation(
        self,
        site_id: str,
        subscription: AccountSubscription,
        meter: _SiteMeterRead,
        snapshots: Sequence[BillingSnapshot],
        policy: dict[str, object],
    ) -> dict[str, object]:
        current_snapshot = next(
            (
                item
                for item in snapshots
                if item.subscription_id == subscription.subscription_id
                and self._normalize_datetime(item.period_start_at) == meter.period_start_at
                and self._normalize_datetime(item.period_end_at) == meter.period_end_at
            ),
            None,
        )
        snapshot_payload = (
            self._serialize_billing_snapshot(current_snapshot) if current_snapshot else None
        )
        snapshot_totals = current_snapshot.totals_json if current_snapshot is not None else {}
        snapshot_breakdown = current_snapshot.breakdown_json if current_snapshot is not None else None
        tolerance = self._normalize_reconciliation_tolerance(policy.get("reconciliation"))
        mismatch = self._build_billing_mismatch(
            ledger_totals=meter.totals,
            snapshot_totals=snapshot_totals if isinstance(snapshot_totals, dict) else {},
            ledger_by_family=meter.by_family,
            snapshot_by_family=(
                snapshot_breakdown.get("ability_families")
                if isinstance(snapshot_breakdown, dict) else None
            ),
            tolerance=tolerance,
            snapshot_present=current_snapshot is not None,
            snapshot_currency=current_snapshot.currency if current_snapshot is not None else None,
        )
        return {
            "site_id": site_id,
            "subscription_id": subscription.subscription_id,
            "plan_version_id": subscription.plan_version_id,
            "period_start_at": self._serialize_datetime(meter.period_start_at),
            "period_end_at": self._serialize_datetime(meter.period_end_at),
            "ledger_totals": meter.totals,
            "snapshot": snapshot_payload,
            "reconciliation": mismatch,
        }

    def list_operator_managed_points_packs(
        self,
        *,
        repository: CommercialRepository | None = None,
    ) -> list[dict[str, object]]:
        def _normalize_recommended_tiers(value: object) -> list[str]:
            if not isinstance(value, (list, tuple, set)):
                return []
            return [str(item).strip() for item in value if str(item).strip()]

        def _serialize_pack(
            template: dict[str, object],
            overlay: dict[str, object] | None,
        ) -> dict[str, object]:
            merged = dict(template)
            if overlay:
                merged.update(overlay)
            return {
                "pack_id": str(merged.get("pack_id") or ""),
                "label": str(merged.get("label") or ""),
                "points_label": str(merged.get("points_label") or ""),
                "points_equivalent": self._coerce_int(merged.get("points_equivalent")),
                "ai_credits_increment": round(
                    float(self._coerce_float(merged.get("ai_credits_increment"))),
                    6,
                ),
                "display_order": self._coerce_int(merged.get("display_order")),
                "recommended_for_tiers": _normalize_recommended_tiers(
                    merged.get("recommended_for_tiers")
                ),
                "runs_increment": round(
                    float(self._coerce_float(merged.get("runs_increment"))),
                    6,
                ),
                "tokens_increment": round(
                    float(self._coerce_float(merged.get("tokens_increment"))),
                    6,
                ),
                "cost_cny_increment": round(
                    float(self._coerce_float(merged.get("cost_cny_increment"))),
                    6,
                ),
                "operator_note": str(merged.get("operator_note") or ""),
                "active": bool(merged.get("active", True)),
                "has_operator_overlay": bool(overlay),
                "overlay_updated_at": (
                    str(overlay.get("overlay_updated_at") or "")
                    if isinstance(overlay, dict)
                    else ""
                ),
            }

        def _build_items(active_repository: CommercialRepository) -> list[dict[str, object]]:
            overlays = self._load_operator_managed_points_pack_overlays(active_repository)
            items = [
                _serialize_pack(
                    template,
                    overlays.get(str(template.get("pack_id") or "")),
                )
                for template in OPERATOR_MANAGED_POINTS_PACK_REGISTRY.values()
            ]
            return sorted(
                items,
                key=lambda item: (
                    self._coerce_int(item.get("display_order")),
                    str(item.get("pack_id") or ""),
                ),
            )

        if repository is not None:
            return _build_items(repository)
        with get_session(self.database_url) as session:
            return _build_items(CommercialRepository(session))

    def apply_operator_managed_subscription_topup(
        self,
        *,
        subscription_id: str,
        pack_id: str = "",
        ai_credits_increment: float = 0.0,
        runs_increment: float = 0.0,
        tokens_increment: float = 0.0,
        cost_cny_increment: float = 0.0,
        reason: str = "",
        note: str = "",
        target_period_start_at: datetime | None = None,
        target_period_end_at: datetime | None = None,
        audit_context: ServiceAuditContext | None = None,
    ) -> dict[str, object]:
        normalized_reason = str(reason or "").strip()
        normalized_note = str(note or "").strip()
        if not normalized_reason:
            raise CommercialValidationError(
                "service.subscription_topup_reason_required",
                "operator-managed top-up requires an operator reason",
            )

        with get_session(self.database_url) as session:
            repository = CommercialRepository(session)
            payload = self._apply_operator_managed_subscription_topup_in_session(
                repository=repository,
                subscription_id=subscription_id,
                pack_id=pack_id,
                ai_credits_increment=ai_credits_increment,
                runs_increment=runs_increment,
                tokens_increment=tokens_increment,
                cost_cny_increment=cost_cny_increment,
                reason=normalized_reason,
                note=normalized_note,
                target_period_start_at=target_period_start_at,
                target_period_end_at=target_period_end_at,
                audit_context=audit_context,
            )
            session.commit()
            return payload

    def rebuild_subscription_billing_snapshots(
        self,
        subscription_id: str,
        *,
        audit_context: ServiceAuditContext | None = None,
    ) -> dict[str, object]:
        with get_session(self.database_url) as session:
            repository = CommercialRepository(session)
            subscription = repository.get_subscription(subscription_id)
            if subscription is None:
                raise CommercialNotFoundError(
                    "service.subscription_not_found",
                    f"subscription '{subscription_id}' was not found",
                )
            covered_sites = repository.list_sites(account_id=subscription.account_id, limit=None)
            period_start_at, period_end_at = self._resolve_period(subscription, self.now_factory())
            refresh = self._refresh_subscription_billing_snapshots_in_session(
                repository=repository,
                subscription=subscription,
                covered_sites=covered_sites,
                period_start_at=period_start_at,
                period_end_at=period_end_at,
            )
            latest_billing_snapshots = repository.get_latest_billing_snapshots_by_site(
                site_ids=[
                    str(site.site_id or "")
                    for site in covered_sites
                    if str(site.site_id or "").strip()
                ]
            )
            payload: dict[str, object] = {
                "subscription": self._serialize_subscription(subscription),
                "billing_snapshot_refresh": refresh,
                "billing_snapshot_status": self._build_subscription_billing_snapshot_status(
                    subscription=subscription,
                    sites=covered_sites,
                    latest_billing_snapshots=latest_billing_snapshots,
                    period_start_at=period_start_at,
                    period_end_at=period_end_at,
                ),
            }
            self._record_service_audit_in_session(
                repository=repository,
                audit_context=audit_context,
                event_kind="subscription.billing_snapshot.rebuild",
                outcome="succeeded",
                account_id=subscription.account_id,
                subscription_id=subscription.subscription_id,
                plan_id=subscription.plan_id,
                plan_version_id=subscription.plan_version_id,
                scope_kind="subscription",
                scope_id=subscription.subscription_id,
                payload_json=payload,
            )
            session.commit()
            return payload

    def list_admin_plans(
        self,
        *,
        status: str | None = None,
        limit: int = 100,
    ) -> dict[str, object]:
        with get_session(self.database_url) as session:
            repository = CommercialRepository(session)
            plans = repository.list_plans(status=status, limit=limit)
            versions = repository.list_plan_versions(limit=None)
            versions_by_plan: dict[str, list[object]] = defaultdict(list)
            for version in versions:
                versions_by_plan[str(version.plan_id or "")].append(version)
            subscriptions = repository.list_subscriptions(limit=None)
        subscription_counts = Counter(
            subscription.plan_id for subscription in subscriptions if subscription.plan_id
        )
        active_subscription_counts = Counter(
            subscription.plan_id
            for subscription in subscriptions
            if subscription.plan_id
            and subscription.status
            in ADMIN_ACTIVE_SUBSCRIPTION_STATUSES
        )
        items = []
        for plan in plans:
            plan_id = str(plan.plan_id or "")
            serialized_versions = [
                self._serialize_plan_version(version)
                for version in versions_by_plan.get(plan_id, [])
            ]
            tier_summary = self._build_plan_tier_summary(plan, serialized_versions)
            latest_version = self._select_latest_plan_version(serialized_versions)
            items.append(
                {
                    "plan": self._serialize_plan(plan),
                    "tier_summary": tier_summary,
                    "latest_version": latest_version,
                    "published_version_count": sum(
                        1
                        for version in serialized_versions
                        if str(version.get("status") or "") == PLAN_VERSION_STATUS_PUBLISHED
                    ),
                    "subscription_counts": {
                        "total": int(subscription_counts.get(plan_id, 0)),
                        "active": int(active_subscription_counts.get(plan_id, 0)),
                    },
                }
            )
        return {
            "filters": {"status": status or "", "limit": limit},
            "tier_templates": self._list_plan_tier_templates(),
            "items": items,
        }

    def get_admin_plan(self, plan_id: str) -> dict[str, object]:
        with get_session(self.database_url) as session:
            repository = CommercialRepository(session)
            plan = repository.get_plan(plan_id)
            if plan is None:
                raise CommercialNotFoundError(
                    "service.plan_not_found",
                    f"plan '{plan_id}' was not found",
                )
            versions = repository.list_plan_versions(plan_id=plan_id, limit=None)
            offers = repository.list_plan_offers()
            subscriptions = repository.list_subscriptions(plan_id=plan_id, limit=None)
            account_ids = [
                subscription.account_id for subscription in subscriptions if subscription.account_id
            ]
            sites = repository.list_sites(account_ids=account_ids, limit=None)
            sites_by_account: dict[str, list[Site]] = defaultdict(list)
            for site in sites:
                if site.account_id:
                    sites_by_account[site.account_id].append(site)
            accounts = {
                account.account_id: account
                for account in repository.list_accounts(account_ids=account_ids, limit=None)
            }
        serialized_versions = [self._serialize_plan_version(version) for version in versions]
        tier_summary = self._build_plan_tier_summary(plan, serialized_versions)
        latest_version = self._select_latest_plan_version(serialized_versions)
        sales_offer = next(
            (
                cast(Any, self)._serialize_plan_offer(offer)
                for offer in offers
                if str(getattr(offer, "plan_id", "") or "") == plan_id
                and getattr(offer, "account_id", None) is None
                and str(getattr(offer, "purchase_mode", "") or "") == "self_serve"
                and str(getattr(offer, "offer_id", "") or "")
                == f"{tier_summary['tier_id']}_monthly_v1"
            ),
            None,
        )
        return {
            "plan": self._serialize_plan(plan),
            "tier_summary": tier_summary,
            "latest_version": latest_version,
            "sales_offer": sales_offer,
            "revision": self._admin_plan_revision(plan, latest_version, sales_offer),
            "package_fit_cues": self._build_plan_package_fit_cues(
                tier_summary=tier_summary,
                latest_version=latest_version,
            ),
            "subscriptions": [
                {
                    "subscription": self._serialize_subscription(subscription),
                    "account": (
                        cast(Any, self)._serialize_account(accounts[subscription.account_id])
                        if subscription.account_id in accounts
                        else None
                    ),
                    "sites": [
                        cast(Any, self)._serialize_site(site)
                        for site in sites_by_account.get(subscription.account_id, [])
                    ],
                    "expiry": self._serialize_expiry_state(subscription),
                }
                for subscription in subscriptions
            ],
        }

    @staticmethod
    def _admin_plan_revision(
        plan: Plan, version: dict[str, object] | None, offer: dict[str, object] | None
    ) -> str:
        # No timestamp assumptions. The durable epoch invalidates ABA / same-value
        # publications; the semantic fingerprint also covers pre-existing records.
        semantic_version = {
            key: value
            for key, value in (version or {}).items()
            if key not in {"created_at", "updated_at"}
        }
        material = {
            "plan_id": plan.plan_id,
            "status": plan.status,
            "metadata": plan.metadata_json or {},
            "version": semantic_version,
            "sales_offer": offer,
        }
        return (
            "plan-v1:"
            + hashlib.sha256(
                json.dumps(
                    material, sort_keys=True, separators=(",", ":"), ensure_ascii=True
                ).encode()
            ).hexdigest()
        )

    def update_admin_plan_parameters(
        self,
        *,
        plan_id: str,
        revision: str,
        monthly_included_points: float,
        site_limit: int,
        max_vector_documents: int,
        max_media_images: int,
        max_cost_cny_per_period: float,
        sales_price_cny: float,
        max_active_runs: int,
        max_batch_items: int,
        grace_period_days: int,
        audit_context: ServiceAuditContext | None = None,
    ) -> dict[str, object]:
        def _copy_mapping(value: object) -> dict[str, object]:
            return dict(value) if isinstance(value, dict) else {}

        with get_session(self.database_url) as session:
            repository = CommercialRepository(session)
            plan = repository.get_plan_for_update(plan_id)
            if plan is None:
                raise CommercialNotFoundError(
                    "service.plan_not_found", f"plan '{plan_id}' was not found"
                )
            versions = [
                self._serialize_plan_version(item)
                for item in repository.list_plan_versions(plan_id=plan_id, for_update=True)
            ]
            latest_version = self._select_latest_plan_version(versions)
            tier_id = self._infer_plan_tier_id(plan, versions)
            offer = repository.get_plan_offer_for_update(f"{tier_id}_monthly_v1")
            sales_offer = (
                cast(Any, self)._serialize_plan_offer(offer)
                if offer is not None
                and offer.plan_id == plan_id
                and offer.account_id is None
                and offer.purchase_mode == "self_serve"
                else None
            )
            if not revision or revision != self._admin_plan_revision(
                plan, latest_version, sales_offer
            ):
                raise CommercialConflictError(
                    "service.admin_plan_revision_conflict",
                    "Package parameters or sales availability changed. Read the latest values before saving.",
                )
            latest_version = _copy_mapping(latest_version)
            if not latest_version:
                raise CommercialNotFoundError(
                    "service.plan_version_not_found",
                    f"plan '{plan_id}' has no current version to update",
                )

            budgets = _copy_mapping(latest_version.get("budgets"))
            budgets.update(
                {
                    "max_ai_credits_per_period": monthly_included_points,
                    "max_cost_cny_per_period": max_cost_cny_per_period,
                }
            )
            concurrency = _copy_mapping(latest_version.get("concurrency"))
            concurrency["max_active_runs"] = max_active_runs
            policy = _copy_mapping(latest_version.get("policy"))
            subscription_policy = _copy_mapping(policy.get("subscription"))
            subscription_policy["grace_period_days"] = grace_period_days
            policy["subscription"] = subscription_policy
            metadata = _copy_mapping(latest_version.get("metadata"))
            metadata.update(
                {
                    "monthly_included_points": monthly_included_points,
                    "site_limit": site_limit,
                    "max_vector_documents": max_vector_documents,
                    "max_media_images": max_media_images,
                    "max_batch_items": max_batch_items,
                }
            )

            payload = self._publish_plan_version_in_session(
                repository=repository,
                plan_id=plan_id,
                plan_version_id=str(latest_version.get("plan_version_id") or ""),
                version_label=str(latest_version.get("version_label") or ""),
                status=str(latest_version.get("status") or PLAN_VERSION_STATUS_PUBLISHED),
                currency=str(latest_version.get("currency") or "CNY"),
                entitlements_json=_copy_mapping(latest_version.get("entitlements")),
                budgets_json=budgets,
                concurrency_json=concurrency,
                policy_json=policy,
                metadata_json=metadata,
                sales_price_cny=sales_price_cny,
                audit_context=audit_context,
                parameter_evidence={
                    "action": "parameters.update", "source_revision": revision,
                },
            )

            session.commit()
            return payload

    @staticmethod
    def _admin_plan_parameter_values(
        version: dict[str, object], sales_offer: dict[str, object] | None,
    ) -> dict[str, object]:
        budgets = cast(dict[str, object], version.get("budgets") or {})
        metadata = cast(dict[str, object], version.get("metadata") or {})
        concurrency = cast(dict[str, object], version.get("concurrency") or {})
        policy = cast(dict[str, object], version.get("policy") or {})
        subscription = cast(dict[str, object], policy.get("subscription") or {})
        parameters = {
            "monthly_included_points": budgets.get("max_ai_credits_per_period", 0),
            "site_limit": metadata.get("site_limit", 0),
            "max_vector_documents": metadata.get("max_vector_documents", 0),
            "max_media_images": metadata.get("max_media_images", 0),
            "max_cost_cny_per_period": budgets.get("max_cost_cny_per_period", 0),
            "sales_price_cny": sales_offer.get("amount", 0) if sales_offer else 0,
            "max_active_runs": concurrency.get("max_active_runs", 0),
            "max_batch_items": metadata.get("max_batch_items", 0),
            "grace_period_days": subscription.get("grace_period_days", 0),
        }
        return parameters

    def confirm_admin_plan_parameters(
        self, *, plan_id: str, operation_id: str, source_revision: str,
        audit_context: ServiceAuditContext,
    ) -> dict[str, object]:
        # Dedicated SELECT-only chain: no get_admin_site, reconciliation, bootstrap,
        # billing, audit writes or commit. Missing/ambiguous evidence is not failure
        # proof and must never authorize another write.
        result: dict[str, object] = {
            "plan_id": plan_id, "operation_id": operation_id,
            "action": "parameters.update", "source_revision": source_revision,
            "state": "unconfirmed", "current": None, "receipt": None,
        }
        with get_session(self.database_url) as session:
            repository = CommercialRepository(session)
            events = CommercialServiceAuditRepository(session).find_plan_parameter_events(
                plan_id=plan_id, operation_id=operation_id,
                actor_kind=audit_context.actor_kind, actor_ref=audit_context.actor_ref,
            )
            if len(events) != 1:
                return result
            event = events[0]
            payload = event.payload_json or {}
            evidence = payload.get("parameter_operation")
            if (
                not isinstance(evidence, dict)
                or evidence.get("action") != "parameters.update"
                or evidence.get("source_revision") != source_revision
                or payload.get("plan_id") != plan_id
                or payload.get("plan_version_id") != event.plan_version_id
                or event.scope_id != event.plan_version_id
            ):
                return result
            plan = repository.get_plan(plan_id)
            if plan is None:
                return result
            versions = [self._serialize_plan_version(row)
                        for row in repository.list_plan_versions(plan_id=plan_id)]
            current = self._select_latest_plan_version(versions)
            if current is None or current.get("plan_version_id") != event.plan_version_id:
                return result
            tier_id = self._infer_plan_tier_id(plan, versions)
            offer = repository.get_plan_offer(f"{tier_id}_monthly_v1")
            sales_offer = (
                cast(Any, self)._serialize_plan_offer(offer)
                if offer is not None and offer.plan_id == plan_id
                and offer.account_id is None and offer.purchase_mode == "self_serve" else None
            )
            parameters = self._admin_plan_parameter_values(current, sales_offer)
            if evidence.get("parameters") != parameters:
                return result
            result.update(
                state="confirmed",
                current={"revision": self._admin_plan_revision(plan, current, sales_offer),
                         "parameters": parameters, "plan_version_id": event.plan_version_id},
                receipt={"operation_id": operation_id, "plan_id": plan_id,
                         "plan_version_id": event.plan_version_id,
                         "actor_kind": event.actor_kind, "actor_ref": event.actor_ref,
                         "method": event.method, "path": event.path, "event_kind": event.event_kind,
                         "audit_event_id": event.id, "action": "parameters.update",
                         "source_revision": source_revision, "parameters": parameters},
            )
            return result

    def list_admin_subscriptions(
        self,
        *,
        status: str | None = None,
        status_group: str | None = None,
        account_id: str | None = None,
        customer_query: str | None = None,
        plan_id: str | None = None,
        expires_before: datetime | None = None,
        risk: str = "all",
        sort: str = "priority",
        offset: int = 0,
        limit: int = 100,
    ) -> dict[str, object]:
        if status_group not in (None, "", "active") or (status_group and status):
            raise CommercialValidationError(
                "service.admin_subscription_status_group_invalid",
                "status_group must be active and cannot be combined with status",
            )
        statuses = list(ADMIN_ACTIVE_SUBSCRIPTION_STATUSES) if status_group else None
        normalized_offset = max(0, int(offset or 0))
        resolved_limit = max(1, int(limit or 100))
        normalized_sort = str(sort or "priority").strip().lower()
        if normalized_sort not in ADMIN_SUBSCRIPTION_SORTS:
            raise CommercialValidationError(
                "service.admin_subscription_sort_invalid",
                "subscription sort must be one of: priority, expiry, customer",
            )
        normalized_risk = str(risk or "all").strip().lower()
        if normalized_risk not in ADMIN_SUBSCRIPTION_RISK_FILTERS:
            raise CommercialValidationError(
                "service.admin_subscription_risk_invalid",
                "subscription risk must be one of: all, needs_action, critical, warning, monitor, stable",
            )
        now = self._normalize_datetime(self.now_factory())
        with get_session(self.database_url) as session:
            repository = CommercialRepository(session)
            total = repository.count_subscriptions(
                status=status,
                statuses=statuses,
                account_id=account_id,
                customer_query=customer_query,
                plan_id=plan_id,
                current_period_end_before=expires_before,
            )
            if total > ADMIN_SUBSCRIPTION_QUEUE_MAX_SUBSCRIPTIONS:
                raise CommercialValidationError(
                    "service.admin_subscription_queue_scope_too_broad",
                    "subscription queue scope exceeds 500 records; narrow the filters",
                )
            subscriptions = repository.list_subscriptions(
                status=status,
                statuses=statuses,
                account_id=account_id,
                customer_query=customer_query,
                plan_id=plan_id,
                current_period_end_before=expires_before,
                limit=ADMIN_SUBSCRIPTION_QUEUE_MAX_SUBSCRIPTIONS,
            )
            account_ids = [subscription.account_id for subscription in subscriptions]
            accounts = {
                account.account_id: account
                for account in repository.list_accounts(account_ids=account_ids, limit=None)
            }
            site_counts = repository.count_sites_by_account(account_ids=account_ids)
            if sum(site_counts.values()) > ADMIN_SUBSCRIPTION_QUEUE_MAX_SITES:
                raise CommercialValidationError(
                    "service.admin_subscription_queue_site_scope_too_broad",
                    "subscription queue site scope exceeds 500 records; narrow the filters",
                )
            sites = repository.list_sites(
                account_ids=account_ids,
                limit=ADMIN_SUBSCRIPTION_QUEUE_MAX_SITES,
            )
            sites_by_account: dict[str, list[Site]] = defaultdict(list)
            for site in sites:
                if site.account_id:
                    sites_by_account[site.account_id].append(site)
            latest_billing_by_site = repository.get_latest_billing_snapshots_by_site(
                site_ids=[site.site_id for site in sites],
            )

        enriched_items: list[tuple[dict[str, object], AccountSubscription]] = []
        for subscription in subscriptions:
            account_sites = sites_by_account.get(subscription.account_id, [])
            period_start_at, period_end_at = self._resolve_period(subscription, now)
            billing_snapshot_status = self._build_subscription_billing_snapshot_status(
                subscription=subscription,
                sites=account_sites,
                latest_billing_snapshots=latest_billing_by_site,
                period_start_at=period_start_at,
                period_end_at=period_end_at,
            )
            operator_risk = self._build_admin_subscription_operator_risk(
                subscription=subscription,
                billing_snapshot_status=billing_snapshot_status,
                now=now,
            )
            enriched_items.append(
                (
                    {
                        "subscription": self._serialize_subscription(subscription),
                        "account": (
                            cast(Any, self)._serialize_account(accounts[subscription.account_id])
                            if subscription.account_id in accounts
                            else None
                        ),
                        "covered_sites": [
                            cast(Any, self)._serialize_site(site) for site in account_sites
                        ],
                        "coverage": self._build_subscription_coverage_summary(
                            subscription,
                            site_count=len(account_sites),
                        ),
                        "expiry": self._serialize_expiry_state(subscription),
                        "latest_billing_snapshots": [
                            self._serialize_billing_snapshot(latest_billing_by_site[site.site_id])
                            for site in account_sites
                            if site.site_id in latest_billing_by_site
                        ],
                        "billing_snapshot_status": billing_snapshot_status,
                        "operator_risk": operator_risk,
                    },
                    subscription,
                )
            )

        def _expiry_sort_value(subscription: AccountSubscription) -> float:
            period_end_at = subscription.current_period_end_at
            if period_end_at is None:
                return float("inf")
            return self._normalize_datetime(period_end_at).timestamp()

        def _customer_sort_value(item: dict[str, object]) -> tuple[str, str]:
            account = item.get("account")
            account_mapping = account if isinstance(account, dict) else {}
            subscription = item.get("subscription")
            subscription_mapping = subscription if isinstance(subscription, dict) else {}
            account_id_value = str(subscription_mapping.get("account_id") or "")
            metadata = account_mapping.get("metadata")
            metadata = metadata if isinstance(metadata, dict) else {}
            customer_value = str(
                metadata.get("operator_display_name")
                or account_mapping.get("name")
                or account_id_value
            )
            return customer_value.casefold(), account_id_value.casefold()

        def _sort_key(
            entry: tuple[dict[str, object], AccountSubscription],
        ) -> tuple[object, ...]:
            item, subscription = entry
            customer_name, account_id_value = _customer_sort_value(item)
            subscription_id = str(subscription.subscription_id or "")
            expiry_value = _expiry_sort_value(subscription)
            if normalized_sort == "customer":
                return customer_name, account_id_value, subscription_id
            if normalized_sort == "expiry":
                return expiry_value, customer_name, account_id_value, subscription_id
            operator_risk = item.get("operator_risk")
            operator_risk_mapping = operator_risk if isinstance(operator_risk, dict) else {}
            risk_level = str(operator_risk_mapping.get("level") or "monitor")
            return (
                ADMIN_SUBSCRIPTION_RISK_RANK.get(risk_level, 2),
                expiry_value,
                customer_name,
                account_id_value,
                subscription_id,
            )

        enriched_items.sort(key=_sort_key)
        summary_counts = Counter(
            str(cast(dict[str, object], item["operator_risk"]).get("level") or "monitor")
            for item, _subscription in enriched_items
        )
        if normalized_risk == "needs_action":
            filtered_items = [
                entry
                for entry in enriched_items
                if str(cast(dict[str, object], entry[0]["operator_risk"]).get("level") or "monitor")
                in {"critical", "warning", "monitor"}
            ]
        elif normalized_risk == "all":
            filtered_items = enriched_items
        else:
            filtered_items = [
                entry
                for entry in enriched_items
                if str(cast(dict[str, object], entry[0]["operator_risk"]).get("level") or "monitor")
                == normalized_risk
            ]
        filtered_total = len(filtered_items)
        items = [
            item
            for item, _subscription in filtered_items[
                normalized_offset : normalized_offset + resolved_limit
            ]
        ]
        return {
            "filters": {
                "status": status or "",
                "status_group": status_group or "",
                "account_id": account_id or "",
                "customer": customer_query or "",
                "plan_id": plan_id or "",
                "expires_before": self._serialize_datetime(expires_before),
                "risk": normalized_risk,
                "sort": normalized_sort,
                "offset": normalized_offset,
                "limit": resolved_limit,
            },
            "summary": {
                "critical": summary_counts["critical"],
                "warning": summary_counts["warning"],
                "monitor": summary_counts["monitor"],
                "stable": summary_counts["stable"],
            },
            "items": items,
            "total": filtered_total,
            "pagination": {
                "offset": normalized_offset,
                "limit": resolved_limit,
                "total": filtered_total,
                "has_more": normalized_offset + len(items) < filtered_total,
            },
        }

    def _build_admin_subscription_operator_risk(
        self,
        *,
        subscription: AccountSubscription,
        billing_snapshot_status: dict[str, object],
        now: datetime,
    ) -> dict[str, str]:
        subscription_status = str(subscription.status or "").strip().lower()
        snapshot_status = str(billing_snapshot_status.get("status") or "unknown").strip().lower()
        if subscription_status in {"past_due", "expired", "suspended"}:
            return {
                "level": "critical",
                "reason_code": subscription_status,
            }
        if snapshot_status in {"stale", "missing"}:
            return {
                "level": "warning",
                "reason_code": f"snapshot_{snapshot_status}",
            }
        period_end_at = subscription.current_period_end_at
        if period_end_at is not None:
            seconds_until_end = (self._normalize_datetime(period_end_at) - now).total_seconds()
            if 0 <= seconds_until_end <= 14 * 86400:
                return {
                    "level": "warning",
                    "reason_code": "expiring",
                }
        if subscription_status in {"trialing", "canceled"}:
            return {
                "level": "monitor",
                "reason_code": subscription_status,
            }
        if snapshot_status == "unknown":
            return {
                "level": "monitor",
                "reason_code": "snapshot_unknown",
            }
        return {
            "level": "stable",
            "reason_code": "stable",
        }

    def _list_account_period_meter_events(
        self,
        repository: CommercialUsageQueries,
        *,
        account_id: str,
        subscription: AccountSubscription | None,
        period_start_at: datetime,
        period_end_at: datetime | None,
    ) -> list[UsageMeterEvent]:
        # Keep subscription and upper-bound checks on the ORM-visible rows.
        return [
            event
            for event in repository.list_usage_meter_events_for_admin(
                account_ids=[account_id],
                since=period_start_at,
                limit=None,
            )
            if (
                subscription is None
                or str(getattr(event, "subscription_id", "") or "") == subscription.subscription_id
            )
            and (
                period_end_at is None
                or (
                    (event_created_at := getattr(event, "created_at", None)) is not None
                    and self._normalize_datetime(event_created_at) <= period_end_at
                )
            )
        ]

    def get_admin_subscription(self, subscription_id: str) -> dict[str, object]:
        with get_session(self.database_url) as session:
            repository = CommercialRepository(session)
            subscription = repository.get_subscription(subscription_id)
            if subscription is None:
                raise CommercialNotFoundError(
                    "service.subscription_not_found",
                    f"subscription '{subscription_id}' was not found",
                )
            account = (
                repository.get_account(subscription.account_id) if subscription.account_id else None
            )
            plan = repository.get_plan(subscription.plan_id) if subscription.plan_id else None
            plan_version = self._resolve_current_subscription_plan_version(
                repository,
                subscription,
            )
            sites = repository.list_sites(account_id=subscription.account_id, limit=None)
            billing_snapshots = repository.get_latest_billing_snapshots_by_site(
                site_ids=[site.site_id for site in sites]
            )
            policy = self._normalize_commercial_policy(getattr(plan_version, "policy_json", None))
            budgets = self._resolve_effective_subscription_budgets(
                plan_version=plan_version,
                subscription=subscription,
            )
            now = self.now_factory()
            period_start_at, period_end_at = self._resolve_period(subscription, now)
            meter_events = self._list_account_period_meter_events(
                repository,
                account_id=subscription.account_id,
                subscription=subscription,
                period_start_at=period_start_at,
                period_end_at=period_end_at,
            )
            usage_totals = self._aggregate_meter_events(meter_events)
            budget_state = self._build_budget_policy_state(
                repository=repository,
                subscription=subscription,
                policy=policy,
                budgets=budgets,
                totals=usage_totals,
                period_start_at=period_start_at,
            )
            topup_summary = self._build_subscription_topup_summary(
                subscription, repository=repository
            )
            site_count = repository.count_sites_by_account(
                account_ids=[subscription.account_id]
            ).get(subscription.account_id or "", 0)
        return {
            "subscription": self._serialize_subscription(subscription),
            "expiry": self._serialize_expiry_state(subscription),
            "account": cast(Any, self)._serialize_account(account) if account is not None else None,
            "covered_sites": [cast(Any, self)._serialize_site(site) for site in sites],
            "plan": self._serialize_plan(plan) if plan is not None else None,
            "plan_version": (
                self._serialize_plan_version(plan_version) if plan_version is not None else None
            ),
            "latest_billing_snapshots": [
                self._serialize_billing_snapshot(snapshot)
                for snapshot in billing_snapshots.values()
            ],
            "billing_snapshot_status": self._build_subscription_billing_snapshot_status(
                subscription=subscription,
                sites=sites,
                latest_billing_snapshots=billing_snapshots,
                period_start_at=period_start_at,
                period_end_at=period_end_at,
            ),
            "coverage": self._build_subscription_coverage_summary(
                subscription,
                site_count=site_count,
                site_limit=cast(Any, self)._resolve_site_limit(
                    plan_version=plan_version,
                    subscription=subscription,
                ),
            ),
            "commercial_policy": policy,
            "budget_headroom": self._build_subscription_budget_headroom(
                plan_version=plan_version,
                effective_budgets=budgets,
                topup_summary=topup_summary,
            ),
            "budget_state": budget_state,
            "subscription_grace": self._build_subscription_grace_state(
                subscription=subscription,
                policy=policy,
                period_end_at=period_end_at,
                now=now,
            ),
            "usage_totals": usage_totals,
            "topup_summary": topup_summary,
        }

    def inspect_usage_meter(self, site_id: str, *, limit: int = 50) -> dict[str, object]:
        with get_session(self.database_url) as session:
            repository = CommercialRepository(session)
            site = repository.get_site(site_id)
            if site is None:
                raise CommercialNotFoundError(
                    "service.site_not_found",
                    f"site '{site_id}' was not found",
                )
            subscription = repository.get_latest_account_subscription(site.account_id or "")
            meter = self._read_site_meter(repository, site_id, subscription, self.now_factory())
            return self._build_usage_meter(site_id, subscription, meter, limit=limit)

    def _build_usage_meter(
        self,
        site_id: str,
        subscription: AccountSubscription | None,
        meter: _SiteMeterRead,
        *,
        limit: int,
    ) -> dict[str, object]:
        events = meter.events[: max(1, limit)]
        return {
            "site_id": site_id,
            "subscription_id": subscription.subscription_id if subscription else "",
            "period_start_at": self._serialize_datetime(meter.period_start_at),
            "period_end_at": self._serialize_datetime(meter.period_end_at),
            "totals": meter.totals,
            "items": [self._serialize_meter_event(event) for event in events],
        }

    def _ensure_free_version_in_session(
        self,
        *,
        repository: CommercialSubscriptionLifecycleRepository,
    ) -> tuple[str, str]:
        tier_id = "free"
        baseline = PLAN_TIER_REGISTRY[tier_id]
        plan_id = DEFAULT_FREE_PLAN_ID
        plan_version_id = DEFAULT_FREE_PLAN_VERSION_ID

        repository.upsert_plan(
            plan_id=plan_id,
            name=str(baseline.get("package_alias") or "Free"),
            status=PLAN_STATUS_ACTIVE,
            description=str(baseline.get("positioning") or ""),
            metadata_json={
                "tier_id": tier_id,
                "package_alias": str(baseline.get("package_alias") or "Free"),
                "plan_kind": DEFAULT_FREE_PLAN_KIND,
                "source": DEFAULT_FREE_PLAN_SOURCE,
            },
        )

        policy_baseline = self._sanitize_payload_dict(baseline.get("policy_baseline")) or {}
        budgets_template = self._sanitize_payload_dict(baseline.get("budgets_template")) or {}
        concurrency_template = (
            self._sanitize_payload_dict(baseline.get("concurrency_template")) or {}
        )
        repository.upsert_plan_version(
            plan_version_id=plan_version_id,
            plan_id=plan_id,
            version_label="v1",
            status=PLAN_VERSION_STATUS_PUBLISHED,
            currency="CNY",
            entitlements_json=cast(dict[str, object], DEFAULT_RUNTIME_ENTITLEMENTS),
            budgets_json=budgets_template,
            concurrency_json=concurrency_template,
            policy_json={
                "subscription": {
                    "grace_period_days": self._coerce_int(policy_baseline.get("grace_period_days")),
                },
            },
            metadata_json={
                "tier_id": tier_id,
                "package_alias": str(baseline.get("package_alias") or "Free"),
                "plan_kind": DEFAULT_FREE_PLAN_KIND,
                "site_limit": self._coerce_int(baseline.get("site_limit")),
                "max_vector_documents": self._coerce_int(baseline.get("max_vector_documents")),
                "max_media_images": self._coerce_int(baseline.get("max_media_images")),
                "monthly_included_points": self._coerce_int(
                    baseline.get("monthly_included_points")
                ),
                "max_batch_items": self._coerce_int(baseline.get("max_batch_items")),
                "nightly_inspection_runs_per_period": self._coerce_int(
                    baseline.get("nightly_inspection_runs_per_period")
                ),
                "nightly_inspection_retention_days": max(
                    1,
                    self._coerce_int(baseline.get("nightly_inspection_retention_days") or 14),
                ),
                "nightly_inspection_payload_modes": self._normalize_list(
                    baseline.get("nightly_inspection_payload_modes"),
                    default=["metadata_only"],
                ),
                "automation_enabled": bool(baseline.get("automation_enabled")),
                "api_enabled": bool(baseline.get("api_enabled")),
                "openclaw_enabled": bool(baseline.get("openclaw_enabled")),
                "source": DEFAULT_FREE_PLAN_SOURCE,
            },
        )
        return plan_id, plan_version_id

    def _ensure_plan_tier_version_in_session(
        self,
        *,
        repository: CommercialSubscriptionLifecycleRepository,
        tier_id: str,
    ) -> tuple[str, str]:
        if tier_id == "free":
            return self._ensure_free_version_in_session(repository=repository)

        baseline = PLAN_TIER_REGISTRY.get(tier_id)
        if baseline is None:
            raise CommercialNotFoundError(
                "service.plan_tier_not_found",
                f"plan tier '{tier_id}' was not found",
            )

        plan_id, plan_version_id = CANONICAL_TIER_PLAN_IDS[tier_id]
        repository.get_plan_for_update(plan_id)
        existing_versions = repository.list_plan_versions(
            plan_id=plan_id,
            status=PLAN_VERSION_STATUS_PUBLISHED,
            limit=1,
        )
        if repository.get_plan(plan_id) is not None and existing_versions:
            return plan_id, existing_versions[0].plan_version_id
        policy_baseline = self._sanitize_payload_dict(baseline.get("policy_baseline")) or {}
        budgets_template = self._sanitize_payload_dict(baseline.get("budgets_template")) or {}
        concurrency_template = (
            self._sanitize_payload_dict(baseline.get("concurrency_template")) or {}
        )
        package_alias = str(
            baseline.get("package_alias") or baseline.get("label") or tier_id.title()
        )

        repository.upsert_plan(
            plan_id=plan_id,
            name=package_alias,
            status=PLAN_STATUS_ACTIVE,
            description=str(baseline.get("positioning") or ""),
            metadata_json={
                "tier_id": tier_id,
                "package_alias": package_alias,
                "source": "canonical_package_shell_v1",
            },
        )
        repository.upsert_plan_version(
            plan_version_id=plan_version_id,
            plan_id=plan_id,
            version_label="v1",
            status=PLAN_VERSION_STATUS_PUBLISHED,
            currency="CNY",
            entitlements_json=cast(dict[str, object], DEFAULT_RUNTIME_ENTITLEMENTS),
            budgets_json=budgets_template,
            concurrency_json=concurrency_template,
            policy_json={
                "subscription": {
                    "grace_period_days": self._coerce_int(policy_baseline.get("grace_period_days")),
                },
            },
            metadata_json={
                "tier_id": tier_id,
                "package_alias": package_alias,
                "monthly_included_points": self._coerce_int(
                    baseline.get("monthly_included_points")
                ),
                "site_limit": self._coerce_int(baseline.get("site_limit")),
                "max_vector_documents": self._coerce_int(baseline.get("max_vector_documents")),
                "max_media_images": self._coerce_int(baseline.get("max_media_images")),
                "max_batch_items": self._coerce_int(baseline.get("max_batch_items")),
                "nightly_inspection_runs_per_period": self._coerce_int(
                    baseline.get("nightly_inspection_runs_per_period")
                ),
                "nightly_inspection_retention_days": max(
                    1,
                    self._coerce_int(baseline.get("nightly_inspection_retention_days") or 14),
                ),
                "nightly_inspection_payload_modes": self._normalize_list(
                    baseline.get("nightly_inspection_payload_modes"),
                    default=["metadata_only"],
                ),
                "automation_enabled": bool(baseline.get("automation_enabled")),
                "api_enabled": bool(baseline.get("api_enabled")),
                "openclaw_enabled": bool(baseline.get("openclaw_enabled")),
                "source": "canonical_package_shell_v1",
            },
        )
        return plan_id, plan_version_id

    def _apply_operator_managed_subscription_topup_in_session(
        self,
        *,
        repository: CommercialRepository,
        subscription_id: str,
        pack_id: str = "",
        ai_credits_increment: float = 0.0,
        runs_increment: float = 0.0,
        tokens_increment: float = 0.0,
        cost_cny_increment: float = 0.0,
        reason: str,
        note: str = "",
        target_period_start_at: datetime | None = None,
        target_period_end_at: datetime | None = None,
        audit_context: ServiceAuditContext | None = None,
    ) -> dict[str, object]:
        now = self.now_factory()
        selected_pack = self._resolve_operator_managed_points_pack(pack_id, repository=repository)
        pack_ai_credits_increment = (
            self._coerce_float(selected_pack.get("ai_credits_increment")) if selected_pack else 0.0
        )
        pack_runs_increment = (
            self._coerce_float(selected_pack.get("runs_increment")) if selected_pack else 0.0
        )
        pack_tokens_increment = (
            self._coerce_float(selected_pack.get("tokens_increment")) if selected_pack else 0.0
        )
        pack_cost_cny_increment = (
            self._coerce_float(selected_pack.get("cost_cny_increment"))
            if selected_pack
            else 0.0
        )
        normalized_ai_credits = max(
            0.0,
            pack_ai_credits_increment + self._coerce_float(ai_credits_increment),
        )
        normalized_runs = max(0.0, pack_runs_increment + self._coerce_float(runs_increment))
        normalized_tokens = max(0.0, pack_tokens_increment + self._coerce_float(tokens_increment))
        normalized_cost = max(
            0.0,
            pack_cost_cny_increment + self._coerce_float(cost_cny_increment),
        )
        if (
            normalized_ai_credits <= 0
            and normalized_runs <= 0
            and normalized_tokens <= 0
            and normalized_cost <= 0
        ):
            raise CommercialValidationError(
                "service.subscription_topup_invalid",
                "operator-managed top-up requires either a standard pack or at least one positive budget increment",
            )
        subscription = repository.get_subscription(subscription_id)
        if subscription is None:
            raise CommercialNotFoundError(
                "service.subscription_not_found",
                f"subscription '{subscription_id}' was not found",
            )
        plan_version = self._resolve_current_subscription_plan_version(repository, subscription)
        if plan_version is None:
            raise CommercialNotFoundError(
                "service.plan_version_not_found",
                f"plan version '{subscription.plan_version_id}' was not found",
            )

        period_start_at, period_end_at = self._resolve_period(subscription, now)
        expected_period_start = self._serialize_datetime(period_start_at)
        expected_period_end = self._serialize_datetime(period_end_at)
        requested_period_start = self._serialize_datetime(target_period_start_at)
        requested_period_end = self._serialize_datetime(target_period_end_at)
        if target_period_start_at is not None and requested_period_start != expected_period_start:
            raise CommercialValidationError(
                "service.subscription_topup_period_mismatch",
                "operator-managed top-up target period does not match the active subscription period",
            )
        if target_period_end_at is not None and requested_period_end != expected_period_end:
            raise CommercialValidationError(
                "service.subscription_topup_period_mismatch",
                "operator-managed top-up target period does not match the active subscription period",
            )

        base_entitlements = self._normalize_entitlements(plan_version.entitlements_json)
        base_budgets = self._resolve_effective_subscription_budgets(
            plan_version=plan_version,
            subscription=subscription,
        )
        base_concurrency = self._normalize_concurrency(plan_version.concurrency_json)
        base_policy = self._normalize_commercial_policy(plan_version.policy_json)

        topup_id = f"topup_{uuid4().hex[:12]}"
        increment_payload = {
            "ai_credits": round(normalized_ai_credits, 6),
            "runs": round(normalized_runs, 6),
            "tokens": round(normalized_tokens, 6),
            "cost_cny": round(normalized_cost, 6),
        }
        updated_budgets = {
            "max_ai_credits_per_period": round(
                self._coerce_float(base_budgets.get("max_ai_credits_per_period"))
                + normalized_ai_credits,
                6,
            ),
            "max_runs_per_period": round(
                self._coerce_float(base_budgets.get("max_runs_per_period")) + normalized_runs,
                6,
            ),
            "max_tokens_per_period": round(
                self._coerce_float(base_budgets.get("max_tokens_per_period")) + normalized_tokens,
                6,
            ),
            "max_cost_cny_per_period": round(
                self._coerce_float(base_budgets.get("max_cost_cny_per_period"))
                + normalized_cost,
                6,
            ),
        }

        subscription_metadata = dict(subscription.metadata_json or {})
        topup_history = subscription_metadata.get("operator_managed_topups")
        topup_items = list(topup_history) if isinstance(topup_history, list) else []
        topup_record = {
            "topup_id": topup_id,
            "applied_at": self._serialize_datetime(now),
            "target_period_start_at": expected_period_start,
            "target_period_end_at": expected_period_end,
            "pack_id": str(selected_pack.get("pack_id") or "") if selected_pack else "",
            "pack_label": str(selected_pack.get("label") or "") if selected_pack else "",
            "points_label": str(selected_pack.get("points_label") or "") if selected_pack else "",
            "increments": increment_payload,
            "reason": reason,
            "note": note,
            "actor_kind": audit_context.actor_kind if audit_context else "",
            "actor_ref": audit_context.actor_ref if audit_context else "",
        }
        topup_items.append(topup_record)
        subscription_metadata["operator_managed_topups"] = topup_items[-20:]
        subscription_metadata["current_period_topup_totals"] = (
            self._sum_operator_managed_topup_totals_for_period(
                topup_items,
                expected_period_start=expected_period_start,
                expected_period_end=expected_period_end,
            )
        )

        subscription.metadata_json = subscription_metadata
        if normalized_ai_credits > 0:
            # Visibility-only grant: package_limit already includes the increment.
            repository.record_credit_ledger_entry(
                account_id=subscription.account_id,
                site_id=None,
                subscription_id=subscription.subscription_id,
                plan_version_id=plan_version.plan_version_id,
                run_id=None,
                provider_call_id=None,
                event_type=CREDIT_LEDGER_EVENT_GRANT,
                source_type=SUBSCRIPTION_TOPUP_SOURCE_TYPE,
                source_id=topup_id,
                ai_credit_delta=round(normalized_ai_credits, 6),
                quantity=round(normalized_ai_credits, 6),
                unit="ai_credits",
                rate=1.0,
                rate_unit=None,
                rate_version=AI_CREDIT_RATE_VERSION,
                idempotency_key=f"subscription_topup:{topup_id}",
                metadata_json={
                    "topup_id": topup_id,
                    "pack_id": str(selected_pack.get("pack_id") or "") if selected_pack else "",
                    "pack_label": str(selected_pack.get("label") or "") if selected_pack else "",
                    "points_label": (
                        str(selected_pack.get("points_label") or "") if selected_pack else ""
                    ),
                    "reason": reason,
                    "note": note,
                    "period_start_at": expected_period_start,
                    "period_end_at": expected_period_end,
                    "affects_package_quota": False,
                    "package_limit_already_increased": True,
                },
                created_at=now,
            )
        repository.supersede_entitlement_snapshots(subscription.account_id)
        snapshot = repository.create_entitlement_snapshot(
            account_id=subscription.account_id,
            subscription_id=subscription.subscription_id,
            plan_version_id=plan_version.plan_version_id,
            entitlements_json=base_entitlements,
            budgets_json=cast(dict[str, object], updated_budgets),
            concurrency_json=base_concurrency,
            policy_json=base_policy,
            site_limit=cast(Any, self)._resolve_site_limit(
                plan_version=plan_version,
                subscription=subscription,
            ),
            metadata_json={
                "source": "subscription_topup",
                "topup_id": topup_id,
                "target_period_start_at": expected_period_start,
                "target_period_end_at": expected_period_end,
                "pack_id": str(selected_pack.get("pack_id") or "") if selected_pack else "",
                "pack_label": str(selected_pack.get("label") or "") if selected_pack else "",
                "points_label": str(selected_pack.get("points_label") or "")
                if selected_pack
                else "",
                "increments": increment_payload,
                "reason": reason,
            },
        )
        covered_sites = repository.list_sites(account_id=subscription.account_id, limit=None)
        billing_snapshot_refresh = self._refresh_subscription_billing_snapshots_in_session(
            repository=repository,
            subscription=subscription,
            covered_sites=covered_sites,
            period_start_at=period_start_at,
            period_end_at=period_end_at,
        )
        latest_billing_snapshots = repository.get_latest_billing_snapshots_by_site(
            site_ids=[
                str(site.site_id or "") for site in covered_sites if str(site.site_id or "").strip()
            ]
        )
        payload: dict[str, object] = {
            "subscription": self._serialize_subscription(subscription),
            "entitlement_snapshot": self._serialize_entitlement_snapshot(snapshot),
            "topup": topup_record,
            "topup_summary": self._build_subscription_topup_summary(
                subscription, repository=repository
            ),
            "billing_snapshot_refresh": billing_snapshot_refresh,
            "billing_snapshot_status": self._build_subscription_billing_snapshot_status(
                subscription=subscription,
                sites=covered_sites,
                latest_billing_snapshots=latest_billing_snapshots,
                period_start_at=period_start_at,
                period_end_at=period_end_at,
            ),
        }
        self._record_service_audit_in_session(
            repository=repository,
            audit_context=audit_context,
            event_kind="subscription.topup",
            outcome="succeeded",
            account_id=subscription.account_id,
            subscription_id=subscription.subscription_id,
            plan_id=subscription.plan_id,
            plan_version_id=subscription.plan_version_id,
            scope_kind="subscription",
            scope_id=subscription.subscription_id,
            payload_json=payload,
        )
        return payload

    def _bind_subscription_in_session(
        self,
        *,
        repository: CommercialSubscriptionLifecycleRepository,
        subscription_id: str,
        account_id: str,
        plan_id: str,
        plan_version_id: str,
        status: str,
        current_period_start_at: datetime,
        current_period_end_at: datetime,
        metadata_json: dict[str, object] | None,
    ) -> tuple[AccountSubscription, AccountEntitlementSnapshot]:
        subscription = repository.upsert_account_subscription(
            subscription_id=subscription_id,
            account_id=account_id,
            plan_id=plan_id,
            plan_version_id=plan_version_id,
            status=status,
            current_period_start_at=current_period_start_at,
            current_period_end_at=current_period_end_at,
            started_at=current_period_start_at,
            canceled_at=None,
            suspended_at=None,
            metadata_json=metadata_json,
        )
        plan_version = repository.get_plan_version(plan_version_id)
        if plan_version is None:
            raise CommercialNotFoundError(
                "service.plan_version_not_found",
                f"plan version '{plan_version_id}' was not found",
            )
        repository.supersede_entitlement_snapshots(account_id)
        snapshot_site_limit = cast(Any, self)._resolve_site_limit(
            plan_version=plan_version,
            subscription=subscription,
        )
        snapshot = repository.create_entitlement_snapshot(
            account_id=account_id,
            subscription_id=subscription.subscription_id,
            plan_version_id=plan_version.plan_version_id,
            entitlements_json=self._normalize_entitlements(plan_version.entitlements_json),
            budgets_json=self._normalize_budgets(plan_version.budgets_json),
            concurrency_json=self._normalize_concurrency(plan_version.concurrency_json),
            policy_json=self._normalize_commercial_policy(plan_version.policy_json),
            site_limit=snapshot_site_limit,
            metadata_json={"source": "subscription_bind"},
        )
        return subscription, snapshot

    def _normalize_entitlements(
        self,
        raw: dict[str, object] | None,
    ) -> dict[str, object]:
        raw = raw if isinstance(raw, dict) else {}
        return {
            "ability_families": self._normalize_list(raw.get("ability_families"), default=["*"]),
            "channels": self._normalize_list(raw.get("channels"), default=["*"]),
            "execution_kinds": self._normalize_list(raw.get("execution_kinds"), default=["*"]),
            "execution_tiers": self._normalize_list(raw.get("execution_tiers"), default=["cloud"]),
            "data_classifications": self._normalize_list(
                raw.get("data_classifications"),
                default=["*"],
            ),
        }

    def _normalize_budgets(self, raw: dict[str, object] | None) -> dict[str, object]:
        raw = raw if isinstance(raw, dict) else {}
        if "max_cost_per_period" in raw:
            raise CommercialValidationError(
                "service.plan_budget_legacy_cost_field_removed",
                "use 'max_cost_cny_per_period'; 'max_cost_per_period' is not supported",
            )
        return {
            "max_ai_credits_per_period": self._coerce_float(raw.get("max_ai_credits_per_period")),
            "max_runs_per_period": self._coerce_float(raw.get("max_runs_per_period")),
            "max_tokens_per_period": self._coerce_float(raw.get("max_tokens_per_period")),
            "max_cost_cny_per_period": self._coerce_float(
                raw.get("max_cost_cny_per_period")
            ),
        }

    def _normalize_concurrency(self, raw: dict[str, object] | None) -> dict[str, object]:
        raw = raw if isinstance(raw, dict) else {}
        return {
            "max_active_runs": self._coerce_int(raw.get("max_active_runs")),
        }

    def _normalize_plan_currency(self, currency: object) -> str:
        normalized = str(currency or "").strip().upper() or "CNY"
        if normalized != "CNY":
            raise CommercialValidationError(
                "service.plan_currency_unsupported",
                "package pricing currency must be CNY",
            )
        return normalized

    def _normalize_runtime_policy_overrides(
        self,
        raw: object,
    ) -> dict[str, object]:
        raw = raw if isinstance(raw, dict) else {}
        overrides: dict[str, object] = {}
        if "allow_fallback" in raw:
            overrides["allow_fallback"] = self._coerce_bool(raw.get("allow_fallback"))
        retry_max = self._coerce_int(raw.get("retry_max"))
        if retry_max > 0 or raw.get("retry_max") == 0:
            overrides["retry_max"] = max(0, retry_max)
            overrides["max_retries"] = max(0, retry_max)
        task_backend_raw = raw.get("task_backend")
        if isinstance(task_backend_raw, dict):
            task_backend: dict[str, object] = {}
            if "enabled" in task_backend_raw:
                task_backend["enabled"] = self._coerce_bool(task_backend_raw.get("enabled"))
            if "mode" in task_backend_raw:
                task_backend["mode"] = str(task_backend_raw.get("mode") or "")
            if "callback_mode" in task_backend_raw:
                task_backend["callback_mode"] = str(task_backend_raw.get("callback_mode") or "")
            if "polling_interval_sec" in task_backend_raw:
                task_backend["polling_interval_sec"] = max(
                    0,
                    self._coerce_int(task_backend_raw.get("polling_interval_sec")),
                )
            if task_backend:
                overrides["task_backend"] = task_backend
        return overrides

    def _normalize_budget_policy(self, raw: object) -> dict[str, object]:
        raw = raw if isinstance(raw, dict) else {}
        return {
            "grace_requests": max(0, self._coerce_int(raw.get("grace_requests"))),
            "downgrade_policy": self._normalize_runtime_policy_overrides(
                raw.get("downgrade_policy")
            ),
        }

    def _normalize_reconciliation_tolerance(self, raw: object) -> dict[str, float]:
        raw = raw if isinstance(raw, dict) else {}
        tolerance_candidate = raw.get("tolerance")
        tolerance_raw = tolerance_candidate if isinstance(tolerance_candidate, dict) else raw
        return {
            "runs": max(0.0, self._coerce_float(tolerance_raw.get("runs"))),
            "provider_calls": max(0.0, self._coerce_float(tolerance_raw.get("provider_calls"))),
            "tokens_total": max(0.0, self._coerce_float(tolerance_raw.get("tokens_total"))),
            "cost": max(0.0, self._coerce_float(tolerance_raw.get("cost"))),
        }

    def _normalize_commercial_policy(self, raw: object) -> dict[str, object]:
        raw = raw if isinstance(raw, dict) else {}
        subscription_raw = raw.get("subscription")
        subscription_raw = subscription_raw if isinstance(subscription_raw, dict) else {}
        budgets_raw = raw.get("budgets")
        budgets_raw = budgets_raw if isinstance(budgets_raw, dict) else {}
        reconciliation_raw = raw.get("reconciliation")
        reconciliation_raw = reconciliation_raw if isinstance(reconciliation_raw, dict) else {}
        return {
            "subscription": {
                "grace_period_days": max(
                    0,
                    self._coerce_int(subscription_raw.get("grace_period_days")),
                ),
                "downgrade_policy": self._normalize_runtime_policy_overrides(
                    subscription_raw.get("downgrade_policy")
                ),
            },
            "budgets": {
                "ai_credits": self._normalize_budget_policy(budgets_raw.get("ai_credits")),
                "runs": self._normalize_budget_policy(budgets_raw.get("runs")),
                "tokens": self._normalize_budget_policy(budgets_raw.get("tokens")),
                "cost": self._normalize_budget_policy(budgets_raw.get("cost")),
            },
            "reconciliation": {
                "tolerance": self._normalize_reconciliation_tolerance(reconciliation_raw),
            },
        }

    def _normalize_list(self, raw: object, *, default: list[str]) -> list[str]:
        if not isinstance(raw, list):
            return list(default)
        values = [str(item).strip() for item in raw if str(item).strip()]
        return values or list(default)

    def _resolve_period(
        self,
        subscription: AccountSubscription | None,
        now: datetime,
    ) -> tuple[datetime, datetime]:
        if subscription is None:
            return now - timedelta(days=30), now
        start_at = self._normalize_datetime(
            subscription.current_period_start_at or subscription.started_at or now
        )
        end_at = self._normalize_datetime(
            subscription.current_period_end_at or (start_at + timedelta(days=30))
        )
        return start_at, end_at

    def _ensure_current_subscription_period_in_session(
        self,
        *,
        repository: CommercialSubscriptionLifecycleRepository,
        subscription: AccountSubscription,
        now: datetime,
    ) -> tuple[AccountSubscription, AccountEntitlementSnapshot | None, bool]:
        start_at, end_at = self._resolve_period(subscription, now)
        if end_at > now:
            snapshot = repository.get_active_entitlement_snapshot(
                subscription.account_id,
                subscription_id=subscription.subscription_id,
            )
            return subscription, snapshot, False

        if subscription.status == SUBSCRIPTION_STATUS_TRIALING or cast(
            Any, self
        )._is_payment_backed_subscription(subscription):
            cast(Any, self)._reconcile_account_subscription_state_in_session(
                repository=repository,
                account_id=subscription.account_id,
                now=now,
            )
            fallback_subscription = repository.get_runtime_subscription(subscription.account_id)
            if fallback_subscription is None:
                return subscription, None, True
            fallback_snapshot = repository.get_active_entitlement_snapshot(
                fallback_subscription.account_id,
                subscription_id=fallback_subscription.subscription_id,
            )
            return fallback_subscription, fallback_snapshot, True

        plan_version = self._resolve_current_subscription_plan_version(repository, subscription)
        if plan_version is None:
            return subscription, None, False

        next_start = end_at if end_at > start_at else now
        next_end = next_start + timedelta(days=30)
        while next_end <= now:
            next_start = next_end
            next_end = next_start + timedelta(days=30)

        metadata_json = dict(subscription.metadata_json or {})
        metadata_json["last_period_renewed_at"] = self._serialize_datetime(now)
        metadata_json["previous_period_start_at"] = self._serialize_datetime(start_at)
        metadata_json["previous_period_end_at"] = self._serialize_datetime(end_at)
        metadata_json["current_period_topup_totals"] = {
            "ai_credits": 0.0,
            "runs": 0.0,
            "tokens": 0.0,
            "cost_cny": 0.0,
        }

        renewed, snapshot = self._bind_subscription_in_session(
            repository=repository,
            subscription_id=subscription.subscription_id,
            account_id=subscription.account_id,
            plan_id=subscription.plan_id,
            plan_version_id=subscription.plan_version_id,
            status=subscription.status,
            current_period_start_at=next_start,
            current_period_end_at=next_end,
            metadata_json=metadata_json,
        )
        snapshot.metadata_json = {
            **(snapshot.metadata_json or {}),
            "source": "subscription_period_renewal",
            "previous_period_start_at": self._serialize_datetime(start_at),
            "previous_period_end_at": self._serialize_datetime(end_at),
        }
        return renewed, snapshot, True

    def _aggregate_meter_events(
        self, events: Sequence[object], *, by_family: dict[str, dict[str, float]] | None = None,
    ) -> dict[str, float]:
        totals: dict[str, float] = defaultdict(float)
        for event in events:
            meter_key = str(getattr(event, "meter_key", "") or "")
            if meter_key == CNY_COST_METER:
                totals.setdefault(meter_key, 0.0)  # Keep the original JSON key position.
            elif meter_key:
                quantity = float(getattr(event, "quantity", 0.0) or 0.0)
                totals[meter_key] += quantity
                # Legacy reconciliation and Portal still compare the window total only.
                if by_family is not None and meter_key != "cost":
                    family = str(getattr(event, "ability_family", "") or "unclassified")
                    family_totals = by_family.setdefault(family, {})
                    family_totals[meter_key] = family_totals.get(meter_key, 0.0) + quantity
        if by_family is not None:
            for family, values in by_family.items():
                by_family[family] = {key: round(value, 6) for key, value in values.items()}
        rounded = {key: round(value, 6) for key, value in sorted(totals.items())}
        return rounded | self._aggregate_accounting_costs(events, by_family=by_family)

    def _aggregate_accounting_costs(
        self,
        events: Sequence[object],
        *,
        by_family: dict[str, dict[str, float]] | None = None,
    ) -> dict[str, float]:
        cost_provider_calls: set[int] = set()
        metered_calls: set[int] = set()
        snapshots: dict[int, tuple[int, int, str]] = {}
        cost_events_without_provider_call = 0
        unlinked_metered_calls = 0
        unlinked_cny_count = 0
        cny_ticks_by_family: dict[str, int] = defaultdict(int)
        owners = ledger_call_owners(events)
        for event in events:
            meter_key = getattr(event, "meter_key", "")
            if meter_key not in ("provider_calls", "cost", CNY_COST_METER):
                continue
            provider_call_id = int(getattr(event, "provider_call_id", 0) or 0)
            if meter_key == "provider_calls":
                if provider_call_id > 0:
                    metered_calls.add(provider_call_id)
                else:
                    unlinked_metered_calls += 1
                continue
            if meter_key == "cost":
                if provider_call_id > 0:
                    cost_provider_calls.add(provider_call_id)
                else:
                    cost_events_without_provider_call += 1
                continue
            if contradicts_ledger_call(event, owners.get(provider_call_id)):
                continue
            quantity = float(getattr(event, "quantity", 0.0) or 0.0)
            ticks = cny_meter_ticks(quantity, getattr(event, "currency", None))
            if ticks is None:
                continue
            family = str(getattr(event, "ability_family", "") or "unclassified")
            if provider_call_id > 0:
                persisted_id = int(getattr(event, "id", 0) or 0)
                prior = snapshots.get(provider_call_id)
                if prior is None or persisted_id < prior[0]:
                    snapshots[provider_call_id] = (persisted_id, ticks, family)
            else:
                unlinked_cny_count += 1
                cny_ticks_by_family[family] += ticks
        # Attribute the winner only after choosing it across the entire window.
        for _, ticks, family in snapshots.values():
            cny_ticks_by_family[family] += ticks
        if by_family is not None:
            for family, ticks in cny_ticks_by_family.items():
                by_family.setdefault(family, {})[CNY_COST_METER] = ticks / CNY_TICKS_PER_YUAN
        return {
            "cost_cny_snapshot_missing_count": float(
                len(cost_provider_calls - snapshots.keys()) + cost_events_without_provider_call
            ),
            "cost_cny": sum(cny_ticks_by_family.values()) / CNY_TICKS_PER_YUAN,
            "cost_cny_known_count": len(snapshots) + unlinked_cny_count,
            "cost_cny_unknown_count": len((metered_calls | cost_provider_calls) - snapshots.keys())
            + cost_events_without_provider_call + unlinked_metered_calls,
        }

    def _build_pro_cloud_runtime_state(
        self,
        events: Sequence[object],
        *,
        batch_limits: dict[str, object],
    ) -> dict[str, object]:
        max_runs = max(
            0,
            self._coerce_int(batch_limits.get("nightly_inspection_runs_per_period")),
        )
        used_runs = 0
        for event in events:
            if str(getattr(event, "meter_key", "") or "") != "runs":
                continue
            if str(getattr(event, "ability_family", "") or "") != "automation":
                continue
            if str(getattr(event, "execution_kind", "") or "") != "nightly_site_inspection":
                continue
            used_runs += int(float(getattr(event, "quantity", 0.0) or 0.0))

        return {
            "contract_version": "pro-cloud-runtime-entitlement-v1",
            "feature_id": "nightly_site_inspection",
            "execution_pattern": "whole_run_offload",
            "meter_key": "ai_credits",
            "limit_enforced": False,
            "max_nightly_inspection_runs_per_period": max_runs,
            "used_nightly_inspection_runs": used_runs,
            "remaining_nightly_inspection_runs": 0,
            "max_batch_items": max(0, self._coerce_int(batch_limits.get("max_batch_items"))),
            "result_retention_days": max(
                0,
                self._coerce_int(batch_limits.get("nightly_inspection_retention_days")),
            ),
            "payload_modes": self._normalize_list(
                batch_limits.get("nightly_inspection_payload_modes"),
                default=["metadata_only", "excerpt"],
            ),
            "quota_exhausted": False,
        }

    def _build_billing_snapshot_id(
        self,
        site_id: str,
        subscription_id: str,
        period_start_at: datetime,
        period_end_at: datetime,
    ) -> str:
        return (
            f"bill_{site_id}_{subscription_id}_"
            f"{int(period_start_at.timestamp())}_{int(period_end_at.timestamp())}"
        )

    def _serialize_subscription(self, subscription: AccountSubscription) -> dict[str, object]:
        metadata = subscription.metadata_json or {}
        package_summary = self._build_subscription_package_summary(subscription)
        package_alias = str(package_summary.get("package_alias") or "").strip()
        return {
            "subscription_id": subscription.subscription_id,
            "account_id": subscription.account_id,
            "plan_id": subscription.plan_id,
            "plan_version_id": subscription.plan_version_id,
            "status": subscription.status,
            "tier_id": str(metadata.get("tier_id") or "").strip(),
            "plan_kind": str(metadata.get("plan_kind") or "").strip(),
            "package_kind": str(package_summary.get("package_kind") or ""),
            "package_alias": package_alias,
            "display_package_label": str(package_summary.get("display_package_label") or ""),
            "coverage_state": str(package_summary.get("coverage_state") or ""),
            "current_period_start_at": self._serialize_datetime(
                subscription.current_period_start_at
            ),
            "current_period_end_at": self._serialize_datetime(subscription.current_period_end_at),
            "started_at": self._serialize_datetime(subscription.started_at),
            "canceled_at": self._serialize_datetime(subscription.canceled_at),
            "suspended_at": self._serialize_datetime(subscription.suspended_at),
            "scheduled_plan_id": subscription.scheduled_plan_id or "",
            "scheduled_plan_version_id": subscription.scheduled_plan_version_id or "",
            "scheduled_change_at": self._serialize_datetime(subscription.scheduled_change_at),
            "metadata": metadata,
            "created_at": self._serialize_datetime(subscription.created_at),
            "updated_at": self._serialize_datetime(subscription.updated_at),
        }

    def _serialize_plan(self, plan: object) -> dict[str, object]:
        return {
            "plan_id": str(getattr(plan, "plan_id", "") or ""),
            "name": str(getattr(plan, "name", "") or ""),
            "status": str(getattr(plan, "status", "") or ""),
            "description": str(getattr(plan, "description", "") or ""),
            "metadata": getattr(plan, "metadata_json", None) or {},
            "created_at": self._serialize_datetime(getattr(plan, "created_at", None)),
            "updated_at": self._serialize_datetime(getattr(plan, "updated_at", None)),
        }

    def _serialize_plan_version(self, plan_version: object) -> dict[str, object]:
        return {
            "plan_version_id": str(getattr(plan_version, "plan_version_id", "") or ""),
            "plan_id": str(getattr(plan_version, "plan_id", "") or ""),
            "version_label": str(getattr(plan_version, "version_label", "") or ""),
            "status": str(getattr(plan_version, "status", "") or ""),
            "currency": str(getattr(plan_version, "currency", "CNY") or "CNY"),
            "entitlements": self._normalize_entitlements(
                getattr(plan_version, "entitlements_json", None)
            ),
            "budgets": self._normalize_budgets(getattr(plan_version, "budgets_json", None)),
            "concurrency": self._normalize_concurrency(
                getattr(plan_version, "concurrency_json", None)
            ),
            "policy": self._normalize_commercial_policy(getattr(plan_version, "policy_json", None)),
            "metadata": getattr(plan_version, "metadata_json", None) or {},
            "created_at": self._serialize_datetime(getattr(plan_version, "created_at", None)),
            "updated_at": self._serialize_datetime(getattr(plan_version, "updated_at", None)),
        }

    def _serialize_entitlement_snapshot(
        self,
        snapshot: AccountEntitlementSnapshot,
    ) -> dict[str, object]:
        return {
            "account_id": snapshot.account_id,
            "subscription_id": snapshot.subscription_id,
            "plan_version_id": snapshot.plan_version_id,
            "status": snapshot.status,
            "entitlements": self._normalize_entitlements(snapshot.entitlements_json),
            "budgets": self._normalize_budgets(snapshot.budgets_json),
            "concurrency": self._normalize_concurrency(snapshot.concurrency_json),
            "policy": self._normalize_commercial_policy(snapshot.policy_json),
            "site_limit": self._coerce_int(getattr(snapshot, "site_limit", 0)),
            "metadata": snapshot.metadata_json or {},
            "generated_at": self._serialize_datetime(snapshot.generated_at),
        }

    def _serialize_billing_snapshot(self, snapshot: object) -> dict[str, object]:
        return {
            "snapshot_id": str(getattr(snapshot, "snapshot_id", "") or ""),
            "account_id": str(getattr(snapshot, "account_id", "") or ""),
            "site_id": str(getattr(snapshot, "site_id", "") or ""),
            "subscription_id": str(getattr(snapshot, "subscription_id", "") or ""),
            "plan_version_id": str(getattr(snapshot, "plan_version_id", "") or ""),
            "currency": getattr(snapshot, "currency", None),
            "period_start_at": self._serialize_datetime(getattr(snapshot, "period_start_at", None)),
            "period_end_at": self._serialize_datetime(getattr(snapshot, "period_end_at", None)),
            "totals": getattr(snapshot, "totals_json", None) or {},
            "breakdown": getattr(snapshot, "breakdown_json", None) or {},
            "generated_at": self._serialize_datetime(getattr(snapshot, "generated_at", None)),
        }

    def _serialize_meter_event(self, event: object) -> dict[str, object]:
        meter_key = str(getattr(event, "meter_key", "") or "")
        raw_quantity = float(getattr(event, "quantity", 0.0) or 0.0)
        currency = getattr(event, "currency", None)
        quantity: float | None = round(raw_quantity, 6)
        validity = {}
        if meter_key == CNY_COST_METER:
            quantity = raw_quantity if isfinite(raw_quantity) else None
            if cny_meter_ticks(raw_quantity, currency) is None:
                validity["cny_amount_valid"] = False
        return {
            "event_id": int(getattr(event, "id", 0) or 0),
            "site_id": str(getattr(event, "site_id", "") or ""),
            "subscription_id": str(getattr(event, "subscription_id", "") or ""),
            "run_id": str(getattr(event, "run_id", "") or ""),
            "provider_call_id": int(getattr(event, "provider_call_id", 0) or 0),
            "event_kind": str(getattr(event, "event_kind", "") or ""),
            "meter_key": meter_key,
            "quantity": quantity,
            **validity,
            "ability_family": str(getattr(event, "ability_family", "") or ""),
            "channel": str(getattr(event, "channel", "") or ""),
            "execution_kind": str(getattr(event, "execution_kind", "") or ""),
            "execution_tier": str(getattr(event, "execution_tier", "") or ""),
            "data_classification": str(getattr(event, "data_classification", "") or ""),
            "currency": str(getattr(event, "currency", "") or ""),
            "dedupe_key": str(getattr(event, "dedupe_key", "") or ""),
            "payload": getattr(event, "payload_json", None) or {},
            "created_at": self._serialize_datetime(getattr(event, "created_at", None)),
        }

    def _serialize_expiry_state(
        self,
        subscription: AccountSubscription | None,
    ) -> dict[str, object] | None:
        if subscription is None:
            return None
        now = self.now_factory()
        period_end_at = subscription.current_period_end_at
        days_until_end: int | None = None
        if period_end_at is not None:
            normalized_end = self._normalize_datetime(period_end_at)
            days_until_end = int((normalized_end - now).total_seconds() // 86400)
        return {
            "current_period_end_at": self._serialize_datetime(period_end_at),
            "days_until_end": days_until_end,
            "is_expired": bool(days_until_end is not None and days_until_end < 0),
        }

    def _latest_subscription_map(
        self,
        subscriptions: list[AccountSubscription],
    ) -> dict[str, AccountSubscription]:
        items: dict[str, AccountSubscription] = {}
        for subscription in subscriptions:
            current = items.get(subscription.account_id)
            if current is None:
                items[subscription.account_id] = subscription
                continue
            current_created_at = self._normalize_datetime(current.created_at)
            next_created_at = self._normalize_datetime(subscription.created_at)
            if next_created_at >= current_created_at:
                items[subscription.account_id] = subscription
        return items

    def _find_nearest_subscription_expiry(
        self,
        subscriptions: list[AccountSubscription],
    ) -> datetime | None:
        candidates = [
            self._normalize_datetime(subscription.current_period_end_at)
            for subscription in subscriptions
            if subscription.current_period_end_at is not None
        ]
        return min(candidates) if candidates else None

    def _resolve_runtime_batch_limits(
        self,
        *,
        snapshot: object | None,
        plan_version: object | None,
    ) -> dict[str, object]:
        metadata: dict[str, object] = {}
        snapshot_metadata = getattr(snapshot, "metadata_json", None)
        if isinstance(snapshot_metadata, dict):
            metadata.update(snapshot_metadata)
        plan_metadata = getattr(plan_version, "metadata_json", None)
        if isinstance(plan_metadata, dict):
            metadata.update(plan_metadata)

        return {
            "max_batch_items": max(0, self._coerce_int(metadata.get("max_batch_items"))),
            "nightly_inspection_runs_per_period": max(
                0,
                self._coerce_int(
                    metadata.get("nightly_inspection_runs_per_period")
                    or metadata.get("max_nightly_inspection_runs_per_period")
                ),
            ),
            "nightly_inspection_retention_days": max(
                1,
                self._coerce_int(metadata.get("nightly_inspection_retention_days") or 14),
            ),
            "nightly_inspection_payload_modes": self._normalize_list(
                metadata.get("nightly_inspection_payload_modes"),
                default=["metadata_only", "excerpt"],
            ),
        }

    def _resolve_account_vector_documents_limit(
        self,
        *,
        snapshot: object | None,
        plan_version: object | None,
    ) -> int:
        metadata: dict[str, object] = {}
        plan_metadata = getattr(plan_version, "metadata_json", None)
        if isinstance(plan_metadata, dict):
            metadata.update(plan_metadata)
        snapshot_metadata = getattr(snapshot, "metadata_json", None)
        if isinstance(snapshot_metadata, dict):
            metadata.update(snapshot_metadata)
        return max(0, self._coerce_int(metadata.get("max_vector_documents")))

    def _resolve_account_media_images_limit(
        self,
        *,
        snapshot: object | None,
        plan_version: object | None,
    ) -> int | None:
        metadata: dict[str, object] = {}
        plan_metadata = getattr(plan_version, "metadata_json", None)
        if isinstance(plan_metadata, dict):
            metadata.update(plan_metadata)
        snapshot_metadata = getattr(snapshot, "metadata_json", None)
        if isinstance(snapshot_metadata, dict):
            metadata.update(snapshot_metadata)
        if "max_media_images" in metadata:
            return max(0, self._coerce_int(metadata.get("max_media_images")))

        tier_id = str(metadata.get("tier_id") or "").strip().lower()
        if tier_id not in PLAN_TIER_REGISTRY:
            plan_id = str(getattr(plan_version, "plan_id", "") or "").strip()
            plan_version_id = str(
                getattr(plan_version, "plan_version_id", "") or ""
            ).strip()
            tier_id = next(
                (
                    candidate
                    for candidate, canonical_ids in CANONICAL_TIER_PLAN_IDS.items()
                    if plan_id == canonical_ids[0] or plan_version_id == canonical_ids[1]
                ),
                "",
            )
        if tier_id not in PLAN_TIER_REGISTRY:
            return None
        return max(
            0,
            self._coerce_int(PLAN_TIER_REGISTRY[tier_id].get("max_media_images")),
        )

    def _resolve_effective_subscription_budgets(
        self,
        *,
        plan_version: PlanVersion | None,
        subscription: AccountSubscription | None,
        snapshot: AccountEntitlementSnapshot | None = None,
    ) -> dict[str, object]:
        budget_source = snapshot if snapshot is not None else plan_version
        budgets = self._normalize_budgets(getattr(budget_source, "budgets_json", None))
        metadata = getattr(subscription, "metadata_json", None)
        topup_totals = (
            metadata.get("current_period_topup_totals") if isinstance(metadata, dict) else None
        )
        topup_totals = topup_totals if isinstance(topup_totals, dict) else {}
        snapshot_metadata = getattr(snapshot, "metadata_json", None)
        if (
            snapshot is not None
            and isinstance(snapshot_metadata, dict)
            and snapshot_metadata.get("source") == "subscription_topup"
        ):
            topup_totals = {}
        return {
            "max_ai_credits_per_period": round(
                self._coerce_float(budgets.get("max_ai_credits_per_period"))
                + self._coerce_float(topup_totals.get("ai_credits")),
                6,
            ),
            "max_runs_per_period": round(
                self._coerce_float(budgets.get("max_runs_per_period"))
                + self._coerce_float(topup_totals.get("runs")),
                6,
            ),
            "max_tokens_per_period": round(
                self._coerce_float(budgets.get("max_tokens_per_period"))
                + self._coerce_float(topup_totals.get("tokens")),
                6,
            ),
            "max_cost_cny_per_period": round(
                self._coerce_float(budgets.get("max_cost_cny_per_period"))
                + self._coerce_float(topup_totals.get("cost_cny")),
                6,
            ),
        }

    def _resolve_current_subscription_plan_version(
        self,
        repository: CommercialPlanRepository,
        subscription: AccountSubscription | None,
    ) -> PlanVersion | None:
        if subscription is None:
            return None
        plan_id = str(getattr(subscription, "plan_id", "") or "").strip()
        if plan_id:
            published_versions = repository.list_plan_versions(
                plan_id=plan_id,
                status=PLAN_VERSION_STATUS_PUBLISHED,
                limit=1,
            )
            if published_versions:
                return published_versions[0]
            versions = repository.list_plan_versions(plan_id=plan_id, limit=1)
            if versions:
                return versions[0]
        plan_version_id = str(getattr(subscription, "plan_version_id", "") or "").strip()
        return repository.get_plan_version(plan_version_id) if plan_version_id else None

    def _select_latest_plan_version(
        self, versions: list[dict[str, object]]
    ) -> dict[str, object] | None:
        if not versions:
            return None
        published = [
            version
            for version in versions
            if str(version.get("status") or "") == PLAN_VERSION_STATUS_PUBLISHED
        ]
        return published[0] if published else versions[0]

    def _infer_plan_tier_id(
        self,
        plan: object | dict[str, object],
        versions: list[dict[str, object]],
    ) -> str:
        if isinstance(plan, dict):
            plan_id = str(plan.get("plan_id") or "")
            name = str(plan.get("name") or "")
            metadata = plan.get("metadata") or {}
        else:
            plan_id = str(getattr(plan, "plan_id", "") or "")
            name = str(getattr(plan, "name", "") or "")
            metadata = getattr(plan, "metadata_json", None) or {}
        metadata_dict = metadata if isinstance(metadata, dict) else {}
        tier_id = str(metadata_dict.get("tier_id") or "").strip().lower()
        if tier_id in PLAN_TIER_REGISTRY:
            return tier_id
        for version in versions:
            version_metadata = version.get("metadata") or {}
            if isinstance(version_metadata, dict):
                candidate = str(version_metadata.get("tier_id") or "").strip().lower()
                if candidate in PLAN_TIER_REGISTRY:
                    return candidate
        fingerprint = f"{plan_id} {name}".lower()
        for candidate in PLAN_TIER_REGISTRY:
            if candidate in fingerprint:
                return candidate
        return DEFAULT_PLAN_TIER_ID

    def _build_plan_tier_summary(
        self,
        plan: object | dict[str, object],
        versions: list[dict[str, object]],
    ) -> dict[str, object]:
        tier_id = self._infer_plan_tier_id(plan, versions)
        baseline = PLAN_TIER_REGISTRY.get(tier_id, PLAN_TIER_REGISTRY[DEFAULT_PLAN_TIER_ID])
        return self._serialize_plan_tier_template(baseline, tier_id=tier_id)

    def _list_plan_tier_templates(self) -> list[dict[str, object]]:
        return [
            self._serialize_plan_tier_template(PLAN_TIER_REGISTRY[tier_id], tier_id=tier_id)
            for tier_id in PLAN_TIER_REGISTRY
        ]

    def _serialize_plan_tier_template(
        self,
        baseline: dict[str, object],
        *,
        tier_id: str,
    ) -> dict[str, object]:
        budgets_template = self._sanitize_payload_dict(baseline.get("budgets_template")) or {}
        concurrency_template = (
            self._sanitize_payload_dict(baseline.get("concurrency_template")) or {}
        )
        policy_baseline = self._sanitize_payload_dict(baseline.get("policy_baseline")) or {}
        feature_groups = (
            baseline.get("feature_groups")
            if isinstance(baseline.get("feature_groups"), list)
            else []
        )
        return {
            "tier_id": tier_id,
            "label": str(baseline.get("label") or tier_id.title()),
            "package_alias": str(baseline.get("package_alias") or ""),
            "usage_band": str(baseline.get("usage_band") or ""),
            "positioning": str(baseline.get("positioning") or ""),
            "monthly_included_points": self._coerce_int(baseline.get("monthly_included_points")),
            "site_limit": self._coerce_int(baseline.get("site_limit")),
            "max_vector_documents": self._coerce_int(baseline.get("max_vector_documents")),
            "max_media_images": self._coerce_int(baseline.get("max_media_images")),
            "budgets_template": budgets_template,
            "concurrency_template": concurrency_template,
            "max_batch_items": self._coerce_int(baseline.get("max_batch_items")),
            "nightly_inspection_runs_per_period": self._coerce_int(
                baseline.get("nightly_inspection_runs_per_period")
            ),
            "nightly_inspection_retention_days": max(
                1,
                self._coerce_int(baseline.get("nightly_inspection_retention_days") or 14),
            ),
            "nightly_inspection_payload_modes": self._normalize_list(
                baseline.get("nightly_inspection_payload_modes"),
                default=["metadata_only"],
            ),
            "automation_enabled": bool(baseline.get("automation_enabled")),
            "api_enabled": bool(baseline.get("api_enabled")),
            "openclaw_enabled": bool(baseline.get("openclaw_enabled")),
            "package_operator_note": str(baseline.get("package_operator_note") or ""),
            "policy_baseline": policy_baseline,
            "canonical_shell": {
                "entitlements": self._normalize_entitlements(
                    cast(dict[str, object], DEFAULT_RUNTIME_ENTITLEMENTS)
                ),
                "budgets": budgets_template,
                "concurrency": concurrency_template,
                "policy": self._normalize_commercial_policy({"subscription": policy_baseline}),
                "metadata": {
                    "tier_id": tier_id,
                    "package_alias": str(baseline.get("package_alias") or ""),
                    "monthly_included_points": self._coerce_int(
                        baseline.get("monthly_included_points")
                    ),
                    "site_limit": self._coerce_int(baseline.get("site_limit")),
                    "max_vector_documents": self._coerce_int(baseline.get("max_vector_documents")),
                    "max_media_images": self._coerce_int(baseline.get("max_media_images")),
                    "max_batch_items": self._coerce_int(baseline.get("max_batch_items")),
                    "nightly_inspection_runs_per_period": self._coerce_int(
                        baseline.get("nightly_inspection_runs_per_period")
                    ),
                    "nightly_inspection_retention_days": max(
                        1,
                        self._coerce_int(baseline.get("nightly_inspection_retention_days") or 14),
                    ),
                    "nightly_inspection_payload_modes": self._normalize_list(
                        baseline.get("nightly_inspection_payload_modes"),
                        default=["metadata_only"],
                    ),
                    "automation_enabled": bool(baseline.get("automation_enabled")),
                    "api_enabled": bool(baseline.get("api_enabled")),
                    "openclaw_enabled": bool(baseline.get("openclaw_enabled")),
                },
            },
            "feature_groups": feature_groups,
        }

    def _build_plan_package_fit_cues(
        self,
        *,
        tier_summary: dict[str, object],
        latest_version: dict[str, object] | None,
    ) -> list[dict[str, object]]:
        cues: list[dict[str, object]] = []
        if latest_version is None:
            return [
                {
                    "code": "package_fit.no_published_version",
                    "severity": "warning",
                    "title": "No published version yet",
                    "detail": "Freeze one published plan version before using this tier as an operator package template.",
                }
            ]

        tier_budgets = self._sanitize_payload_dict(tier_summary.get("budgets_template")) or {}
        latest_budgets = self._sanitize_payload_dict(latest_version.get("budgets")) or {}
        tier_concurrency = (
            self._sanitize_payload_dict(tier_summary.get("concurrency_template")) or {}
        )
        latest_concurrency = self._sanitize_payload_dict(latest_version.get("concurrency")) or {}

        template_cost_cny = self._coerce_float(
            tier_budgets.get("max_cost_cny_per_period")
        )
        max_cost = self._coerce_float(latest_budgets.get("max_cost_cny_per_period"))
        if max_cost <= 0:
            cues.append(
                {
                    "code": "package_fit.cost_ceiling_missing",
                    "severity": "warning",
                    "title": "Cost ceiling is not frozen",
                    "detail": "This plan version still lacks `max_cost_cny_per_period`, so operator package review remains too manual.",
                }
            )

        for key, label, template_value, current_value in (
            (
                "max_runs_per_period",
                "runs",
                self._coerce_float(tier_budgets.get("max_runs_per_period")),
                self._coerce_float(latest_budgets.get("max_runs_per_period")),
            ),
            (
                "max_tokens_per_period",
                "tokens",
                self._coerce_float(tier_budgets.get("max_tokens_per_period")),
                self._coerce_float(latest_budgets.get("max_tokens_per_period")),
            ),
            (
                "max_cost_cny_per_period",
                "cost",
                template_cost_cny,
                max_cost,
            ),
        ):
            if template_value <= 0 or current_value <= 0:
                continue
            if current_value < template_value * 0.5:
                cues.append(
                    {
                        "code": f"package_fit.{key}.too_conservative",
                        "severity": "warning",
                        "title": f"{label.title()} budget is tighter than the tier baseline",
                        "detail": f"The latest version freezes {label} well below the {tier_summary.get('label')} template. Confirm that the plan should remain this conservative.",
                    }
                )
            elif current_value > template_value * 2.0:
                cues.append(
                    {
                        "code": f"package_fit.{key}.too_wide",
                        "severity": "warning",
                        "title": f"{label.title()} budget is wider than the tier baseline",
                        "detail": f"The latest version stretches {label} materially beyond the {tier_summary.get('label')} template. Consider whether this belongs in a higher tier.",
                    }
                )

        template_parallel = self._coerce_int(tier_concurrency.get("max_active_runs"))
        current_parallel = self._coerce_int(latest_concurrency.get("max_active_runs"))
        if template_parallel > 0 and current_parallel > template_parallel * 2:
            cues.append(
                {
                    "code": "package_fit.concurrency_too_wide",
                    "severity": "warning",
                    "title": "Concurrency is wider than the tier baseline",
                    "detail": f"The latest version allows materially more active runs than the {tier_summary.get('label')} template.",
                }
            )

        shadow_summary = cast(Any, self).get_commercial_shadow_pricing_summary(
            window_days=30,
            limit=3,
        )
        if max_cost > 0 and isfinite(max_cost):
            totals = self._sanitize_payload_dict(shadow_summary.get("totals")) or {}
            coverage = self._sanitize_payload_dict(totals.get("provider_cost_cny")) or {}
            cny_family = (
                self._sanitize_payload_dict(shadow_summary.get("highest_cost_cny_family")) or {}
            )
            family_cost = self._sanitize_payload_dict(cny_family.get("provider_cost_cny")) or {}
            amount = family_cost.get("amount")
            name = str(cny_family.get("ability_family") or "unknown")
            limit_cny = Decimal(str(max_cost))
            observed_cny = Decimal(str(amount)) if isinstance(amount, int | float) else None
            if observed_cny is not None and observed_cny > limit_cny:
                cues.append({
                    "code": "package_fit.shadow_cost_over_budget",
                    "cost_currency": "CNY",
                    "severity": "warning",
                    "title": "Recent recorded CNY cost exceeds this template",
                    "detail": (
                        f"The known 30-day provider cost for `{name}` exceeds this package's CNY ceiling."
                    ),
                })
            elif coverage.get("status") in {"partial", "unknown"}:
                cues.append({
                    "code": "package_fit.shadow_cost_evidence_incomplete",
                    "cost_currency": "CNY",
                    "severity": "info",
                    "title": "Recent CNY cost evidence is incomplete",
                    "detail": "Some calls have no recorded CNY amount; headroom is unknown.",
                })
            elif (
                coverage.get("status") == "complete"
                and observed_cny is not None
                and observed_cny < limit_cny * Decimal("0.15")
            ):
                cues.append({
                    "code": "package_fit.shadow_cost_headroom_high",
                    "cost_currency": "CNY",
                    "severity": "info",
                    "title": "Recent high-cost family still sits far below the ceiling",
                    "detail": (
                        f"The top 30-day family `{name}` remains well under this template's CNY ceiling."
                    ),
                })

        # Activity ranking uses runs and tokens, never historical dollar amounts.
        top_family = (
            shadow_summary.get("top_families", [])[0]
            if isinstance(shadow_summary.get("top_families"), list)
            and shadow_summary.get("top_families")
            else None
        )
        if isinstance(top_family, dict):
            observed_tokens = self._coerce_float(top_family.get("tokens_total"))
            observed_runs = self._coerce_int(top_family.get("runs"))
            top_family_name = str(top_family.get("ability_family") or "unknown")
            max_tokens = self._coerce_float(latest_budgets.get("max_tokens_per_period"))
            if max_tokens > 0 and observed_tokens > max_tokens:
                cues.append(
                    {
                        "code": "package_fit.shadow_tokens_over_budget",
                        "severity": "warning",
                        "title": "Recent token load exceeds the template",
                        "detail": f"The top 30-day family `{top_family_name}` already exceeds the frozen token ceiling for this package.",
                    }
                )
            max_runs = self._coerce_float(latest_budgets.get("max_runs_per_period"))
            if max_runs > 0 and float(observed_runs) > max_runs:
                cues.append(
                    {
                        "code": "package_fit.shadow_runs_over_budget",
                        "severity": "warning",
                        "title": "Recent run volume exceeds the template",
                        "detail": f"The top 30-day family `{top_family_name}` already runs above the frozen run ceiling for this package.",
                    }
                )

        if not cues:
            cues.append(
                {
                    "code": "package_fit.within_band",
                    "severity": "ok",
                    "title": "Template still reads as internally consistent",
                    "detail": "Tier baseline, latest version budgets, and recent shadow pricing do not currently show an obvious mismatch.",
                }
            )
        return cues

    def _resolve_subscription_policy_action(
        self,
        *,
        subscription: AccountSubscription,
        policy: dict[str, object],
        period_end_at: datetime,
        now: datetime,
        reason: str,
    ) -> dict[str, object] | None:
        subscription_policy = policy.get("subscription")
        subscription_policy = subscription_policy if isinstance(subscription_policy, dict) else {}
        grace_period_days = max(
            0,
            self._coerce_int(subscription_policy.get("grace_period_days")),
        )
        if grace_period_days <= 0:
            return None
        grace_until_at = period_end_at + timedelta(days=grace_period_days)
        if now > grace_until_at:
            return None
        return {
            "kind": "subscription_grace",
            "decision_code": "commercial.subscription_grace",
            "reason": reason,
            "subscription_status": subscription.status,
            "grace_period_days": grace_period_days,
            "grace_until_at": self._serialize_datetime(grace_until_at),
            "runtime_policy_overrides": self._normalize_runtime_policy_overrides(
                subscription_policy.get("downgrade_policy")
            ),
        }

    def _load_operator_managed_points_pack_overlays(
        self,
        repository: CommercialRepository,
    ) -> dict[str, dict[str, object]]:
        return {}

    def _resolve_operator_managed_points_pack(
        self,
        pack_id: str | None,
        *,
        repository: CommercialRepository | None = None,
    ) -> dict[str, object] | None:
        normalized_pack_id = str(pack_id or "").strip()
        if not normalized_pack_id:
            return None
        pack = next(
            (
                item
                for item in self.list_operator_managed_points_packs(repository=repository)
                if str(item.get("pack_id") or "") == normalized_pack_id
            ),
            None,
        )
        if pack is None:
            return None
        return dict(pack)

    def _build_subscription_coverage_summary(
        self,
        subscription: AccountSubscription | None,
        *,
        site_count: int | None = None,
        site_limit: int | None = None,
    ) -> dict[str, object]:
        package_summary = self._build_subscription_package_summary(
            subscription,
            site_count=site_count,
        )
        if subscription is None:
            return {
                "covered_by_subscription_id": "",
                "subscription_status": "missing",
                "plan_id": "",
                "plan_version_id": "",
                "current_period_end_at": None,
                "site_count": int(site_count or 0),
                "site_limit": int(site_limit or 0),
                **package_summary,
            }
        return {
            "covered_by_subscription_id": subscription.subscription_id,
            "subscription_status": subscription.status,
            "plan_id": subscription.plan_id,
            "plan_version_id": subscription.plan_version_id,
            "current_period_end_at": self._serialize_datetime(subscription.current_period_end_at),
            "site_count": int(site_count or 0),
            "site_limit": int(site_limit or 0),
            **package_summary,
        }

    def _select_primary_subscription(
        self,
        subscriptions: list[AccountSubscription],
    ) -> AccountSubscription | None:
        if not subscriptions:
            return None
        covered = [item for item in subscriptions if _subscription_counts_as_covered(item)]
        candidates = covered if covered else subscriptions
        return candidates[0]

    def _resolve_subscription_package_kind(
        self,
        subscription: AccountSubscription | None,
        *,
        site_count: int | None = None,
    ) -> str:
        if subscription is None:
            return "uncovered" if int(site_count or 0) > 0 else "unknown"
        plan_id = str(getattr(subscription, "plan_id", "") or "").strip()
        metadata = getattr(subscription, "metadata_json", None) or {}
        plan_kind = str(metadata.get("plan_kind") or "").strip()
        if plan_id == DEFAULT_FREE_PLAN_ID or plan_kind == DEFAULT_FREE_PLAN_KIND:
            return "formal_free"
        if plan_id:
            return "tier_package"
        return "unknown"

    def _resolve_subscription_display_package_label(
        self,
        subscription: AccountSubscription | None,
        *,
        site_count: int | None = None,
    ) -> str:
        package_kind = self._resolve_subscription_package_kind(subscription, site_count=site_count)
        if package_kind == "uncovered":
            return "Uncovered"
        if package_kind == "unknown":
            return "Unknown"
        if subscription is None:
            return "Unknown"
        metadata = getattr(subscription, "metadata_json", None) or {}
        package_alias = str(metadata.get("package_alias") or "").strip()
        if package_alias:
            return package_alias
        plan_id = str(getattr(subscription, "plan_id", "") or "").strip()
        if package_kind == "formal_free":
            return "Free"
        tier_package_alias = str(
            self._build_plan_tier_summary(
                {"plan_id": plan_id, "metadata": metadata},
                [],
            ).get("package_alias")
            or ""
        ).strip()
        if tier_package_alias:
            return tier_package_alias
        return plan_id or "Unknown"

    def _build_subscription_package_summary(
        self,
        subscription: AccountSubscription | None,
        *,
        site_count: int | None = None,
    ) -> dict[str, object]:
        package_kind = self._resolve_subscription_package_kind(subscription, site_count=site_count)
        coverage_state = "covered" if _subscription_counts_as_covered(subscription) else "uncovered"
        package_alias = ""
        plan_id = ""
        plan_version_id = ""
        if subscription is not None:
            package_alias = str(
                (getattr(subscription, "metadata_json", None) or {}).get("package_alias") or ""
            ).strip()
            plan_id = str(getattr(subscription, "plan_id", "") or "").strip()
            plan_version_id = str(getattr(subscription, "plan_version_id", "") or "").strip()
        return {
            "display_package_label": self._resolve_subscription_display_package_label(
                subscription,
                site_count=site_count,
            ),
            "package_kind": package_kind,
            "coverage_state": coverage_state,
            "package_alias": package_alias,
            "plan_id": plan_id,
            "plan_version_id": plan_version_id,
        }

    def _ensure_subscription_topup_ledger_entries_in_session(
        self,
        *,
        repository: Any,
        subscription: AccountSubscription,
        period_start_at: datetime,
        period_end_at: datetime,
    ) -> int:
        """Materialize visibility ledger grants for operator-managed top-ups.

        Top-ups raise package_limit via entitlement budgets and historically did
        not write credit_ledger_entries. Acquisition / Sources filters need a
        grant row; package_credit_net_delta excludes subscription_topup so this
        does not double-count remaining.
        """
        metadata = dict(subscription.metadata_json or {})
        raw_topups = metadata.get("operator_managed_topups")
        if not isinstance(raw_topups, list):
            return 0
        expected_start = self._serialize_datetime(period_start_at)
        expected_end = self._serialize_datetime(period_end_at)
        materialized = 0
        for item in raw_topups:
            if not isinstance(item, dict):
                continue
            if str(item.get("target_period_start_at") or "") != expected_start:
                continue
            if str(item.get("target_period_end_at") or "") != expected_end:
                continue
            topup_id = str(item.get("topup_id") or "").strip()
            if not topup_id:
                continue
            increments = item.get("increments")
            increments = increments if isinstance(increments, dict) else {}
            ai_credits = round(self._coerce_float(increments.get("ai_credits")), 6)
            if ai_credits <= 0:
                continue
            idempotency_key = f"subscription_topup:{topup_id}"
            existing = repository.get_credit_ledger_entry_by_idempotency_key(idempotency_key)
            applied_at_raw = item.get("applied_at")
            created_at = (
                cast(Any, self)._parse_datetime(applied_at_raw)
                if applied_at_raw is not None
                else None
            ) or self.now_factory()
            repository.record_credit_ledger_entry(
                account_id=subscription.account_id,
                site_id=None,
                subscription_id=subscription.subscription_id,
                plan_version_id=subscription.plan_version_id,
                run_id=None,
                provider_call_id=None,
                event_type=CREDIT_LEDGER_EVENT_GRANT,
                source_type=SUBSCRIPTION_TOPUP_SOURCE_TYPE,
                source_id=topup_id,
                ai_credit_delta=ai_credits,
                quantity=ai_credits,
                unit="ai_credits",
                rate=1.0,
                rate_unit=None,
                rate_version=AI_CREDIT_RATE_VERSION,
                idempotency_key=idempotency_key,
                metadata_json={
                    "topup_id": topup_id,
                    "pack_id": str(item.get("pack_id") or ""),
                    "pack_label": str(item.get("pack_label") or ""),
                    "points_label": str(item.get("points_label") or ""),
                    "reason": str(item.get("reason") or ""),
                    "note": str(item.get("note") or ""),
                    "period_start_at": expected_start,
                    "period_end_at": expected_end,
                    "affects_package_quota": False,
                    "package_limit_already_increased": True,
                },
                created_at=created_at,
            )
            if existing is None:
                materialized += 1
        return materialized


    def _sum_operator_managed_topup_totals_for_period(
        self,
        topup_items: Sequence[object],
        *,
        expected_period_start: str | None,
        expected_period_end: str | None,
    ) -> dict[str, float]:
        """Sum same-period operator top-up increments (does not touch ledger)."""

        expected_start = str(expected_period_start or "")
        expected_end = str(expected_period_end or "")
        totals = {
            "ai_credits": 0.0,
            "runs": 0.0,
            "tokens": 0.0,
            "cost_cny": 0.0,
        }
        for item in topup_items:
            if not isinstance(item, dict):
                continue
            if str(item.get("target_period_start_at") or "") != expected_start:
                continue
            if str(item.get("target_period_end_at") or "") != expected_end:
                continue
            increments = item.get("increments")
            increments = increments if isinstance(increments, dict) else {}
            for key in totals:
                totals[key] += self._coerce_float(increments.get(key))
        return {key: round(value, 6) for key, value in totals.items()}

    def _carry_forward_operator_managed_topup_metadata(
        self,
        *,
        source_subscription: AccountSubscription | None,
        period_start_at: datetime,
        period_end_at: datetime,
    ) -> dict[str, object]:
        """Keep same-subscription, same-period operator top-ups across activate.

        Upgrade/renewal reuses the subscription row but replaces metadata from the
        order payload, which drops ``operator_managed_topups``. Carry the history
        forward and recompute ``current_period_topup_totals`` for the activated
        period so ``_resolve_effective_subscription_budgets`` still adds them
        (and ledger ``subscription_topup`` grants stay visibility-only).
        """

        if source_subscription is None:
            return {}
        source_metadata = dict(source_subscription.metadata_json or {})
        raw_topups = source_metadata.get("operator_managed_topups")
        if not isinstance(raw_topups, list) or not raw_topups:
            return {}
        topup_items = [dict(item) for item in raw_topups if isinstance(item, dict)]
        if not topup_items:
            return {}
        expected_start = self._serialize_datetime(period_start_at)
        expected_end = self._serialize_datetime(period_end_at)
        return {
            "operator_managed_topups": topup_items[-20:],
            "current_period_topup_totals": self._sum_operator_managed_topup_totals_for_period(
                topup_items,
                expected_period_start=expected_start,
                expected_period_end=expected_end,
            ),
        }

    def _build_subscription_topup_summary(
        self,
        subscription: AccountSubscription | None,
        *,
        repository: CommercialRepository | None = None,
    ) -> dict[str, object] | None:
        if subscription is None:
            return None
        metadata = subscription.metadata_json or {}
        raw_topups = metadata.get("operator_managed_topups")
        topups = (
            [item for item in raw_topups if isinstance(item, dict)]
            if isinstance(raw_topups, list)
            else []
        )
        latest = topups[-1] if topups else None
        current_period_start = self._serialize_datetime(subscription.current_period_start_at)
        current_period_end = self._serialize_datetime(subscription.current_period_end_at)
        current_period_topups = [
            item
            for item in topups
            if str(item.get("target_period_start_at") or "") == current_period_start
            and str(item.get("target_period_end_at") or "") == current_period_end
        ]
        current_period_totals = metadata.get("current_period_topup_totals")
        latest_pack_id = str((latest or {}).get("pack_id") or "").strip()
        latest_pack_template = self._resolve_operator_managed_points_pack(
            latest_pack_id,
            repository=repository,
        )
        return {
            "count": len(topups),
            "latest": latest,
            "latest_pack": (
                {
                    "pack_id": latest_pack_id,
                    "label": str(
                        (latest or {}).get("pack_label")
                        or (latest_pack_template or {}).get("label")
                        or ""
                    ),
                    "points_label": str(
                        (latest or {}).get("points_label")
                        or (latest_pack_template or {}).get("points_label")
                        or ""
                    ),
                }
                if latest
                else None
            ),
            "current_period_count": len(current_period_topups),
            "current_period_totals": current_period_totals
            if isinstance(current_period_totals, dict)
            else {},
        }

    def _build_subscription_budget_headroom(
        self,
        *,
        plan_version: object | None,
        effective_budgets: dict[str, object],
        topup_summary: dict[str, object] | None,
    ) -> dict[str, object]:
        base_budgets = self._normalize_budgets(
            getattr(plan_version, "budgets_json", None) if plan_version is not None else None
        )
        effective = self._normalize_budgets(effective_budgets)
        topup_totals = (
            self._sanitize_payload_dict(
                topup_summary.get("current_period_totals")
                if isinstance(topup_summary, dict)
                else None
            )
            or {}
        )
        current_period_delta = {
            "ai_credits": round(self._coerce_float(topup_totals.get("ai_credits")), 6),
            "runs": round(self._coerce_float(topup_totals.get("runs")), 6),
            "tokens": round(self._coerce_float(topup_totals.get("tokens")), 6),
            "cost": round(self._coerce_float(topup_totals.get("cost_cny")), 6),
        }
        base_cost_cny = self._coerce_float(base_budgets.get("max_cost_cny_per_period"))
        effective_cost_cny = self._coerce_float(
            effective.get("max_cost_cny_per_period")
        )
        return {
            "base_budget": {
                "ai_credits": round(
                    self._coerce_float(base_budgets.get("max_ai_credits_per_period")),
                    6,
                ),
                "runs": round(self._coerce_float(base_budgets.get("max_runs_per_period")), 6),
                "tokens": round(self._coerce_float(base_budgets.get("max_tokens_per_period")), 6),
                "cost": round(base_cost_cny, 6),
            },
            "current_period_topup_delta": current_period_delta,
            "effective_budget": {
                "ai_credits": round(
                    self._coerce_float(effective.get("max_ai_credits_per_period")),
                    6,
                ),
                "runs": round(self._coerce_float(effective.get("max_runs_per_period")), 6),
                "tokens": round(self._coerce_float(effective.get("max_tokens_per_period")), 6),
                "cost": round(effective_cost_cny, 6),
            },
            "cost_currency": "CNY",
        }

    def _build_billing_mismatch(
        self,
        *,
        ledger_totals: dict[str, float],
        snapshot_totals: dict[str, object],
        ledger_by_family: dict[str, dict[str, float]],
        snapshot_by_family: object,
        tolerance: dict[str, float],
        snapshot_present: bool,
        snapshot_currency: str | None,
    ) -> dict[str, object]:
        comparable_keys = ("runs", "provider_calls", "tokens_total", "cost")
        deltas: dict[str, float | None] = {}
        mismatches: dict[str, object] = {}
        for key in comparable_keys:
            ledger_value = round(float(ledger_totals.get(key, 0.0) or 0.0), 6)
            snapshot_value = round(float(self._coerce_float(snapshot_totals.get(key))), 6)
            delta = round(abs(ledger_value - snapshot_value), 6)
            deltas[key] = delta
            allowed_delta = round(float(tolerance.get(key, 0.0) or 0.0), 6)
            if delta > allowed_delta:
                mismatches[key] = {
                    "ledger": ledger_value,
                    "snapshot": snapshot_value,
                    "delta": delta,
                    "tolerance": allowed_delta,
                }
        def evidence_number(value: object) -> int | float | None:
            if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= float_info.max:
                return value
            return None

        snapshot_is_cny = snapshot_currency == ACCOUNTING_CURRENCY
        for key in (
            CNY_COST_METER, "cost_cny_known_count", "cost_cny_unknown_count",
            "cost_cny_snapshot_missing_count",
        ):
            ledger_value = ledger_totals[key]
            stored_value = evidence_number(snapshot_totals.get(key)) if snapshot_is_cny else None
            evidence_delta = (
                float(abs(Decimal(str(ledger_value)) - Decimal(str(stored_value))))
                if stored_value is not None else None
            )
            if key == CNY_COST_METER:
                deltas[key] = evidence_delta if snapshot_present else ledger_value
            if snapshot_is_cny and evidence_delta != 0:
                mismatches[key] = {
                    "ledger": ledger_value,
                    "snapshot": stored_value,
                    "delta": evidence_delta,
                    "tolerance": 0,
                }

        def family_amounts(groups: object) -> dict[str, int | float | None] | None:
            if not isinstance(groups, dict) or any(not isinstance(group, dict) for group in groups.values()):
                return None
            amounts = {}
            for family, group in groups.items():
                if CNY_COST_METER in group:
                    amounts[family] = evidence_number(group[CNY_COST_METER])
            return amounts

        if snapshot_present and not snapshot_is_cny:
            mismatches["currency"] = {"ledger": ACCOUNTING_CURRENCY, "snapshot": snapshot_currency}
        elif snapshot_present:
            ledger_amounts = family_amounts(ledger_by_family)
            snapshot_amounts = family_amounts(snapshot_by_family)
            if ledger_amounts != snapshot_amounts:
                mismatches["cost_cny_by_family"] = {"ledger": ledger_amounts, "snapshot": snapshot_amounts}
        return {
            "snapshot_present": snapshot_present,
            "in_sync": snapshot_present and not mismatches,
            "deltas": deltas,
            "tolerance": tolerance,
            "mismatches": mismatches,
            "recommended_action": "" if snapshot_present and not mismatches else "rebuild_snapshot",
        }

    def _upsert_current_period_billing_snapshot_in_session(
        self,
        *,
        repository: CommercialSubscriptionLifecycleRepository,
        site_id: str,
        subscription: AccountSubscription,
        period_start_at: datetime,
        period_end_at: datetime,
    ) -> BillingSnapshot:
        events = repository.list_usage_meter_events(
            site_id,
            subscription_id=subscription.subscription_id,
            period_start_at=period_start_at,
            period_end_at=period_end_at,
            limit=None,
        )
        by_family: dict[str, dict[str, float]] = {}
        totals = self._aggregate_meter_events(events, by_family=by_family)
        return repository.upsert_billing_snapshot(
            snapshot_id=self._build_billing_snapshot_id(
                site_id,
                subscription.subscription_id,
                period_start_at,
                period_end_at,
            ),
            account_id=subscription.account_id,
            site_id=site_id,
            subscription_id=subscription.subscription_id,
            plan_version_id=subscription.plan_version_id,
            currency=ACCOUNTING_CURRENCY,
            period_start_at=period_start_at,
            period_end_at=period_end_at,
            totals_json=cast(dict[str, object], totals),
            breakdown_json={"ability_families": {
                family: dict(sorted(values.items())) for family, values in sorted(by_family.items())
            }},
        )

    def _build_subscription_billing_snapshot_status(
        self,
        *,
        subscription: AccountSubscription,
        sites: list[Site],
        latest_billing_snapshots: dict[str, BillingSnapshot],
        period_start_at: datetime,
        period_end_at: datetime,
    ) -> dict[str, object]:
        raw_subscription_updated_at = getattr(subscription, "updated_at", None)
        subscription_updated_at = (
            self._normalize_datetime(raw_subscription_updated_at)
            if raw_subscription_updated_at is not None
            else None
        )
        items: list[dict[str, object]] = []
        fresh_site_count = 0
        stale_site_count = 0
        missing_site_count = 0

        for site in sites:
            if site.status == SITE_STATUS_ARCHIVED or site.ownership_released_at is not None:
                continue
            site_id = str(site.site_id or "").strip()
            if not site_id:
                continue
            snapshot = latest_billing_snapshots.get(site_id)
            raw_snapshot_generated_at = getattr(snapshot, "generated_at", None)
            snapshot_generated_at = (
                self._normalize_datetime(raw_snapshot_generated_at)
                if raw_snapshot_generated_at is not None
                else None
            )
            raw_snapshot_period_start_at = getattr(snapshot, "period_start_at", None)
            raw_snapshot_period_end_at = getattr(snapshot, "period_end_at", None)
            snapshot_matches_period = (
                snapshot is not None
                and str(getattr(snapshot, "subscription_id", "") or "")
                == subscription.subscription_id
                and raw_snapshot_period_start_at is not None
                and raw_snapshot_period_end_at is not None
                and self._normalize_datetime(raw_snapshot_period_start_at) == period_start_at
                and self._normalize_datetime(raw_snapshot_period_end_at) == period_end_at
            )
            is_fresh = bool(
                snapshot_matches_period
                and snapshot_generated_at is not None
                and subscription_updated_at is not None
                and snapshot_generated_at >= subscription_updated_at
            )
            if snapshot is None:
                status = "missing"
                missing_site_count += 1
            elif is_fresh:
                status = "fresh"
                fresh_site_count += 1
            else:
                status = "stale"
                stale_site_count += 1
            items.append(
                {
                    "site_id": site_id,
                    "status": status,
                    "snapshot": self._serialize_billing_snapshot(snapshot)
                    if snapshot is not None
                    else None,
                }
            )

        if stale_site_count > 0:
            aggregate_status = "stale"
            summary = "Current-period billing snapshots need rebuild to match the latest subscription posture."
        elif missing_site_count > 0:
            aggregate_status = "missing"
            summary = (
                "Current-period billing snapshots are still missing for at least one covered site."
            )
        else:
            aggregate_status = "fresh"
            summary = "Current-period billing snapshots are fresh for every covered site."

        next_action: dict[str, object] | None = None
        if aggregate_status in {"stale", "missing"} and items:
            next_action = {
                "action": "rebuild_current_period_billing_snapshots",
                "label": "Rebuild current-period billing snapshots",
                "detail": "Refresh current-period billing snapshots for every covered site before treating billing posture as reconciled.",
            }

        return {
            "status": aggregate_status,
            "summary": summary,
            "site_count": len(items),
            "fresh_site_count": fresh_site_count,
            "stale_site_count": stale_site_count,
            "missing_site_count": missing_site_count,
            "next_action": next_action,
            "items": items,
        }

    def _refresh_subscription_billing_snapshots_in_session(
        self,
        *,
        repository: CommercialSubscriptionLifecycleRepository,
        subscription: AccountSubscription,
        covered_sites: list[Site],
        period_start_at: datetime,
        period_end_at: datetime,
    ) -> dict[str, object]:
        refreshed_billing_snapshots = [
            self._serialize_billing_snapshot(
                self._upsert_current_period_billing_snapshot_in_session(
                    repository=repository,
                    site_id=str(site.site_id or ""),
                    subscription=subscription,
                    period_start_at=period_start_at,
                    period_end_at=period_end_at,
                )
            )
            for site in covered_sites
            if str(site.site_id or "").strip()
            and site.status != SITE_STATUS_ARCHIVED
            and site.ownership_released_at is None
        ]
        if refreshed_billing_snapshots:
            status = "refreshed"
            summary = "Current-period billing snapshots were rebuilt for every covered site."
        else:
            status = "no_covered_sites"
            summary = "No covered sites are currently attached to this subscription, so there were no billing snapshots to rebuild."
        return {
            "status": status,
            "summary": summary,
            "site_count": len(refreshed_billing_snapshots),
            "snapshots": refreshed_billing_snapshots,
        }
