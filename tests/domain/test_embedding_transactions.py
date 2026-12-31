"""Synthetic frozen rate, actual run/budget/ledger; no remote transport."""

import json
from dataclasses import replace

import httpx
import pytest
from sqlalchemy import select, text

from app.adapters.providers.base import ProviderExecutionError, ProviderExecutionRequest
from app.adapters.providers.route_identity import provider_connection_route
from app.adapters.providers.siliconflow import VL_MODEL, SiliconFlowProviderAdapter
from app.core.db import get_session, init_schema
from app.core.models import (
    Account,
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderCallRecord,
    ProviderConnection,
    RunRecord,
    ServiceSetting,
    Site,
    UsageMeterEvent,
)
from app.domain.runtime.service import RuntimeService
from app.domain.site_knowledge.contracts import SITE_KNOWLEDGE_SYNC_ABILITY
from app.domain.site_knowledge.vector_profile_contract import (
    SITE_KNOWLEDGE_VECTOR_BASE_URL as ORIGIN,
)
from app.domain.site_knowledge.vector_profile_contract import (
    VL_CONNECTION_ID as SLOT,
)
from app.domain.site_knowledge.vector_profile_contract import (
    VL_PROBE_REVISION,
    VL_PROFILE_ID,
    VL_SPACE_ID,
    matches_vl_profile,
)
from tests.domain.test_native_call_metering import RUN_ID, seed_metering_run
from tests.domain.test_native_provider_budget import seed_historical_usd_pair
from tests.domain.test_provider_budget_postgres import disposable_pg_schema  # noqa: F401


@pytest.fixture(params=["sqlite", "pg"])
def vector_db(request, tmp_path):
    url = (
        request.getfixturevalue("disposable_pg_schema")
        if request.param == "pg"
        else f"sqlite+pysqlite:///{tmp_path}/embed.db"
    )
    init_schema(url)
    seed_metering_run(url)
    with get_session(url) as db:
        row = ProviderConnection(
            connection_id=SLOT,
            provider_type="siliconflow",
            base_url=ORIGIN,
            enabled=True,
            display_name="fixture",
            source_role="execution_source",
            status="ready",
            secret_ciphertext="synthetic",
            config_json={
                "provider_id": "siliconflow",
                "kind": "siliconflow",
                "model_ids": [VL_MODEL],
                "site_knowledge_model_id": VL_MODEL,
                "model_id": VL_MODEL,
                "runtime_profile_ids": ["embed.default"],
                "site_knowledge_profile_id": VL_PROFILE_ID,
                "site_knowledge_probe_revision": VL_PROBE_REVISION,
                "site_knowledge_probe_dimensions": 4096,
                "site_knowledge_probe_metric": "COSINE",
                "site_knowledge_space_id": VL_SPACE_ID,
                "dimensions": 4096,
                "metric": "COSINE",
                "capability_ids": ["embedding"],
            },
        )
        assert matches_vl_profile(row)
        db.add(row)
        db.add(
            ServiceSetting(
                setting_id="provider_account_spend_budget",
                setting_kind="runtime",
                enabled=True,
                status="ready",
                config_json={"providers": {"siliconflow": {"daily_cny": 1, "monthly_cny": 5}}},
            )
        )
        run = db.get(RunRecord, RUN_ID)
        run.ability_name = SITE_KNOWLEDGE_SYNC_ABILITY
        run.status = "running"
        run.execution_kind = "site_knowledge"
        run.policy_json = {
            "embedding_price_cny": {
                "unit": "per_million_tokens_cny",
                "source": "operator_embedding_price_cny",
                "revision": "test",
                "price_input": 2,
                "max_input_tokens": 2048,
                "route": provider_connection_route(row).identity,
                "model_id": VL_MODEL,
            }
        }
        db.commit()
    return url, row, run.policy_json["embedding_price_cny"]


def adapter(row, reply):
    provider = SiliconFlowProviderAdapter(api_key="fixture", transport=httpx.MockTransport(reply))
    provider.connection_route = provider_connection_route(row)
    provider.provider_connection_id = SLOT
    return provider


