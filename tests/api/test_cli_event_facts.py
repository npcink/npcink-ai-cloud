from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

import pytest

from app.core.config import Settings
from app.core.db import dispose_engine, get_session
from app.core.models import (
    MediaArtifact,
    MediaDerivativeJobMetric,
    ProviderCallRecord,
    Site,
    SiteKnowledgeIndexJobMetric,
)
from app.domain.media_derivatives.metrics import record_media_derivative_job_metric
from app.domain.media_derivatives.processor import MediaDerivativeResult
from app.domain.observability.cli_events import event_page
from app.domain.observability.plugin_events import PluginObservabilityService
from app.domain.site_knowledge.contracts import (
    SITE_KNOWLEDGE_SEARCH_ABILITY,
    SITE_KNOWLEDGE_SYNC_ABILITY,
)
from app.domain.site_knowledge.metrics import (
    record_site_knowledge_failure_metric,
    record_site_knowledge_run_metric,
)
from tests.api.test_admin_cli_tokens import _build_admin_client, _cli_headers, _issue_token
from tests.api.test_media_observability_admin import _run_record


class Reader(Protocol):
    def __call__(self, dataset: str, run_id: str | None = None) -> list[dict[str, Any]]: ...


Facts = tuple[str, datetime, Reader]


@pytest.fixture
def facts(tmp_path: Path) -> Iterator[Facts]:
    db, client = _build_admin_client(tmp_path)
    now = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=1)
    try:
        headers = _cli_headers(str(_issue_token(client)["token"]))
        client.cookies.clear()
        with get_session(db) as session:
            session.add_all(Site(site_id=x, name="private") for x in ("a", "b"))
            session.commit()

        def read(dataset: str, run_id: str | None = None) -> list[dict[str, Any]]:
            response = client.get(
                "/internal/admin/v1/diagnostic-events",
                headers=headers,
                params={
                    "dataset": dataset,
                    **({"run_id": run_id} if run_id is not None else {}),
                    "site_id": "a",
                    "since": now.isoformat(),
                    "until": datetime.now(UTC).isoformat(),
                },
            )
            assert response.status_code == 200, response.text
            assert "private" not in response.text
            items = response.json()["data"]["items"]
            assert all(item["site_id"] == "a" for item in items)
            return items

        yield db, now, read
    finally:
        dispose_engine(db)


def test_plugin_receipt_window_and_verified_links(facts: Facts) -> None:
    db, now, read = facts
    with get_session(db) as session:
        for name, site in (("same", "a"), ("private-other", "b")):
            run = _run_record(name, site, status="succeeded", now=now)
            run.ability_name = SITE_KNOWLEDGE_SEARCH_ABILITY
            session.add(run)
        session.commit()
    emitted = (now - timedelta(hours=2)).isoformat()
    captured = (now - timedelta(hours=1)).isoformat()
    base = dict(
        plugin_slug="npcink-cloud-addon",
        event_kind="adapter.completed",
        source="local",
        ability_id=SITE_KNOWLEDGE_SEARCH_ABILITY,
        method="post",
        status_code=201,
        emitted_at=emitted,
        captured_at=captured,
        latency_ms=123,
        adapter_request_id="private-request",
        proposal_id="private-proposal",
        status_detail="private-detail",
        route="/private",
        task_key="private-payload",
    )
    PluginObservabilityService(db).ingest_events(
        site_id="a",
        key_id="private-key",
        received_at=now,
        events=[
            dict(base, event_id="private-1", correlation_id="same"),
            dict(base, event_id="private-2", correlation_id="private-other"),
            dict(base, event_id="private-3", correlation_id="same", ability_id="private/claim"),
            dict(
                base,
                event_id="private-4",
                correlation_id="private-unknown",
                adapter_request_id="same",
                source="private",
                method="private",
                status_code=777,
                plugin_version="https://private",
                error_code="https://private",
            ),
        ],
    )
    unknown, mismatch, other, linked = read("plugins")
    assert linked["run_id"] == "same" and linked["ability_id"] == SITE_KNOWLEDGE_SEARCH_ABILITY
    assert linked["emitted_at"] == emitted and linked["captured_at"] == captured
    assert linked["received_at"] == now.isoformat() and linked["latency_ms"] == 123
    assert (linked["source"], linked["method"], linked["status_code"]) == ("local", "POST", 201)
    assert mismatch["run_id"] == "same" and mismatch["ability_id"] is None
    for row in (unknown, other):
        assert row["run_id"] is None and row["ability_id"] is None
    assert unknown["source"] is unknown["method"] is unknown["status_code"] is None
    assert not linked.keys() & {
        "event_id",
        "correlation_id",
        "payload_json",
        "key_id",
        "route",
        "proposal_id",
        "adapter_request_id",
        "status_detail",
        "dedupe_key",
    }


