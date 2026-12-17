from datetime import UTC, datetime

import pytest

from app.core.models import ProviderCallRecord
from app.domain.provider_resources import _provider_model_health_row


@pytest.mark.parametrize(
    "cost,ticks,amount,legacy_missing",
    [
        (0, None, None, 0),
        (0.01, None, None, 1),
        (0, 0, 0.0, 0),
        (0, 40, 4e-8, 0),
        (2, 1_000_000_001, 1.000000001, 0),
    ],
)
def test_health_cost_completeness_and_small_amounts(
    cost: float, ticks: int | None, amount: float | None, legacy_missing: int,
) -> None:
    record = ProviderCallRecord(
        id=1,
        run_id="test",
        provider_id="local",
        model_id="model",
        instance_id="instance",
        region="local",
        latency_ms=1,
        cost=cost,
        created_at=datetime.now(UTC),
    )
    row = _provider_model_health_row(
        "local", "model", [record], recent_call_limit=200, cny_ticks={1: ticks}
    )
    assert row["provider_cost_cny"] == {
        "amount": amount, "status": "complete" if ticks is not None else "unknown",
        "known_count": int(ticks is not None), "unknown_count": int(ticks is None),
        "legacy_missing_snapshot_count": legacy_missing,
    }
    assert not {"cost", "cost_currency", "cost_known", "unpriced_call_count"} & row.keys()
