import json
from dataclasses import replace

import httpx
import pytest
from sqlalchemy import select

from app.adapters.providers.siliconflow import SiliconFlowProviderAdapter
from app.core.db import get_session
from app.core.models import (
    ProviderBudgetClaim,
    ProviderCallRecord,
    ProviderConnection,
    RunRecord,
    ServiceSetting,
    SiteKnowledgeIndexJobMetric,
    SiteKnowledgeSearchMetric,
    UsageMeterEvent,
)
from app.core.secrets import encrypt_provider_connection_secret
from app.domain.runtime.service import RuntimeService
from app.domain.site_knowledge.article_embedding import ArticleEmbeddingGrant, account_revision
from app.domain.site_knowledge.backends import SiteKnowledgeBackendError
from app.domain.site_knowledge.vector_profile_contract import VL_MODEL, VL_PROBE_REVISION
from tests.api.test_site_knowledge_runtime import (
    _build_client,
    _execute,
    _native_articles,
    _sync_payload,
)
from tests.knowledge_fixtures import article_change, seed_historical


def safe(body):
    body.update(retry_max=0, policy={"allow_fallback": False})
    return body


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    url, settings, queue, client = _build_client(tmp_path)
    sent = []

    def respond(request):
        if request.url.path == "/v1/rerank":
            data = json.loads(request.content)
            assert request.headers["authorization"] == "Bearer fixture"
            assert data["model"] == "Qwen/Qwen3-Reranker-0.6B"
            assert data["return_documents"] is False
            count = len(data["documents"])
            assert 2 <= count == data["top_n"] <= 3
            assert all("https://" not in t and "@" not in t for t in data["documents"])
            if data["query"] == "AI生成封面":
                assert data["documents"]
                assert "前言" not in data["documents"][-1]
                assert len(data["documents"][-1]) <= 500
            sent.append(count)
            if data["query"] == "deep":
                return httpx.Response(200, content=b"[" * 10000 + b"]" * 10000)
            if data["query"] in ("timeout", "雨天里的街道"):
                raise httpx.ReadTimeout("test")
            return httpx.Response(
                200,
                json={
                    "model": data["model"],
                    "meta": {"tokens": {"input_tokens": 33}},
                    "results": [
                        {
                            "index": 0 if data["query"] == "broken" else i,
                            "relevance_score": i / count,
                        }
                        for i in range(count)
                    ],
                },
            )
        assert str(request.url) == "https://api.siliconflow.cn/v1/embeddings"
        data = json.loads(request.content)
        assert data["model"] == VL_MODEL
        sent.append(data["input"])
        if data["input"].endswith(" fail-tail-fixture"):
            raise httpx.ReadTimeout("tail fixture")
        return httpx.Response(
            200,
            json={
                "model": VL_MODEL,
                "usage": {"prompt_tokens": 5},
                "data": [{"index": 0, "embedding": [1] * 4096}],
            },
        )

    original = SiliconFlowProviderAdapter.__init__

    def init(self, **kw):
        kw["transport"] = httpx.MockTransport(respond)
        original(self, **kw)

    monkeypatch.setattr(SiliconFlowProviderAdapter, "__init__", init)
    with get_session(url) as session:
        row = ProviderConnection(
            connection_id="siliconflow",
            provider_type="siliconflow",
            display_name="shared",
            enabled=True,
            status="ready",
            source_role="execution_source",
            base_url="https://api.siliconflow.cn/v1",
            secret_ciphertext=encrypt_provider_connection_secret("fixture", settings=settings),
            config_json={
                "kind": "siliconflow",
                "provider_id": "siliconflow",
                "capability_ids": ["image_generation"],
            },
        )
        session.add(row)
        session.add(
            ServiceSetting(
                setting_id="provider_account_spend_budget",
                setting_kind="runtime",
                enabled=True,
                status="ready",
                config_json={"providers": {"siliconflow": {"daily_cny": 1, "monthly_cny": 5}}},
            )
        )
        session.commit()
        grant = ArticleEmbeddingGrant(
            "site_alpha",
            account_revision(row),
            VL_PROBE_REVISION,
            "fixture",
            0.7,
            8192,
        )
    client.app.state.services.article_embedding_grant = grant
    return url, settings, queue, client, grant, sent


def _bind(pilot):
    from app.core.models import Site
    from app.domain.site_knowledge.article_embedding import configured_reader, reader_key

    url, _, _, client, grant, _ = pilot
    client.app.state.services.article_embedding_grant = None
    with get_session(url) as session:
        source = session.get(Site, "site_alpha")
        index = session.get(Site, "site_beta")
        index.account_id = source.account_id
        index.metadata_json = {"article_source_site": source.site_id, "digest": "current"}
        session.add(ServiceSetting(
            setting_id=reader_key(source.site_id), setting_kind="native_article_reader",
            enabled=True, status="ready", config_json=dict(
                site_id=source.site_id, index=index.site_id, manifest="current", incremental=True,
                account_revision=grant.account_revision, price_revision="fixture", price_input=0.7,
                probe_revision=VL_PROBE_REVISION,
            ),
        ))
        session.commit()
    return configured_reader(url, "site_alpha")


def _change(doc=None, revision=1):
    body = safe(_sync_payload())
    doc = doc or body["input"]["documents"][0]
    body["input"] = dict(article_change(doc, revision), operation_source="admin_start")
    return body


def _seed_managed(pilot, docs):
    from app.adapters.providers.registry import resolve_execution_provider_adapters
    from app.domain.site_knowledge.article_embedding import reader_key

    url, settings, queue, client, _, _ = pilot
    _bind(pilot)
    worker = RuntimeService(url, settings=settings, runtime_queue=queue,
                            providers=resolve_execution_provider_adapters(settings))
    for doc in docs:
        key = f"seed-{doc['post_id']}"
        resp = _execute(client, _change(doc), nonce=key, idempotency_key=key)
        assert resp["status_code"] == 200, resp
        assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
    # The read-only cases install their own binding, including negative ownership tests.
    with get_session(url) as session:
        session.delete(session.get(ServiceSetting, reader_key("site_alpha")))
        session.commit()


@pytest.mark.parametrize(
    "mode",
    [
        "success",
        "revoked",
        "price",
        "rotation",
        "regrant",
        "stale_adapter",
        "unfunded",
        "incremental_disabled",
    ],
)
@pytest.mark.usefixtures("historical_vector_hits")
def test_signed_article_vl(pilot, mode):
    from app.adapters.providers.registry import resolve_execution_provider_adapters

    url, settings, queue, client, grant, sent = pilot
    grant = _bind(pilot)
    seed = _execute(client, _change(), idempotency_key="seed")
    assert seed["json"]["data"]["status"] == "queued", seed
    if mode == "price":
        grant = replace(grant, price_input=0)
    if mode == "revoked":
        grant = None
    if mode == "incremental_disabled":
        grant = replace(grant, incremental=False)
    if mode == "unfunded":
        with get_session(url) as session:
            session.delete(session.get(ServiceSetting, "provider_account_spend_budget"))
            session.commit()
    if mode in ("rotation", "regrant"):
        with get_session(url) as session:
            session.get(
                ProviderConnection, "siliconflow"
            ).secret_ciphertext = encrypt_provider_connection_secret("rotated", settings=settings)
            session.commit()
            if mode == "regrant":
                grant = replace(
                    grant,
                    account_revision=account_revision(
                        session.get(ProviderConnection, "siliconflow")
                    ),
                )
    worker = RuntimeService(
        url,
        settings=settings,
        providers=resolve_execution_provider_adapters(settings),
        runtime_queue=queue,
        article_embedding_grant=grant,
    )
    if mode in ("revoked", "price", "regrant", "incremental_disabled"):
        from app.domain.site_knowledge.article_embedding import reader_key

        with get_session(url) as db:
            row = db.get(ServiceSetting, reader_key("site_alpha"))
            if not grant:
                db.delete(row)
            else:
                row.config_json = dict(row.config_json, price_input=grant.price_input,
                                       account_revision=grant.account_revision,
                                       incremental=grant.incremental)
            db.commit()
    if mode == "stale_adapter":
        worker.providers["siliconflow"].api_key = "obsolete-fixture"
    result = worker.process_next_queued_run(timeout_seconds=0)
    if mode != "success":
        assert result["status"] == "failed" and not sent
        with get_session(url) as session:
            metric = session.scalar(
                select(SiteKnowledgeIndexJobMetric).where(
                    SiteKnowledgeIndexJobMetric.run_id == result["run_id"]
                )
            )
            assert metric is not None
            assert metric.status == "failed"
            if mode in {"revoked", "price", "rotation", "regrant", "incremental_disabled"}:
                assert metric.embedding_provider == "unknown"
                assert metric.embedding_model == "unknown"
                assert metric.embedding_dimensions == 0
            else:
                assert metric.embedding_provider == "siliconflow"
                assert metric.embedding_model == VL_MODEL
                assert metric.embedding_dimensions == 4096
        return
    assert result["status"] == "succeeded", result
    before = len(sent)
    assert before > 0
    query = safe(_native_articles())
    data = _execute(client, query)["json"]["data"]
    assert data["status"] == "succeeded", data
    assert data["result"]["results"] == [{"post_id": 123, "source_id": 123, "source_type": "post"}]
    assert data["result"]["rerank"] == {"status": "disabled", "candidate_count": 1}
    assert _execute(client, query, nonce="repeat")["json"]["data"]["idempotent_replay"]
    assert sent[before:] == ["needle"] and settings.site_knowledge_embedding_model != VL_MODEL
    with get_session(url) as session:
        search_run_id = data["run_id"]
        search_metric = session.scalar(
            select(SiteKnowledgeSearchMetric).where(
                SiteKnowledgeSearchMetric.run_id == search_run_id
            )
        )
        assert search_metric is not None
        assert search_metric.embedding_provider == "siliconflow"
        assert search_metric.embedding_model == VL_MODEL
        assert search_metric.embedding_dimensions == 4096

    with get_session(url) as session:
        assert len(list(session.scalars(select(ProviderCallRecord)))) == len(sent)
        cost_events_before_failure = list(
            session.scalars(
                select(UsageMeterEvent.quantity).where(UsageMeterEvent.meter_key == "cost_cny")
            )
        )
    failed_query = safe(_native_articles())
    failed_query["input"]["query"] = "needle fail-tail-fixture"
    failed = _execute(client, failed_query, idempotency_key="search-provider-failure")
    assert failed["json"]["data"]["status"] == "failed"
    with get_session(url) as session:
        failed_metric = session.scalar(
            select(SiteKnowledgeSearchMetric).where(
                SiteKnowledgeSearchMetric.run_id == failed["json"]["data"]["run_id"]
            )
        )
        assert failed_metric is not None
        assert failed_metric.status == "failed"
        assert failed_metric.embedding_provider == "siliconflow"
        assert failed_metric.embedding_model == VL_MODEL

    with get_session(url) as session:
        assert len(list(session.scalars(select(ProviderCallRecord)))) == len(sent)
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2 * len(sent) and all(c.status == "reconciled" for c in claims)
        assert [c.index_bucket for c in claims if c.index_site_id] == ["initial"] * before
        assert list(
            session.scalars(
                select(UsageMeterEvent.quantity).where(UsageMeterEvent.meter_key == "cost_cny")
            )
        ) == pytest.approx(cost_events_before_failure)