def test_local_toolkit_failure_groups(facts: Facts) -> None:
    db, now, read = facts
    base = dict(
        plugin_slug="npcink-abilities-toolkit",
        source="local",
        event_kind="abilities.callback.failed",
        status="error",
        error_code="abilities.callback_error",
        status_detail="private-detail",
        ability_id="private/search",
    )
    service = PluginObservabilityService(db)
    service.ingest_events(
        site_id="a",
        key_id="private-key",
        received_at=now,
        events=[
            dict(base, event_id="first"),
            dict(base, event_id="second", ability_id="private/read"),
            dict(base, event_id="repeat", status_detail="private-other"),
            dict(base, event_id="unknown", correlation_id="private-unverified"),
            dict(base, event_id="empty", ability_id=""),
            dict(base, event_id="other", plugin_slug="other"),
        ],
    )
    service.ingest_events(
        site_id="b", key_id="b-key", received_at=now, events=[dict(base, event_id="cross-site")]
    )
    other, empty, unknown, repeat, second, first = read("plugins")
    group = "local_ability_page_group"
    assert first[group] == repeat[group] == repeat["id"] != second[group]
    for row in (other, empty, unknown):
        assert group not in row
    for row in (first, second, repeat):
        assert row["ability_id"] is row["run_id"] is None
        assert not row.keys() & {"_local_ability", "status_detail"}

    def page(cursor: int) -> list[dict[str, Any]]:
        items = event_page(
            db,
            dataset="plugins",
            since=now,
            until=datetime.now(UTC),
            site_id=None,
            after_id=cursor,
            limit=10,
        )["items"]
        assert isinstance(items, list)
        return items

    cross_site, *site_a = page(0)
    assert cross_site["site_id"] == "b" and cross_site[group] != site_a[-1][group]
    assert page(second["id"])[0][group] == first["id"]


def test_knowledge_recorded_units_and_search_outcomes(facts: Facts) -> None:
    db, now, read = facts
    settings = Settings.model_construct(
        site_knowledge_embedding_provider="siliconflow",
        site_knowledge_embedding_model="BAAI/bge-m3",
        site_knowledge_embedding_dimensions=1024,
        site_knowledge_vector_backend="zilliz_cloud",
    )
    with get_session(db) as session:
        for name in ("hit", "empty", "failed", "private-cross"):
            failed = name == "failed"
            run = _run_record(
                name,
                "b" if name == "private-cross" else "a",
                status="failed" if failed else "succeeded",
                now=now,
            )
            run.ability_name = SITE_KNOWLEDGE_SEARCH_ABILITY
            session.add(run)
            session.flush()
            payload = {
                "query": "  私   private  ",
                "max_results": 7,
                "intent": "private" if failed else "site_search",
            }
            start = now - timedelta(milliseconds=1250)
            if failed:
                record_site_knowledge_failure_metric(
                    session=session,
                    run=run,
                    input_payload=payload,
                    error_code="search.failed",
                    execution_started_at=start,
                    settings=settings,
                )
            else:
                results = (
                    [{"score": 0.75, "text": "private"}, {"score": 0.25}] if name == "hit" else []
                )
                record_site_knowledge_run_metric(
                    session=session,
                    run=run,
                    input_payload=payload,
                    result_json={"status": "ready", "results": results},
                    execution_started_at=start,
                    settings=settings,
                )
        sync = _run_record("sync", "a", status="failed", now=now)
        sync.ability_name = SITE_KNOWLEDGE_SYNC_ABILITY
        session.add(sync)
        session.flush()
        record_site_knowledge_failure_metric(
            session=session,
            run=sync,
            input_payload={"sync_mode": "delete"},
            error_code="index.failed",
            execution_started_at=now - timedelta(milliseconds=234),
            settings=settings,
        )
        session.add(
            SiteKnowledgeIndexJobMetric(
                site_id="a",
                run_id="private-cross",
                status="failed",
                sync_mode="private",
                embedding_provider="private",
                embedding_model="https://private",
                vector_backend="private",
                account_id="private",
                subscription_id="private",
            )
        )
        session.commit()
    invalid, index = read("knowledge-index")
    assert index["sync_mode"] == "delete" and index["duration_ms"] == 234
    assert all(
        invalid[k] is None
        for k in ("run_id", "sync_mode", "embedding_provider", "embedding_model", "vector_backend")
    )
    failed_row, empty, hit = read("knowledge-search")
    for row in (index, failed_row, empty, hit):
        assert (
            row["embedding_provider"] == "siliconflow" and row["embedding_model"] == "BAAI/bge-m3"
        )
        assert row["embedding_dimensions"] == 1024 and row["vector_backend"] == "zilliz_cloud"
        assert row["finished_at"] == now.isoformat()
        assert not row.keys() & {"query_hash", "filter_json", "account_id", "subscription_id"}
    assert hit["intent"] == "site_search" and hit["query_chars"] == len("私 private")
    assert hit["max_results"] == 7 and hit["latency_ms"] == 1250
    assert hit["result_count"] == 2 and hit["no_hit"] is False
    assert (hit["top1_score"], hit["avg_score"]) == (0.75, 0.5)
    assert empty["result_count"] == 0 and empty["no_hit"] is True
    assert failed_row["status"] == "failed" and failed_row["intent"] is None
    assert failed_row["result_count"] is failed_row["no_hit"] is None
    for row in (failed_row, empty):
        assert row["top1_score"] is row["avg_score"] is None


