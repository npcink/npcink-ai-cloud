from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.db import get_session, init_schema
from app.core.models import RunRecord
from app.domain.commercial.service import CommercialService
from tests.domain.test_native_call_metering import RUN_ID, seed_metering_run
from tests.domain.test_provider_budget_postgres import (  # noqa: F401 (fixture registration)
    disposable_pg,
    disposable_pg_schema,
)
from tests.domain.test_provider_cny_reads import add_historical_cny_call
from tests.domain.test_runtime_provider_execution import create_run


@pytest.mark.parametrize("database", ["sqlite", "postgres"])
def test_plan_shadow_cues_compare_only_owned_cny_before_family_truncation(
    database: str, tmp_path: Path, request: pytest.FixtureRequest,
) -> None:
    if database == "postgres":
        url = request.getfixturevalue("disposable_pg")
    else:
        url = f"sqlite+pysqlite:///{tmp_path / 'shadow-cost.db'}"
        init_schema(url)
    now = datetime.now(UTC)
    seed_metering_run(url)
    commercial = CommercialService(url, now_factory=lambda: now)

    def add(family: str, suffix: str, *, usd: float = 0, cny: float | None = None):
        with get_session(url) as session:
            repo = RuntimeRepository(session)
            owner = session.get(RunRecord, RUN_ID)
            run = create_run(repo, run_id=f"shadow-{suffix}")
            run.account_id, run.subscription_id, run.plan_version_id = (
                owner.account_id, owner.subscription_id, owner.plan_version_id,
            )
            run.started_at = now - timedelta(minutes=5)
            run.ability_name = f"fixture/{family}-{suffix}"
            run.ability_family = family
            call = add_historical_cny_call(session, run, amount=cny, legacy_usd=usd)
            call.created_at = now - timedelta(minutes=1)
            session.commit()

    def costs_at(limit: float):
        budgets = {"max_cost_cny_per_period": limit}
        return {
            cue["code"]: cue for cue in commercial._build_plan_package_fit_cues(
                tier_summary={"budgets_template": budgets}, latest_version={"budgets": budgets},
            )
        }

    over = "package_fit.shadow_cost_over_budget"
    headroom = "package_fit.shadow_cost_headroom_high"
    incomplete = "package_fit.shadow_cost_evidence_incomplete"
    empty = costs_at(100)
    assert headroom not in empty
    assert "cost_currency" not in empty["package_fit.within_band"]
    add("historical", "small", usd=0.000273, cny=0.001966)
    old = commercial.get_commercial_shadow_pricing_summary(site_id="site_alpha", limit=1)
    rows = [old["totals"], *old["top_abilities"], *old["top_families"], *old["attention_items"]]
    for row in rows:
        assert not {"provider_cost", "margin_delta", "_legacy_rank"}.intersection(row)
    assert old["totals"]["provider_cost_cny"]["amount"] == 0.001966
    assert costs_at(0.0019)[over]["cost_currency"] == "CNY"
    assert headroom not in costs_at(0.0019)
    assert costs_at(1)[headroom]["cost_currency"] == "CNY"
    add("text", "small-native", cny=0.001820)
    assert over in costs_at(0.001)

    for index, (usd, cny) in enumerate([(1.0, 7.2), (0.9, 6.48), (0.8, 5.76), (0.7, 5.04)]):
        add(f"legacy-{index}", f"legacy-{index}", usd=usd, cny=cny)
    add("native", "first", cny=6.0)
    add("native", "second", cny=7.0)
    data = commercial.get_commercial_shadow_pricing_summary(window_days=30, limit=3)
    assert data["top_families"][0]["ability_family"] == "native"
    # Most active does not mean most expensive; keep the CNY comparison before truncation.
    for i in range(3):
        add("busy", f"busy-{i}", cny=0)
    data = commercial.get_commercial_shadow_pricing_summary(window_days=30, limit=1)
    assert [row["ability_family"] for row in data["top_families"]] == ["busy"]
    strongest = data["highest_cost_cny_family"]
    assert strongest["ability_family"] == "native"
    assert strongest["provider_cost_cny"]["amount"] == 13
    assert "`native`" in costs_at(10)[over]["detail"]
    assert headroom in costs_at(100)

    add("other-family", "unknown")
    partial = costs_at(100)
    assert partial[incomplete]["cost_currency"] == "CNY"
    assert headroom not in partial
    assert over in costs_at(10)  # known lower bound is over despite missing evidence
    assert over not in costs_at(13)
    add("native", "micro", cny=1e-9)
    assert over in costs_at(13)