@pytest.mark.parametrize(
    "source", ["admin_start", "admin_rebuild", "change_bridge", "admin_continue"]
)
def test_authorized_historical_refresh_requires_explicit_continue(pilot, monkeypatch, source):
    from decimal import Decimal

    from app.adapters.providers.registry import resolve_execution_provider_adapters
    from app.domain.site_knowledge import index_budget

    url, settings, queue, client, grant, sent = pilot
    monkeypatch.setattr(index_budget, "INITIAL", Decimal("0"))
    grant = _bind(pilot)
    payload = _change()
    payload["input"]["operation_source"] = source
    result = _execute(client, payload, idempotency_key="source-test")
    if source in ("admin_rebuild", "change_bridge"):
        assert result["status_code"] == 400 and not sent and queue.consume(0) is None
        return
    assert result["json"]["data"]["status"] == "queued", result
    worker = RuntimeService(
        url,
        settings=settings,
        providers=resolve_execution_provider_adapters(settings),
        runtime_queue=queue,
        article_embedding_grant=grant,
    )
    outcome = worker.process_next_queued_run(timeout_seconds=0)
    with get_session(url) as db:
        claims = (
            db.query(ProviderBudgetClaim)
            .filter(ProviderBudgetClaim.index_site_id.is_not(None))
            .all()
        )
        if source == "admin_continue":
            assert outcome["status"] == "succeeded" and sent and claims
            assert all(c.index_bucket == "monthly" for c in claims)
        else:
            assert outcome["status"] == "failed" and not sent and not claims
            run = db.get(RunRecord, result["json"]["data"]["run_id"])
            assert run.error_code == "site_knowledge.index_budget_exhausted"


@pytest.mark.parametrize(
    "fault",
    ["draft", "wrong_ids", "extra", "fallback", "probe", "rate", "cap", "generic", "unverified"],
)
def test_refuse_before_dispatch(pilot, fault):
    url, settings, queue, client, grant, sent = pilot
    grant = _bind(pilot)
    body = _change()
    if fault == "draft":
        body["input"]["documents"][0]["post_status"] = "draft"
    if fault == "wrong_ids":
        body["input"]["post_ids"] = [567]
    if fault == "extra":
        body["input"]["post_ids"].append(321)
    if fault == "fallback":
        body["policy"]["allow_fallback"] = True
    if fault == "probe":
        grant = replace(grant, probe_revision="other")
    if fault == "rate":
        grant = replace(grant, price_input=True)
    if fault == "cap":
        grant = replace(grant, max_input_tokens=0)
    if fault == "unverified":
        grant = replace(grant, account_revision="other")
    if fault == "generic":
        grant = pilot[4]
        body = safe(_native_articles())
        del body["input"]["search_surface"]
    client.app.state.services.article_embedding_grant = grant
    assert _execute(client, body)["status_code"] in (400, 403, 503)
    assert not sent and queue.consume(0) is None
    with get_session(url) as session:
        assert session.scalar(select(ProviderBudgetClaim)) is None


def test_other_embedding_space_is_not_reused(pilot):
    from app.adapters.providers.registry import resolve_execution_provider_adapters
    from app.core.models import SiteKnowledgeChunk

    url, settings, queue, client, grant, sent = pilot
    from app.domain.site_knowledge.service import SiteKnowledgeService

    _bind(pilot)
    with get_session(url) as session:
        seed_historical(SiteKnowledgeService(session, settings=settings), "site_beta",
                        _sync_payload()["input"]["documents"])
        session.commit()
        previous = list(session.scalars(select(SiteKnowledgeChunk.embedding_model)))
        assert previous
    assert _execute(client, safe(_native_articles()))["json"]["data"]["status"] == "failed"
    seed = _execute(client, _change(), idempotency_key="conflict")
    assert seed["json"]["data"]["status"] == "queued"
    worker = RuntimeService(
        url,
        settings=settings,
        providers=resolve_execution_provider_adapters(settings),
        runtime_queue=queue,
        article_embedding_grant=grant,
    )
    assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "failed"
    assert not sent
    with get_session(url) as session:
        assert list(session.scalars(select(SiteKnowledgeChunk.embedding_model))) == previous
        assert session.scalar(select(ProviderBudgetClaim)) is None


def test_warm_vector_window_rechecks_rows_and_never_reuses_results(pilot, monkeypatch):
    from types import SimpleNamespace

    from sqlalchemy import event

    from app.core.models import Site
    from app.core.models import SiteKnowledgeChunk as Chunk
    from app.domain.site_knowledge import article_projection as az
    from app.domain.site_knowledge.article_embedding import reader_key

    url, settings, _, client, _, sent = pilot
    _seed_managed(pilot, _sync_payload()["input"]["documents"])
    _bind(pilot)
    monkeypatch.setattr(settings, "site_knowledge_vector_backend", "zilliz_cloud")
    reads = []
    searches = []
    with get_session(url) as session:
        engine = session.get_bind()
        reader = session.get(ServiceSetting, reader_key("site_alpha"))
        reader.config_json = dict(reader.config_json, retrieval="milvus")
        site = session.get(Site, "site_beta")
        site.metadata_json = dict(
            site.metadata_json, milvus_manifest="current", article_projection_pending=[]
        )
        chunk = session.scalars(select(Chunk)).one()
        hit = dict(distance=1.0, entity=dict(
            site_id=chunk.site_id, post_id=chunk.post_id, source_id=chunk.source_id,
            chunk_index=chunk.chunk_index, content_hash=az._stamp(chunk),
        ))
        session.commit()

    def search(**kwargs):
        searches.append(kwargs["consistency_level"])
        return [[hit]]

    store = SimpleNamespace(client=SimpleNamespace(search=search), collection=az.COLLECTION)
    monkeypatch.setattr(az, "_backend", lambda _: store)

    def capture(conn, cursor, statement, params, context, many):
        if "site_knowledge_chunks.embedding_json" in statement:
            reads.append(1)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        for n in range(2):
            query = safe(_native_articles())
            query["input"]["query"] = f"lookup {n}"
            result = _execute(client, query, idempotency_key=f"find-{n}")["json"]["data"]["result"]
            assert result["results"][0]["post_id"] == 123
            assert not reads and searches == ["Strong"] * (n + 1)
        assert sent[-2:] == ["lookup 0", "lookup 1"]
        with get_session(url) as session:
            session.query(Chunk).update({"content_hash": "changed"})
            session.commit()
        stale = _execute(client, safe(_native_articles()), idempotency_key="stale")["json"]["data"]
        assert stale["status"] == "failed"
        assert stale["error_code"] == "site_knowledge.index_not_ready"
        with get_session(url) as session:
            session.query(Chunk).update({"post_status": "draft"})
            session.commit()
        hidden = _execute(client, safe(_native_articles()), idempotency_key="draft")["json"]["data"]
        assert hidden["status"] == "succeeded" and not hidden["result"]["results"]
        assert not reads and searches == ["Strong"] * 4
    finally:
        event.remove(engine, "before_cursor_execute", capture)


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "foreign",
        "inactive",
        "manifest",
        "owner",
        "managed",
        "off",
        "unpriced",
        "revoked",
        "pending",
        "unverified",
        "invalid_store",
    ],
)
@pytest.mark.usefixtures("historical_vector_hits")
def test_read_only_native_index(pilot, fault, monkeypatch):
    from app.core.models import Site

    url, settings, queue, client, grant, sent = pilot
    _seed_managed(pilot, _sync_payload()["input"]["documents"])
    with get_session(url) as session:
        src = session.get(Site, "site_alpha")
        dst = session.get(Site, "site_beta")
        dst.account_id = "acct2" if fault == "foreign" else src.account_id
        dst.status = "suspended" if fault == "inactive" else "active"
        dst.metadata_json = {
            "article_source_site": "other" if fault == "owner" else src.site_id,
            "digest": "stale" if fault == "manifest" else "current",
            "article_projection_pending": [123] if fault == "pending" else [],
            "milvus_manifest": "old" if fault == "unverified" else "current",
        }
        session.commit()
    sent.clear()
    reader = replace(grant, read_index="site_beta", manifest="current")
    client.app.state.services.article_embedding_grant = reader
    if fault in ("managed", "off", "unpriced", "revoked", "pending", "unverified", "invalid_store"):
        from app.domain.site_knowledge.article_embedding import reader_key

        client.app.state.services.article_embedding_grant = None
        with get_session(url) as session:
            session.add(
                ServiceSetting(
                    setting_id=reader_key("site_alpha"),
                    setting_kind="native_article_reader",
                    enabled=fault != "off",
                    status="ready",
                    config_json={
                        "site_id": "site_alpha",
                        "index": "site_beta",
                        "manifest": "current",
                        "account_revision": grant.account_revision,
                        "price_revision": "fixture",
                        "price_input": 0 if fault == "unpriced" else 0.7,
                        "retrieval": {
                            "pending": "milvus",
                            "unverified": "milvus",
                            "invalid_store": "invalid",
                        }.get(fault, "postgres_json"),
                        "probe_revision": VL_PROBE_REVISION,
                    },
                )
            )
            session.commit()
    if fault == "revoked":
        from app.domain.site_knowledge import article_embedding

        lookup = article_embedding._configured_reader
        calls = 0

        def revoke_after_admission(session, site_id):
            nonlocal calls
            calls += 1
            if calls > 2:
                raise article_embedding.RuntimeErrorBase(
                    503, "site_knowledge.index_not_ready", "Off"
                )
            return lookup(session, site_id)

        monkeypatch.setattr(article_embedding, "_configured_reader", revoke_after_admission)
    assert not reader.permits_refresh(_sync_payload()["input"])
    response = _execute(client, safe(_native_articles()))
    if fault in ("revoked", "pending", "unverified"):
        assert response["json"]["data"]["status"] == "failed" and not sent
    elif fault not in ("none", "managed"):
        assert response["status_code"] == 503 and not sent
    else:
        assert response["json"]["data"]["result"]["results"][0]["post_id"] == 123
        assert sent == ["needle"]

        query = safe(_native_articles())
        assert _execute(client, query, nonce="repeat")["json"]["data"]["idempotent_replay"]
        if fault == "none":
            client.app.state.services.article_embedding_grant = None
            assert _execute(client, query, nonce="removed")["status_code"] == 409
            client.app.state.services.article_embedding_grant = replace(reader, manifest="new")
            with get_session(url) as session:
                target = session.get(Site, "site_beta")
                target.metadata_json = {**target.metadata_json, "digest": "new"}
                session.commit()
            assert _execute(client, query, nonce="rebound")["status_code"] == 409
        with get_session(url) as session:
            session.get(Site, "site_beta").account_id = "other"
            session.commit()
        assert _execute(client, query, nonce="transferred")["status_code"] == 503
        assert sent == ["needle"]