def segment():
    return ProviderExecutionRequest(
        run_id=RUN_ID,
        site_id="site_alpha",
        ability_name=SITE_KNOWLEDGE_SYNC_ABILITY,
        profile_id="site-knowledge.managed",
        execution_kind="embedding",
        model_id=VL_MODEL,
        instance_id="siliconflow-site-knowledge-embedding",
        endpoint_variant="embeddings",
        trace_id="test",
        input_payload={"text": "same"},
        policy={},
        timeout_ms=1000,
    )


def test_segments(vector_db, monkeypatch):
    url, row, frozen_quote = vector_db
    sent = []

    def reply(request):
        with get_session(url) as obs:
            if url.startswith("sqlite"):
                obs.execute(text("BEGIN IMMEDIATE"))
            else:
                for model in (Site, Account, RunRecord, ProviderBudgetClaim):
                    obs.scalar(select(model).with_for_update(nowait=True))
            assert obs.query(ProviderBudgetClaim).filter_by(status="claimed").count() == 2
        sent.append(json.loads(request.content)["input"])
        if len(sent) == 3:
            raise httpx.ReadTimeout("mock")
        return httpx.Response(
            200,
            json={
                "data": [{"index": 0, "embedding": [1] * 4096}],
                "model": VL_MODEL,
                "usage": {"prompt_tokens": 5} if len(sent) != 2 else {},
            },
        )

    provider = adapter(row, reply)
    svc = RuntimeService(url, providers={"siliconflow": provider}).provider_execution_service

    def send(req):
        return svc.execute_embedding_segment(
            database_url=url, request=req, frozen_quote=frozen_quote
        )

    first = segment()
    send(first)
    for replay in (first, replace(first, input_payload={"text": "different"})):
        with pytest.raises(ProviderExecutionError):
            send(replay)
    send(replace(first, budget_attempt_id="second"))
    with pytest.raises(ProviderExecutionError, match="timeout"):
        send(replace(first, budget_attempt_id="third"))

    def crash(**kwargs):
        raise RuntimeError("interrupted")

    monkeypatch.setattr(svc.usage_recorder, "record_provider_call_usage", crash)
    fourth = replace(first, budget_attempt_id="fourth")
    with pytest.raises(RuntimeError, match="interrupted"):
        send(fourth)
    with pytest.raises(ProviderExecutionError):
        send(fourth)
    assert sent == ["same"] * 4
    with get_session(url) as db:
        assert db.query(ProviderCallRecord).count() == 3
        assert db.query(ProviderBudgetClaim).filter_by(status="claimed").count() == 2
        assert (
            db.query(ProviderBudgetClaim).filter_by(status="reconciled", actual_cost=None).count()
            == 4
        )
        assert list(
            db.scalars(
                select(UsageMeterEvent.quantity).where(UsageMeterEvent.meter_key == "cost_cny")
            )
        ) == [0.00001]


def test_second_segment_must_fit_remaining_cny(vector_db):
    url, row, quote = vector_db
    with get_session(url) as db:
        setting = db.get(ServiceSetting, "provider_account_spend_budget")
        setting.config_json = {
            "providers": {"siliconflow": {"daily_cny": 0.0041, "monthly_cny": 1}}
        }
        db.commit()
    sent = []

    def reply(request):
        sent.append(request)
        return httpx.Response(
            200,
            json={
                "data": [{"index": 0, "embedding": [1] * 4096}],
                "model": VL_MODEL,
                "usage": {"prompt_tokens": 5},
            },
        )

    svc = RuntimeService(
        url, providers={"siliconflow": adapter(row, reply)}
    ).provider_execution_service
    # First actual 0.000010 + next ceiling 0.004096 exceeds the daily limit.
    svc.execute_embedding_segment(database_url=url, request=segment(), frozen_quote=quote)
    with pytest.raises(ProviderExecutionError) as exc:
        svc.execute_embedding_segment(
            database_url=url,
            request=replace(segment(), budget_attempt_id="second"),
            frozen_quote=quote,
        )
    assert exc.value.error_code == "provider.budget_exceeded"
    assert len(sent) == 1
    with get_session(url) as db:
        assert db.query(ProviderBudgetClaim).count() == 2
        assert db.query(ProviderCallRecord).count() == 1


