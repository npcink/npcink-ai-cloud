"""Runtime catalog prices and the fixed CNY text quote, never reference prices."""

import math
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.adapters.providers.compatibility import NormalizedProviderUsage, estimate_token_cost
from app.core.models import CatalogModel
from app.domain.commercial.currency import CNY_AMOUNT_QUANTUM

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
        for key in ("unit", "source", "revision", *TEXT_PRICE_FIELDS)
        if key in quote
    }


def cny_amount(value: float | int | Decimal) -> Decimal:
    """Use a fixed yuan grid and reject loss on the existing float storage boundary."""
    amount = Decimal(str(value))
    if (
        not amount.is_finite() or amount < 0 or amount > 4_000_000
        or amount % CNY_AMOUNT_QUANTUM != 0
        or Decimal(str(float(amount))) != amount
    ):
        raise ValueError("CNY amount is outside the exact storage range or precision")
    return amount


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
