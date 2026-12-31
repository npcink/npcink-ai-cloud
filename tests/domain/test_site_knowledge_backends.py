from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.domain.site_knowledge.backends import (
    SiteKnowledgeBackendError,
    ZillizCloudSiteKnowledgeBackend,
)


@pytest.mark.parametrize("failure", [OSError("private endpoint/token"), RuntimeError("DNS")])
def test_zilliz_connection_failure_becomes_safe_backend_error(
    monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    def connect(**_kwargs: object) -> None:
        raise failure

    monkeypatch.setitem(
        sys.modules, "pymilvus", SimpleNamespace(DataType=object, MilvusClient=connect)
    )
    settings = Settings(
        _env_file=None,
        environment="test",
        site_knowledge_zilliz_uri="https://vector.example.invalid",
        site_knowledge_zilliz_token="test-only-token",
    )

    with pytest.raises(SiteKnowledgeBackendError) as captured:
        ZillizCloudSiteKnowledgeBackend(settings)

    assert captured.value.error_code == "site_knowledge.zilliz_connection_failed"
    assert captured.value.message == "Zilliz site knowledge connection is not ready"
    assert captured.value.__cause__ is failure


def test_zilliz_connection_does_not_swallow_worker_shutdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def connect(**_kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setitem(
        sys.modules, "pymilvus", SimpleNamespace(DataType=object, MilvusClient=connect)
    )
    settings = Settings(
        _env_file=None,
        environment="test",
        site_knowledge_zilliz_uri="https://vector.example.invalid",
        site_knowledge_zilliz_token="test-only-token",
    )

    with pytest.raises(KeyboardInterrupt):
        ZillizCloudSiteKnowledgeBackend(settings)


@pytest.mark.parametrize("response", [None, [], [None], [[], []], [[{}, {}]], [[{}]], [[]]])
def test_zilliz_search_only_accepts_an_explicit_empty_batch(response):
    calls = []

    def search(**kwargs):
        calls.append(kwargs)
        return response

    backend = object.__new__(ZillizCloudSiteKnowledgeBackend)
    backend.collection = "fixture"
    backend.client = SimpleNamespace(search=search)

    def request():
        return backend.search(
            site_id="site_a",
            query_embedding=[1.0],
            post_types=["post"],
            statuses=["publish"],
            source_types=["post"],
            current_post_id=7,
            limit=1,
        )

    if response == [[]]:
        assert request() == []
    else:
        with pytest.raises(SiteKnowledgeBackendError) as exc:
            request()
        assert exc.value.error_code == "site_knowledge.index_not_ready"
    (call,) = calls
    assert call["collection_name"] == "fixture" and call["data"] == [[1.0]]
    assert 'site_id == "site_a"' in call["filter"] and "post_id != 7" in call["filter"]
    assert "consistency_level" not in call


@pytest.mark.parametrize("environment", ["development", "production", "staging", "test"])
def test_vector_default_and_retired_selection(environment, monkeypatch):
    monkeypatch.delenv("NPCINK_CLOUD_SITE_KNOWLEDGE_VECTOR_BACKEND", raising=False)
    config = dict(
        environment=environment, admin_key_sha256="a" * 64,
        browser_origin_allowlist="https://example.test", trusted_host_allowlist="example.test",
    )
    assert Settings(_env_file=None, **config).site_knowledge_vector_backend == "zilliz_cloud"
    if environment != "test":
        with pytest.raises(ValueError, match="site_knowledge_vector_backend must be zilliz_cloud"):
            Settings(_env_file=None, site_knowledge_vector_backend="postgres_json", **config)
