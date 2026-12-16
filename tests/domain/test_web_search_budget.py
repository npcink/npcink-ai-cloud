from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import ProviderBudgetClaim, ProviderBudgetCounter, RunRecord, ServiceSetting
from app.domain.runtime.provider_budget import ProviderBudgetService
from app.domain.web_search.contracts import WEB_SEARCH_ABILITY, WEB_SEARCH_CONTRACT
from app.domain.web_search.service import (
    WebSearchExecutionResult,
    WebSearchProviderError,
    WebSearchProviderUsage,
    WebSearchService,
    _build_provider,
)


class FakeSearchProvider:
    model_id = "web-search"
    instance_id = "cloud-managed"

    def __init__(self, *, cost: float = 0.001) -> None:
        self.calls = 0
        self.cost = cost

    @property
    def query_cost(self) -> float:
        return max(0.0, self.cost)

    def search(self, **_: object) -> WebSearchExecutionResult:
        self.calls += 1
        return WebSearchExecutionResult(
            result_json={
                "artifact_type": "web_search_results",
                "status": "ready",
                "results": [],
            },
            usage=WebSearchProviderUsage(
                provider_id="fake",
                model_id=self.model_id,
                instance_id=self.instance_id,
                region="test",
                latency_ms=1,
                cost=self.cost,
            ),
        )


def _input() -> dict[str, object]:
    return {
        "contract_version": WEB_SEARCH_CONTRACT,
        "query": "bounded query",
        "intent": "general_research",
        "write_posture": "suggestion_only",
    }


def _run() -> RunRecord:
    return RunRecord(
        run_id="run-web-search-budget",
        site_id="site-web-search-budget",
        account_id="account-web-search-budget",
        ability_name=WEB_SEARCH_ABILITY,
        profile_id="web-search.managed",
        execution_kind="web_search",
        policy_json={},
    )


def _service_setting(*, daily_usd: float, conservative_cost: float | None = None) -> ServiceSetting:
    config: dict[str, object] = {
        "providers": {
            "tavily": {
                "account_class": "paid",
                "daily_usd": daily_usd,
                "monthly_usd": daily_usd,
            }
        }
    }
    if conservative_cost is not None:
        config["conservative_unpriced_cost_usd"] = conservative_cost
    return ServiceSetting(
        setting_id="provider_account_spend_budget",
        setting_kind="runtime",
        enabled=True,
        status="ready",
        config_json=config,
    )


def test_web_search_budget_blocks_before_http_provider_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'web-search-budget-blocked.sqlite3'}"
    init_schema(database_url)
    provider = FakeSearchProvider()
    monkeypatch.setattr(
        "app.domain.web_search.service._build_provider",
        lambda settings, provider_id: provider,
    )
    with get_session(database_url) as session:
        session.add(_service_setting(daily_usd=0.000001))
        session.commit()

    with get_session(database_url) as session:
        with pytest.raises(WebSearchProviderError) as error:
            WebSearchService(
                Settings(
                    _env_file=None,
                    database_url=database_url,
                    web_search_provider="tavily",
                    web_search_tavily_api_key="test-key",
                )
            ).execute(
                site_id="site-web-search-budget",
                ability_name=WEB_SEARCH_ABILITY,
                contract_version=WEB_SEARCH_CONTRACT,
                input_payload=_input(),
                run_id="run-web-search-budget",
                budget_guard=ProviderBudgetService(),
                budget_session=session,
                budget_run=_run(),
            )
        assert error.value.error_code == "provider.budget_exceeded"
        assert provider.calls == 0
        assert list(session.scalars(select(ProviderBudgetClaim))) == []


def test_web_search_budget_reconciles_after_http_provider_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'web-search-budget-reconciled.sqlite3'}"
    init_schema(database_url)
    provider = FakeSearchProvider()
    monkeypatch.setattr(
        "app.domain.web_search.service._build_provider",
        lambda settings, provider_id: provider,
    )
    with get_session(database_url) as session:
        session.add(_service_setting(daily_usd=1.0))
        session.commit()

    with get_session(database_url) as session:
        result = WebSearchService(
            Settings(
                _env_file=None,
                database_url=database_url,
                web_search_provider="tavily",
                web_search_tavily_api_key="test-key",
            )
        ).execute(
            site_id="site-web-search-budget",
            ability_name=WEB_SEARCH_ABILITY,
            contract_version=WEB_SEARCH_CONTRACT,
            input_payload=_input(),
            run_id="run-web-search-budget",
            budget_guard=ProviderBudgetService(),
            budget_session=session,
            budget_run=_run(),
        )
        assert result.usage.cost == 0.001
        assert provider.calls == 1
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2
        assert {(claim.period_kind, claim.status, claim.actual_cost) for claim in claims} == {
            ("day", "reconciled", 0.001), ("month", "reconciled", 0.001),
        }
        counters = list(session.scalars(select(ProviderBudgetCounter)))
        assert len(counters) == 2
        assert all(round(float(counter.reserved_cost), 6) == 0.001 for counter in counters)


