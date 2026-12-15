"""Recognize stored connection cost markers without interpreting or exposing their values."""

from typing import Any

from app.domain.catalog.pricing import TEXT_PRICE_CNY
from app.domain.runtime.provider_budget_policy import CONNECTION_SPEND_BUDGET


def native_quote_overrides(container: object) -> dict[str, dict[str, Any]]:
    overrides = container.get("model_metadata_overrides") if isinstance(container, dict) else None
    if not isinstance(overrides, dict):
        return {}
    return {
        model_id: override
        for model_id, override in overrides.items()
        if isinstance(override, dict) and TEXT_PRICE_CNY in override
    }


def has_connection_cost_evidence(config: object, metadata: object) -> bool:
    return any(
        isinstance(container, dict)
        and (CONNECTION_SPEND_BUDGET in container or bool(native_quote_overrides(container)))
        for container in (config, metadata)
    )
