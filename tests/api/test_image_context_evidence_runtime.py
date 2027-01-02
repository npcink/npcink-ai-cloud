from __future__ import annotations

import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from app.adapters.providers.base import (
    CatalogInstanceSeed,
    CatalogModelSeed,
    ProviderCatalogSnapshot,
    ProviderExecutionRequest,
    ProviderExecutionResult,
)
from app.api.main import create_app
from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import (
    CatalogModel,
    MediaArtifact,
    ProviderBudgetClaim,
    ProviderCallRecord,
    RunRecord,
    ServiceSetting,
    SiteKnowledgeDocument,
    UsageMeterEvent,
)
from app.core.services import CloudServices
from app.domain.catalog.pricing import TEXT_PRICE_CNY
from app.domain.catalog.service import CatalogService
from app.domain.media_artifacts.input_loading import VISION_IMAGE_MAX_BYTES
from app.domain.media_artifacts.store import LocalVolumeArtifactStore
from app.domain.runtime.service import RuntimeService
from tests.conftest import (
    TEST_ADMIN_SESSION_SECRET,
    TEST_INTERNAL_AUTH_TOKEN,
    TEST_PORTAL_JWT_SECRET,
    build_auth_headers,
    merge_json_headers,
    seed_provider_model_allowlist,
    seed_site_auth,
    seed_verified_capability_evidence_for_catalog,
)

SOURCE_ARTIFACT_ID = "art_0123456789abcdef0123456789abcdef"


def _sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'image-context-evidence.sqlite3'}"


class FakeVisionProvider:
    provider_id = "fakevision"
    display_name = "Fake Vision"
    adapter_type = "openai"
    allow_sample_execution = True
    _http_enabled = False

    def __init__(self, *, invalid_response: bool = False, attachment_id: str = "101") -> None:
        self.invalid_response = invalid_response
        self.attachment_id = attachment_id
        self.requests: list[ProviderExecutionRequest] = []

    def fetch_catalog(self) -> ProviderCatalogSnapshot:
        return ProviderCatalogSnapshot(
            provider_id=self.provider_id,
            display_name=self.display_name,
            adapter_type=self.adapter_type,
            models=[
                CatalogModelSeed(
                    model_id="fake-vision-model",
                    family="fake-vision",
                    feature="vision",
                    status="available",
                    price_input=0.1,
                    price_output=0.2,
                    instances=[
                        CatalogInstanceSeed(
                            instance_id="fakevision-global-default",
                            endpoint_variant="responses",
                            region="global",
                            capability_tags=["vision", "default", "quality"],
                            is_default=True,
                            weight=100,
                        )
                    ],
                )
            ],
        )

    def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
        self.requests.append(request)
        output_text = (
            "not json"
            if self.invalid_response
            else json.dumps(
                {
                    "contract_version": "image_context_evidence.v1",
                    "artifact_type": "image_context_evidence",
                    "items": [
                        {
                            "attachment_id": self.attachment_id,
                            "visual_summary": "A red notebook beside a coffee mug.",
                            "visible_text": ["NPCINK"],
                            "subject_tags": ["notebook", "coffee mug"],
                            "alt_text_basis": "red notebook and coffee mug on desk",
                            "caption_basis": "workspace detail with branded notebook",
                            "confidence": 0.82,
                            "uncertainty_flags": [],
                        }
                    ],
                    "direct_wordpress_write": False,
                    "requires_human_visual_check": True,
                }
            )
        )
        return ProviderExecutionResult(
            output={
                "output_text": output_text,
                "messages": [{"role": "assistant", "content": output_text}],
                "model_id": request.model_id,
            },
            latency_ms=33,
            tokens_in=123,
            tokens_out=45,
            cost=0.001,
        )


def _build_client(
    tmp_path: Path,
    *,
    provider: FakeVisionProvider | None = None,
) -> tuple[str, TestClient, FakeVisionProvider]:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    selected_provider = provider or FakeVisionProvider()
    providers = {selected_provider.provider_id: selected_provider}
    seed_provider_model_allowlist(
        database_url,
        provider_id=selected_provider.provider_id,
        kind="test_provider",
        model_ids=["fake-vision-model"],
        capability_ids=["text_generation", "vision"],
    )
    CatalogService(database_url, providers=providers).refresh_catalog()
    seed_verified_capability_evidence_for_catalog(database_url)
    seed_site_auth(
        database_url,
        site_id="site_alpha",
        scopes=["runtime:execute", "runtime:read"],
    )
    settings = _settings(tmp_path, database_url)
    client = TestClient(create_app(CloudServices(settings=settings, providers=providers)))
    return database_url, client, selected_provider


