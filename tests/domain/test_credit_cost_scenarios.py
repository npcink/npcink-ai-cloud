"""Reproduce the illustrative workloads in docs/engineering/credit-cost.md."""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.adapters.providers.compatibility import NormalizedProviderUsage
from app.domain.catalog.pricing import estimate_cny_text_cost
from app.domain.commercial.credits import provider_credits, usage_meter_credit_component
from tests.domain.test_native_text_pricing import QUOTE


@pytest.mark.parametrize(
    ("calls", "points", "yuan"),
    [
        ([(800, 100)], "0.32", "0.0024"),
        ([(2400, 300)], "0.94", "0.0072"),
        ([(3000, 3000)], "3.90", "0.0300"),
        ([(500, 100), (3200, 600)], "1.69", "0.0130"),
        ([(800, 100), (800, 100)], "0.63", "0.0048"),
        ([(800, 100), (2400, 300), (3000, 3000), (500, 100), (3200, 600)], "6.84", "0.0526"),
    ],
)
def test_text_workload(calls: list[tuple[int, int]], points: str, yuan: str) -> None:
    total = cost = Decimal(0)
    for incoming, outgoing in calls:
        usage = NormalizedProviderUsage(
            total_input_tokens=incoming,
            uncached_input_tokens=incoming,
            output_tokens=outgoing,
            cache_read_tokens=0,
            cache_write_tokens=0,
        )
        amount = estimate_cny_text_cost(usage, QUOTE).amount_cny
        assert amount is not None
        event = SimpleNamespace(meter_key="cost_cny", currency="CNY", quantity=amount)
        component = usage_meter_credit_component(event, prior_cny=cost)
        assert component is not None
        total += Decimal(str(component["ai_credits"]))
        cost += Decimal(str(amount))
    assert (total, cost) == (Decimal(points), Decimal(yuan))


def test_rounding_is_per_run_not_per_call() -> None:
    assert provider_credits(Decimal("0")) == 0
    assert provider_credits(Decimal("0.00000004")) == Decimal("0.01")
    assert provider_credits(Decimal("0.0018")) + provider_credits(Decimal("0.0112")) == Decimal(
        "1.70"
    )
    for invalid in ("NaN", "Infinity", "-0.01"):
        with pytest.raises(ValueError):
            provider_credits(Decimal(invalid))
