from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from decimal import ROUND_CEILING, Decimal
from typing import Any, cast

from app.domain.site_knowledge.contracts import (
    NATIVE_ARTICLES_SURFACE,
    SITE_KNOWLEDGE_SEARCH_ABILITY,
    SITE_KNOWLEDGE_STATUS_ABILITY,
    SITE_KNOWLEDGE_SYNC_ABILITY,
)

# Bound checkout to the previous largest supported single purchase.
MAX_CREDIT_QUANTITY = 150_000
AI_CREDIT_RATE_VERSION = "ai-credit-ledger-v4"
AI_CREDIT_CHARGE_CONTRACT_VERSION = "ai-credit-charge-contract-v1"
SITE_KNOWLEDGE_INDEX_METERING_CLASS = "site_knowledge_index_maintenance"
PAID_CREDIT_BALANCE_SOURCE_TYPES = frozenset({"credit_purchase", "credit_refund"})
# Operator top-ups raise package_limit via entitlement budgets; their ledger
# grant rows are visibility-only and must not also move package net delta.
FIRST_CONNECTION_BONUS = "first_connection_bonus"
SUBSCRIPTION_TOPUP_SOURCE_TYPE = "subscription_topup"
PACKAGE_CREDIT_EXCLUDED_SOURCE_TYPES = frozenset(
    {*PAID_CREDIT_BALANCE_SOURCE_TYPES, SUBSCRIPTION_TOPUP_SOURCE_TYPE, FIRST_CONNECTION_BONUS}
)
AI_CREDIT_CHARGE_COMPONENT_REQUIRED_FIELDS = (
    "source_type",
    "charge_mode",
    "unit",
    "rate",
    "minimum_charge",
    "idempotency_scope",
    "budget_key",
)
AI_CREDIT_CHARGE_CAPABILITY_REQUIRED_FIELDS = (
    "capability_key",
    "charge_mode",
    "request_base_credits",
    "ledger_components",
    "idempotency_scope",
    "budget_key",
)
AI_CREDIT_FEATURE_CHARGE_RULE_REQUIRED_FIELDS = (
    "feature_key",
    "capability_key",
    "charge_policy",
    "ledger_components",
    "limit_policy",
    "budget_key",
    "contract_version",
)


def package_credit_net_delta(entries: Iterable[object]) -> float:
    """Return period delta for package quota, excluding paid-credit balance events."""

    total = 0.0
    for entry in entries:
        source_type = str(getattr(entry, "source_type", "") or "")
        if source_type in PACKAGE_CREDIT_EXCLUDED_SOURCE_TYPES:
            continue
        total += float(getattr(entry, "ai_credit_delta", 0.0) or 0.0)
    return round(total, 6)


def package_credit_used_from_net_delta(net_delta: float) -> float:
    """Return package allowance used for a period net delta."""

    return round(max(0.0, -float(net_delta)), 6)


def package_credit_remaining_from_net_delta(
    package_credit_limit: float,
    net_delta: float,
) -> float:
    """Return spendable package credits, including operator grants and adjustments."""

    return round(max(0.0, float(package_credit_limit) + float(net_delta)), 6)


AI_CREDIT_BREAKDOWN_ORDER = (
    "provider_usage",
    "runs",
    "tokens_total",
    "web_search",
    "zhihu_global_search",
    "zhihu_research",
    "zhihu_hot_topics",
    "zhihu_direct_answer_simple",
    "zhihu_direct_answer_deep",
    "zhihu_direct_answer_deepsearch",
    "image_recommendation",
    "audio_generation",
    "provider_calls_other",
    "vector_documents",
    "vector_chunks",
)

AI_CREDIT_COMPONENT_LABELS = {
    "provider_usage": "Provider usage",
    "runs": "Hosted runs",
    "tokens_total": "Model tokens",
    "web_search": "Search calls",
    "zhihu_global_search": "Zhihu global search calls",
    "zhihu_research": "Zhihu search calls",
    "zhihu_hot_topics": "Zhihu hot-list calls",
    "zhihu_direct_answer_simple": "Zhihu direct answer simple calls",
    "zhihu_direct_answer_deep": "Zhihu direct answer deep calls",
    "zhihu_direct_answer_deepsearch": "Zhihu direct answer DeepSearch calls",
    "image_recommendation": "Image recommendation calls",
    "audio_generation": "Audio generation calls",
    "provider_calls_other": "Other provider calls",
    "vector_documents": "Vector indexed articles",
    "vector_chunks": "Vector indexed chunks",
}

