from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select, text, update

from app.adapters.providers.base import (
    ProviderAdapter,
    ProviderCatalogSnapshot,
    ProviderExecutionRequest,
    ProviderExecutionResult,
)
from app.adapters.providers.route_identity import provider_connection_route
from app.adapters.providers.siliconflow import VL_DIMENSIONS, VL_MODEL
from app.adapters.queue.in_memory import InMemoryRuntimeQueue
from app.api.main import create_app
from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import (
    Account,
    CreditLedgerEntry,
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderCallRecord,
    ProviderConnection,
    RunRecord,
    ServiceSetting,
    Site,
    SiteKnowledgeChunk,
    SiteKnowledgeDocument,
    SiteKnowledgeIndexJobMetric,
    SiteKnowledgeIndexSnapshot,
    SiteKnowledgeSearchMetric,
    UsageMeterEvent,
)
from app.core.services import CloudServices
from app.domain.commercial.service import CommercialService
from app.domain.provider_connections.runtime_settings import (
    apply_provider_connection_runtime_settings,
)
from app.domain.provider_connections.service import ProviderConnectionAdminService
from app.domain.runtime.service import RuntimeService
from app.domain.site_knowledge.backends import VectorSearchHit
from app.domain.site_knowledge.contracts import (
    MAX_SOURCE_PASSAGES,
    SiteKnowledgeContractViolation,
    validate_site_knowledge_runtime_contract,
)
from app.domain.site_knowledge.repository import SiteKnowledgeRepository
from app.domain.site_knowledge.rerankers import (
    SiliconFlowSiteKnowledgeReranker,
)
from app.domain.site_knowledge.service import (
    MAX_FALLBACK_SEARCH_CHUNKS,
    MAX_SEARCH_QUERY_CHARS,
    MAX_SYNC_POST_IDS,
    SiteKnowledgeService,
    _apply_evidence_policy,
    _coerce_post_ids,
    _collapse_search_results_by_document,
    _embedding_space_readiness,
    _filter_string_list,
    _normalize_public_taxonomies,
    _normalize_result_granularity,
    _normalize_search_query,
    _rank_search_results_for_query,
    _resolve_evidence_policy,
    _serialize_search_result,
)
from app.domain.site_knowledge.vector_profile_contract import embedding_space_id
from tests.conftest import (
    TEST_ADMIN_SESSION_SECRET,
    TEST_PORTAL_JWT_SECRET,
    build_auth_headers,
    merge_json_headers,
    seed_site_auth,
)
from tests.domain.test_provider_budget_postgres import disposable_pg_schema  # noqa: F401


def test_public_taxonomy_metadata_is_bounded_and_allowlisted() -> None:
    normalized = _normalize_public_taxonomies(
        {
            "category": [
                " <b>Cloud AI</b> ",
                "cloud ai",
                *[f"Category {i}" for i in range(30)],
            ],
            "post_tag": ["x" * 120],
            "private_taxonomy": ["Must not pass"],
        }
    )

    assert set(normalized) == {"category", "post_tag"}
    assert normalized["category"][0] == "Cloud AI"
    assert len(normalized["category"]) == 20
    assert normalized["post_tag"] == ["x" * 80]


def test_reference_metadata_uses_post_document_when_comment_shares_post_id(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    with get_session(database_url) as session:
        repository = SiteKnowledgeRepository(session)
        repository.upsert_document_with_chunks(
            site_id="site_alpha",
            post_id=123,
            source_type="post",
            source_id=123,
            parent_post_id=None,
            post_type="post",
            post_status="publish",
            title="WordPress vector search",
            url="https://example.test/post",
            modified_gmt="2026-08-29 00:00:00",
            content_hash="post-hash",
            run_id="run-post",
            metadata={"taxonomies": {"category": ["Search"]}},
            chunks=[],
        )
        repository.upsert_document_with_chunks(
            site_id="site_alpha",
            post_id=123,
            source_type="comment",
            source_id=999,
            parent_post_id=123,
            post_type="comment",
            post_status="publish",
            title="Comment",
            url="https://example.test/post#comment-999",
            modified_gmt="2026-08-29 00:01:00",
            content_hash="comment-hash",
            run_id="run-comment",
            metadata={},
            chunks=[],
        )
        session.commit()

        metadata = repository.reference_metadata_for_post_ids(
            site_id="site_alpha",
            post_ids=[123],
        )

    assert metadata[123]["title"] == "WordPress vector search"
    assert metadata[123]["taxonomies"] == {"category": ["Search"]}


def _sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'site-knowledge.sqlite3'}"