def _settings(tmp_path: Path, database_url: str) -> Settings:
    return Settings(
        _env_file=None,
        project_name="Npcink AI Cloud Image Context Evidence Test",
        environment="test",
        database_url=database_url,
        redis_url="redis://localhost:6379/0",
        internal_auth_token=TEST_INTERNAL_AUTH_TOKEN,
        admin_session_secret=TEST_ADMIN_SESSION_SECRET,
        portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
        artifact_store_root=str(tmp_path / "artifacts"),
    )


def _seed_image_artifact(
    tmp_path: Path,
    database_url: str,
    *,
    artifact_id: str = SOURCE_ARTIFACT_ID,
    site_id: str = "site_alpha",
    declared_byte_size: int | None = None,
) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (64, 48), color="red").save(output, format="PNG")
    content = output.getvalue()
    stored = LocalVolumeArtifactStore(tmp_path / "artifacts").put(
        io.BytesIO(content),
        max_bytes=VISION_IMAGE_MAX_BYTES,
    )
    with get_session(database_url) as session:
        session.add(
            MediaArtifact(
                artifact_id=artifact_id,
                run_id=f"run_upload_{artifact_id}",
                site_id=site_id,
                media_kind="image",
                operation="image.upload.v1",
                content_type="image/png",
                byte_size=declared_byte_size or stored.byte_size,
                storage_key=stored.storage_key,
                status="available",
                format="png",
                width=64,
                height=48,
                checksum=stored.checksum,
                expires_at=datetime.now(UTC) + timedelta(minutes=30),
            )
        )
        session.commit()
    return content


