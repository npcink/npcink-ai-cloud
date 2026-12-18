from pathlib import Path

import pytest
from sqlalchemy import select

from app.adapters.providers.base import ProviderExecutionError
from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import (
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderCallRecord,
    ProviderConnection,
    RunRecord,
    ServiceSetting,
)
from app.domain.runtime.provider_budget import NativeTextBudgetAttempt, ProviderBudgetService
from app.domain.service_settings import ServiceSettingsAdminError, ServiceSettingsAdminService
from app.domain.web_search.service import SEARCH_ORIGINS, search_price
from tests.domain.test_native_provider_budget import native_request
from tests.domain.test_native_text_pricing import QUOTE

SETTING = "provider_account_spend_budget"
LIMITS = {"daily_cny": 1, "monthly_cny": 2}


def _setting(providers: dict) -> ServiceSetting:
    return ServiceSetting(
        setting_id=SETTING, setting_kind="runtime", enabled=True, status="ready",
        config_json={"providers": providers},
    )


@pytest.mark.parametrize(
    "patch",
    [
        {"unit": "USD/query"},
        {"unit": "CNY/page"},
        {"amount": False},
        {"amount": -1},
        {"amount": None},
        {"amount": 0.0000000001},
        {"provider_id": "deepseek"},
        {"base_url": "https://api.deepseek.com/v1"},
        {"extra": 1},
    ],
)
def test_query_quote_requires_exact_source_and_unit(patch: dict[str, object]) -> None:
    origin = SEARCH_ORIGINS["deepseek_search"]
    quote = {"provider_id": "deepseek_search", "unit": "CNY/query", "base_url": origin, "amount": 0}
    assert (
        search_price({"query_price_cny": quote}, "deepseek_search", "deepseek_search", origin) == 0
    )
    assert (
        search_price(
            {"query_price_cny": {**quote, **patch}}, "deepseek_search", "deepseek_search", origin
        )
        is None
    )
    assert (
        search_price(
            {"query_price_cny": quote, "cost_per_query": 0},
            "deepseek_search",
            "deepseek_search",
            origin,
        )
        is None
    )


def test_query_receipt_blocks_same_run_even_after_changing_source(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'query.sqlite3'}"
    init_schema(url)
    guard = ProviderBudgetService()
    run = RunRecord(run_id="retry", account_id="acct", site_id="site")
    with get_session(url) as session:
        session.add(_setting({"deepseek": LIMITS, "zhihu": LIMITS}))
        session.commit()
        for index, key in enumerate(("deepseek_search", "deepseek_search", "zhihu")):
            attempt = NativeTextBudgetAttempt(key, key, "cloud-managed", 0)
            if index == 0:
                guard.claim_native_query(
                    session=session,
                    run=run,
                    attempt=attempt,
                    amount=0,
                    endpoint=SEARCH_ORIGINS[key],
                    provider_ids=tuple(SEARCH_ORIGINS),
                )
                session.commit()
            else:
                with pytest.raises(ProviderExecutionError) as error:
                    guard.claim_native_query(
                        session=session,
                        run=run,
                        attempt=attempt,
                        amount=0,
                        endpoint=SEARCH_ORIGINS[key],
                        provider_ids=tuple(SEARCH_ORIGINS),
                    )
                assert error.value.error_code == "provider.budget_dispatch_replayed"
        assert len(list(session.scalars(select(ProviderBudgetClaim)))) == 2


@pytest.mark.parametrize(
    "extra",
    [
        {"source_url": "https://example.org/a"},
        {"intent": "source_extraction_preview"},
        {"source_type": "zhihu_research"},
        {"managed_source": "zhihu_hot_topics"},
        {"query": "字" * 128 + " "},
    ],
)
def test_automatic_plan_cannot_sanitize_unsupported_source_into_search(
    extra: dict[str, str],
) -> None:
    from app.domain.web_search.auto_policy import build_automatic_web_search_plan
    from app.domain.web_search.contracts import WebSearchContractViolation, resolve_search_source

    plan = build_automatic_web_search_plan(
        {"topic": "test", "search_policy": {"mode": "required", **extra}},
        ability_name="test",
    )
    assert plan is not None
    with pytest.raises(WebSearchContractViolation):
        resolve_search_source(plan.to_web_search_input())


@pytest.mark.parametrize("unit", ["CNY/query", "USD/page", "CNY/page"])
def test_page_quote_is_bound_to_fetch_only(unit: str) -> None:
    origin = SEARCH_ORIGINS["deepseek_search"]
    quote = {"provider_id": "deepseek_search", "unit": unit, "base_url": origin, "amount": 0}
    config = {"page_price_cny": quote}
    assert search_price(config, "deepseek_search", "deepseek_fetch", origin) == (
        0 if unit == "CNY/page" else None
    )
    assert search_price(config, "deepseek_search", "deepseek_search", origin) is None
    assert (
        search_price({**config, "cost_per_page": 0}, "deepseek_search", "deepseek_fetch", origin)
        is None
    )