def test_zero_and_drift(vector_db):
    url, row, _ = vector_db
    sent = []

    def reply(request):
        sent.append(1)
        return httpx.Response(
            200,
            json={
                "data": [{"index": 0, "embedding": [1] * 4096}],
                "model": VL_MODEL,
                "usage": {"prompt_tokens": 3},
            },
        )

    provider = adapter(row, reply)
    svc = RuntimeService(url, providers={"siliconflow": provider}).provider_execution_service
    with get_session(url) as db:
        run = db.get(RunRecord, RUN_ID)
        quote = run.policy_json["embedding_price_cny"]
        for rate in (False, None, 0, 2):
            run.policy_json = {"embedding_price_cny": {**quote, "price_input": rate}}
            db.commit()
            if type(rate) is int and rate == 0:
                svc.execute_embedding_segment(
                    database_url=url,
                    request=segment(),
                    frozen_quote=run.policy_json["embedding_price_cny"],
                )
            else:
                with pytest.raises(ProviderExecutionError):
                    svc.execute_embedding_segment(
                        database_url=url,
                        request=segment(),
                        frozen_quote=run.policy_json["embedding_price_cny"],
                    )
        assert sent == [1]
        assert list(
            db.scalars(
                select(UsageMeterEvent.quantity).where(UsageMeterEvent.meter_key == "cost_cny")
            )
        ) == [0]


@pytest.mark.parametrize("patch", [
    {"site_knowledge_profile_id": "site-knowledge.zh.v1"},
    {"site_knowledge_probe_revision": "site-knowledge-vector-probe.v1"},
    {"site_knowledge_probe_dimensions": 1024},
    {"site_knowledge_probe_dimensions": 4096.0},
    {"site_knowledge_probe_revision": None},
    {"site_knowledge_probe_metric": "L2"},
    {"site_knowledge_space_id": "siliconflow:BAAI/bge-m3"},
    {"model_id": "BAAI/bge-m3"},
])
def test_vl_profile_cannot_borrow_other_proof_even_with_matching_route(vector_db, patch):
    url, row, quote = vector_db
    with get_session(url) as db:
        row = db.get_one(ProviderConnection, SLOT)
        row.config_json = {**row.config_json, **patch}
        quote = {**quote, "route": provider_connection_route(row).identity}
        db.get_one(RunRecord, RUN_ID).policy_json = {"embedding_price_cny": quote}
        db.commit()
    provider = adapter(row, lambda _: pytest.fail("must not send"))
    svc = RuntimeService(url, providers={"siliconflow": provider}).provider_execution_service
    with pytest.raises(ProviderExecutionError, match="route"):
        svc.execute_embedding_segment(database_url=url, request=segment(), frozen_quote=quote)
    with get_session(url) as db:
        assert db.query(ProviderBudgetClaim).count() == db.query(ProviderCallRecord).count() == 0


def test_vl_frozen_route_rejects_changed_connection_before_claim(vector_db):
    url, _, quote = vector_db
    with get_session(url) as db:
        row = db.get_one(ProviderConnection, SLOT)
        row.config_json = {**row.config_json, "organization": "changed"}
        db.commit()
    assert matches_vl_profile(row)
    assert quote["route"] != provider_connection_route(row).identity
    provider = adapter(row, lambda _: pytest.fail("must not send"))
    svc = RuntimeService(url, providers={"siliconflow": provider}).provider_execution_service
    with pytest.raises(ProviderExecutionError, match="route"):
        svc.execute_embedding_segment(database_url=url, request=segment(), frozen_quote=quote)
    with get_session(url) as db:
        assert db.query(ProviderBudgetClaim).count() == db.query(ProviderCallRecord).count() == 0