@pytest.mark.parametrize(
    "mode",
    [
        "success",
        "timeout",
        "broken",
        "deep",
        "badcap",
        "exact",
        "unpriced",
        "off",
        "title",
        "title_timeout",
        "title_body",
    ],
)
@pytest.mark.parametrize("projection", [False, True])
@pytest.mark.usefixtures("historical_vector_hits")
def test_managed_article_top_three(pilot, mode, projection, monkeypatch):
    from app.core.models import Site, SiteKnowledgeChunk
    from app.domain.site_knowledge.article_embedding import reader_key
    from app.domain.site_knowledge.vector_profile_contract import RERANK_MODEL

    url, settings, queue, client, grant, sent = pilot
    ids = list(range(123, 129 if mode.startswith("title") else 128))
    seed = safe(_sync_payload())
    data = seed["input"]
    data["post_ids"] = ids
    data["documents"] = [
        dict(
            data["documents"][0],
            post_id=i,
            title=f"Post {i}",
            url=f"https://example.test/{i}",
            content_excerpt=("needle " if i == 123 and mode == "exact" else "")
            + "Example text https://example.test/",
        )
        for i in ids
    ]
    if mode == "title":
        data["documents"][-1]["title"] = "网页上添加一个卡通小人装饰"
    if mode == "title_timeout":
        data["documents"][-1]["title"] = "雨天里空无一人的街道"
    if mode == "title_body":
        data["documents"][-1]["content_excerpt"] = "前言" + "示例" * 240 + "AI图像工具可生成封面"
    _seed_managed(pilot, data["documents"])
    with get_session(url) as session:
        src = session.get(Site, "site_alpha")
        dst = session.get(Site, "site_beta")
        dst.account_id = src.account_id
        dst.metadata_json = {"article_source_site": src.site_id, "digest": "current"}
        config = dict(
            site_id=src.site_id,
            index=dst.site_id,
            manifest="current",
            account_revision=grant.account_revision,
            price_revision="fixture",
            price_input=0.7,
            probe_revision=VL_PROBE_REVISION,
        )
        searches = []
        if projection:
            from app.domain.site_knowledge import article_projection as az

            dst.metadata_json = dict(
                dst.metadata_json, article_projection_pending=[], milvus_manifest="current"
            )
            config["retrieval"] = "milvus"
            # Omit the last title/passage from ANN, forcing the bounded lexical union.
            hits = [
                {
                    "distance": 1.0,
                    "entity": dict(
                        site_id=dst.site_id,
                        post_id=c.post_id,
                        source_id=c.source_id,
                        chunk_index=c.chunk_index,
                        content_hash=az._stamp(c),
                    ),
                }
                for c in session.query(SiteKnowledgeChunk).all()
                if c.post_id != 128
            ]

            class Store:
                collection = az.COLLECTION

                def search(self, **kw):
                    searches.append(kw["collection_name"])
                    assert 'site_id == "site_beta"' in kw["filter"]
                    assert len(kw["data"][0]) == 4096 and kw["limit"] == 80
                    return [hits]

            store = Store()
            store.client = store
            monkeypatch.setattr(az, "_backend", lambda _: store)
        if mode != "off":
            config["rerank"] = dict(
                model=RERANK_MODEL,
                revision="rank-v1",
                max_input_tokens=1 if mode == "badcap" else 98304,
                price_input=0 if mode == "unpriced" else 0.07,
            )
        session.add(
            ServiceSetting(
                setting_id=reader_key(src.site_id),
                setting_kind="native_article_reader",
                enabled=True,
                status="ready",
                config_json=config,
            )
        )
        session.commit()
    sent.clear()
    client.app.state.services.article_embedding_grant = None
    payload = safe(_native_articles())
    q = mode if mode in ("timeout", "broken", "deep") else "needle"
    if mode == "title":
        q = "网页上的小人"
    if mode == "title_body":
        q = "AI生成封面"
    if mode == "title_timeout":
        q = "雨天里的街道"
    payload["input"]["query"] = q
    response = _execute(client, payload)
    if mode in ("unpriced", "badcap"):
        assert response["status_code"] == 503 and not sent
        return
    result = response["json"]["data"]["result"]
    rank = result["rerank"]
    assert 1 <= rank["candidate_count"] <= len(ids)
    expected_results = {
        "success": [125, 124, 123, 126, 127],
        "exact": [123, 125, 124, 126, 127],
        # The Milvus migration removes the legacy ArticleVectors scorer; the
        # bounded lexical union now keeps the matching title candidate.
        "title": [128, 124, 123, 125, 126] if not projection else [125, 124, 123, 126, 127],
        "title_body": [128, 124, 123, 125, 126] if not projection else [125, 124, 123, 126, 127],
    }.get(mode, ids[:5])
    assert [r["post_id"] for r in result["results"]] == expected_results
    assert rank["status"] == (
        "disabled"
        if mode == "off"
        else "failed"
        if mode in ("timeout", "broken", "deep", "title_timeout")
        else "applied"
    )
    if mode in ("timeout", "broken", "deep", "title_timeout"):
        assert rank["fallback"] == "vector_order" and rank["reason"] == (
            "timeout" if mode.endswith("timeout") else "invalid_response"
        )
    assert _execute(client, payload, nonce="repeat")["json"]["data"]["idempotent_replay"]
    assert searches == ([az.COLLECTION] if projection else [])
    assert sent == ([q] if mode == "off" else [q, 2 if mode == "exact" else 3])
    with get_session(url) as session:
        calls = list(
            session.scalars(
                select(ProviderCallRecord).where(ProviderCallRecord.model_id == RERANK_MODEL)
            )
        )
        assert len(calls) == (0 if mode == "off" else 1)
        if mode in ("success", "exact"):
            assert calls[0].tokens_in == 33
            claims = session.query(ProviderBudgetClaim).filter_by(run_id=calls[0].run_id).all()
            assert len(claims) == 4 and all(c.status == "reconciled" for c in claims)


@pytest.mark.parametrize(
    ("projection", "backend"),
    [(False, "postgres_json"), (True, "postgres_json"), (True, "zilliz_cloud")],
)
def test_automatic_article_lifecycle(pilot, monkeypatch, projection, backend):
    _, settings, *_ = pilot
    monkeypatch.setattr(settings, "site_knowledge_vector_backend", backend)
    if backend == "zilliz_cloud":
        monkeypatch.setattr(
            "app.domain.site_knowledge.service.build_vector_backend",
            lambda _: pytest.fail("must not construct generic backend for native articles"),
        )
    _article_lifecycle(pilot, monkeypatch, projection)


@pytest.mark.parametrize("projection", [False, True])
def test_article_segment_reuse(pilot, monkeypatch, projection):
    _article_lifecycle(pilot, monkeypatch, projection, reuse=True)


@pytest.mark.parametrize("projection", [False, True])
@pytest.mark.parametrize("limit", [None, "documents", "chunks"])
@pytest.mark.usefixtures("historical_vector_hits")
def test_page_and_post_use_one_wordpress_identity(pilot, monkeypatch, projection, limit):
    if projection:
        monkeypatch.setattr(pilot[1], "site_knowledge_vector_backend", "zilliz_cloud")
        monkeypatch.setattr(
            "app.domain.site_knowledge.service.build_vector_backend",
            lambda _: pytest.fail("reference must not borrow a generic backend"),
        )
    if limit:
        url, settings, *rest = pilot
        settings = settings.model_copy(update={f"site_knowledge_max_indexed_{limit}_per_site": 1})
        pilot = (url, settings, *rest)
    _article_lifecycle(pilot, monkeypatch, projection, pages=True)