def test_web_search_budget_uses_distinct_run_ids_at_same_second_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'web-search-budget-distinct-runs.sqlite3'}"
    init_schema(database_url)
    provider = FakeSearchProvider(cost=0.01)
    monkeypatch.setattr(
        "app.domain.web_search.service._build_provider",
        lambda settings, provider_id: provider,
    )
    with get_session(database_url) as session:
        session.add(_service_setting(daily_usd=0.015, conservative_cost=0.01))
        session.commit()

    settings = Settings(
        _env_file=None,
        database_url=database_url,
        web_search_provider="tavily",
        web_search_tavily_api_key="test-key",
    )
    with get_session(database_url) as session:
        service = WebSearchService(settings)
        first = service.execute(
            site_id="site-web-search-budget",
            ability_name=WEB_SEARCH_ABILITY,
            contract_version=WEB_SEARCH_CONTRACT,
            input_payload=_input(),
            run_id="run-web-search-budget-first",
            budget_guard=ProviderBudgetService(),
            budget_session=session,
            budget_run=_run(),
        )
        assert first.usage.cost == 0.01
        with pytest.raises(WebSearchProviderError, match="budget") as error:
            service.execute(
                site_id="site-web-search-budget",
                ability_name=WEB_SEARCH_ABILITY,
                contract_version=WEB_SEARCH_CONTRACT,
                input_payload=_input(),
                run_id="run-web-search-budget-second",
                budget_guard=ProviderBudgetService(),
                budget_session=session,
                budget_run=RunRecord(
                    run_id="run-web-search-budget-second",
                    site_id="site-web-search-budget",
                    account_id="account-web-search-budget",
                    ability_name=WEB_SEARCH_ABILITY,
                    profile_id="web-search.managed",
                    execution_kind="web_search",
                    policy_json={},
                ),
            )
        assert error.value.error_code == "provider.budget_exceeded"
        assert provider.calls == 1
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2
        assert {(claim.period_kind, claim.run_id) for claim in claims} == {
            ("day", _run().run_id), ("month", _run().run_id),
        }


def test_replayed_web_search_does_not_dispatch_or_switch_auto_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'web-search-budget-replay.sqlite3'}"
    init_schema(database_url)
    providers = {name: FakeSearchProvider() for name in ("tavily", "bocha")}
    monkeypatch.setattr("app.domain.web_search.service._build_provider",
                        lambda settings, provider_id: providers[provider_id])
    with get_session(database_url) as session:
        setting = _service_setting(daily_usd=1)
        setting.config_json = {**setting.config_json, "require_provider_configuration": False}
        session.add(setting)
        session.commit()
        service = WebSearchService(Settings(
            _env_file=None, database_url=database_url, web_search_provider="auto",
            web_search_tavily_api_key="fake", web_search_bocha_api_key="fake",
        ))
        run = _run()
        kwargs = dict(site_id=run.site_id, ability_name=WEB_SEARCH_ABILITY,
                      contract_version=WEB_SEARCH_CONTRACT, input_payload=_input(), run_id=run.run_id,
                      budget_guard=ProviderBudgetService(), budget_session=session, budget_run=run)
        service.execute(**kwargs)
        session.commit()
        before = {row.claim_id for row in session.scalars(select(ProviderBudgetClaim))}
        assert len(before) == 2
        with pytest.raises(WebSearchProviderError) as error:
            service.execute(**kwargs)
        assert error.value.error_code == "provider.budget_dispatch_replayed"
        assert error.value.usage is None
        session.commit()
        assert [provider.calls for provider in providers.values()] == [1, 0]
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert {row.claim_id for row in claims} == before
        assert {(row.period_kind, row.status, row.actual_cost) for row in claims} == {
            ("day", "reconciled", 0.001), ("month", "reconciled", 0.001),
        }


