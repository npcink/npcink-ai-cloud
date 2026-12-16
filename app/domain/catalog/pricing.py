"""Runtime catalog prices and the fixed CNY text quote, never reference prices."""

import math
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal, TypedDict

from app.adapters.providers.compatibility import NormalizedProviderUsage, estimate_token_cost
from app.core.models import CatalogModel
from app.domain.commercial.currency import CNY_AMOUNT_QUANTUM, cny_amount
from app.domain.model_capabilities.contracts import model_supports_execution_kind

TEXT_PRICE_CNY = "text_price_cny"
NATIVE_TEXT_COST = "native_text_cost"
NATIVE_BUDGET_DAY_CLAIM_ID = "budget_day_claim_id"
CNY_TEXT_PRICE_UNIT = "per_million_tokens_cny"
TEXT_PRICE_FIELDS = ("price_input", "price_output", "price_cache_read", "price_cache_write")
_CNY_RATE_QUANTUM = CNY_AMOUNT_QUANTUM * 1_000_000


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
        for key in ("unit", "source", "revision", "route_fingerprint", *TEXT_PRICE_FIELDS)
        if key in quote
    }


def cny_text_rates(quote: dict[str, object]) -> dict[str, float | None]:
    if quote.get("unit") != CNY_TEXT_PRICE_UNIT or not all(
        isinstance(value, str) and 0 < len(value.strip()) <= 191
        for value in (quote.get("source"), quote.get("revision"))
    ):
        raise ValueError("missing CNY text quote provenance")
    rates: dict[str, float | None] = dict.fromkeys(TEXT_PRICE_FIELDS)
    for key in TEXT_PRICE_FIELDS:
        value = quote.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError("invalid CNY text rate")
        rate = float(value)
        if not math.isfinite(rate) or rate < 0 or rate > 1_000_000:
            raise ValueError("CNY text rate is outside the exact storage range")
        if Decimal(str(rate)) % _CNY_RATE_QUANTUM != 0:
            raise ValueError("CNY text rate exceeds three decimal places per million")
        rates[key] = rate
    return rates


class TextPriceCnyView(TypedDict):
    unit: str
    status: Literal["missing", "invalid", "partial", "ready"]
    is_free: bool | None
    rates: dict[str, float | None]


def project_text_price_cny(model: CatalogModel | None) -> TextPriceCnyView | None:
    """Publish catalog rates, not provenance or permission to dispatch."""
    if model is not None and not model_supports_execution_kind(model.feature, "text"):
        return None
    quote = read_text_price_cny(model.raw_json) if model is not None else None
    view: TextPriceCnyView = {
        "unit": CNY_TEXT_PRICE_UNIT, "status": "missing", "is_free": None,
        "rates": dict.fromkeys(TEXT_PRICE_FIELDS),
    }
    if quote is None:
        return view
    try:
        rates = cny_text_rates(quote)
    except (InvalidOperation, OverflowError, ValueError):
        view["status"] = "invalid"
        return view
    view["rates"] = rates
    if rates["price_input"] is not None and rates["price_output"] is not None:
        view["status"] = "ready"
        # Unspecified cache rates use the input rate; explicit positive cache rates aren't free.
        view["is_free"] = not any(rates.values())
    elif any(rate is not None for rate in rates.values()):
        view["status"] = "partial"
    return view


def estimate_cny_text_cost(
    usage: NormalizedProviderUsage, quote: dict[str, object] | None,
) -> CnyTextCostEstimate:
    """Estimate only from an operator-priced catalog quote or its saved copy."""
    if quote is None:
        return CnyTextCostEstimate(None, "unpriced")
    try:
        estimate = estimate_token_cost(usage, **cny_text_rates(quote), exact=True)
        cny_amount(estimate.total_cost)
    except (InvalidOperation, OverflowError, ValueError):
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