def _article_lifecycle(pilot, monkeypatch, projection, *, reuse=False, pages=False):
    from app.domain.site_knowledge import article_projection as az

    projected = {}
    projected_pages = {}
    searches = []

    class Store:
        collection = az.COLLECTION

        @property
        def client(self):
            return self

        def search(self, **kwargs):
            assert kwargs["consistency_level"] == "Strong"
            assert 'source_type == "page"' in kwargs["filter"]
            searches.append(kwargs["filter"])
            return [[dict(distance=1.0, entity=dict(
                site_id="site_beta", post_id=123, source_id=123, chunk_index=0,
                content_hash=projected_pages[123],
            ))]]

        def upsert_chunks(self, *, site_id, chunks):
            assert site_id == "site_beta" and len(chunks) == (2 if reuse else 1)
            if reuse:
                assert all(not c["chunk_text"] and not c["title"] for c in chunks)
                projected[123] = [c["embedding"] for c in chunks]
                return
            row = chunks[0]
            assert len(row["embedding"]) == 4096 and not row["chunk_text"] and not row["title"]
            target = projected_pages if row["post_type"] == "page" else projected
            target[row["post_id"]] = row["content_hash"]

        def delete_source_index(self, site, kind, post):
            assert (site, post) == ("site_beta", 123) and kind in ("page", "post")
            (projected_pages if kind == "page" else projected).pop(post, None)

    monkeypatch.setattr(az, "_backend", lambda _: Store())
    from app.adapters.providers.registry import resolve_execution_provider_adapters
    from app.core.models import (
        AccountEntitlementSnapshot,
        PlanVersion,
        RunRecord,
        Site,
        SiteKnowledgeChunk,
        SiteKnowledgeDocument,
    )
    from app.domain.site_knowledge.article_embedding import reader_key

    url, settings, queue, client, grant, sent = pilot
    client.app.state.services.article_embedding_grant = None
    worker = RuntimeService(
        url,
        settings=settings,
        providers=resolve_execution_provider_adapters(settings),
        runtime_queue=queue,
    )

    revision = 0

    def enqueue(key, text="", *, status=200, fields=None, **extra):
        nonlocal revision
        revision += 1
        doc = dict(_sync_payload()["input"]["documents"][0], title="Public &amp; examples",
                   url="https://example.test/123", modified_gmt="2026-12-23 00:00:00",
                   taxonomies={"category": [], "post_tag": []}, content_excerpt=text)
        body = _change(doc, revision)
        del body["input"]["operation_source"]
        if not text:
            body["input"].update(documents=[], withdrawn_post_ids=[123])
        if fields:
            body["input"]["documents"][0].update(fields)
        body["input"].update(extra)
        resp = _execute(client, body, nonce=key, idempotency_key=key)
        assert resp["status_code"] == status, str(resp)[:600]
        if status == 200:
            assert resp["json"]["data"]["status"] == "queued"

    def process(visible, calls, status="succeeded", *, kind="post"):
        result = worker.process_next_queued_run(timeout_seconds=0)
        assert result["status"] == status, result
        assert len(sent) == calls
        with get_session(url) as session:
            for model in (SiteKnowledgeDocument, SiteKnowledgeChunk):
                rows = session.query(model).all()
                assert [(r.site_id, r.post_id) for r in rows] == (
                    [("site_beta", 123)] if visible else []
                )
                if visible:
                    assert rows[0].source_type == rows[0].post_type == kind
            if projection:
                # The admin Posts projection must not surface Pages.
                expected = {123: az._stamp(rows[0])} if visible and kind == "post" else {}
                assert projected == expected
                assert projected_pages == (
                    {123: az._stamp(rows[0])} if visible and kind == "page" else {}
                )
                assert not session.get(Site, "site_beta").metadata_json.get(az.PENDING)
            if status == "succeeded":
                assert session.get(Site, "site_beta").metadata_json["article_revisions"] == {
                    "123": revision
                }

    def verify_revoked_repair():
        if not projection:
            return
        from app.domain.site_knowledge.article_embedding import _configured_reader

        with get_session(url) as db, monkeypatch.context() as patch:
            binding = _configured_reader(db, "site_alpha").binding
            index = db.get(Site, "site_beta")
            index.metadata_json = dict(index.metadata_json, article_projection_pending=[123])
            db.query(ProviderConnection).update({"enabled": False})
            db.flush()
            patch.setattr(az, "_backend", lambda _: pytest.fail("revoked repair opened Milvus"))
            with pytest.raises(SiteKnowledgeBackendError):
                az.reconcile(db, settings, "site_alpha", binding, 123)
            assert index.metadata_json[az.PENDING] == [123]
            db.rollback()

    enqueue("no-binding", "test", status=403)
    with get_session(url) as session:
        src = session.get(Site, "site_alpha")
        dst = session.get(Site, "site_beta")
        dst.account_id = src.account_id
        dst.metadata_json = {"article_source_site": src.site_id, "digest": "current"}
        if pages and projection:
            dst.metadata_json = dict(
                dst.metadata_json, milvus_manifest="current", article_projection_pending=[]
            )
        session.add(
            ServiceSetting(
                setting_id=reader_key(src.site_id),
                setting_kind="native_article_reader",
                enabled=True,
                status="ready",
                config_json=dict(
                    site_id=src.site_id,
                    index=dst.site_id,
                    manifest="current",
                    incremental=True,
                    retrieval="milvus" if projection else "postgres_json",
                    account_revision=grant.account_revision,
                    price_revision="fixture",
                    price_input=0.7,
                    probe_revision=VL_PROBE_REVISION,
                ),
            )
        )
        session.commit()
    if pages:
        legacy = _execute(client, _sync_payload(), idempotency_key="parallel-write")
        assert legacy["status_code"] == 403 and not sent
        disguised = _sync_payload()
        data = disguised["input"]
        data["media_items"] = data.pop("documents")
        rejected = _execute(client, disguised, idempotency_key="post-as-media")
        assert rejected["status_code"] in {400, 403} and not sent
        from decimal import Decimal

        from app.domain.site_knowledge import index_budget

        with monkeypatch.context() as patch:
            patch.setattr(index_budget, "INITIAL", Decimal("0"))
            enqueue("initial-denied", "original", operation_source="admin_start")
            process(False, 0, "failed")
            enqueue("before-switch", "original", operation_source="admin_continue")
            process(True, 1)
            with get_session(url) as db:
                assert db.query(ProviderBudgetClaim).filter_by(index_bucket="monthly").count() == 1
        with get_session(url) as session:
            row = session.get(ServiceSetting, reader_key("site_alpha"))
            row.config_json = dict(row.config_json, pages=True)
            session.commit()
        text = "升级 WordPress 前应在测试环境完成 PHP 兼容性检查和插件回归。"
        page = {"post_type": "page", "title": "WordPress 升级前的 PHP 兼容性检查"}
        enqueue("switch-to-page", text, fields=page)
        process(True, 2, kind="page")
        verify_revoked_repair()
        enqueue("page-url", text, fields={**page, "url": "https://example.test/new"})
        process(True, 2, kind="page")
        from app.domain.site_knowledge.service import SiteKnowledgeService
        from tests.api.test_site_knowledge_runtime import _search_payload, _status_payload

        def check_status(present):
            payload = _status_payload()
            payload["input"]["post_ids"] = [123]
            payload["input"]["source_items"] = [
                {"source_type": kind, "source_id": 123} for kind in ("post", "page", "media")
            ]
            response = _execute(client, payload, idempotency_key=f"status-{revision}")
            items = response["json"]["data"]["result"]["source_presence"]["items"]
            assert [item["document_present"] for item in items] == [False, present, False]
            coverage = response["json"]["data"]["result"]["coverage"]
            assert coverage["indexed_post_ids"] == ([123] if present else [])
            assert coverage["indexed_posts"] == coverage["indexed_chunks"] == int(present)
            assert coverage["source_type_counts"] == ({"page": 1} if present else {})

        check_status(True)
        # A native quote alone must not start a paid query on another surface.
        res = _execute(client, _search_payload("page"), idempotency_key="ordinary-search")
        result = res["json"]["data"]["result"]
        assert result["retrieval_readiness"]["status"] == "scope_required"
        assert not result["results"] and len(sent) == 2
        with get_session(url) as db:
            row = db.get(ServiceSetting, reader_key("site_alpha"))
            row.config_json = dict(row.config_json, reference_search=True)
            db.commit()
        unsafe = _execute(client, _search_payload("page"), idempotency_key="fallback-on")
        assert unsafe["status_code"] == 403 and len(sent) == 2
        for offset, intent in enumerate(("internal_links", "related_content", "writing_context")):
            query = safe(_search_payload(
                "WordPress 升级前的 PHP 兼容性检查", intent=intent,
                source_passages=["先完成 PHP 兼容性检查，然后逐项验证插件。"]
                if intent == "internal_links" else None,
            ))
            if projection:
                with get_session(url) as db:
                    index = db.get(Site, "site_beta")
                    index.metadata_json = dict(
                        index.metadata_json, article_projection_pending=[123]
                    )
                    db.commit()
                denied = _execute(client, query, idempotency_key=f"no-route-{intent}")
                data = denied["json"]["data"]
                assert data["status"] == "failed"
                assert data["error_code"] == "site_knowledge.index_not_ready"
                assert len(sent) == 2 + offset
                with get_session(url) as db:
                    for model in (ProviderBudgetClaim, ProviderCallRecord):
                        assert not db.query(model).filter_by(run_id=data["run_id"]).count()
                    assert not db.query(UsageMeterEvent).filter_by(
                        run_id=data["run_id"], meter_key="cost_cny"
                    ).count()
                    from app.domain.site_knowledge.article_embedding import _configured_reader

                    binding = _configured_reader(db, "site_alpha").binding
                    az.reconcile(db, settings, "site_alpha", binding, 123)
                    db.commit()
            key = f"reference-{intent}"
            response = _execute(client, query, idempotency_key=key)
            found = response["json"]["data"]["result"]
            assert [item["post_id"] for item in found["results"]] == [123], (intent, found)
            assert found["results"][0]["url"] == "https://example.test/new"
            replay = _execute(client, query, idempotency_key=key, nonce=f"replay-{intent}")
            assert replay["json"]["data"]["idempotent_replay"]
            assert len(searches) == (offset + 1 if projection else 0)
            assert len(sent) == 3 + offset and sent[-1] == query["input"]["query"]
        with get_session(url) as db:
            service = SiteKnowledgeService(db, settings=settings)
            chunk = db.query(SiteKnowledgeChunk).one()
            meta = service.repository.grounding_metadata_for_post_ids(
                site_id=service.text_site("site_alpha"), post_ids=[123],
            )
            assert meta[123]["url"] == chunk.url and meta[123]["delivery_evidence"]
            row = db.get(ServiceSetting, reader_key("site_alpha"))
            row.config_json = dict(row.config_json, reference_search=False)
            db.commit()
        revoked = _execute(client, query, idempotency_key="revoked-reference")
        assert revoked["json"]["data"]["result"]["status"] == "not_ready" and len(sent) == 5
        enqueue("withdraw-page")
        process(False, 5)
        check_status(False)
        enqueue("restore-page", "page", fields={"post_type": "page"})
        process(True, 6, kind="page")
        enqueue("back-to-post", "restored")
        process(True, 7)
        return
    if reuse:
        from app.domain.site_knowledge.repository import SiteKnowledgeRepository

        def run(key, content, expected="succeeded"):
            enqueue(key, content)
            outcome = worker.process_next_queued_run(timeout_seconds=0)
            assert outcome["status"] == expected, outcome
            return outcome["run_id"]

        prefix = "p" * 1100
        run("first-long", prefix + " old")
        assert len(sent) == 2
        first = [0.0] * 4095 + [1.0]
        with get_session(url) as session:
            row = session.query(SiteKnowledgeChunk).filter_by(chunk_index=0).one()
            row.embedding_json = first
            session.commit()
        rid = run("tail-only", prefix + " new")
        assert len(sent) == 3 and sent[-1].endswith(" new")
        with get_session(url) as session:
            rows = session.query(SiteKnowledgeChunk).order_by(SiteKnowledgeChunk.chunk_index).all()
            assert [row.chunk_text for row in rows] == [sent[0], sent[-1]]
            assert rows[0].content_hash == rows[1].content_hash
            vectors = [r.embedding_json for r in rows]
            assert vectors[0] == first and vectors[1] != first
            if projection:
                assert projected[123] == vectors
            assert session.query(ProviderCallRecord).filter_by(run_id=rid).count() == 1
            assert session.query(ProviderBudgetClaim).filter_by(run_id=rid).count() == 2
            assert session.query(UsageMeterEvent).filter_by(
                run_id=rid, meter_key="cost_cny"
            ).count() == 1
            lookup = SiteKnowledgeRepository(session).article_segments
            model = rows[0].embedding_model
            assert not lookup("site_alpha", 123, model, 2)
            assert not lookup("site_beta", 124, model, 2)
            assert not lookup("site_beta", 123, "other", 2)
            assert (1, sent[0]) not in lookup("site_beta", 123, model, 2)
            rows[0].post_status = "private"
            rows[1].content_hash = "wrong"
            session.flush()
            assert not lookup("site_beta", 123, model, 2)
            session.rollback()
            # A re-import can have a different legacy hash but identical chunks.
            session.query(SiteKnowledgeDocument).update({"content_hash": "legacy"})
            session.query(SiteKnowledgeChunk).update({"content_hash": "legacy"})
            session.commit()
        hit = run("all-cached", prefix + " new")
        with get_session(url) as session:
            assert session.query(SiteKnowledgeDocument).one().last_sync_run_id == hit
            assert not session.query(ProviderCallRecord).filter_by(run_id=hit).count()
            assert not session.query(ProviderBudgetClaim).filter_by(run_id=hit).count()
            assert not session.query(UsageMeterEvent).filter_by(
                run_id=hit, meter_key="cost_cny"
            ).count()
        # A bad second row must fail before paying for the changed first row.
        for i, bad in enumerate((None, [1], ["x"] * 4096, [0.0] * 4096)):
            with get_session(url) as session:
                row = session.query(SiteKnowledgeChunk).filter_by(chunk_index=1).one()
                row.embedding_json = bad
                session.commit()
            run(f"corrupt-{i}", "x" + prefix[1:] + " new", "failed")
            assert len(sent) == 3
        with get_session(url) as session:
            row = session.query(SiteKnowledgeChunk).filter_by(chunk_index=1).one()
            row.embedding_json = vectors[1]
            session.commit()
        with monkeypatch.context() as patch:
            patch.setattr("app.domain.runtime.provider_budget.article_fence", lambda *a, **k: False)
            run("revoked-tail", prefix + " blocked", "failed")
        with get_session(url) as session:
            rows = session.query(SiteKnowledgeChunk).order_by(SiteKnowledgeChunk.chunk_index).all()
            assert [r.embedding_json for r in rows] == vectors and len(sent) == 3
            assert rows[1].chunk_text.endswith(" new")
        run("failed-tail", prefix + " fail-tail-fixture", "failed")
        with get_session(url) as session:
            assert session.query(SiteKnowledgeDocument).one().last_sync_run_id == hit
            rows = session.query(SiteKnowledgeChunk).order_by(SiteKnowledgeChunk.chunk_index).all()
            assert [r.embedding_json for r in rows] == vectors and len(sent) == 4
        enqueue("remove-long")
        process(False, 4)
        return
    enqueue("invalid-revision", status=400, source_revision=True)
    enqueue("legacy", "test", status=400, contract_version="site_knowledge_sync.v1")
    enqueue("mismatch", status=400, withdrawn_post_ids=[124])
    enqueue("overlap", "test", status=400, withdrawn_post_ids=[123])
    enqueue("rebuild", "test", status=400, sync_mode="rebuild")
    enqueue("hidden", "[hide]example[/hide]", status=400)
    enqueue("raw-html", "<div>not plain text</div>", status=400)
    enqueue("extra", "test", status=400, comments=[])
    enqueue("no-proof", "test", status=400, fields={"delivery_evidence": None})
    enqueue("credentials", "test", status=400, fields={"url": "https://user@host.test/"})
    enqueue("invalid-date", "test", status=400, fields={"modified_gmt": "2026-02-30 00:00:00"})
    enqueue("no-url", "test", status=400, fields={"url": ""})
    enqueue("typed-conflict", "test", status=400, fields={"attachment_id": 123})
    enqueue("no-page-scope", "test", status=403, fields={"post_type": "page"})
    enqueue("revoked", "must not dispatch")
    with get_session(url) as session:
        row = session.get(ServiceSetting, reader_key("site_alpha"))
        row.config_json = dict(row.config_json, incremental=False)
        session.commit()
    process(False, 0, "failed")
    enqueue("disabled", "test", status=403)
    with get_session(url) as session:
        row = session.get(ServiceSetting, reader_key("site_alpha"))
        row.config_json = dict(row.config_json, incremental=True)
        target = session.get(Site, "site_beta")
        target.metadata_json = dict(target.metadata_json, article_source_site="other")
        session.commit()
    enqueue("wrong-source", status=403)
    with get_session(url) as session:
        target = session.get(Site, "site_beta")
        target.metadata_json = dict(target.metadata_json, article_source_site="site_alpha")
        session.commit()
    if projection:
        from app.domain.site_knowledge.article_embedding import _configured_reader

        # A failed projection cannot roll back a committed SQL withdrawal, nor trigger billing.
        enqueue("repair-test")
        with monkeypatch.context() as patch:

            def broken_store(_):
                raise TimeoutError()

            patch.setattr(az, "_backend", broken_store)
            assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
        with get_session(url) as session:
            binding = _configured_reader(session, "site_alpha").binding
            assert session.get(Site, "site_beta").metadata_json[az.PENDING] == [123]
            with pytest.raises(SiteKnowledgeBackendError):
                az.ready(session, settings, "site_alpha", binding)
            az.reconcile(session, settings, "site_alpha", binding, 123)
            session.commit()
            assert not session.get(Site, "site_beta").metadata_json[az.PENDING]
        assert not sent
    tutorial = "a < b > c .box { color: red; } &lt;div&gt;示例&lt;/div&gt; &amp; 正常后文"
    tutorial += " editor@example.test"
    enqueue("publish", tutorial)
    process(True, 1)
    assert sent[-1] == "Public &amp; examples " + tutorial
    with get_session(url) as session:
        assert session.query(SiteKnowledgeChunk).one().chunk_text == sent[-1]
    verify_revoked_repair()
    enqueue("unchanged", tutorial)
    process(True, 1)
    enqueue("metadata", tutorial, fields={
        "url": "https://example.test/moved", "modified_gmt": "2026-12-23 01:00:00",
        "taxonomies": {"category": ["Tutorial"], "post_tag": []},
    })
    process(True, 1)
    with get_session(url) as session:
        doc = session.query(SiteKnowledgeDocument).one()
        assert doc.url == "https://example.test/moved" and doc.modified_gmt == "2026-12-23 01:00:00"
        assert doc.metadata_json["taxonomies"]["category"] == ["Tutorial"]
        assert doc.metadata_json["delivery_evidence"]["delivered_bytes"] == len(tutorial.encode())
        assert session.query(SiteKnowledgeChunk).one().url == doc.url
    enqueue("edit", "second")
    process(True, 2)
    assert "second" in sent[-1]

    with get_session(url) as session:
        for model in (AccountEntitlementSnapshot, PlanVersion):
            session.query(model).update({"concurrency_json": {"max_active_runs": 2}})
        session.commit()
    enqueue("obsolete", "old")
    enqueue("private")
    process(True, 2, "failed")
    process(False, 2)
    enqueue("delayed", "late public request", status=409, source_revision=revision - 1)
    enqueue("trash")
    process(False, 2)
    enqueue("restore", "third")
    process(True, 3)
    # Simulate a withdrawal admitted between two chunk budget transactions.
    enqueue("multi-segment", "a" * 1700)
    with monkeypatch.context() as patch:
        checks = iter((True, False))

        def segment_check(*args, lock=False):
            assert lock is True
            return next(checks)

        patch.setattr("app.domain.runtime.provider_budget.article_fence", segment_check)
        process(True, 4, "failed")
    assert list(checks) == []
    with get_session(url) as session:
        session.query(ProviderConnection).update({"enabled": False})
        session.commit()
    enqueue("backend-drift")
    with monkeypatch.context() as patch:
        patch.setattr(worker.settings, "site_knowledge_vector_backend", "zilliz")
        process(True, 4, "failed")
    if projection:
        with get_session(url) as session:
            reader = session.get(ServiceSetting, reader_key("site_alpha"))
            reader.config_json = dict(reader.config_json, incremental=False)
            session.commit()
            with pytest.raises(SiteKnowledgeBackendError):
                az.reconcile(session, settings, "site_alpha", binding, 123)
            reader.config_json = dict(
                reader.config_json, incremental=True, retrieval="postgres_json"
            )
            session.commit()
        enqueue("password")
        assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
        with get_session(url) as session:
            assert not session.query(SiteKnowledgeChunk).count() and 123 in projected
            assert session.get(Site, "site_beta").metadata_json[az.PENDING] == [123]
            reader = session.get(ServiceSetting, reader_key("site_alpha"))
            reader.config_json = dict(reader.config_json, retrieval="milvus")
            session.commit()
            az.reconcile(session, settings, "site_alpha", binding, 123)
            session.commit()
            assert not projected and not session.get(Site, "site_beta").metadata_json[az.PENDING]
    else:
        enqueue("password")
        process(False, 4)
    with get_session(url) as session:
        calls = session.query(ProviderCallRecord).filter_by(model_id=VL_MODEL).all()
        runs = (
            session.query(RunRecord).filter(RunRecord.run_id.in_([c.run_id for c in calls])).all()
        )
        assert len(calls) == len(runs) == 4 and all(r.site_id == "site_alpha" for r in runs)
        claims = session.query(ProviderBudgetClaim).all()
        assert len(claims) == 8 and all(c.status == "reconciled" for c in claims)
        assert [c.index_bucket for c in claims if c.index_site_id] == ["monthly"] * 4


