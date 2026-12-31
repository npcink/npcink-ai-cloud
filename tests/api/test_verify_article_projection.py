"""Exercise a real signed change and Worker. Only the two external transports are fake."""

from unittest.mock import Mock

import pytest
from sqlalchemy.orm.attributes import flag_modified

from app.adapters.providers.registry import resolve_execution_provider_adapters
from app.core.db import get_session
from app.core.models import (
    RunRecord,
    ServiceSetting,
    Site,
    SiteKnowledgeChunk,
    SiteKnowledgeDocument,
)
from app.domain.runtime.service import RuntimeService
from app.domain.site_knowledge import article_projection as az
from app.domain.site_knowledge.article_embedding import configured_reader, reader_key
from app.domain.site_knowledge.backends import (
    SiteKnowledgeBackendError,
    ZillizCloudSiteKnowledgeBackend,
)
from app.ops.verify_article_projection import verify_and_register
from tests.api.test_native_article_embedding import (
    _bind,
    _change,
    _execute,
    _native_articles,
    _sync_payload,
    safe,
)
from tests.api.test_native_article_embedding import (
    pilot as pilot,
)


@pytest.mark.parametrize(
    "fault",
    [
        "ok",
        "multi",
        "duplicate",
        "pending",
        "unknown_pending",
        "revoked",
        "account",
        "digest",
        "version",
        "receipt",
        "boolean_count",
        "missing_sql",
        "count",
        "missing",
        "extra",
        "wrong_site",
        "stale",
        "vector",
        "denied",
        "production",
        "inflight",
    ],
)
def test_register_only_verified_article_projection(pilot, monkeypatch, fault):
    url, settings, queue, client, _, sent = pilot
    settings.site_knowledge_vector_backend = "zilliz_cloud"
    _bind(pilot)
    with get_session(url) as db:
        row = db.get(ServiceSetting, reader_key("site_alpha"))
        row.config_json = dict(row.config_json, retrieval="milvus")
        db.commit()
    grant = configured_reader(url, "site_alpha")
    rpc = Mock(spec=["upsert", "delete", "query", "search", "close"])
    backend = object.__new__(ZillizCloudSiteKnowledgeBackend)
    backend.client = rpc
    backend.collection = az.COLLECTION
    monkeypatch.setattr(az, "_backend", lambda _: backend)
    worker = RuntimeService(
        url,
        settings=settings,
        runtime_queue=queue,
        providers=resolve_execution_provider_adapters(settings),
    )
    document = _sync_payload()["input"]["documents"][0]
    if fault in {"multi", "duplicate"}:
        document["content_excerpt"] = "public text " * 120
    assert (
        _execute(client, _change(document), idempotency_key="seed")["json"]["data"]["status"]
        == "queued"
    )
    outcome = worker.process_next_queued_run(timeout_seconds=0)
    total = 2 if fault in {"multi", "duplicate"} else 1
    assert outcome["status"] == "succeeded" and len(sent) == total
    hits = rpc.upsert.call_args.kwargs["data"]
    assert len(hits) == total
    hit = hits[0]
    rpc.reset_mock()
    with get_session(url) as db:
        index = db.get(Site, "site_beta")
        account = index.account_id
        meta = dict(index.metadata_json)
        assert meta[az.PENDING] == [] and "milvus_manifest" not in meta
        if fault == "pending":
            meta[az.PENDING] = [123]
        if fault == "unknown_pending":
            del meta[az.PENDING]
        if fault == "revoked":
            db.get(ServiceSetting, reader_key("site_alpha")).enabled = False
        if fault == "account":
            account = "another"
        if fault == "digest":
            meta["digest"] = "changed"
        if fault == "version":
            meta["article_revisions"] = {"123": 2}
        if fault == "receipt":
            db.query(SiteKnowledgeDocument).one().last_sync_run_id = None
        if fault == "boolean_count":
            run = db.get(RunRecord, outcome["run_id"])
            run.result_json = dict(
                run.result_json, sync=dict(run.result_json["sync"], indexed_chunks=True)
            )
            # Python considers True == 1, so explicitly persist the invalid JSON type.
            flag_modified(run, "result_json")
            db.flush()
            db.refresh(run)
            assert run.result_json["sync"]["indexed_chunks"] is True
        if fault == "missing_sql":
            db.delete(db.query(SiteKnowledgeChunk).one())
        if fault == "inflight":
            db.get(RunRecord, outcome["run_id"]).status = "running"
        index.metadata_json = meta
        db.commit()
    if fault == "production":
        settings.environment = "production"

    def query(**kw):
        assert kw["collection_name"] == az.COLLECTION and kw["consistency_level"] == "Strong"
        assert kw["timeout"] == settings.site_knowledge_zilliz_timeout_seconds
        assert kw["filter"] == 'site_id == "site_beta"'
        if fault == "denied":
            raise PermissionError
        if kw["output_fields"] == ["count(*)"]:
            return [{"count(*)": 2 if fault == "count" else total}]
        assert kw["limit"] == total + 1
        if fault == "duplicate":
            return [hit, hit]
        if fault == "missing":
            return []
        if fault == "extra":
            return [hit, dict(hit, id="other")]
        if fault == "wrong_site":
            return [dict(hit, site_id="other")]
        if fault == "stale":
            return [dict(hit, content_hash="old")]
        if fault == "vector":
            return [dict(hit, vector=[0.0] * 4095 + [1.0])]
        return hits[::-1]

    rpc.query.side_effect = query

    def register():
        verify_and_register(settings, expected=grant, account_id=account)

    if fault in {"ok", "multi"}:
        register()
    with pytest.raises(SiteKnowledgeBackendError):
        register()
    assert (
        len(sent) == total
        and not rpc.upsert.called
        and not rpc.delete.called
        and not rpc.search.called
    )
    with get_session(url) as db:
        if fault in {"ok", "multi"}:
            meta["milvus_manifest"] = grant.manifest
        assert db.get(Site, "site_beta").metadata_json == meta
    if fault in {"ok", "multi"}:
        assert rpc.query.call_count == 2
        rpc.search.return_value = [[dict(entity=hit, distance=1.0)]]
        data = _execute(client, safe(_native_articles()), idempotency_key="lookup")["json"]["data"]
        assert data["status"] == "succeeded" and data["result"]["results"][0]["post_id"] == 123
        assert len(sent) == total + 1 and rpc.search.call_count == 1
    elif fault not in {
        "duplicate",
        "count",
        "missing",
        "extra",
        "wrong_site",
        "stale",
        "vector",
        "denied",
    }:
        assert not rpc.query.called
