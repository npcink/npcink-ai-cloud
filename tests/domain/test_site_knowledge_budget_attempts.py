from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.adapters.providers.base import ProviderExecutionRequest, ProviderExecutionResult
from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import ProviderBudgetClaim, RunRecord, ServiceSetting
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
    ProviderBudgetService,
)
from app.domain.site_knowledge.backends import SiteKnowledgeBackendError
from app.domain.site_knowledge.service import SiteKnowledgeService


class FakeEmbeddingProvider:
    def __init__(self) -> None:
        self.requests: list[ProviderExecutionRequest] = []

    def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
        self.requests.append(request)
        return ProviderExecutionResult(
            output={"embedding": [1.0, 0.0]},
            latency_ms=1,
            tokens_in=2,
            tokens_out=0,
            cost=0.01,
        )


def _settings(database_url: str) -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        database_url=database_url,
        site_knowledge_embedding_provider="openai",
        site_knowledge_embedding_model="test-embedding-model",
        openai_api_key="local-test-key",
        site_knowledge_embedding_dimensions=2,
    )


def _run(run_id: str) -> RunRecord:
    return RunRecord(
        run_id=run_id,
        site_id="site_alpha",
        account_id="account_alpha",
        ability_name="site_knowledge/search",
        profile_id="site-knowledge.managed",
        execution_kind="embedding",
        policy_json={},
    )


def _budget_setting(*, daily: float, monthly: float) -> ServiceSetting:
    return ServiceSetting(
        setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
        setting_kind="runtime",
        enabled=True,
        status="ready",
        config_json={
            "providers": {
                "openai": {
                    "daily_usd": daily,
                    "monthly_usd": monthly,
                }
            },
            "conservative_unpriced_cost_usd": 0.01,
        },
    )


def test_site_knowledge_embeddings_use_distinct_attempts_and_replay_stops_dispatch(
    tmp_path: Path,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'site-knowledge-budget-attempts.sqlite3'}"
    init_schema(database_url)
    provider = FakeEmbeddingProvider()
    run_id = "r" * 191

    with get_session(database_url) as session:
        session.add(_budget_setting(daily=0.03, monthly=0.03))
        session.flush()
        service = SiteKnowledgeService(
            session,
            settings=_settings(database_url),
            providers={"openai": provider},
            budget_guard=ProviderBudgetService(),
            budget_run=_run(run_id),
        )
        service._embed_text_with_provider(
            "first", site_id="site_alpha", run_id=run_id, ability_name="site_knowledge/search"
        )
        service._embed_text_with_provider(
            "second", site_id="site_alpha", run_id=run_id, ability_name="site_knowledge/search"
        )
        assert provider.requests[0].budget_attempt_id == ""
        assert provider.requests[1].budget_attempt_id.startswith("sk-embedding-")
        assert len(provider.requests[1].budget_attempt_id) < 64
        claims = session.scalars(select(ProviderBudgetClaim)).all()
        assert len(claims) == 4
        assert len({claim.dispatch_key for claim in claims}) == 4
        assert all(len(claim.dispatch_key) <= 255 for claim in claims)
        session.commit()

    replay_provider = FakeEmbeddingProvider()
    with get_session(database_url) as session:
        replay_service = SiteKnowledgeService(
            session,
            settings=_settings(database_url),
            providers={"openai": replay_provider},
            budget_guard=ProviderBudgetService(),
            budget_run=_run(run_id),
        )
        with pytest.raises(SiteKnowledgeBackendError) as error:
            replay_service._embed_text_with_provider(
                "replay", site_id="site_alpha", run_id=run_id,
                ability_name="site_knowledge/search",
            )
        assert error.value.error_code == "site_knowledge.embedding_budget_replayed"
        assert replay_provider.requests == []


def test_site_knowledge_embedding_budget_rejects_second_attempt_before_provider(
    tmp_path: Path,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'site-knowledge-budget-cap.sqlite3'}"
    init_schema(database_url)
    provider = FakeEmbeddingProvider()

    with get_session(database_url) as session:
        session.add(_budget_setting(daily=0.015, monthly=0.015))
        session.flush()
        service = SiteKnowledgeService(
            session,
            settings=_settings(database_url),
            providers={"openai": provider},
            budget_guard=ProviderBudgetService(),
            budget_run=_run("site-knowledge-budget-cap"),
        )
        service._embed_text_with_provider(
            "first", site_id="site_alpha", run_id="site-knowledge-budget-cap",
            ability_name="site_knowledge/search",
        )
        with pytest.raises(SiteKnowledgeBackendError) as error:
            service._embed_text_with_provider(
                "second", site_id="site_alpha", run_id="site-knowledge-budget-cap",
                ability_name="site_knowledge/search",
            )
        assert error.value.error_code == "provider.budget_exceeded"
        assert len(provider.requests) == 1
        assert len(session.scalars(select(ProviderBudgetClaim)).all()) == 2