def test_title_candidate_is_bounded_and_ordered():
    from app.domain.site_knowledge.service import _article_candidates

    titles = ["时钟", "小人网页", "网页时钟", "网页上的工具", "网页添加小人", "网页显示小人"]
    rows = [{"post_id": n, "title": title} for n, title in enumerate(titles)]
    assert _article_candidates("网页上的小人", rows, rows, 3) == rows
    for query in ("网页小人", "网页的小人"):
        result = _article_candidates(query, rows, rows, 3)
        assert result == [rows[0], rows[1], rows[4], rows[2], rows[3], rows[5]]
        assert _article_candidates(query, result, result, 3) == result
    for query in ("网页", "网页上的头像", "网页无小人", "小人 网页", "长" * 17):
        assert _article_candidates(query, rows, rows, 3) == rows


def test_article_passage_uses_nearby_terms_in_another_chunk_without_exposing_contacts():
    from app.domain.site_knowledge.service import _article_candidates

    rows = [{"post_id": n, "chunk": "前言"} for n in range(6)]
    rows[0].update(exact_query_match=True)
    rows[1]["chunk"] = "AI" + "无关" * 100 + "生成封面"
    rows[2]["chunk"] = "email生成封面"
    other = {"post_id": 5, "chunk": "AI" + "无关" * 250 + "ai工具 生成封面 a@b.test 12345678"}
    for query in ("AI 生成封面", "ai生成封面"):
        result = _article_candidates(query, [*rows, other], rows, 3)
        assert [row["post_id"] for row in result] == [0, 1, 5, 2, 3, 4]
        context = result[2]["match_context"]
        assert "生成封面" in context and "@" not in context and "12345678" not in context
        assert "match_context" not in rows[5]
    assert _article_candidates("ai生成封面", rows, rows, 3) == rows


@pytest.mark.parametrize("fault", ["stale", "cross_site", "nan", "unavailable", "missing", "ok"])
def test_projection_rechecks_sql_before_rerank(pilot, fault):
    from types import SimpleNamespace

    from app.core.models import SiteKnowledgeChunk as Chunk
    from app.domain.site_knowledge import article_projection as az
    from app.domain.site_knowledge.vector_profile_contract import VL_SPACE_ID

    url, _, _, _, _, sent = pilot
    with get_session(url) as session:
        chunk = Chunk(
            site_id="site_beta",
            post_id=123,
            source_type="post",
            source_id=123,
            chunk_index=0,
            post_status="publish",
            post_type="post",
            title="Current",
            url="",
            chunk_text="current excerpt",
            embedding_model=VL_SPACE_ID,
            content_hash="v2",
            embedding_json=[1] * 4096,
        )
        session.add(chunk)
        session.flush()
        entity = dict(
            site_id="site_beta",
            post_id=123,
            source_id=123,
            chunk_index=0,
            title="NEVER USE",
            content_hash=az._stamp(chunk),
        )
        if fault == "stale":
            entity["content_hash"] = "prior"
        if fault == "cross_site":
            entity["site_id"] = "site_alpha"

        def search(**kwargs):
            if fault == "unavailable":
                raise TimeoutError()
            assert "title" not in kwargs["output_fields"]
            if fault == "missing":
                return [[]]
            # PyMilvus 2.6 returns Hit objects with get(), not plain dictionaries.
            data = dict(entity=entity, distance=float("nan") if fault == "nan" else -0.5)
            return [[SimpleNamespace(get=data.get)]]

        db = SimpleNamespace(client=SimpleNamespace(search=search), collection=az.COLLECTION)
        args = session, db, "site_beta", [1] * 4096, "needle", []
        if fault == "ok":
            rows, scores = az.candidates(*args)
            assert [c.title for c in rows] == ["Current"] and scores == {chunk.id: 0.25}
            assert az.candidates(*args, current_post_id=123) == ([], {})
            # Even a stale/misfiltered ANN response cannot expose Pages to native Posts.
            chunk.post_type = chunk.source_type = "page"
            session.flush()
            assert az.candidates(*args) == ([], {})
            with pytest.raises(SiteKnowledgeBackendError):
                az.candidates(*args, kinds=("page",))  # Old Post stamp is not a Page.
            entity["content_hash"] = az._stamp(chunk)
            assert az.candidates(*args, kinds=("page",))[0] == [chunk]
            assert az.candidates(*args) == ([], {})
            session.delete(chunk)
            session.flush()
            assert az.candidates(*args) == ([], {})
        else:
            with pytest.raises(SiteKnowledgeBackendError):
                az.candidates(*args)
        assert not sent