@pytest.fixture
def offline_embedding(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the in-memory fake substitutes for a verified local connection."""
    from app.domain.site_knowledge.service import SiteKnowledgeService

    timeout = SiteKnowledgeService._embedding_timeout_seconds
    verify = SiteKnowledgeService._verified_local_embedding

    def fake(service):
        return (
            service.embedding_provider_id == "fixture"
            and type(service.providers.get("fixture")) is _FakeEmbeddingProvider
        )

    monkeypatch.setattr(
        SiteKnowledgeService,
        "_embedding_timeout_seconds",
        lambda service: 1.0 if fake(service) else timeout(service),
    )
    monkeypatch.setattr(
        SiteKnowledgeService,
        "_verified_local_embedding",
        lambda service, provider: object() if fake(service) else verify(service, provider),
    )


class _FakeEmbeddingProvider:
    display_name = "Fake Embedding"
    adapter_type = "embedding"

    def __init__(self, provider_id: str = "fixture") -> None:
        self.provider_id = provider_id
        self.requests: list[ProviderExecutionRequest] = []

    def fetch_catalog(self) -> ProviderCatalogSnapshot:
        raise NotImplementedError

    def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
        self.requests.append(request)
        return ProviderExecutionResult(
            output={
                "embedding": [0.25] * 1024,
                "dimensions": 1024,
                "model_id": "deterministic-v1",
            },
            latency_ms=1,
            tokens_in=1,
            tokens_out=0,
            cost=0.0,
        )


def _build_client(
    tmp_path: Path,
    *,
    settings_overrides: dict[str, object] | None = None,
    providers: dict[str, ProviderAdapter] | None = None,
) -> tuple[str, Settings, InMemoryRuntimeQueue, TestClient]:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    seed_site_auth(
        database_url,
        site_id="site_alpha",
        scopes=["runtime:execute", "runtime:read"],
    )
    seed_site_auth(
        database_url,
        site_id="site_beta",
        key_id="key_beta",
        scopes=["runtime:execute", "runtime:read"],
    )
    settings_kwargs = {
        "project_name": "Npcink AI Cloud Site Knowledge Test",
        "environment": "test",
        "database_url": database_url,
        "redis_url": "redis://localhost:6379/0",
        "admin_session_secret": TEST_ADMIN_SESSION_SECRET,
        "portal_jwt_secret": TEST_PORTAL_JWT_SECRET,
        "site_knowledge_comments_enabled": False,
        "site_knowledge_embedding_provider": "deterministic",
        "site_knowledge_vector_backend": "postgres_json",
    }
    settings_kwargs.update(settings_overrides or {})
    settings = Settings(_env_file=None, **settings_kwargs)
    if providers and "fixture" in providers:
        settings.site_knowledge_embedding_provider = "fixture"
    runtime_queue = InMemoryRuntimeQueue()
    client = TestClient(
        create_app(
            CloudServices(
                settings=settings,
                providers=providers or {},
                runtime_queue=runtime_queue,
            )
        )
    )
    return database_url, settings, runtime_queue, client


def _execute(
    client: TestClient,
    payload: dict[str, object],
    *,
    site_id: str = "site_alpha",
    key_id: str = "key_default",
    idempotency_key: str = "site-knowledge-idem",
    nonce: str | None = None,
) -> dict[str, object]:
    body = json.dumps(payload).encode("utf-8")
    headers = merge_json_headers(
        build_auth_headers(
            "POST",
            "/v1/runtime/execute",
            site_id=site_id,
            key_id=key_id,
            idempotency_key=idempotency_key,
            nonce=nonce or f"nonce-{idempotency_key}",
            trace_id="siteknowledge000000000000000000",
            body=body,
        )
    )
    response = client.post("/v1/runtime/execute", content=body, headers=headers)
    return {
        "status_code": response.status_code,
        "json": response.json(),
    }


def _sync_payload() -> dict[str, object]:
    return {
        "ability_name": "npcink-cloud/site-knowledge-sync",
        "contract_version": "site_knowledge_sync.v1",
        "execution_pattern": "whole_run_offload",
        "data_classification": "public_site_content",
        "storage_mode": "result_only",
        "retention_ttl": 86400,
        "timeout_seconds": 60,
        "retry_max": 1,
        "policy": {"allow_fallback": True},
        "input": {
            "contract_version": "site_knowledge_sync.v1",
            "sync_mode": "refresh",
            "post_ids": [123],
            "max_posts": 20,
            "documents": [
                {
                    "post_id": 123,
                    "post_type": "post",
                    "post_status": "publish",
                    "title": "Cloud vector launch notes",
                    "url": "https://example.test/cloud-vector-launch",
                    "modified_gmt": "2026-06-03 02:00:00",
                    "excerpt": "Notes about Cloud managed site knowledge.",
                    "content_excerpt": (
                        "Cloud managed site knowledge indexes public WordPress content "
                        "for semantic search and internal link suggestions."
                    ),
                    "content_hash": "hash-cloud-vector-launch",
                    "taxonomies": {
                        "category": ["Cloud Runtime", "WordPress AI"],
                        "post_tag": ["Site Knowledge", "Writing"],
                    },
                }
            ],
            "write_posture": "suggestion_only",
        },
    }


def test_public_projection_ingress(tmp_path: Path) -> None:
    url, settings, queue, client = _build_client(tmp_path)
    worker = RuntimeService(url, settings=settings, providers={}, runtime_queue=queue)
    payload = _sync_payload()
    doc = payload["input"]["documents"][0]
    text = "Public event: editor@example.test +1 202-555-0198"
    doc.update(post_type="page", title=text, excerpt=text, content_excerpt=text)
    evidence = dict(
        contract_version="site_knowledge_delivery_evidence.v1",
        projection_version="wordpress_public_text_bytes.v3",
        length_basis="sanitized_public_text_before_byte_limit",
        source_chars=len(text), source_bytes=len(text), delivered_chars=len(text),
        delivered_bytes=len(text), max_bytes=48000, truncated=False,
    )
    for i, changes in enumerate((
        {}, {"post_status": "draft"}, {"post_type": []}, {"author_email": text},
        {"excerpt": "other@example.test"}, {" title ": text}, {"source_type": "comment"},
        {"delivery_evidence": dict(evidence, delivered_chars=0)},
        {"attachment_id": 123}, {"comment_id": 123}, {"comment_status": "approved"},
        {"title": "界" * 67},
    )):
        trial = dict(doc, delivery_evidence=evidence) if i else doc.copy()
        trial.update(changes)
        payload["input"]["documents"] = [trial]
        result = _execute(client, payload, idempotency_key=f"blocked-{i}")
        assert result["status_code"] == 400
        assert result["json"]["error_code"] == "runtime.pii_classification_required"
    doc["delivery_evidence"] = evidence
    doc["title"] = "界" * 66 + "ab"
    payload["input"]["documents"] = [doc]
    for i, classification in enumerate((None, "internal", "pii", "secret")):
        request = payload.copy()
        if classification is None:
            request.pop("data_classification")
        else:
            request["data_classification"] = classification
        result = _execute(client, request, idempotency_key=f"classification-{i}")
        assert result["status_code"] == 400
    private = dict(payload, data_classification="pii", storage_mode="no_store")
    assert _execute(client, private, idempotency_key="private")['status_code'] == 400
    for i, fields in enumerate(({"comment_id": 124}, {"attachment_id": 124})):
        payload["input"]["documents"] = [doc, dict(doc, post_id=124, **fields)]
        result = _execute(client, payload, idempotency_key=f"mixed-{i}")
        assert result["status_code"] == 400
        assert result["json"]["error_code"] == "runtime.pii_classification_required"
    for i, changes in enumerate(({"title": "-----BEGIN PRIVATE KEY-----"}, {"token": "x"})):
        payload["input"]["documents"] = [{**doc, **changes}]
        result = _execute(client, payload, idempotency_key=f"denied-{i}")
        assert result["status_code"] == 400
        assert result["json"]["error_code"] == "runtime.secret_input_detected"
    assert worker.process_next_queued_run(timeout_seconds=0) is None
    plain = "a" * len(text)
    plain_doc = dict(doc, excerpt=plain, content_excerpt=plain)
    payload["input"]["documents"] = [dict(plain_doc, title="界" * 67)]
    too_long = _execute(client, payload, idempotency_key="over-limit")
    assert too_long["status_code"] == 400
    assert too_long["json"]["error_code"] == "site_knowledge.invalid_projection"
    assert worker.process_next_queued_run(timeout_seconds=0) is None
    payload["input"]["documents"] = [plain_doc]
    assert _execute(client, payload, idempotency_key="at-limit")["status_code"] == 200
    assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
    payload["input"]["documents"] = [doc, dict(doc, post_id=124, post_type="post")]
    payload["input"]["post_ids"] = [123, 124]
    accepted = _execute(client, payload)
    assert accepted["status_code"] == 200
    assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
    with get_session(url) as session:
        assert {r.post_id for r in session.query(SiteKnowledgeChunk) if text in r.chunk_text} == {
            123, 124
        }


def _search_payload(
    query: str,
    *,
    current_post_id: int = 0,
    intent: str = "internal_links",
    source_types: list[str] | None = None,
    post_types: list[str] | None = None,
    result_granularity: str | None = None,
    source_passages: list[str] | None = None,
) -> dict[str, object]:
    filters: dict[str, object] = {
        "post_types": post_types or ["post", "page"],
        "status": ["publish"],
        "language": "zh-CN",
    }
    if source_types is not None:
        filters["source_types"] = source_types
    input_payload: dict[str, object] = {
        "contract_version": "site_knowledge_search.v1",
        "query": query,
        "intent": intent,
        "current_post_id": current_post_id,
        "max_results": 8,
        "filters": filters,
        "write_posture": "suggestion_only",
    }
    if result_granularity is not None:
        input_payload["result_granularity"] = result_granularity
    if source_passages is not None:
        input_payload["source_passages"] = source_passages
    return {
        "ability_name": "npcink-cloud/site-knowledge-search",
        "contract_version": "site_knowledge_search.v1",
        "execution_pattern": "inline",
        "data_classification": "public_site_content",
        "storage_mode": "result_only",
        "retention_ttl": 86400,
        "timeout_seconds": 20,
        "retry_max": 0,
        "policy": {"allow_fallback": True},
        "input": input_payload,
    }


def _status_payload() -> dict[str, object]:
    return {
        "ability_name": "npcink-cloud/site-knowledge-status",
        "contract_version": "site_knowledge_status.v1",
        "execution_pattern": "inline",
        "data_classification": "public_site_content",
        "storage_mode": "result_only",
        "retention_ttl": 86400,
        "timeout_seconds": 20,
        "retry_max": 0,
        "policy": {"allow_fallback": True},
        "input": {
            "contract_version": "site_knowledge_status.v1",
            "include_coverage": True,
            "write_posture": "suggestion_only",
        },
    }


def test_typed_delete_and_fresh_status_through_signed_runtime(tmp_path: Path) -> None:
    """Real ingress, queue, worker, replay and SQL; no external provider calls."""
    database_url, settings, runtime_queue, client = _build_client(
        tmp_path, settings_overrides={"site_knowledge_comments_enabled": True}
    )
    worker = RuntimeService(
        database_url, settings=settings, providers={}, runtime_queue=runtime_queue
    )
    sync = _sync_payload()
    sync["input"]["documents"][0]["post_type"] = "page"
    sync["input"]["comments"] = [
        {
            "comment_id": 987,
            "post_id": 123,
            "comment_status": "approved",
            "content_excerpt": "Public associated comment evidence",
            "content_hash": "comment-987",
        }
    ]
    _execute(client, sync, idempotency_key="typed-initial-sync")
    assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"

    def presence(key: str, *, site_id: str = "site_alpha", key_id: str = "key_default"):
        payload = _status_payload()
        payload["input"]["source_items"] = [
            {"source_type": "page", "source_id": 123},
            {"source_type": "post", "source_id": 123},
            {"source_type": "comment", "source_id": 987},
        ]
        response = _execute(client, payload, idempotency_key=key, site_id=site_id, key_id=key_id)
        assert response["status_code"] == 200
        return response["json"]["data"]["result"]["source_presence"]

    before = presence("typed-status-before")
    assert before["storage_scope"] == "relational_index" and before["requested_count"] == 3
    assert before["items"][0]["public_document_present"]
    assert before["items"][0]["associated_comment_document_count"] == 1
    assert before["items"][1]["document_present"] is False
    beta = presence("typed-beta-status", site_id="site_beta", key_id="key_beta")
    assert not any(item["document_present"] for item in beta["items"])

    deletion = _sync_payload()
    deletion["input"] = {
        "contract_version": "site_knowledge_sync.v1",
        "sync_mode": "delete",
        "source_items": [{"source_type": "page", "source_id": 123}],
        "operation_source": "admin_selected_delete",
        "write_posture": "suggestion_only",
        "direct_wordpress_write": False,
    }
    d0 = _execute(client, deletion, idempotency_key="typed-D0")["json"]["data"]
    assert d0["idempotent_replay"] is False
    assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
    after = presence("typed-status-after")
    assert all(
        not item["document_present"] and item["stored_chunk_count"] == 0 for item in after["items"]
    )
    assert after["items"][0]["associated_comment_stored_chunk_count"] == 0

    # A later, already-dispatched producer can rebuild the same source. The
    # existing replay contract requires a distinct compensation attempt key.
    _execute(client, sync, idempotency_key="typed-old-writer-finishes")
    assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
    assert presence("typed-reinserted")["items"][0]["public_document_present"]
    replay_d0 = _execute(
        client, deletion, idempotency_key="typed-D0", nonce="typed-D0-replay-nonce"
    )["json"]["data"]
    assert replay_d0["run_id"] == d0["run_id"] and replay_d0["idempotent_replay"] is True
    assert worker.process_next_queued_run(timeout_seconds=0) is None
    assert presence("typed-after-d0-replay")["items"][0]["document_present"]
    c1 = _execute(client, deletion, idempotency_key="typed-C1")["json"]["data"]
    assert c1["run_id"] != d0["run_id"] and c1["idempotent_replay"] is False
    assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
    final = presence("typed-after-c1")
    assert final["items"][0]["document_present"] is False
    assert final["items"][0]["stored_chunk_count"] == 0
    assert final["items"][0]["associated_comment_document_count"] == 0
    assert final["items"][0]["associated_comment_stored_chunk_count"] == 0
    replay_c1 = _execute(
        client, deletion, idempotency_key="typed-C1", nonce="typed-C1-replay-nonce"
    )["json"]["data"]
    assert replay_c1["run_id"] == c1["run_id"] and replay_c1["idempotent_replay"] is True
    assert worker.process_next_queued_run(timeout_seconds=0) is None
    with get_session(database_url) as session:
        assert list(session.scalars(select(ProviderCallRecord))) == []
        assert list(session.scalars(select(CreditLedgerEntry))) == []


@pytest.mark.parametrize(
    "bad_input",
    [
        {"source_items": []},
        {"source_items": [{"source_type": "post", "source_id": True}]},
        {"source_items": [{"source_type": "text", "source_id": 123}]},
        {"source_items": [{"source_type": "page", "source_id": 123}], "post_ids": []},
    ],
)
def test_typed_invalid_delete_is_rejected_at_ingress_without_queue_or_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_input: dict[str, object]
) -> None:
    database_url, settings, queue, client = _build_client(tmp_path)
    calls = []
    for name in ("delete_site_index", "delete_post_indexes", "delete_source_index"):
        monkeypatch.setattr(SiteKnowledgeRepository, name, lambda *a, **k: calls.append(a))
    payload = _sync_payload()
    payload["input"] = {
        "contract_version": "site_knowledge_sync.v1",
        "sync_mode": "delete",
        "write_posture": "suggestion_only",
        **bad_input,
    }
    result = _execute(client, payload, idempotency_key="typed-invalid")
    assert result["status_code"] == 400
    assert result["json"]["error_code"] in {
        "site_knowledge.source_items_invalid",
        "site_knowledge.source_selector_conflict",
    }
    assert calls == []
    assert (
        RuntimeService(
            database_url, settings=settings, providers={}, runtime_queue=queue
        ).process_next_queued_run(timeout_seconds=0)
        is None
    )


@pytest.mark.parametrize("failure_stage", ["delete", "probe"])
def test_typed_delete_worker_failure_is_failed_not_completed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure_stage: str
) -> None:
    from app.domain.site_knowledge.backends import SiteKnowledgeBackendError

    database_url, settings, queue, client = _build_client(tmp_path)
    worker = RuntimeService(database_url, settings=settings, providers={}, runtime_queue=queue)
    _execute(client, _sync_payload(), idempotency_key="typed-failure-seed")
    assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
    calls = []

    class FailingBackend:
        def has_source_index(self, *args):
            calls.append("probe")
            if failure_stage == "probe":
                raise SiteKnowledgeBackendError("site_knowledge.zilliz_probe_failed", "synthetic")
            return False

        def delete_source_index(self, *args):
            calls.append("delete")
            raise SiteKnowledgeBackendError("site_knowledge.zilliz_delete_failed", "synthetic")

    monkeypatch.setattr(
        "app.domain.site_knowledge.service.build_vector_backend", lambda settings: FailingBackend()
    )
    payload = _sync_payload()
    payload["input"] = {
        "contract_version": "site_knowledge_sync.v1",
        "sync_mode": "delete",
        "source_items": [{"source_type": "post", "source_id": 123}],
        "write_posture": "suggestion_only",
    }
    queued = _execute(client, payload, idempotency_key="typed-failure-delete")["json"]["data"]
    processed = worker.process_next_queued_run(timeout_seconds=0)
    assert processed["run_id"] == queued["run_id"] and processed["status"] == "failed"
    failed = worker.get_run(queued["run_id"], site_id="site_alpha")
    assert failed["status"] == "failed"
    assert failed["error_code"] == f"site_knowledge.zilliz_{failure_stage}_failed"
    if failure_stage == "delete":
        assert calls == ["probe", "delete"]
        assert worker.get_run_result(queued["run_id"], site_id="site_alpha")["status"] == "failed"
    else:
        from app.domain.runtime.errors import RuntimeResultNotReadyError

        assert calls == ["probe"]
        with pytest.raises(RuntimeResultNotReadyError):
            worker.get_run_result(queued["run_id"], site_id="site_alpha")
    with get_session(database_url) as session:
        assert SiteKnowledgeRepository(session).source_presence(
            site_id="site_alpha", source_items=[("post", 123)]
        )[0]["document_present"]


def test_site_knowledge_search_input_helpers_bound_user_controlled_lists() -> None:
    assert (
        _normalize_search_query("  AI   摘要  " + ("x" * 900))
        == ("AI 摘要 " + ("x" * 900))[:MAX_SEARCH_QUERY_CHARS]
    )
    post_ids = _coerce_post_ids([1, "2", 1, 0, -3, *range(3, MAX_SYNC_POST_IDS + 50)])
    assert post_ids[0:3] == [1, 2, 3]
    assert len(post_ids) == MAX_SYNC_POST_IDS
    assert len(post_ids) == len(set(post_ids))
    assert _filter_string_list(
        ["post", "page", "post", "attachment", "comment", "page"],
        allowed=frozenset({"post", "page", "comment"}),
    ) == ["post", "page", "comment"]
    assert _normalize_result_granularity(None) == "chunk"
    assert _normalize_result_granularity("document") == "document"
    assert (
        _embedding_space_readiness(
            indexed_embedding_models=["tei:BAAI/bge-m3"],
            query_embedding_model="tei:BAAI/bge-m3",
        )["status"]
        == "ready"
    )
    assert embedding_space_id(provider_id="TEI", model_id="BAAI/bge-m3") == "tei:BAAI/bge-m3"
    assert _embedding_space_readiness(
        indexed_embedding_models=["tei:BAAI/bge-m3"],
        query_embedding_model="openai:BAAI/bge-m3",
    ) == {
        "status": "embedding_space_mismatch",
        "query_embedding_model": "openai:BAAI/bge-m3",
        "indexed_embedding_models": ["tei:BAAI/bge-m3"],
        "action": "rebuild_index_with_current_embedding_model",
    }


def test_document_result_granularity_keeps_best_chunk_and_collapses_duplicates() -> None:
    results, collapsed_count = _collapse_search_results_by_document(
        [
            {
                "post_id": 123,
                "source_type": "post",
                "source_id": 123,
                "chunk_index": 2,
                "score": 0.91,
                "chunk_text": "Best evidence chunk",
            },
            {
                "post_id": 123,
                "source_type": "post",
                "source_id": 123,
                "chunk_index": 0,
                "score": 0.82,
                "chunk_text": "Earlier chunk from the same post",
            },
            {
                "post_id": 456,
                "source_type": "page",
                "source_id": 456,
                "chunk_index": 0,
                "score": 0.78,
                "chunk_text": "Another document",
            },
        ]
    )

    assert [result["post_id"] for result in results] == [123, 456]
    assert results[0]["chunk_text"] == "Best evidence chunk"
    assert results[0]["document_key"] == "post:123"
    assert results[0]["matched_chunk_count"] == 2
    assert [chunk["chunk_index"] for chunk in results[0]["matched_chunks"]] == [2, 0]
    assert collapsed_count == 1


def test_site_knowledge_contract_rejects_unknown_result_granularity() -> None:
    with pytest.raises(
        SiteKnowledgeContractViolation,
        match="result_granularity must be chunk or document",
    ):
        validate_site_knowledge_runtime_contract(
            ability_name="npcink-cloud/site-knowledge-search",
            contract_version="site_knowledge_search.v1",
            input_payload={
                "contract_version": "site_knowledge_search.v1",
                "query": "document grouping",
                "result_granularity": "article",
                "write_posture": "suggestion_only",
            },
        )


def test_site_knowledge_contract_bounds_source_passages() -> None:
    payload = _search_payload("internal link anchor evidence")["input"]
    assert isinstance(payload, dict)

    payload["source_passages"] = ["bounded source"] * (MAX_SOURCE_PASSAGES + 1)
    with pytest.raises(SiteKnowledgeContractViolation) as too_many:
        validate_site_knowledge_runtime_contract(
            ability_name="npcink-cloud/site-knowledge-search",
            contract_version="site_knowledge_search.v1",
            input_payload=payload,
        )
    assert too_many.value.error_code == "site_knowledge.source_passages_too_many"

    payload["source_passages"] = ["valid", {"text": "not allowed"}]
    with pytest.raises(SiteKnowledgeContractViolation) as invalid_item:
        validate_site_knowledge_runtime_contract(
            ability_name="npcink-cloud/site-knowledge-search",
            contract_version="site_knowledge_search.v1",
            input_payload=payload,
        )
    assert invalid_item.value.error_code == "site_knowledge.source_passages_invalid"

    payload["source_passages"] = ["valid source passage"]
    payload["intent"] = "related_content"
    with pytest.raises(SiteKnowledgeContractViolation) as wrong_intent:
        validate_site_knowledge_runtime_contract(
            ability_name="npcink-cloud/site-knowledge-search",
            contract_version="site_knowledge_search.v1",
            input_payload=payload,
        )
    assert wrong_intent.value.error_code == "site_knowledge.source_passages_intent_not_allowed"


def test_toolbox_exact_sync_payload_queues_without_routing_fields(tmp_path: Path) -> None:
    _, _, _, client = _build_client(tmp_path)

    result = _execute(client, _sync_payload(), idempotency_key="sync-no-routing-fields")

    assert result["status_code"] == 200
    data = result["json"]["data"]
    assert data["status"] == "queued"
    assert data["provider_id"] == "site_knowledge"
    assert data["task_backend"]["polling_interval_sec"] == 5
    assert data["execution_context"]["ability_family"] == "knowledge"
    assert data["execution_context"]["execution_pattern"] == "whole_run_offload"
    assert data["execution_context"]["data_classification"] == "public_site_content"
    assert data["profile_id"] == "site-knowledge.managed"
    assert data["result"] == {}


def test_sync_remains_available_after_ordinary_ai_credits_are_exhausted(
    tmp_path: Path,
) -> None:
    database_url, _, _, client = _build_client(tmp_path)
    seed_site_auth(
        database_url,
        site_id="site_alpha",
        scopes=["runtime:execute", "runtime:read"],
        budgets={"max_ai_credits_per_period": 1},
    )

    search_result = _execute(
        client,
        _search_payload("consume the only ordinary credit"),
        idempotency_key="exhaust-credit-search",
    )
    sync_result = _execute(
        client,
        _sync_payload(),
        idempotency_key="sync-after-credit-exhaustion",
    )

    assert search_result["status_code"] == 200
    assert sync_result["status_code"] == 200
    assert sync_result["json"]["data"]["status"] == "queued"
    sync_run_id = sync_result["json"]["data"]["run_id"]
    with get_session(database_url) as session:
        sync_credit_entries = list(
            session.scalars(
                select(CreditLedgerEntry).where(CreditLedgerEntry.run_id == sync_run_id)
            )
        )
    assert sync_credit_entries == []


def test_status_remains_evidence_only_after_ai_credits_are_exhausted(
    tmp_path: Path,
) -> None:
    database_url, _, _, client = _build_client(tmp_path)
    seed_site_auth(
        database_url,
        site_id="site_alpha",
        scopes=["runtime:execute", "runtime:read"],
        budgets={"max_ai_credits_per_period": 1},
    )
    search_result = _execute(
        client,
        _search_payload("consume the only ordinary credit"),
        idempotency_key="exhaust-credit-before-status",
    )

    status_result = _execute(
        client,
        _status_payload(),
        idempotency_key="status-after-credit-exhaustion",
    )
    assert search_result["status_code"] == 200
    assert status_result["status_code"] == 200
    status_run_id = status_result["json"]["data"]["run_id"]
    with get_session(database_url) as session:
        status_meter_events = list(
            session.scalars(select(UsageMeterEvent).where(UsageMeterEvent.run_id == status_run_id))
        )
        status_credit_entries = list(
            session.scalars(
                select(CreditLedgerEntry).where(CreditLedgerEntry.run_id == status_run_id)
            )
        )
        status_provider_calls = list(
            session.scalars(
                select(ProviderCallRecord).where(ProviderCallRecord.run_id == status_run_id)
            )
        )

    assert [event.meter_key for event in status_meter_events] == ["runs"]
    assert status_meter_events[0].payload_json["ability_name"] == (
        "npcink-cloud/site-knowledge-status"
    )
    assert status_credit_entries == []
    assert status_provider_calls == []


def test_media_projection_sync_and_natural_language_search(
    tmp_path: Path, offline_embedding,
) -> None:
    embedding_provider = _FakeEmbeddingProvider()
    database_url, settings, runtime_queue, client = _build_client(
        tmp_path,
        providers={"fixture": embedding_provider},
    )
    _execute(client, _sync_payload(), idempotency_key="legacy-post-space-sync")
    RuntimeService(
        database_url,
        settings=settings,
        providers={"fixture": embedding_provider},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)
    with get_session(database_url) as session:
        session.execute(
            update(SiteKnowledgeChunk)
            .where(SiteKnowledgeChunk.source_type == "post")
            .values(embedding_model="deterministic:deterministic-v1")
        )
        session.commit()

    media_item = {
        "attachment_id": 501,
        "mime_type": "image/jpeg",
        "title": "Mountain lake at sunrise",
        "url": "https://example.test/uploads/mountain-lake.jpg",
        "modified_gmt": "2026-07-29 08:00:00",
        "alt": "",
        "caption": "",
        "description": "",
        "visual_summary": "清晨金色阳光照亮雪山和安静湖面",
        "visible_text": [],
        "subject_tags": ["雪山", "湖泊", "日出", "自然风景"],
        "alt_text_basis": "雪山、湖泊和金色晨光",
        "media_fingerprint": "media-501-revision-1",
        "vision_contract_version": "image_context_evidence.v1",
        "vision_source": "cloud_vision_model",
        "vision_model_id": "mqzj/gpt-5.4-mini",
        "vision_run_id": "run_vision_501",
        "confidence": 0.91,
        "uncertainty_flags": ["文字区域较小"],
    }

    def sync_media(*, idempotency_key: str) -> dict[str, object]:
        payload = _sync_payload()
        payload["input"] = {
            "contract_version": "site_knowledge_sync.v1",
            "sync_mode": "refresh",
            "post_ids": [501],
            "media_items": [media_item],
            "write_posture": "suggestion_only",
            "direct_wordpress_write": False,
        }
        sync_result = _execute(client, payload, idempotency_key=idempotency_key)
        run_id = sync_result["json"]["data"]["run_id"]
        RuntimeService(
            database_url,
            settings=settings,
            providers={"fixture": embedding_provider},
            runtime_queue=runtime_queue,
        ).process_next_queued_run(timeout_seconds=0)
        return RuntimeService(
            database_url,
            settings=settings,
            providers={"fixture": embedding_provider},
        ).get_run_result(run_id, site_id="site_alpha")

    worker_result = sync_media(idempotency_key="media-library-sync")
    assert worker_result["result"]["sync"]["indexed_documents"] == 1
    first_embedding_request_count = len(embedding_provider.requests)
    assert first_embedding_request_count >= 1

    status_result = _execute(
        client,
        {
            "ability_name": "npcink-cloud/site-knowledge-status",
            "contract_version": "site_knowledge_status.v1",
            "execution_pattern": "inline",
            "data_classification": "public_site_content",
            "storage_mode": "result_only",
            "input": {
                "contract_version": "site_knowledge_status.v1",
                "media_attachment_ids": [501],
                "write_posture": "suggestion_only",
            },
        },
        idempotency_key="media-evidence-status",
    )["json"]["data"]["result"]
    evidence_item = status_result["media_evidence_items"][0]
    assert evidence_item["attachment_id"] == 501
    assert evidence_item["media_fingerprint"] == "media-501-revision-1"
    assert evidence_item["visual_evidence"] == {
        "status": "ready",
        "contract_version": "image_context_evidence.v1",
        "source": "cloud_vision_model",
        "model_id": "mqzj/gpt-5.4-mini",
        "run_id": "run_vision_501",
        "visual_summary": "清晨金色阳光照亮雪山和安静湖面",
        "alt_text_basis": "雪山、湖泊和金色晨光",
        "visible_text": [],
        "subject_tags": ["雪山", "湖泊", "日出", "自然风景"],
        "confidence": 0.91,
        "uncertainty_flags": ["文字区域较小"],
        "requires_human_visual_check": True,
        "write_posture": "suggestion_only",
        "direct_wordpress_write": False,
    }

    unchanged_result = sync_media(idempotency_key="media-library-sync-unchanged")
    assert unchanged_result["result"]["sync"]["indexed_documents"] == 0
    assert unchanged_result["result"]["sync"]["unchanged_documents"] == 1
    assert len(embedding_provider.requests) == first_embedding_request_count

    previous_content_hash = evidence_item["content_hash"]
    media_item["alt"] = "清晨金色阳光下的雪山与湖泊"
    changed_result = sync_media(idempotency_key="media-library-sync-alt-change")
    assert changed_result["result"]["sync"]["indexed_documents"] == 1
    assert changed_result["result"]["sync"]["unchanged_documents"] == 0
    assert len(embedding_provider.requests) > first_embedding_request_count

    changed_status = _execute(
        client,
        {
            "ability_name": "npcink-cloud/site-knowledge-status",
            "contract_version": "site_knowledge_status.v1",
            "execution_pattern": "inline",
            "data_classification": "public_site_content",
            "storage_mode": "result_only",
            "input": {
                "contract_version": "site_knowledge_status.v1",
                "media_attachment_ids": [501],
                "write_posture": "suggestion_only",
            },
        },
        idempotency_key="media-evidence-status-after-alt-change",
    )["json"]["data"]["result"]["media_evidence_items"][0]
    assert changed_status["media_fingerprint"] == "media-501-revision-1"
    assert changed_status["content_hash"] != previous_content_hash

    result = _execute(
        client,
        _search_payload(
            "清晨雪山湖泊",
            intent="media_library_search",
            source_types=["media"],
            post_types=["attachment"],
            result_granularity="document",
        ),
        idempotency_key="media-library-search",
    )["json"]["data"]["result"]

    assert result["status"] == "ready"
    assert result["intent"] == "media_library_search"
    assert result["results"][0]["source_type"] == "media"
    assert result["results"][0]["source_id"] == 501
    assert result["results"][0]["suggested_use"] == "media_library_candidate"
    assert result["results"][0]["url"].endswith("/mountain-lake.jpg")


def test_sync_then_search_and_status_coverage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    offline_embedding,
) -> None:
    quota_lookups = []
    resolve_limits = RuntimeService._resolve_site_knowledge_account_limit

    def observed_limits(self, *, repository, site_id):
        quota_lookups.append(site_id)
        return resolve_limits(self, repository=repository, site_id=site_id)

    monkeypatch.setattr(RuntimeService, "_resolve_site_knowledge_account_limit", observed_limits)
    database_url, settings, runtime_queue, client = _build_client(
        tmp_path,
        providers={"fixture": _FakeEmbeddingProvider()},
    )
    sync_result = _execute(client, _sync_payload(), idempotency_key="sync-then-search")
    run_id = sync_result["json"]["data"]["run_id"]

    queued_status = _execute(
        client,
        {
            "ability_name": "npcink-cloud/site-knowledge-status",
            "contract_version": "site_knowledge_status.v1",
            "execution_pattern": "inline",
            "data_classification": "public_site_content",
            "storage_mode": "result_only",
            "input": {
                "contract_version": "site_knowledge_status.v1",
                "include_coverage": True,
                "post_ids": [123, "123", 999, 0, -1],
                "write_posture": "suggestion_only",
            },
        },
        idempotency_key="status-while-sync-queued",
    )["json"]["data"]["result"]
    assert queued_status["status"] == "syncing"
    assert queued_status["contract_version"] == "site_knowledge_status.v1"
    assert queued_status["ownership"]["index_execution_owner"] == "cloud_service"
    assert queued_status["ownership"]["delivery_bridge_owner"] == "cloud_addon"
    assert queued_status["ownership"]["wordpress_write_owner"] == "local_wordpress_host"
    assert queued_status["truth_boundaries"]["cloud_is_index_truth"] is True
    assert queued_status["truth_boundaries"]["cloud_is_freshness_truth"] is True
    assert queued_status["truth_boundaries"]["cloud_is_diagnostics_truth"] is True
    assert queued_status["truth_boundaries"]["cloud_is_wordpress_control_plane"] is False
    assert queued_status["truth_boundaries"]["cloud_creates_wordpress_writes"] is False
    assert queued_status["active_run"]["run_id"] == run_id
    assert queued_status["progress"]["stage"] == "queued"

    worker = RuntimeService(
        database_url,
        settings=settings,
        providers={"fixture": _FakeEmbeddingProvider()},
        runtime_queue=runtime_queue,
    )
    processed = worker.process_next_queued_run(timeout_seconds=0)

    assert processed == {
        "run_id": run_id,
        "status": "succeeded",
        "trace_id": sync_result["json"]["data"]["trace_id"],
    }
    worker_result = RuntimeService(
        database_url,
        settings=settings,
        providers={"fixture": _FakeEmbeddingProvider()},
    ).get_run_result(run_id, site_id="site_alpha")
    assert worker_result["result"]["contract_version"] == "site_knowledge_sync.v1"
    assert worker_result["result"]["ownership"]["index_lifecycle_owner"] == "cloud_service"
    assert worker_result["result"]["ownership"]["freshness_policy_owner"] == "cloud_service"
    assert worker_result["result"]["ownership"]["approval_owner"] == "local_wordpress_host"
    assert worker_result["result"]["truth_boundaries"]["cloud_owns_ability_registry"] is False
    assert worker_result["result"]["truth_boundaries"]["cloud_owns_workflow_registry"] is False
    assert worker_result["result"]["progress"]["stage"] == "completed"
    assert worker_result["result"]["progress"]["percent"] == 100

    with get_session(database_url) as session:
        document = session.scalar(
            select(SiteKnowledgeDocument).where(
                SiteKnowledgeDocument.site_id == "site_alpha",
                SiteKnowledgeDocument.post_id == 123,
            )
        )
        assert document is not None
        assert document.metadata_json["excerpt"] == ("Notes about Cloud managed site knowledge.")
        assert document.metadata_json["taxonomies"] == {
            "category": ["Cloud Runtime", "WordPress AI"],
            "post_tag": ["Site Knowledge", "Writing"],
        }

    search_result = _execute(
        client,
        _search_payload(
            "Cloud managed site knowledge",
            source_passages=[
                "Editors use Cloud managed site knowledge before applying reviewed links."
            ],
        ),
        idempotency_key="search-after-sync",
    )
    assert search_result["status_code"] == 200
    search_data = search_result["json"]["data"]["result"]
    assert search_data["artifact_type"] == "site_knowledge_results"
    assert search_data["write_posture"] == "suggestion_only"
    assert search_data["direct_wordpress_write"] is False
    assert search_data["rerank"]["status"] == "disabled"
    assert search_data["result_granularity"] == "chunk"
    assert search_data["result_grouping"]["strategy"] == "ranked_chunks"
    assert search_data["result_grouping"]["ranking_strategy"] == (
        "semantic_plus_bounded_lexical_topic_anchor"
    )
    assert search_data["result_grouping"]["duplicate_chunks_collapsed"] == 0
    assert search_data["evidence_gate"]["status"] == "passed"
    assert search_data["evidence_gate"]["allows_site_grounded_assertion"] is True
    assert search_data["results"][0]["post_id"] == 123
    assert search_data["results"][0]["suggested_use"] == "internal_link"
    assert search_data["results"][0]["insert_mode"] == "wordpress_local_only"
    assert search_data["results"][0]["anchor_text_candidates"]
    assert search_data["results"][0]["anchor_or_context"] == ("Cloud managed site knowledge")
    assert search_data["results"][0]["taxonomies"] == {
        "category": ["Cloud Runtime", "WordPress AI"],
        "post_tag": ["Site Knowledge", "Writing"],
    }
    assert search_data["results"][0]["internal_link_ranking"]["strategy"] == (
        "semantic_plus_bounded_lexical_topic_anchor"
    )
    assert search_data["results"][0]["internal_link_ranking"]["anchor_bonus"] == 0.06
    assert search_data["results"][0]["anchor_evidence"]["exact_source_passage_match"] is True
    assert search_data["results"][0]["candidate_relevance"] in {"strong", "review"}
    assert "placement_eligibility" not in search_data["results"][0]

    status_result = _execute(
        client,
        {
            "ability_name": "npcink-cloud/site-knowledge-status",
            "contract_version": "site_knowledge_status.v1",
            "execution_pattern": "inline",
            "data_classification": "public_site_content",
            "storage_mode": "result_only",
            "input": {
                "contract_version": "site_knowledge_status.v1",
                "include_coverage": True,
                "post_ids": [123, "123", 999, 0, -1],
                "write_posture": "suggestion_only",
            },
        },
        idempotency_key="status-after-sync",
    )
    assert quota_lookups == ["site_alpha"]  # Only the queued sync needs account quotas.
    status_data = status_result["json"]["data"]["result"]
    assert status_data["status"] == "ready"
    assert status_data["contract_version"] == "site_knowledge_status.v1"
    assert status_data["ownership"]["diagnostics_detail_owner"] == "cloud_service"
    assert status_data["ownership"]["final_write_owner"] == "local_wordpress_host"
    assert status_data["truth_boundaries"]["cloud_is_diagnostics_truth"] is True
    assert status_data["truth_boundaries"]["cloud_owns_local_approval"] is False
    assert status_data["coverage"]["indexed_posts"] == 1
    assert status_data["coverage"]["indexed_chunks"] >= 1
    assert status_data["coverage"]["post_type_coverage"] == {"post": None}
    assert status_data["coverage"]["source_type_coverage"] == {"post": None}
    assert status_data["coverage"]["post_type_counts"] == {"post": 1}
    assert status_data["coverage"]["source_type_counts"] == {"post": 1}
    assert status_data["coverage"]["coverage_basis"] == (
        "cloud_index_counts_without_whole_site_denominator"
    )
    assert status_data["coverage"]["indexed_post_ids"] == [123]
    assert status_data["coverage"]["indexed_post_ids_requested"] == 2

    status_without_coverage_flag = _execute(
        client,
        {
            "ability_name": "npcink-cloud/site-knowledge-status",
            "contract_version": "site_knowledge_status.v1",
            "execution_pattern": "inline",
            "data_classification": "public_site_content",
            "storage_mode": "result_only",
            "input": {
                "contract_version": "site_knowledge_status.v1",
                "post_ids": [123, 999],
                "write_posture": "suggestion_only",
            },
        },
        idempotency_key="status-post-ids-without-coverage-flag",
    )
    status_without_coverage_data = status_without_coverage_flag["json"]["data"]["result"]
    assert status_without_coverage_data["coverage"]["indexed_post_ids"] == [123]
    assert status_without_coverage_data["coverage"]["indexed_post_ids_requested"] == 2
    assert status_without_coverage_data["coverage"]["post_type_coverage"] == {}
    assert status_data["progress"]["stage"] == "completed"
    assert status_data["progress"]["percent"] == 100
    with get_session(database_url) as session:
        index_metric = session.query(SiteKnowledgeIndexJobMetric).one()
        search_metric = session.query(SiteKnowledgeSearchMetric).one()
        snapshots = session.query(SiteKnowledgeIndexSnapshot).all()
    assert index_metric.run_id == run_id
    assert index_metric.status == "succeeded"
    assert index_metric.indexed_documents == 1
    assert index_metric.indexed_chunks >= 1
    assert search_metric.status == "succeeded"
    assert search_metric.result_count >= 1
    assert search_metric.no_hit is False
    assert search_metric.query_hash
    assert "semantic search internal links" not in json.dumps(search_metric.filter_json or {})
    assert snapshots
    assert snapshots[-1].document_count == 1
    assert snapshots[-1].chunk_count >= 1


def test_related_content_defaults_to_unique_documents_and_excludes_current_post(
    tmp_path: Path,
    offline_embedding,
) -> None:
    database_url, settings, runtime_queue, client = _build_client(
        tmp_path,
        providers={"fixture": _FakeEmbeddingProvider()},
    )
    payload = _sync_payload()
    sync_input = payload["input"]
    assert isinstance(sync_input, dict)
    documents = sync_input["documents"]
    assert isinstance(documents, list)
    documents.append(
        {
            "post_id": 456,
            "post_type": "post",
            "post_status": "publish",
            "title": "WordPress vector search guide",
            "url": "https://example.test/wordpress-vector-search",
            "modified_gmt": "2026-06-03 03:00:00",
            "excerpt": "A practical vector search guide.",
            "content_excerpt": (
                "WordPress vector search improves related article discovery. " * 80
            ),
            "content_hash": "hash-wordpress-vector-search",
            "taxonomies": {
                "category": ["Vector Search"],
                "post_tag": ["WordPress"],
            },
        }
    )
    sync_input["post_ids"] = [123, 456]

    sync_result = _execute(client, payload, idempotency_key="sync-related-content")
    run_id = sync_result["json"]["data"]["run_id"]
    worker = RuntimeService(
        database_url,
        settings=settings,
        providers={"fixture": _FakeEmbeddingProvider()},
        runtime_queue=runtime_queue,
    )
    assert worker.process_next_queued_run(timeout_seconds=0) is not None

    result = _execute(
        client,
        _search_payload(
            "WordPress vector search",
            current_post_id=123,
            intent="related_content",
        ),
        idempotency_key=f"related-content-{run_id}",
    )["json"]["data"]["result"]

    assert result["result_granularity"] == "document"
    assert result["result_grouping"]["strategy"] == ("best_ranked_chunk_per_document")
    assert result["result_grouping"]["ranking_strategy"] == ("semantic_plus_bounded_title_topic")
    assert result["results"]
    assert {candidate["post_id"] for candidate in result["results"]} == {456}
    assert len({candidate["post_id"] for candidate in result["results"]}) == len(result["results"])
    assert result["results"][0]["taxonomies"] == {
        "category": ["Vector Search"],
        "post_tag": ["WordPress"],
    }
    assert result["results"][0]["related_content_ranking"]["strategy"] == (
        "semantic_plus_bounded_title_topic"
    )
    assert result["results"][0]["candidate_relevance"] in {"strong", "review"}
    assert "placement_eligibility" not in result["results"][0]


def test_internal_link_search_returns_exact_specific_source_anchor() -> None:
    result = _serialize_search_result(
        post_id=456,
        source_type="post",
        source_id=456,
        parent_post_id=0,
        chunk_index=0,
        title="WordPress 升级前的 PHP 兼容性检查",
        url="https://example.test/php-compatibility",
        chunk_text="升级 WordPress 前应在测试环境完成 PHP 兼容性检查和插件回归。",
        score=0.82,
        intent="internal_links",
        query="WordPress 7.0 升级检查",
        source_passages=["先处理运行环境，再完成 PHP 兼容性检查，然后逐项验证插件。"],
    )

    assert result["anchor_or_context"] == "PHP 兼容性检查"
    assert result["anchor_evidence"] == {
        "anchor_or_context": "PHP 兼容性检查",
        "basis": "exact_source_target_phrase",
        "source_passage_index": 0,
        "target_field": "title",
        "exact_source_passage_match": True,
    }


def test_internal_link_search_rejects_generic_or_full_title_anchor() -> None:
    generic = _serialize_search_result(
        post_id=457,
        source_type="post",
        source_id=457,
        parent_post_id=0,
        chunk_index=0,
        title="主题",
        url="https://example.test/topic",
        chunk_text="文章内容",
        score=0.75,
        intent="internal_links",
        source_passages=["这里是文章内容。"],
    )
    full_title = _serialize_search_result(
        post_id=458,
        source_type="post",
        source_id=458,
        parent_post_id=0,
        chunk_index=0,
        title="完整目标文章标题",
        url="https://example.test/full-title",
        chunk_text="没有其他共同短语。",
        score=0.75,
        intent="internal_links",
        source_passages=["完整目标文章标题"],
    )

    assert "anchor_or_context" not in generic
    assert "anchor_evidence" not in generic
    assert "anchor_or_context" not in full_title
    assert "anchor_evidence" not in full_title


def test_internal_link_search_rejects_partial_ascii_word_anchor() -> None:
    result = _serialize_search_result(
        post_id=459,
        source_type="post",
        source_id=459,
        parent_post_id=0,
        chunk_index=0,
        title="WordPres教程",
        url="https://example.test/partial-word",
        chunk_text="WordPres教程介绍主题设置。",
        score=0.75,
        intent="internal_links",
        source_passages=["WordPress 主题设置需要逐项检查。"],
    )

    assert result["anchor_or_context"] == "主题设置"
    assert "WordPres" not in result["anchor_or_context"]
    assert result["anchor_evidence"]["exact_source_passage_match"] is True


def test_document_search_returns_each_post_once_with_bounded_chunk_refs(
    tmp_path: Path, offline_embedding,
) -> None:
    embedding_provider = _FakeEmbeddingProvider()
    database_url, settings, runtime_queue, client = _build_client(
        tmp_path,
        providers={"fixture": embedding_provider},
    )
    sync_payload = _sync_payload()
    sync_input = sync_payload["input"]
    assert isinstance(sync_input, dict)
    documents = sync_input["documents"]
    assert isinstance(documents, list)
    document = documents[0]
    assert isinstance(document, dict)
    document["content_excerpt"] = " ".join(
        f"Document-level dedupe evidence section {index}." for index in range(240)
    )
    document["content_hash"] = "hash-document-level-dedupe"

    _execute(client, sync_payload, idempotency_key="document-granularity-sync")
    RuntimeService(
        database_url,
        settings=settings,
        providers={"fixture": embedding_provider},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)

    search_payload = _search_payload(
        "Document-level dedupe evidence",
        intent="writing_support_plan",
        result_granularity="document",
    )
    search_input = search_payload["input"]
    assert isinstance(search_input, dict)
    search_input["evidence_policy"] = {"min_score": 0, "required_sources": 1}
    result = _execute(
        client,
        search_payload,
        idempotency_key="document-granularity-search",
    )["json"]["data"]["result"]

    assert result["result_granularity"] == "document"
    assert len(result["results"]) == 1
    assert result["results"][0]["post_id"] == 123
    assert result["results"][0]["matched_chunk_count"] > 1
    assert (
        len(result["results"][0]["matched_chunks"]) == (result["results"][0]["matched_chunk_count"])
    )
    assert result["result_grouping"]["strategy"] == "best_ranked_chunk_per_document"
    assert result["result_grouping"]["duplicate_chunks_collapsed"] > 0
    assert result["result_grouping"]["returned_count"] == 1


@pytest.mark.parametrize("indexed_provider", ["deterministic", "tei", "openai"])
def test_search_fails_closed_when_index_and_query_embedding_spaces_differ(
    tmp_path: Path, indexed_provider: str,
) -> None:
    database_url, settings, runtime_queue, client = _build_client(tmp_path)
    _execute(client, _sync_payload(), idempotency_key="embedding-space-sync")
    RuntimeService(
        database_url,
        settings=settings,
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)
    if indexed_provider != "deterministic":
        with get_session(database_url) as session:
            session.execute(update(SiteKnowledgeChunk).values(embedding_model=f"{indexed_provider}:deterministic-v1"))
            session.commit()
    settings.site_knowledge_embedding_provider = "siliconflow"

    result = _execute(
        client,
        _search_payload(
            "WordPress embedding compatibility",
            intent="writing_support_plan",
            result_granularity="document",
        ),
        idempotency_key="embedding-space-search",
    )["json"]["data"]["result"]

    assert result["status"] == "not_ready"
    assert result["results"] == []
    assert result["evidence_gate"]["status"] == "insufficient_evidence"
    assert result["rerank"] == {
        "status": "skipped",
        "reason": "embedding_space_mismatch",
        "candidate_count": 0,
    }
    assert result["retrieval_readiness"] == {
        "status": "embedding_space_mismatch",
        "query_embedding_model": "siliconflow:deterministic-v1",
        "indexed_embedding_models": [f"{indexed_provider}:deterministic-v1"],
        "action": "rebuild_index_with_current_embedding_model",
    }
    assert result["result_grouping"]["returned_count"] == 0


def test_media_search_rejects_deterministic_placeholder_embeddings(
    tmp_path: Path,
) -> None:
    database_url, settings, runtime_queue, client = _build_client(tmp_path)
    payload = _sync_payload()
    payload["input"] = {
        "contract_version": "site_knowledge_sync.v1",
        "sync_mode": "refresh",
        "post_ids": [501],
        "media_items": [
            {
                "attachment_id": 501,
                "mime_type": "image/jpeg",
                "title": "Cat on a windowsill",
                "url": "https://example.test/uploads/cat.jpg",
                "modified_gmt": "2026-07-29 08:00:00",
                "visual_summary": "一只猫咪坐在窗台上",
                "subject_tags": ["猫咪", "宠物"],
                "media_fingerprint": "media-501-cat",
            }
        ],
        "write_posture": "suggestion_only",
        "direct_wordpress_write": False,
    }
    _execute(client, payload, idempotency_key="deterministic-media-sync")
    RuntimeService(
        database_url,
        settings=settings,
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)

    result = _execute(
        client,
        _search_payload(
            "猫咪",
            intent="media_library_search",
            source_types=["media"],
            post_types=["attachment"],
            result_granularity="document",
        ),
        idempotency_key="deterministic-media-search",
    )["json"]["data"]["result"]

    assert result["status"] == "not_ready"
    assert result["results"] == []
    assert result["evidence_gate"]["status"] == "insufficient_evidence"
    assert result["rerank"] == {
        "status": "skipped",
        "reason": "semantic_embedding_required",
        "candidate_count": 0,
    }
    assert result["retrieval_readiness"] == {
        "status": "semantic_embedding_required",
        "query_embedding_model": "deterministic:deterministic-v1",
        "indexed_embedding_models": ["deterministic:deterministic-v1"],
        "action": "configure_semantic_embedding_and_rebuild_index",
    }
    assert result["result_grouping"]["returned_count"] == 0
    assert result["result_grouping"]["duplicate_media_collapsed"] == 0
    assert result["result_grouping"]["ranking_strategy"] == "semantic_plus_bounded_lexical"


def test_site_knowledge_postgres_fallback_search_uses_chunk_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url, settings, _, _ = _build_client(tmp_path)
    captured: dict[str, object] = {}

    def _list_search_chunks(self: object, **kwargs: object) -> list[object]:
        captured.update(kwargs)
        return []

    monkeypatch.setattr(
        "app.domain.site_knowledge.repository.SiteKnowledgeRepository.list_search_chunks",
        _list_search_chunks,
    )

    with get_session(database_url) as session:
        service = SiteKnowledgeService(session, settings=settings)
        result = service.search(
            site_id="site_alpha",
            run_id="run-fallback-limit",
            input_payload={
                "contract_version": "site_knowledge_search.v1",
                "query": "AI 摘要" + ("x" * 800),
                "intent": "site_search",
                "max_results": 8,
                "filters": {"source_types": ["post", "post", "page"]},
                "write_posture": "suggestion_only",
            },
        )

    assert result["status"] == "ready"
    assert captured["limit"] == MAX_FALLBACK_SEARCH_CHUNKS
    assert captured["source_types"] == ["post", "page"]


def test_search_intents_return_product_workflow_metadata(tmp_path: Path) -> None:
    database_url, settings, runtime_queue, client = _build_client(tmp_path)
    _execute(client, _sync_payload(), idempotency_key="workflow-metadata-sync")
    RuntimeService(
        database_url,
        settings=settings,
        providers={},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)

    writing_context = _execute(
        client,
        _search_payload("Cloud managed writing context", intent="writing_context"),
        idempotency_key="workflow-writing-context",
    )["json"]["data"]["result"]
    assert writing_context["intent"] == "writing_context"
    assert writing_context["workflow_support"]["workflow"] == "writer_context_enrichment"
    assert writing_context["workflow_support"]["wordpress_write_owner"] == "wordpress_local"
    assert writing_context["results"][0]["context_role"] == "site_reference"
    assert writing_context["results"][0]["citation"]["post_id"] == 123
    assert writing_context["results"][0]["suggested_use"] == "reference_snippet"

    refresh = _execute(
        client,
        _search_payload("Cloud managed site knowledge", intent="refresh_suggestions"),
        idempotency_key="workflow-refresh-suggestions",
    )["json"]["data"]["result"]
    assert refresh["intent"] == "refresh_suggestions"
    assert refresh["workflow_support"]["workflow"] == "content_refresh_review"
    assert refresh["results"][0]["refresh_action"] == "review_for_update_or_merge"
    assert refresh["results"][0]["update_mode"] == "wordpress_local_only"
    assert refresh["results"][0]["suggested_use"] == "refresh_candidate"
    assert refresh["results"][0]["duplicate_check"]["preflight_action"] == (
        "review_existing_content_before_drafting"
    )


def test_search_intents_support_copilot_duplicate_and_cluster_workflows(
    tmp_path: Path,
    offline_embedding,
) -> None:
    database_url, settings, runtime_queue, client = _build_client(
        tmp_path,
        providers={"fixture": _FakeEmbeddingProvider()},
    )
    _execute(client, _sync_payload(), idempotency_key="high-value-workflows-sync")
    RuntimeService(
        database_url,
        settings=settings,
        providers={"fixture": _FakeEmbeddingProvider()},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)

    copilot = _execute(
        client,
        _search_payload("What has this site said about vector knowledge?", intent="site_search"),
        idempotency_key="site-content-copilot",
    )["json"]["data"]["result"]
    assert copilot["workflow_support"]["workflow"] == "site_content_copilot"
    assert copilot["workflow_support"]["cloud_output"] == "answer_sources"
    assert copilot["agent_handoff"]["handoff_type"] == "suggestion_only"
    assert copilot["agent_handoff"]["requires_local_approval"] is False
    assert copilot["agent_handoff"]["proposal_input"] == {}
    assert copilot["agent_handoff"]["direct_wordpress_write"] is False
    assert copilot["results"][0]["suggested_use"] == "answer_source"
    assert copilot["results"][0]["copilot_action"] == "answer_with_site_citation"
    assert copilot["results"][0]["answer_source"]["post_id"] == 123

    cluster = _execute(
        client,
        _search_payload("Cloud vector knowledge topic cluster", intent="related_content"),
        idempotency_key="topic-cluster-planning",
    )["json"]["data"]["result"]
    assert cluster["workflow_support"]["workflow"] == "topic_cluster_planning"
    assert cluster["workflow_support"]["cloud_output"] == "cluster_candidates"
    assert cluster["results"][0]["suggested_use"] == "topic_cluster_candidate"
    assert cluster["results"][0]["planning_mode"] == "wordpress_local_only"
    assert cluster["results"][0]["cluster_candidate"]["post_id"] == 123


def test_high_value_intents_return_advisory_product_metadata(tmp_path: Path) -> None:
    payload = _sync_payload()
    input_payload = payload["input"]
    assert isinstance(input_payload, dict)
    input_payload["comments"] = [
        {
            "comment_id": 987,
            "post_id": 123,
            "comment_status": "approved",
            "created_gmt": "2026-06-03 03:00:00",
            "url": "https://example.test/cloud-vector-launch#comment-987",
            "content_excerpt": "Can BGE-M3 improve Chinese and English semantic search?",
            "content_hash": "comment-faq-hash-987",
        }
    ]
    database_url, settings, runtime_queue, client = _build_client(
        tmp_path,
        settings_overrides={"site_knowledge_comments_enabled": True},
    )
    _execute(client, payload, idempotency_key="high-value-intents-sync")
    RuntimeService(
        database_url,
        settings=settings,
        providers={},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)

    faq = _execute(
        client,
        _search_payload(
            "Chinese English semantic search questions",
            intent="faq_candidates",
            source_types=["comment"],
        ),
        idempotency_key="faq-candidates-search",
    )["json"]["data"]["result"]
    assert faq["workflow_support"]["workflow"] == "faq_candidate_mining"
    assert faq["results"][0]["source_type"] == "comment"
    assert faq["results"][0]["suggested_use"] == "faq_candidate"
    assert faq["results"][0]["faq_candidate"]["source_signal"] == ("approved_comment_question")
    assert faq["results"][0]["faq_mode"] == "wordpress_local_only"

    gap = _execute(
        client,
        _search_payload(
            "What content is missing for vector indexing?",
            intent="content_gap_analysis",
        ),
        idempotency_key="content-gap-search",
    )["json"]["data"]["result"]
    assert gap["workflow_support"]["workflow"] == "content_gap_analysis"
    assert gap["workflow_support"]["cloud_output"] == "gap_evidence"
    assert gap["agent_handoff"]["agent_id"] == "site_knowledge_suggestion_agent"
    assert gap["agent_handoff"]["triggering_ability"] == ("npcink-cloud/site-knowledge-search")
    assert gap["agent_handoff"]["triggering_contract"] == "site_knowledge_search.v1"
    assert gap["agent_handoff"]["handoff_type"] == "proposal_input"
    assert gap["agent_handoff"]["handoff_owner"] == "wordpress_local"
    assert gap["agent_handoff"]["local_handoff_owner"] == "wordpress_local"
    assert gap["agent_handoff"]["requires_local_approval"] is True
    assert gap["agent_handoff"]["direct_wordpress_write"] is False
    assert gap["agent_handoff"]["execution_pattern"] == "inline"
    assert gap["agent_handoff"]["storage_mode"] == "result_only"
    assert gap["agent_handoff"]["evidence_requirements"]["no_hit_policy"] == "abstain"
    assert "local_approval_required" in gap["agent_handoff"]["stop_conditions"]
    assert "article_write_plan_generation" in gap["agent_handoff"]["forbidden_actions"]
    assert gap["agent_handoff"]["fail_closed_behavior"] == (
        "return_suggestion_only_without_wordpress_write"
    )
    assert gap["agent_handoff"]["proposal_input"]["workflow"] == "content_gap_analysis"
    assert gap["agent_handoff"]["proposal_input"]["local_next_action"] == (
        "review_content_gap_before_local_plan"
    )
    assert gap["agent_handoff"]["proposal_input"]["evidence_refs"][0]["post_id"] == 123
    assert gap["results"][0]["suggested_use"] == "gap_evidence"
    assert gap["results"][0]["gap_signal"]["signals"] == [
        "semantic_near_match",
        "coverage_review_needed",
    ]
    assert gap["results"][0]["planning_mode"] == "wordpress_local_only"

    duplicate = _execute(
        client,
        _search_payload("Cloud vector launch notes draft", intent="duplicate_check"),
        idempotency_key="duplicate-check-search",
    )["json"]["data"]["result"]
    assert duplicate["workflow_support"]["workflow"] == "publish_preflight_duplicate_check"
    assert duplicate["workflow_support"]["cloud_output"] == ("duplicate_or_conflict_candidates")
    assert duplicate["results"][0]["suggested_use"] == "duplicate_or_conflict_candidate"
    assert duplicate["results"][0]["duplicate_check"]["review_mode"] == ("wordpress_local_only")
    assert duplicate["direct_wordpress_write"] is False


def test_writing_support_plan_returns_pre_draft_assistance_without_article_generation(
    tmp_path: Path,
) -> None:
    database_url, settings, runtime_queue, client = _build_client(tmp_path)
    _execute(client, _sync_payload(), idempotency_key="writing-support-plan-sync")
    RuntimeService(
        database_url,
        settings=settings,
        providers={},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)

    support = _execute(
        client,
        _search_payload(
            "How should I prepare a useful article about Cloud vector knowledge?",
            intent="writing_support_plan",
        ),
        idempotency_key="writing-support-plan-search",
    )["json"]["data"]["result"]

    assert support["intent"] == "writing_support_plan"
    assert support["workflow_support"] == {
        "workflow": "writer_preparation_support",
        "wordpress_write_owner": "wordpress_local",
        "cloud_output": "pre_draft_support_plan",
        "writing_assistance_owner": "wordpress_local_writer",
    }
    assert support["direct_wordpress_write"] is False
    assert support["write_posture"] == "suggestion_only"
    assert support["results"][0]["suggested_use"] == "writing_support_evidence"
    assert support["results"][0]["planning_mode"] == "wordpress_local_only"
    writing_support = support["results"][0]["writing_support"]
    assert writing_support["evidence_source"]["post_id"] == 123
    assert writing_support["writer_next_action"] == "use_as_preparation_material_before_drafting"
    assert writing_support["pre_draft_tasks"] == [
        "verify_facts_against_source",
        "decide_expand_existing_or_write_new_coverage",
        "collect_internal_link_and_media_candidates",
    ]
    assert writing_support["blocked_outputs"] == [
        "article_body",
        "article_title",
        "seo_copy",
        "article_write_plan",
        "full_article_draft",
        "ready_to_publish_content",
        "auto_publish_instruction",
        "direct_wordpress_write",
    ]


_VL_SETTINGS = {
    "site_knowledge_embedding_provider": "siliconflow",
    "site_knowledge_embedding_model": VL_MODEL,
    "site_knowledge_embedding_dimensions": VL_DIMENSIONS,
    "siliconflow_provider_enabled": True,
    "siliconflow_api_key": "synthetic",
}


def test_signed_minimal_site_search_uses_only_cloud_pricing(tmp_path: Path) -> None:
    provider = _FakeEmbeddingProvider(provider_id="siliconflow")
    url, _, _, client = _build_client(tmp_path, providers={"siliconflow": provider})
    payload = {
        "ability_name": "npcink-cloud/site-knowledge-search",
        "contract_version": "site_knowledge_search.v1",
        "execution_pattern": "inline",
        "input": {"query": "站内资料", "write_posture": "suggestion_only"},
    }
    first = _execute(client, payload)
    assert first["status_code"] == 200
    data = first["json"]["data"]
    replay = _execute(client, payload, nonce="minimal-search-replay")["json"]["data"]
    assert replay["run_id"] == data["run_id"]
    with get_session(url) as session:
        run = session.scalars(select(RunRecord)).one()
        assert run.run_id == data["run_id"] and run.site_id == "site_alpha"
        assert run.profile_id == "site-knowledge.managed" and run.execution_kind == "knowledge"
        assert "embedding_price_cny" not in run.policy_json
        assert not provider.requests
        assert session.scalar(select(ProviderBudgetClaim)) is None
        assert session.scalar(select(ProviderCallRecord)) is None
        assert data["status"] == replay["status"] == "succeeded"
        assert data["result"]["direct_wordpress_write"] is False
        assert data["result"]["evidence_gate"]["allows_site_grounded_assertion"] is False


@pytest.mark.parametrize(
    "limits", [None, {"daily_cny": 1}, {"monthly_cny": 5}, {"daily_cny": 1, "monthly_cny": 5}]
)
def test_signed_vl_refuses_before_commercial_admission(tmp_path, monkeypatch, limits):
    provider = _FakeEmbeddingProvider(provider_id="siliconflow")
    url, _, queue, client = _build_client(
        tmp_path,
        settings_overrides=_VL_SETTINGS,
        providers={"siliconflow": provider},
    )
    if limits:
        with get_session(url) as session:
            session.add(
                ServiceSetting(
                    setting_id="provider_account_spend_budget",
                    setting_kind="runtime",
                    enabled=True,
                    status="ready",
                    config_json={"providers": {"siliconflow": limits}},
                )
            )
            session.commit()
    monkeypatch.setattr(
        CommercialService,
        "authorize_runtime_request",
        lambda *a, **kw: pytest.fail("unexpected commercial authorization"),
    )
    payload = _search_payload("needle")
    forged = _execute(
        client,
        {
            **payload,
            "policy": {"embedding_price_cny": {"price_input": 0, "max_input_tokens": 1}},
        },
        idempotency_key="client-quote",
    )
    assert forged["status_code"] == 422
    (error,) = forged["json"]["detail"]
    assert error["type"] == "extra_forbidden"
    assert error["loc"] == ["body", "policy", "embedding_price_cny"]
    payload["input"].update(sync_mode="delete", embedding_price_cny={"price_input": 0})
    for key, body in (
        ("injected", payload),
        ("search", _native_articles()),
        ("sync", _sync_payload()),
    ):
        response = _execute(client, body, idempotency_key=key)
        assert response["status_code"] == 503
        assert response["json"]["error_code"] == "provider.budget_configuration_missing"
    assert queue.consume(0) is None and not provider.requests
    with get_session(url) as session:
        for model in (
            RunRecord,
            UsageMeterEvent,
            CreditLedgerEntry,
            ProviderBudgetClaim,
            ProviderCallRecord,
        ):
            assert session.scalar(select(model)) is None


@pytest.mark.parametrize("failed", [False, True])
def test_signed_vl_replays_before_refusal_and_allows_maintenance(tmp_path, failed):
    provider = _FakeEmbeddingProvider(provider_id="siliconflow")
    providers = {"siliconflow": provider}
    url, settings, queue, client = _build_client(
        tmp_path,
        providers=providers,
        settings_overrides={
            **_VL_SETTINGS,
            "site_knowledge_embedding_model": "BAAI/bge-m3",
            "site_knowledge_embedding_dimensions": 1024,
        }
        if failed
        else {},
    )
    payload = _sync_payload() if failed else _search_payload("needle")
    first = _execute(client, payload)["json"]["data"]
    if failed:
        worker = RuntimeService(url, settings=settings, providers=providers, runtime_queue=queue)
        assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "failed"
    settings = settings.model_copy(update=_VL_SETTINGS)
    client = TestClient(
        create_app(
            CloudServices(
                settings=settings,
                providers=providers,
                runtime_queue=queue,
            )
        )
    )
    replay = _execute(client, payload, nonce="replay-old")["json"]["data"]
    assert replay["idempotent_replay"] and replay["run_id"] == first["run_id"]
    assert replay["status"] == ("failed" if failed else "succeeded")
    assert _execute(client, payload, idempotency_key="new")["status_code"] == 503
    assert queue.consume(0) is None
    status = _execute(client, _status_payload(), idempotency_key="status")
    assert status["json"]["data"]["status"] == "succeeded"
    deletion = _sync_payload()
    deletion["input"] = {
        "contract_version": "site_knowledge_sync.v1",
        "sync_mode": "delete",
        "source_items": [{"source_type": "post", "source_id": 123}],
        "operation_source": "admin_selected_delete",
        "write_posture": "suggestion_only",
        "direct_wordpress_write": False,
    }
    assert _execute(client, deletion, idempotency_key="delete")["status_code"] == 200
    worker = RuntimeService(url, settings=settings, providers=providers, runtime_queue=queue)
    assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
    assert not provider.requests


def _native_articles() -> dict[str, object]:
    payload = _search_payload("needle", intent="site_search", result_granularity="document")
    payload["input"] = {
        "contract_version": "site_knowledge_search.v1",
        "search_surface": "wordpress_native_articles_v1",
        "query": "needle",
        "intent": "site_search",
        "result_granularity": "document",
        "max_results": 5,
        "filters": {"post_types": ["post"], "source_types": ["post"], "status": ["publish"]},
        "write_posture": "suggestion_only",
        "direct_wordpress_write": False,
    }
    return payload


def test_signed_native_articles_rejects_client_rerank_quote(tmp_path: Path):
    url, _, _, client = _build_client(tmp_path)
    payload = _native_articles()
    payload.setdefault("policy", {})["rerank_price_cny"] = {"price_input": 0}
    response = _execute(client, payload)
    assert response["status_code"] in (400, 422), response
    with get_session(url) as session:
        assert session.scalar(select(RunRecord)) is None


def test_signed_native_articles_rejects_mismatched_surface_before_admission(tmp_path: Path):
    url, _, _, client = _build_client(tmp_path)
    for i, patch in enumerate(
        (
            {"search_surface": None},
            {"search_surface": "unknown"},
            {"intent": "related_content"},
            {"result_granularity": "chunk"},
            {"filters": {"source_types": ["media"]}},
            {"max_results": 51},
            {"max_results": True},
        )
    ):
        payload = _native_articles()
        payload["input"].update(patch)
        response = _execute(client, payload, idempotency_key=f"invalid-article-{i}")
        assert response["status_code"] == 400
        assert response["json"]["error_code"] == "site_knowledge.search_surface_invalid"
    with get_session(url) as session:
        assert session.scalar(select(RunRecord)) is None


@pytest.mark.parametrize(
    "mode,exact,semantic,ids,calls,status,reason",
    [
        ("disabled", 0, 0, [], [], "skipped", "no_candidates"),
        ("disabled", 0, 52, list(range(1, 51)), [], "disabled", ""),
        ("disabled", 2, 4, [1, 2, 3, 4, 5], [], "disabled", ""),
        ("ok", 1, 0, [1], [], "skipped", "not_enough_candidates"),
        ("ok", 1, 1, [1, 2], [], "skipped", "not_enough_candidates"),
        ("ok", 1, 2, [1, 3, 2], [2], "applied", ""),
        ("ok", 2, 1, [2, 1, 3], [2], "applied", ""),
        ("ok", 2, 4, [2, 1, 6, 5, 4], [2, 4], "applied", ""),
        ("timeout", 2, 4, [1, 2, 3, 4, 5], [2, 4], "failed", "timeout"),
        ("bad", 0, 2, [1, 2], [2], "failed", "invalid_response"),
        ("no_transport", 2, 4, [1, 2, 3, 4, 5], [], "failed", "provider_error"),
        ("drift", 2, 4, [1, 2, 3, 4, 5], [], "failed", "provider_error"),
        ("zero", 2, 0, [2, 1], [2], "applied", ""),
        ("unpriced", 2, 4, [1, 2, 3, 4, 5], [], "disabled", ""),
        ("no_limits", 2, 4, [1, 2, 3, 4, 5], [], "failed", "provider_error"),
        ("unknown", 2, 0, [2, 1], [2], "applied", ""),
        ("503", 2, 4, [1, 2, 3, 4, 5], [2], "failed", "provider_error"),
    ],
)
def test_signed_native_article_projection(
    tmp_path,
    monkeypatch,
    mode,
    exact,
    semantic,
    ids,
    calls,
    status,
    reason,
):
    observed = []

    def search(**kwargs):
        assert kwargs["site_id"] == "site_alpha"
        assert kwargs["source_types"] == kwargs["post_types"] == ["post"]
        assert kwargs["statuses"] == ["publish"]
        hits = [
            VectorSearchHit(
                i,
                "post",
                i,
                0,
                0,
                "post",
                "publish",
                "private title",
                "https://example.test/",
                "private body needle" if i <= exact else "private body",
                0.9,
            )
            for i in range(1, exact + semantic + 1)
        ]
        if hits:
            hits.append(replace(hits[0], chunk_index=1))
        hits.append(VectorSearchHit(99, "post", 99, 0, 0, "post", "publish", "", "", "", 0.01))
        return hits

    def transport(req):
        assert req.method == "POST" and req.url.path == "/v1/rerank"
        count = len(json.loads(req.content)["documents"])
        with get_session(url) as session:
            assert session.query(ProviderBudgetClaim).filter_by(status="claimed").count() == 2
        observed.append(count)
        if mode == "503":
            return httpx.Response(503)
        if mode == "timeout" and len(observed) == 2:
            raise httpx.ReadTimeout("private error")
        return httpx.Response(200, json={
            "results": [] if mode == "bad" else [
                {"index": i, "relevance_score": i / count} for i in range(count)
            ],
            "meta": {"tokens": {} if mode == "unknown" else {"input_tokens": 30},
                     "billed_units": {"input_tokens": 99}},
        })

    monkeypatch.setattr(
        "app.domain.site_knowledge.service.build_vector_backend",
        lambda _: SimpleNamespace(search=search),
    )
    url, settings, _, client = _build_client(tmp_path)
    provider = "siliconflow"
    if mode != "disabled":
        model = "Qwen/Qwen3-Reranker-0.6B"
        ProviderConnectionAdminService(url, settings).save_connection({
            "connection_id": "sf_rank", "provider_type": "rerank_provider",
            "provider_id": provider, "enabled": True, "credential": "synthetic",
            "base_url": "https://api.siliconflow.cn/v1", "config": {"model_id": model},
            "capability_ids": ["site_knowledge_rerank"],
            "runtime_profile_ids": ["site-knowledge.rerank"],
        })
        assert apply_provider_connection_runtime_settings(settings).rerank_count == 1
        with get_session(url) as session:
            route = provider_connection_route(session.get(ProviderConnection, "sf_rank")).identity
            if mode != "no_limits":
                session.add(ServiceSetting(
                    setting_id="provider_account_spend_budget", setting_kind="runtime",
                    enabled=True, status="ready", config_json={"providers": {
                        provider: {"daily_cny": 1, "monthly_cny": 5},
                    }},
                ))
                session.commit()
        original = RuntimeService._build_site_knowledge_policy
        def freeze(self, request):
            policy = original(self, request)
            assert "rerank_price_cny" not in policy
            if mode != "unpriced":
                policy["rerank_price_cny"] = {
                    "unit": "per_million_tokens_cny", "price_input": 0 if mode == "zero" else 2,
                    "revision": "synthetic",
                    "source": "operator_rerank_price_cny", "model_id": model,
                    "max_input_tokens": 2048, "route": "wrong" if mode == "drift" else route,
                }
            return policy
        monkeypatch.setattr(RuntimeService, "_build_site_knowledge_policy", freeze)
        if mode != "no_transport":
            monkeypatch.setattr(
                "app.domain.site_knowledge.rerankers.SiliconFlowSiteKnowledgeReranker",
                lambda: SiliconFlowSiteKnowledgeReranker(httpx.MockTransport(transport)),
            )
    queries = []
    embed = SiteKnowledgeService._embed_text

    def count_query(self, text, **kwargs):
        queries.append(text)
        return embed(self, text, **kwargs)

    monkeypatch.setattr(SiteKnowledgeService, "_embed_text", count_query)
    if mode == "unpriced":
        monkeypatch.setattr(
            "app.domain.runtime.provider_execution.RuntimeProviderExecutionService.execute_rerank_group",
            lambda *args, **kwargs: pytest.fail("unexpected native rerank attempt"),
        )
    payload = _native_articles()
    if semantic == 52:
        payload["input"]["max_results"] = 50
    data = _execute(client, payload)["json"]["data"]
    assert data["status"] == "succeeded" and data["run_id"]
    rank = {"status": status, "candidate_count": exact + semantic}
    if reason:
        rank["reason"] = reason
    if status == "applied":
        rank["provider"] = provider
    if status == "failed":
        rank["fallback"] = "vector_order"
    assert data["result"] == {
        "status": "ready",
        "intent": "site_search",
        "result_granularity": "document",
        "search_surface": "wordpress_native_articles_v1",
        "rerank": rank,
        "write_posture": "suggestion_only",
        "direct_wordpress_write": False,
        "results": [{"post_id": i, "source_id": i, "source_type": "post"} for i in ids],
    }
    assert "private" not in json.dumps(data)
    replay = _execute(client, payload, nonce="native-replay")["json"]["data"]
    assert replay == {**data, "idempotent_replay": True}
    assert queries == [payload["input"]["query"]]
    assert observed == calls
    with get_session(url) as session:
        claims = session.query(ProviderBudgetClaim).all()
        assert len(claims) == 2 * len(calls)
        assert all(c.status == "reconciled" for c in claims)
        records = session.query(ProviderCallRecord).filter_by(provider_id=provider).all()
        assert len(records) == len(calls)
        known = len(calls) if mode in ("ok", "zero") else int(mode == "timeout")
        assert sum(r.tokens_in for r in records) == 30 * known
        amount = 0 if mode == "zero" else 0.00006
        actual = [c.actual_cost for c in claims if c.actual_cost is not None]
        assert actual == [amount] * (2 * known)
        occupied = known * amount + (len(calls) - known) * 0.004096
        assert list(session.scalars(select(ProviderBudgetCounter.reserved_cost))) == pytest.approx(
            [occupied, occupied] if calls else []
        )
        assert list(session.scalars(select(UsageMeterEvent.quantity).where(
            UsageMeterEvent.meter_key == "cost_cny"
        ))) == [amount] * known


def test_signed_native_articles_sql_projection_and_failure(tmp_path, monkeypatch):
    url, settings, queue, client = _build_client(tmp_path)
    _execute(client, _sync_payload(), idempotency_key="seed-article")
    worker = RuntimeService(url, settings=settings, providers={}, runtime_queue=queue)
    assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
    payload = _native_articles()
    payload["input"]["query"] = "Cloud managed site knowledge"
    data = _execute(client, payload, idempotency_key="read-article")["json"]["data"]
    assert data["result"]["results"] == [{"post_id": 123, "source_id": 123, "source_type": "post"}]
    assert "launch notes" not in json.dumps(data)
    ordinary = _search_payload("Cloud managed site knowledge", intent="site_search")
    full = _execute(client, ordinary, idempotency_key="ordinary")["json"]["data"]["result"]
    assert "search_surface" not in full and full["results"][0]["chunk"]

    def malformed(**kwargs):
        return [VectorSearchHit(123, "post", 456, 0, 0, "post", "publish", "", "", "private", 1)]

    monkeypatch.setattr(
        "app.domain.site_knowledge.service.build_vector_backend",
        lambda _: SimpleNamespace(search=malformed),
    )
    failed = _execute(client, payload, idempotency_key="bad-identity")["json"]["data"]
    assert failed["status"] == "failed" and not failed.get("result")
    with get_session(url) as session:
        metric = session.scalar(
            select(SiteKnowledgeSearchMetric).where(
                SiteKnowledgeSearchMetric.run_id == failed["run_id"],
            )
        )
        assert metric.status == "failed" and metric.error_code == "site_knowledge.invalid_article"
        assert metric.no_hit is False


def test_empty_index_search_returns_ready_empty_results(tmp_path: Path) -> None:
    database_url, _, _, client = _build_client(tmp_path)

    result = _execute(client, _search_payload("nothing indexed"), idempotency_key="empty-search")

    assert result["status_code"] == 200
    data = result["json"]["data"]["result"]
    assert data["status"] == "ready"
    assert data["results"] == []
    assert data["evidence_gate"]["status"] == "insufficient_evidence"
    assert data["evidence_gate"]["no_hit_policy"] == "abstain"
    assert data["evidence_gate"]["allows_site_grounded_assertion"] is False
    assert "do not invent site-specific facts" in data["evidence_gate"]["guidance"]
    assert data["direct_wordpress_write"] is False
    with get_session(database_url) as session:
        metric = session.query(SiteKnowledgeSearchMetric).one()
    assert metric.no_hit is True
    assert metric.result_count == 0
    assert metric.query_hash
    assert metric.query_chars == len("nothing indexed")


def test_site_knowledge_index_is_isolated_by_site_id(tmp_path: Path) -> None:
    database_url, settings, runtime_queue, client = _build_client(tmp_path)
    _execute(client, _sync_payload(), idempotency_key="isolation-sync-alpha")
    RuntimeService(
        database_url,
        settings=settings,
        providers={},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)

    beta_result = _execute(
        client,
        _search_payload("Cloud managed site knowledge"),
        site_id="site_beta",
        key_id="key_beta",
        idempotency_key="isolation-search-beta",
    )

    assert beta_result["status_code"] == 200
    assert beta_result["json"]["data"]["result"]["results"] == []


def test_search_evidence_policy_can_filter_low_confidence_results(tmp_path: Path) -> None:
    database_url, settings, runtime_queue, client = _build_client(tmp_path)
    _execute(client, _sync_payload(), idempotency_key="evidence-policy-sync")
    RuntimeService(
        database_url,
        settings=settings,
        providers={},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)

    payload = _search_payload("Cloud managed site knowledge")
    input_payload = payload["input"]
    assert isinstance(input_payload, dict)
    input_payload["evidence_policy"] = {
        "min_score": 1.0,
        "required_sources": 1,
        "no_hit_policy": "abstain",
    }

    result = _execute(client, payload, idempotency_key="evidence-policy-search")

    assert result["status_code"] == 200
    data = result["json"]["data"]["result"]
    assert data["results"] == []
    assert data["evidence_gate"]["status"] == "insufficient_evidence"
    assert data["evidence_gate"]["min_score"] == 1.0
    assert data["evidence_gate"]["required_sources"] == 1
    assert data["evidence_gate"]["source_count"] == 0
    assert data["evidence_gate"]["allows_site_grounded_assertion"] is False
    assert data["write_posture"] == "suggestion_only"
    assert data["direct_wordpress_write"] is False


def test_default_search_evidence_policy_filters_weak_matches() -> None:
    policy = _resolve_evidence_policy(None)

    filtered = _apply_evidence_policy(
        [
            {"post_id": 109, "score": 0.3761},
            {"post_id": 4312, "score": 0.5107},
        ],
        policy,
    )

    assert policy["min_score"] == 0.45
    assert [result["post_id"] for result in filtered] == [4312]


def test_search_ranking_prioritizes_exact_query_matches() -> None:
    ranked = _rank_search_results_for_query(
        "AI 摘要",
        [
            {
                "post_id": 4312,
                "score": 0.5114,
                "match_type": "semantic",
                "exact_query_match": False,
                "match_count": 0,
            },
            {
                "post_id": 4312,
                "score": 0.5099,
                "match_type": "exact",
                "exact_query_match": True,
                "match_count": 1,
            },
        ],
    )

    assert ranked[0]["exact_query_match"] is True
    assert ranked[0]["match_type"] == "exact"


def test_site_knowledge_rerank_failure_falls_back_to_vector_order(tmp_path: Path) -> None:
    database_url, settings, _, _ = _build_client(tmp_path)
    settings.site_knowledge_rerank_provider = "siliconflow"

    with get_session(database_url) as session:
        service = SiteKnowledgeService(session, settings=settings)
        results, rerank = service._maybe_rerank_results(
            query="AI 摘要",
            results=[
                {"post_id": 1, "score": 0.7, "exact_query_match": False},
                {"post_id": 2, "score": 0.6, "exact_query_match": False},
            ],
        )

    assert [result["post_id"] for result in results] == [1, 2]
    assert rerank == {
        "status": "failed",
        "provider": "siliconflow",
        "error_code": "site_knowledge.rerank_unavailable",
        "candidate_count": 2,
        "fallback": "vector_order",
    }


def test_forbidden_write_fields_fail_closed(tmp_path: Path) -> None:
    _, _, _, client = _build_client(tmp_path)
    payload = _search_payload("publish this")
    input_payload = payload["input"]
    assert isinstance(input_payload, dict)
    input_payload["direct_wordpress_write"] = True

    result = _execute(client, payload, idempotency_key="forbidden-write-field")

    assert result["status_code"] == 400
    assert result["json"]["error_code"] == "site_knowledge.write_field_forbidden"


def test_sync_ignores_non_publish_documents(tmp_path: Path) -> None:
    database_url, settings, runtime_queue, client = _build_client(tmp_path)
    payload = _sync_payload()
    input_payload = payload["input"]
    assert isinstance(input_payload, dict)
    documents = input_payload["documents"]
    assert isinstance(documents, list)
    documents.append(
        {
            "post_id": 456,
            "post_type": "post",
            "post_status": "draft",
            "title": "Draft secret",
            "url": "https://example.test/draft",
            "content_excerpt": "This draft must not be indexed.",
            "content_hash": "draft-hash",
        }
    )

    sync_result = _execute(client, payload, idempotency_key="non-publish-sync")
    RuntimeService(
        database_url,
        settings=settings,
        providers={},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)
    worker_result = RuntimeService(
        database_url,
        settings=settings,
        providers={},
    ).get_run_result(sync_result["json"]["data"]["run_id"], site_id="site_alpha")

    assert worker_result["result"]["sync"]["accepted_documents"] == 1
    assert worker_result["result"]["sync"]["failed_documents"] == 1
    with get_session(database_url) as session:
        chunks = list(session.query(SiteKnowledgeChunk).all())
    assert {chunk.post_id for chunk in chunks} == {123}


def test_sync_strips_style_script_noise_before_indexing(tmp_path: Path) -> None:
    database_url, settings, runtime_queue, client = _build_client(tmp_path)
    payload = _sync_payload()
    input_payload = payload["input"]
    assert isinstance(input_payload, dict)
    documents = input_payload["documents"]
    assert isinstance(documents, list)
    documents[0] = {
        "post_id": 321,
        "post_type": "page",
        "post_status": "publish",
        "title": "AI 摘要 &#8211; 页面",
        "url": "https://example.test/ai-summary",
        "modified_gmt": "2026-06-03 02:00:00",
        "excerpt": ("<StYlE data-source='untrusted'>STYLE_SECRET_TEXT</STYLE   >AI 摘要页面说明"),
        "content_excerpt": (
            "<ScRiPt type='text/javascript'>SCRIPT_SECRET_TEXT"
            "</sCrIpT\t\n data-tail='untrusted'>"
            "@keyframes fadeInUp { from { opacity: 0; transform: translateY(40px); } "
            "to { opacity: 1; transform: translateY(0); } } "
            "AI 摘要用于给文章提供站内上下文。"
        ),
        "content_hash": "hash-ai-summary-noisy-page",
    }

    _execute(client, payload, idempotency_key="strip-noise-sync")
    RuntimeService(
        database_url,
        settings=settings,
        providers={},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)

    with get_session(database_url) as session:
        chunk = session.query(SiteKnowledgeChunk).one()
    assert "AI 摘要" in chunk.chunk_text
    assert "&#8211;" not in chunk.chunk_text
    assert "@keyframes" not in chunk.chunk_text
    assert "opacity" not in chunk.chunk_text
    assert "STYLE_SECRET_TEXT" not in chunk.chunk_text
    assert "SCRIPT_SECRET_TEXT" not in chunk.chunk_text


def test_sync_caps_long_documents_and_reports_truncation(tmp_path: Path) -> None:
    database_url, settings, runtime_queue, client = _build_client(tmp_path)
    payload = _sync_payload()
    input_payload = payload["input"]
    assert isinstance(input_payload, dict)
    documents = input_payload["documents"]
    assert isinstance(documents, list)
    documents[0] = {
        "post_id": 654,
        "post_type": "post",
        "post_status": "publish",
        "title": "Long AI 摘要 guide",
        "url": "https://example.test/long-ai-summary",
        "modified_gmt": "2026-06-03 02:00:00",
        "excerpt": "Long public article.",
        "content_excerpt": "AI 摘要 " * 12000,
        "content_hash": "hash-long-ai-summary",
    }

    sync_result = _execute(client, payload, idempotency_key="long-doc-truncation-sync")
    RuntimeService(
        database_url,
        settings=settings,
        providers={},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)
    worker_result = RuntimeService(
        database_url,
        settings=settings,
        providers={},
    ).get_run_result(sync_result["json"]["data"]["run_id"], site_id="site_alpha")

    assert worker_result["result"]["sync"]["truncated_documents"] == 1
    assert worker_result["result"]["sync"]["indexed_chunks"] <= 64
    assert worker_result["result"]["sync"]["indexed_chunks"] > 1
    status_result = _execute(
        client,
        {
            "ability_name": "npcink-cloud/site-knowledge-status",
            "contract_version": "site_knowledge_status.v1",
            "execution_pattern": "inline",
            "data_classification": "public_site_content",
            "storage_mode": "result_only",
            "input": {
                "contract_version": "site_knowledge_status.v1",
                "include_coverage": True,
                "write_posture": "suggestion_only",
            },
        },
        idempotency_key="long-doc-truncation-status",
    )
    assert status_result["json"]["data"]["result"]["coverage"]["truncated_documents"] == 1
    with get_session(database_url) as session:
        chunks = list(session.query(SiteKnowledgeChunk).all())
        metadata = chunks[0].metadata_json
    assert len(chunks) <= 64
    assert isinstance(metadata, dict)
    assert metadata["max_chunks"] == 64


def test_sync_enforces_per_run_document_quota(tmp_path: Path) -> None:
    database_url, settings, runtime_queue, client = _build_client(
        tmp_path,
        settings_overrides={"site_knowledge_max_sync_documents_per_run": 1},
    )
    payload = _sync_payload()
    input_payload = payload["input"]
    assert isinstance(input_payload, dict)
    documents = input_payload["documents"]
    assert isinstance(documents, list)
    documents.append(
        {
            "post_id": 456,
            "post_type": "page",
            "post_status": "publish",
            "title": "Skipped due to per-run quota",
            "url": "https://example.test/quota-skipped",
            "modified_gmt": "2026-06-03 04:00:00",
            "excerpt": "This public page should wait for a later batch.",
            "content_excerpt": "Cloud site knowledge quota protection.",
            "content_hash": "quota-skipped-page",
        }
    )

    sync_result = _execute(client, payload, idempotency_key="per-run-document-quota")
    RuntimeService(
        database_url,
        settings=settings,
        providers={},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)
    worker_result = RuntimeService(
        database_url,
        settings=settings,
        providers={},
    ).get_run_result(sync_result["json"]["data"]["run_id"], site_id="site_alpha")

    result = worker_result["result"]
    assert result["sync"]["accepted_documents"] == 1
    assert result["sync"]["indexed_documents"] == 1
    assert result["sync"]["skipped_documents"] == 1
    assert result["sync"]["skipped_due_to_quota"] == 1
    assert result["quota"]["status"] == "limited"
    assert result["quota"]["max_sync_documents_per_run"] == 1
    assert result["progress"]["stage"] == "limited"
    with get_session(database_url) as session:
        assert {chunk.post_id for chunk in session.query(SiteKnowledgeChunk).all()} == {123}


def test_status_reports_site_knowledge_quota_limits(tmp_path: Path) -> None:
    database_url, settings, runtime_queue, client = _build_client(
        tmp_path,
        settings_overrides={
            "site_knowledge_max_indexed_documents_per_site": 1,
            "site_knowledge_max_indexed_chunks_per_site": 4,
            "site_knowledge_quota_warning_ratio": 0.5,
        },
    )
    _execute(client, _sync_payload(), idempotency_key="status-quota-sync")
    RuntimeService(
        database_url,
        settings=settings,
        providers={},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)

    status_result = _execute(
        client,
        {
            "ability_name": "npcink-cloud/site-knowledge-status",
            "contract_version": "site_knowledge_status.v1",
            "execution_pattern": "inline",
            "data_classification": "public_site_content",
            "storage_mode": "result_only",
            "input": {
                "contract_version": "site_knowledge_status.v1",
                "include_coverage": True,
                "write_posture": "suggestion_only",
            },
        },
        idempotency_key="status-quota-limits",
    )

    quota = status_result["json"]["data"]["result"]["coverage"]["quota"]
    assert quota["status"] == "limited"
    assert quota["indexed_documents"] == 1
    assert quota["max_indexed_documents_per_site"] == 1
    assert quota["max_indexed_chunks_per_site"] == 4
    assert quota["max_sync_documents_per_run"] == 500
    assert quota["document_utilization"] == 1.0


def test_site_knowledge_quota_settings_validate_positive_values(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            project_name="Npcink AI Cloud Site Knowledge Test",
            environment="test",
            database_url=_sqlite_url(tmp_path),
            redis_url="redis://localhost:6379/0",
            admin_session_secret=TEST_ADMIN_SESSION_SECRET,
            portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
            site_knowledge_max_sync_documents_per_run=0,
        )


def test_targeted_refresh_preserves_missing_public_document(tmp_path: Path) -> None:
    database_url, settings, runtime_queue, client = _build_client(tmp_path)

    initial_result = _execute(client, _sync_payload(), idempotency_key="targeted-prune-initial")
    RuntimeService(
        database_url,
        settings=settings,
        providers={},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)
    assert initial_result["status_code"] == 200
    with get_session(database_url) as session:
        assert {chunk.post_id for chunk in session.query(SiteKnowledgeChunk).all()} == {123}

    refresh_payload = _sync_payload()
    input_payload = refresh_payload["input"]
    assert isinstance(input_payload, dict)
    input_payload["post_ids"] = [123]
    input_payload["documents"] = []

    refresh_result = _execute(
        client,
        refresh_payload,
        idempotency_key="targeted-prune-refresh",
    )
    RuntimeService(
        database_url,
        settings=settings,
        providers={},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)
    worker_result = RuntimeService(
        database_url,
        settings=settings,
        providers={},
    ).get_run_result(refresh_result["json"]["data"]["run_id"], site_id="site_alpha")

    assert worker_result["result"]["sync"]["deleted_entries"] == 0
    assert worker_result["result"]["sync"]["indexed_documents"] == 0
    with get_session(database_url) as session:
        assert {chunk.post_id for chunk in session.query(SiteKnowledgeChunk).all()} == {123}


def test_comments_are_opt_in_and_source_filtered(tmp_path: Path) -> None:
    database_url, settings, runtime_queue, client = _build_client(tmp_path)
    payload = _sync_payload()
    input_payload = payload["input"]
    assert isinstance(input_payload, dict)
    input_payload["comments"] = [
        {
            "comment_id": 987,
            "post_id": 123,
            "comment_status": "approved",
            "created_gmt": "2026-06-03 03:00:00",
            "url": "https://example.test/cloud-vector-launch#comment-987",
            "content_excerpt": "Reader asks whether BGE-M3 improves semantic search.",
            "content_hash": "comment-hash-987",
        }
    ]

    _execute(client, payload, idempotency_key="comments-disabled-sync")
    RuntimeService(
        database_url,
        settings=settings,
        providers={},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)
    with get_session(database_url) as session:
        chunks = list(session.query(SiteKnowledgeChunk).all())
    assert {chunk.source_type for chunk in chunks} == {"post"}

    enabled_path = tmp_path / "comments-enabled"
    enabled_path.mkdir()
    database_url, settings, runtime_queue, client = _build_client(
        enabled_path,
        settings_overrides={"site_knowledge_comments_enabled": True},
    )
    _execute(client, payload, idempotency_key="comments-enabled-sync")
    RuntimeService(
        database_url,
        settings=settings,
        providers={},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)

    comment_search = _execute(
        client,
        _search_payload(
            "BGE-M3 semantic search question",
            intent="site_search",
            source_types=["comment"],
        ),
        idempotency_key="comments-search",
    )
    data = comment_search["json"]["data"]["result"]
    assert data["results"][0]["source_type"] == "comment"
    assert data["results"][0]["source_id"] == 987
    assert data["results"][0]["parent_post_id"] == 123


def test_zilliz_backend_requires_cloud_managed_credentials(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            project_name="Npcink AI Cloud Site Knowledge Test",
            environment="test",
            database_url=_sqlite_url(tmp_path),
            redis_url="redis://localhost:6379/0",
            site_knowledge_vector_backend="zilliz_cloud",
            site_knowledge_zilliz_uri="",
            site_knowledge_zilliz_token="",
            site_knowledge_zilliz_collection="",
        )

    settings = Settings(
        _env_file=None,
        project_name="Npcink AI Cloud Site Knowledge Test",
        environment="test",
        database_url=_sqlite_url(tmp_path),
        redis_url="redis://localhost:6379/0",
        site_knowledge_vector_backend="zilliz_cloud",
        site_knowledge_zilliz_uri="https://example.zillizcloud.com",
        site_knowledge_zilliz_token="unit-test-redacted",
        site_knowledge_zilliz_collection="npcink_site_knowledge_chunks",
    )

    assert settings.site_knowledge_vector_backend == "zilliz_cloud"
    assert settings.site_knowledge_embedding_model == "deterministic-v1"
    assert settings.site_knowledge_embedding_dimensions == 1024
    assert settings.site_knowledge_vector_metric_type == "COSINE"


def test_zilliz_connection_failure_finishes_run_and_worker_processes_next_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.domain.site_knowledge.backends import ZillizCloudSiteKnowledgeBackend

    attempts: list[dict[str, object]] = []

    class FakeClient:
        def delete(self, **_kwargs: object) -> None:
            return None

        def upsert(self, **_kwargs: object) -> None:
            return None

    def connect(**kwargs: object) -> FakeClient:
        attempts.append(kwargs)
        if len(attempts) == 1:
            raise RuntimeError("private Zilliz endpoint and token must not reach run errors")
        return FakeClient()

    monkeypatch.setitem(
        sys.modules, "pymilvus", SimpleNamespace(DataType=object, MilvusClient=connect)
    )
    monkeypatch.setattr(ZillizCloudSiteKnowledgeBackend, "_ensure_collection", lambda _self: None)
    database_url, settings, queue, client = _build_client(tmp_path)
    first = _execute(client, _sync_payload(), idempotency_key="zilliz-failure")
    second = _execute(
        client,
        _sync_payload(),
        site_id="site_beta",
        key_id="key_beta",
        idempotency_key="zilliz-next",
    )
    first_id = first["json"]["data"]["run_id"]
    second_id = second["json"]["data"]["run_id"]
    worker_settings = settings.model_copy(
        update={
            "site_knowledge_vector_backend": "zilliz_cloud",
            "site_knowledge_zilliz_uri": "https://vector.example.invalid",
            "site_knowledge_zilliz_token": "test-only-token",
        }
    )
    worker = RuntimeService(
        database_url, settings=worker_settings, providers={}, runtime_queue=queue
    )

    processed = worker.process_queued_runs(max_runs=2, timeout_seconds=0)

    assert [(run["run_id"], run["status"]) for run in processed] == [
        (first_id, "failed"),
        (second_id, "succeeded"),
    ]
    failed = worker.get_run(first_id, site_id="site_alpha")
    assert failed["error_code"] == "site_knowledge.zilliz_connection_failed"
    assert failed["error_message"] == "Zilliz site knowledge connection is not ready"
    assert len(attempts) == 2
    assert worker.process_queued_runs(max_runs=2, timeout_seconds=0) == []
    replay = _execute(
        client,
        _sync_payload(),
        idempotency_key="zilliz-failure",
        nonce="nonce-zilliz-replay",
    )
    assert replay["json"]["data"]["run_id"] == first_id
    assert replay["json"]["data"]["status"] == "failed"
    assert len(attempts) == 2
    with get_session(database_url) as session:
        assert list(session.scalars(select(ProviderCallRecord))) == []
        assert list(session.scalars(select(CreditLedgerEntry))) == []


@pytest.mark.parametrize("provider", ["tei", "openai"])
def test_site_knowledge_rejects_retired_embedding_even_with_matching_model(
    tmp_path: Path, provider: str,
) -> None:
    with pytest.raises(ValidationError, match="site_knowledge_embedding_provider"):
        Settings(
            _env_file=None,
            project_name="Npcink AI Cloud Site Knowledge Test",
            environment="test",
            database_url=_sqlite_url(tmp_path),
            redis_url="redis://localhost:6379/0",
            site_knowledge_embedding_provider=provider,
            openai_api_key="synthetic",
            site_knowledge_embedding_model="BAAI/bge-m3",
            tei_provider_enabled=True,
            tei_base_url="http://tei.local",
            tei_model_ids="BAAI/bge-m3",
        )


def test_site_knowledge_siliconflow_embedding_requires_cloud_managed_key(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            project_name="Npcink AI Cloud Site Knowledge Test",
            environment="test",
            database_url=_sqlite_url(tmp_path),
            redis_url="redis://localhost:6379/0",
            site_knowledge_embedding_provider="siliconflow",
            site_knowledge_embedding_model="BAAI/bge-m3",
            siliconflow_provider_enabled=True,
        )


def test_sync_records_injected_embedding_usage(tmp_path: Path, offline_embedding) -> None:
    provider = _FakeEmbeddingProvider()
    database_url, settings, runtime_queue, client = _build_client(
        tmp_path,
        providers={"fixture": provider},
    )
    sync_payload = _sync_payload()
    sync_input = sync_payload["input"]
    assert isinstance(sync_input, dict)
    sync_input["metering_class"] = "ordinary_ai_inference"
    sync_result = _execute(client, sync_payload, idempotency_key="mock-sync")

    RuntimeService(
        database_url,
        settings=settings,
        providers={"fixture": provider},
        runtime_queue=runtime_queue,
    ).process_next_queued_run(timeout_seconds=0)

    assert sync_result["status_code"] == 200
    run_id = sync_result["json"]["data"]["run_id"]
    assert provider.requests
    assert provider.requests[0].execution_kind == "embedding"
    assert provider.requests[0].model_id == "deterministic-v1"
    assert provider.requests[0].input_payload["text"]
    with get_session(database_url) as session:
        chunk = session.query(SiteKnowledgeChunk).one()
        provider_calls = list(
            session.scalars(select(ProviderCallRecord).where(ProviderCallRecord.run_id == run_id))
        )
        meter_events = list(
            session.scalars(
                select(UsageMeterEvent)
                .where(UsageMeterEvent.run_id == run_id)
                .order_by(UsageMeterEvent.id.asc())
            )
        )
        credit_entries = list(
            session.scalars(select(CreditLedgerEntry).where(CreditLedgerEntry.run_id == run_id))
        )
    assert chunk.embedding_model == "fixture:deterministic-v1"
    assert chunk.embedding_json == [0.25] * 1024
    assert provider_calls
    assert provider_calls[0].provider_id == "fixture"
    assert provider_calls[0].model_id == "deterministic-v1"
    assert provider_calls[0].tokens_in == 1
    assert [event.meter_key for event in meter_events] == [
        "runs",
        "provider_calls",
        "tokens_in",
        "tokens_total",
        "vector_documents",
        "vector_chunks",
    ]
    assert all(event.ability_family == "knowledge" for event in meter_events)
    assert all(
        event.payload_json["metering_class"] == "site_knowledge_index_maintenance"
        for event in meter_events
    )
    assert credit_entries == []


@pytest.mark.parametrize("pg", [False, True])
def test_remote_embedding_admission_precedes_guard_and_replay_never_dispatches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest, pg: bool,
) -> None:
    if pg:
        url = request.getfixturevalue("disposable_pg_schema")
        monkeypatch.setattr(sys.modules[__name__], "_sqlite_url", lambda path: url)
    provider = _FakeEmbeddingProvider(provider_id="siliconflow")
    database_url, settings, runtime_queue, client = _build_client(
        tmp_path,
        settings_overrides={
            "site_knowledge_embedding_provider": "siliconflow",
            "site_knowledge_embedding_model": "BAAI/bge-m3",
            "site_knowledge_embedding_dimensions": 1024,
            "siliconflow_provider_enabled": True,
            "siliconflow_api_key": "placeholder-siliconflow-key",
        },
        providers={"siliconflow": provider},
    )
    seen = []
    guard = SiteKnowledgeService._require_embedding_pricing

    def observe(service):
        with get_session(database_url) as observer:
            run = observer.scalar(select(RunRecord).where(RunRecord.status == "running"))
            assert run is not None
            if pg:
                for model in (Site, Account, RunRecord):
                    observer.scalar(select(model).with_for_update(nowait=True))
            else:
                observer.execute(text("BEGIN IMMEDIATE"))
            assert observer.scalar(select(UsageMeterEvent.meter_key).where(
                UsageMeterEvent.run_id == run.run_id,
            )) == "runs"
            seen.append(run.run_id)
        guard(service)

    monkeypatch.setattr(SiteKnowledgeService, "_require_embedding_pricing", observe)
    worker = RuntimeService(database_url, settings=settings, providers={"siliconflow": provider},
                            runtime_queue=runtime_queue)
    for key, payload in (("sync", _sync_payload()), ("search", _search_payload("notes"))):
        result = _execute(client, payload, idempotency_key=key)["json"]["data"]
        if key == "sync":
            assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "failed"
        replay = _execute(client, payload, idempotency_key=key, nonce=f"replay-{key}")["json"][
            "data"
        ]
        assert replay["run_id"] == seen[-1] == result["run_id"]
        assert replay["status"] == "failed"
    assert len(seen) == 2 and not provider.requests
    with get_session(database_url) as session:
        assert not session.scalar(select(ProviderCallRecord))
        assert not session.scalar(select(SiteKnowledgeChunk))
        assert not session.scalar(select(SiteKnowledgeDocument))


@pytest.mark.parametrize("intent", ["related_content", "internal_links"])
def test_recommendations_abstain_healthy_without_task_evidence(tmp_path: Path, intent: str) -> None:
    database_url, settings, queue, client = _build_client(tmp_path)
    _execute(client, _sync_payload(), idempotency_key="abstention-sync")
    RuntimeService(
        database_url, settings=settings, providers={}, runtime_queue=queue
    ).process_next_queued_run(timeout_seconds=0)
    response = _execute(
        client,
        _search_payload("夏日奶茶限时促销", intent=intent),
        idempotency_key="abstention-search",
    )
    assert response["status_code"] == 200
    result = response["json"]["data"]["result"]
    assert result["status"] == "ready"
    assert result["results"] == []
    assert result["result_grouping"]["ranking_version"] == intent + ".v2"
    assert result["result_grouping"]["recommendation_quality"]["abstained"] is True
    assert result["direct_wordpress_write"] is False


def test_retired_full_sync_refused_before_deleting_current_chunks(tmp_path):
    db, settings, queue, client = _build_client(tmp_path)
    runtime = RuntimeService(db, settings=settings, runtime_queue=queue)
    _execute(client, _sync_payload(), idempotency_key='initial-sync')
    runtime.process_next_queued_run(timeout_seconds=0)
    with get_session(db) as session:
        ids = list(session.scalars(select(SiteKnowledgeChunk.id)))
        assert ids
    payload = _sync_payload()
    sync_input = payload["input"]
    assert isinstance(sync_input, dict)
    sync_input.update(sync_mode="rebuild", maintenance={"action": "full_sync"})
    _execute(client, payload, idempotency_key='retired-full-sync')
    runtime.process_next_queued_run(timeout_seconds=0)
    with get_session(db) as session:
        assert list(session.scalars(select(SiteKnowledgeChunk.id))) == ids
        assert session.scalar(select(RunRecord.error_code).where(
            RunRecord.idempotency_key == "retired-full-sync"
        )) == "site_knowledge.maintenance_not_active"