# The native supplier settlement is already denominated in yuan. Never reprice tokens.
SERVICE_MULTIPLIER = Decimal("1.30")
CREDITS_PER_CNY = 100


def provider_credits(amount_cny: Decimal) -> Decimal:
    if not amount_cny.is_finite() or amount_cny < 0:
        raise ValueError("Invalid CNY settlement")
    return (amount_cny * SERVICE_MULTIPLIER * CREDITS_PER_CNY).quantize(
        Decimal("0.01"),
        rounding=ROUND_CEILING,
    )


AI_CREDIT_COMPONENT_POLICY_REGISTRY: dict[str, dict[str, object]] = {
    "provider_usage": {
        "source_type": "provider_usage",
        "label": AI_CREDIT_COMPONENT_LABELS["provider_usage"],
        "charge_mode": "consume",
        "unit": "CNY",
        "rate": float(SERVICE_MULTIPLIER * CREDITS_PER_CNY),
        "rate_unit": "credits_per_cny",
        "rounding": "ceil_per_run_0.01",
    },
    "runs": {
        "source_type": "runs",
        "label": AI_CREDIT_COMPONENT_LABELS["runs"],
        "charge_mode": "consume",
        "unit": "run",
        "rate": 1.0,
        "rate_unit": None,
        "rounding": "none",
    },
    "vector_documents": {
        "source_type": "vector_documents",
        "label": AI_CREDIT_COMPONENT_LABELS["vector_documents"],
        "charge_mode": "meter_only",
        "unit": "document",
        "rate": 0.0,
        "rate_unit": None,
        "rounding": "none",
    },
    "vector_chunks": {
        "source_type": "vector_chunks",
        "label": AI_CREDIT_COMPONENT_LABELS["vector_chunks"],
        "charge_mode": "meter_only",
        "unit": "chunk",
        "rate": 0.0,
        "rate_unit": "10_chunks",
        "rounding": "ceil_per_10",
    },
}

AI_CREDIT_CAPABILITY_POLICY_REGISTRY: dict[str, dict[str, object]] = {
    "runtime:text": {
        "capability_key": "runtime:text",
        "ability_families": ["text", "workflow", "automation", "openclaw"],
        "execution_kinds": ["text"],
        "charge_mode": "provider_usage",
        "request_base_credits": 1.0,
        "ledger_components": ["provider_usage"],
    },
    "runtime:web_search": {
        "capability_key": "runtime:web_search",
        "ability_families": ["tool", "knowledge", "workflow"],
        "execution_kinds": ["web_search", "search"],
        "charge_mode": "provider_usage",
        "request_base_credits": 1.0,
        "ledger_components": ["provider_usage"],
    },
    "runtime:media_derivative": {
        "capability_key": "runtime:media_derivative",
        "ability_families": ["vision"],
        "execution_kinds": ["media_derivative", "media_preview_batch"],
        "charge_mode": "runs",
        "request_base_credits": 1.0,
        "ledger_components": ["runs"],
    },
    "runtime:image": {
        "capability_key": "runtime:image",
        "ability_families": ["vision"],
        "execution_kinds": [
            "image_source",
            "image_generation",
            "vision",
        ],
        "charge_mode": "provider_usage",
        "request_base_credits": 1.0,
        "ledger_components": ["provider_usage"],
    },
    "runtime:audio": {
        "capability_key": "runtime:audio",
        "ability_families": ["audio"],
        "execution_kinds": ["audio_generation"],
        "charge_mode": "provider_usage",
        "request_base_credits": 1.0,
        "ledger_components": ["provider_usage"],
    },
    "runtime:site_knowledge": {
        "capability_key": "runtime:site_knowledge",
        "ability_families": ["knowledge"],
        "execution_kinds": ["embedding", "site_knowledge"],
        "charge_mode": "provider_usage",
        "request_base_credits": 1.0,
        "ledger_components": ["provider_usage"],
    },
    "runtime:batch": {
        "capability_key": "runtime:batch",
        "ability_families": ["automation", "workflow"],
        "execution_kinds": ["nightly_site_inspection", "cloud_batch_runtime"],
        "charge_mode": "provider_usage",
        "request_base_credits": 1.0,
        "ledger_components": ["provider_usage"],
    },
}

