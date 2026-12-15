"""Runtime catalog prices and the fixed CNY text quote, never reference prices."""

import math
from dataclasses import dataclass

from app.adapters.providers.compatibility import NormalizedProviderUsage, estimate_token_cost
from app.core.models import CatalogModel

TEXT_PRICE_CNY = "text_price_cny"
CNY_TEXT_PRICE_UNIT = "per_million_tokens_cny"
TEXT_PRICE_FIELDS = ("price_input", "price_output", "price_cache_read", "price_cache_write")


@dataclass(frozen=True, slots=True)
class CnyTextCostEstimate:
    amount_cny: float | None
    mode: str


def read_text_price_cny(container: object) -> dict[str, object] | None:
    """Keep the presence of a trusted catalog/snapshot marker even if damaged."""
    if not isinstance(container, dict) or TEXT_PRICE_CNY not in container:
        return None
    quote = container[TEXT_PRICE_CNY]
    if not isinstance(quote, dict):
        return {}
    return {
        key: quote[key]
        for key in ("unit", "source", "revision", *TEXT_PRICE_FIELDS)
        if key in quote
    }


def estimate_cny_text_cost(
    usage: NormalizedProviderUsage, quote: dict[str, object] | None,
) -> CnyTextCostEstimate:
    """Estimate only from an operator-priced catalog quote or its saved copy."""
    if quote is None:
        return CnyTextCostEstimate(None, "unpriced")
    if quote.get("unit") != CNY_TEXT_PRICE_UNIT or not all(
        isinstance(value, str) and 0 < len(value.strip()) <= 191
        for value in (quote.get("source"), quote.get("revision"))
    ):
        return CnyTextCostEstimate(None, "invalid_quote")
    rates: dict[str, float | None] = dict.fromkeys(TEXT_PRICE_FIELDS)
    try:
        for field in TEXT_PRICE_FIELDS:
            value = quote.get(field)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, int | float):
                return CnyTextCostEstimate(None, "invalid_quote")
            rate = float(value)
            if not math.isfinite(rate) or rate < 0:
                return CnyTextCostEstimate(None, "invalid_quote")
            rates[field] = rate
        estimate = estimate_token_cost(usage, **rates)
    except OverflowError:
        return CnyTextCostEstimate(None, "invalid_quote")
    if not math.isfinite(estimate.total_cost):
        return CnyTextCostEstimate(None, "invalid_quote")
    if estimate.mode in {"unpriced", "partial_rates"}:
        return CnyTextCostEstimate(None, estimate.mode)
    if usage.total_tokens <= 0:
        return CnyTextCostEstimate(None, "usage_missing")
    return CnyTextCostEstimate(estimate.total_cost, estimate.mode)


def catalog_cache_price(model: CatalogModel, key: str) -> float | None:
    raw = model.raw_json
    rates = raw.get("runtime_pricing") if isinstance(raw, dict) else None
    value = rates.get(key) if isinstance(rates, dict) else None
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) and value >= 0 else None