def _payload(input_overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    input_payload: dict[str, Any] = {
        "contract_version": "image_context_evidence_request.v1",
        "items": [
            {
                "attachment_id": "101",
                "source_url": "https://example.com/uploads/notebook.jpg",
                "thumbnail_url": "https://example.com/uploads/notebook-300x200.jpg",
                "title": "Notebook product shot",
                "filename": "notebook.jpg",
                "mime_type": "image/jpeg",
                "attachment_url": "https://example.com/uploads/notebook.jpg",
                "media_fingerprint": "sha256:notebook-fixture",
                "modified_gmt": "2026-08-27T00:00:00Z",
                "alt": "",
                "caption": "",
                "description": "",
                "existing_alt": "",
                "existing_caption": "",
            }
        ],
        "locale": "zh_CN",
    }
    input_payload.update(input_overrides or {})
    return {
        "ability_name": "npcink-cloud/image-context-evidence",
        "contract_version": "image_context_evidence_request.v1",
        "execution_pattern": "inline",
        "data_classification": "public_site_media_metadata",
        "storage_mode": "result_only",
        "timeout_seconds": 20,
        "retry_max": 0,
        "retention_ttl": 3600,
        "input": input_payload,
        "policy": {"allow_fallback": False},
    }


def _execute(
    client: TestClient,
    payload: dict[str, Any],
    *,
    idempotency_key: str = "image-context-evidence-idem",
    nonce: str | None = None,
) -> Any:
    body = json.dumps(payload).encode("utf-8")
    headers = merge_json_headers(
        build_auth_headers(
            "POST",
            "/v1/runtime/execute",
            site_id="site_alpha",
            key_id="key_default",
            idempotency_key=idempotency_key,
            nonce=nonce or f"nonce-{idempotency_key}",
            trace_id="imagecontextevidence0000000000",
            body=body,
        )
    )
    return client.post("/v1/runtime/execute", content=body, headers=headers)


@pytest.fixture
def background_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    # Scheduling is minute-granular. Admission and worker checks must use the
    # same instant, even if setup/execution crosses a minute or day boundary.
    frozen_now = datetime.now(UTC)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return frozen_now.astimezone(tz) if tz else frozen_now.replace(tzinfo=None)

    monkeypatch.setattr(f"{__name__}.datetime", FrozenDatetime)
    monkeypatch.setattr("app.domain.runtime.service.datetime", FrozenDatetime)
    monkeypatch.setattr("app.adapters.repositories.runtime_repository.datetime", FrozenDatetime)


def _clock_offset(minutes: int) -> str:
    value = datetime.now(UTC) + timedelta(minutes=minutes)
    return f"{value.hour:02d}:{value.minute:02d}"


def _set_media_recognition_policy(
    database_url: str,
    *,
    enabled: bool,
    window_start: str,
    window_end: str,
    daily_limit: int,
) -> None:
    with get_session(database_url) as session:
        session.merge(
            ServiceSetting(
                setting_id="media_recognition_policy",
                setting_kind="runtime",
                enabled=enabled,
                config_json={
                    "window_start": window_start,
                    "window_end": window_end,
                    "daily_limit": daily_limit,
                },
                secret_ciphertext_json={},
                status="ready" if enabled else "disabled",
                metadata_json={},
            )
        )
        session.merge(
            ServiceSetting(
                setting_id="platform_preferences",
                setting_kind="runtime",
                enabled=True,
                config_json={"timezone": "UTC"},
                secret_ciphertext_json={},
                status="ready",
                metadata_json={},
            )
        )
        session.commit()


def _seed_media_document(
    database_url: str,
    *,
    attachment_id: int,
    title: str = "Existing image",
) -> None:
    with get_session(database_url) as session:
        session.add(
            SiteKnowledgeDocument(
                site_id="site_alpha",
                post_id=attachment_id,
                source_type="media",
                source_id=attachment_id,
                parent_post_id=None,
                post_type="attachment",
                post_status="publish",
                title=title,
                url=f"https://example.com/uploads/{attachment_id}.jpg",
                modified_gmt="2026-08-27T00:00:00Z",
                content_hash=f"existing-{attachment_id}",
                last_sync_run_id="run-existing-media",
                metadata_json={},
                last_indexed_at=datetime.now(UTC),
            )
        )
        session.commit()


@pytest.mark.usefixtures("background_clock")
def test_background_media_capacity_blocks_provider_call_and_usage(tmp_path: Path) -> None:
    database_url, client, provider = _build_client(tmp_path)
    _seed_media_document(database_url, attachment_id=999)
    _set_media_recognition_policy(
        database_url,
        enabled=True,
        window_start=_clock_offset(-1),
        window_end=_clock_offset(1),
        daily_limit=100,
    )

    response = _execute(
        client,
        _payload({"dispatch_mode": "background_completion"}),
        idempotency_key="image-context-capacity-full",
    )
    assert response.status_code == 200, response.json()
    run_id = response.json()["data"]["run_id"]
    worker = RuntimeService(
        database_url,
        settings=_settings(tmp_path, database_url).model_copy(
            update={"site_knowledge_max_indexed_documents_per_site": 1}
        ),
        providers={provider.provider_id: provider},
    )

    assert worker.process_next_queued_run(timeout_seconds=0) == {
        "run_id": run_id,
        "status": "failed",
        "trace_id": "imagecontextevidence000000000000",
    }
    assert provider.requests == []
    with get_session(database_url) as session:
        run = session.get(RunRecord, run_id)
        assert run is not None
        assert run.error_code == "media_recognition.media_capacity_exhausted"
        assert (
            list(
                session.scalars(
                    select(ProviderCallRecord).where(ProviderCallRecord.run_id == run_id)
                )
            )
            == []
        )
        usage_events = list(
            session.scalars(select(UsageMeterEvent).where(UsageMeterEvent.run_id == run_id))
        )
        assert [event.meter_key for event in usage_events] == ["runs"]


@pytest.fixture
def media_vector_store(monkeypatch):
    events = []

    class Store:
        def upsert_chunks(self, *, site_id, chunks):
            assert site_id == "site_alpha" and chunks
            assert all(c["source_type"] == "media" and c["source_id"] == 101 for c in chunks)
            events.append("upsert")

    def connect(settings):
        assert settings.site_knowledge_vector_backend == "zilliz_cloud"
        events.append("connect")
        return Store()

    monkeypatch.setattr("app.domain.site_knowledge.service.build_vector_backend", connect)
    yield
    assert events == ["connect", "upsert"]


@pytest.mark.usefixtures("background_clock")
def test_background_media_requires_projection_before_vision(tmp_path: Path) -> None:
    url, client, provider = _build_client(tmp_path)
    _set_media_recognition_policy(
        url,
        enabled=True,
        window_start=_clock_offset(-1),
        window_end=_clock_offset(1),
        daily_limit=100,
    )
    response = _execute(
        client,
        _payload({"dispatch_mode": "background_completion"}),
        idempotency_key="no-media-store",
    )
    run_id = response.json()["data"]["run_id"]
    worker = RuntimeService(
        url,
        settings=_settings(tmp_path, url),
        providers={provider.provider_id: provider},
    )
    assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "failed"
    assert not provider.requests
    with get_session(url) as db:
        assert db.get(RunRecord, run_id).error_code in {
            "site_knowledge.zilliz_config_missing",
            "site_knowledge.zilliz_sdk_missing",
        }
        for model in (ProviderCallRecord, ProviderBudgetClaim):
            assert not db.scalar(select(model).where(model.run_id == run_id))
        assert not db.scalar(select(SiteKnowledgeDocument))
        assert list(
            db.scalars(select(UsageMeterEvent.meter_key).where(UsageMeterEvent.run_id == run_id))
        ) == ["runs"]


@pytest.mark.usefixtures("background_clock", "media_vector_store")
def test_background_media_capacity_allows_existing_image_refresh(tmp_path: Path) -> None:
    database_url, client, provider = _build_client(tmp_path)
    _seed_media_document(database_url, attachment_id=101)
    _set_media_recognition_policy(
        database_url,
        enabled=True,
        window_start=_clock_offset(-1),
        window_end=_clock_offset(1),
        daily_limit=100,
    )

    response = _execute(
        client,
        _payload({"dispatch_mode": "background_completion"}),
        idempotency_key="image-context-capacity-refresh",
    )
    run_id = response.json()["data"]["run_id"]
    worker = RuntimeService(
        database_url,
        settings=_settings(tmp_path, database_url).model_copy(
            update={"site_knowledge_max_indexed_documents_per_site": 1}
        ),
        providers={provider.provider_id: provider},
    )

    assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
    assert len(provider.requests) == 1
    with get_session(database_url) as session:
        assert (
            session.scalar(
                select(SiteKnowledgeDocument).where(
                    SiteKnowledgeDocument.site_id == "site_alpha",
                    SiteKnowledgeDocument.source_type == "media",
                    SiteKnowledgeDocument.source_id == 101,
                )
            ).last_sync_run_id
            == run_id
        )


@pytest.mark.usefixtures("background_clock", "media_vector_store")
def test_background_media_capacity_filters_batch_before_provider(tmp_path: Path) -> None:
    database_url, client, provider = _build_client(tmp_path)
    _seed_media_document(database_url, attachment_id=999)
    _set_media_recognition_policy(
        database_url,
        enabled=True,
        window_start=_clock_offset(-1),
        window_end=_clock_offset(1),
        daily_limit=100,
    )
    second_item = {
        **_payload()["input"]["items"][0],
        "attachment_id": "102",
        "source_url": "https://example.com/uploads/second.jpg",
        "thumbnail_url": "https://example.com/uploads/second-300x200.jpg",
        "attachment_url": "https://example.com/uploads/second.jpg",
        "media_fingerprint": "sha256:second-fixture",
    }
    response = _execute(
        client,
        _payload(
            {
                "dispatch_mode": "background_completion",
                "items": [*_payload()["input"]["items"], second_item],
            }
        ),
        idempotency_key="image-context-capacity-partial-batch",
    )
    assert response.status_code == 200, response.json()
    worker = RuntimeService(
        database_url,
        settings=_settings(tmp_path, database_url).model_copy(
            update={"site_knowledge_max_indexed_documents_per_site": 2}
        ),
        providers={provider.provider_id: provider},
    )

    assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
    prompt = str(provider.requests[0].input_payload["input"][0]["content"])
    assert "attachment_id=101" in prompt
    assert "attachment_id=102" not in prompt


def test_image_context_evidence_runtime_calls_vision_provider(tmp_path: Path) -> None:
    database_url, client, provider = _build_client(tmp_path)

    response = _execute(client, _payload())

    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["status"] == "succeeded"
    assert data["profile_id"] == "cloud.vision-runtime"
    assert data["provider_id"] == "fakevision"
    assert data["model_id"] == "fake-vision-model"
    assert data["provider_call_count"] == 1
    assert data["execution_context"]["ability_family"] == "vision"
    assert data["execution_context"]["data_classification"] == "public_site_media_metadata"

    result = data["result"]
    assert result["contract_version"] == "image_context_evidence.v1"
    assert result["artifact_type"] == "image_context_evidence"
    assert result["write_posture"] == "suggestion_only"
    assert result["direct_wordpress_write"] is False
    assert result["requires_human_visual_check"] is True
    assert result["items"][0]["attachment_id"] == "101"
    assert result["items"][0]["source_url"] == "https://example.com/uploads/notebook.jpg"
    assert result["items"][0]["alt_text_basis"] == "red notebook and coffee mug on desk"
    assert result["items"][0]["confidence"] == 0.82

    assert len(provider.requests) == 1
    provider_input = provider.requests[0].input_payload
    assert {"messages", "max_tokens"}.isdisjoint(provider_input)
    assert "max_tokens" not in provider_input["params"]
    assert provider_input["params"]["max_output_tokens"] == 1400
    assert provider_input["input"][0]["content"][2] == {
        "type": "input_image",
        "image_url": "https://example.com/uploads/notebook.jpg",
    }
    assert provider.requests[0].execution_kind == "vision"

    with get_session(database_url) as session:
        run = session.get(RunRecord, data["run_id"])
        assert run is not None
        assert run.execution_kind == "image_context_evidence"
        assert run.input_json == {}
        assert run.policy_json["execution_contract"]["direct_wordpress_write"] is False
        provider_calls = list(
            session.scalars(
                select(ProviderCallRecord)
                .where(ProviderCallRecord.run_id == run.run_id)
                .order_by(ProviderCallRecord.id.asc())
            )
        )
        assert len(provider_calls) == 1
        assert provider_calls[0].provider_id == "fakevision"
        assert provider_calls[0].tokens_in == 123
        assert provider_calls[0].tokens_out == 45


def _mark_image_context_price(session) -> None:
    model = session.get_one(CatalogModel, "fake-vision-model")
    model.raw_json = {**(model.raw_json or {}), TEXT_PRICE_CNY: None}


@pytest.mark.usefixtures("background_clock")
@pytest.mark.parametrize("dispatch", ["inline", "background"])
def test_image_context_text_quote_rejects_new_admission_before_retention(
    tmp_path: Path,
    dispatch: str,
) -> None:
    url, client, provider = _build_client(tmp_path)
    _seed_image_artifact(tmp_path, url)
    if dispatch == "background":
        _set_media_recognition_policy(
            url,
            enabled=True,
            window_start=_clock_offset(-3),
            window_end=_clock_offset(3),
            daily_limit=100,
        )
    with get_session(url) as session:
        expires_at = session.get_one(MediaArtifact, SOURCE_ARTIFACT_ID).expires_at
        _mark_image_context_price(session)
        session.commit()
    payload = _payload(
        {
            "items": [
                {
                    "attachment_id": "101",
                    "source_artifact_id": SOURCE_ARTIFACT_ID,
                    "mime_type": "image/png",
                    "attachment_url": "https://example.com/notebook.png",
                    "media_fingerprint": "fixture",
                }
            ]
        }
    )
    payload["data_classification"] = "internal"
    if dispatch == "background":
        payload["input"]["dispatch_mode"] = "background_completion"
    response = _execute(client, payload)
    assert response.status_code == 200, response.json()
    if dispatch == "inline":
        assert response.json()["data"]["status"] == "succeeded"
        assert len(provider.requests) == 1
    else:
        assert response.json()["data"]["status"] == "queued"
        assert not provider.requests
    with get_session(url) as session:
        artifact = session.get_one(MediaArtifact, SOURCE_ARTIFACT_ID)
        if dispatch == "inline":
            assert artifact.expires_at == expires_at
        else:
            assert artifact.expires_at > expires_at
        assert list(session.scalars(select(RunRecord)))


def test_image_context_keeps_original_replay_and_route_fingerprint(tmp_path: Path) -> None:
    url, client, provider = _build_client(tmp_path)
    payload = _payload()
    initial = _execute(client, payload)
    assert initial.status_code == 200 and initial.json()["data"]["status"] == "succeeded"
    original = initial.json()["data"]
    with get_session(url) as session:
        run = session.get_one(RunRecord, original["run_id"])
        fingerprint, policy = run.request_fingerprint, run.policy_json
    replay = _execute(client, payload, nonce="original-replay")
    assert replay.status_code == 200, replay.json()
    replayed = replay.json()["data"]
    assert replayed["run_id"] == original["run_id"] and replayed["idempotent_replay"]
    assert replayed["result"] == original["result"]
    with get_session(url) as session:
        _mark_image_context_price(session)
        session.commit()
    replay_after_text_quote_change = _execute(client, payload, nonce="quote-marker-conflict")
    assert replay_after_text_quote_change.status_code == 200
    assert replay_after_text_quote_change.json()["data"]["idempotent_replay"]
    assert len(provider.requests) == 1
    with get_session(url) as session:
        run = session.get_one(RunRecord, original["run_id"])
        assert (run.request_fingerprint, run.policy_json) == (fingerprint, policy)
        assert len(list(session.scalars(select(ProviderCallRecord)))) == 1


@pytest.mark.usefixtures("background_clock")
@pytest.mark.parametrize(
    "snapshot", ["marked", "dropped-candidate", "damaged-container", "missing"]
)
def test_image_context_worker_refuses_native_quote_before_dispatch(
    tmp_path: Path,
    snapshot: str,
) -> None:
    url, client, provider = _build_client(tmp_path)
    _set_media_recognition_policy(
        url,
        enabled=True,
        window_start=_clock_offset(-3),
        window_end=_clock_offset(3),
        daily_limit=100,
    )
    queued = _execute(client, _payload({"dispatch_mode": "background_completion"}))
    assert queued.status_code == 200 and queued.json()["data"]["status"] == "queued"
    run_id = queued.json()["data"]["run_id"]
    with get_session(url) as session:
        run = session.get_one(RunRecord, run_id)
        policy = dict(run.policy_json)
        candidate = {**policy["routing_candidates"][0], TEXT_PRICE_CNY: None}
        if snapshot == "missing":
            policy.pop("routing_candidates")
            _mark_image_context_price(session)
        elif snapshot == "damaged-container":
            policy["routing_candidates"] = candidate
        else:
            if snapshot == "dropped-candidate":
                candidate.pop("provider_id")
            policy["routing_candidates"] = [candidate]
        run.policy_json = policy
        session.commit()
    worker = RuntimeService(
        url, settings=_settings(tmp_path, url), providers={provider.provider_id: provider}
    )
    processed = worker.process_next_queued_run(timeout_seconds=0)
    assert processed and processed["status"] == "failed"
    assert worker.process_next_queued_run(timeout_seconds=0) is None
    assert not provider.requests
    with get_session(url) as session:
        assert session.get_one(RunRecord, run_id).error_code
        assert not list(session.scalars(select(ProviderCallRecord)))
        assert not list(session.scalars(select(ProviderBudgetClaim)))
        assert not list(
            session.scalars(
                select(UsageMeterEvent).where(
                    UsageMeterEvent.meter_key.in_(("cost", "cost_cny")),
                )
            )
        )


@pytest.mark.parametrize("disabled_flag", ["allow_sample_execution", "_http_enabled"])
def test_image_context_evidence_blocks_external_dispatch_without_native_cny(
    tmp_path: Path,
    disabled_flag: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = FakeVisionProvider()
    monkeypatch.delattr(FakeVisionProvider, disabled_flag)
    database_url, client, provider = _build_client(tmp_path, provider=provider)
    response = _execute(
        client,
        _payload(),
        idempotency_key="image-context-evidence-budget-blocked",
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "error"
    assert payload["data"]["status"] == "failed"
    assert payload["data"]["error_code"] == "provider.budget_configuration_missing"
    assert provider.requests == []
    with get_session(database_url) as session:
        run = session.get(RunRecord, payload["data"]["run_id"])
        assert run is not None
        assert (
            list(
                session.scalars(
                    select(ProviderCallRecord).where(ProviderCallRecord.run_id == run.run_id)
                )
            )
            == []
        )
        assert (
            list(
                session.scalars(
                    select(ProviderBudgetClaim).where(ProviderBudgetClaim.run_id == run.run_id)
                )
            )
            == []
        )


def test_image_context_evidence_local_adapter_needs_no_claim(tmp_path: Path) -> None:
    provider = FakeVisionProvider()
    database_url, client, provider = _build_client(tmp_path, provider=provider)
    response = _execute(client, _payload(), idempotency_key="image-context-evidence-local")
    assert response.status_code == 200, response.json()
    assert response.json()["data"]["status"] == "succeeded"
    assert len(provider.requests) == 1
    with get_session(database_url) as session:
        assert not list(session.scalars(select(ProviderBudgetClaim)))


def test_background_media_recognition_requires_enabled_policy(tmp_path: Path) -> None:
    database_url, client, provider = _build_client(tmp_path)

    response = _execute(
        client,
        _payload({"dispatch_mode": "background_completion"}),
        idempotency_key="image-context-background-disabled",
    )

    assert response.status_code == 409, response.json()
    assert response.json()["error_code"] == "media_recognition.background_disabled"
    assert provider.requests == []
    with get_session(database_url) as session:
        assert (
            session.scalar(
                select(RunRecord).where(
                    RunRecord.idempotency_key == "image-context-background-disabled"
                )
            )
            is None
        )


@pytest.mark.usefixtures("background_clock", "media_vector_store")
def test_background_media_recognition_enforces_window_model_and_daily_item_limit(
    tmp_path: Path,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    window_start = _clock_offset(-1)
    window_end = _clock_offset(1)
    _set_media_recognition_policy(
        database_url,
        enabled=True,
        window_start=window_start,
        window_end=window_end,
        daily_limit=1,
    )

    first = _execute(
        client,
        _payload({"dispatch_mode": "background_completion"}),
        idempotency_key="image-context-background-first",
    )
    assert first.status_code == 200, first.json()
    first_data = first.json()["data"]
    assert first_data["status"] == "queued"
    assert first_data["model_id"] == "fake-vision-model"
    assert first_data["provider_call_count"] == 0
    assert provider.requests == []

    worker = RuntimeService(
        database_url,
        settings=_settings(tmp_path, database_url),
        providers={provider.provider_id: provider},
    )
    processed = worker.process_next_queued_run(timeout_seconds=0)
    assert processed == {
        "run_id": first_data["run_id"],
        "status": "succeeded",
        "trace_id": "imagecontextevidence000000000000",
    }
    assert len(provider.requests) == 1

    with get_session(database_url) as session:
        completed_run = session.get(RunRecord, first_data["run_id"])
        assert completed_run is not None
        assert completed_run.execution_input_ciphertext is None
        assert completed_run.result_json["progress"]["status"] == "completed"
        assert completed_run.result_json["progress"]["processed_items"] == 1
        assert completed_run.result_json["site_knowledge_projection"]["status"] == ("completed")
        media_document = session.scalar(
            select(SiteKnowledgeDocument).where(
                SiteKnowledgeDocument.site_id == "site_alpha",
                SiteKnowledgeDocument.source_type == "media",
                SiteKnowledgeDocument.source_id == 101,
            )
        )
        assert media_document is not None
        assert media_document.url == "https://example.com/uploads/notebook.jpg"
        assert media_document.metadata_json["media_fingerprint"] == ("sha256:notebook-fixture")

    second = _execute(
        client,
        _payload({"dispatch_mode": "background_completion"}),
        idempotency_key="image-context-background-second",
    )
    assert second.status_code == 200, second.json()
    second_data = second.json()["data"]
    assert second_data["status"] == "queued"
    assert second_data["provider_call_count"] == 0

    interactive = _execute(
        client,
        _payload(),
        idempotency_key="image-context-interactive-after-background-limit",
    )
    assert interactive.status_code == 200, interactive.json()
    assert len(provider.requests) == 2

    with get_session(database_url) as session:
        background_run = session.scalar(
            select(RunRecord).where(RunRecord.idempotency_key == "image-context-background-first")
        )
        deferred_run = session.scalar(
            select(RunRecord).where(RunRecord.idempotency_key == "image-context-background-second")
        )
    assert background_run is not None
    recognition_policy = background_run.policy_json["media_recognition_policy"]
    assert recognition_policy["dispatch_mode"] == "background_completion"
    assert recognition_policy["model_id"] == "fake-vision-model"
    assert recognition_policy["model_source_profile_id"] == "cloud.vision-runtime"
    assert recognition_policy["timezone"] == "UTC"
    assert recognition_policy["window_start"] == window_start
    assert recognition_policy["window_end"] == window_end
    assert recognition_policy["daily_limit"] == 1
    assert recognition_policy["item_count"] == 1
    assert deferred_run is not None
    assert deferred_run.status == "queued"
    assert deferred_run.worker_eligible_at is not None
    assert worker.run_projector.normalize_timestamp(deferred_run.worker_eligible_at) > datetime.now(
        UTC
    )
    assert deferred_run.execution_input_ciphertext
    assert worker.process_next_queued_run(timeout_seconds=0) is None


@pytest.mark.usefixtures("background_clock")
def test_background_media_recognition_queues_outside_window(tmp_path: Path) -> None:
    database_url, client, provider = _build_client(tmp_path)
    _set_media_recognition_policy(
        database_url,
        enabled=True,
        window_start=_clock_offset(2),
        window_end=_clock_offset(3),
        daily_limit=100,
    )

    response = _execute(
        client,
        _payload({"dispatch_mode": "background_completion"}),
        idempotency_key="image-context-background-outside-window",
    )

    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["status"] == "queued"
    assert data["task_backend"]["polling_interval_sec"] == 10
    assert data["provider_call_count"] == 0
    assert provider.requests == []
    with get_session(database_url) as session:
        run = session.get(RunRecord, data["run_id"])
        assert run is not None
        assert run.worker_eligible_at is not None
        assert RuntimeService(
            database_url,
            settings=_settings(tmp_path, database_url),
            providers={provider.provider_id: provider},
        ).run_projector.normalize_timestamp(run.worker_eligible_at) > datetime.now(UTC)
        assert run.execution_input_ciphertext
    worker = RuntimeService(
        database_url,
        settings=_settings(tmp_path, database_url),
        providers={provider.provider_id: provider},
    )
    assert worker.process_next_queued_run(timeout_seconds=0) is None


def test_image_context_evidence_rejects_unknown_dispatch_mode(tmp_path: Path) -> None:
    _, client, provider = _build_client(tmp_path)

    response = _execute(
        client,
        _payload({"dispatch_mode": "price_prediction"}),
        idempotency_key="image-context-invalid-dispatch-mode",
    )

    assert response.status_code == 400, response.json()
    assert response.json()["error_code"] == "image_context_evidence.dispatch_mode_invalid"
    assert provider.requests == []


def test_image_context_evidence_accepts_same_site_artifact_without_persisting_bytes(
    tmp_path: Path,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    content = _seed_image_artifact(tmp_path, database_url)
    payload = _payload(
        {
            "items": [
                {
                    "attachment_id": "101",
                    "source_artifact_id": SOURCE_ARTIFACT_ID,
                    "title": "Local notebook",
                    "filename": "notebook.png",
                    "mime_type": "image/png",
                    "existing_alt": "",
                    "existing_caption": "",
                }
            ]
        }
    )
    payload["data_classification"] = "internal"

    response = _execute(
        client,
        payload,
        idempotency_key="image-context-evidence-artifact",
    )

    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["status"] == "succeeded"
    assert data["execution_context"]["data_classification"] == "internal"
    provider_input = provider.requests[0].input_payload
    assert {"messages", "max_tokens"}.isdisjoint(provider_input)
    assert "max_tokens" not in provider_input["params"]
    assert provider_input["params"]["max_output_tokens"] == 1400
    assert json.dumps(provider_input).count("data:image/") == 1
    provider_image = provider_input["input"][0]["content"][2]
    assert provider_image["type"] == "input_image"
    assert provider_image["image_url"].startswith("data:image/png;base64,")

    with get_session(database_url) as session:
        run = session.get(RunRecord, data["run_id"])
        assert run is not None
        assert run.input_json == {}
        serialized_result = json.dumps(run.result_json)
        assert SOURCE_ARTIFACT_ID not in serialized_result
        assert content.hex() not in serialized_result


def test_image_context_evidence_rejects_cross_site_artifact_before_run_creation(
    tmp_path: Path,
) -> None:
    database_url, client, _ = _build_client(tmp_path)
    _seed_image_artifact(tmp_path, database_url, site_id="site_beta")
    payload = _payload(
        {
            "items": [
                {
                    "attachment_id": "101",
                    "source_artifact_id": SOURCE_ARTIFACT_ID,
                }
            ]
        }
    )
    payload["data_classification"] = "internal"

    response = _execute(
        client,
        payload,
        idempotency_key="image-context-evidence-cross-site-artifact",
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == "image_context_evidence.source_artifact_unavailable"
    with get_session(database_url) as session:
        statement = select(RunRecord).where(
            RunRecord.idempotency_key == "image-context-evidence-cross-site-artifact"
        )
        assert session.scalar(statement) is None


def test_image_context_evidence_rejects_conflicting_artifact_and_url_sources(
    tmp_path: Path,
) -> None:
    _, client, _ = _build_client(tmp_path)
    payload = _payload(
        {
            "items": [
                {
                    "attachment_id": "101",
                    "source_artifact_id": SOURCE_ARTIFACT_ID,
                    "source_url": "https://images.example.com/local.png",
                }
            ]
        }
    )

    response = _execute(
        client,
        payload,
        idempotency_key="image-context-evidence-source-conflict",
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == "image_context_evidence.image_source_conflict"


def test_image_context_evidence_counts_repeated_artifacts_toward_aggregate_limit(
    tmp_path: Path,
) -> None:
    database_url, client, _ = _build_client(tmp_path)
    _seed_image_artifact(
        tmp_path,
        database_url,
        declared_byte_size=4 * 1024 * 1024,
    )
    payload = _payload(
        {
            "items": [
                {
                    "attachment_id": str(attachment_id),
                    "source_artifact_id": SOURCE_ARTIFACT_ID,
                }
                for attachment_id in range(101, 108)
            ]
        }
    )

    response = _execute(
        client,
        payload,
        idempotency_key="image-context-evidence-artifact-aggregate-limit",
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == "image_context_evidence.source_artifacts_too_large"
    with get_session(database_url) as session:
        statement = select(RunRecord).where(
            RunRecord.idempotency_key == "image-context-evidence-artifact-aggregate-limit"
        )
        assert session.scalar(statement) is None


def test_image_context_evidence_rejects_wordpress_write_fields(tmp_path: Path) -> None:
    _, client, _ = _build_client(tmp_path)

    response = _execute(
        client,
        _payload({"wordpress_write_policy": {"update_attachment_metadata": True}}),
        idempotency_key="image-context-evidence-forbidden-write",
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == "image_context_evidence.write_or_secret_field_forbidden"


def test_image_context_evidence_fails_on_unstructured_provider_response(
    tmp_path: Path,
) -> None:
    _, client, _ = _build_client(tmp_path, provider=FakeVisionProvider(invalid_response=True))

    response = _execute(
        client,
        _payload(),
        idempotency_key="image-context-evidence-invalid-provider",
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "error"
    assert payload["data"]["status"] == "failed"
    assert payload["data"]["error_code"] == "image_context_evidence.invalid_provider_response"