def test_managed_search_usage_keeps_provider_specific_prices_and_models() -> None:
    settings = Settings(
        _env_file=None,
        web_search_tavily_cost_per_query=0.01,
        web_search_anysearch_cost_per_query=0.02,
        web_search_bocha_cost_per_query=0.03,
        web_search_doubao_cost_per_query=0.04,
        web_search_apify_cost_per_query=0.05,
        web_search_zhihu_cost_per_query=0.06,
    )
    for name, model, price in (
        ("tavily", "web-search", 0.01),
        ("anysearch", "web-search", 0.02),
        ("bocha", "web-search", 0.03),
        ("doubao_search", "custom-web-search", 0.04),
        ("apify", "web-search", 0.05),
        ("zhihu", "zhihu-openapi-content", 0.06),
    ):
        usage = _build_provider(settings, name)._usage(0, error_code="provider.timeout")
        assert (usage.provider_id, usage.model_id, usage.cost) == (name, model, price)
        assert usage.error_code == "provider.timeout"


def test_web_search_budget_uses_provider_query_fee_as_minimum_reservation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'web-search-budget-query-fee.sqlite3'}"
    init_schema(database_url)
    provider = FakeSearchProvider(cost=0.03)
    monkeypatch.setattr(
        "app.domain.web_search.service._build_provider",
        lambda settings, provider_id: provider,
    )
    with get_session(database_url) as session:
        session.add(_service_setting(daily_usd=0.015, conservative_cost=0.01))
        session.commit()
    with get_session(database_url) as session:
        with pytest.raises(WebSearchProviderError, match="budget") as error:
            WebSearchService(Settings(
                _env_file=None, database_url=database_url,
                web_search_provider="tavily", web_search_tavily_api_key="test-key",
            )).execute(
                site_id="site-web-search-budget",
                ability_name=WEB_SEARCH_ABILITY,
                contract_version=WEB_SEARCH_CONTRACT,
                input_payload=_input(),
                run_id="run-web-search-budget-query-fee",
                budget_guard=ProviderBudgetService(),
                budget_session=session,
                budget_run=_run(),
            )
        assert error.value.error_code == "provider.budget_exceeded"
        assert provider.calls == 0
        assert not list(session.scalars(select(ProviderBudgetClaim)))
        assert not list(session.scalars(select(ProviderBudgetCounter)))



@pytest.mark.parametrize("failed", [False, True])
def test_web_search_zero_query_fee_keeps_existing_unpriced_floor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failed: bool,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'web-search-budget-zero-floor.sqlite3'}"
    init_schema(database_url)
    class UnpricedProvider(FakeSearchProvider):
        def search(self, **kwargs: object) -> WebSearchExecutionResult:
            result = super().search(**kwargs)
            if failed:
                raise WebSearchProviderError("web_search.tavily_http_error", "offline", usage=result.usage)
            return result

    provider = UnpricedProvider(cost=0.0)
    monkeypatch.setattr(
        "app.domain.web_search.service._build_provider",
        lambda settings, provider_id: provider,
    )
    with get_session(database_url) as session:
        session.add(_service_setting(daily_usd=0.015, conservative_cost=0.01))
        session.commit()
        settings = Settings(_env_file=None, database_url=database_url,
                            web_search_provider="tavily", web_search_tavily_api_key="test-key")
        service = WebSearchService(settings)
        def perform(run: RunRecord) -> WebSearchExecutionResult:
            return service.execute(
                site_id=run.site_id, ability_name=WEB_SEARCH_ABILITY,
                contract_version=WEB_SEARCH_CONTRACT, input_payload=_input(),
                run_id=run.run_id, budget_guard=ProviderBudgetService(),
                budget_session=session, budget_run=run,
            )

        if failed:
            with pytest.raises(WebSearchProviderError, match="offline") as first_error:
                perform(_run())
            assert first_error.value.usage is not None and first_error.value.usage.cost == 0.0
        else:
            assert perform(_run()).usage.cost == 0.0
        session.commit()
        before = {claim.claim_id for claim in session.scalars(select(ProviderBudgetClaim))}
        with pytest.raises(WebSearchProviderError) as replay:
            perform(_run())
        assert replay.value.error_code == "provider.budget_dispatch_replayed"
        assert replay.value.usage is None
        with pytest.raises(WebSearchProviderError, match="budget"):
            next_run = _run()
            next_run.run_id += "-second"
            perform(next_run)
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2
        assert {claim.claim_id for claim in claims} == before
        assert {(claim.period_kind, claim.status, claim.actual_cost) for claim in claims} == {
            ("day", "reconciled", 0.01), ("month", "reconciled", 0.01),
        }
        assert provider.calls == 1