def test_knowledge_exact_run_distinguishes_unresolved_from_failed_call(facts: Facts) -> None:
    db, now, read = facts
    model = "Qwen/Qwen3-VL-Embedding-8B"
    with get_session(db) as session:
        for key, ability in (
            ("blocked", SITE_KNOWLEDGE_SYNC_ABILITY),
            ("attempt", SITE_KNOWLEDGE_SEARCH_ABILITY),
        ):
            run = _run_record(key, "a", status="failed", now=now)
            run.ability_name = ability
            session.add(run)
            session.flush()
            blocked = key == "blocked"
            record_site_knowledge_failure_metric(
                session=session,
                run=run,
                input_payload={"sync_mode": "refresh"} if blocked else {"query": "private"},
                error_code="site_knowledge.scope_invalid" if blocked else "provider.timeout",
                execution_started_at=now,
                settings=Settings.model_construct(
                    site_knowledge_embedding_provider="unknown" if blocked else "siliconflow",
                    site_knowledge_embedding_model="unknown" if blocked else model,
                    site_knowledge_embedding_dimensions=0 if blocked else 4096,
                    site_knowledge_vector_backend="unknown" if blocked else "zilliz_cloud",
                ),
            )
        session.add(
            ProviderCallRecord(
                run_id="attempt",
                provider_id="siliconflow",
                model_id=model,
                instance_id="i",
                region="r",
                latency_ms=0,
                error_code="provider.timeout",
                created_at=now,
            )
        )
        session.commit()

    (index,) = read("knowledge-index", "blocked")
    assert index["run_id"] == "blocked" and index["status"] == "failed"
    assert index["embedding_model"] == "unknown" and index["embedding_dimensions"] == 0
    assert index["embedding_provider"] is None and index["vector_backend"] is None
    assert read("provider-calls", "blocked") == []
    assert read("knowledge-search", "blocked") == read("knowledge-index", "attempt") == []
    (search,) = read("knowledge-search", "attempt")
    (call,) = read("provider-calls", "attempt")
    assert search["run_id"] == call["run_id"] == "attempt"
    assert search["embedding_model"] == call["model_id"] == model
    assert search["embedding_provider"] == call["provider_id"] == "siliconflow"
    assert search["error_code"] == call["error_code"] == "provider.timeout"
    assert search["no_hit"] is None


def test_media_recorded_dimensions_bytes_ratio_and_expiry(facts: Facts) -> None:
    db, now, read = facts
    expiry = now + timedelta(hours=2)
    with get_session(db) as session:
        run = _run_record("media", "a", status="succeeded", now=now)
        session.add_all([run, _run_record("private-cross", "b", status="failed", now=now)])
        session.flush()
        record_media_derivative_job_metric(
            session=session,
            run=run,
            target_format="original",
            source_media_type="image",
            source_bytes=800,
            processing_started_at=now - timedelta(seconds=4),
            result=MediaDerivativeResult(
                output_bytes=b"private",
                width=320,
                height=180,
                source_width=640,
                source_height=360,
                filesize_bytes=200,
                checksum="private",
                mime_type="image/png",
                format="png",
                processing_warnings=["private"],
            ),
            artifact=MediaArtifact(artifact_id="private", expires_at=expiry),
            watermark_applied=True,
        )
        session.add(
            MediaDerivativeJobMetric(
                site_id="a",
                run_id="private-cross",
                status="failed",
                target_format="private",
                output_format="private",
                source_media_type="private",
                artifact_id="private",
            )
        )
        session.commit()
    invalid, row = read("media")
    assert all(
        invalid[k] is None
        for k in ("run_id", "target_format", "output_format", "source_media_type")
    )
    assert (row["source_media_type"], row["target_format"], row["output_format"]) == (
        "image",
        "original",
        "png",
    )
    assert (
        row["source_width"],
        row["source_height"],
        row["output_width"],
        row["output_height"],
    ) == (640, 360, 320, 180)
    assert (row["source_bytes"], row["output_bytes"], row["compression_ratio"]) == (800, 200, 0.75)
    assert (row["queue_wait_ms"], row["processing_duration_ms"], row["total_duration_ms"]) == (
        1000,
        4000,
        5000,
    )
    assert row["warnings_count"] == 1 and row["watermark_applied"] is True
    assert (
        row["artifact_expires_at"] == expiry.isoformat() and row["finished_at"] == now.isoformat()
    )
    assert not row.keys() & {"artifact_id", "account_id", "subscription_id", "processing_warnings"}
