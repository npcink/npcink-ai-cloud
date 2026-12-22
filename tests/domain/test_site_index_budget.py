from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier

import pytest
from sqlalchemy import select

from app.adapters.providers.base import ProviderExecutionError
from app.core.db import get_session, init_schema
from app.core.models import AccountSubscription, PlanVersion, ProviderBudgetClaim, RunRecord, Site
from app.domain.runtime.provider_budget import ProviderBudgetService
from app.domain.site_knowledge.contracts import SITE_KNOWLEDGE_SYNC_ABILITY
from app.domain.site_knowledge.index_budget import INDEX_INTENT
from tests.domain.test_native_call_metering import RUN_ID, seed_metering_run
from tests.domain.test_provider_budget_postgres import disposable_pg_schema as disposable_pg_schema


@pytest.fixture(params=["sqlite", "postgresql"])
def budget_db(request, tmp_path):
    url = (
        f"sqlite+pysqlite:///{tmp_path}/limits.db"
        if request.param == "sqlite"
        else request.getfixturevalue("disposable_pg_schema")
    )
    init_schema(url)
    seed_metering_run(url)
    with get_session(url) as s:
        run = s.get(RunRecord, RUN_ID)
        run.ability_name = SITE_KNOWLEDGE_SYNC_ABILITY
        s.add(Site(site_id="other", account_id=run.account_id, name="other"))
        s.commit()
    return url


def reserve(url, key, amount, *, intent="initial", site="site_alpha", now=None, barrier=None):
    with get_session(url) as s:
        run = s.get(RunRecord, RUN_ID)
        s.expunge(run)
        run.site_id = site
        run.policy_json = {INDEX_INTENT: intent}
        if barrier:
            barrier.wait(10)
        guard = ProviderBudgetService(now_factory=lambda: now or datetime.now(UTC))
        guard._reserve_new_dispatch(
            session=s,
            run=run,
            dispatch_key=key,
            provider_id="siliconflow",
            account_class="test",
            daily_limit=Decimal(150),
            monthly_limit=Decimal(500),
            estimated_cost=Decimal(amount),
            warning_ratio=0.9,
        )
        s.commit()


def test_lifetime_and_explicit_monthly_remainder(budget_db):
    url = budget_db
    reserve(url, "seed", "2.60")
    reserve(url, "change", ".12", intent="incremental")
    reserve(url, "rest", ".40", intent="manual")
    with pytest.raises(ProviderExecutionError, match="Initial"):
        reserve(url, "automatic", ".01")
    reserve(url, "more", ".18", intent="manual")
    with pytest.raises(ProviderExecutionError, match="Monthly"):
        reserve(url, "extra", ".000000001", intent="manual")
    later = datetime.now(UTC) + timedelta(days=65)
    with get_session(url) as s:
        sub = s.scalar(select(AccountSubscription))
        sub.current_period_start_at = later - timedelta(days=2)
        sub.current_period_end_at = later + timedelta(days=28)
        s.commit()
    with pytest.raises(ProviderExecutionError, match="Initial"):
        reserve(url, "after", ".01", now=later)
    reserve(url, "next", ".30", intent="incremental", now=later)
    with get_session(url) as s:
        rows = s.scalars(
            select(ProviderBudgetClaim).where(ProviderBudgetClaim.index_site_id.is_not(None))
        ).all()
        assert len(rows) == 5 and all(r.period_kind == "day" for r in rows)


def test_last_seat_serializes_and_upgrade_only_adds_difference(budget_db):
    url = budget_db
    barrier = Barrier(2)

    def attempt(site):
        try:
            reserve(url, site, "1", site=site, barrier=barrier)
        except ProviderExecutionError as e:
            assert "Initial" in str(e)
            return False
        return True

    sites = ["site_alpha", "other"]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(attempt, sites))
    assert sorted(results) == [False, True]
    with get_session(url) as s:
        version = s.get(PlanVersion, s.get(RunRecord, RUN_ID).plan_version_id)
        version.metadata_json = {**version.metadata_json, "tier_id": "plus"}
        s.commit()
    reserve(url, "upgrade", "1", site=sites[results.index(False)])


def test_unknown_retains_bound_known_settles_and_platform_caps(budget_db, monkeypatch):
    from app.domain.site_knowledge import index_budget

    url = budget_db
    reserve(url, "one", "2")
    with pytest.raises(ProviderExecutionError, match="Initial"):
        reserve(url, "uncertain", "1.01")
    with get_session(url) as s:
        day = s.scalar(
            select(ProviderBudgetClaim).where(ProviderBudgetClaim.index_bucket == "initial")
        )
        day.actual_cost = 0.1
        s.commit()
    monkeypatch.setattr(index_budget, "PLATFORM_DAY", Decimal(".15"))
    with pytest.raises(ProviderExecutionError, match="Platform"):
        reserve(url, "day", ".06")
    monkeypatch.setattr(index_budget, "PLATFORM_DAY", Decimal("15"))
    monkeypatch.setattr(index_budget, "PLATFORM_MONTH", Decimal(".16"))
    with pytest.raises(ProviderExecutionError, match="Platform"):
        reserve(url, "month", ".07")
    reserve(url, "fit", ".06")