def test_old_receipt_and_wrong_route_are_not_permission(vector_db):
    url, row, frozen_quote = vector_db
    provider = adapter(row, lambda _: pytest.fail("not authorized"))
    svc = RuntimeService(url, providers={"siliconflow": provider}).provider_execution_service
    req = segment()
    provider.provider_connection_id = "other"
    with pytest.raises(ProviderExecutionError, match="route"):
        svc.execute_embedding_segment(database_url=url, request=req, frozen_quote=frozen_quote)
    provider.provider_connection_id = SLOT
    with get_session(url) as db:
        seed_historical_usd_pair(
            db, db.get_one(RunRecord, RUN_ID), provider_id="siliconflow", model_id=VL_MODEL,
            monthly_limit=5,
        )
        db.commit()
    with pytest.raises(ProviderExecutionError) as rejected:
        svc.execute_embedding_segment(database_url=url, request=req, frozen_quote=frozen_quote)
    assert rejected.value.error_code == "provider.budget_dispatch_replayed"
    with get_session(url) as db:
        assert [x.unit for x in db.scalars(select(ProviderBudgetClaim))] == ["USD", "USD"]


@pytest.mark.parametrize(
    ("backend", "index", "binding", "generic", "allowed"),
    [
        ("postgres_json", "", None, False, True),
        ("postgres_json", "", None, True, False),
        ("postgres_json", "idx", {"index": "idx"}, False, True),
        ("postgres_json", "idx", {"index": "idx"}, True, False),
        ("postgres_json", "idx", None, False, False),
        ("postgres_json", "", {"index": "idx"}, False, False),
        ("postgres_json", "idx", {"index": "other"}, False, False),
        ("zilliz_cloud", "", None, False, False),
        ("zilliz_cloud", "idx", None, False, False),
        ("zilliz_cloud", "idx", {"index": "idx"}, False, False),
        ("zilliz_cloud", "", {"index": "", "retrieval": "milvus"}, False, False),
        ("zilliz_cloud", " ", {"index": " ", "retrieval": "milvus"}, False, False),
        ("zilliz_cloud", 123, {"index": 123, "retrieval": "milvus"}, False, False),
        ("zilliz_cloud", "idx", {"index": "other", "retrieval": "milvus"}, False, False),
        ("zilliz_cloud", "idx", {"index": "idx", "retrieval": "milvus"}, False, True),
        ("zilliz", "idx", {"index": "idx", "retrieval": "milvus"}, False, False),
    ],
)
def test_sql_authority_backend_scope(monkeypatch, backend, index, binding, generic, allowed):
    from sqlalchemy.orm import Session

    from app.core.config import Settings
    from app.domain.site_knowledge.article_embedding import ARTICLE_SPACE
    from app.domain.site_knowledge.backends import SiteKnowledgeBackendError
    from app.domain.site_knowledge.service import SiteKnowledgeService

    settings = Settings(_env_file=None, environment="test")
    settings.site_knowledge_vector_backend = backend
    run = RunRecord(policy_json={ARTICLE_SPACE: binding} if binding is not None else {})

    def factory(_):
        assert backend == "postgres_json", "must not construct external backend"
        return object() if generic else None

    monkeypatch.setattr("app.domain.site_knowledge.service.build_vector_backend", factory)
    with Session() as db:
        service = SiteKnowledgeService(db, settings=settings, budget_run=run, article_index=index)
        if allowed:
            service._require_sql_authority()
            assert service.vector_backend is None
        else:
            with pytest.raises(SiteKnowledgeBackendError, match="Unverified publication backend"):
                service._require_sql_authority()


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "second",
        "publish",
        "rebuild",
        "dimension",
        "backend",
        "bound",
        "ambiguous",
        "space",
        "drift",
        "media",
        "search",
        "media_search",
        "cancel",
    ],
)
def test_sql_refresh_is_published_only_after_all_segments(vector_db, fault, monkeypatch, request):
    from app.adapters.repositories.runtime_repository import RuntimeRepository
    from app.core.config import Settings
    from app.core.models import SiteKnowledgeChunk, SiteKnowledgeDocument
    from app.domain.site_knowledge.backends import SiteKnowledgeBackendError
    from app.domain.site_knowledge.repository import SiteKnowledgeRepository

    url, row, _ = vector_db
    delivered = []

    def respond(request):
        with get_session(url) as db:
            if url.startswith("sqlite"):
                db.execute(text("BEGIN IMMEDIATE"))
            else:
                for model in (Site, Account, RunRecord, ProviderBudgetClaim):
                    db.scalar(select(model).with_for_update(nowait=True))
            assert db.query(ProviderBudgetClaim).filter_by(status="claimed").count() == 2
            assert not db.scalar(select(SiteKnowledgeDocument))
            assert not db.scalar(select(SiteKnowledgeChunk))
            if fault == "drift" and not delivered:
                parent = db.get(RunRecord, RUN_ID)
                parent.policy_json = {
                    "embedding_price_cny": {
                        **parent.policy_json["embedding_price_cny"],
                        "revision": "changed",
                    }
                }
                db.commit()
            if fault == "cancel" and delivered:
                from datetime import UTC, datetime

                db.get(RunRecord, RUN_ID).cancel_requested_at = datetime.now(UTC)
                db.commit()
        delivered.append(1)
        size = 1 if fault == "second" and len(delivered) == 2 else 4096
        return httpx.Response(
            200,
            json={
                "data": [{"index": 0, "embedding": [1] * size}],
                "model": VL_MODEL,
                "usage": {"prompt_tokens": 5},
            },
        )

    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=url,
        site_knowledge_embedding_provider="siliconflow",
        site_knowledge_embedding_model=VL_MODEL,
        site_knowledge_embedding_dimensions=4096,
        siliconflow_provider_enabled=True,
        siliconflow_api_key="fixture",
        site_knowledge_vector_backend="zilliz_cloud" if fault == "backend" else "postgres_json",
        site_knowledge_zilliz_uri="https://fixture.invalid",
        site_knowledge_zilliz_token="synthetic",
        site_knowledge_max_sync_chunks_per_run=1 if fault == "bound" else 64,
    )
    if fault == "search":
        request.getfixturevalue("historical_vector_hits")
    if fault == "backend":
        monkeypatch.setattr(
            "app.domain.site_knowledge.service.build_vector_backend",
            lambda _: pytest.fail("must not construct external backend"),
        )
    worker = RuntimeService(
        url, settings=settings, providers={"siliconflow": adapter(row, respond)}
    )
    document = {
        "post_type": "post",
        "post_status": "publish",
        "title": "Cloud vector launch notes",
        "modified_gmt": "2026-06-03 02:00:00",
        "excerpt": "Notes about Cloud managed site knowledge.",
        "content_excerpt": (
            "Cloud managed site knowledge indexes public WordPress content "
            "for semantic search and internal link suggestions."
        ),
        "taxonomies": {
            "category": ["Cloud Runtime", "WordPress AI"],
            "post_tag": ["Site Knowledge", "Writing"],
        },
    }
    from app.core.secrets import encrypt_provider_connection_secret
    from app.domain.site_knowledge.article_embedding import (
        ARTICLE_SPACE,
        _configured_reader,
        account_revision,
        reader_key,
    )
    from tests.knowledge_fixtures import article_change

    # One versioned document with two segments replaces the old two-document batch.
    document.update(post_id=123, url="https://example.test/cloud-vector-launch",
                    content_excerpt="public text " * 120)
    payload = article_change(document)
    if fault == "media":
        payload["documents"][0]["attachment_id"] = 42
    if fault == "rebuild":
        payload["sync_mode"] = "rebuild"
    if fault == "publish":
        original = SiteKnowledgeRepository.upsert_document_with_chunks

        def fail_publication(self, **kwargs):
            original(self, **kwargs)
            if kwargs["post_id"] == 123:
                raise SiteKnowledgeBackendError("fixture.interrupted", "interrupted")

        monkeypatch.setattr(
            SiteKnowledgeRepository, "upsert_document_with_chunks", fail_publication
        )
    with get_session(url) as db:
        run = db.get(RunRecord, RUN_ID)
        if fault == "ambiguous":
            db.add(
                ProviderConnection(
                    connection_id="different",
                    provider_type="siliconflow",
                    enabled=True,
                    display_name="duplicate",
                    source_role="execution_source",
                    config_json=row.config_json,
                )
            )
        if fault == "space":
            monkeypatch.setattr(
                SiteKnowledgeRepository,
                "list_embedding_models",
                lambda *a, **k: ["ollama:other-4096"],
            )
        run.contract_version = "site_knowledge_sync.v1"
        if fault in ("search", "media_search"):
            run.ability_name = "npcink-cloud/site-knowledge-search"
            run.contract_version = "site_knowledge_search.v1"
            payload = {
                "contract_version": run.contract_version,
                "query": "notes",
                "intent": "media_library_search" if fault == "media_search" else "site_search",
                "current_post_id": 0,
                "max_results": 8,
                "write_posture": "suggestion_only",
                "filters": {
                    "post_types": ["post", "page"],
                    "status": ["publish"],
                    "language": "zh-CN",
                },
            }
        else:
            source = db.get(Site, run.site_id)
            db.add(Site(site_id="idx", account_id=source.account_id, name="index", metadata_json={
                "digest": "current", "article_source_site": run.site_id,
                "article_revisions": {"123": 1},
            }))
            connection = db.get(ProviderConnection, SLOT)
            connection.connection_id = "shared"
            connection.secret_ciphertext = encrypt_provider_connection_secret(
                "fixture", settings=settings,
            )
            db.flush()
            db.add(ServiceSetting(
                setting_id=reader_key(run.site_id), setting_kind="native_article_reader",
                status="ready", enabled=True, config_json=dict(
                    site_id=run.site_id, index="idx", manifest="current", incremental=True,
                    account_revision=account_revision(connection), price_revision="test",
                    price_input=2, probe_revision=VL_PROBE_REVISION,
                ),
            ))
            db.flush()
            grant = _configured_reader(db, run.site_id)
            quote = grant.quote(db, run.site_id, sync=True)
            if fault == "dimension":
                monkeypatch.setattr("app.domain.runtime.service.VL_DIMENSIONS", 1024)
            run.policy_json = {
                ARTICLE_SPACE: grant.binding, "article_revision": [123, 1],
                "embedding_price_cny": quote,
            }
            provider = adapter(connection, respond)
            provider.provider_connection_id = connection.connection_id
            worker = RuntimeService(url, settings=settings, providers={"siliconflow": provider})
        db.commit()
        worker._execute_site_knowledge_run(
            run, repository=RuntimeRepository(db), input_payload=payload
        )
        with get_session(url) as obs:
            assert not obs.scalar(select(SiteKnowledgeDocument))
        db.commit()
        assert run.status == (
            "succeeded"
            if fault in ("none", "search")
            else "canceled"
            if fault == "cancel"
            else "failed"
        ), run.error_code
        expected = (
            2
            if fault in ("none", "second", "publish", "cancel")
            else 1
            if fault in ("drift", "search")
            else 0
        )
        assert len(delivered) == expected
        if fault == "backend":
            assert run.error_code == "provider.budget_configuration_missing"
            assert db.query(ProviderBudgetClaim).count() == 0
            assert db.query(UsageMeterEvent).count() == 0
        assert db.query(ProviderCallRecord).count() == expected
        assert db.query(SiteKnowledgeDocument).count() == (1 if fault == "none" else 0)
        assert db.query(SiteKnowledgeChunk).count() == (2 if fault == "none" else 0)
        if fault == "none":
            assert VL_SPACE_ID == "siliconflow:Qwen/Qwen3-VL-Embedding-8B"
            assert SiteKnowledgeRepository(db).list_embedding_models("idx") == [VL_SPACE_ID]
        if expected and fault != "cancel":
            run.status = "running"
            db.commit()
            worker._execute_site_knowledge_run(
                run, repository=RuntimeRepository(db), input_payload=payload
            )
            if fault == "none":
                # Matching published text and embedding space need no new dispatch.
                assert run.status == "succeeded"
                assert db.query(ProviderCallRecord).count() == expected
                assert db.query(ProviderBudgetClaim).count() == 2 * expected
                assert len(delivered) == expected
                # A changed document must still hit the same-run replay fence.
                payload["documents"][0]["title"] = "Changed embedding input"
                run.status = "running"
                db.commit()
                worker._execute_site_knowledge_run(
                    run, repository=RuntimeRepository(db), input_payload=payload
                )
            assert run.status == "failed" and len(delivered) == expected