@pytest.mark.parametrize(
    "fault",
    [
        "absent",
        "dimension",
        "metric",
        "index",
        "production",
        "missing_secret",
        "invalid_secret",
        "valid",
    ],
)
def test_projection_requires_prepared_collection(pilot, monkeypatch, tmp_path, fault):
    import sys
    from types import SimpleNamespace

    from app.domain.site_knowledge import article_projection as az

    _, settings, _, _, _, sent = pilot
    seen = []

    class Client:
        def __init__(self, **kwargs):
            assert kwargs["uri"] == "http://milvus:19530"
            assert kwargs["token"] == "article_runtime:" + "f" * 32
            assert kwargs["db_name"] == "default"
            seen.append(kwargs["uri"])

        def has_collection(self, collection):
            assert collection == az.COLLECTION
            return fault != "absent"

        def describe_collection(self, collection):
            fields = (
                "site_id post_id source_type source_id parent_post_id chunk_index "
                "post_type post_status title url chunk_text content_hash indexed_at"
            )
            return dict(
                auto_id=False,
                fields=[
                    dict(name="id", type="str", is_primary=True),
                    dict(
                        name="vector",
                        type="float",
                        params=dict(dim=1024 if fault == "dimension" else 4096),
                    ),
                    *[dict(name=key) for key in fields.split()],
                ]
            )

        def list_indexes(self, **kw):
            return ["vector"]

        def describe_index(self, **kw):
            return dict(
                metric_type="L2" if fault == "metric" else "COSINE",
                index_type="AUTOINDEX" if fault == "index" else "FLAT",
            )

    sdk = SimpleNamespace(
        DataType=SimpleNamespace(VARCHAR="str", FLOAT_VECTOR="float"), MilvusClient=Client
    )
    monkeypatch.setitem(sys.modules, "pymilvus", sdk)
    monkeypatch.setattr(az, "SECRET", tmp_path / "secret")
    settings.site_knowledge_zilliz_uri = "https://fixture.zillizcloud.com"
    settings.site_knowledge_zilliz_token = "never-forward"
    if fault == "production":
        settings.environment = "production"
    if fault != "missing_secret":
        az.SECRET.write_text("bad" if fault == "invalid_secret" else "f" * 32)
    if fault == "valid":
        backend = az._backend(settings)
        assert backend.dimension == 4096 and backend.collection == az.COLLECTION
    else:
        with pytest.raises(SiteKnowledgeBackendError) as error:
            az._backend(settings)
        assert error.value.error_code in (
            "site_knowledge.index_not_ready",
            "site_knowledge.zilliz_schema_incompatible",
        )
    assert (
        len(seen) == (0 if fault in ("production", "missing_secret", "invalid_secret") else 1)
        and not sent
    )


@pytest.mark.parametrize("limit", ["documents", "chunks", "single_long", "batch"])
def test_remote_capacity_precedes_any_dispatch(pilot, limit):
    from app.adapters.providers.registry import resolve_execution_provider_adapters
    from app.core.models import SiteKnowledgeDocument

    url, settings, queue, client, grant, sent = pilot
    grant = _bind(pilot)
    if limit == "batch":
        batch = _change()
        data = batch["input"]
        data["post_ids"].append(124)
        data["documents"].append(dict(data["documents"][0], post_id=124))
        for payload in (batch, safe(_sync_payload())):
            key = payload["input"]["contract_version"]
            rejected = _execute(client, payload, nonce=key, idempotency_key=key)
            assert rejected["status_code"] in (400, 403) and not sent and queue.consume(0) is None
        return
    setting = ("site_knowledge_max_indexed_documents_per_site" if limit == "documents"
               else "site_knowledge_max_indexed_chunks_per_site")
    worker = RuntimeService(
        url, settings=settings.model_copy(update={setting: 1}),
        providers=resolve_execution_provider_adapters(settings), runtime_queue=queue,
        article_embedding_grant=grant,
    )
    doc = _sync_payload()["input"]["documents"][0]
    if limit == "single_long":
        doc["content_excerpt"] = "x" * 1800
    else:
        seeded = _execute(client, _change(doc), idempotency_key="seed")
        assert seeded["status_code"] == 200
        assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
        doc["post_id"] = 124
    with get_session(url) as db:
        models = (SiteKnowledgeDocument, ProviderBudgetClaim, ProviderCallRecord)
        before = [db.query(model).count() for model in models]
    calls = len(sent)
    for rev, key in enumerate(("capacity-first", "capacity-retry"), 1):
        result = _execute(client, _change(doc, rev), nonce=key, idempotency_key=key)
        assert result["json"]["data"]["status"] == "queued", result
        outcome = worker.process_next_queued_run(timeout_seconds=0)
        assert outcome["status"] == "failed" and len(sent) == calls, outcome
        with get_session(url) as db:
            run = db.get(RunRecord, outcome["run_id"])
            assert run.error_code == "site_knowledge.capacity_exhausted"
            assert [db.query(model).count() for model in models] == before


def test_remote_metadata_only_republishes_without_charging(pilot):
    from app.adapters.providers.registry import resolve_execution_provider_adapters
    from app.core.models import SiteKnowledgeDocument

    url, settings, queue, client, grant, sent = pilot
    worker = RuntimeService(
        url, settings=settings, providers=resolve_execution_provider_adapters(settings),
        runtime_queue=queue, article_embedding_grant=grant,
    )
    _bind(pilot)
    doc = _sync_payload()["input"]["documents"][0]
    for rev, key in enumerate(("original", "link", "taxonomy", "changed"), 1):
        if key == "link":
            doc["url"] = "https://example.test/updated"
        if key == "taxonomy":
            doc["taxonomies"]["category"] = ["Updated"]
        if key == "changed":
            doc["title"] = "Different input with same hash"
        result = _execute(client, _change(doc, rev), nonce=key, idempotency_key=key)
        assert result["json"]["data"]["status"] == "queued", result
        outcome = worker.process_next_queued_run(timeout_seconds=0)
        assert outcome["status"] == "succeeded", outcome
        assert len(sent) == (2 if key == "changed" else 1)
        with get_session(url) as db:
            row = db.query(SiteKnowledgeDocument).one()
            assert row.url == doc["url"] and row.title == doc["title"]
            assert row.metadata_json["taxonomies"]["category"] == doc["taxonomies"]["category"]
            assert db.query(ProviderBudgetClaim).count() == len(sent) * 2


def test_remote_capacity_counts_net_replacement_not_intermediate_peak(pilot):
    from app.adapters.providers.registry import resolve_execution_provider_adapters
    from app.core.models import SiteKnowledgeChunk

    url, settings, queue, client, grant, sent = pilot
    grant = _bind(pilot)
    worker = RuntimeService(
        url, settings=settings.model_copy(update={"site_knowledge_max_indexed_chunks_per_site": 3}),
        providers=resolve_execution_provider_adapters(settings), runtime_queue=queue,
        article_embedding_grant=grant,
    )
    changes = [(123, 1), (124, 1400), (124, 1), (123, 1400), (124, 1400)]
    for rev, (post_id, size) in enumerate(changes, 1):
        doc = dict(_sync_payload()["input"]["documents"][0], post_id=post_id,
                   content_excerpt="x" * size)
        key = f"change-{rev}"
        result = _execute(client, _change(doc, rev), nonce=key, idempotency_key=key)
        assert result["json"]["data"]["status"] == "queued", result
        outcome = worker.process_next_queued_run(timeout_seconds=0)
        assert outcome["status"] == ("failed" if rev == 5 else "succeeded"), outcome
        assert len(sent) == [1, 3, 4, 6, 6][rev - 1]
        with get_session(url) as db:
            assert db.query(SiteKnowledgeChunk).count() == [1, 3, 2, 3, 3][rev - 1]
            assert db.query(SiteKnowledgeChunk).filter_by(post_id=123).count() == (
                1 if rev < 4 else 2
            )


@pytest.mark.parametrize("restore", ["active", "contract_full", "equal", "growth"])
def test_over_limit_contract_allows_replacement_but_not_growth(pilot, restore):
    from app.adapters.providers.registry import resolve_execution_provider_adapters
    from app.adapters.repositories.runtime_repository import RuntimeRepository
    from app.core.models import Plan, PlanVersion, SiteKnowledgeChunk, SiteKnowledgeDocument
    from app.domain.site_knowledge.contracts import SITE_KNOWLEDGE_STALE_POST_STATUS

    url, settings, queue, client, grant, sent = pilot
    settings = settings.model_copy(update={"site_knowledge_max_indexed_chunks_per_site": 2})
    grant = _bind(pilot)
    worker = RuntimeService(
        url, settings=settings, providers=resolve_execution_provider_adapters(settings),
        runtime_queue=queue, article_embedding_grant=grant,
    )

    revision = 0

    def submit(key, post_id, title, link):
        nonlocal revision
        revision += 1
        doc = dict(_sync_payload()["input"]["documents"][0], post_id=post_id, title=title, url=link)
        if restore == "growth" and not key.startswith("seed"):
            doc["content_excerpt"] = "x" * 1800
        result = _execute(client, _change(doc, revision), nonce=key, idempotency_key=key)
        assert result["json"]["data"]["status"] == "queued", result
        return worker.process_next_queued_run(timeout_seconds=0)

    link = "https://example.test/old"
    assert submit("seed-first", 123, "Original", link)["status"] == "succeeded"
    seed = submit("seed", 124, "Original", link)
    assert seed["status"] == "succeeded" and len(sent) == 2
    cap = 1 if restore in ("active", "contract_full") else 2
    with get_session(url) as db:
        if restore != "active":
            for model in (SiteKnowledgeDocument, SiteKnowledgeChunk):
                db.query(model).filter_by(post_id=124).update({
                    "post_status": SITE_KNOWLEDGE_STALE_POST_STATUS,
                })
        version = db.get(PlanVersion, db.get(RunRecord, seed["run_id"]).plan_version_id)
        db.add(Plan(plan_id="limited", name="Limited"))
        db.flush()
        version.plan_id = "limited"
        version.metadata_json = {**(version.metadata_json or {}), "max_vector_documents": cap}
        db.commit()
        assert worker._resolve_site_knowledge_account_limit(
            repository=RuntimeRepository(db), site_id="site_alpha"
        )[1] == cap
    if restore in ("contract_full", "growth"):
        for key in ("restore", "retry"):
            outcome = submit(key, 124, "Original", link)
            assert outcome["status"] == "failed" and len(sent) == 2
            with get_session(url) as db:
                assert db.get(RunRecord, outcome["run_id"]).error_code == (
                    "site_knowledge.capacity_exhausted"
                )
                assert not db.query(ProviderBudgetClaim).filter_by(index_bucket="contract").count()
                assert db.query(SiteKnowledgeDocument).filter_by(post_status="stale").count() == 1
        return
    title = "Original" if restore == "equal" else "New title"
    assert submit("edit", 124, title, link)["status"] == "succeeded"
    link = "https://example.test/new"
    for key in ("metadata", "repeat"):
        assert submit(key, 124, title, link)["status"] == "succeeded"
    for key in ("insert", "retry"):
        rejected = submit(key, 125, "Extra", link)
        assert rejected["status"] == "failed"
        with get_session(url) as db:
            assert db.get(RunRecord, rejected["run_id"]).error_code == (
                "site_knowledge.capacity_exhausted"
            )
            assert db.query(SiteKnowledgeDocument).count() == 2
            row = db.query(SiteKnowledgeDocument).filter_by(post_id=124).one()
            assert row.title == title and row.url == link and row.post_status == "publish"
            assert db.query(ProviderBudgetClaim).filter_by(index_bucket="contract").count() == 1
            assert len(sent) == 3