AI_CREDIT_FEATURE_CHARGE_RULES_VERSION = "ai-credit-feature-charge-rules-v1"
AI_CREDIT_FEATURE_CHARGE_RULES: dict[str, dict[str, object]] = {
    "media_derivative": {
        "feature_key": "media_derivative",
        "capability_key": "runtime:media_derivative",
        "charge_policy": "runs",
        "ledger_components": ["runs"],
        "limit_policy": "ai_credits_required_before_execute",
        "budget_key": "ai_credits",
        "contract_version": AI_CREDIT_FEATURE_CHARGE_RULES_VERSION,
    },
    "hosted_text_runtime": {
        "feature_key": "hosted_text_runtime",
        "capability_key": "runtime:text",
        "charge_policy": "provider_usage",
        "ledger_components": ["provider_usage"],
        "limit_policy": "ai_credits_required_before_execute",
        "budget_key": "ai_credits",
        "contract_version": AI_CREDIT_FEATURE_CHARGE_RULES_VERSION,
    },
    "ai_search": {
        "feature_key": "ai_search",
        "capability_key": "runtime:web_search",
        "charge_policy": "provider_usage",
        "ledger_components": ["provider_usage"],
        "limit_policy": "ai_credits_required_before_execute",
        "budget_key": "ai_credits",
        "contract_version": AI_CREDIT_FEATURE_CHARGE_RULES_VERSION,
    },
    "image_recommendation_generation": {
        "feature_key": "image_recommendation_generation",
        "capability_key": "runtime:image",
        "charge_policy": "provider_usage",
        "ledger_components": ["provider_usage"],
        "limit_policy": "ai_credits_required_before_execute",
        "budget_key": "ai_credits",
        "contract_version": AI_CREDIT_FEATURE_CHARGE_RULES_VERSION,
    },
    "audio_generation": {
        "feature_key": "audio_generation",
        "capability_key": "runtime:audio",
        "charge_policy": "provider_usage",
        "ledger_components": ["provider_usage"],
        "limit_policy": "ai_credits_required_before_execute",
        "budget_key": "ai_credits",
        "contract_version": AI_CREDIT_FEATURE_CHARGE_RULES_VERSION,
    },
    "batch_cloud_runtime": {
        "feature_key": "batch_cloud_runtime",
        "capability_key": "runtime:batch",
        "charge_policy": "provider_usage",
        "ledger_components": ["provider_usage"],
        "limit_policy": "ai_credits_required_before_execute",
        "budget_key": "ai_credits",
        "contract_version": AI_CREDIT_FEATURE_CHARGE_RULES_VERSION,
    },
}

for component_policy in AI_CREDIT_COMPONENT_POLICY_REGISTRY.values():
    component_policy.setdefault("minimum_charge", 0.0)
    component_policy.setdefault("idempotency_scope", "ledger_component")
    component_policy.setdefault("budget_key", "ai_credits")

for capability_policy in AI_CREDIT_CAPABILITY_POLICY_REGISTRY.values():
    capability_policy.setdefault("idempotency_scope", "runtime_request")
    capability_policy.setdefault("budget_key", "ai_credits")


# Conservative admission thresholds, not settlement rates. Keep existing safety gates.
def search_admission_credits(payload: dict[str, object] | None) -> float:
    data = payload or {}
    lane = _payload_token(data, "source_type", "managed_source", "intent")
    provider = _payload_token(data, "provider", "provider_id")
    if (
        provider == "zhihu"
        or lane.startswith("zhihu")
        or (not provider and lane.startswith("zhida_"))
    ):
        return {
            "zhihu_hot_list": 1.0,
            "zhihu_hot_topics": 1.0,
            "zhida_deep": 5.0,
            "zhida_deepsearch": 10.0,
        }.get(lane, 2.0)
    return 5.0


def is_site_knowledge_index_meter_event(event: object) -> bool:
    return _event_payload(event).get("metering_class") == SITE_KNOWLEDGE_INDEX_METERING_CLASS


def is_site_knowledge_status_meter_event(event: object) -> bool:
    return _event_payload(event).get("ability_name") == SITE_KNOWLEDGE_STATUS_ABILITY


# Only transport / supplier availability faults, never user input or output validation.
TEXT_PROVIDER_FAULTS = frozenset(
    {
        "provider.timeout",
        "provider.network_error",
        "provider.upstream_unavailable",
        "provider.rate_limited",
        "provider.upstream_error",
    }
)


def run_meter_ai_credits(quantity: float) -> float:
    """Credits for the acceptance meter only, without any provider component."""
    return quantity