@pytest.mark.parametrize("fault", ["missing-quote", "missing-rate", "daily_cny", "monthly_cny"])
def test_embedding_cny_denied_before_dispatch(vector_db, fault):
    url, row, quote = vector_db
    provider = adapter(row, lambda _: pytest.fail("unexpected embedding dispatch"))
    svc = RuntimeService(url, providers={"siliconflow": provider}).provider_execution_service
    with get_session(url) as db:
        run = db.get(RunRecord, RUN_ID)
        expected = "provider.budget_configuration_missing"
        if fault == "missing-quote":
            run.policy_json = {}
        elif fault == "missing-rate":
            quote = {k: v for k, v in quote.items() if k != "price_input"}
            run.policy_json = {"embedding_price_cny": quote}
        else:
            # The frozen 2048-token ceiling requires CNY 0.004096 in both periods.
            limits = {"daily_cny": 1, "monthly_cny": 5}
            limits[fault] = 0.004
            setting = db.get(ServiceSetting, "provider_account_spend_budget")
            setting.config_json = {"providers": {"siliconflow": limits}}
            expected = "provider.budget_exceeded"
        db.commit()
    with pytest.raises(ProviderExecutionError) as exc:
        svc.execute_embedding_segment(database_url=url, request=segment(), frozen_quote=quote)
    assert exc.value.error_code == expected
    assert not exc.value.retryable
    with get_session(url) as db:
        for model in (ProviderBudgetClaim, ProviderCallRecord, UsageMeterEvent):
            assert db.scalar(select(model)) is None
        assert not any(db.scalars(select(ProviderBudgetCounter.reserved_cost)))


