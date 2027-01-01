"""Reproduce the illustrative workloads in docs/engineering/credit-cost.md."""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.adapters.providers.compatibility import NormalizedProviderUsage
from app.domain.catalog.pricing import estimate_cny_text_cost
from app.domain.commercial.credits import usage_meter_credit_component
from tests.domain.test_native_text_pricing import QUOTE


def debit(key: str, quantity: int, kind: str = "text") -> Decimal:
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
    assert isinstance(value, (int, float))
    return Decimal(str(value))


@pytest.mark.parametrize(
    ("runs", "calls", "points", "capacity", "yuan"),
    [
        pytest.param(1, [(800, 100)], 1.9, 52, "0.002400", id="title"),
        pytest.param(1, [(2400, 300)], 3.7, 27, "0.007200", id="summary"),
        pytest.param(1, [(3000, 3000)], 7, 14, "0.030000", id="translation"),
        pytest.param(2, [(500, 100), (3200, 600)], 6.4, 15, "0.013000", id="ask"),
        pytest.param(1, [(800, 100), (800, 100)], 2.8, 35, "0.004800", id="two-billable-calls"),
        pytest.param(1, [(900, 100)], 2, 50, "0.002600", id="exact-thousand"),
        pytest.param(1, [(450, 50), (450, 50)], 2, 50, "0.002600", id="split"),
        pytest.param(1, [(900, 101)], 2.01, 49, "0.002608", id="over-thousand"),
    ],
)
def test_text_workload(
    runs: int,
    calls: list[tuple[int, int]],
    points: float,
    capacity: int,
    yuan: str,
) -> None:
    total, cost = text_workload(runs, calls)
    assert (total, 100 // total, cost) == (Decimal(str(points)), capacity, Decimal(yuan))


def text_workload(runs: int, calls: list[tuple[int, int]]) -> tuple[Decimal, Decimal]:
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
        pytest.param(TITLE, 1.9, "0.0024", (157, 263, 421), id="title"),
        pytest.param(SUMMARY, 3.7, "0.0072", (81, 135, 216), id="summary"),
        pytest.param(ASK, 6.4, "0.0130", (46, 78, 125), id="ask"),
        pytest.param(TITLE + SUMMARY, 5.6, "0.0096", (53, 89, 142), id="editor"),
        pytest.param(TITLE + SUMMARY + ASK, 12, "0.0226", (25, 41, 66), id="editor-ask"),
        pytest.param(
            [(8000, 100), (8000, 300), (500, 100), (8800, 600)],
            30.4, "0.0594", (9, 16, 26), id="long-context",
        ),
    ],
)
def test_free_and_bonus_capacity(
    calls: list[tuple[int, int]], points: float, yuan: str, capacities: tuple[int, int, int]
) -> None:
    # One accepted run per call. Combine balances before rounding down.
    total, cost = text_workload(len(calls), calls)
    assert (total, cost) == (Decimal(str(points)), Decimal(yuan))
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
        (13, 68, 1.30, "0.40750"),  # Kimi K3.1 Pro, base tokens only
    ],
)
def test_public_price_sensitivity_20270101(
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
    assert (points, total) == (19, Decimal(expected))
