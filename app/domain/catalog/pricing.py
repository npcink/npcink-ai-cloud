"""Read runtime cache rates, never display-only reference prices."""

import math

from app.core.models import CatalogModel


def catalog_cache_price(model: CatalogModel, key: str) -> float | None:
    raw = model.raw_json
    rates = raw.get("runtime_pricing") if isinstance(raw, dict) else None
    value = rates.get(key) if isinstance(rates, dict) else None
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) and value >= 0 else None