def usage_meter_credit_component(
    event: object,
    *,
    prior_cny: Decimal = Decimal(0),
) -> dict[str, object] | None:
    if is_site_knowledge_index_meter_event(event) or is_site_knowledge_status_meter_event(event):
        return None
    kind = getattr(event, "execution_kind", None)
    meter = getattr(event, "meter_key", None)
    quantity = _coerce_float(getattr(event, "quantity", 0))
    if meter == "runs" and kind in ("media_derivative", "media_preview_batch"):
        return {
            **AI_CREDIT_COMPONENT_POLICY_REGISTRY["runs"],
            "quantity": quantity,
            "ai_credits": run_meter_ai_credits(quantity),
        }
    if (
        meter != "cost_cny"
        or getattr(event, "currency", None) != "CNY"
        or kind == "managed_agent"
        or _event_payload(event).get("platform_absorbed_text_fault")
        or quantity == 0
    ):
        return None
    amount = Decimal(str(quantity))
    # Only debit the increase in the rounded run total, including tiny earlier receipts.
    delta = provider_credits(prior_cny + amount) - provider_credits(prior_cny)
    # Public ledger records settled credits. The supplier basis stays on the private meter.
    return {
        **AI_CREDIT_COMPONENT_POLICY_REGISTRY["provider_usage"],
        "quantity": float(delta),
        "unit": "ai_credits",
        "rate": 1.0,
        "rate_unit": None,
        "ai_credits": float(delta),
    }


def resolve_ai_credit_capability_policy(
    *,
    ability_family: str | None,
    execution_kind: str | None,
) -> dict[str, object]:
    normalized_family = str(ability_family or "").strip().lower()
    normalized_kind = str(execution_kind or "").strip().lower()
    if normalized_kind in {"media_derivative", "media_preview_batch"}:
        return dict(AI_CREDIT_CAPABILITY_POLICY_REGISTRY["runtime:media_derivative"])
    if normalized_kind in {"web_search", "search"} or "search" in normalized_kind:
        return dict(AI_CREDIT_CAPABILITY_POLICY_REGISTRY["runtime:web_search"])
    if normalized_family == "audio" or "audio" in normalized_kind:
        return dict(AI_CREDIT_CAPABILITY_POLICY_REGISTRY["runtime:audio"])
    if normalized_family == "vision" or "image" in normalized_kind or normalized_kind == "vision":
        return dict(AI_CREDIT_CAPABILITY_POLICY_REGISTRY["runtime:image"])
    if normalized_family == "knowledge" or normalized_kind in {"embedding", "site_knowledge"}:
        return dict(AI_CREDIT_CAPABILITY_POLICY_REGISTRY["runtime:site_knowledge"])
    if normalized_kind in {"nightly_site_inspection", "cloud_batch_runtime"}:
        return dict(AI_CREDIT_CAPABILITY_POLICY_REGISTRY["runtime:batch"])
    return dict(AI_CREDIT_CAPABILITY_POLICY_REGISTRY["runtime:text"])


def list_ai_credit_feature_charge_rules() -> list[dict[str, object]]:
    return [
        dict(rule)
        for _, rule in sorted(AI_CREDIT_FEATURE_CHARGE_RULES.items(), key=lambda item: item[0])
    ]


def estimate_runtime_request_ai_credits(
    *,
    ability_family: str | None,
    execution_kind: str | None,
    ability_name: str | None = None,
    payload_json: dict[str, object] | None = None,
) -> float:
    if str(ability_name or "").strip() in {
        SITE_KNOWLEDGE_STATUS_ABILITY,
        SITE_KNOWLEDGE_SYNC_ABILITY,
    }:
        return 0.0
    capability = resolve_ai_credit_capability_policy(
        ability_family=ability_family,
        execution_kind=execution_kind,
    )
    estimate = _coerce_float(capability.get("request_base_credits"))
    normalized_kind = str(execution_kind or "").strip().lower()
    if (
        ability_name == SITE_KNOWLEDGE_SEARCH_ABILITY
        and (payload_json or {}).get("search_surface") == NATIVE_ARTICLES_SURFACE
    ):
        return round(estimate + 0.01, 6)
    if capability["charge_mode"] == "runs":
        return estimate
    if "search" in normalized_kind:
        estimate += search_admission_credits(payload_json)
    elif str(ability_family or "").lower() == "vision" or "image" in normalized_kind:
        estimate += 3.0
    elif str(ability_family or "").lower() == "audio" or "audio" in normalized_kind:
        estimate += 5.0
    return round(max(0.0, estimate), 6)


