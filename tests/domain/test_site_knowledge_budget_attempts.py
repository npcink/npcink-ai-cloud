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
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=database_url,
        site_knowledge_embedding_model="test-embedding-model",
        site_knowledge_embedding_dimensions=2,
    )
    settings.site_knowledge_embedding_provider = "fixture"
    return settings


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
                "fixture": {
                    "daily_usd": daily,
                    "monthly_usd": monthly,
                }
            },
            "conservative_unpriced_cost_usd": 0.01,
        },
    )


def test_site_knowledge_embeddings_use_distinct_attempts_and_replay_stops_dispatch(
    tmp_path: Path, offline_embedding,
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
            providers={"fixture": provider},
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
            providers={"fixture": replay_provider},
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
    tmp_path: Path, offline_embedding,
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
            providers={"fixture": provider},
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


@pytest.mark.parametrize(
    "case",
    [
        "text",
        "pixels",
        "segments",
        "remote",
        "proxy",
        "fake",
        "disabled",
        "stale",
        "unverified",
        "production",
        "duplicate",
        "wrong-slot",
        "old-claim",
        "wrong-model",
        "unlisted",
        "wrong-role",
        "wrong-profile",
    ],
)
def test_local_embedding_after_cny_budget_save(tmp_path, monkeypatch, case):
    import json

    import httpx

    from app.adapters.providers.registry import build_provider_adapter_from_connection
    from app.core.models import ProviderConnection
    from app.domain.provider_connections.runtime_settings import (
        apply_provider_connection_runtime_settings,
    )
    from app.domain.provider_connections.service import ProviderConnectionAdminService
    from app.domain.service_settings import ServiceSettingsAdminService
    from app.domain.site_knowledge.vector_profile_contract import (
        SITE_KNOWLEDGE_LOCAL_PREVIEW_MODEL_ID as model,
    )
    from app.domain.site_knowledge.vector_profile_contract import (
        SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID as pid,
    )
    from scripts.configure_m4_ollama_preview import _embedding_connection_payload

    url = f"sqlite:///{tmp_path / 'local.db'}"
    init_schema(url)
    settings = Settings(_env_file=None, environment="development", database_url=url)
    payload = _embedding_connection_payload()
    ProviderConnectionAdminService(url, settings).save_connection(payload)
    with get_session(url) as session:
        row = session.get(ProviderConnection, payload["connection_id"])
        row.status = "ready"
        config = row.config_json
        for name in ("deepseek", "siliconflow"):
            session.add(
                ProviderConnection(connection_id=name, provider_type=name, display_name=name)
            )
        session.commit()
        apply_provider_connection_runtime_settings(settings)
        assert settings.site_knowledge_embedding_provider == pid
        adapter = build_provider_adapter_from_connection(settings, row)
        guard = ProviderBudgetService()
        run = _run("local")
        if case == "old-claim":
            budget = _budget_setting(daily=1, monthly=5)
            budget.config_json["providers"][pid] = budget.config_json["providers"].pop("fixture")
            session.add(budget)
            session.commit()
            guard.claim_for_dispatch(
                session=session,
                run=run,
                provider_id=pid,
                model_id=model,
                request=ProviderExecutionRequest(
                    run_id=run.run_id,
                    site_id=run.site_id,
                    ability_name=run.ability_name,
                    profile_id=run.profile_id,
                    execution_kind="embedding",
                    model_id=model,
                    instance_id="local",
                    endpoint_variant="ollama_embeddings",
                    trace_id="test",
                    input_payload={"text": "test"},
                    policy={},
                    timeout_ms=100,
                ),
            )
            session.commit()
            session.delete(budget)
            session.commit()
        ServiceSettingsAdminService(url, settings).save_provider_account_spend_budget(
            {
                "expected_revision": None,
                "providers": [
                    dict(provider_id=k, daily_cny=v, monthly_cny=v * 5)
                    for k, v in [("deepseek", 1), ("siliconflow", 3)]
                ],
            }
        )
        if case == "remote":
            adapter.base_url = "https://example.invalid/v1"
        if case == "proxy":
            adapter.transport = httpx.MockTransport(lambda _: pytest.fail("custom transport"))
        if case == "fake":
            adapter = FakeEmbeddingProvider()
        if case == "disabled":
            row.enabled = False
        if case == "stale":
            row.base_url = "http://localhost:11434/v1"
        if case == "unverified":
            row.config_json = {**config, "local_preview_probe_revision": ""}
        if case == "unlisted":
            row.config_json = {**config, "model_ids": []}
        if case == "wrong-role":
            row.source_role = "dual_source"
        if case == "wrong-profile":
            row.config_json = {**config, "runtime_profile_ids": ["text.ai"]}
        if case == "production":
            settings.environment = "production"
        if case == "duplicate":
            session.add(
                ProviderConnection(
                    connection_id="duplicate",
                    provider_type="openai_compatible",
                    config_json=config,
                    display_name="duplicate",
                    base_url=row.base_url,
                    status="ready",
                )
            )
        if case == "wrong-slot":
            adapter.provider_connection_id = "other"
        if case == "wrong-model":
            settings.site_knowledge_embedding_model = "other"
        session.commit()
        sent, usage = [], []

        def handle(client, request):
            assert not client.trust_env and not client.follow_redirects
            assert str(request.url) == "http://host.docker.internal:11434/api/embed"
            sent.append(json.loads(request.content))
            return httpx.Response(
                200, request=request, json={"embeddings": [[1.0] * 4096], "prompt_eval_count": 7}
            )

        monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:8888")
        monkeypatch.setattr(httpx.Client, "_send_single_request", handle)
        service = SiteKnowledgeService(
            session,
            settings=settings,
            providers={pid: adapter},
            budget_guard=guard,
            budget_run=run,
            embedding_usage_callback=lambda *a: usage.append(a),
        )

        def embed():
            return service._embed_text_with_provider(
                "test",
                site_id=run.site_id,
                run_id=run.run_id,
                ability_name=run.ability_name,
                image_base64="pixels" if case == "pixels" else "",
            )

        if case == "segments":
            from sqlalchemy import event

            queries = []
            event.listen(
                session.connection(),
                "before_cursor_execute",
                lambda _, __, sql, *args: queries.append(sql),
            )
            embed()
            first = len(queries)
            embed()
            assert first > 0 and len(queries) == first
            assert len(sent) == len(usage) == 2
            adapter.base_url = "https://example.invalid/v1"
            with pytest.raises(SiteKnowledgeBackendError):
                embed()
            adapter.base_url = row.base_url
            row.enabled = False
            session.flush()
            service._reset_embedding_attempts(run.run_id)
            with pytest.raises(SiteKnowledgeBackendError):
                embed()
            assert len(sent) == len(usage) == 2
        elif case in ("text", "pixels"):
            assert len(embed()) == 4096
            assert len(sent) == len(usage) == 1 and usage[0][2].tokens_in == 7
            assert sent[0]["model"] == model
            assert sent[0]["input"] == ({"image": "pixels"} if case == "pixels" else "test")
        else:
            with pytest.raises(SiteKnowledgeBackendError) as exc:
                embed()
            assert exc.value.error_code == (
                "site_knowledge.embedding_budget_replayed"
                if case == "old-claim"
                else "provider.budget_configuration_missing"
            )
            assert not sent and not usage
        assert len(session.scalars(select(ProviderBudgetClaim)).all()) == (
            2 if case == "old-claim" else 0
        )
