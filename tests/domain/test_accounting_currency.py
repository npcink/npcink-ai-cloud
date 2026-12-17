from decimal import Decimal

import pytest

from app.domain.commercial.currency import cny_amount, source_query_price


@pytest.mark.parametrize("amount", [0, 0.000000001, 7.123456789])
def test_exact_yuan_including_explicit_zero(amount: float) -> None:
    assert cny_amount(amount) == Decimal(str(amount))


@pytest.mark.parametrize("amount", [-1, 0.0000000001, float("nan"), float("inf")])
def test_invalid_yuan_is_not_rounded_or_converted(amount: float) -> None:
    with pytest.raises(ValueError):
        cny_amount(amount)


@pytest.mark.parametrize("unit", ["query", "page"])
def test_source_price_cannot_mix_or_relabel_currencies(unit: str) -> None:
    url = "https://fixture.invalid"
    legacy = {f"price_per_{unit}_usd": 1}
    native = {f"{unit}_price_cny": {
        "unit": f"CNY/{unit}", "amount": 0, "provider_id": "fixture", "base_url": url,
    }}
    assert source_query_price(native, "fixture", url, unit=unit) == 0
    for config in (legacy, {**native, **legacy}):
        assert source_query_price(config, "fixture", url, unit=unit) is None
