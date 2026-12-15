"""Recognize the stored native budget proof without enabling a configuration writer."""

from decimal import Decimal, InvalidOperation
from typing import Any

from app.domain.commercial.currency import cny_amount

CNY_BUDGET_LIMIT_KEYS = ("daily_cny", "monthly_cny")


def has_cny_budget_marker(value: object) -> bool:
    # Presence, not successful validation, protects an existing budget from a
    # USD form. Recognize damaged containers within the budget payload as well.
    if isinstance(value, dict):
        return (
            any(key in value for key in CNY_BUDGET_LIMIT_KEYS)
            or value.get("unit") == "CNY"
            or any(has_cny_budget_marker(item) for item in value.values())
        )
    return isinstance(value, list) and any(has_cny_budget_marker(item) for item in value)


def native_budget_limit(value: object) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError("CNY cap must be an explicit number")
    limit = cny_amount(value)
    if not 0 < limit <= 1_000_000:
        raise ValueError("CNY cap must be positive and at most one million yuan")
    return limit


def cny_budget_policy_view(raw: object) -> dict[str, Any] | None:
    if not has_cny_budget_marker(raw):
        return None
    if not isinstance(raw, dict):
        return {"unit": "CNY", "account_class": None, "status": "invalid_config"}
    account_class = str(raw.get("account_class") or "paid").strip()
    if "daily_usd" in raw or "monthly_usd" in raw:
        return {"unit": None, "account_class": account_class, "status": "mixed_units"}
    status = "ready"
    limits: dict[str, float | None] = {}
    for key in CNY_BUDGET_LIMIT_KEYS:
        limits[key] = None
        if key not in raw:
            if status == "ready":
                status = "missing_config"
            continue
        try:
            limits[key] = float(native_budget_limit(raw[key]))
        except (InvalidOperation, ValueError):
            status = "invalid_config"
    if account_class not in {"paid", "test"} or raw.get("unit", "CNY") != "CNY":
        status = "invalid_config"
    return {"unit": "CNY", "account_class": account_class, "status": status, **limits}