@pytest.mark.parametrize("cap", ["daily_cny", "monthly_cny"])
def test_text_search_and_fetch_share_occupancy_not_dispatch(tmp_path: Path, cap: str) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'account.db'}"
    init_schema(url)
    guard = ProviderBudgetService()
    with get_session(url) as session:
        session.add(_setting({"deepseek": {**LIMITS, cap: 0.1}, "deepseek_search": LIMITS}))
        session.commit()

        def text(run_id: str):
            run, request = native_request(run_id, quote={
                **QUOTE, "price_input": 0, "price_output": 50_000, "price_cache_read": 0,
            })
            run.policy_json["routing_candidates"][0]["provider_id"] = "deepseek"
            return guard.claim_native_text(
                session=session, run=run, request=request, provider_id="deepseek",
            )

        def query(run_id: str, source: str, amount: float):
            return guard.claim_native_query(
                session=session, run=RunRecord(run_id=run_id, account_id="acct", site_id="site"),
                attempt=NativeTextBudgetAttempt("deepseek_search", source, "cloud-managed", 0),
                unit="page" if source == "deepseek_fetch" else "query",
                endpoint=SEARCH_ORIGINS["deepseek_search"], amount=amount,
                provider_ids=tuple(SEARCH_ORIGINS),
            )

        assert text("text").estimated_cost_cny == 0.05
        for source, amount in (("deepseek_search", 0.02), ("deepseek_fetch", 0.03)):
            settle = query(source, source, amount)
            session.commit()
            with settle(True) as proof:
                call = ProviderCallRecord(
                    run_id=source, provider_id="deepseek", model_id=source,
                    instance_id="cloud-managed", retry_count=0, tokens_in=0, tokens_out=0,
                )
                with pytest.raises(ValueError, match="original unused settlement"):
                    proof.consume(session, call)
                call.provider_id = "deepseek_search"
                assert proof.consume(session, call).amount_cny == amount
            session.commit()
        for source in ("deepseek_fetch", "deepseek_search"):
            with pytest.raises(ProviderExecutionError) as error:
                query("deepseek_fetch", source, 0)
            assert error.value.error_code == "provider.budget_dispatch_replayed"
            with pytest.raises(ProviderExecutionError) as error:
                query("fresh", source, 1e-9)
            assert error.value.error_code == "provider.budget_exceeded"
        with pytest.raises(ProviderExecutionError) as error:
            text("more-text")
        assert error.value.error_code == "provider.budget_exceeded"
        counters = list(session.scalars(select(ProviderBudgetCounter)))
        assert len(counters) == 2
        assert all(c.provider_id == "deepseek" and c.reserved_cost == 0.1 for c in counters)
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 6
        assert sum(c.provider_id == "deepseek_search" for c in claims) == 4
        view = guard.admin_projection(session=session)
        assert view["configured_provider_count"] == 1
        assert [item["provider_id"] for item in view["items"]] == ["deepseek"] * 2


def test_search_requires_explicit_deepseek_account_budget(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'settings.db'}"
    init_schema(url)
    admin = ServiceSettingsAdminService(url, Settings(_env_file=None, environment="test"))
    with get_session(url) as session:
        session.add(ProviderConnection(
            connection_id="deepseek", provider_type="openai_compatible", display_name="DeepSeek",
        ))
        session.commit()
    with pytest.raises(ServiceSettingsAdminError) as rejected:
        admin.save_provider_account_spend_budget({
            "expected_revision": None, "providers": [{"provider_id": "deepseek_search", **LIMITS}],
        })
    assert rejected.value.error_code == "service_settings.provider_budget_provider_invalid"
    saved = admin.save_provider_account_spend_budget({
        "expected_revision": None, "providers": [{"provider_id": "deepseek", **LIMITS}],
    })
    assert [item["provider_id"] for item in saved["config"]["providers"]] == ["deepseek"]
    with get_session(url) as session:
        guard = ProviderBudgetService()
        policies, _ = guard.native_limits(session, ("deepseek", "deepseek_search"))
        assert policies["deepseek"] == policies["deepseek_search"]
        row = session.get_one(ServiceSetting, SETTING)
        row.config_json = {"providers": {"deepseek_search": LIMITS}}
        with pytest.raises(ProviderExecutionError) as error:
            guard.native_limits(session, ("deepseek_search",))
        assert error.value.error_code == "provider.budget_configuration_missing"