def record_credit_ledger_component(
    *,
    repository: object,
    account_id: str | None,
    site_id: str | None,
    subscription_id: str | None,
    plan_version_id: str | None,
    run_id: str | None,
    provider_call_id: int | None,
    component: Mapping[str, object],
    source_id: str,
    idempotency_key: str,
    metadata_json: dict[str, object] | None = None,
    created_at: datetime | None = None,
) -> object | None:
    source_type = str(component.get("source_type") or "").strip()
    if not source_type:
        return None
    credits = _coerce_float(component.get("ai_credits"))
    if credits <= 0:
        return None
    return cast(Any, repository).record_credit_ledger_entry(
        account_id=account_id,
        site_id=site_id,
        subscription_id=subscription_id,
        plan_version_id=plan_version_id,
        run_id=run_id,
        provider_call_id=provider_call_id,
        source_type=source_type,
        source_id=source_id,
        ai_credit_delta=-credits,
        quantity=_coerce_float(component.get("quantity")),
        unit=str(component.get("unit") or "ai_credits"),
        rate=_coerce_float(component.get("rate")),
        rate_unit=(
            str(component.get("rate_unit")) if component.get("rate_unit") is not None else None
        ),
        rate_version=AI_CREDIT_RATE_VERSION,
        idempotency_key=idempotency_key,
        metadata_json=metadata_json,
        created_at=created_at,
    )


def ledger_rate_version(entries: Iterable[object]) -> str:
    """Report actual consumption versions, not today's policy on historical statements."""
    versions = {
        str(version)
        for entry in entries
        if getattr(entry, "event_type", None) == "consume"
        and (version := getattr(entry, "rate_version", None))
    }
    return "mixed" if len(versions) > 1 else next(iter(versions), AI_CREDIT_RATE_VERSION)


def build_credit_breakdown_from_ledger(entries: Iterable[object]) -> list[dict[str, object]]:
    rows = list(entries)
    reversed_runs = {
        getattr(entry, "source_id", None)
        for entry in rows
        if getattr(entry, "event_type", None) == "refund"
        and getattr(entry, "source_type", None) == "runs"
        and getattr(entry, "source_id", None)
    }
    grouped: dict[str, dict[str, object]] = {}
    for entry in rows:
        if getattr(entry, "ledger_entry_id", None) in reversed_runs:
            continue
        if str(getattr(entry, "event_type", "") or "") != "consume":
            continue
        source_type = str(getattr(entry, "source_type", "") or "").strip()
        if not source_type:
            continue
        item = grouped.setdefault(
            source_type,
            {
                "key": source_type,
                "label": AI_CREDIT_COMPONENT_LABELS.get(source_type, source_type),
                "quantity": 0.0,
                "unit": str(getattr(entry, "unit", "") or "ai_credits"),
                "rate": _coerce_float(getattr(entry, "rate", 0.0)),
                "rate_unit": getattr(entry, "rate_unit", None),
                "ai_credits": 0.0,
            },
        )
        if source_type == "tokens_total" and item["rate_unit"] != getattr(entry, "rate_unit", None):
            # Both versions price 1 credit/1k; individual receipts retain their rounding.
            item.update(rate=1.0, rate_unit="1000_tokens_mixed_rounding")
        item["quantity"] = _coerce_float(item.get("quantity")) + _coerce_float(
            getattr(entry, "quantity", 0.0)
        )
        item["ai_credits"] = _coerce_float(item.get("ai_credits")) + max(
            0.0,
            -_coerce_float(getattr(entry, "ai_credit_delta", 0.0)),
        )

    def sort_key(item: dict[str, object]) -> tuple[int, str]:
        key = str(item.get("key") or "")
        try:
            return (AI_CREDIT_BREAKDOWN_ORDER.index(key), key)
        except ValueError:
            return (len(AI_CREDIT_BREAKDOWN_ORDER), key)

    items = sorted(grouped.values(), key=sort_key)
    return [
        {
            **item,
            "quantity": round(_coerce_float(item.get("quantity")), 6),
            "ai_credits": round(_coerce_float(item.get("ai_credits")), 6),
        }
        for item in items
        if _coerce_float(item.get("quantity")) > 0
    ]


def _coerce_float(value: object) -> float:
    try:
        return float(cast(Any, value) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _event_payload(event: object) -> dict[str, object]:
    payload = getattr(event, "payload_json", None)
    return payload if isinstance(payload, dict) else {}


def _payload_token(payload: dict[str, object], *keys: str) -> str:
    for key in keys:
        value = str(payload.get(key) or "").strip().lower()
        if value:
            return value
    return ""
