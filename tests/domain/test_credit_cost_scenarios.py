"""Reproduce the illustrative workloads in docs/engineering/credit-cost.md."""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.adapters.providers.compatibility import NormalizedProviderUsage
from app.domain.catalog.pricing import estimate_cny_text_cost
from app.domain.commercial.credits import usage_meter_credit_component
from tests.domain.test_native_text_pricing import QUOTE


def debit(key: str, quantity: int, kind: str = "text") -> int:
    component = usage_meter_credit_component(
        SimpleNamespace(
            meter_key=key,
            quantity=quantity,
            execution_kind=kind,
            payload_json={},
        )
    )
    assert component is not None
    value = component["ai_credits"]
    assert isinstance(value, (int, float)) and int(value) == value
    return int(value)


@pytest.mark.parametrize(
    ("runs", "calls", "points", "capacity", "yuan"),
    [
        pytest.param(1, [(800, 100)], 2, 50, "0.002400", id="title"),
        pytest.param(1, [(2400, 300)], 4, 25, "0.007200", id="summary"),
        pytest.param(1, [(3000, 3000)], 7, 14, "0.030000", id="translation"),
        pytest.param(2, [(500, 100), (3200, 600)], 7, 14, "0.013000", id="ask"),
        pytest.param(1, [(800, 100), (800, 100)], 3, 33, "0.004800", id="two-billable-calls"),
        pytest.param(1, [(900, 100)], 2, 50, "0.002600", id="exact-thousand"),
        pytest.param(1, [(450, 50), (450, 50)], 3, 33, "0.002600", id="split"),
        pytest.param(1, [(900, 101)], 3, 33, "0.002608", id="over-thousand"),
    ],
)
def test_text_workload(
    runs: int,
    calls: list[tuple[int, int]],
    points: int,
    capacity: int,
    yuan: str,
) -> None:
    total, cost = text_workload(runs, calls)
    assert (total, 100 // total, cost) == (points, capacity, Decimal(yuan))


def text_workload(runs: int, calls: list[tuple[int, int]]) -> tuple[int, Decimal]:
    total = runs * debit("runs", 1)
    cost = Decimal(0)
    for incoming, outgoing in calls:
        usage = NormalizedProviderUsage(
            total_input_tokens=incoming,
            uncached_input_tokens=incoming,
            output_tokens=outgoing,
            cache_read_tokens=0,
            cache_write_tokens=0,
        )
        total += debit("provider_calls", 1) + debit("tokens_total", usage.total_tokens)
        amount = estimate_cny_text_cost(usage, QUOTE).amount_cny
        assert amount is not None
        cost += Decimal(str(amount))
    return total, cost


TITLE = [(800, 100)]
SUMMARY = [(2400, 300)]
ASK = [(500, 100), (3200, 600)]


@pytest.mark.parametrize(
    ("calls", "points", "yuan", "capacities"),
    [
        pytest.param(TITLE, 2, "0.0024", (150, 250, 400), id="title"),
        pytest.param(SUMMARY, 4, "0.0072", (75, 125, 200), id="summary"),
        pytest.param(ASK, 7, "0.0130", (42, 71, 114), id="ask"),
        pytest.param(TITLE + SUMMARY, 6, "0.0096", (50, 83, 133), id="editor"),
        pytest.param(TITLE + SUMMARY + ASK, 13, "0.0226", (23, 38, 61), id="editor-ask"),
        pytest.param(
            [(8000, 100), (8000, 300), (500, 100), (8800, 600)],
            33, "0.0594", (9, 15, 24), id="long-context",
        ),
    ],
)
def test_free_and_bonus_capacity(
    calls: list[tuple[int, int]], points: int, yuan: str, capacities: tuple[int, int, int]
) -> None:
    # One accepted run per call. Combine balances before rounding down.
    total, cost = text_workload(len(calls), calls)
    assert (total, cost) == (points, Decimal(yuan))
    assert tuple(balance // total for balance in (300, 500, 800)) == capacities


def test_additional_tool_costs() -> None:
    assert debit("provider_calls", 1, "web_search") == 5
    assert debit("runs", 1, "site_knowledge") == 1
    assert debit("provider_calls", 1, "site_knowledge") == 0


@pytest.mark.parametrize(
    ("incoming", "outgoing", "cached", "expected"),
    [
        (1, 4, 0.02, "0.02630"),
        (2, 8, 0.04, "0.05260"),
        (4.5, 13.5, 0.15, "0.09990"),
        (9, 27, 0.30, "0.19980"),
    ],
)
def test_public_price_sensitivity_20261220(
    incoming: float,
    outgoing: float,
    cached: float,
    expected: str,
) -> None:
    # Dated direct-API comparison, not a production catalog or dispatch default.
    quote = {**QUOTE, "price_input": incoming, "price_output": outgoing, "price_cache_read": cached}
    total = Decimal(0)
    points = 5 * debit("runs", 1)
    for i, o in [(800, 100), (2400, 300), (3000, 3000), (500, 100), (3200, 600)]:
        usage = NormalizedProviderUsage(i, o, i, 0, 0)
        amount = estimate_cny_text_cost(usage, quote).amount_cny
        assert amount is not None
        total += Decimal(str(amount))
        points += debit("tokens_total", usage.total_tokens)
    assert (points, total) == (20, Decimal(expected))
