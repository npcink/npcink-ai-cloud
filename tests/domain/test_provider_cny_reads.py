from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import delete, select

from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.adapters.repositories.stats_repository import StatsRepository
from app.core.db import get_session, init_schema
from app.core.models import AccountSubscription, ProviderCallRecord, RunRecord, UsageMeterEvent
from app.domain.catalog.pricing import CnyTextCostEstimate
from app.domain.commercial.service import CommercialService
from app.domain.usage.service import UsageService
from tests.conftest import seed_site_auth
from tests.domain.test_native_call_metering import COMMAND, RUN_ID, _record
from tests.domain.test_provider_budget_postgres import (  # noqa: F401 (fixture registration)
    disposable_pg,
    disposable_pg_schema,
)
from tests.domain.test_runtime_provider_execution import create_run

READ_NOW = datetime(2026, 12, 16, 12, tzinfo=UTC)


def seed_read_costs(database_url: str, now: datetime = READ_NOW) -> dict[str, int]:
    """Use the real ledger writer; only the old absent snapshot is synthesized."""
    seed_site_auth(database_url, site_id="site_alpha", scopes=["stats:read"])
    commercial = CommercialService(database_url)
    ids: dict[str, int] = {}
    with get_session(database_url) as session:
        run = create_run(RuntimeRepository(session), run_id=RUN_ID)
        run.started_at = now - timedelta(minutes=10)
        subscription = session.scalars(select(AccountSubscription)).one()
        subscription.current_period_start_at = now - timedelta(days=1)
        subscription.current_period_end_at = now + timedelta(days=20)
        run.account_id = subscription.account_id
        run.subscription_id = subscription.subscription_id
        run.plan_version_id = subscription.plan_version_id
        for i, (name, amount, usd) in enumerate([
            ("native", 0.001820, 0), ("zero", 0.0, 0), ("unknown", None, 0),
            ("historic", None, 0.000273), ("micro", 0.00000004, 0), ("missing", None, 0.000100),
        ]):
            estimate = (None if usd else CnyTextCostEstimate(
                amount, "usage_missing" if amount is None else "cache_rates",
            ))
            call = _record(session, commercial, replace(
                COMMAND, cost=usd, native_text_cost=estimate, retry_count=i,
                error_code="provider.timeout" if name == "native" else None,
            ))
            call.created_at = now - timedelta(minutes=4, seconds=i)
            ids[name] = call.id
        session.flush()
        session.execute(delete(UsageMeterEvent).where(
            UsageMeterEvent.provider_call_id == ids["missing"],
            UsageMeterEvent.meter_key == "cost_cny",
        ))
        # Historical duplicate and conflicting-unit row must not become estimates.
        for name, currency in (("native", "CNY"), ("unknown", "USD")):
            session.add(UsageMeterEvent(
                site_id=run.site_id, account_id=run.account_id, subscription_id=run.subscription_id,
                run_id=run.run_id, provider_call_id=ids[name], event_kind="provider_call",
                meter_key="cost_cny", quantity=19.0, currency=currency,
                dedupe_key=f"historical-fixture:{name}", created_at=now - timedelta(minutes=3),
            ))
        for event in session.scalars(select(UsageMeterEvent)):
            event.created_at = now - timedelta(minutes=3)
            if event.provider_call_id == ids["historic"] and event.meter_key == "cost_cny":
                event.run_id = None  # valid old call ID + site, no explicit run contradiction
        session.commit()
    return ids


def test_ledger_cny_known_unknown_and_legacy_missing_survive_call_cleanup(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'cost-read-ledger.db'}"
    init_schema(url)
    seed_read_costs(url)
    commercial = CommercialService(url)
    with get_session(url) as session:
        session.execute(delete(ProviderCallRecord))
        session.execute(delete(RunRecord))
        session.commit()
        totals = commercial._aggregate_accounting_costs(list(session.scalars(select(UsageMeterEvent))))
    assert totals["cost_cny"] == 0.00378604
    assert totals["cost_cny_known_count"] == 4
    assert totals["cost_cny_unknown_count"] == 2
    assert totals["cost_cny_snapshot_missing_count"] == 1
    assert totals["cost_usd"] == 0.000373


def test_stats_and_usage_service_use_cny_evidence_without_multiplying_usage(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'cost-read-stats.db'}"
    init_schema(url)
    seed_read_costs(url)
    with get_session(url) as session:
        metrics = StatsRepository(session).aggregate_provider_calls_window(
            start_at=READ_NOW - timedelta(hours=1), end_at=READ_NOW, site_id="site_alpha",
        )
    assert (metrics["calls_total"], metrics["success_total"], metrics["tokens_in_total"]) == (6, 5, 6000)
    assert metrics["cost_total"] == 0.000373  # legacy USD, not a relabel of new spend
    assert metrics["provider_cost_cny"] == {
        "amount": 0.00378604, "status": "partial", "known_count": 4, "unknown_count": 2,
        "legacy_missing_snapshot_count": 1,
    }
    window = UsageService(url, now_factory=lambda: READ_NOW).get_usage_summary(
        site_id="site_alpha",
    )["windows"]["rolling_24h"]
    assert window["provider_cost_cny"] == metrics["provider_cost_cny"]
    assert window["provider_calls_total"] == 6 and window["cost_total"] == 0.000373


@pytest.mark.parametrize("backend", ["sqlite", "postgres"])
def test_cny_snapshot_rejects_conflicting_run_and_site_but_keeps_historical_evidence(
    tmp_path: Path, request: pytest.FixtureRequest, backend: str,
) -> None:
    if backend == "postgres":
        url = request.getfixturevalue("disposable_pg")
    else:
        url = f"sqlite+pysqlite:///{tmp_path / 'cost-read-owner.db'}"
        init_schema(url)
    ids = seed_read_costs(url)
    seed_site_auth(url, site_id="site_other", key_id="key_site_other")
    with get_session(url) as session:
        for site, run, amount in (
            ("site_alpha", "wrong-run", 5.0),
            ("site_other", RUN_ID, 9.0),
        ):
            session.add(UsageMeterEvent(
                site_id=site, run_id=run, provider_call_id=ids["unknown"],
                event_kind="provider_call", meter_key="cost_cny", quantity=amount,
                currency="CNY", dedupe_key=f"wrong-scope:{site}",
            ))
        session.commit()
        stats = StatsRepository(session)
        for site in (None, "site_alpha"):
            result = stats.aggregate_provider_calls_window(
                start_at=READ_NOW - timedelta(hours=1), end_at=READ_NOW, site_id=site,
            )
            assert result["calls_total"] == 6
            assert result["provider_cost_cny"] == {
                "amount": 0.00378604, "status": "partial", "known_count": 4, "unknown_count": 2,
                "legacy_missing_snapshot_count": 1,
            }
        ledger = list(session.scalars(select(UsageMeterEvent)))
        assert CommercialService(url)._aggregate_accounting_costs(ledger)["cost_cny"] == 0.00378604
        result = stats.aggregate_provider_calls_window(
            start_at=READ_NOW - timedelta(hours=1), end_at=READ_NOW, site_id="site_other",
        )
        assert result["calls_total"] == 0
        assert result["provider_cost_cny"]["status"] == "no_samples"  # type: ignore[index]