@pytest.mark.parametrize("target", ["partition", "missing_reader"])
@pytest.mark.parametrize("action", ["search", "delete", "status"])
def test_storage_partition_is_not_an_independent_text_site(pilot, target, action):
    from app.core.models import SiteKnowledgeDocument
    from app.domain.site_knowledge.service import SiteKnowledgeService
    from tests.api.test_site_knowledge_runtime import _search_payload, _status_payload

    url, settings, queue, client, _, sent = pilot
    doc = _sync_payload()["input"]["documents"][0]
    _seed_managed(pilot, [doc])
    sent.clear()
    with get_session(url) as db:
        seed_historical(SiteKnowledgeService(db, settings=settings), "site_alpha", [doc])
        db.commit()
    payload = _search_payload("Cloud managed site knowledge")
    if action == "delete":
        payload = _sync_payload()
        payload["input"] = dict(
            contract_version="site_knowledge_sync.v1", sync_mode="delete",
            source_items=[{"source_type": "post", "source_id": 123}],
            write_posture="suggestion_only", direct_wordpress_write=False,
        )
    if action == "status":
        payload = _status_payload()
    auth = dict(site_id="site_beta", key_id="key_beta") if target == "partition" else {}
    response = _execute(client, payload, idempotency_key="no-independent-text-site", **auth)
    if action == "delete":
        assert response["status_code"] == 403
    else:
        assert response["json"]["data"]["status"] == "failed"
        assert not response["json"]["data"].get("result")
    assert queue.consume(0) is None and not sent
    with get_session(url) as db:
        assert db.query(SiteKnowledgeDocument).count() == 2


@pytest.mark.parametrize(
    "case",
    [
        "result_only",
        "no_store",
        "reference_only",
        "wrong_task",
        "pii",
        "revoked",
        "bad_output",
        "withdrawn",
        "price_changed",
    ],
)
@pytest.mark.parametrize("milvus", [False, True])
@pytest.mark.usefixtures("historical_vector_hits")
def test_bound_site_answer(pilot, tmp_path, monkeypatch, case, milvus):
    import re

    from app.adapters.providers.registry import resolve_execution_provider_adapters
    from app.domain.site_knowledge.article_embedding import reader_key
    from tests.api import test_wordpress_ai_connector_runtime as wp
    from tests.api.test_wordpress_ai_connector_runtime import ProviderExecutionResult

    # Combine both fixtures' simulated provider accounts in the same temporary SQLite.
    url, settings, queue, client, grant, sent = pilot
    with get_session(url) as db:
        row = db.get(ServiceSetting, "provider_account_spend_budget")
        budgets = row.config_json["providers"]
        db.delete(row)
        db.get(ProviderConnection, "siliconflow").enabled = False
        db.commit()
    _, connector, provider = wp._build_client(tmp_path, database_url=url, price_text=True)
    # Both clients must use the same store for the synthetic site.
    if milvus:
        monkeypatch.setattr(settings, "site_knowledge_vector_backend", "zilliz_cloud")
    monkeypatch.setattr(connector.app.state.services.settings, "site_knowledge_vector_backend",
                        settings.site_knowledge_vector_backend)
    if milvus:
        from app.core.models import Site
        from app.domain.site_knowledge import article_projection as az

        hits = []
        searches = []

        class Store:
            collection = az.COLLECTION

            @property
            def client(self):
                return self

            def upsert_chunks(self, *, site_id, chunks):
                assert site_id == "site_beta" and len(chunks) == 1
                hits.append(dict(distance=1.0, entity=dict(
                    site_id=site_id, post_id=123, source_id=123, chunk_index=0,
                    content_hash=chunks[0]["content_hash"],
                )))

            def delete_source_index(self, site, kind, post):
                if kind == "post":
                    hits.clear()

            def search(self, **kwargs):
                assert kwargs["consistency_level"] == "Strong"
                assert '"page"' not in kwargs["filter"]
                searches.append(kwargs["filter"])
                return [hits]

        monkeypatch.setattr(az, "_backend", lambda _: Store())
    _bind(pilot)
    with get_session(url) as db:
        db.get(ProviderConnection, "siliconflow").enabled = True
        setting = db.get(ServiceSetting, "provider_account_spend_budget")
        setting.config_json = {"providers": {**budgets, **setting.config_json["providers"]}}
        row = db.get(ServiceSetting, reader_key("site_alpha"))
        row.config_json = dict(
            row.config_json,
            reference_search=case == "reference_only",
            site_answer_internal_query=case != "reference_only",
        )
        if milvus:
            row.config_json = dict(row.config_json, retrieval="milvus")
            index = db.get(Site, "site_beta")
            index.metadata_json = dict(
                index.metadata_json, milvus_manifest="current", article_projection_pending=[]
            )
        db.commit()
    body = _change()
    a = _execute(client, body, idempotency_key="seed-article")
    assert a["status_code"] == 200, a["json"].get("error_code")
    worker = RuntimeService(
        url,
        settings=settings,
        providers=resolve_execution_provider_adapters(settings),
        runtime_queue=queue,
    )
    assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
    assert len(sent) == 1
    q = wp._grounded_payload()

    def execute(request):
        provider.requests.append(request)
        prompt = request.input_payload["input"]
        source_id = re.search(r"sk:post:123:0:[0-9a-f]+", prompt).group()
        text = json.dumps(
            {
                "answer": "Public WordPress content is indexed.",
                "citations": [
                    {
                        "id": source_id,
                        "quote": "Cloud managed site knowledge indexes public WordPress content",
                    }
                ],
            }
        )
        return ProviderExecutionResult(
            output={"output_text": "{}" if case == "bad_output" else text},
            latency_ms=1,
            tokens_in=10,
            tokens_out=10,
            cost=0,
        )

    monkeypatch.setattr(provider, "execute", execute)
    q["data_classification"] = "internal"
    q.pop("policy")  # The Addon does not send a policy for registered tasks.
    scene = q["input"]["operation_contract"]["request"]
    scene["prompt"] = "Cloud   managed site knowledge"
    if case != "wrong_task":
        scene["task_contract"]["ability_name"] = "npcink-toolbox/answer-site-content"
    if case in ("no_store", "pii"):
        q.update(storage_mode="no_store", retention_ttl=0)
    if case == "pii":
        q.update(data_classification="pii")
        scene["prompt"] = "person@example.org"
    if case == "withdrawn":
        withdrawal = _change(revision=2)
        del withdrawal["input"]["operation_source"]
        withdrawal["input"].update(documents=[], withdrawn_post_ids=[123])
        assert (
            _execute(client, withdrawal, nonce="private", idempotency_key="private")["status_code"]
            == 200
        )
        assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
        assert len(sent) == 1
    if case in ("revoked", "price_changed"):
        original = SiliconFlowProviderAdapter.execute

        def revoke(self, request):
            result = original(self, request)
            with get_session(url) as db:
                row = db.get(ServiceSetting, reader_key("site_alpha"))
                delta = (
                    {"price_input": 0.8}
                    if case == "price_changed"
                    else {"site_answer_internal_query": False}
                )
                row.config_json = {**row.config_json, **delta}
                db.commit()
            return result

        monkeypatch.setattr(SiliconFlowProviderAdapter, "execute", revoke)
    response = wp._execute(connector, q, idempotency_key="answer")
    assert response.status_code == 200, response.json().get("error_code")
    data = response.json()["data"]
    replay = _execute(connector, q, nonce="replay", idempotency_key="answer")["json"]["data"]
    assert replay["idempotent_replay"] and replay["run_id"] == data["run_id"]
    success = case in ("result_only", "no_store")
    assert data["status"] == ("succeeded" if success else "failed"), data.get("error_code")
    if milvus:
        assert len(searches) == int(success or case == "bad_output")
    assert len(provider.requests) == int(success or case == "bad_output")
    assert sent[1:] == (
        [] if case in ("reference_only", "wrong_task", "pii", "withdrawn")
        else ["Cloud managed site knowledge"]
    )
    with get_session(url) as db:
        run = db.get(RunRecord, data["run_id"])
        assert not run.input_json and not run.execution_input_ciphertext
        assert "Cloud managed" not in json.dumps(run.policy_json)
        assert (
            db.query(ProviderCallRecord).filter_by(run_id=run.run_id, model_id=VL_MODEL).count()
            == len(sent) - 1
        )
        claims = db.query(ProviderBudgetClaim).filter_by(
            run_id=run.run_id, provider_id="siliconflow",
        ).all()
        assert len(claims) == 2 * (len(sent) - 1) and all(c.index_bucket is None for c in claims)
        if case == "no_store":
            assert run.result_json["output"] == {"stored": False, "status": "omitted"}
            assert "grounded_evidence" not in json.dumps(run.result_json)
            assert replay["result"] == run.result_json


def test_production_article_delivery_requires_site_bound_reader(pilot):
    from app.adapters.providers.registry import resolve_execution_provider_adapters
    from app.domain.site_knowledge.article_embedding import configured_reader, reader_key
    from tests.api.test_site_knowledge_runtime import _status_payload

    url, settings, queue, client, _, sent = pilot
    _bind(pilot)
    settings.environment = "production"
    settings.site_knowledge_vector_backend = "zilliz_cloud"
    def configure(**changes):
        with get_session(url) as db:
            row = db.get(ServiceSetting, reader_key("site_alpha"))
            row.config_json = dict(row.config_json, **changes)
            db.commit()

    def send(key, body):
        return _execute(client, body, nonce=key, idempotency_key=key)

    assert send("pilot-only", _change())["status_code"] == 403
    configure(deployment="production", retrieval="milvus")
    worker = RuntimeService(url, settings=settings, runtime_queue=queue,
                            providers=resolve_execution_provider_adapters(settings),
                            article_embedding_grant=configured_reader(url, "site_alpha"))
    assert send("milvus-mount", _change(revision=1))["status_code"] == 200
    configure(deployment="production", retrieval="postgres_json")
    assert send("reject-legacy", _change())["status_code"] == 503
    configure(deployment="production", retrieval="milvus")
    status = send("capability", _status_payload())["json"]["data"]["result"]
    assert status["article_delivery"] == {
        "site_id": "site_alpha", "environment": "production", "enabled": True,
        "native_search": False,
    }
    assert not sent
    wrong_site = _execute(client, _change(revision=2), site_id="site_beta", key_id="key_beta",
                          idempotency_key="wrong-site")
    assert wrong_site["status_code"] == 403
    stale_run_id = queue.consume(timeout_seconds=0)
    assert stale_run_id
    assert worker.cancel_run(stale_run_id, site_id="site_alpha")["status"] == "canceled"
    # Admission is the production boundary here; actual Zilliz execution is
    # intentionally not performed by this unit test.
    publish = send("publish", _change(revision=2))
    assert publish["status_code"] == 200
    assert not sent
    with get_session(url) as db:
        queued = db.get(RunRecord, publish["json"]["data"]["run_id"])
        assert queued and queued.status == "queued"


