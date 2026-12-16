from pathlib import Path

import pytest
from sqlalchemy import select

from app.adapters.providers.base import ProviderExecutionError
from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import ProviderBudgetClaim, RunRecord
from app.domain.runtime.provider_budget import NativeTextBudgetAttempt, ProviderBudgetService
from app.domain.web_search.service import SEARCH_ORIGINS, search_price
from tests.api.web_search_support import seed_search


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
    seed_search(Settings(_env_file=None, environment="test", database_url=url))
    guard = ProviderBudgetService()
    run = RunRecord(run_id="retry", account_id="acct", site_id="site")
    with get_session(url) as session:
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
