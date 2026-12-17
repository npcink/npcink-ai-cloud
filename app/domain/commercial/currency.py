from __future__ import annotations

from decimal import Decimal
from typing import Any

ACCOUNTING_CURRENCY = "CNY"
QUERY_COST_MODES = frozenset(
    {"operator_per_query", "operator_per_page", "query_not_billed", "query_unknown"}
)
CNY_AMOUNT_DECIMAL_PLACES = 9
CNY_AMOUNT_QUANTUM = Decimal(1).scaleb(-CNY_AMOUNT_DECIMAL_PLACES)
CNY_AMOUNT_MAX = 4_000_000


def cny_amount(value: float | int | Decimal) -> Decimal:
    """Use the native yuan grid without losing value at the Float storage boundary."""
    amount = Decimal(str(value))
    if (
        not amount.is_finite() or amount < 0 or amount > CNY_AMOUNT_MAX
        or amount % CNY_AMOUNT_QUANTUM != 0
        or Decimal(str(float(amount))) != amount
    ):
        raise ValueError("CNY amount is outside the exact storage range or precision")
    return amount


def source_query_price(
    config: dict[str, Any], provider_id: str, base_url: str, *, unit: str = "query"
) -> float | None:
    quote = config.get(f"{unit}_price_cny")
    if (
        not isinstance(quote, dict)
        or set(quote) != {"unit", "amount", "provider_id", "base_url"}
        or quote["provider_id"] != provider_id
        or not base_url
        or quote["base_url"] != base_url.rstrip("/")
        or quote["unit"] != f"CNY/{unit}"
        or type(quote["amount"]) not in (int, float)
        or {
            "cost",
            "cost_per_query",
            "price_per_query_usd",
            "cost_per_page",
            "price_per_page_usd",
            "currency",
            "unit",
        }
        & config.keys()
    ):
        return None
    try:
        return float(cny_amount(quote["amount"]))
    except (ValueError, ArithmeticError):
        return None
