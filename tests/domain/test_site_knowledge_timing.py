from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from app.api.routes.runtime import _log_runtime_execute_timing
from app.domain.site_knowledge.native_media import _log_media_search_timing
from app.domain.site_knowledge.service import SiteKnowledgeService


@pytest.mark.parametrize(
    "environment, expected", [("development", True), ("test", True), ("production", False)]
)
def test_site_knowledge_search_timing_is_development_only(
    caplog: pytest.LogCaptureFixture, environment: str, expected: bool,
) -> None:
    service = SiteKnowledgeService.__new__(SiteKnowledgeService)
    service.settings = SimpleNamespace(environment=environment)
    caplog.set_level(logging.INFO)

    service._log_search_timing(
        run_id="run_article_timing",
        input_payload={"search_surface": "untrusted-surface-value"},
        intent="article_search",
        embedding_ms=1.2,
        retrieval_ms=2.3,
        total_ms=3.4,
    )

    records = [
        record for record in caplog.records
        if record.name == "app.domain.site_knowledge.service"
    ]
    assert bool(records) is expected
    if expected:
        assert records[-1].run_id == "run_article_timing"
        assert records[-1].site_knowledge_timing is True
        assert "embedding_ms=1.2" in records[-1].getMessage()
        assert "untrusted-surface-value" not in records[-1].getMessage()


@pytest.mark.parametrize(
    "environment, expected", [("development", True), ("test", True), ("production", False)]
)
def test_native_media_search_timing_is_development_only(
    caplog: pytest.LogCaptureFixture, environment: str, expected: bool,
) -> None:
    caplog.set_level(logging.INFO)
    settings = SimpleNamespace(environment=environment)
    _log_media_search_timing(
        settings,
        run_id="run_media_timing",
        embedding_ms=1.2,
        retrieval_ms=2.3,
        total_ms=3.4,
    )

    records = [
        record for record in caplog.records
        if record.name == "app.domain.site_knowledge.native_media"
    ]
    assert bool(records) is expected
    if expected:
        assert records[-1].run_id == "run_media_timing"
        assert records[-1].site_knowledge_timing is True


@pytest.mark.parametrize(
    "environment, expected", [("development", True), ("test", True), ("production", False)]
)
def test_runtime_execute_timing_is_development_only(
    caplog: pytest.LogCaptureFixture, environment: str, expected: bool,
) -> None:
    caplog.set_level(logging.INFO)
    service = SimpleNamespace(settings=SimpleNamespace(environment=environment))
    _log_runtime_execute_timing(
        service,
        run_id="run_runtime_timing",
        surface="untrusted-surface-value",
        intent="untrusted-intent-value",
        auth_ms=1.0,
        build_ms=2.0,
        service_resolve_ms=3.0,
        execute_ms=4.0,
        response_ms=5.0,
        total_ms=15.0,
    )

    records = [record for record in caplog.records if record.name == "app.api.routes.runtime"]
    assert bool(records) is expected
    if expected:
        assert records[-1].run_id == "run_runtime_timing"
        assert records[-1].runtime_search_timing is True
        assert "untrusted-surface-value" not in records[-1].getMessage()
        assert "untrusted-intent-value" not in records[-1].getMessage()
        assert "intent=unknown" in records[-1].getMessage()
