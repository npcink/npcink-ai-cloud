"""Check the signed runtime and its existing read-only diagnostic projection together."""

from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.db import get_session
from app.core.models import ServiceSetting, Site, SiteKnowledgeChunk, SiteKnowledgeSearchMetric
from app.domain.observability.cli_events import _safe_row
from app.domain.site_knowledge import article_projection
from app.domain.site_knowledge.article_embedding import ARTICLE_SPACE, reader_key
from tests.api.test_native_article_embedding import (
    _bind,
    _seed_managed,
    pilot,  # noqa: F401
    safe,
)
from tests.api.test_site_knowledge_runtime import _execute, _native_articles, _sync_payload


@pytest.mark.parametrize("mode", ["sql", "pending", "missing", "hit", "offline"])
def test_native_backend_and_replay(pilot, monkeypatch, mode):  # noqa: F811
    url, _, _, client, _, sent = pilot
    _seed_managed(pilot, _sync_payload()["input"]["documents"])
    _bind(pilot)
    sent.clear()
    calls = []

    def search(**kwargs):
        calls.append(kwargs["collection_name"])
        if mode == "offline":
            raise TimeoutError
        return [[hit]] if mode == "hit" else [[]]

    store = SimpleNamespace(
        collection=article_projection.COLLECTION, client=SimpleNamespace(search=search)
    )
    monkeypatch.setattr(article_projection, "_backend", lambda settings: store)
    if mode != "sql":
        with get_session(url) as session:
            row = session.get(ServiceSetting, reader_key("site_alpha"))
            row.config_json = dict(row.config_json, retrieval="milvus")
            index = session.get(Site, "site_beta")
            index.metadata_json = dict(
                index.metadata_json,
                milvus_manifest="current",
                article_projection_pending=[123] if mode == "pending" else [],
            )
            chunk = session.scalars(select(SiteKnowledgeChunk)).one()
            hit = {
                "distance": 1.0,
                "entity": dict(
                    site_id=chunk.site_id,
                    post_id=chunk.post_id,
                    source_id=chunk.source_id,
                    chunk_index=chunk.chunk_index,
                    content_hash=article_projection._stamp(chunk),
                ),
            }
            session.commit()
    payload = safe(_native_articles())
    data = _execute(client, payload)["json"]["data"]
    assert data["status"] == (
        "succeeded" if mode == "hit" else "failed"
    )
    replay = _execute(client, payload, nonce="again")["json"]["data"]
    assert replay["run_id"] == data["run_id"] and replay["idempotent_replay"]
    if mode == "sql":
        assert data["error_code"] == "site_knowledge.index_not_ready"
    assert sent == ([] if mode in ("sql", "pending") else ["needle"])
    assert calls == ([store.collection] if mode in ("hit", "missing", "offline") else [])
    with get_session(url) as db:
        metric = db.scalars(select(SiteKnowledgeSearchMetric)).one()
        assert metric.run_id == data["run_id"]
        assert metric.vector_backend == ("postgres_json" if mode == "sql" else "milvus")
        assert not metric.no_hit
        assert metric.result_count == int(mode == "hit")
        assert (
            _safe_row({"vector_backend": metric.vector_backend})["vector_backend"]
            == metric.vector_backend
        )


def test_projection_not_selected_for_other_surfaces():
    run = SimpleNamespace(policy_json={ARTICLE_SPACE: {"retrieval": "milvus"}})
    assert article_projection.search_binding(run, native=False) is None
    assert article_projection.search_binding(None, native=True) is None
    assert _safe_row({"vector_backend": "not-allowed"})["vector_backend"] is None