def test_rotated_paid_article_queue_cannot_spend_against_fresh_credential(pilot):
    from app.adapters.providers.registry import resolve_execution_provider_adapters
    from app.domain.site_knowledge.article_embedding import (
        NEW_ARTICLE_POLICY,
        reader_key,
        source_binding,
    )

    url, settings, queue, client, _, sent = pilot
    _bind(pilot)
    for env in (settings, client.app.state.services.settings):
        env.environment = "development"
        env.site_knowledge_vector_backend = "zilliz_cloud"
    with get_session(url) as db:
        reader = db.get_one(ServiceSetting, reader_key("site_alpha"))
        conn = db.get_one(ProviderConnection, "siliconflow")
        cfg = dict(reader.config_json, deployment="development", retrieval="milvus",
                   account_revision=source_binding(conn))
        db.add(ServiceSetting(setting_id=NEW_ARTICLE_POLICY, setting_kind=NEW_ARTICLE_POLICY,
                              status="ready", enabled=True, config_json=cfg))
        reader.config_json = dict(cfg, policy=NEW_ARTICLE_POLICY)
        db.commit()
    response = _execute(client, _change(), idempotency_key="before-rotation")
    assert response["json"]["data"]["status"] == "queued"
    with get_session(url) as db:
        conn = db.get_one(ProviderConnection, "siliconflow")
        conn.secret_ciphertext = encrypt_provider_connection_secret(
            "new-fixture", settings=settings,
        )
        db.commit()
    worker = RuntimeService(url, settings=settings, runtime_queue=queue,
                            providers=resolve_execution_provider_adapters(settings))
    result = worker.process_next_queued_run(timeout_seconds=0)
    assert result["status"] == "failed" and not sent
    with get_session(url) as db:
        run = db.get_one(RunRecord, result["run_id"])
        assert run.error_code == "provider.budget_configuration_missing"
        assert not db.query(ProviderBudgetClaim).count()


def test_auto_article_policy_stop_blocks_paid_worker_but_not_removal(pilot):
    from app.adapters.providers.registry import resolve_execution_provider_adapters
    from app.core.models import Site
    from app.domain.site_knowledge.article_embedding import (
        NEW_ARTICLE_POLICY,
        bind_new_article_index,
        configured_reader,
        reader_key,
    )

    url, settings, queue, client, grant, sent = pilot
    settings.environment = "production"
    client.app.state.services.settings.environment = "production"
    client.app.state.services.settings.site_knowledge_vector_backend = "zilliz_cloud"
    client.app.state.services.article_embedding_grant = None
    with get_session(url) as db:
        db.add(ServiceSetting(
            setting_id=NEW_ARTICLE_POLICY, setting_kind=NEW_ARTICLE_POLICY, status="ready",
            config_json=dict(deployment="production", retrieval="milvus", incremental=True,
                             account_revision=grant.account_revision,
                             probe_revision=VL_PROBE_REVISION,
                             price_revision="fixture", price_input=0.7),
        ))
        db.flush()
        site = db.get(Site, "site_alpha")
        bind_new_article_index(db, site)
        bind_new_article_index(db, site)
        assert "price_input" not in db.get(ServiceSetting, reader_key(site.site_id)).config_json
        db.commit()
    client.app.state.services.article_embedding_grant = configured_reader(url, "site_alpha")
    worker = RuntimeService(url, settings=settings, runtime_queue=queue,
                            providers=resolve_execution_provider_adapters(settings))

    def send(key, body):
        return _execute(client, body, nonce=key, idempotency_key=key)["status_code"]

    assert send("publish", _change()) == 200
    assert send("pending", _change(revision=2)) == 200
    with get_session(url) as db:
        db.get(ServiceSetting, NEW_ARTICLE_POLICY).enabled = False
        db.commit()
    assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "failed"
    stale_run_id = queue.consume(timeout_seconds=0)
    assert stale_run_id
    assert worker.cancel_run(stale_run_id, site_id="site_alpha")["status"] == "canceled"
    assert send("disabled", _change(revision=3)) == 503
    remove = _change(revision=4)
    remove["input"].pop("operation_source")
    remove["input"].update(documents=[], withdrawn_post_ids=remove["input"]["post_ids"])
    assert send("withdraw", remove) == 200
    assert not sent


@pytest.mark.parametrize("mode", ["empty", "withdraw_first", "remote_rows", "inactive", "pending"])
@pytest.mark.parametrize("environment", ["production", "development"])
def test_production_article_first_worker(pilot, monkeypatch, mode, environment):
    from app.adapters.providers.registry import resolve_execution_provider_adapters
    from app.core.models import Site
    from app.domain.site_knowledge import article_projection as az
    from app.domain.site_knowledge.article_embedding import configured_reader, reader_key

    url, settings, queue, client, _, sent = pilot
    _bind(pilot)
    from app.domain.site_knowledge.article_embedding import NEW_ARTICLE_POLICY, source_binding

    settings.environment = environment
    client.app.state.services.settings.environment = environment
    client.app.state.services.settings.site_knowledge_vector_backend = "zilliz_cloud"
    settings.site_knowledge_vector_backend = "zilliz_cloud"
    with get_session(url) as db:
        row = db.get(ServiceSetting, reader_key("site_alpha"))
        row.config_json = dict(row.config_json, deployment=environment, retrieval="milvus")
        if environment == "development":
            conn = db.get_one(ProviderConnection, "siliconflow")
            row.config_json = dict(row.config_json, account_revision=source_binding(conn))
            db.add(ServiceSetting(
                setting_id=NEW_ARTICLE_POLICY, setting_kind=NEW_ARTICLE_POLICY, status="ready",
                enabled=True, config_json=dict(row.config_json),
            ))
            row.config_json = dict(row.config_json, policy=NEW_ARTICLE_POLICY)
            monkeypatch.setattr(az, "SECRET", az.Path("/nonexistent/native_article_milvus"))
        index = db.get(Site, "site_beta")
        if mode == "pending":
            index.metadata_json = {**index.metadata_json, az.PENDING: [123]}
        db.commit()
    writes = []
    queries = []
    probe = ""

    class Store:
        collection = az.COLLECTION

        @property
        def client(self):
            return self

        def query(self, **kwargs):
            queries.append(kwargs)
            if probe == "timeout":
                raise TimeoutError
            if probe == "drift":
                return [{"site_id": "site_beta"}]
            return [{"site_id": "site_beta"}] if mode == "remote_rows" else []

        def close(self):
            pass

        def upsert_chunks(self, *, site_id, chunks):
            writes.append((site_id, chunks[0]["post_id"]))

        def delete_source_index(self, site, kind, post):
            writes.append((site, kind, post))

    if mode != "inactive":
        monkeypatch.setattr(az, "_backend", lambda _: Store())
    worker = RuntimeService(url, settings=settings, runtime_queue=queue,
                            providers=resolve_execution_provider_adapters(settings),
                            article_embedding_grant=configured_reader(url, "site_alpha"))
    rev = 1
    if mode == "withdraw_first":
        early = _change()
        early["input"].pop("operation_source")
        early["input"].update(documents=[], withdrawn_post_ids=[123])
        assert _execute(client, early, idempotency_key="early")["status_code"] == 200
        if environment == "development":
            # A queued free withdrawal must survive rotation. The next paid run uses the new key.
            with get_session(url) as db:
                conn = db.get_one(ProviderConnection, "siliconflow")
                conn.secret_ciphertext = encrypt_provider_connection_secret(
                    "replacement-fixture", settings=settings,
                )
                db.commit()
            worker = RuntimeService(url, settings=settings, runtime_queue=queue,
                                    providers=resolve_execution_provider_adapters(settings))
            assert worker.providers["siliconflow"].api_key == "replacement-fixture"
        assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
        assert writes == [("site_beta", "post", 123)] and not sent
        writes.clear()
        rev += 1
    assert _execute(client, _change(revision=rev), idempotency_key="first")["status_code"] == 200
    result = worker.process_next_queued_run(timeout_seconds=0)
    if mode in {"empty", "withdraw_first", "remote_rows"}:
        assert queries == [
            dict(
                collection_name=az.COLLECTION,
                filter='site_id == "site_beta"',
                output_fields=["site_id"],
                limit=1,
                consistency_level="Strong",
            )
        ] * (1 if mode == "remote_rows" else 2)
    else:
        assert not queries
    if mode not in {"empty", "withdraw_first"}:
        assert result["status"] == "failed" and not sent and not writes
        with get_session(url) as db:
            assert not db.query(ProviderBudgetClaim).count()
            assert not db.query(ProviderCallRecord).count()
        return
    assert result["status"] == "succeeded" and len(sent) == 1
    assert writes == [("site_beta", 123)]
    remove = _change(revision=rev + 1)
    remove["input"].pop("operation_source")
    remove["input"].update(documents=[], withdrawn_post_ids=[123])
    assert _execute(client, remove, idempotency_key="remove")["status_code"] == 200
    assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
    assert writes[-1] == ("site_beta", "post", 123) and len(sent) == 1

    # Delivery did not grant search. Enable it explicitly only for this fixture.
    with get_session(url) as db:
        keys = [reader_key("site_alpha")]
        if environment == "development":
            keys.append(NEW_ARTICLE_POLICY)
        for key in keys:
            row = db.get(ServiceSetting, key)
            row.config_json = dict(row.config_json, native_search=True)
        db.commit()

    for probe in ("pending", "timeout", "drift", "empty"):
        if probe in {"pending", "timeout"}:
            with get_session(url) as db:
                index = db.get(Site, "site_beta")
                index.metadata_json = {**index.metadata_json,
                                       az.PENDING: [123] if probe == "pending" else []}
                db.commit()
        count = len(queries)
        response = _execute(client, safe(_native_articles()), idempotency_key=f"search-{probe}")
        data = response["json"]["data"]
        assert len(sent) == 1
        assert queries[count:] == ([] if probe == "pending" else [queries[0]])
        with get_session(url) as db:
            for model in (ProviderCallRecord, ProviderBudgetClaim):
                assert not db.query(model).filter_by(run_id=data["run_id"]).count()
            metric = db.query(SiteKnowledgeSearchMetric).filter_by(run_id=data["run_id"]).one()
            assert metric.no_hit is (probe == "empty")
            if probe == "empty":
                assert data["status"] == "succeeded" and data["result"]["results"] == []
            else:
                assert data["status"] == "failed"
                assert metric.error_code == "site_knowledge.index_not_ready"