@pytest.mark.parametrize(
    "usage",
    [
        {"prompt_tokens": 5, "completion_tokens": 1},
        {"prompt_tokens": 5, "total_tokens": 4},
        {"prompt_tokens": -1},
    ],
)
def test_embedding_cny_invalid_usage_keeps_reservation(vector_db, usage):
    url, row, quote = vector_db
    sent = []

    def reply(request):
        sent.append(request.method)
        return httpx.Response(
            200,
            json={
                "data": [{"index": 0, "embedding": [1] * 4096}],
                "model": VL_MODEL,
                "usage": usage,
            },
        )

    provider = adapter(row, reply)
    svc = RuntimeService(url, providers={"siliconflow": provider}).provider_execution_service
    result = svc.execute_embedding_segment(database_url=url, request=segment(), frozen_quote=quote)
    assert sent == ["POST"] and result.reported_usage is None
    with get_session(url) as db:
        assert db.query(ProviderCallRecord).count() == 1
        claims = list(db.scalars(select(ProviderBudgetClaim)))
        assert sorted(c.period_kind for c in claims) == ["day", "month"]
        assert all(c.status == "reconciled" and c.actual_cost is None for c in claims)
        counters = list(db.scalars(select(ProviderBudgetCounter)))
        assert sorted(c.period_kind for c in counters) == ["day", "month"]
        assert all(c.unit == "CNY" and c.reserved_cost == pytest.approx(0.004096) for c in counters)
        assert (
            db.scalar(select(UsageMeterEvent).where(UsageMeterEvent.meter_key == "cost_cny"))
            is None
        )
