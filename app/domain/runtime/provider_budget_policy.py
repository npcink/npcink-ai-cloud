"""Recognize the stored native budget proof without enabling a configuration writer."""

from decimal import Decimal, InvalidOperation
from typing import Any

from app.domain.commercial.currency import cny_amount

CONNECTION_SPEND_BUDGET = "spend_budget"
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


def invalid_native_budget_container(raw: object) -> bool:
    return (
        not isinstance(raw, dict)
        or ("providers" in raw and not isinstance(raw["providers"], dict))
        or has_cny_budget_marker({key: value for key, value in raw.items() if key != "providers"})
    )


def resolve_native_budget_policy(
    providers: dict[str, Any], provider_id: str, sources: list[tuple[object, ...]],
    *, has_counter: bool = False,
) -> dict[str, Any] | None:
    """Resolve one CNY policy; details are shared by the read model and admission.

    ``sources`` contains only enabled execution connections for this exact
    runtime provider, with present metadata/config budget fields in precedence
    order. The caller has already checked the enclosing settings shape.
    """
    saved = providers.get(provider_id)
    if (native := cny_budget_policy_view(saved)) is not None:
        return native
    has_fallback = any(has_cny_budget_marker(value) for source in sources for value in source)
    if not has_fallback and not has_counter:
        return None  # not a native policy; do not reinterpret USD
    invalid = {"unit": "CNY", "account_class": None, "status": "invalid_config"}
    shadowed = {**invalid, "status": "shadowed_cny"}
    if provider_id in providers:
        return shadowed if _has_legacy_cap(saved) else invalid
    if has_fallback:
        # A provider-keyed attempt cannot choose between distinct execution
        # connections. A validated explicit setting above can resolve this.
        if len(sources) != 1:
            return invalid
        first = sources[0][0]
        if (native := cny_budget_policy_view(first)) is not None:
            return native
        return shadowed if _has_legacy_cap(first) else invalid
    if len(sources) == 1 and sources[0] and _has_legacy_cap(sources[0][0]):
        return shadowed
    return {**invalid, "status": "missing_config"}


def _has_legacy_cap(raw: object) -> bool:
    return isinstance(raw, dict) and ("daily_usd" in raw or "monthly_usd" in raw)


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
    raw_class = raw.get("account_class", "paid")
    account_class = raw_class.strip() if isinstance(raw_class, str) else None
    if "daily_usd" in raw or "monthly_usd" in raw:
        return {"unit": None, "account_class": account_class, "status": "mixed_units"}
    status = (
        "ready" if raw.get("unit") == "CNY" or any(key in raw for key in CNY_BUDGET_LIMIT_KEYS)
        else "invalid_config"
    )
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
