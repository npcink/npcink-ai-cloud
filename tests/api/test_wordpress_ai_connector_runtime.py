from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from typing import Any

import httpx
import pytest
from anyio import to_thread
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import event, func, select
from sqlalchemy.pool import QueuePool

from app.adapters.providers.base import (
    CatalogInstanceSeed,
    CatalogModelSeed,
    ProviderCatalogSnapshot,
    ProviderExecutionError,
    ProviderExecutionRequest,
    ProviderExecutionResult,
    ProviderMediaCandidate,
)
from app.adapters.providers.compatibility import NormalizedProviderUsage
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.api.main import create_app
from app.core.config import Settings
from app.core.db import get_engine, get_session, init_schema
from app.core.models import (
    CatalogCapabilityEvidence,
    CatalogInstance,
    CatalogModel,
    HealthSnapshot,
    MediaArtifact,
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderCallRecord,
    ProviderConnection,
    RoutingBinding,
    RoutingProfile,
    RunRecord,
    ServiceAuditEvent,
    ServiceSetting,
    Site,
    UsageMeterEvent,
)
from app.core.services import CloudServices
from app.domain.catalog.service import CatalogService
from app.domain.health.scoring import NO_RECENT_PROVIDER_CALLS_REASON
from app.domain.hosted_model_defaults import VISION_RUNTIME_PROFILE_ID
from app.domain.image_generation.provider_fetch import ProviderFetchedImage, _validate_provider_url
from app.domain.media_artifacts.input_loading import VISION_IMAGE_MAX_BYTES
from app.domain.media_artifacts.store import LocalVolumeArtifactStore
from app.domain.model_capabilities.probes import (
    CapabilityProbeResult,
    image_generation_probe_fingerprint,
    vision_probe_fingerprint,
)
from app.domain.routing.errors import RoutingNoCandidatesError
from app.domain.routing.service import RoutingService
from app.domain.runtime import availability
from app.domain.runtime.service import RuntimeService
from app.domain.site_knowledge.repository import SiteKnowledgeRepository
from app.domain.site_knowledge.service import SiteKnowledgeService
from app.domain.wordpress_ai_connector.contracts import (
    WP_AI_CONNECTOR_MAX_SOURCE_TEXT_CHARS,
    WordPressOperationContractViolation,
    validate_wordpress_operation_contract,
)
from app.domain.wordpress_ai_connector.routing_profiles import (
    TEXT_MODEL_PROFILE_IDS,
    TEXT_MODEL_SOURCE_PROFILE_ID,
    TEXT_RUNTIME_PROFILE_ID,
    WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID,
    WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID,
)
from app.domain.wordpress_ai_connector.runtime import WordPressOperationRuntime
from tests.conftest import (
    TEST_ADMIN_SESSION_SECRET,
    TEST_KEY_ID,
    TEST_PORTAL_JWT_SECRET,
    TEST_SECRET,
    bind_fixture_provider_route,
    build_auth_headers,
    build_internal_headers,
    merge_json_headers,
    seed_site_auth,
    seed_text_pricing,
    seed_verified_text_model_evidence,
)
from tests.knowledge_fixtures import article_change, seed_historical

CONNECTOR_SITE_URL = "https://alpha.example.test"
CONNECTOR_VERSION = "1.0.0-test"
WP_TEXT_FIXTURE_INSTANCES = (
    "openai-wp-ai-connector-test",
    "zz-openai-wp-ai-connector-fallback-test",
)
ALT_TEXT_SOURCE_ARTIFACT_ID = "art_0123456789abcdef0123456789abcdef"
ALT_TEXT_PROVIDER_ECHO_MARKER = "c2Vuc2l0aXZlLXByb3ZpZGVyLWVjaG8="


LONG_REWRITE_SOURCE_TEXT = (
    "<block-content>"
    + ("原始选中文本需要通过托管运行时完整改写并返回本地审阅。" * 80)
    + " long rewrite output"
    + "</block-content>"
)
LONG_REWRITE_OUTPUT_TEXT = "改写后的长选区保持完整、清晰且继续由 WordPress 本地审阅。" * 80


def _generated_png_bytes(*, width: int = 64, height: int = 48) -> bytes:
    image = Image.new("RGB", (width, height), color="blue")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _seed_alt_text_artifact(
    tmp_path: Path,
    database_url: str,
    *,
    artifact_id: str = ALT_TEXT_SOURCE_ARTIFACT_ID,
    site_id: str = "site_alpha",
    **overrides: Any,
) -> None:
    store = LocalVolumeArtifactStore(tmp_path / "artifacts")
    stored = store.put(
        io.BytesIO(_generated_png_bytes()),
        max_bytes=VISION_IMAGE_MAX_BYTES,
    )
    values: dict[str, Any] = {
        "artifact_id": artifact_id,
        "run_id": f"run_upload_{artifact_id}",
        "site_id": site_id,
        "media_kind": "image",
        "operation": "image.upload.v1",
        "content_type": "image/png",
        "byte_size": stored.byte_size,
        "storage_key": stored.storage_key,
        "status": "available",
        "format": "png",
        "width": 64,
        "height": 48,
        "checksum": stored.checksum,
        "expires_at": datetime.now(UTC) + timedelta(minutes=30),
    }
    values.update(overrides)
    with get_session(database_url) as session:
        session.add(MediaArtifact(**values))
        session.commit()


def test_only_short_text_ranks_shared_models_and_consumers_keep_their_budgets() -> None:
    specs = WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID
    assert specs[TEXT_MODEL_SOURCE_PROFILE_ID].ordered_tiers == ()
    for profile_id, timeout, retries in (
        (TEXT_MODEL_SOURCE_PROFILE_ID, 45_000, 1),
        (TEXT_RUNTIME_PROFILE_ID, 45_000, 1),
        (VISION_RUNTIME_PROFILE_ID, 60_000, 0),
    ):
        spec = specs[profile_id]
        assert not spec.ordered_tiers
        assert (spec.timeout_ms, spec.max_retries) == (timeout, retries)
    assert specs[VISION_RUNTIME_PROFILE_ID].execution_kind == "vision"
    assert specs[VISION_RUNTIME_PROFILE_ID].tasks == ("alt_text_suggest",)


class WordPressAIConnectorTextProvider:
    allow_sample_execution = True
    _http_enabled = False
    provider_id = "openai"
    display_name = "WordPress AI Connector Text Provider"
    provider_connection_id = "openai"
    model_namespace_prefix = ""
    adapter_type = "openai"

    def __init__(self) -> None:
        self.requests: list[ProviderExecutionRequest] = []

    def fetch_catalog(self) -> ProviderCatalogSnapshot:
        return ProviderCatalogSnapshot(
            provider_id=self.provider_id,
            display_name=self.display_name,
            adapter_type=self.adapter_type,
            models=[
                CatalogModelSeed(
                    model_id="gpt-wp-ai-connector-test",
                    family="gpt-test",
                    feature="text",
                    status="available",
                    context_window=128000,
                    price_input=0.0,
                    price_output=0.0,
                    raw_json={"surface": "wordpress_ai_connector_test"},
                    instances=[
                        CatalogInstanceSeed(
                            instance_id="openai-wp-ai-connector-test",
                            endpoint_variant="responses",
                            region="global",
                            capability_tags=["text", "balanced", "hosted-free"],
                            is_default=True,
                            weight=100,
                        )
                    ],
                ),
                CatalogModelSeed(
                    model_id="gpt-wp-ai-connector-fallback-test",
                    family="gpt-test",
                    feature="text",
                    status="available",
                    context_window=128000,
                    price_input=0.0,
                    price_output=0.0,
                    raw_json={"surface": "wordpress_ai_connector_fallback_test"},
                    instances=[
                        CatalogInstanceSeed(
                            instance_id="zz-openai-wp-ai-connector-fallback-test",
                            endpoint_variant="responses",
                            region="global",
                            capability_tags=["text", "balanced", "hosted-free"],
                            is_default=False,
                            weight=50,
                        )
                    ],
                ),
                CatalogModelSeed(
                    model_id="gpt-wp-ai-vision-test",
                    family="gpt-vision-test",
                    feature="vision",
                    status="available",
                    context_window=128000,
                    price_input=0.0,
                    price_output=0.0,
                    raw_json={"surface": "wordpress_ai_connector_vision_test"},
                    instances=[
                        CatalogInstanceSeed(
                            instance_id="openai-wp-ai-vision-test",
                            endpoint_variant="responses",
                            region="global",
                            capability_tags=["vision", "default", "quality"],
                            is_default=True,
                            weight=100,
                        )
                    ],
                ),
                CatalogModelSeed(
                    model_id="grok-imagine-wp-ai-test",
                    family="grok-imagine-test",
                    feature="image_generation",
                    status="available",
                    context_window=0,
                    price_input=0.0,
                    price_output=0.0,
                    raw_json={"surface": "wordpress_ai_connector_image_test"},
                    instances=[
                        CatalogInstanceSeed(
                            instance_id="openai-wp-ai-image-test",
                            endpoint_variant="image_generations",
                            region="global",
                            capability_tags=[
                                "image_generation",
                                "z-image",
                                "quality",
                                "default",
                            ],
                            is_default=True,
                            weight=100,
                        )
                    ],
                ),
            ],
        )

    def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
        self.requests.append(request)
        task = ""
        metadata = request.input_payload.get("metadata")
        if isinstance(metadata, dict):
            task = str(metadata.get("task") or "")
        source_text = str(request.input_payload.get("text") or "")
        output_text = "Npcink Cloud Addon: WordPress AI scene helper 说明：short title rationale"
        if task == "example_slug_list":
            output_text = (
                '{"slugs":["%e4%b8%ad%e6%96%87%e6%a0%87%e9%a2%98", "中文标题"]}'
                if "invalid slug" in source_text
                else '{"slugs":["thebiz-%e5%be%ae%e4%bf%a1-%e5%b0%8f%e7%a8%8b%e5%ba%8f", '
                '"中文标题", "wordpress-ai-cloud"]}'
                if "encoded slug" in source_text
                else '{"slugs":["wordpress-ai-cloud","cloud-provider"]}'
            )
        elif task == "editorial_notes":
            output_text = (
                '{"suggestions":[]}'
                if "empty editorial notes" in source_text
                else '{"suggestions":[{"review_type":"seo","text":"Clarify the '
                'primary topic.","priority":1}]}'
            )
        if request.profile_id == "vision.probe":
            return ProviderExecutionResult(
                output={"output_text": "circle" if request.run_id.endswith("_1") else "square"},
                latency_ms=1,
                tokens_in=1,
                tokens_out=1,
                cost=0,
            )
        if request.execution_kind == "vision":
            if "provider inline echo" in source_text:
                return ProviderExecutionResult(
                    output={
                        "output_text": ("data:image/png;base64," + ALT_TEXT_PROVIDER_ECHO_MARKER),
                        "model_id": request.model_id,
                        "messages": [
                            {
                                "role": "assistant",
                                "content": ALT_TEXT_PROVIDER_ECHO_MARKER,
                            }
                        ],
                        "usage": {"nested": {"private_echo": ALT_TEXT_PROVIDER_ECHO_MARKER}},
                    },
                    latency_ms=18,
                    tokens_in=42,
                    tokens_out=7,
                    cost=0.0,
                )
            if "provider nested echo" in source_text:
                return ProviderExecutionResult(
                    output={
                        "output_text": "Blue ceramic mug on a white table",
                        "model_id": "gpt-vision-test",
                        "messages": [
                            {
                                "role": "assistant",
                                "content": ALT_TEXT_PROVIDER_ECHO_MARKER,
                            }
                        ],
                        "output": {"raw_echo": ALT_TEXT_PROVIDER_ECHO_MARKER},
                        "usage": {"nested": {"private_echo": ALT_TEXT_PROVIDER_ECHO_MARKER}},
                    },
                    latency_ms=18,
                    tokens_in=42,
                    tokens_out=7,
                    cost=0.0,
                )
            return ProviderExecutionResult(
                output={
                    "output_text": "Blue ceramic mug on a white table",
                    "model_id": request.model_id,
                },
                latency_ms=18,
                tokens_in=42,
                tokens_out=7,
                cost=0.0,
            )
        if request.execution_kind == "image_generation":
            return ProviderExecutionResult(
                output={
                    "model_id": request.model_id,
                    "candidate_count": 1,
                    "usage": {},
                },
                media_candidates=(
                    ProviderMediaCandidate(
                        index=1,
                        content_bytes=_generated_png_bytes(),
                        source_url=None,
                        image_output_hosts=(),
                        claimed_mime_type="image/png",
                        revised_prompt="A clean WordPress editor workspace illustration.",
                        claimed_width=64,
                        claimed_height=48,
                    ),
                ),
                image_model_evidence="reported",
                latency_ms=25,
                tokens_in=14,
                tokens_out=0,
                cost=0.0,
            )
        response_format = request.input_payload.get("response_format")
        if (
            task == "text_generation"
            and isinstance(response_format, dict)
            and response_format.get("type") == "json_schema"
            and "title schema mismatch" not in source_text
        ):
            output_text = json.dumps({"title": output_text}, ensure_ascii=False)

        return ProviderExecutionResult(
            output={
                "output_text": output_text,
                "model_id": request.model_id,
                "usage": {
                    "completion_tokens_details": {
                        "reasoning_tokens": (
                            128
                            if task == "text_generation" and "cjk reasoning title" in source_text
                            else 42
                            if task == "text_generation" and "title fragment" in source_text
                            else 0
                        )
                    }
                },
            },
            latency_ms=12,
            tokens_in=24,
            tokens_out=8,
            cost=0.0,
            reported_usage=NormalizedProviderUsage(
                total_input_tokens=24,
                output_tokens=8,
                uncached_input_tokens=24,
                cache_read_tokens=0,
                cache_write_tokens=0,
            ),
        )


def _sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'wp-ai-connector.sqlite3'}"


def _build_client(
    tmp_path: Path,
    *,
    qualify_text: bool = True,
    database_url: str | None = None,
    price_text: bool = False,
) -> tuple[str, TestClient, WordPressAIConnectorTextProvider]:
    database_url = database_url or _sqlite_url(tmp_path)
    init_schema(database_url)
    seed_site_auth(
        database_url,
        site_id="site_alpha",
        scopes=["runtime:execute", "runtime:read", "runtime:resolve"],
    )
    provider = WordPressAIConnectorTextProvider()
    CatalogService(database_url, providers={"openai": provider}).refresh_catalog()
    with get_session(database_url) as session:
        site = session.get(Site, "site_alpha")
        assert site is not None
        site.site_url = CONNECTOR_SITE_URL
        session.add(
            ProviderConnection(
                connection_id="openai",
                provider_type="openai_compatible",
                display_name="OpenAI",
                enabled=True,
                base_url="https://api.openai.test/v1",
                config_json={
                    "provider_id": "openai",
                    "kind": "openai_compatible",
                    "capability_ids": [
                        "text_generation",
                        "vision",
                        "image_generation",
                    ],
                    "runtime_profile_ids": [
                        TEXT_MODEL_SOURCE_PROFILE_ID,
                        VISION_RUNTIME_PROFILE_ID,
                        WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID,
                    ],
                    "model_ids": [
                        "gpt-wp-ai-connector-test",
                        "gpt-wp-ai-connector-fallback-test",
                        "gpt-wp-ai-vision-test",
                        "grok-imagine-wp-ai-test",
                    ],
                },
                secret_ciphertext="configured-in-test",
                status="ready",
                source_role="execution_source",
                metadata_json={},
            )
        )
        session.commit()
        bind_fixture_provider_route(database_url, provider)
        session.add(
            CatalogCapabilityEvidence(
                instance_id="openai-wp-ai-vision-test",
                capability="vision",
                state="verified",
                route_fingerprint=vision_probe_fingerprint(
                    provider_connection_id=provider.connection_route.text_identity,
                    model_id="gpt-wp-ai-vision-test",
                    endpoint_variant="responses",
                ),
                source="test_probe",
                revision="test-2026-08-26",
                checked_at=datetime.now(UTC),
            )
        )
        session.add_all(
            [
                CatalogCapabilityEvidence(
                    instance_id="openai-wp-ai-image-test",
                    capability="image_generation",
                    state="verified",
                    route_fingerprint=image_generation_probe_fingerprint(
                        provider_connection_id=provider.connection_route.image_identity,
                        model_id="grok-imagine-wp-ai-test",
                        endpoint_variant="image_generations",
                    ),
                    source="test_probe",
                    revision="test-2026-08-26",
                    checked_at=datetime.now(UTC),
                ),
            ]
        )
        session.commit()
    if qualify_text:
        seed_verified_text_model_evidence(database_url)
        seed_verified_text_model_evidence(database_url, capability="vision")
        if price_text:
            with get_session(database_url) as session:
                seed_text_pricing(session, WP_TEXT_FIXTURE_INSTANCES)
                session.commit()
    settings = Settings(
        _env_file=None,
        project_name="Npcink AI Cloud WordPress AI Connector Test",
        environment="test",
        database_url=database_url,
        redis_url="redis://localhost:6379/0",
        artifact_store_root=str(tmp_path / "artifacts"),
        admin_session_secret=TEST_ADMIN_SESSION_SECRET,
        portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
    )
    client = TestClient(
        create_app(
            CloudServices(
                settings=settings,
                providers={"openai": provider},
            )
        )
    )
    return database_url, client, provider


def _payload(input_overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    operation_contract: dict[str, Any] = {
        "contract_version": "wordpress_operation.v1",
        "task": "text_generation",
        "request": {
            "source_text": (
                "<content>Npcink Cloud Addon provides reviewable WordPress AI "
                "suggestions through a hosted runtime.</content>"
            ),
        },
    }
    input_payload: dict[str, Any] = {
        "site_url": CONNECTOR_SITE_URL,
        "platform_kind": "wordpress",
        "connector_id": "npcink-cloud-addon",
        "connector_version": CONNECTOR_VERSION,
        "suggestion_only": True,
        "operation_contract": operation_contract,
    }
    overrides = dict(input_overrides or {})
    if "task" in overrides:
        operation_contract["task"] = overrides.pop("task")
    if "request" in overrides:
        operation_contract["request"] = overrides.pop("request")
    input_payload.update(overrides)
    return {
        "site_id": "site_alpha",
        "ability_name": "npcink-cloud/connector-runtime",
        "contract_version": "cloud_connector_runtime.v1",
        "channel": "editor",
        "execution_kind": "text",
        "execution_pattern": "inline",
        "storage_mode": "result_only",
        "data_classification": "public_site_content",
        "timeout_seconds": 60,
        "retry_max": 0,
        "retention_ttl": 86400,
        "input": input_payload,
        "policy": {"allow_fallback": False},
    }


def _price_image(
    url,
    client,
    *,
    price=0,
    instance_id="openai-wp-ai-image-test",
    budget=True,
    expected_status=200,
):
    with get_session(url) as session:
        if budget:
            session.add(
                ServiceSetting(
                    setting_id="provider_account_spend_budget",
                    setting_kind="runtime",
                    enabled=True,
                    status="ready",
                    config_json={"providers": {"openai": {"daily_cny": 1, "monthly_cny": 5}}},
                )
            )
            session.commit()
        instance = session.get_one(CatalogInstance, instance_id)
        model = session.get_one(CatalogModel, instance.model_id)
        payload = {
            "model_id": model.model_id,
            "instance_id": instance_id,
            "endpoint_variant": instance.endpoint_variant,
            "expected_model_revision": model.revision,
            "unit": "per_image_cny",
            "price_per_image": price,
            "expected_connection_updated_at": session.get_one(
                ProviderConnection, "openai"
            ).updated_at.isoformat(),
        }
    response = client.put(
        "/internal/admin/v1/provider-connections/openai/image-price",
        json=payload,
        headers=build_internal_headers(idempotency_key=f"price-{instance_id}-{price}"),
    )
    assert response.status_code == expected_status, response.text
    if expected_status == 409:
        assert response.json()["error_code"] == "catalog.image_price_route_unverified"


def _image_payload(input_overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    input_payload: dict[str, Any] = {
        "contract_version": "image_generation_request.v1",
        "source_surface": "wordpress_ai_connector",
        "connector_id": "npcink-cloud",
        "task": "image_generation",
        "prompt": "A clean media-library illustration of a WordPress editor workspace.",
        "n": 1,
        "aspect_ratio": "16:9",
        "resolution": "medium",
    }
    input_payload.update(input_overrides or {})
    return {
        "ability_name": "npcink-cloud/generate-image",
        "contract_version": "image_generation_request.v1",
        "channel": "wordpress_ai_connector",
        "execution_kind": "image_generation",
        "execution_pattern": "inline",
        "storage_mode": "result_only",
        "data_classification": "internal",
        "timeout_seconds": 90,
        "retry_max": 0,
        "retention_ttl": 86400,
        "input": input_payload,
        "policy": {"allow_fallback": False},
    }


def _alt_text_payload(input_overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    operation_contract: dict[str, Any] = {
        "contract_version": "wordpress_operation.v1",
        "task": "alt_text_suggest",
        "request": {
            "prompt": "Generate accessible alt text for this media item.",
            "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
            "filename": "blue-mug.jpg",
            "title": "Blue mug",
            "existing_alt": "",
            "existing_caption": "",
            "locale": "en_US",
        },
    }
    input_payload: dict[str, Any] = {
        "site_url": CONNECTOR_SITE_URL,
        "platform_kind": "wordpress",
        "connector_id": "npcink-cloud-addon",
        "connector_version": CONNECTOR_VERSION,
        "suggestion_only": True,
        "operation_contract": operation_contract,
    }
    overrides = dict(input_overrides or {})
    if "request" in overrides:
        operation_contract["request"] = overrides.pop("request")
    input_payload.update(overrides)
    return {
        "site_id": "site_alpha",
        "ability_name": "npcink-cloud/connector-runtime",
        "contract_version": "cloud_connector_runtime.v1",
        "channel": "editor",
        "execution_kind": "vision",
        "execution_pattern": "inline",
        "storage_mode": "result_only",
        "data_classification": "internal",
        "timeout_seconds": 60,
        "retry_max": 0,
        "retention_ttl": 86400,
        "input": input_payload,
        "policy": {"allow_fallback": False},
    }


def _execute(
    client: TestClient,
    payload: dict[str, Any],
    *,
    idempotency_key: str = "wp-ai-connector-idem",
    trace_id: str = "tracewpai000000000000000000000001",
) -> Any:
    body = json.dumps(payload).encode("utf-8")
    headers = merge_json_headers(
        build_auth_headers(
            "POST",
            "/v1/runtime/execute",
            body=body,
            site_id="site_alpha",
            key_id=TEST_KEY_ID,
            secret=TEST_SECRET,
            idempotency_key=idempotency_key,
            trace_id=trace_id,
        )
    )
    return client.post("/v1/runtime/execute", content=body, headers=headers)


def _resolve(
    client: TestClient,
    payload: dict[str, Any],
    *,
    idempotency_key: str,
) -> Any:
    body = json.dumps(payload).encode("utf-8")
    headers = merge_json_headers(
        build_auth_headers(
            "POST",
            "/v1/runtime/resolve",
            body=body,
            site_id="site_alpha",
            key_id=TEST_KEY_ID,
            secret=TEST_SECRET,
            idempotency_key=idempotency_key,
            trace_id="tracewpairesolve0000000000000001",
        )
    )
    return client.post("/v1/runtime/resolve", content=body, headers=headers)


@pytest.mark.parametrize("legacy", [None, "text.economy", "text.balanced", "text.quality"])
def test_connector_text_does_not_depend_on_legacy_tier_bindings(
    tmp_path: Path,
    legacy: str | None,
) -> None:
    database_url, client, provider = _build_client(tmp_path, price_text=True)
    with get_session(database_url) as session:
        for tier in ("text.economy", "text.balanced", "text.quality"):
            assert session.get(RoutingBinding, tier) is None
    payload = _payload()
    if legacy is not None:
        payload["profile_id"] = legacy
    response = _execute(client, payload)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["profile_id"] == TEXT_RUNTIME_PROFILE_ID
    assert len(provider.requests) == 1
    assert provider.requests[0].profile_id == TEXT_RUNTIME_PROFILE_ID


@pytest.mark.asyncio
async def test_inline_provider_wait_does_not_block_runtime_resolve(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url, client, provider = _build_client(tmp_path, price_text=True)
    pool = get_engine(database_url).pool
    assert isinstance(pool, QueuePool)
    execute = provider.execute
    provider_started = asyncio.Event()
    release_provider = Event()
    loop = asyncio.get_running_loop()

    def delayed_execute(request: ProviderExecutionRequest) -> ProviderExecutionResult:
        loop.call_soon_threadsafe(provider_started.set)
        assert release_provider.wait(5), "fake provider was not released"
        return execute(request)

    def headers_for(path: str, key: str) -> dict[str, str]:
        return merge_json_headers(
            build_auth_headers(
                "POST",
                path,
                body=body,
                site_id="site_alpha",
                idempotency_key=key,
                nonce=f"nonce-{key}",
            )
        )

    monkeypatch.setattr(provider, "execute", delayed_execute)
    # Saturate the shared pool deterministically without a load test or traffic burst.
    monkeypatch.setattr(to_thread.current_default_thread_limiter(), "total_tokens", 1)
    body = json.dumps(_payload()).encode("utf-8")
    execute_path, resolve_path = "/v1/runtime/execute", "/v1/runtime/resolve"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=client.app),
        base_url="http://testserver",
    ) as api:
        async with asyncio.TaskGroup() as group:
            pending = group.create_task(
                api.post(
                    execute_path,
                    content=body,
                    headers=headers_for(execute_path, "fake-execute"),
                )
            )
            try:
                await asyncio.wait_for(provider_started.wait(), timeout=2)
                assert pool.checkedout() == 0
                resolved = await asyncio.wait_for(
                    api.post(
                        resolve_path,
                        content=body,
                        headers=headers_for(resolve_path, "fake-resolve"),
                    ),
                    timeout=1,
                )
                assert resolved.status_code == 200, resolved.text
                assert not pending.done()
            finally:
                release_provider.set()
        assert pending.result().status_code == 200, pending.result().text
        assert pending.result().json()["data"]["status"] == "succeeded"


def _get_result(
    client: TestClient,
    run_id: str,
    *,
    site_id: str = "site_alpha",
    key_id: str = TEST_KEY_ID,
    secret: str = TEST_SECRET,
) -> Any:
    path = f"/v1/runs/{run_id}/result"
    headers = build_auth_headers(
        "GET",
        path,
        site_id=site_id,
        key_id=key_id,
        secret=secret,
        trace_id="tracewpairesult0000000000000001",
    )
    return client.get(path, headers=headers)


def test_wordpress_ai_connector_runtime_executes_standard_text(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url, client, provider = _build_client(tmp_path, price_text=True)

    def unexpected_vector_backend(_settings):
        pytest.fail("ordinary text generation must not construct the vector backend")

    monkeypatch.setattr(
        "app.domain.site_knowledge.service.build_vector_backend",
        unexpected_vector_backend,
    )
    response = _execute(client, _payload())

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "succeeded"
    result = data["result"]
    assert set(result) == {
        "contract_version",
        "site_id",
        "site_url",
        "platform_kind",
        "connector_id",
        "connector_version",
        "suggestion_only",
        "operation_contract",
        "output",
        "usage",
    }
    assert result["contract_version"] == "cloud_connector_result.v1"
    assert result["usage"] == {
        "tokens_in": 24,
        "tokens_out": 8,
        "total_tokens": 32,
    }
    # Envelope usage is provider-call evidence; raw output.usage (if present)
    # is not the Addon mapping source.
    assert result["usage"]["tokens_in"] == 24
    assert result["site_id"] == "site_alpha"
    assert result["site_url"] == CONNECTOR_SITE_URL
    assert result["platform_kind"] == "wordpress"
    assert result["connector_id"] == "npcink-cloud-addon"
    assert result["connector_version"] == CONNECTOR_VERSION
    assert result["suggestion_only"] is True
    assert result["operation_contract"] == {
        "contract_version": "wordpress_operation.v1",
        "task": "text_generation",
    }
    assert "request" not in result["operation_contract"]
    assert result["output"]["output_text"] == (
        "Npcink Cloud Addon: WordPress AI scene helper 说明：short title rationale"
    )
    assert data["execution_context"]["contract_version"] == "cloud_connector_runtime.v1"
    assert data["execution_context"]["ability_family"] == "text"
    assert data["execution_context"]["data_classification"] == "internal"
    assert provider.requests[0].ability_name == "npcink-cloud/connector-runtime"
    assert provider.requests[0].execution_kind == "text"
    assert provider.requests[0].profile_id == TEXT_RUNTIME_PROFILE_ID
    assert provider.requests[0].timeout_ms == 45000
    provider_input = provider.requests[0].input_payload
    assert "messages" not in provider_input
    assert "tools" not in provider_input
    assert provider_input["input"] == provider_input["text"]
    assert provider_input["text"] == (
        "<content>Npcink Cloud Addon provides reviewable WordPress AI suggestions "
        "through a hosted runtime.</content>"
    )
    assert provider_input["input"].count(provider_input["text"]) == 1
    assert provider_input["max_output_tokens"] == 512 and "max_tokens" not in provider_input
    assert provider_input["metadata"]["source_surface"] == "wordpress_ai_connector"
    assert provider_input["metadata"]["suggestion_only"] is True
    assert "site_url" not in provider_input
    assert "connector_id" not in provider_input
    assert "operation_contract" not in provider_input

    with get_session(database_url) as session:
        run = session.execute(select(RunRecord)).scalar_one()
        assert run.ability_name == "npcink-cloud/connector-runtime"
        assert run.channel == "editor"
        assert run.execution_kind == "text"
        assert run.profile_id == TEXT_RUNTIME_PROFILE_ID
        assert run.policy_json["managed_surface"] == "hosted_runtime_profiles"
        assert run.policy_json["platform_kind"] == "wordpress"
        assert run.policy_json["connector_id"] == "wordpress_ai_connector"
        assert run.policy_json["operation_contract_version"] == ("wordpress_operation.v1")
        assert run.policy_json["task_group"] == "text_runtime"
        assert run.policy_json["routing_intent"] == "content.text_runtime"
        assert run.policy_json["timeout_ms"] == 45000
        assert run.policy_json["execution_contract"]["contract_version"] == (
            "cloud_connector_runtime.v1"
        )
        assert run.policy_json["execution_contract"]["managed_surface"] == (
            "hosted_runtime_profiles"
        )
        assert run.policy_json["execution_contract"]["platform_kind"] == "wordpress"
        assert run.policy_json["execution_contract"]["connector_id"] == ("wordpress_ai_connector")
        assert run.policy_json["execution_contract"]["operation_contract_version"] == (
            "wordpress_operation.v1"
        )
        assert run.policy_json["execution_contract"]["task_group"] == "text_runtime"
        assert run.policy_json["execution_contract"]["routing_intent"] == "content.text_runtime"
        assert run.result_json == result


@pytest.mark.parametrize(
    ("request_payload", "expected_error"),
    [
        ({}, "wordpress_operation.source_text_required"),
        ({"source_text": ""}, "wordpress_operation.source_text_required"),
        ({"source_text": "   \n\t"}, "wordpress_operation.source_text_required"),
        ({"source_text": 42}, "wordpress_operation.source_text_required"),
        ({"source_text": "文" * 50001}, "wordpress_operation.source_text_too_large"),
        (
            {"source_text": "valid source", "prompt": "legacy prompt"},
            "wordpress_operation.text_fields_forbidden",
        ),
        (
            {"source_text": "valid source", "system_instruction": 42},
            "wordpress_operation.system_instruction_invalid",
        ),
        (
            {"source_text": "valid source", "system_instruction": "x" * 12001},
            "wordpress_operation.system_instruction_too_large",
        ),
    ],
)
def test_p2_text_source_contract_fails_closed_before_provider(
    tmp_path: Path,
    request_payload: dict[str, object],
    expected_error: str,
) -> None:
    _, client, provider = _build_client(tmp_path)
    payload = _payload({"request": dict(request_payload)})

    response = _execute(
        client,
        payload,
        idempotency_key=f"p2-source-contract-{expected_error}",
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == expected_error
    assert provider.requests == []


@pytest.mark.parametrize("source", ["文" * 4200, "文" * 50000, "<p>" + "文😀" * 24996 + "文</p>"])
def test_long_source_preserved_through_fake_provider(
    tmp_path: Path,
    source: str,
) -> None:
    # Includes markup and supplementary Unicode; no paid provider is used.
    assert len(source) in {4200, WP_AI_CONNECTOR_MAX_SOURCE_TEXT_CHARS}
    _, client, provider = _build_client(tmp_path, price_text=True)
    response = _execute(
        client,
        _payload(
            {
                "request": {
                    "source_text": source,
                    "system_instruction": "Keep the local instruction.",
                }
            }
        ),
        idempotency_key="long-source-standard-text",
    )
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "succeeded"
    assert len(provider.requests) == 1
    provider_input = provider.requests[0].input_payload
    assert provider_input["text"] == source
    assert provider_input["input"] == [
        {"role": "system", "content": "Keep the local instruction."},
        {"role": "user", "content": source},
    ]


def test_p2_text_task_allows_trimmed_empty_system_instruction(tmp_path: Path) -> None:
    _, client, provider = _build_client(tmp_path, price_text=True)
    payload = _payload(
        {
            "task": "text_generation",
            "request": {
                "source_text": "<content>Current article content.</content>",
                "system_instruction": "  \n\t ",
            },
        }
    )

    response = _execute(
        client,
        payload,
        idempotency_key="p2-empty-system-instruction",
    )

    assert response.status_code == 200
    assert provider.requests[0].input_payload["text"] == (
        "<content>Current article content.</content>"
    )
    assert "  \n\t " not in provider.requests[0].input_payload["input"]


def test_connector_runtime_uses_only_normalized_envelope_values(tmp_path: Path) -> None:
    database_url, client, provider = _build_client(tmp_path, price_text=True)
    payload = _payload(
        {
            "site_url": f"  {CONNECTOR_SITE_URL}  ",
            "connector_version": "  1.2.3-test  ",
            "task": "  text_generation  ",
            "object_ref": {
                "object_type": "  post  ",
                "object_id": "  42  ",
                "object_revision": "  7  ",
            },
        }
    )

    response = _execute(
        client,
        payload,
        idempotency_key="connector-normalized-envelope",
    )

    assert response.status_code == 200
    result = response.json()["data"]["result"]
    assert result["site_url"] == CONNECTOR_SITE_URL
    assert result["connector_version"] == "1.2.3-test"
    assert result["object_ref"] == {
        "object_type": "post",
        "object_id": "42",
        "object_revision": "7",
    }
    assert result["operation_contract"] == {
        "contract_version": "wordpress_operation.v1",
        "task": "text_generation",
    }
    assert provider.requests[0].profile_id == TEXT_RUNTIME_PROFILE_ID
    assert provider.requests[0].input_payload["metadata"]["task"] == "text_generation"
    assert "site_url" not in provider.requests[0].input_payload
    assert "connector_version" not in provider.requests[0].input_payload
    with get_session(database_url) as session:
        run = session.execute(select(RunRecord)).scalar_one()
        assert run.result_json == result


@pytest.mark.parametrize(
    ("case", "expected_error"),
    [
        ("unknown_outer", "connector_runtime.fields_forbidden"),
        ("old_outer_shape", "connector_runtime.fields_required"),
        ("connector_id", "connector_runtime.connector_id_invalid"),
        ("connector_version", "connector_runtime.string_field_invalid"),
        ("suggestion_only", "connector_runtime.suggestion_only_required"),
        ("platform_kind", "connector_runtime.platform_kind_invalid"),
        ("site_url", "connector_runtime.site_url_mismatch"),
        ("channel", "connector_runtime.channel_invalid"),
        ("envelope_version", "connector_runtime.contract_mismatch"),
        ("operation_fields", "wordpress_operation.fields_invalid"),
        ("operation_version", "wordpress_operation.contract_mismatch"),
        ("object_ref_fields", "connector_runtime.object_ref_fields_invalid"),
        ("object_ref_empty", "connector_runtime.string_field_invalid"),
    ],
)
def test_connector_runtime_contract_fails_closed(
    tmp_path: Path,
    case: str,
    expected_error: str,
) -> None:
    _, client, provider = _build_client(tmp_path)
    payload = _payload()
    input_payload = payload["input"]
    assert isinstance(input_payload, dict)
    operation_contract = input_payload["operation_contract"]
    assert isinstance(operation_contract, dict)

    if case == "unknown_outer":
        input_payload["unexpected"] = True
    elif case == "old_outer_shape":
        input_payload.pop("operation_contract")
        input_payload["task"] = "text_generation"
        input_payload["request"] = {"prompt": "Suggest a title."}
    elif case == "connector_id":
        input_payload["connector_id"] = "unknown-connector"
    elif case == "connector_version":
        input_payload["connector_version"] = ""
    elif case == "suggestion_only":
        input_payload["suggestion_only"] = False
    elif case == "platform_kind":
        input_payload["platform_kind"] = "typecho"
    elif case == "site_url":
        input_payload["site_url"] = "https://other.example.test"
    elif case == "channel":
        payload["channel"] = "api"
    elif case == "envelope_version":
        payload["contract_version"] = "cloud_connector_runtime.v2"
    elif case == "operation_fields":
        operation_contract["unknown"] = True
    elif case == "operation_version":
        operation_contract["contract_version"] = "wordpress_operation.v2"
    elif case == "object_ref_fields":
        input_payload["object_ref"] = {"object_type": "post", "object_id": "42"}
    elif case == "object_ref_empty":
        input_payload["object_ref"] = {
            "object_type": "post",
            "object_id": "",
            "object_revision": "7",
        }

    for operation in (_resolve, _execute):
        response = operation(client, payload, idempotency_key=f"connector-contract-{case}")
        assert response.status_code == 400
        assert response.json()["error_code"] == expected_error
    assert provider.requests == []


def test_connector_runtime_requires_and_binds_explicit_site_id(tmp_path: Path) -> None:
    _, client, provider = _build_client(tmp_path)
    missing_site_payload = _payload()
    missing_site_payload.pop("site_id")

    missing_response = _execute(
        client,
        missing_site_payload,
        idempotency_key="connector-site-missing",
    )

    assert missing_response.status_code == 422
    assert provider.requests == []

    mismatched_site_payload = _payload()
    mismatched_site_payload["site_id"] = "site_other"
    mismatch_response = _execute(
        client,
        mismatched_site_payload,
        idempotency_key="connector-site-mismatch",
    )

    assert mismatch_response.status_code == 400
    assert mismatch_response.json()["error_code"] == "auth.site_mismatch"
    assert provider.requests == []


@pytest.mark.parametrize("outer", [True, False])
def test_standard_text_rejects_search_policy_before_dispatch(tmp_path: Path, outer: bool) -> None:
    _, client, provider = _build_client(tmp_path, price_text=True)
    payload = _payload()
    target = payload["input"] if outer else payload["input"]["operation_contract"]["request"]
    target["search_policy"] = {"mode": "required"}
    response = _execute(client, payload)
    assert response.status_code == 400
    assert response.json()["error_code"] == (
        "connector_runtime.fields_forbidden"
        if outer
        else "wordpress_operation.text_fields_forbidden"
    )
    assert not provider.requests


@pytest.mark.parametrize("site_id", ["site_alpha", "site_other"])
def test_standard_text_uses_signed_runtime_and_fixed_profile(
    tmp_path: Path,
    site_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_search(*args: Any, **kwargs: Any) -> None:
        pytest.fail("Standard text must not plan a search during estimation or dispatch")

    monkeypatch.setattr(
        "app.domain.runtime.service.build_automatic_web_search_plan",
        unexpected_search,
    )
    database_url, client, provider = _build_client(tmp_path, price_text=True)
    payload = _payload(
        {
            "task": "text_generation",
            "request": {
                "source_text": "A WordPress-owned prompt with no mapped task.",
                "system_instruction": "Use the local instruction.",
                "max_tokens": 240,
                "temperature": 0.1,
            },
        }
    )
    response = _execute(
        client, {**payload, "site_id": site_id}, idempotency_key="standard-text-test"
    )
    if site_id != "site_alpha":
        assert response.json()["error_code"] == "auth.site_mismatch"
        assert not provider.requests
        return
    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["run_id"]
    assert data["profile_id"] == TEXT_RUNTIME_PROFILE_ID
    result = data["result"]
    assert result["operation_contract"]["task"] == "text_generation"
    assert result["suggestion_only"] is True
    assert result["output"]["output_text"].endswith("short title rationale")
    assert len(provider.requests) == 1
    sent = provider.requests[0].input_payload
    assert "messages" not in sent
    assert sent["input"] == [
        {"role": "system", "content": "Use the local instruction."},
        {"role": "user", "content": "A WordPress-owned prompt with no mapped task."},
    ]
    assert sent["max_output_tokens"] == 240 and "max_tokens" not in sent
    assert sent["temperature"] == 0.1
    assert result["usage"] == {"tokens_in": 24, "tokens_out": 8, "total_tokens": 32}
    path = "/v1/runs/by-idempotency/standard-text-test"
    receipt = client.get(
        path,
        headers=build_auth_headers(
            "GET",
            path,
            site_id="site_alpha",
            key_id=TEST_KEY_ID,
            secret=TEST_SECRET,
            trace_id="tracewpaiidempotency00000000001",
        ),
    )
    assert receipt.status_code == 200, receipt.json()
    assert receipt.json()["data"]["run_id"] == data["run_id"]
    assert receipt.json()["data"]["idempotency_key"] == "standard-text-test"
    retained = _get_result(client, data["run_id"])
    assert retained.status_code == 200, retained.json()
    assert retained.json()["data"]["result"]["output"] == result["output"]
    assert len(provider.requests) == 1
    with get_session(database_url) as session:
        run = session.get(RunRecord, data["run_id"])
        assert run is not None
        assert run.profile_id == TEXT_RUNTIME_PROFILE_ID


@pytest.mark.parametrize(
    ("kind", "error_code", "http_status", "primary_health", "enabled", "expected_slots"),
    [
        ("text", None, None, "healthy", True, [0]),
        ("text", "provider.upstream_unavailable", 503, "healthy", False, [0, 1]),
        ("text", "provider.upstream_unavailable", 503, "healthy", True, [0, 1]),
        ("text", "provider.upstream_unavailable", 504, "healthy", True, [0]),
        ("text", "provider.timeout", None, "healthy", True, [0]),
        ("text", "provider.network_error", None, "healthy", True, [0]),
        ("text", "provider.auth_invalid", 401, "healthy", True, [0]),
        ("text", "provider.rate_limited", 429, "healthy", True, [0]),
        ("text", "provider.output_contract_invalid", None, "healthy", True, [0]),
        ("text", "bad_json", None, "healthy", True, [0]),
        ("text", None, None, "unhealthy", True, [1]),
        ("text", None, None, "unhealthy", False, [1]),
        ("image_generation", "provider.endpoint_not_found", 404, "healthy", True, [0, 1]),
        ("image_generation", "provider.timeout", None, "healthy", True, [0]),
    ],
)
def test_connector_model_slots_bound_dispatch_and_usage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    error_code: str | None,
    http_status: int | None,
    primary_health: str,
    enabled: bool,
    expected_slots: list[int],
) -> None:
    image = kind == "image_generation"
    database_url, client, provider = _build_client(tmp_path, price_text=not image)
    profile_id = (
        WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID if image else TEXT_MODEL_SOURCE_PROFILE_ID
    )
    primary_id = "openai-wp-ai-image-test" if image else "openai-wp-ai-connector-test"
    backup_id = "image-backup-fixture" if image else "zz-openai-wp-ai-connector-fallback-test"
    slots = [primary_id, backup_id]
    with get_session(database_url) as session:
        profile = session.get(RoutingProfile, profile_id)
        binding = session.get(RoutingBinding, profile_id)
        primary = session.get(CatalogInstance, primary_id)
        assert profile is not None and binding is not None and primary is not None
        profile.default_policy_json = {
            **(profile.default_policy_json or {}),
            "allow_fallback": enabled,
            "max_retries": 1,
            "preferred_instance_id": backup_id,  # Fixed slots outrank profile preferences.
        }
        primary.health_status = primary_health
        if image:
            # A second independently priced image route needs its own model.
            backup_model = "fixture-image-backup"
            source = session.get_one(ProviderConnection, "openai")
            source.config_json = {
                **source.config_json,
                "model_ids": [*source.config_json["model_ids"], backup_model],
            }
            session.add(
                CatalogModel(
                    model_id=backup_model,
                    provider_id="openai",
                    family="image",
                    feature="image_generation",
                    status="available",
                    revision="backup-fixture",
                )
            )
            session.flush()
            session.add(
                CatalogInstance(
                    instance_id=backup_id,
                    provider_id=primary.provider_id,
                    model_id=backup_model,
                    endpoint_variant=primary.endpoint_variant,
                    region=primary.region,
                    capability_tags=primary.capability_tags,
                )
            )
            session.flush()
            session.add(
                CatalogCapabilityEvidence(
                    instance_id=backup_id,
                    capability=kind,
                    state="verified",
                    source="test_probe",
                    route_fingerprint=image_generation_probe_fingerprint(
                        provider_connection_id=provider.connection_route.image_identity,
                        model_id=backup_model,
                        endpoint_variant=primary.endpoint_variant,
                    ),
                    revision="backup-fixture",
                    checked_at=datetime.now(UTC),
                )
            )
        binding.candidate_instance_ids = slots
        session.commit()

    if image:
        bind_fixture_provider_route(database_url, provider)
        _price_image(database_url, client)
        _price_image(database_url, client, instance_id=backup_id, budget=False)
    real_execute = provider.execute

    def execute(request: ProviderExecutionRequest) -> ProviderExecutionResult:
        assert request.retry_count == 0
        if request.instance_id == primary_id and error_code:
            provider.requests.append(request)
            if error_code == "bad_json":
                return ProviderExecutionResult(
                    output={"output_text": "not JSON"},
                    latency_ms=1,
                    tokens_in=4,
                    tokens_out=2,
                    cost=0.0,
                )
            raise ProviderExecutionError(
                error_code,
                "synthetic failure",
                retryable=True,
                usage_context={"upstream_http_status": http_status},
            )
        return real_execute(request)

    monkeypatch.setattr(provider, "execute", execute)
    request_data = {"source_text": "A fixture prompt."}
    if error_code == "bad_json":
        request_data["output_mime_type"] = "application/json"
    payload = (
        _image_payload()
        if image
        else _payload(
            {
                "task": "text_generation",
                "request": request_data,
            }
        )
    )
    payload["policy"] = {"allow_fallback": not enabled}
    planned = _resolve(client, payload, idempotency_key="connector-slot-plan")
    assert provider.requests == []
    response = _execute(client, payload, idempotency_key="connector-two-slots")
    body = response.json()
    actual_instances = [item.instance_id for item in provider.requests]
    assert actual_instances == [slots[i] for i in expected_slots], body
    if not expected_slots:
        assert planned.json()["error_code"] == "routing.no_candidates"
        assert body["error_code"] == "routing.no_candidates"
        return
    run_id = body["data"]["run_id"]
    with get_session(database_url) as session:
        run = session.get(RunRecord, run_id)
        assert run is not None
        assert planned.status_code == 200, planned.json()
        data = planned.json()["data"]
        plan = data["policy"]
        assert data["candidates"] == plan["routing_candidates"]
        assert data["selected_candidate"] == data["candidates"][0]
        for field in (
            "retry_max",
            "max_retries",
            "timeout_ms",
            "timeout_seconds",
            "allow_fallback",
            "connector_primary_instance_id",
            "routing_candidates",
            "execution_contract",
        ):
            expected = run.policy_json[field]
            if field == "routing_candidates":
                expected = [
                    {k: v for k, v in row.items() if k not in {"image_price_cny", "text_price_cny"}}
                    for row in expected
                ]
            assert expected == plan[field], field
        assert plan["max_retries"] == plan["retry_max"] == 0
        assert plan["allow_fallback"] is True
        assert plan["connector_primary_instance_id"] == primary_id
        assert run.fallback_used is (expected_slots[-1] == 1)
        calls = session.scalars(
            select(ProviderCallRecord)
            .where(
                ProviderCallRecord.run_id == run_id,
            )
            .order_by(ProviderCallRecord.id)
        ).all()
        assert [(c.instance_id, c.retry_count, c.fallback_used) for c in calls] == [
            (slots[i], 0, i == 1) for i in expected_slots
        ]
        if error_code and expected_slots == [0]:
            assert run.status == "failed"
            assert calls[0].error_code
        else:
            assert run.status == "succeeded"
        meter = session.scalars(
            select(UsageMeterEvent).where(
                UsageMeterEvent.run_id == run_id,
                UsageMeterEvent.provider_call_id.is_not(None),
            )
        ).all()
        assert {event.provider_call_id for event in meter} == {call.id for call in calls}


def test_connector_runtime_rejects_unknown_public_payload_field(tmp_path: Path) -> None:
    _, client, provider = _build_client(tmp_path)
    payload = _payload()
    payload["unexpected_top_level_field"] = True

    response = _execute(
        client,
        payload,
        idempotency_key="connector-top-level-extra",
    )

    assert response.status_code == 422
    assert provider.requests == []


@pytest.mark.parametrize(
    ("field_name", "field_value"),
    [
        ("source_surface", "wordpress_ai_connector"),
        ("connector_id", "npcink-cloud-addon"),
        ("connector_version", "1.2.3"),
        ("site_url", CONNECTOR_SITE_URL),
        ("platform_kind", "wordpress"),
        ("object_ref", {"object_type": "post"}),
        ("operation_contract", {"task": "text_generation"}),
        ("expected_response_contract", "cloud_connector_result.v1"),
        ("suggestion_only", False),
        ("write_posture", "suggestion_only"),
        ("no_conversation", True),
        ("direct_wordpress_write", True),
        ("nested_direct_wordpress_write", True),
    ],
)
def test_wordpress_operation_rejects_request_control_fields(
    tmp_path: Path,
    field_name: str,
    field_value: object,
) -> None:
    _, client, provider = _build_client(tmp_path)
    request_payload: dict[str, object] = {
        "source_text": "<content>Current WordPress article content.</content>"
    }
    if field_name == "nested_direct_wordpress_write":
        request_payload["nested"] = {"direct_wordpress_write": field_value}
    else:
        request_payload[field_name] = field_value
    payload = _payload({"request": request_payload})

    response = _execute(
        client,
        payload,
        idempotency_key=f"connector-request-control-{field_name}",
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == ("wordpress_operation.control_field_forbidden")
    assert provider.requests == []


def test_connector_runtime_rejects_image_generation_operation(tmp_path: Path) -> None:
    _, client, provider = _build_client(tmp_path)
    payload = _payload(
        {
            "task": "image_generation",
            "request": {"prompt": "Generate an image."},
        }
    )

    response = _execute(
        client,
        payload,
        idempotency_key="connector-unreachable-image-generation",
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == "wordpress_operation.task_not_allowed"
    assert provider.requests == []


def test_connector_runtime_rejects_authenticated_site_platform_drift(
    tmp_path: Path,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    with get_session(database_url) as session:
        site = session.get(Site, "site_alpha")
        assert site is not None
        site.platform_kind = "typecho"
        session.commit()

    response = _execute(
        client,
        _payload(),
        idempotency_key="connector-platform-drift",
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == "connector_runtime.platform_kind_mismatch"
    assert provider.requests == []


def test_connector_runtime_preserves_exact_object_reference(tmp_path: Path) -> None:
    database_url, client, _ = _build_client(tmp_path, price_text=True)
    object_ref = {
        "object_type": "post",
        "object_id": "42",
        "object_revision": "7",
    }
    response = _execute(
        client,
        _payload({"object_ref": object_ref}),
        idempotency_key="connector-object-ref",
    )

    assert response.status_code == 200
    result = response.json()["data"]["result"]
    assert result["object_ref"] == object_ref
    assert set(result["object_ref"]) == {
        "object_type",
        "object_id",
        "object_revision",
    }
    with get_session(database_url) as session:
        run = session.execute(select(RunRecord)).scalar_one()
        assert run.result_json == result


def test_connector_runtime_replay_returns_identical_persisted_result(
    tmp_path: Path,
) -> None:
    _, client, provider = _build_client(tmp_path, price_text=True)
    payload = _payload()

    first = _execute(
        client,
        payload,
        idempotency_key="connector-replay",
        trace_id="tracewpaireplayone00000000000001",
    )
    replay = _execute(
        client,
        payload,
        idempotency_key="connector-replay",
        trace_id="tracewpaireplaytwo00000000000002",
    )

    assert first.status_code == 200
    assert replay.status_code == 200
    assert replay.json()["data"]["idempotent_replay"] is True
    assert replay.json()["data"]["result"] == first.json()["data"]["result"]
    assert len(provider.requests) == 1


def test_connector_runtime_no_store_uses_normalized_transient_and_durable_envelopes(
    tmp_path: Path,
) -> None:
    database_url, client, provider = _build_client(tmp_path, price_text=True)
    payload = _payload(
        {
            "connector_version": "  3.0.0-no-store  ",
            "task": "  text_generation  ",
        }
    )
    payload["storage_mode"] = "no_store"

    first = _execute(
        client,
        payload,
        idempotency_key="connector-no-store",
        trace_id="tracewpainostoreone000000000001",
    )

    assert first.status_code == 200
    transient_result = first.json()["data"]["result"]
    assert "generation_context" not in transient_result
    assert transient_result["connector_version"] == "3.0.0-no-store"
    assert transient_result["operation_contract"]["task"] == "text_generation"
    assert transient_result["output"]["output_text"] == (
        "Npcink Cloud Addon: WordPress AI scene helper 说明：short title rationale"
    )
    assert transient_result["usage"] == {
        "tokens_in": 24,
        "tokens_out": 8,
        "total_tokens": 32,
    }

    run_id = first.json()["data"]["run_id"]
    polled = _get_result(client, run_id)
    assert polled.status_code == 200
    durable_result = polled.json()["data"]["result"]
    assert "generation_context" not in durable_result
    assert durable_result["connector_version"] == "3.0.0-no-store"
    assert durable_result["operation_contract"]["task"] == "text_generation"
    assert durable_result["output"] == {"stored": False, "status": "omitted"}
    assert durable_result["usage"] == {
        "tokens_in": 24,
        "tokens_out": 8,
        "total_tokens": 32,
    }

    replay = _execute(
        client,
        payload,
        idempotency_key="connector-no-store",
        trace_id="tracewpainostoretwo000000000002",
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["idempotent_replay"] is True
    assert replay.json()["data"]["result"] == durable_result
    assert len(provider.requests) == 1
    with get_session(database_url) as session:
        run = session.get(RunRecord, run_id)
        assert run is not None
        assert run.result_json == durable_result


def test_connector_runtime_queued_worker_persists_pollable_result(tmp_path: Path) -> None:
    database_url, client, provider = _build_client(tmp_path, price_text=True)
    payload = _payload(
        {
            "site_url": f"  {CONNECTOR_SITE_URL}  ",
            "connector_version": "  2.0.0-worker  ",
            "task": "  text_generation  ",
            "object_ref": {
                "object_type": "  post  ",
                "object_id": "  84  ",
                "object_revision": "  9  ",
            },
        }
    )
    payload["execution_pattern"] = "whole_run_offload"
    payload["task_backend"] = {
        "enabled": True,
        "mode": "queue",
        "callback_mode": "polling_preferred",
        "polling_interval_sec": 1,
    }

    queued_response = _execute(
        client,
        payload,
        idempotency_key="connector-queued",
    )

    assert queued_response.status_code == 200
    queued_data = queued_response.json()["data"]
    assert queued_data["status"] == "queued"
    assert queued_data["result"] == {}
    assert provider.requests == []

    settings = Settings(
        _env_file=None,
        project_name="Npcink AI Cloud Connector Worker Test",
        environment="test",
        database_url=database_url,
        redis_url="redis://localhost:6379/0",
        admin_session_secret=TEST_ADMIN_SESSION_SECRET,
        portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
    )
    worker = RuntimeService(
        database_url,
        settings=settings,
        providers={"openai": provider},
    )
    processed = worker.process_queued_runs(max_runs=1, timeout_seconds=0)

    assert processed == [
        {
            "run_id": queued_data["run_id"],
            "status": "succeeded",
            "trace_id": queued_data["trace_id"],
        }
    ]
    result_response = _get_result(client, queued_data["run_id"])
    assert result_response.status_code == 200
    result = result_response.json()["data"]["result"]
    assert result["contract_version"] == "cloud_connector_result.v1"
    assert result["site_id"] == "site_alpha"
    assert result["site_url"] == CONNECTOR_SITE_URL
    assert result["connector_version"] == "2.0.0-worker"
    assert "generation_context" not in result
    assert result["object_ref"] == {
        "object_type": "post",
        "object_id": "84",
        "object_revision": "9",
    }
    assert result["operation_contract"] == {
        "contract_version": "wordpress_operation.v1",
        "task": "text_generation",
    }
    assert result["output"]["output_text"] == (
        "Npcink Cloud Addon: WordPress AI scene helper 说明：short title rationale"
    )
    assert provider.requests[0].profile_id == TEXT_RUNTIME_PROFILE_ID
    assert provider.requests[0].input_payload["metadata"]["task"] == "text_generation"
    assert "site_url" not in provider.requests[0].input_payload
    with get_session(database_url) as session:
        run = session.get(RunRecord, queued_data["run_id"])
        assert run is not None
        assert run.input_json == {}
        assert run.execution_input_ciphertext is None
        assert run.result_json == result


def test_connector_runtime_worker_fails_closed_on_damaged_execution_input(
    tmp_path: Path,
) -> None:
    database_url, client, provider = _build_client(tmp_path, price_text=True)
    payload = _payload()
    payload["execution_pattern"] = "whole_run_offload"
    payload["task_backend"] = {
        "enabled": True,
        "mode": "queue",
        "callback_mode": "polling_preferred",
        "polling_interval_sec": 1,
    }
    queued_response = _execute(
        client,
        payload,
        idempotency_key="connector-damaged-worker-input",
    )
    assert queued_response.status_code == 200
    run_id = queued_response.json()["data"]["run_id"]
    with get_session(database_url) as session:
        run = session.get(RunRecord, run_id)
        assert run is not None
        run.execution_input_ciphertext = "damaged-ciphertext"
        session.commit()

    worker = RuntimeService(
        database_url,
        settings=Settings(
            _env_file=None,
            project_name="Npcink AI Cloud Damaged Connector Worker Test",
            environment="test",
            database_url=database_url,
            redis_url="redis://localhost:6379/0",
            admin_session_secret=TEST_ADMIN_SESSION_SECRET,
            portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
        ),
        providers={"openai": provider},
    )
    processed = worker.process_queued_runs(max_runs=1, timeout_seconds=0)

    assert processed[0]["run_id"] == run_id
    assert processed[0]["status"] == "failed"
    assert provider.requests == []
    with get_session(database_url) as session:
        run = session.get(RunRecord, run_id)
        assert run is not None
        assert run.status == "failed"
        assert run.error_code == "connector_runtime.execution_input_invalid"
        assert run.input_json == {}
        assert run.execution_input_ciphertext is None


def test_connector_runtime_result_is_site_isolated(tmp_path: Path) -> None:
    database_url, client, _ = _build_client(tmp_path, price_text=True)
    response = _execute(
        client,
        _payload(),
        idempotency_key="connector-site-isolation",
    )
    assert response.status_code == 200
    run_id = response.json()["data"]["run_id"]

    beta_secret = "npcink-cloud-beta-secret-for-hmac-sha256-32b"
    seed_site_auth(
        database_url,
        site_id="site_beta",
        key_id="key_beta",
        secret=beta_secret,
        scopes=["runtime:read"],
    )
    isolated_response = _get_result(
        client,
        run_id,
        site_id="site_beta",
        key_id="key_beta",
        secret=beta_secret,
    )

    assert isolated_response.status_code == 404
    assert isolated_response.json()["error_code"] == "runtime.run_not_found"


def test_wordpress_ai_connector_runtime_accepts_registered_task_projection(
    tmp_path: Path,
) -> None:
    _, client, provider = _build_client(tmp_path, price_text=True)
    payload = _payload(
        {
            "task": "article_headline",
            "request": {
                "prompt": "Write one accurate headline for this article.",
                "task_contract": {
                    "contract_version": "ai_task_contract.v1",
                    "ability_name": "example/article-headline",
                    "task": "article_headline",
                    "task_family": "generation",
                    "context_requirements": ["current_content"],
                    "constraints": ["single_value", "source_grounded", "no_new_numbers"],
                    "output_schema": {"type": "string"},
                    "write_posture": "suggestion_only",
                },
            },
        }
    )

    response = _execute(client, payload, idempotency_key="wp-ai-registered-task")

    assert response.status_code == 200
    provider_input = provider.requests[0].input_payload
    assert provider_input["metadata"]["ability_name"] == "example/article-headline"
    assert provider_input["metadata"]["task_family"] == "generation"
    assert provider_input["metadata"]["task_constraints"] == [
        "no_new_numbers",
        "single_value",
        "source_grounded",
    ]
    assert "Generate the requested value" in provider_input["input"]
    assert "Return exactly one value" in provider_input["input"]
    assert "messages" not in provider_input
    assert provider_input["max_output_tokens"] == 160 and "max_tokens" not in provider_input
    assert "generation_context_reason" not in provider_input["metadata"]


@pytest.mark.parametrize("with_projection", [False, True])
@pytest.mark.parametrize("task", ["title_generation", "content_translation", "slug_generation"])
def test_retired_native_text_task_cannot_dispatch(tmp_path, with_projection, task):
    database_url, client, provider = _build_client(tmp_path)
    request = {"source_text": "Synthetic old request"}
    if with_projection:
        request["task_contract"] = {
            "contract_version": "ai_task_contract.v1",
            "ability_name": "example/retired-native-text",
            "task": task,
            "task_family": "generation",
            "output_schema": {"type": "string"},
            "write_posture": "suggestion_only",
        }

    payload = _payload({"task": task, "request": request})
    response = _execute(client, payload, idempotency_key="retired-native-text")

    assert response.status_code == 400
    assert response.json()["error_code"] == "wordpress_operation.task_not_allowed"
    assert not provider.requests
    with get_session(database_url) as session:
        assert session.execute(select(RunRecord)).scalars().all() == []


def test_wordpress_ai_connector_runtime_rejects_open_ended_task_projection(
    tmp_path: Path,
) -> None:
    _, client, provider = _build_client(tmp_path)
    payload = _payload(
        {
            "task": "general_chat",
            "request": {
                "prompt": "Talk about anything.",
                "task_contract": {
                    "contract_version": "ai_task_contract.v1",
                    "ability_name": "example/general-chat",
                    "task": "general_chat",
                    "task_family": "chat",
                    "context_requirements": ["none"],
                    "constraints": [],
                    "output_schema": {"type": "string"},
                    "write_posture": "suggestion_only",
                },
            },
        }
    )

    response = _execute(client, payload, idempotency_key="wp-ai-open-task")

    assert response.status_code == 400
    assert response.json()["error_code"] == "wordpress_operation.ai_task_contract_identity_invalid"
    assert provider.requests == []


def test_wordpress_ai_connector_runtime_executes_alt_text_as_vision(
    tmp_path: Path,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    _seed_alt_text_artifact(tmp_path, database_url)

    response = _execute(client, _alt_text_payload(), idempotency_key="wp-ai-alt-text")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "succeeded"
    assert data["result"]["output"]["output_text"] == "Blue ceramic mug on a white table"
    assert set(data["result"]["output"]) == {"output_text"}
    assert data["result"]["usage"] == {
        "tokens_in": 42,
        "tokens_out": 7,
        "total_tokens": 49,
    }
    assert "usage" not in data["result"]["output"]
    assert data["execution_context"]["ability_family"] == "vision"
    assert data["execution_context"]["data_classification"] == "internal"
    assert provider.requests[0].execution_kind == "vision"
    assert provider.requests[0].profile_id == VISION_RUNTIME_PROFILE_ID
    provider_input = provider.requests[0].input_payload
    assert provider_input["metadata"]["task"] == "alt_text_suggest"
    assert "max_tokens" not in provider_input
    assert provider_input["max_output_tokens"] == 1536
    assert provider_input["temperature"] == 0.0
    responses_content = provider_input["input"][0]["content"]
    image_part = responses_content[-1]
    assert image_part["type"] == "input_image"
    assert image_part["image_url"].startswith("data:image/png;base64,")
    assert "messages" not in provider_input
    assert json.dumps(provider_input).count("data:image/") == 1
    public_json = json.dumps(data, ensure_ascii=False)
    assert "data:image/" not in public_json
    assert repr(provider.requests[0]).find("data:image/") == -1

    with get_session(database_url) as session:
        run = session.execute(select(RunRecord)).scalar_one()
        assert run.ability_name == "npcink-cloud/connector-runtime"
        assert run.channel == "editor"
        assert run.execution_kind == "vision"
        assert run.ability_family == "vision"
        assert run.profile_id == VISION_RUNTIME_PROFILE_ID
        assert run.policy_json["task_group"] == "alt_text_vision"
        assert run.policy_json["routing_intent"] == "media.alt_text_vision"
        assert run.policy_json["execution_contract"]["task_group"] == "alt_text_vision"
        assert run.policy_json["execution_contract"]["routing_intent"] == "media.alt_text_vision"
        durable_json = json.dumps(
            {
                "input": run.input_json,
                "result": run.result_json,
            },
            ensure_ascii=False,
        )
        assert "data:image/" not in durable_json
        assert run.execution_input_ciphertext is None


def test_alt_text_provider_success_inline_echo_is_never_persisted(
    tmp_path: Path,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    # This test checks a single response's sanitization, not retry/fallback behavior.
    with get_session(database_url) as session:
        binding = session.get(RoutingBinding, TEXT_MODEL_SOURCE_PROFILE_ID)
        binding.candidate_instance_ids = binding.candidate_instance_ids[:1]
        session.commit()
    _seed_alt_text_artifact(tmp_path, database_url)
    payload = _alt_text_payload(
        {
            "request": {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "provider inline echo",
                "filename": "blue-mug.png",
            }
        }
    )

    response = _execute(
        client,
        payload,
        idempotency_key="wp-ai-alt-text-provider-inline-echo",
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "failed"
    assert data["result"] == {}
    assert data["error_code"] == "provider.output_quality_rejected"
    assert ALT_TEXT_PROVIDER_ECHO_MARKER not in json.dumps(data, ensure_ascii=False)
    assert len(provider.requests) == 1
    with get_session(database_url) as session:
        run = session.execute(select(RunRecord)).scalar_one()
        assert run.status == "failed"
        assert not run.result_json
        assert ALT_TEXT_PROVIDER_ECHO_MARKER not in json.dumps(
            {
                "input": run.input_json,
                "result": run.result_json,
                "error": run.error_message,
            },
            ensure_ascii=False,
        )


def test_alt_text_provider_nested_success_echo_is_projected_to_text_only(
    tmp_path: Path,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    _seed_alt_text_artifact(tmp_path, database_url)
    payload = _alt_text_payload(
        {
            "request": {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "provider nested echo",
                "filename": "blue-mug.png",
            }
        }
    )

    response = _execute(
        client,
        payload,
        idempotency_key="wp-ai-alt-text-provider-nested-echo",
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "succeeded"
    assert data["result"]["output"] == {"output_text": "Blue ceramic mug on a white table"}
    assert data["result"]["usage"] == {
        "tokens_in": 42,
        "tokens_out": 7,
        "total_tokens": 49,
    }
    assert ALT_TEXT_PROVIDER_ECHO_MARKER not in json.dumps(data, ensure_ascii=False)
    assert len(provider.requests) == 1
    with get_session(database_url) as session:
        run = session.execute(select(RunRecord)).scalar_one()
        assert run.status == "succeeded"
        assert run.result_json == data["result"]
        assert ALT_TEXT_PROVIDER_ECHO_MARKER not in json.dumps(
            run.result_json,
            ensure_ascii=False,
        )


def test_wordpress_ai_connector_runtime_replays_before_artifact_expiry_revalidation(
    tmp_path: Path,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    _seed_alt_text_artifact(tmp_path, database_url)
    payload = _alt_text_payload()

    first = _execute(
        client,
        payload,
        idempotency_key="wp-ai-alt-text-expiry-replay",
    )
    assert first.status_code == 200
    with get_session(database_url) as session:
        artifact = session.get(MediaArtifact, ALT_TEXT_SOURCE_ARTIFACT_ID)
        assert artifact is not None
        artifact.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()

    replay = _execute(
        client,
        payload,
        idempotency_key="wp-ai-alt-text-expiry-replay",
        trace_id="tracewpaialtreplay000000000000002",
    )

    assert replay.status_code == 200
    assert replay.json()["data"]["idempotent_replay"] is True
    assert len(provider.requests) == 1


@pytest.mark.parametrize(
    ("request_overrides", "expected_error"),
    [
        (
            {"request": {"prompt": "Generate alt text."}},
            "wordpress_operation.alt_text_source_artifact_required",
        ),
        (
            {
                "request": {
                    "prompt": "Generate alt text.",
                    "source_artifact_id": "art_" + ("a" * 192),
                }
            },
            "wordpress_operation.alt_text_source_artifact_required",
        ),
        (
            {
                "request": {
                    "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                    "prompt": "Generate alt text.",
                    "Image_URL": "https://example.test/file.jpg",
                }
            },
            "wordpress_operation.alt_text_request_fields_forbidden",
        ),
        (
            {
                "request": {
                    "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                    "prompt": "Generate alt text.",
                    "Mime-Type": "image/png",
                }
            },
            "wordpress_operation.alt_text_request_fields_forbidden",
        ),
        (
            {
                "request": {
                    "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                    "prompt": "Generate alt text.",
                    "Storage-Key": "obj_private",
                }
            },
            "wordpress_operation.alt_text_request_fields_forbidden",
        ),
        (
            {
                "request": {
                    "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                    "prompt": "Generate alt text.",
                    "Raw-Bytes": "private",
                }
            },
            "wordpress_operation.alt_text_request_fields_forbidden",
        ),
        (
            {
                "request": {
                    "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                    "prompt": {"nested": "DaTa : ImAgE / PnG ; BaSe64 , cHJpdmF0ZQ=="},
                }
            },
            "wordpress_operation.alt_text_inline_media_forbidden",
        ),
        (
            {
                "request": {
                    "prompt": "Generate alt text.",
                    "image_url": "https://example.test/file.jpg",
                }
            },
            "wordpress_operation.alt_text_request_fields_forbidden",
        ),
        (
            {
                "request": {
                    "prompt": "Generate alt text.",
                    "thumbnail_url": "https://example.test/file.jpg",
                }
            },
            "wordpress_operation.alt_text_request_fields_forbidden",
        ),
        (
            {
                "request": {
                    "prompt": "Generate alt text.",
                    "image_url": "data:image/png;base64,aW1hZ2U=",
                }
            },
            "wordpress_operation.alt_text_inline_media_forbidden",
        ),
        (
            {
                "request": {
                    "prompt": "Generate alt text.",
                    "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                    "mime_type": "image/png",
                }
            },
            "wordpress_operation.alt_text_request_fields_forbidden",
        ),
        (
            {
                "request": {
                    "prompt": "Generate alt text.",
                    "image_base64": "abc",
                }
            },
            "wordpress_operation.alt_text_request_fields_forbidden",
        ),
        (
            {
                "request": {
                    "prompt": "Generate alt text.",
                    "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                    "update_attachment_metadata": True,
                }
            },
            "wordpress_operation.alt_text_request_fields_forbidden",
        ),
        (
            {
                "request": {
                    "prompt": "Generate alt text.",
                    "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                    "messages": [{"role": "user", "content": "chat"}],
                }
            },
            "wordpress_operation.alt_text_request_fields_forbidden",
        ),
    ],
)
def test_wordpress_ai_connector_alt_text_contract_fails_closed(
    tmp_path: Path,
    request_overrides: dict[str, Any],
    expected_error: str,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    payload = _alt_text_payload(request_overrides)

    response = _execute(
        client,
        payload,
        idempotency_key=f"wp-ai-alt-text-invalid-{expected_error}",
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == expected_error
    assert provider.requests == []
    with get_session(database_url) as session:
        assert session.scalars(select(RunRecord)).all() == []


@pytest.mark.parametrize(
    ("case", "scene_request", "expected_error"),
    [
        (
            "source-artifact-type",
            {
                "source_artifact_id": 123,
                "prompt": "Generate alt text.",
            },
            "wordpress_operation.alt_text_source_artifact_required",
        ),
        (
            "prompt-missing",
            {"source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID},
            "wordpress_operation.alt_text_prompt_invalid",
        ),
        (
            "prompt-empty",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "   ",
            },
            "wordpress_operation.alt_text_prompt_invalid",
        ),
        (
            "prompt-container",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": [],
            },
            "wordpress_operation.alt_text_prompt_invalid",
        ),
        (
            "prompt-number",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": 42,
            },
            "wordpress_operation.alt_text_prompt_invalid",
        ),
        (
            "prompt-bool",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": True,
            },
            "wordpress_operation.alt_text_prompt_invalid",
        ),
        (
            "prompt-too-large",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": ("word " * 101).strip(),
            },
            "wordpress_operation.alt_text_prompt_too_large",
        ),
        (
            "filename-type",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Generate alt text.",
                "filename": [],
            },
            "wordpress_operation.alt_text_request_value_invalid",
        ),
        (
            "filename-too-large",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Generate alt text.",
                "filename": ("x " * 81).strip(),
            },
            "wordpress_operation.alt_text_request_value_too_large",
        ),
        (
            "title-type",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Generate alt text.",
                "title": 7,
            },
            "wordpress_operation.alt_text_request_value_invalid",
        ),
        (
            "title-too-large",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Generate alt text.",
                "title": ("x " * 81).strip(),
            },
            "wordpress_operation.alt_text_request_value_too_large",
        ),
        (
            "existing-alt-type",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Generate alt text.",
                "existing_alt": False,
            },
            "wordpress_operation.alt_text_request_value_invalid",
        ),
        (
            "existing-alt-too-large",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Generate alt text.",
                "existing_alt": ("x " * 121).strip(),
            },
            "wordpress_operation.alt_text_request_value_too_large",
        ),
        (
            "existing-caption-type",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Generate alt text.",
                "existing_caption": {},
            },
            "wordpress_operation.alt_text_request_value_invalid",
        ),
        (
            "existing-caption-too-large",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Generate alt text.",
                "existing_caption": ("x " * 121).strip(),
            },
            "wordpress_operation.alt_text_request_value_too_large",
        ),
        (
            "locale-type",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Generate alt text.",
                "locale": 123,
            },
            "wordpress_operation.alt_text_request_value_invalid",
        ),
        (
            "locale-too-large",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Generate alt text.",
                "locale": ("x " * 17).strip(),
            },
            "wordpress_operation.alt_text_request_value_too_large",
        ),
        (
            "max-tokens-string",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Generate alt text.",
                "max_tokens": "48",
            },
            "wordpress_operation.alt_text_max_tokens_invalid",
        ),
        (
            "max-tokens-float",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Generate alt text.",
                "max_tokens": 48.0,
            },
            "wordpress_operation.alt_text_max_tokens_invalid",
        ),
        (
            "max-tokens-bool",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Generate alt text.",
                "max_tokens": True,
            },
            "wordpress_operation.alt_text_max_tokens_invalid",
        ),
        (
            "max-tokens-zero",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Generate alt text.",
                "max_tokens": 0,
            },
            "wordpress_operation.alt_text_max_tokens_invalid",
        ),
        (
            "max-tokens-too-large",
            {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Generate alt text.",
                "max_tokens": 97,
            },
            "wordpress_operation.alt_text_max_tokens_invalid",
        ),
    ],
)
def test_alt_text_request_value_contract_rejects_before_run_admission(
    tmp_path: Path,
    case: str,
    scene_request: dict[str, Any],
    expected_error: str,
) -> None:
    database_url, client, provider = _build_client(tmp_path)

    response = _execute(
        client,
        _alt_text_payload({"request": scene_request}),
        idempotency_key=f"wp-ai-alt-text-value-invalid-{case}",
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == expected_error
    assert provider.requests == []
    with get_session(database_url) as session:
        assert session.scalars(select(RunRecord)).all() == []


def test_queued_alt_text_nested_alias_value_fails_before_encryption_or_provider(
    tmp_path: Path,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    payload = _alt_text_payload(
        {
            "request": {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": {"nested": {"Image_URL": "https://example.test/private-media.png"}},
            }
        }
    )
    payload["execution_pattern"] = "whole_run_offload"
    payload["task_backend"] = {
        "enabled": True,
        "mode": "queue",
        "callback_mode": "polling_preferred",
        "polling_interval_sec": 1,
    }

    response = _execute(
        client,
        payload,
        idempotency_key="wp-ai-alt-text-queued-nested-alias-invalid",
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == ("wordpress_operation.alt_text_prompt_invalid")
    assert provider.requests == []
    with get_session(database_url) as session:
        assert session.scalars(select(RunRecord)).all() == []


def test_alt_text_resolve_admits_metadata_without_reading_storage(tmp_path: Path) -> None:
    database_url, client, provider = _build_client(tmp_path)
    _seed_alt_text_artifact(
        tmp_path,
        database_url,
        storage_key="obj_00000000000000000000000000000000",
    )

    response = _resolve(
        client,
        _alt_text_payload(),
        idempotency_key="wp-ai-alt-text-resolve-metadata-only",
    )

    assert response.status_code == 200
    assert response.json()["data"]["execution_kind"] == "vision"
    assert provider.requests == []


@pytest.mark.parametrize(
    ("case", "overrides", "expected_error"),
    [
        (
            "cross-site",
            {"site_id": "site_beta"},
            "wordpress_operation.alt_text_source_artifact_not_found",
        ),
        (
            "expired",
            {"expires_at": datetime.now(UTC) - timedelta(seconds=1)},
            "wordpress_operation.alt_text_source_artifact_expired",
        ),
        (
            "wrong-type",
            {"media_kind": "audio"},
            "wordpress_operation.alt_text_artifact_type_not_allowed",
        ),
        (
            "wrong-mime",
            {"content_type": "image/gif", "format": "gif"},
            "wordpress_operation.alt_text_artifact_type_not_allowed",
        ),
        (
            "oversize",
            {"byte_size": VISION_IMAGE_MAX_BYTES + 1},
            "wordpress_operation.alt_text_source_artifact_too_large",
        ),
        (
            "missing-storage",
            {"storage_key": "obj_00000000000000000000000000000000"},
            "wordpress_operation.alt_text_source_artifact_unavailable",
        ),
        (
            "corrupt-storage",
            {"checksum": "sha256:" + ("0" * 64)},
            "wordpress_operation.alt_text_source_artifact_unavailable",
        ),
    ],
)
def test_new_alt_text_execution_fails_closed_before_provider(
    tmp_path: Path,
    case: str,
    overrides: dict[str, Any],
    expected_error: str,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    _seed_alt_text_artifact(tmp_path, database_url, **overrides)

    response = _execute(
        client,
        _alt_text_payload(),
        idempotency_key=f"wp-ai-alt-text-artifact-{case}",
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == expected_error
    assert provider.requests == []


@pytest.mark.parametrize(
    ("failure", "expected_error"),
    [
        (
            "expired",
            "wordpress_operation.alt_text_source_artifact_expired",
        ),
        (
            "corrupt",
            "wordpress_operation.alt_text_source_artifact_unavailable",
        ),
    ],
)
def test_queued_alt_text_worker_revalidates_artifact_before_provider(
    tmp_path: Path,
    failure: str,
    expected_error: str,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    _seed_alt_text_artifact(tmp_path, database_url)
    payload = _alt_text_payload()
    payload["execution_pattern"] = "whole_run_offload"
    payload["task_backend"] = {
        "enabled": True,
        "mode": "queue",
        "callback_mode": "polling_preferred",
        "polling_interval_sec": 1,
    }

    queued = _execute(
        client,
        payload,
        idempotency_key=f"wp-ai-alt-text-queued-revalidation-{failure}",
    )
    assert queued.status_code == 200
    run_id = queued.json()["data"]["run_id"]
    assert queued.json()["data"]["status"] == "queued"
    with get_session(database_url) as session:
        artifact = session.get(MediaArtifact, ALT_TEXT_SOURCE_ARTIFACT_ID)
        assert artifact is not None
        if failure == "expired":
            artifact.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        else:
            artifact.checksum = "sha256:" + ("0" * 64)
        session.commit()

    worker = RuntimeService(
        database_url,
        settings=Settings(
            _env_file=None,
            environment="test",
            database_url=database_url,
            redis_url="redis://localhost:6379/0",
            artifact_store_root=str(tmp_path / "artifacts"),
            admin_session_secret=TEST_ADMIN_SESSION_SECRET,
            portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
        ),
        providers={"openai": provider},
    )
    processed = worker.process_queued_runs(max_runs=1, timeout_seconds=0)

    assert processed == [
        {
            "run_id": run_id,
            "status": "failed",
            "trace_id": queued.json()["data"]["trace_id"],
        }
    ]
    assert provider.requests == []
    with get_session(database_url) as session:
        run = session.get(RunRecord, run_id)
        assert run is not None
        assert run.status == "failed"
        assert run.error_code == expected_error


def _editorial_notes_payload() -> dict[str, Any]:
    return _payload(
        {
            "task": "editorial_notes",
            "request": {
                "prompt": "empty editorial notes: 请检查这段中文内容的语法和可读性",
                "response_format": "json",
                "task_contract": {
                    "contract_version": "ai_task_contract.v1",
                    "ability_name": "ai/editorial-notes",
                    "task": "editorial_notes",
                    "task_family": "analysis",
                    "context_requirements": ["current_content"],
                    "constraints": ["json_object", "source_grounded"],
                    "output_schema": {
                        "type": "object",
                        "properties": {
                            "suggestions": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "review_type": {"type": "string"},
                                        "text": {"type": "string"},
                                        "priority": {"type": "integer"},
                                    },
                                    "required": ["review_type", "text", "priority"],
                                },
                            }
                        },
                        "required": ["suggestions"],
                    },
                    "write_posture": "suggestion_only",
                },
            },
        }
    )


def test_wordpress_ai_connector_runtime_accepts_empty_editorial_notes(
    tmp_path: Path,
) -> None:
    _, client, provider = _build_client(tmp_path, price_text=True)
    payload = _editorial_notes_payload()
    request = payload["input"]["operation_contract"]["request"]
    request["system_instruction"] = "请使用原文语言。"

    response = _execute(client, payload, idempotency_key="wp-ai-connector-empty-editorial-notes")

    assert response.status_code == 200
    assert provider.requests[0].profile_id == TEXT_RUNTIME_PROFILE_ID
    sent = provider.requests[0].input_payload["input"]
    assert sent.count(request["prompt"]) == sent.count(request["system_instruction"]) == 1
    assert "predominantly Simplified Chinese" not in sent
    result = json.loads(response.json()["data"]["result"]["output"]["output_text"])
    assert result == {"suggestions": []}


def test_wordpress_ai_connector_runtime_projects_generic_ability_json_schema(
    tmp_path: Path,
) -> None:
    _, client, provider = _build_client(tmp_path, price_text=True)
    payload = _payload(
        {
            "task": "example_slug_list",
            "request": {
                "prompt": "Generate SEO-friendly slugs for a WordPress AI article.",
                "task_contract": {
                    "contract_version": "ai_task_contract.v1",
                    "ability_name": "ai/slug-generation",
                    "task": "example_slug_list",
                    "task_family": "generation",
                    "context_requirements": ["current_content"],
                    "constraints": ["json_object", "source_grounded"],
                    "output_schema": {
                        "type": "object",
                        "properties": {"slugs": {"type": "array", "items": {"type": "string"}}},
                        "required": ["slugs"],
                    },
                    "write_posture": "suggestion_only",
                },
            },
        }
    )

    response = _execute(client, payload, idempotency_key="wp-ai-connector-slug")

    assert response.status_code == 200
    assert provider.requests[0].profile_id == TEXT_RUNTIME_PROFILE_ID
    result = json.loads(response.json()["data"]["result"]["output"]["output_text"])
    assert result["slugs"] == ["wordpress-ai-cloud", "cloud-provider"]


@pytest.mark.parametrize("retired_task", ["meta_description", "seo_headline"])
@pytest.mark.parametrize("with_contract", [False, True])
def test_wordpress_ai_connector_rejects_retired_meta_before_provider(
    tmp_path: Path,
    retired_task: str,
    with_contract: bool,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    payload = _payload(
        {
            "task": retired_task,
            "request": {
                "source_text": (
                    "为这篇文章生成 SEO 描述：Npcink Cloud Addon 让 WordPress AI 插件"
                    "在固定能力场景中调用云端运行时，只提供建议式输出，不提供通用聊天入口。"
                ),
            },
        }
    )

    if with_contract:
        payload["input"]["operation_contract"]["request"]["task_contract"] = {
            "contract_version": "ai_task_contract.v1",
            "ability_name": "example/seo-headline",
            "task": retired_task,
            "task_family": "generation",
            "context_requirements": ["current_content"],
            "constraints": ["single_value", "source_grounded"],
            "output_schema": {"type": "string"},
            "write_posture": "suggestion_only",
        }

    response = _execute(client, payload, idempotency_key="wp-ai-connector-meta")

    assert response.status_code == 400
    assert response.json()["error_code"] == "wordpress_operation.task_not_allowed"
    assert not provider.requests
    with get_session(database_url) as session:
        assert list(session.scalars(select(ProviderCallRecord))) == []
        assert list(session.scalars(select(UsageMeterEvent))) == []
        assert list(session.scalars(select(RunRecord))) == []


def test_wordpress_ai_connector_retired_meta_has_no_fallback(
    tmp_path: Path,
) -> None:
    _, client, _ = _build_client(tmp_path)
    payload = _payload(
        {
            "task": "meta_description",
            "request": {
                "source_text": (
                    "为这篇文章生成 SEO 描述：meta boilerplate。Npcink Cloud Addon "
                    "让 WordPress AI 插件在固定能力场景中调用云端运行时，只提供"
                    "建议式输出，不提供通用聊天入口。"
                ),
            },
        }
    )

    response = _execute(client, payload, idempotency_key="wp-ai-connector-meta-boilerplate")

    assert response.status_code == 400
    assert response.json()["error_code"] == "wordpress_operation.task_not_allowed"


def test_wordpress_ai_connector_image_generation_uses_managed_image_profile(
    tmp_path: Path,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    _price_image(database_url, client)

    response = _execute(
        client,
        _image_payload(),
        idempotency_key="wp-ai-image-generation",
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "succeeded"
    assert data["profile_id"] == WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID
    result = data["result"]
    assert result["artifact_type"] == "image_generation_artifacts"
    assert result["contract_version"] == "image_generation_result.v1"
    assert result["operation"] == "image.generate.v1"
    assert result["suggestion_only"] is True
    assert result["requires_local_review"] is True
    assert len(result["artifacts"]) == 1
    artifact_result = result["artifacts"][0]
    assert artifact_result["artifact_reference"] == {"artifact_id": artifact_result["artifact_id"]}
    assert "download_url" not in artifact_result
    assert artifact_result["status"] == "available"
    assert artifact_result["media_kind"] == "image"
    assert artifact_result["operation"] == "image.generate.v1"
    assert artifact_result["content_type"] == "image/png"
    assert artifact_result["format"] == "png"
    assert artifact_result["width"] == 64
    assert artifact_result["height"] == 48
    assert artifact_result["filesize_bytes"] > 0
    assert artifact_result["checksum"].startswith("sha256:")
    serialized_result = json.dumps(result, sort_keys=True)
    assert "https://" not in serialized_result
    assert "b64_json" not in serialized_result
    assert "provider_response_format" not in serialized_result
    assert "storage_key" not in serialized_result
    assert provider.requests[0].execution_kind == "image_generation"
    assert provider.requests[0].profile_id == WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID
    assert provider.requests[0].timeout_ms == 90000
    assert "response_format" not in provider.requests[0].input_payload

    replay = _execute(
        client,
        _image_payload(),
        idempotency_key="wp-ai-image-generation",
        trace_id="tracewpaiimagegenerationreplay001",
    )
    assert replay.status_code == 200, replay.text
    replay_data = replay.json()["data"]
    assert replay_data["idempotent_replay"] is True
    assert replay_data["run_id"] == data["run_id"]
    assert replay_data["result"] == result
    assert len(provider.requests) == 1

    with get_session(database_url) as session:
        run = session.execute(select(RunRecord)).scalar_one()
        artifact = session.execute(select(MediaArtifact)).scalar_one()
        assert run.ability_name == "npcink-cloud/generate-image"
        assert run.channel == "wordpress_ai_connector"
        assert run.execution_kind == "image_generation"
        assert run.profile_id == WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID
        assert run.policy_json["managed_surface"] == "hosted_runtime_profiles"
        assert run.policy_json["task_group"] == "image_generation"
        assert run.policy_json["routing_intent"] == "media.image_generation"
        assert run.policy_json["timeout_ms"] == 90000
        assert run.policy_json["execution_contract"]["routing_intent"] == "media.image_generation"
        persisted_result = json.dumps(run.result_json, sort_keys=True)
        assert "https://" not in persisted_result
        assert "b64_json" not in persisted_result
        assert "provider_response_format" not in persisted_result
        assert "storage_key" not in persisted_result
        assert artifact.artifact_id == artifact_result["artifact_id"]
        assert artifact.run_id == run.run_id == data["run_id"]
        assert artifact.site_id == "site_alpha"
        assert artifact.media_kind == "image"
        assert artifact.operation == "image.generate.v1"
        assert artifact.status == "available"
        assert artifact.content_type == "image/png"
        assert artifact.format == "png"
        assert artifact.width == 64
        assert artifact.height == 48
        assert artifact.byte_size == artifact_result["filesize_bytes"]
        assert artifact.checksum == artifact_result["checksum"]


def test_toolbox_image_generation_derives_the_hosted_profile_in_cloud(
    tmp_path: Path,
) -> None:
    """The toolbox image surface must not name a hosted profile id itself.

    The Addon's toolbox envelope still sends profile_id=wp-ai.image-generation.
    Cloud derives that same profile from the Cloud image ability plus the
    image_generation task, so the request's own value is ignored rather than
    honored. Sending a deliberately unrelated value must not change routing:
    that is what lets the Addon drop its hardcoded profile id later without a
    coordinated release.
    """
    database_url, client, provider = _build_client(tmp_path)
    _price_image(database_url, client)
    payload = _image_payload(
        {
            "source_surface": "toolbox_featured_image",
            "connector_id": "npcink-cloud-addon",
        }
    )
    payload["channel"] = "toolbox_image_generation"
    payload["profile_id"] = TEXT_MODEL_SOURCE_PROFILE_ID

    response = _execute(
        client,
        payload,
        idempotency_key="wp-ai-toolbox-image-generation",
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "succeeded"
    assert data["profile_id"] == WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID
    assert provider.requests[0].profile_id == WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID


def test_wordpress_ai_connector_runtime_rejects_timeout_above_scene_limit(
    tmp_path: Path,
) -> None:
    _, client, provider = _build_client(tmp_path)
    payload = _payload()
    payload["timeout_seconds"] = 61

    response = _execute(client, payload, idempotency_key="wp-ai-connector-timeout")

    assert response.status_code == 400
    payload = response.json()
    assert payload["error_code"] == "connector_runtime.timeout_exceeded"
    assert provider.requests == []


@pytest.mark.parametrize("field", ["tools", "tool_calls", "function_call"])
def test_standard_text_rejects_workspace_fields_before_dispatch(
    tmp_path: Path,
    field: str,
) -> None:
    _, client, provider = _build_client(tmp_path, price_text=True)
    payload = _payload({"request": {"source_text": "fixture", field: [{"name": "probe"}]}})
    response = _execute(client, payload)
    assert response.status_code == 400
    assert response.json()["error_code"] == "wordpress_operation.chat_or_secret_field_forbidden"
    assert not provider.requests


def test_wordpress_ai_connector_runtime_rejects_generic_chat_shape(tmp_path: Path) -> None:
    _, client, provider = _build_client(tmp_path)
    payload = _payload(
        {
            "request": {
                "messages": [
                    {
                        "role": "user",
                        "content": "Chat about anything.",
                    }
                ]
            }
        }
    )

    response = _execute(client, payload, idempotency_key="wp-ai-connector-chat-shape")

    assert response.status_code == 400
    payload = response.json()
    assert payload["error_code"] == "wordpress_operation.chat_or_secret_field_forbidden"
    assert provider.requests == []


def test_wordpress_ai_connector_runtime_fails_closed_on_managed_profile_contract_drift(
    tmp_path: Path,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    with get_session(database_url) as session:
        profile = session.get(
            RoutingProfile,
            TEXT_RUNTIME_PROFILE_ID,
        )
        assert profile is not None
        policy = dict(profile.default_policy_json or {})
        policy["operation_contract_version"] = "wordpress_operation.v2"
        profile.default_policy_json = policy
        session.commit()

    response = _execute(
        client,
        _payload(),
        idempotency_key="runtime-profile-contract-drift",
    )

    assert response.status_code == 400
    payload = response.json()
    assert payload["error_code"] == "runtime_profiles.managed_contract_invalid"
    assert "operation_contract_version=wordpress_operation.v1" in payload["message"]
    assert provider.requests == []
    with get_session(database_url) as session:
        assert session.scalars(select(RunRecord)).all() == []


def _patch_runtime_profiles(
    client: TestClient,
    key: str,
    profiles: list[dict[str, Any]],
) -> httpx.Response:
    return client.patch(
        "/internal/admin/v1/runtime-profiles",
        headers=merge_json_headers(build_internal_headers(idempotency_key=key)),
        json={
            "contract_version": "cloud-hosted-runtime-profiles.v1",
            "platform_kind": "wordpress",
            "connector_id": "wordpress_ai_connector",
            "operation_contract_version": "wordpress_operation.v1",
            "profiles": profiles,
        },
    )


def _runtime_profile_replacement_from_projection(
    profiles: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return [
        {
            "profile_id": profile["profile_id"],
            "candidate_instance_ids": (
                []
                if profile["profile_id"] in TEXT_MODEL_PROFILE_IDS
                and profile["profile_id"] != TEXT_MODEL_SOURCE_PROFILE_ID
                else profile["candidate_instance_ids"]
            ),
            "timeout_ms": profile["timeout_ms"],
            "allow_fallback": profile["allow_fallback"],
            "max_retries": profile["max_retries"],
            "note": profile["note"],
        }
        for profile in profiles
    ]


@pytest.mark.parametrize("enabled", [True, False])
def test_smart_ask_projection_uses_live_text_readiness_without_writes(
    tmp_path: Path,
    enabled: bool,
) -> None:
    database_url, client, _provider = _build_client(tmp_path)
    with get_session(database_url) as session:
        binding = session.get(RoutingBinding, TEXT_MODEL_SOURCE_PROFILE_ID)
        assert binding is not None
        binding.candidate_instance_ids = ["openai-wp-ai-connector-test"] if enabled else []
        binding.revision = "runtime-profiles-admin-smart-ask"
        session.merge(
            RoutingBinding(
                profile_id="cloud.text-runtime",
                candidate_instance_ids=["obsolete-model"],
                selection_policy_json={},
                revision="legacy-text-binding",
            )
        )
        session.commit()
    response = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    )
    assert response.status_code == 200
    data = response.json()["data"]
    automatic = data["read_only_profiles"][0]
    source = next(
        item for item in data["profiles"] if item["profile_id"] == TEXT_MODEL_SOURCE_PROFILE_ID
    )
    assert automatic["status"] == source["status"]
    assert automatic["status"] == ("configured" if enabled else "needs_candidates")
    assert [item["instance_id"] for item in automatic["candidates"]] == source[
        "candidate_instance_ids"
    ]
    with get_session(database_url) as session:
        legacy = session.get(RoutingBinding, "cloud.text-runtime")
        assert legacy is not None
        assert legacy.candidate_instance_ids == ["obsolete-model"]
        assert legacy.revision == "legacy-text-binding"


def test_admin_runtime_profiles_updates_hosted_candidates(
    tmp_path: Path,
) -> None:
    database_url, client, provider = _build_client(tmp_path)

    get_response = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    )

    assert get_response.status_code == 200
    assert get_response.json()["message"] == "Hosted runtime profiles loaded"
    data = get_response.json()["data"]
    assert data["contract_version"] == "cloud-hosted-runtime-profiles.v1"
    assert data["surface"] == "admin_hosted_runtime_profiles"
    assert data["projection_kind"] == "hosted_runtime_profile_configuration"
    assert data["owner"] == "cloud_runtime"
    assert data["platform_kind"] == "wordpress"
    assert data["connector_id"] == "wordpress_ai_connector"
    assert data["operation_contract_version"] == "wordpress_operation.v1"
    assert data["boundary"]["admin_surface"] == "platform_admin_only"
    assert data["boundary"]["results_write_posture"] == "suggestion_only"
    assert data["boundary"]["public_runtime_accepts_raw_model_instance"] is False
    assert data["boundary"]["cloud_owns"] == ["hosted_candidate_chain"]
    assert data["boundary"]["local_plugin_owns"] == [
        "ability_truth",
        "workflow_truth",
        "prompt_truth",
        "router_truth",
        "adoption_truth",
        "final_write_truth",
    ]
    assert data["boundary"]["direct_wordpress_write"] is False
    assert len(data["profiles"]) == 5
    # Bootstrap and the public Admin projection must describe the same contract.
    with get_session(database_url) as session:
        for item in data["profiles"]:
            profile = session.get(RoutingProfile, item["profile_id"])
            assert profile is not None
            policy = profile.default_policy_json
            for key in ("platform_kind", "connector_id", "operation_contract_version"):
                assert policy[key] == data[key]
            for key in ("timeout_ms", "max_retries", "allow_fallback", "tasks"):
                assert policy[key] == item[key]
    assert all(p["execution_kind"] != "audio_generation" for p in data["profiles"])
    assert {profile["availability_state"] for profile in data["profiles"]} <= {"active", "paused"}
    with get_session(database_url) as session:
        binding = session.get(RoutingBinding, TEXT_MODEL_SOURCE_PROFILE_ID)
        expected_candidates = list(binding.candidate_instance_ids) if binding else []
    assert data["read_only_profiles"][0]["profile_id"] == "cloud.text-runtime"
    assert data["read_only_profiles"][0]["selection_mode"] == "automatic"
    assert data["read_only_profiles"][0]["source_profile_id"] == TEXT_MODEL_SOURCE_PROFILE_ID
    assert data["read_only_profiles"][0]["status"] == "configured"
    assert [
        candidate["instance_id"] for candidate in data["read_only_profiles"][0]["candidates"]
    ] == expected_candidates

    assert all(len(profile["candidate_instance_ids"]) <= 2 for profile in data["profiles"])
    assert set(data["available_instances"]) == {
        "text",
        "vision",
        "image_generation",
    }
    assert data["available_instances"]["text"][0]["instance_id"] == ("openai-wp-ai-connector-test")
    assert data["available_instances"]["vision"][0]["instance_id"] == ("openai-wp-ai-vision-test")
    vision = data["available_instances"]["vision"][0]
    assert vision["vision_evidence"] == vision["capability_evidence"]["vision"]
    assert data["available_instances"]["text"][0]["vision_evidence"]["state"] == "verified"
    assert data["available_instances"]["image_generation"][0]["instance_id"] == (
        "openai-wp-ai-image-test"
    )
    assert "embedding" not in data["available_instances"]
    short_text = next(
        profile
        for profile in data["profiles"]
        if profile["profile_id"] == TEXT_MODEL_SOURCE_PROFILE_ID
    )
    assert short_text["platform_kind"] == "wordpress"
    assert short_text["connector_id"] == "wordpress_ai_connector"
    assert "candidates" not in short_text
    assert "selection_policy" not in short_text
    assert short_text["note"] == ""
    assert short_text["tasks"] == []
    assert short_text["routing_intent"] == "content.text_model_source"
    alt_text_vision = next(
        profile
        for profile in data["profiles"]
        if profile["profile_id"] == VISION_RUNTIME_PROFILE_ID
    )
    assert alt_text_vision["execution_kind"] == "vision"
    assert alt_text_vision["routing_intent"] == "media.alt_text_vision"
    assert alt_text_vision["tasks"] == ["alt_text_suggest"]
    assert alt_text_vision["candidate_instance_ids"] != short_text["candidate_instance_ids"]
    image_generation = next(
        profile
        for profile in data["profiles"]
        if profile["profile_id"] == WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID
    )
    assert image_generation["execution_kind"] == "image_generation"
    assert image_generation["routing_intent"] == "media.image_generation"
    assert image_generation["tasks"] == ["image_generation"]
    assert image_generation["candidate_instance_ids"] == ["openai-wp-ai-image-test"]
    assert image_generation["timeout_ms"] == 90000
    image_editing = next(
        profile for profile in data["profiles"] if profile["profile_id"] == "wp-ai.image-editing"
    )
    assert image_editing["availability_state"] == "paused"
    assert image_editing["execution_kind"] == "image_generation"
    assert image_editing["routing_intent"] == "media.image_editing"
    assert image_editing["tasks"] == ["image_editing"]
    assert image_editing["candidate_instance_ids"] == []

    replacement_profiles = _runtime_profile_replacement_from_projection(data["profiles"])
    assert len(replacement_profiles) == len(WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID)
    assert {profile["profile_id"] for profile in replacement_profiles} == set(
        WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID
    )
    for profile in replacement_profiles:
        if profile["profile_id"] == TEXT_MODEL_SOURCE_PROFILE_ID:
            profile.update(
                {
                    "candidate_instance_ids": [" ", " openai-wp-ai-connector-test ", ""],
                    "timeout_ms": 12000,
                    "allow_fallback": True,
                    "max_retries": 1,
                    "note": "short-text canary",
                }
            )
        if profile["profile_id"] == WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID:
            profile.update(
                {
                    "timeout_ms": 90000,
                    "allow_fallback": False,
                    "max_retries": 0,
                    "note": "image-generation canary",
                }
            )

    response = client.put(
        "/internal/admin/v1/runtime-profiles",
        headers=merge_json_headers(
            build_internal_headers(idempotency_key="wp-ai-routing-admin-save-001")
        ),
        json={
            "contract_version": "cloud-hosted-runtime-profiles.v1",
            "platform_kind": "wordpress",
            "connector_id": "wordpress_ai_connector",
            "operation_contract_version": "wordpress_operation.v1",
            "profiles": replacement_profiles,
        },
    )

    assert response.status_code == 200
    assert response.json()["message"] == "Hosted runtime profiles saved"
    payload = response.json()["data"]
    assert payload["receipt"]["event_kind"] == "runtime_profiles.update"
    assert payload["receipt"]["scope_kind"] == "runtime_profile_catalog"
    assert payload["receipt"]["scope_id"] == "wordpress_ai_connector"
    assert payload["receipt"]["effective_summary"] == ("Hosted runtime profiles were updated.")
    updated = next(
        profile
        for profile in payload["profiles"]
        if profile["profile_id"] == TEXT_MODEL_SOURCE_PROFILE_ID
    )
    assert updated["candidate_instance_ids"] == ["openai-wp-ai-connector-test"]
    assert updated["timeout_ms"] == 12000
    assert updated["max_retries"] == 1
    assert updated["note"] == "short-text canary"
    assert "selection_policy" not in updated
    assert "candidates" not in updated
    updated_image = next(
        profile
        for profile in payload["profiles"]
        if profile["profile_id"] == WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID
    )
    assert updated_image["candidate_instance_ids"] == ["openai-wp-ai-image-test"]
    assert updated_image["timeout_ms"] == 90000
    assert updated_image["allow_fallback"] is False
    assert updated_image["note"] == "image-generation canary"
    assert updated["revision"].startswith("runtime-profiles-admin-")

    round_trip_response = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    )
    assert round_trip_response.status_code == 200
    round_trip_profiles = round_trip_response.json()["data"]["profiles"]
    round_trip_short_text = next(
        profile
        for profile in round_trip_profiles
        if profile["profile_id"] == TEXT_MODEL_SOURCE_PROFILE_ID
    )
    assert round_trip_short_text["note"] == "short-text canary"
    assert "selection_policy" not in round_trip_short_text
    assert "candidates" not in round_trip_short_text

    CatalogService(database_url, providers={"openai": provider}).refresh_catalog()
    with get_session(database_url) as session:
        seed_text_pricing(session, WP_TEXT_FIXTURE_INSTANCES)
        session.commit()
    refreshed_response = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    )
    assert refreshed_response.status_code == 200
    refreshed_short_text = next(
        profile
        for profile in refreshed_response.json()["data"]["profiles"]
        if profile["profile_id"] == TEXT_MODEL_SOURCE_PROFILE_ID
    )
    assert refreshed_short_text["candidate_instance_ids"] == ["openai-wp-ai-connector-test"]
    assert refreshed_short_text["timeout_ms"] == 12000
    assert refreshed_short_text["max_retries"] == 1
    assert refreshed_short_text["note"] == "short-text canary"
    assert refreshed_short_text["revision"] == updated["revision"]

    run_response = _execute(
        client,
        _payload(),
        idempotency_key="wp-ai-routing-admin-run-after-save",
    )

    assert run_response.status_code == 200
    with get_session(database_url) as session:
        run = session.execute(
            select(RunRecord).where(RunRecord.run_id == run_response.json()["data"]["run_id"])
        ).scalar_one()
        assert run.profile_id == TEXT_RUNTIME_PROFILE_ID
        assert run.policy_json["timeout_ms"] == 45000
        assert run.policy_json["max_retries"] == 0
        assert run.policy_json["routing_intent"] == "content.text_runtime"
        assert run.policy_json["managed_surface"] == "hosted_runtime_profiles"
        assert run.policy_json["platform_kind"] == "wordpress"
        assert run.policy_json["connector_id"] == "wordpress_ai_connector"
        assert run.policy_json["operation_contract_version"] == ("wordpress_operation.v1")
        routing_profile = session.get(
            RoutingProfile,
            TEXT_MODEL_SOURCE_PROFILE_ID,
        )
        assert routing_profile is not None
        default_policy = routing_profile.default_policy_json
        assert isinstance(default_policy, dict)
        assert default_policy["operator_note"] == "short-text canary"
        assert default_policy["operation_contract_version"] == ("wordpress_operation.v1")
        routing_binding = session.get(
            RoutingBinding,
            TEXT_MODEL_SOURCE_PROFILE_ID,
        )
        assert routing_binding is not None
        selection_policy = routing_binding.selection_policy_json
        assert isinstance(selection_policy, dict)
        assert selection_policy["strategy"] == "ordered"
        assert selection_policy["managed_surface"] == "hosted_runtime_profiles"
        assert selection_policy["platform_kind"] == "wordpress"
        assert selection_policy["connector_id"] == "wordpress_ai_connector"
        assert selection_policy["operation_contract_version"] == ("wordpress_operation.v1")
        assert selection_policy["operator_note"] == "short-text canary"
        audit_event = session.execute(
            select(ServiceAuditEvent).where(
                ServiceAuditEvent.event_kind == "runtime_profiles.update"
            )
        ).scalar_one()
        assert audit_event.scope_kind == "runtime_profile_catalog"
        assert audit_event.scope_id == "wordpress_ai_connector"
        audit_payload = audit_event.payload_json
        assert isinstance(audit_payload, dict)
        assert audit_payload["contract_version"] == "cloud-hosted-runtime-profiles.v1"
        assert audit_payload["platform_kind"] == "wordpress"
        assert audit_payload["connector_id"] == "wordpress_ai_connector"
        assert audit_payload["operation_contract_version"] == ("wordpress_operation.v1")


@pytest.mark.parametrize("surface", ["routing", "admin"])
def test_text_chain_shares_connection_reads_and_requires_exact_evidence(
    tmp_path: Path,
    surface: str,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    profile_id = TEXT_MODEL_SOURCE_PROFILE_ID
    primary = "openai-wp-ai-connector-test"
    backup = "zz-openai-wp-ai-connector-fallback-test"
    with get_session(database_url) as session:
        binding = session.get(RoutingBinding, profile_id)
        assert binding is not None
        binding.candidate_instance_ids = [primary, backup]
        for row in session.scalars(
            select(CatalogCapabilityEvidence).where(
                CatalogCapabilityEvidence.capability == "text",
                CatalogCapabilityEvidence.instance_id.in_([primary, backup]),
            )
        ):
            row.checked_at = datetime.now(UTC) - timedelta(hours=1)
            if row.instance_id == primary:
                row.state = "failed"
        # A newer result for another route must neither qualify primary nor hide valid backup.
        for key, state in ((primary, "verified"), (backup, "failed")):
            session.add(
                CatalogCapabilityEvidence(
                    instance_id=key,
                    capability="text",
                    state=state,
                    route_fingerprint="other-route",
                    source="fixture",
                    revision="other",
                    checked_at=datetime.now(UTC),
                )
            )
        session.commit()

    engine = get_engine(database_url)
    statements: list[str] = []

    def capture(conn: object, cursor: object, statement: str, *args: object) -> None:
        statements.append(statement.lower())

    event.listen(engine, "before_cursor_execute", capture)
    try:
        if surface == "routing":
            route = RoutingService(database_url).resolve(
                profile_id=profile_id,
                execution_kind="text",
            )
            assert [item.instance_id for item in route.candidates] == [backup]
            assert route.configured_candidate_ids == (primary, backup)
        else:
            response = client.get(
                "/internal/admin/v1/runtime-profiles",
                headers=build_internal_headers(),
            )
            assert response.status_code == 200
            data = response.json()["data"]
            text = next(item for item in data["profiles"] if item["profile_id"] == profile_id)
            assert text["candidate_instance_ids"] == [backup]
            assert text["blocked_candidates"][0]["reason"] == "capability_unverified"
            for item in data["available_instances"]["text"]:
                if item["instance_id"] in (primary, backup):
                    assert "text" not in item["capability_evidence"]
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert provider.requests == []
    counts = [
        sum(f"from {table}" in sql for sql in statements)
        for table in (
            "provider_connections",
            "catalog_capability_evidence",
            "routing_profiles",
            "routing_bindings",
        )
    ]
    assert counts == [1, 1 if surface == "routing" else 2, 1, 1]


def test_admin_runtime_profiles_hides_evidence_for_a_changed_route(tmp_path: Path) -> None:
    database_url, client, _ = _build_client(tmp_path)
    with get_session(database_url) as session:
        evidence = session.scalar(
            select(CatalogCapabilityEvidence).where(
                CatalogCapabilityEvidence.instance_id == "openai-wp-ai-image-test",
                CatalogCapabilityEvidence.capability == "image_generation",
            )
        )
        assert evidence is not None
        evidence.route_fingerprint = "stale-route"
        session.commit()

    response = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    )

    assert response.status_code == 200
    image_instance = response.json()["data"]["available_instances"]["image_generation"][0]
    assert "image_generation" not in image_instance["capability_evidence"]


@pytest.mark.parametrize("method", ["put", "patch"])
def test_admin_runtime_profiles_rejects_expired_capability_evidence(
    tmp_path: Path, method: str
) -> None:
    database_url, client, _ = _build_client(tmp_path)
    with get_session(database_url) as session:
        evidence = session.scalar(
            select(CatalogCapabilityEvidence).where(
                CatalogCapabilityEvidence.instance_id == "openai-wp-ai-image-test",
                CatalogCapabilityEvidence.capability == "image_generation",
            )
        )
        assert evidence is not None
        evidence.checked_at = datetime.now(UTC) - timedelta(days=31)
        session.commit()

    projection_response = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    )
    assert projection_response.status_code == 200
    projection = projection_response.json()["data"]
    image_instance = projection["available_instances"]["image_generation"][0]
    assert "image_generation" not in image_instance["capability_evidence"]

    response = getattr(client, method)(
        "/internal/admin/v1/runtime-profiles",
        headers=merge_json_headers(
            build_internal_headers(idempotency_key="runtime-profiles-expired-evidence")
        ),
        json={
            "contract_version": "cloud-hosted-runtime-profiles.v1",
            "platform_kind": "wordpress",
            "connector_id": "wordpress_ai_connector",
            "operation_contract_version": "wordpress_operation.v1",
            "profiles": _runtime_profile_replacement_from_projection(projection["profiles"]),
        },
    )

    assert response.status_code == 400
    assert "requires current verified image_generation evidence" in response.json()["message"]


def test_admin_runtime_profiles_keeps_fresh_failed_evidence_visible(tmp_path: Path) -> None:
    database_url, client, _ = _build_client(tmp_path)
    with get_session(database_url) as session:
        evidence = session.scalar(
            select(CatalogCapabilityEvidence).where(
                CatalogCapabilityEvidence.instance_id == "openai-wp-ai-image-test",
                CatalogCapabilityEvidence.capability == "image_generation",
            )
        )
        assert evidence is not None
        evidence.state = "verification_failed"
        evidence.error_code = "capability_probe.timeout"
        session.commit()

    response = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    )

    assert response.status_code == 200
    image_instance = response.json()["data"]["available_instances"]["image_generation"][0]
    assert image_instance["capability_evidence"]["image_generation"] == {
        "state": "verification_failed",
        "source": "test_probe",
        "revision": "test-2026-08-26",
        "checked_at": image_instance["capability_evidence"]["image_generation"]["checked_at"],
        "error_code": "capability_probe.timeout",
    }


def test_audio_probe_rejected_before_provider_dispatch(tmp_path: Path) -> None:
    _, client, provider = _build_client(tmp_path)
    response = client.post(
        "/internal/admin/v1/runtime-profiles/capability-probe",
        headers=merge_json_headers(build_internal_headers(idempotency_key="retired-audio-probe")),
        json={"capability": "audio_generation", "instance_id": "openai-wp-ai-connector-test"},
    )
    assert response.status_code == 422, response.text
    assert provider.requests == []


def test_capability_probe_records_metadata_only_audit_event(tmp_path: Path) -> None:
    database_url, client, provider = _build_client(tmp_path)
    response = client.post(
        "/internal/admin/v1/runtime-profiles/capability-probe",
        headers=merge_json_headers(
            build_internal_headers(idempotency_key="capability-probe-audit-001")
        ),
        json={
            "capability": "vision",
            "instance_id": "openai-wp-ai-vision-test",
        },
    )

    assert response.status_code == 200
    assert response.json()["data"]["state"] == "verified"
    assert response.json()["data"]["cache_hit"] is True
    assert provider.requests == []
    with get_session(database_url) as session:
        event = session.scalar(
            select(ServiceAuditEvent).where(
                ServiceAuditEvent.event_kind == "runtime_profile.capability_probe",
                ServiceAuditEvent.scope_id == "openai-wp-ai-vision-test",
            )
        )
        assert event is not None
        assert event.payload_json == {
            "capability": "vision",
            "state": "verified",
            "route_fingerprint": event.payload_json["route_fingerprint"],
            "error_code": "",
            "provider_payload_retained": False,
        }


def test_text_model_probe_records_text_evidence_without_changing_bindings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url, client, provider = _build_client(tmp_path, qualify_text=False)
    calls = []

    def qualify(**kwargs: Any) -> CapabilityProbeResult:
        calls.append(kwargs)
        return CapabilityProbeResult(state="verified")

    monkeypatch.setattr("app.api.routes.service.probe_text_model", qualify)
    with get_session(database_url) as session:
        binding = session.get(RoutingBinding, "cloud.text-model-source")
        before = (binding.revision, list(binding.candidate_instance_ids))

    for index in range(2):
        response = client.post(
            "/internal/admin/v1/runtime-profiles/capability-probe",
            headers=merge_json_headers(
                build_internal_headers(idempotency_key=f"text-model-{index}")
            ),
            json={"capability": "text", "instance_id": "openai-wp-ai-vision-test"},
        )
        assert response.status_code == 200
        assert response.json()["data"]["state"] == "verified"
        assert response.json()["data"]["cache_hit"] is bool(index)

    assert len(calls) == 1
    assert calls[0]["provider"] is provider
    assert calls[0]["budget_database_url"] == database_url
    with get_session(database_url) as session:
        binding = session.get(RoutingBinding, "cloud.text-model-source")
        assert (binding.revision, list(binding.candidate_instance_ids)) == before
        evidence = session.scalar(
            select(CatalogCapabilityEvidence).where(
                CatalogCapabilityEvidence.instance_id == "openai-wp-ai-vision-test",
                CatalogCapabilityEvidence.capability == "text",
            )
        )
        assert evidence is not None
        assert evidence.state == "verified"


def _price_first_probe(database_url, client, provider, daily_limit=1, *, feature="text"):
    row = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    ).json()["data"]["available_instances"][feature][0]
    assert row["connection_id"] == "openai" and row["text_price_cny"]["status"] == "missing"
    price = client.put(
        "/internal/admin/v1/provider-connections/openai/text-price",
        headers=build_internal_headers(idempotency_key="first-price"),
        json={
            **{
                key: row[key]
                for key in (
                    "model_id",
                    "instance_id",
                    "endpoint_variant",
                    "expected_model_revision",
                    "expected_connection_updated_at",
                )
            },
            "unit": row["text_price_cny"]["unit"],
            "price_input": 2,
            "price_output": 8,
        },
    )
    assert price.status_code == 200, price.text
    assert not provider.requests
    with get_session(database_url) as session:
        session.add(
            ServiceSetting(
                setting_id="provider_account_spend_budget",
                setting_kind="runtime",
                enabled=True,
                status="ready",
                config_json={
                    "providers": {
                        "openai": {
                            "daily_cny": daily_limit,
                            "monthly_cny": 1,
                        }
                    }
                },
            )
        )
        session.commit()


@pytest.mark.parametrize("feature", ["text", "vision"])
def test_rebind_same_price_after_endpoint_change_requires_explicit_input(
    tmp_path: Path,
    feature: str,
) -> None:
    url, client, provider = _build_client(tmp_path, qualify_text=False)
    _price_first_probe(url, client, provider, feature=feature)
    with get_session(url) as session:
        session.get_one(ProviderConnection, "openai").base_url = "https://changed.test/v1"
        session.commit()
    row = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    ).json()["data"]["available_instances"][feature][0]
    view = row["text_price_cny"]
    assert view["status"] == "invalid" and view["is_free"] is None
    assert set(view["rates"].values()) == {None}
    response = client.put(
        "/internal/admin/v1/provider-connections/openai/text-price",
        headers=build_internal_headers(idempotency_key="rebind-price"),
        json={
            **{
                key: row[key]
                for key in (
                    "model_id",
                    "instance_id",
                    "endpoint_variant",
                    "expected_model_revision",
                    "expected_connection_updated_at",
                )
            },
            "unit": view["unit"],
            "price_input": 2,
            "price_output": 8,
        },
    )
    assert response.status_code == 200 and not provider.requests
    assert response.json()["data"]["revision"] != row["expected_model_revision"]


@pytest.mark.parametrize(
    "fault",
    [
        "missing-price",
        "wrong-model",
        "missing-model",
        "missing-usage",
        "timeout",
        "length",
        "tool_calls",
    ],
)
def test_probe_does_not_release_unknown_cost_or_accept_wrong_results(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    url, client, provider = _build_client(tmp_path, qualify_text=False)
    with get_session(url) as session:
        session.query(CatalogCapabilityEvidence).filter(
            CatalogCapabilityEvidence.instance_id == "openai-wp-ai-connector-test",
            CatalogCapabilityEvidence.capability == "vision",
        ).delete(synchronize_session=False)
        session.commit()
    if fault != "missing-price":
        _price_first_probe(url, client, provider, daily_limit=0.005)
    sent = []

    def execute(request):
        sent.append(request)
        if fault == "timeout":
            raise ProviderExecutionError("provider.timeout", "timeout")
        return ProviderExecutionResult(
            output={
                "output_text": "ready",
                "reported_model_id": (
                    None
                    if fault == "missing-model"
                    else "other"
                    if fault == "wrong-model"
                    else request.model_id
                ),
            },
            latency_ms=1,
            tokens_in=7,
            tokens_out=4,
            cost=0,
            finish_reason=fault if fault in {"length", "tool_calls"} else "stop",
        )

    monkeypatch.setattr(provider, "execute", execute)
    response = client.post(
        "/internal/admin/v1/runtime-profiles/capability-probe",
        headers=build_internal_headers(idempotency_key="probe-fault"),
        json={"capability": "text", "instance_id": "openai-wp-ai-connector-test"},
    )
    assert response.status_code == 400
    assert len(sent) == (0 if fault == "missing-price" else 1)
    if fault == "missing-usage":
        assert response.json()["error_code"] == "provider.budget_exceeded"
    if fault in {"missing-model", "wrong-model"}:
        assert response.json()["error_code"] == "model_test.model_mismatch"
    if fault in {"tool_calls", "length"}:
        assert response.json()["error_code"] == "capability_probe.incomplete"
    with get_session(url) as session:
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2 * len(sent)
        for claim in claims:
            counter = session.get_one(ProviderBudgetCounter, claim.scope_key)
            assert claim.unit == "CNY" and claim.actual_cost is None
            assert counter.reserved_cost == claim.reserved_cost > 0


@pytest.mark.parametrize("daily_limit", [0.0042, 1.0], ids=["stops-mid-probe", "passes-and-caches"])
def test_text_model_probe_budgets_each_dispatched_request(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    daily_limit: float,
) -> None:
    database_url, client, provider = _build_client(tmp_path, qualify_text=False)
    _price_first_probe(database_url, client, provider, daily_limit)
    sent: list[ProviderExecutionRequest] = []

    def execute(request: ProviderExecutionRequest) -> ProviderExecutionResult:
        with get_session(database_url) as session:
            claims = list(
                session.scalars(
                    select(ProviderBudgetClaim).where(
                        ProviderBudgetClaim.run_id == request.run_id,
                    )
                )
            )
            assert {claim.period_kind for claim in claims} == {"day", "month"}
            assert {(claim.account_id, claim.provider_id, claim.status) for claim in claims} == {
                (None, "openai", "claimed"),
            }
        output = ["ready", '{"status":"ready"}'][len(sent)]
        sent.append(request)
        return ProviderExecutionResult(
            output={"output_text": output, "reported_model_id": request.model_id},
            latency_ms=1,
            tokens_in=7,
            tokens_out=4,
            cost=0,
            reported_usage=NormalizedProviderUsage(
                total_input_tokens=7,
                output_tokens=4,
                uncached_input_tokens=7,
                cache_read_tokens=0,
                cache_write_tokens=0,
            ),
        )

    monkeypatch.setattr(provider, "execute", execute)

    def probe(key: str):
        return client.post(
            "/internal/admin/v1/runtime-profiles/capability-probe",
            headers=merge_json_headers(build_internal_headers(idempotency_key=key)),
            json={"capability": "text", "instance_id": "openai-wp-ai-connector-test"},
        )

    response = probe("probe-budget-initial")
    if daily_limit == 1:
        assert response.status_code == 200 and response.json()["data"]["cache_hit"] is False
        cached = probe("probe-budget-cached")
        assert cached.status_code == 200 and cached.json()["data"]["cache_hit"] is True
        expected_kinds = ["text", "text"]
    else:
        assert response.status_code == 400
        assert response.json()["error_code"] == "provider.budget_exceeded"
        expected_kinds = ["text"]
    assert [request.execution_kind for request in sent] == expected_kinds
    run_ids = {request.run_id for request in sent}
    assert len(run_ids) == len(expected_kinds)
    with get_session(database_url) as session:
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2 * len(sent) and {claim.run_id for claim in claims} == run_ids
        assert {(claim.status, claim.actual_cost) for claim in claims} == {("reconciled", 0.000046)}
        assert not list(session.scalars(select(RunRecord)))
        assert not list(session.scalars(select(ProviderCallRecord)))


def test_text_and_vision_use_independent_candidate_sources(tmp_path: Path) -> None:
    database_url, client, provider = _build_client(tmp_path, qualify_text=False)
    routing = RoutingService(database_url)
    path = "/internal/admin/v1/runtime-profiles"

    # Text and vision are qualified independently and saved to independent bindings.
    seed_verified_text_model_evidence(database_url, capability="text")
    seed_verified_text_model_evidence(database_url, capability="vision")
    source = TEXT_MODEL_SOURCE_PROFILE_ID
    text_instance = "openai-wp-ai-connector-test"
    vision_instance = "openai-wp-ai-vision-test"
    response = _patch_runtime_profiles(
        client,
        "independent-runtime-sources",
        [
            {"profile_id": source, "candidate_instance_ids": [text_instance]},
            {"profile_id": VISION_RUNTIME_PROFILE_ID, "candidate_instance_ids": [vision_instance]},
        ],
    )
    assert response.status_code == 200, response.text
    assert not provider.requests

    text = routing.resolve(profile_id=TEXT_RUNTIME_PROFILE_ID, execution_kind="text")
    vision = routing.resolve(profile_id=VISION_RUNTIME_PROFILE_ID, execution_kind="vision")
    assert [candidate.instance_id for candidate in text.candidates] == [text_instance]
    assert [candidate.instance_id for candidate in vision.candidates] == [vision_instance]
    assert text.selected_candidate.instance_id != vision.selected_candidate.instance_id

    projection = client.get(path, headers=build_internal_headers()).json()["data"]
    profiles = {item["profile_id"]: item for item in projection["profiles"]}
    assert profiles[source]["candidate_instance_ids"] == [text_instance]
    assert profiles[VISION_RUNTIME_PROFILE_ID]["candidate_instance_ids"] == [vision_instance]


@pytest.mark.parametrize("error_code", ["provider.invalid_request", None])
def test_failed_capability_probe_returns_valid_error_envelope(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error_code: str | None,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    with get_session(database_url) as session:
        evidence = session.scalar(
            select(CatalogCapabilityEvidence).where(
                CatalogCapabilityEvidence.instance_id == "openai-wp-ai-image-test",
                CatalogCapabilityEvidence.capability == "image_generation",
            )
        )
        assert evidence is not None
        evidence.checked_at = datetime.now(UTC) - timedelta(days=31)
        session.commit()

    calls = []

    def failed_probe(**kwargs: Any) -> CapabilityProbeResult:
        calls.append(kwargs)
        return CapabilityProbeResult(state="verification_failed", error_code=error_code)

    monkeypatch.setattr("app.api.routes.service.probe_image_generation", failed_probe)
    response = client.post(
        "/internal/admin/v1/runtime-profiles/capability-probe",
        headers=merge_json_headers(build_internal_headers(idempotency_key="failed-probe-envelope")),
        json={"capability": "image_generation", "instance_id": "openai-wp-ai-image-test"},
    )
    assert response.status_code == 400
    body = response.json()
    assert body["status"] == "error"
    assert body["error_code"] == (error_code or "capability_probe.verification_failed")
    assert body["data"]["state"] == "verification_failed"
    assert body["data"]["error_code"] == error_code
    assert len(calls) == 1
    assert provider.requests == []
    with get_session(database_url) as session:
        evidence = session.scalar(
            select(CatalogCapabilityEvidence).where(
                CatalogCapabilityEvidence.instance_id == "openai-wp-ai-image-test",
                CatalogCapabilityEvidence.capability == "image_generation",
            )
        )
        assert evidence is not None
        assert evidence.state == "verification_failed"
        assert evidence.error_code == error_code


def test_runtime_image_probe_requires_exact_host_approval_before_fetch_and_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    instance_id = "openai-wp-ai-image-test"
    host = "images.provider.example"
    source_url = f"https://{host}/image.png?signature=private-fixture"
    probe_path = "/internal/admin/v1/runtime-profiles/capability-probe"
    with get_session(database_url) as session:
        connection = session.get(ProviderConnection, "openai")
        assert connection is not None
        connection.config_json = {**connection.config_json, "image_response_format": ""}
        evidence = session.scalar(
            select(CatalogCapabilityEvidence).where(
                CatalogCapabilityEvidence.instance_id == instance_id,
            )
        )
        assert evidence is not None
        session.delete(evidence)
        session.commit()

    bind_fixture_provider_route(database_url, provider)
    provider.image_output_hosts = ()
    _price_image(database_url, client, price=0.125)
    fetched = []
    requests = []
    invalid_image = False

    def execute(request: ProviderExecutionRequest) -> ProviderExecutionResult:
        requests.append(request)
        assert request.input_payload == {"prompt": "A simple solid blue square.", "n": 1}
        _assert_image_probe_claims(database_url, request.run_id, "claimed", None)
        return ProviderExecutionResult(
            output={"model_id": request.model_id},
            latency_ms=1,
            tokens_in=0,
            tokens_out=0,
            cost=0,
            image_model_evidence=None if invalid_image else "reported",
            media_candidates=(
                ProviderMediaCandidate(
                    index=1,
                    source_url=source_url,
                    image_output_hosts=provider.image_output_hosts,
                ),
            ),
        )

    def fetch(url: str, *, allowed_hosts: tuple[str, ...], **kwargs: Any) -> ProviderFetchedImage:
        _validate_provider_url(url, allowed_hosts=allowed_hosts)
        fetched.append(url)
        stream = io.BytesIO()
        Image.new("RGB", (16, 16)).save(stream, format="PNG")
        stream.seek(0)
        return ProviderFetchedImage(stream, stream.getbuffer().nbytes, "image/png")

    monkeypatch.setattr(provider, "provider_connection_id", "openai", raising=False)
    monkeypatch.setattr(provider, "execute", execute)
    monkeypatch.setattr("app.domain.model_capabilities.probes.fetch_provider_image_url", fetch)

    def probe(key: str):
        return client.post(
            probe_path,
            headers=build_internal_headers(idempotency_key=key),
            json={
                "capability": "image_generation",
                "instance_id": instance_id,
            },
        )

    pending = probe("image-probe-pending")
    assert pending.status_code == 409, pending.text
    assert "private-fixture" not in pending.text
    repair = pending.json()["data"]["image_host_repair"]
    assert repair == {
        "status": "pending",
        "instance_id": instance_id,
        "connection_id": "openai",
        "detected_host": host,
        "probe_id": repair["probe_id"],
    }
    assert pending.json()["data"]["routing_eligible"] is False
    assert fetched == []

    def projected_repair():
        response = client.get(
            "/internal/admin/v1/runtime-profiles",
            headers=build_internal_headers(),
        )
        instances = response.json()["data"]["available_instances"]["image_generation"]
        selected = next(item for item in instances if item["instance_id"] == instance_id)
        return selected.get("image_host_repair")

    assert projected_repair() == repair
    rejected = client.post(
        "/internal/admin/v1/provider-connections/openai/approve-image-host",
        headers=build_internal_headers(idempotency_key="image-probe-stale-approval"),
        json={"evidence_probe_id": "old-probe-id"},
    )
    assert rejected.status_code == 409, rejected.text
    assert projected_repair() == repair
    approved = client.post(
        "/internal/admin/v1/provider-connections/openai/approve-image-host",
        headers=build_internal_headers(idempotency_key="image-probe-approve"),
        json={"evidence_probe_id": repair["probe_id"]},
    )
    assert approved.status_code == 200, approved.text
    assert not approved.json()["data"]["connection"]["config"].get("image_response_format")
    assert projected_repair() == {**repair, "status": "approved"}
    assert len(requests) == 1 and fetched == []
    _assert_image_probe_claims(database_url, requests[0].run_id, "reconciled", 0.125)
    previous = provider.connection_route.image_identity
    bind_fixture_provider_route(database_url, provider)
    provider.image_output_hosts = (host,)
    if previous != provider.connection_route.image_identity:
        _price_image(database_url, client, price=0.125, budget=False)
    invalid_image = True
    failed = probe("image-probe-failed-retry")
    assert failed.status_code == 400, failed.text
    assert failed.json()["error_code"] == "capability_probe.image_invalid"
    assert failed.json()["data"]["routing_eligible"] is False
    assert projected_repair() == {**repair, "status": "approved"}
    assert len(requests) == 2 and not fetched
    _assert_image_probe_claims(database_url, requests[1].run_id, "reconciled", None)
    invalid_image = False
    verified = probe("image-probe-retry")
    assert verified.status_code == 200, verified.text
    assert verified.json()["data"]["routing_eligible"] is True
    assert projected_repair() is None
    assert fetched == [source_url]
    assert [request.instance_id for request in requests] == [instance_id] * 3
    _assert_image_probe_claims(database_url, requests[2].run_id, "reconciled", 0.125)


@pytest.mark.parametrize(
    ("profile_id", "endpoint_variant", "compatible"),
    [
        ("wp-ai.image-editing", "image_generations", False),
        ("wp-ai.image-editing", "image_edits", True),
        ("wp-ai.image-generation", "image_edits", False),
        ("wp-ai.image-generation", "image_generations", True),
    ],
)
def test_image_profile_projection_and_save_require_compatible_endpoint(
    tmp_path: Path,
    profile_id: str,
    endpoint_variant: str,
    compatible: bool,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    instance_id = "openai-wp-ai-image-test"
    with get_session(database_url) as session:
        instance = session.get(CatalogInstance, instance_id)
        assert instance is not None
        instance.endpoint_variant = endpoint_variant
        evidence = session.scalar(
            select(CatalogCapabilityEvidence).where(
                CatalogCapabilityEvidence.instance_id == instance_id,
                CatalogCapabilityEvidence.capability == "image_generation",
            )
        )
        assert evidence is not None
        evidence.route_fingerprint = image_generation_probe_fingerprint(
            provider_connection_id=provider.connection_route.identity_for(
                instance, "image_generation"
            ),
            model_id=instance.model_id,
            endpoint_variant=endpoint_variant,
        )
        binding = session.get(RoutingBinding, profile_id)
        assert binding is not None
        binding.candidate_instance_ids = [instance_id]
        session.commit()

    projection = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    ).json()["data"]
    profile = next(item for item in projection["profiles"] if item["profile_id"] == profile_id)
    assert profile["candidate_instance_ids"] == ([instance_id] if compatible else [])
    payload = _runtime_profile_replacement_from_projection([profile])
    payload[0]["candidate_instance_ids"] = [instance_id]
    response = _patch_runtime_profiles(client, "image-endpoint-save", payload)
    assert response.status_code == (200 if compatible else 400), response.text
    if not compatible:
        assert "cannot use endpoint" in response.json()["message"]
    assert provider.requests == []


def test_capability_probe_refreshes_expired_evidence(tmp_path: Path) -> None:
    database_url, client, provider = _build_client(tmp_path)
    with get_session(database_url) as session:
        evidence = session.scalar(
            select(CatalogCapabilityEvidence).where(
                CatalogCapabilityEvidence.instance_id == "openai-wp-ai-vision-test",
                CatalogCapabilityEvidence.capability == "vision",
            )
        )
        assert evidence is not None
        evidence.checked_at = datetime.now(UTC) - timedelta(days=31)
        session.commit()

    response = client.post(
        "/internal/admin/v1/runtime-profiles/capability-probe",
        headers=merge_json_headers(
            build_internal_headers(idempotency_key="capability-probe-refresh-001")
        ),
        json={
            "capability": "vision",
            "instance_id": "openai-wp-ai-vision-test",
        },
    )

    assert response.status_code == 200
    assert response.json()["data"]["cache_hit"] is False
    assert len(provider.requests) == 2


@pytest.mark.parametrize("capability", ["text", "vision"])
@pytest.mark.parametrize(
    "fault", ["base_url", "connection_route", "provider_connection_id", "duplicate"]
)
def test_probe_requires_exact_adapter_before_dispatch(tmp_path: Path, capability, fault):
    url, client, provider = _build_client(tmp_path, qualify_text=False)
    if fault == "duplicate":
        with get_session(url) as session:
            row = session.get_one(ProviderConnection, "openai")
            session.add(
                ProviderConnection(
                    connection_id="other",
                    provider_type=row.provider_type,
                    config_json=row.config_json,
                    source_role=row.source_role,
                    display_name="duplicate",
                    enabled=True,
                    base_url=row.base_url,
                    status="ready",
                )
            )
            session.commit()
    else:
        setattr(provider, fault, "other")
    response = client.post(
        "/internal/admin/v1/runtime-profiles/capability-probe",
        headers=build_internal_headers(idempotency_key="adapter-mismatch"),
        json={"capability": capability, "instance_id": "openai-wp-ai-connector-test"},
    )
    assert response.status_code == 409
    assert not provider.requests
    with get_session(url) as session:
        assert session.scalar(select(ProviderBudgetClaim)) is None


def test_aliased_connection_probe_and_runtime_share_route_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    with get_session(database_url) as session:
        connection = session.get(ProviderConnection, "openai")
        assert connection is not None
        connection.connection_id = "openai_local"
        session.add(
            ProviderConnection(
                connection_id="aaa_diagnostic",
                provider_type=connection.provider_type,
                config_json=connection.config_json,
                source_role="diagnostic_source",
                display_name="Diagnostic",
                enabled=True,
                base_url="https://diagnostic.invalid",
            )
        )
        session.commit()

    provider.provider_connection_id = "openai_local"
    bind_fixture_provider_route(database_url, provider, connection_id="openai_local")
    calls = []

    def qualify(**kwargs: Any) -> CapabilityProbeResult:
        calls.append(kwargs["instance_id"])
        return CapabilityProbeResult(state="verified")

    monkeypatch.setattr("app.api.routes.service.probe_text_model", qualify)
    routing = RoutingService(database_url)
    with pytest.raises(RoutingNoCandidatesError):
        routing.resolve(profile_id=VISION_RUNTIME_PROFILE_ID, execution_kind="vision")

    def probe(key: str) -> dict[str, Any]:
        response = client.post(
            "/internal/admin/v1/runtime-profiles/capability-probe",
            headers=merge_json_headers(build_internal_headers(idempotency_key=key)),
            json={"capability": "text", "instance_id": "openai-wp-ai-connector-test"},
        )
        assert response.status_code == 200
        return response.json()["data"]

    first = probe("aliased-vision-first")
    with pytest.raises(RoutingNoCandidatesError):
        routing.resolve(profile_id=VISION_RUNTIME_PROFILE_ID, execution_kind="vision")
    seed_verified_text_model_evidence(database_url, capability="vision")
    assert first["cache_hit"] is False
    assert len(calls) == 1
    assert (
        routing.resolve(
            profile_id=VISION_RUNTIME_PROFILE_ID, execution_kind="vision"
        ).selected_candidate.instance_id
        == "openai-wp-ai-vision-test"
    )
    # Catalog facts and a sibling's protocol do not change this model's request.
    with get_session(database_url) as session:
        connection = session.get(ProviderConnection, "openai_local")
        assert connection is not None
        connection.config_json = {
            **connection.config_json,
            "model_metadata_overrides": {
                "gpt-wp-ai-connector-test": {
                    "source": "operator",
                    "revision": "rates-v2",
                    "price_input": 0.15,
                    "endpoint_variant": "responses",
                },
                "gpt-wp-ai-connector-fallback-test": {
                    "source": "operator",
                    "revision": "v2",
                    "price_output": 0.5,
                    "endpoint_variant": "chat_completions",
                },
            },
        }
        session.commit()
    bind_fixture_provider_route(database_url, provider, connection_id="openai_local")
    assert routing.resolve(profile_id=VISION_RUNTIME_PROFILE_ID, execution_kind="vision").candidates
    assert probe("aliased-vision-cached")["cache_hit"] is True
    assert len(calls) == 1

    projection = client.get(
        "/internal/admin/v1/runtime-profiles", headers=build_internal_headers()
    ).json()["data"]
    instance = next(
        item
        for item in projection["available_instances"]["text"]
        if item["instance_id"] == "openai-wp-ai-connector-test"
    )
    assert instance["capability_evidence"].get("text")["state"] == "verified"
    profile = next(
        p for p in projection["profiles"] if p["profile_id"] == TEXT_MODEL_SOURCE_PROFILE_ID
    )
    payload = _runtime_profile_replacement_from_projection([profile])
    response = _patch_runtime_profiles(client, "aliased-save", payload)
    assert response.status_code == 200

    with get_session(database_url) as session:
        connection = session.get(ProviderConnection, "openai_local")
        assert connection is not None
        connection.base_url = "https://replacement.example.test/v1"
        session.commit()
    with pytest.raises(RoutingNoCandidatesError):
        routing.resolve(profile_id=VISION_RUNTIME_PROFILE_ID, execution_kind="vision")
    changed = client.get(
        "/internal/admin/v1/runtime-profiles", headers=build_internal_headers()
    ).json()["data"]
    instance = next(
        item
        for item in changed["available_instances"]["text"]
        if item["instance_id"] == "openai-wp-ai-connector-test"
    )
    assert instance["capability_evidence"].get("text") is None
    bind_fixture_provider_route(database_url, provider, connection_id="openai_local")
    refreshed = probe("aliased-vision-new-route")
    assert refreshed["cache_hit"] is False
    assert refreshed["route_fingerprint"] != first["route_fingerprint"]
    assert len(calls) == 2
    with pytest.raises(RoutingNoCandidatesError):
        routing.resolve(profile_id=VISION_RUNTIME_PROFILE_ID, execution_kind="vision")


def test_text_protocol_change_blocks_stale_catalog_before_probe(tmp_path: Path) -> None:
    database_url, client, provider = _build_client(tmp_path)
    with get_session(database_url) as session:
        connection = session.get(ProviderConnection, "openai")
        assert connection is not None
        connection.config_json = {
            **connection.config_json,
            "model_metadata_overrides": {
                "gpt-wp-ai-connector-test": {
                    "source": "operator",
                    "revision": "v2",
                    "endpoint_variant": "chat_completions",
                },
            },
        }
        session.commit()
    decision = RoutingService(database_url).resolve(
        profile_id=TEXT_RUNTIME_PROFILE_ID,
        execution_kind="text",
    )
    assert [c.instance_id for c in decision.candidates] == [
        "zz-openai-wp-ai-connector-fallback-test",
    ]
    projection = client.get(
        "/internal/admin/v1/runtime-profiles", headers=build_internal_headers()
    ).json()["data"]
    instance = next(
        item
        for item in projection["available_instances"]["text"]
        if item["instance_id"] == "openai-wp-ai-connector-test"
    )
    assert instance["capability_evidence"].get("text") is None
    response = client.post(
        "/internal/admin/v1/runtime-profiles/capability-probe",
        headers=merge_json_headers(build_internal_headers(idempotency_key="pending-protocol")),
        json={"capability": "text", "instance_id": "openai-wp-ai-connector-test"},
    )
    assert response.status_code == 409
    assert not provider.requests


def test_text_protocol_change_during_probe_discards_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url, client, _ = _build_client(tmp_path, qualify_text=False)

    def switch_protocol(**kwargs: Any) -> CapabilityProbeResult:
        with get_session(database_url) as session:
            connection = session.get(ProviderConnection, "openai")
            assert connection is not None
            connection.config_json = {
                **connection.config_json,
                "model_metadata_overrides": {
                    kwargs["model_id"]: {
                        "source": "operator",
                        "revision": "v2",
                        "endpoint_variant": "chat_completions",
                    },
                },
            }
            session.commit()
        return CapabilityProbeResult(state="verified")

    monkeypatch.setattr("app.api.routes.service.probe_text_model", switch_protocol)
    response = client.post(
        "/internal/admin/v1/runtime-profiles/capability-probe",
        headers=build_internal_headers(idempotency_key="protocol-changed-during-probe"),
        json={"capability": "text", "instance_id": "openai-wp-ai-connector-test"},
    )
    assert response.status_code == 409
    assert response.json()["error_code"] == "runtime_profiles.capability_probe_stale"
    with get_session(database_url) as session:
        assert (
            session.scalar(
                select(CatalogCapabilityEvidence).where(
                    CatalogCapabilityEvidence.capability == "text",
                )
            )
            is None
        )


def test_capability_probe_summary_aggregates_metadata_only_events(tmp_path: Path) -> None:
    database_url, client, _ = _build_client(tmp_path)
    now = datetime.now(UTC)
    with get_session(database_url) as session:
        session.add_all(
            [
                ServiceAuditEvent(
                    event_kind="runtime_profile.capability_probe",
                    outcome="succeeded",
                    scope_kind="runtime_profile",
                    scope_id="vision-instance",
                    actor_kind="internal",
                    payload_json={
                        "capability": "vision",
                        "state": "verified",
                        "route_fingerprint": "fp-v",
                        "error_code": "",
                        "provider_payload_retained": False,
                    },
                    created_at=now,
                ),
                ServiceAuditEvent(
                    event_kind="runtime_profile.capability_probe",
                    outcome="failed",
                    scope_kind="runtime_profile",
                    scope_id="embedding-instance",
                    actor_kind="internal",
                    payload_json={
                        "capability": "embedding",
                        "state": "verification_failed",
                        "route_fingerprint": "fp-e",
                        "error_code": "capability_probe.timeout",
                        "provider_payload_retained": False,
                    },
                    created_at=now,
                ),
            ]
        )
        session.commit()

    response = client.get(
        "/internal/admin/v1/runtime-profiles/capability-probes/summary?window_minutes=60",
        headers=build_internal_headers(),
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["totals"] == {
        "attempts": 2,
        "verified": 1,
        "failed": 1,
        "success_rate": 0.5,
    }
    assert {item["capability"] for item in data["by_capability"]} == {
        "vision",
        "embedding",
    }
    assert data["recent_failures"][0]["error_code"] == "capability_probe.timeout"


def test_admin_runtime_profiles_rejects_unknown_profile(tmp_path: Path) -> None:
    _, client, _ = _build_client(tmp_path)

    response = client.put(
        "/internal/admin/v1/runtime-profiles",
        headers=merge_json_headers(
            build_internal_headers(idempotency_key="wp-ai-routing-admin-save-unknown")
        ),
        json={
            "contract_version": "cloud-hosted-runtime-profiles.v1",
            "platform_kind": "wordpress",
            "connector_id": "wordpress_ai_connector",
            "operation_contract_version": "wordpress_operation.v1",
            "profiles": [
                {
                    "profile_id": "text.balanced",
                    "candidate_instance_ids": ["openai-wp-ai-connector-test"],
                    "timeout_ms": 12000,
                    "allow_fallback": True,
                    "max_retries": 0,
                }
            ],
        },
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == "runtime_profiles.invalid_profile"


def test_admin_runtime_profiles_rejects_incomplete_replacement(tmp_path: Path) -> None:
    _, client, _ = _build_client(tmp_path)
    get_response = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    )
    assert get_response.status_code == 200
    replacement_profiles = _runtime_profile_replacement_from_projection(
        get_response.json()["data"]["profiles"]
    )
    omitted = replacement_profiles.pop()

    response = client.put(
        "/internal/admin/v1/runtime-profiles",
        headers=merge_json_headers(
            build_internal_headers(idempotency_key="runtime-profiles-incomplete-replacement")
        ),
        json={
            "contract_version": "cloud-hosted-runtime-profiles.v1",
            "platform_kind": "wordpress",
            "connector_id": "wordpress_ai_connector",
            "operation_contract_version": "wordpress_operation.v1",
            "profiles": replacement_profiles,
        },
    )

    assert response.status_code == 400
    payload = response.json()
    assert payload["error_code"] == "runtime_profiles.invalid_profile"
    assert "must replace the complete catalog" in payload["message"]
    assert omitted["profile_id"] in payload["message"]


def test_admin_runtime_profiles_rejects_more_than_primary_and_fallback(
    tmp_path: Path,
) -> None:
    _, client, _ = _build_client(tmp_path)
    get_response = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    )
    assert get_response.status_code == 200
    replacement_profiles = _runtime_profile_replacement_from_projection(
        get_response.json()["data"]["profiles"]
    )
    short_text_profile = next(
        profile
        for profile in replacement_profiles
        if profile["profile_id"] == TEXT_MODEL_SOURCE_PROFILE_ID
    )
    short_text_profile["candidate_instance_ids"] = [
        "openai-wp-ai-connector-test",
        "zz-openai-wp-ai-connector-fallback-test",
        "third-candidate-must-be-rejected",
    ]

    response = client.put(
        "/internal/admin/v1/runtime-profiles",
        headers=merge_json_headers(
            build_internal_headers(idempotency_key="runtime-profiles-three-candidates")
        ),
        json={
            "contract_version": "cloud-hosted-runtime-profiles.v1",
            "platform_kind": "wordpress",
            "connector_id": "wordpress_ai_connector",
            "operation_contract_version": "wordpress_operation.v1",
            "profiles": replacement_profiles,
        },
    )

    assert response.status_code == 400
    payload = response.json()
    assert payload["error_code"] == "runtime_profiles.invalid_profile"
    assert "supports at most two candidate instances" in payload["message"]


@pytest.mark.parametrize(
    "payload_overrides",
    [
        {"contract_version": "cloud-hosted-runtime-profiles.v2"},
        {"platform_kind": "typecho"},
        {"connector_id": "npcink-cloud-addon"},
        {"operation_contract_version": "wordpress_operation.v2"},
        {"unexpected_control_plane": True},
    ],
)
def test_admin_runtime_profiles_requires_frozen_platform_contract(
    tmp_path: Path,
    payload_overrides: dict[str, Any],
) -> None:
    _, client, _ = _build_client(tmp_path)
    payload: dict[str, Any] = {
        "contract_version": "cloud-hosted-runtime-profiles.v1",
        "platform_kind": "wordpress",
        "connector_id": "wordpress_ai_connector",
        "operation_contract_version": "wordpress_operation.v1",
        "profiles": [],
    }
    payload.update(payload_overrides)

    response = client.put(
        "/internal/admin/v1/runtime-profiles",
        headers=merge_json_headers(
            build_internal_headers(
                idempotency_key=(
                    f"runtime-profiles-invalid-platform-contract-{next(iter(payload_overrides))}"
                )
            )
        ),
        json=payload,
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "missing_field",
    ["contract_version", "operation_contract_version"],
)
def test_admin_runtime_profiles_requires_explicit_contract_versions(
    tmp_path: Path,
    missing_field: str,
) -> None:
    _, client, _ = _build_client(tmp_path)
    payload: dict[str, Any] = {
        "contract_version": "cloud-hosted-runtime-profiles.v1",
        "platform_kind": "wordpress",
        "connector_id": "wordpress_ai_connector",
        "operation_contract_version": "wordpress_operation.v1",
        "profiles": [],
    }
    payload.pop(missing_field)

    response = client.put(
        "/internal/admin/v1/runtime-profiles",
        headers=merge_json_headers(
            build_internal_headers(
                idempotency_key=f"runtime-profiles-missing-version-{missing_field}"
            )
        ),
        json=payload,
    )

    assert response.status_code == 422


def test_admin_runtime_profiles_rejects_execution_kind_mismatch(
    tmp_path: Path,
) -> None:
    _, client, _ = _build_client(tmp_path)

    response = client.put(
        "/internal/admin/v1/runtime-profiles",
        headers=merge_json_headers(
            build_internal_headers(idempotency_key="wp-ai-routing-admin-save-kind-mismatch")
        ),
        json={
            "contract_version": "cloud-hosted-runtime-profiles.v1",
            "platform_kind": "wordpress",
            "connector_id": "wordpress_ai_connector",
            "operation_contract_version": "wordpress_operation.v1",
            "profiles": [
                {
                    "profile_id": TEXT_MODEL_SOURCE_PROFILE_ID,
                    "candidate_instance_ids": ["openai-wp-ai-image-test"],
                    "timeout_ms": 12000,
                    "allow_fallback": True,
                    "max_retries": 0,
                }
            ],
        },
    )

    assert response.status_code == 400
    payload = response.json()
    assert payload["error_code"] == "runtime_profiles.invalid_profile"
    assert "may only use text instances" in payload["message"]


def test_admin_runtime_profiles_enforces_per_profile_timeout_limits(
    tmp_path: Path,
) -> None:
    _, client, _ = _build_client(tmp_path)
    get_response = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    )
    assert get_response.status_code == 200
    replacement_profiles = _runtime_profile_replacement_from_projection(
        get_response.json()["data"]["profiles"]
    )
    short_text_profile = next(
        profile
        for profile in replacement_profiles
        if profile["profile_id"] == TEXT_MODEL_SOURCE_PROFILE_ID
    )
    short_text_profile["timeout_ms"] = 60001

    short_text_response = client.put(
        "/internal/admin/v1/runtime-profiles",
        headers=merge_json_headers(
            build_internal_headers(idempotency_key="runtime-profiles-short-text-timeout-over-max")
        ),
        json={
            "contract_version": "cloud-hosted-runtime-profiles.v1",
            "platform_kind": "wordpress",
            "connector_id": "wordpress_ai_connector",
            "operation_contract_version": "wordpress_operation.v1",
            "profiles": replacement_profiles,
        },
    )

    assert short_text_response.status_code == 400
    payload = short_text_response.json()
    assert payload["error_code"] == "runtime_profiles.invalid_profile"
    assert "timeout_ms exceeds max 60000" in payload["message"]


def test_admin_runtime_profiles_matches_routing_readiness_for_projection_and_put(
    tmp_path: Path,
) -> None:
    database_url, client, _ = _build_client(tmp_path)
    with get_session(database_url) as session:
        unhealthy_instance = session.get(
            CatalogInstance,
            "openai-wp-ai-connector-test",
        )
        deprecated_model = session.get(
            CatalogModel,
            "gpt-wp-ai-connector-fallback-test",
        )
        degraded_instance = session.get(
            CatalogInstance,
            "openai-wp-ai-vision-test",
        )
        unknown_instance = session.get(
            CatalogInstance,
            "openai-wp-ai-image-test",
        )
        assert unhealthy_instance is not None
        assert deprecated_model is not None
        assert degraded_instance is not None
        assert unknown_instance is not None
        unhealthy_instance.health_status = "unhealthy"
        deprecated_model.is_deprecated = True
        degraded_instance.health_status = "degraded"
        unknown_instance.health_status = "unknown"
        session.commit()

    get_response = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    )

    assert get_response.status_code == 200
    data = get_response.json()["data"]
    available_instance_ids = {
        kind: {instance["instance_id"] for instance in instances}
        for kind, instances in data["available_instances"].items()
    }
    assert "openai-wp-ai-connector-test" not in available_instance_ids["text"]
    assert "zz-openai-wp-ai-connector-fallback-test" not in available_instance_ids["text"]
    assert "openai-wp-ai-vision-test" in available_instance_ids["vision"]
    assert "openai-wp-ai-image-test" in available_instance_ids["image_generation"]

    profiles_by_id = {profile["profile_id"]: profile for profile in data["profiles"]}
    assert profiles_by_id[TEXT_MODEL_SOURCE_PROFILE_ID]["candidate_instance_ids"] == []
    assert profiles_by_id[VISION_RUNTIME_PROFILE_ID]["candidate_instance_ids"] == [
        "openai-wp-ai-vision-test"
    ]
    assert profiles_by_id[WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID][
        "candidate_instance_ids"
    ] == ["openai-wp-ai-image-test"]

    eligible_replacement = _runtime_profile_replacement_from_projection(data["profiles"])
    eligible_response = client.put(
        "/internal/admin/v1/runtime-profiles",
        headers=merge_json_headers(
            build_internal_headers(idempotency_key="runtime-profiles-readiness-eligible")
        ),
        json={
            "contract_version": "cloud-hosted-runtime-profiles.v1",
            "platform_kind": "wordpress",
            "connector_id": "wordpress_ai_connector",
            "operation_contract_version": "wordpress_operation.v1",
            "profiles": eligible_replacement,
        },
    )
    assert eligible_response.status_code == 200

    invalid_candidates = (
        (
            TEXT_MODEL_SOURCE_PROFILE_ID,
            "openai-wp-ai-connector-test",
            "unhealthy",
        ),
        (
            TEXT_MODEL_SOURCE_PROFILE_ID,
            "zz-openai-wp-ai-connector-fallback-test",
            "deprecated",
        ),
    )
    for profile_id, instance_id, case in invalid_candidates:
        replacement = _runtime_profile_replacement_from_projection(
            eligible_response.json()["data"]["profiles"]
        )
        target_profile = next(
            profile for profile in replacement if profile["profile_id"] == profile_id
        )
        target_profile["candidate_instance_ids"] = [instance_id]
        response = client.put(
            "/internal/admin/v1/runtime-profiles",
            headers=merge_json_headers(
                build_internal_headers(idempotency_key=f"runtime-profiles-readiness-{case}")
            ),
            json={
                "contract_version": "cloud-hosted-runtime-profiles.v1",
                "platform_kind": "wordpress",
                "connector_id": "wordpress_ai_connector",
                "operation_contract_version": "wordpress_operation.v1",
                "profiles": replacement,
            },
        )
        assert response.status_code == 400
        payload = response.json()
        assert payload["error_code"] == "runtime_profiles.invalid_profile"
        assert "may only use routing-eligible" in payload["message"]


@pytest.mark.parametrize(
    "block_reason",
    [
        "unhealthy",
        "not_in_runtime_catalog",
        "not_enabled_for_execution",
        "incompatible_use",
    ],
)
def test_admin_runtime_profiles_displays_but_rejects_resaving_blocked_text_slot(
    tmp_path: Path,
    block_reason: str,
) -> None:
    database_url, client, _ = _build_client(tmp_path)
    profile_id = TEXT_MODEL_SOURCE_PROFILE_ID
    primary_id = "openai-wp-ai-connector-test"
    fallback_id = "zz-openai-wp-ai-connector-fallback-test"
    with get_session(database_url) as session:
        binding = session.get(RoutingBinding, profile_id)
        assert binding is not None
        binding.candidate_instance_ids = [primary_id, fallback_id]
        primary = session.get(CatalogInstance, primary_id)
        assert primary is not None
        if block_reason == "unhealthy":
            primary.health_status = "unhealthy"
        elif block_reason == "not_in_runtime_catalog":
            session.delete(primary)
        elif block_reason == "not_enabled_for_execution":
            connection = session.get(ProviderConnection, "openai")
            assert connection is not None
            config = dict(connection.config_json)
            config["model_ids"] = [
                model_id for model_id in config["model_ids"] if model_id != primary.model_id
            ]
            connection.config_json = config
        else:
            model = session.get(CatalogModel, primary.model_id)
            assert model is not None
            model.feature = "audio_generation"
        session.commit()

    url = "/internal/admin/v1/runtime-profiles"

    def read_profile(data):
        return next(item for item in data["profiles"] if item["profile_id"] == profile_id)

    projection = client.get(url, headers=build_internal_headers()).json()["data"]
    profile = read_profile(projection)
    assert profile["configured_candidate_instance_ids"] == [primary_id, fallback_id]
    assert profile["candidate_instance_ids"] == [fallback_id]
    assert profile["blocked_candidates"][0]["instance_id"] == primary_id
    assert profile["blocked_candidates"][0]["reason"] == block_reason
    selectable_ids = {row["instance_id"] for row in projection["available_instances"]["text"]}
    assert primary_id not in selectable_ids
    if block_reason == "not_in_runtime_catalog":
        assert any(
            row["model_id"] == "gpt-wp-ai-connector-test"
            and row["reason"] == "not_in_runtime_catalog"
            for row in projection["unavailable_models"]
        )

    def patch(candidate_ids, key):
        return _patch_runtime_profiles(
            client,
            key,
            [
                {
                    "profile_id": profile_id,
                    "candidate_instance_ids": candidate_ids,
                    "timeout_ms": 45000,
                    "allow_fallback": True,
                    "max_retries": 0,
                    "note": "Changed note only",
                }
            ],
        )

    response = patch([primary_id, fallback_id], "retain-blocked-slot")
    assert response.status_code == 400, response.json()
    invalid = patch([fallback_id, primary_id], "move-blocked-slot")
    assert invalid.status_code == 400
    assert read_profile(client.get(url, headers=build_internal_headers()).json()["data"])[
        "configured_candidate_instance_ids"
    ] == [primary_id, fallback_id]
    replaced = patch([fallback_id], "replace-blocked-slot")
    assert replaced.status_code == 200, replaced.json()
    assert not read_profile(replaced.json()["data"])["blocked_candidates"]
    assert patch([primary_id, fallback_id], "reselect-blocked-slot").status_code == 400


def test_admin_runtime_profiles_distinguishes_health_from_recovery_evidence(tmp_path: Path) -> None:
    database_url, client, _ = _build_client(tmp_path)
    instance_id = "openai-wp-ai-connector-test"
    now = datetime.now(UTC)

    def add_snapshot(reason: str, measured_at: datetime) -> None:
        with get_session(database_url) as session:
            session.add(
                HealthSnapshot(
                    provider_id="openai",
                    instance_id=instance_id,
                    status="healthy",
                    reason=reason,
                    measured_at=measured_at,
                )
            )
            session.commit()

    def read_instance():
        projection = client.get(
            "/internal/admin/v1/runtime-profiles",
            headers=build_internal_headers(),
        ).json()["data"]
        return next(
            row
            for row in projection["available_instances"]["text"]
            if row["instance_id"] == instance_id
        )

    add_snapshot(NO_RECENT_PROVIDER_CALLS_REASON, now - timedelta(minutes=1))
    unobserved = read_instance()
    assert unobserved["health_status"] == "healthy"  # Execution/readiness policy unchanged.
    assert unobserved["health_observation"] == "no_recent_calls"
    add_snapshot("recent calls=4; success_rate=1.0000", now)
    assert "health_observation" not in read_instance()


def test_admin_runtime_profiles_requires_enabled_provider_model(
    tmp_path: Path,
) -> None:
    database_url, client, _ = _build_client(tmp_path)
    with get_session(database_url) as session:
        row = session.get(ProviderConnection, "openai")
        assert row is not None
        config = dict(row.config_json or {})
        config["model_ids"] = [
            "gpt-wp-ai-connector-test",
        ]
        row.config_json = config
        session.commit()

    get_response = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    )

    assert get_response.status_code == 200
    data = get_response.json()["data"]
    assert data["available_instances"]["image_generation"] == []
    image_generation = next(
        profile
        for profile in data["profiles"]
        if profile["profile_id"] == WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID
    )
    assert image_generation["candidate_instance_ids"] == []
    assert image_generation["status"] == "needs_candidates"

    replacement_profiles = _runtime_profile_replacement_from_projection(data["profiles"])
    empty_chain_response = client.put(
        "/internal/admin/v1/runtime-profiles",
        headers=merge_json_headers(
            build_internal_headers(idempotency_key="runtime-profiles-empty-image-chain")
        ),
        json={
            "contract_version": "cloud-hosted-runtime-profiles.v1",
            "platform_kind": "wordpress",
            "connector_id": "wordpress_ai_connector",
            "operation_contract_version": "wordpress_operation.v1",
            "profiles": replacement_profiles,
        },
    )

    assert empty_chain_response.status_code == 200
    empty_chain_image = next(
        profile
        for profile in empty_chain_response.json()["data"]["profiles"]
        if profile["profile_id"] == WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID
    )
    assert empty_chain_image["candidate_instance_ids"] == []
    assert empty_chain_image["status"] == "needs_candidates"
    with get_session(database_url) as session:
        image_binding = session.get(
            RoutingBinding,
            WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID,
        )
        assert image_binding is not None
        assert image_binding.candidate_instance_ids == []

    response = client.put(
        "/internal/admin/v1/runtime-profiles",
        headers=merge_json_headers(
            build_internal_headers(idempotency_key="wp-ai-routing-admin-save-model-allowlist")
        ),
        json={
            "contract_version": "cloud-hosted-runtime-profiles.v1",
            "platform_kind": "wordpress",
            "connector_id": "wordpress_ai_connector",
            "operation_contract_version": "wordpress_operation.v1",
            "profiles": [
                {
                    "profile_id": WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID,
                    "candidate_instance_ids": ["openai-wp-ai-image-test"],
                    "timeout_ms": 90000,
                    "allow_fallback": True,
                    "max_retries": 0,
                }
            ],
        },
    )

    assert response.status_code == 400
    payload = response.json()
    assert payload["error_code"] == "runtime_profiles.invalid_profile"
    assert "may only use models enabled for provider openai" in payload["message"]


def test_single_text_primary_survives_refresh_and_fails_without_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    source = TEXT_MODEL_SOURCE_PROFILE_ID
    primary = "openai-wp-ai-connector-test"
    backup = "zz-openai-wp-ai-connector-fallback-test"
    for key, ids in (("dual-slot", [primary, backup]), ("single-primary", [primary])):
        saved = _patch_runtime_profiles(
            client,
            key,
            [
                {
                    "profile_id": source,
                    "candidate_instance_ids": ids,
                    "allow_fallback": len(ids) == 2,
                    "max_retries": 0,
                    "timeout_ms": 45000,
                }
            ],
        )
        assert saved.status_code == 200, saved.text

    CatalogService(database_url, providers={"openai": provider}).refresh_catalog()
    with get_session(database_url) as session:
        seed_text_pricing(session, WP_TEXT_FIXTURE_INSTANCES)
        session.commit()
    routing = RoutingService(database_url)
    for profile_id in TEXT_MODEL_PROFILE_IDS:
        kind = "vision" if profile_id == VISION_RUNTIME_PROFILE_ID else "text"
        route = routing.resolve(profile_id=profile_id, execution_kind=kind)
        assert route.configured_candidate_ids == (primary,)
        if profile_id == source:
            assert route.default_policy["allow_fallback"] is False
            assert route.default_policy["max_retries"] == 0

    def unavailable(request: ProviderExecutionRequest) -> ProviderExecutionResult:
        provider.requests.append(request)
        raise ProviderExecutionError(
            "provider.upstream_unavailable",
            "busy",
            retryable=True,
            usage_context={"upstream_http_status": 503},
        )

    monkeypatch.setattr(provider, "execute", unavailable)
    payload = _payload()
    payload["policy"]["allow_fallback"] = True
    result = _execute(client, payload, idempotency_key="single-primary-503").json()["data"]
    (request,) = provider.requests
    assert request.instance_id == primary and request.retry_count == 0
    with get_session(database_url) as session:
        run = session.get(RunRecord, result["run_id"])
        assert run is not None and run.status == "failed" and not run.fallback_used
        call = session.scalars(
            select(ProviderCallRecord).where(
                ProviderCallRecord.run_id == run.run_id,
            )
        ).one()
        assert call.instance_id == primary and call.retry_count == 0
        assert call.error_code == "provider.upstream_unavailable"


def test_admin_runtime_profile_patch_preserves_unrelated_failed_media(tmp_path: Path) -> None:
    database_url, client, _ = _build_client(tmp_path)
    with get_session(database_url) as session:
        binding = session.get(RoutingBinding, WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID)
        assert binding is not None
        binding.candidate_instance_ids = ["unavailable-image-instance"]
        binding.revision = "preserved-image-failure"
        session.commit()
    before = client.get(
        "/internal/admin/v1/runtime-profiles", headers=build_internal_headers()
    ).json()["data"]
    profiles = _runtime_profile_replacement_from_projection(before["profiles"])
    selected = next(item for item in profiles if item["profile_id"] == TEXT_RUNTIME_PROFILE_ID)
    selected["note"] = "text change only"
    selected["max_retries"] = 0
    response = _patch_runtime_profiles(client, "isolated-text-patch", [selected])
    assert response.status_code == 200, response.text
    after = response.json()["data"]["profiles"]
    reloaded = client.get(
        "/internal/admin/v1/runtime-profiles", headers=build_internal_headers()
    ).json()["data"]["profiles"]
    assert (
        next(item for item in reloaded if item["profile_id"] == selected["profile_id"])[
            "max_retries"
        ]
        == 0
    )
    for profile in before["profiles"]:
        current = next(item for item in after if item["profile_id"] == profile["profile_id"])
        if profile["profile_id"] != TEXT_RUNTIME_PROFILE_ID:
            assert current == profile
    assert (
        next(item for item in after if item["profile_id"] == TEXT_RUNTIME_PROFILE_ID)["note"]
        == "text change only"
    )


def test_text_only_evidence_allows_text_but_blocks_vision(
    tmp_path: Path,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    before = client.get(
        "/internal/admin/v1/runtime-profiles", headers=build_internal_headers()
    ).json()["data"]
    profiles = _runtime_profile_replacement_from_projection(before["profiles"])
    short_text = next(
        item for item in profiles if item["profile_id"] == TEXT_MODEL_SOURCE_PROFILE_ID
    )
    short_text["candidate_instance_ids"] = ["openai-wp-ai-vision-test"]
    # Saving a text slot never grants it image access.
    with get_session(database_url) as session:
        for evidence in session.scalars(
            select(CatalogCapabilityEvidence).where(
                CatalogCapabilityEvidence.capability == "vision"
            )
        ):
            session.delete(evidence)
        session.commit()
    response = _patch_runtime_profiles(client, "vision-model-text-use", [short_text])
    assert response.status_code == 200, response.text
    saved = response.json()["data"]["profiles"]
    assert next(item for item in saved if item["profile_id"] == short_text["profile_id"])[
        "candidate_instance_ids"
    ] == ["openai-wp-ai-vision-test"]
    assert provider.requests == []
    assert next(item for item in saved if item["profile_id"] == VISION_RUNTIME_PROFILE_ID)[
        "candidate_instance_ids"
    ] == ["openai-wp-ai-vision-test"]
    with pytest.raises(RoutingNoCandidatesError):
        RoutingService(database_url).resolve(
            profile_id=VISION_RUNTIME_PROFILE_ID, execution_kind="vision"
        )
    with get_session(database_url) as session:
        assert (
            session.scalars(
                select(CatalogCapabilityEvidence).where(
                    CatalogCapabilityEvidence.capability == "vision"
                )
            ).all()
            == []
        )


@pytest.mark.parametrize("queued", [False, True], ids=["inline", "queued"])
@pytest.mark.parametrize("same_model", [False, True], ids=["different-model", "same-model"])
@pytest.mark.parametrize("day_limit", [0.015, 1], ids=["tight", "room-for-backup"])
def test_connector_backup_requires_its_own_cny_quote_and_claim(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    queued: bool,
    same_model: bool,
    day_limit: float,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    primary = "openai-wp-ai-connector-test"
    backup = "zz-openai-wp-ai-connector-fallback-test"
    with get_session(database_url) as session:
        profile = session.get_one(RoutingProfile, TEXT_MODEL_SOURCE_PROFILE_ID)
        profile.default_policy_json = {
            **(profile.default_policy_json or {}),
            "allow_fallback": True,
            "max_retries": 0,
        }
        session.get_one(RoutingBinding, profile.profile_id).candidate_instance_ids = [
            primary,
            backup,
        ]
        primary_instance = session.get_one(CatalogInstance, primary)
        backup_instance = session.get_one(CatalogInstance, backup)
        seed_text_pricing(
            session, WP_TEXT_FIXTURE_INSTANCES, daily_cny=day_limit, input_rate=8, output_rate=8
        )
        if same_model:
            backup_instance.model_id = primary_instance.model_id
        session.commit()
    seed_verified_text_model_evidence(database_url)

    execute = provider.execute
    upstream_calls = []

    def reject(sent: httpx.Request) -> httpx.Response:
        upstream_calls.append(sent.url.path)
        assert sent.url.host == "fixture.invalid"
        return httpx.Response(
            503,
            json={
                "error": {"message": "synthetic rejection"},
                "usage": {
                    "input_tokens": 1000,
                    "output_tokens": 100,
                    "prompt_tokens": 1000,
                    "completion_tokens": 100,
                    "cost": 9876,
                },
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="fixture",
        transport=httpx.MockTransport(reject),
    )

    def execute_fixture(request: ProviderExecutionRequest) -> ProviderExecutionResult:
        if request.instance_id == primary:
            provider.requests.append(request)
            return adapter.execute(request)
        return execute(request)

    monkeypatch.setattr(provider, "execute", execute_fixture)
    payload = _payload({"request": {"source_text": "A fixture prompt.", "max_tokens": 1024}})
    if queued:
        payload.update(
            execution_pattern="whole_run_offload",
            task_backend={
                "enabled": True,
                "mode": "queue",
                "callback_mode": "polling_preferred",
                "polling_interval_sec": 1,
            },
        )
    response = _execute(client, payload, idempotency_key="backup-budget")
    if same_model:
        # One catalog quote is bound to one exact route, not every alias of a model.
        assert response.status_code == 503 and not upstream_calls and not provider.requests
        with get_session(database_url) as session:
            for table in (RunRecord, ProviderBudgetClaim, ProviderCallRecord, UsageMeterEvent):
                assert not list(session.scalars(select(table)))
        return
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    if queued:
        assert data["status"] == "queued"
        worker = RuntimeService(
            database_url,
            settings=client.app.state.services.settings,
            providers={"openai": provider},
        )
        assert len(worker.process_queued_runs(max_runs=1, timeout_seconds=0)) == 1

    assert len(upstream_calls) == 1
    allowed = day_limit == 1
    expected = [primary, backup] if allowed else [primary]
    assert [(r.instance_id, r.retry_count) for r in provider.requests] == [
        (instance, 0) for instance in expected
    ]
    with get_session(database_url) as session:
        run = session.get_one(RunRecord, data["run_id"])
        assert run.status == ("succeeded" if allowed else "failed")
        assert run.error_code == (None if allowed else "provider.budget_exceeded")
        calls = list(
            session.scalars(
                select(ProviderCallRecord).where(
                    ProviderCallRecord.run_id == run.run_id,
                )
            )
        )
        assert {call.instance_id for call in calls} == set(expected) and len(calls) == len(expected)
        failed = next(call for call in calls if call.instance_id == primary)
        assert (failed.error_code, failed.tokens_in, failed.tokens_out, failed.cost) == (
            "provider.upstream_unavailable",
            1000,
            100,
            0,
        )
        fees = list(
            session.scalars(
                select(UsageMeterEvent).where(
                    UsageMeterEvent.meter_key.in_(("cost", "cost_cny")),
                )
            )
        )
        assert len(fees) == len(expected)
        assert {
            (fee.provider_call_id, fee.quantity, fee.currency, fee.meter_key) for fee in fees
        } == {
            (call.id, 0.0088 if call.id == failed.id else 0.000256, "CNY", "cost_cny")
            for call in calls
        }
        claims = list(
            session.scalars(
                select(ProviderBudgetClaim).where(
                    ProviderBudgetClaim.run_id == run.run_id,
                )
            )
        )
        assert len(claims) == 2 * len(expected)
        assert {row.period_kind for row in claims} == {"day", "month"}
        assert all(row.unit == "CNY" and row.status == "reconciled" for row in claims)
        assert sorted(row.actual_cost for row in claims) == sorted(
            [0.0088] * 2 + ([0.000256] * 2 if allowed else [])
        )


def _grounded_payload():
    return _payload(
        {
            "task": "site_answer",
            "request": {
                "prompt": "蓝鲸计划何时启动？",
                "system_instruction": "根据站点资料回答并提供引用。",
                "site_knowledge_reference": {"enabled": True, "mode": "site_factual_evidence"},
                "task_contract": {
                    "contract_version": "ai_task_contract.v1",
                    "ability_name": "example/site-answer",
                    "task": "site_answer",
                    "task_family": "analysis",
                    "context_requirements": ["site_knowledge_evidence"],
                    "constraints": ["json_object", "source_grounded"],
                    "output_schema": {
                        "type": "object",
                        "required": ["answer", "citations"],
                        "additionalProperties": False,
                        "properties": {
                            "answer": {"type": "string"},
                            "citations": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "required": ["id", "quote"],
                                    "additionalProperties": False,
                                    "properties": {
                                        "id": {"type": "string"},
                                        "quote": {"type": "string"},
                                    },
                                },
                            },
                        },
                    },
                    "write_posture": "suggestion_only",
                },
            },
        }
    )


@pytest.mark.parametrize(
    "failure,code",
    [
        ("no_hit", "grounded_answer.no_evidence"),
        ("not_ready", "grounded_answer.retrieval_unavailable"),
        ("exception", "grounded_answer.retrieval_failed"),
    ],
)
def test_grounded_answer_fails_before_text_provider_and_retains_run(
    tmp_path,
    monkeypatch,
    failure,
    code,
):
    database_url, client, provider = _build_client(tmp_path, price_text=True)

    def search(self, **kwargs):
        assert kwargs["site_id"] == "site_alpha"
        assert kwargs["input_payload"]["evidence_policy"]["no_hit_policy"] == "abstain"
        assert self.budget_guard is not None
        assert self.budget_run is not None
        assert self.budget_run.run_id == kwargs["run_id"]
        if failure == "exception":
            raise RuntimeError("private provider diagnostic must not reach customer")
        return {
            "status": "not_ready" if failure == "not_ready" else "ready",
            "evidence_gate": {"status": "insufficient_evidence"},
            "results": [],
        }

    monkeypatch.setattr(SiteKnowledgeService, "search", search)
    response = _execute(client, _grounded_payload(), idempotency_key="grounded-" + failure)
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "failed"
    assert not provider.requests
    with get_session(database_url) as session:
        run = session.get(RunRecord, data["run_id"])
        assert run.error_code == code
        assert "private provider" not in str(run.error_message)


@pytest.mark.parametrize(
    "fault",
    [
        "private_chunk",
        "wrong_chunk",
        "wrong_document",
        "wrong_hit",
        "withdrawn",
        "stale",
    ],
)
def test_grounded_answer_rechecks_source_before_model(tmp_path, monkeypatch, fault):
    from app.core.models import SiteKnowledgeChunk, SiteKnowledgeDocument

    url, client, provider = _build_client(tmp_path, price_text=True)
    with get_session(url) as db:
        settings = Settings(
            _env_file=None,
            environment="test",
            database_url=url,
            site_knowledge_embedding_provider="deterministic",
            site_knowledge_embedding_dimensions=32,
        )
        document = {
            "post_id": 42,
            "post_type": "post",
            "post_status": "publish",
            "title": "蓝鲸计划",
            "url": "https://alpha.example.test/42",
            "content_excerpt": "蓝鲸计划将在明年启动。",
        }
        seed_historical(SiteKnowledgeService(db, settings=settings), "site_alpha", [document])
        db.flush()
        chunk = db.query(SiteKnowledgeChunk).one()
        doc = db.query(SiteKnowledgeDocument).one()
        hit = {
            "post_id": 42,
            "source_type": "post",
            "source_id": 42,
            "chunk_index": 0,
            "chunk": chunk.chunk_text,
            "score": 0.9,
        }
        if fault == "private_chunk":
            chunk.post_status = "private"
        elif fault == "wrong_chunk":
            chunk.source_id = 99
        elif fault == "wrong_document":
            doc.source_id = 99
        elif fault == "wrong_hit":
            hit["source_id"] = 99
        elif fault == "withdrawn":
            db.delete(doc)
        else:
            chunk.content_hash = "previous-version"
        db.commit()

    def stale_search(self, **kwargs):
        return {"status": "ready", "evidence_gate": {"status": "passed"}, "results": [hit]}

    monkeypatch.setattr(SiteKnowledgeService, "search", stale_search)
    response = _execute(client, _grounded_payload(), idempotency_key="source-" + fault)
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "failed" and not provider.requests
    with get_session(url) as db:
        assert db.get(RunRecord, data["run_id"]).error_code == "grounded_answer.no_evidence"


@pytest.mark.parametrize(
    "complete,forged,kind",
    [
        (True, False, "post"),
        (False, False, "post"),
        (True, True, "post"),
        (True, False, "page"),
    ],
)
@pytest.mark.parametrize("storage_mode", ["result_only", "no_store"])
def test_grounded_answer_uses_current_public_chunks_and_validates_quotes(
    tmp_path,
    monkeypatch,
    complete,
    forged,
    storage_mode,
    kind,
):
    database_url, client, provider = _build_client(tmp_path, price_text=True)
    passage = "蓝鲸计划将在明年启动，首批覆盖三个城市。"
    with get_session(database_url) as session:
        settings = Settings(
            _env_file=None,
            environment="test",
            database_url=database_url,
            site_knowledge_vector_backend="postgres_json",  # SQL seed only
            site_knowledge_embedding_provider="deterministic",
            site_knowledge_embedding_dimensions=32,
        )
        document = {
            "post_id": 42,
            "post_type": kind,
            "post_status": "publish",
            "title": "蓝鲸计划",
            "url": "https://alpha.example.test/42",
            "content_excerpt": passage,
        }
        if complete:
            writer = SiteKnowledgeService(session, settings=settings, article_index="site_alpha")
            writer.sync(
                site_id="site_alpha",
                input_payload=article_change(document),
                run_id="seed-grounding",
            )
        else:
            seed_historical(
                SiteKnowledgeService(session, settings=settings), "site_alpha", [document]
            )
        session.commit()
        metadata = SiteKnowledgeRepository(session).grounding_metadata_for_post_ids(
            site_id="site_alpha",
            post_ids=[42],
        )
        chunk = metadata[42]["chunks"][0]

    search_repositories = []
    metadata_repositories = []
    read_metadata = SiteKnowledgeRepository.grounding_metadata_for_post_ids

    def search(self, **kwargs):
        search_repositories.append(self.repository)
        return {
            "status": "ready",
            "evidence_gate": {"status": "passed"},
            "results": [
                {"post_id": 42, "source_type": kind, "chunk_index": 0, "chunk": chunk, "score": 0.9}
            ],
        }

    def execute(request):
        provider.requests.append(request)
        assert "_grounded_context" not in request.input_payload
        assert passage in request.input_payload["input"]
        source_id = re.search(rf"sk:{kind}:42:0:[0-9a-f]+", request.input_payload["input"]).group()
        text = json.dumps(
            {
                "answer": "蓝鲸计划明年启动。",
                "citations": [{"id": "forged" if forged else source_id, "quote": passage}],
            },
            ensure_ascii=False,
        )
        return ProviderExecutionResult(
            output={"output_text": text}, latency_ms=1, tokens_in=10, tokens_out=10, cost=0
        )

    def observed_metadata(self, **kwargs):
        metadata_repositories.append(self)
        return read_metadata(self, **kwargs)

    monkeypatch.setattr(SiteKnowledgeService, "search", search)
    monkeypatch.setattr(
        SiteKnowledgeRepository, "grounding_metadata_for_post_ids", observed_metadata
    )
    monkeypatch.setattr(provider, "execute", execute)
    payload = _grounded_payload()
    payload["storage_mode"] = storage_mode
    response = _execute(client, payload, idempotency_key="grounded-answer")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == ("failed" if forged else "succeeded")
    assert len(search_repositories) == len(metadata_repositories) == 1
    assert metadata_repositories[0] is search_repositories[0]
    if not forged:
        output = data["result"]["output"]
        assert output["grounded_evidence"]["status"] == ("available" if complete else "partial")
        source = output["grounded_evidence"]["sources"][0]
        assert source["source_type"] == kind
        assert source["url"] == "https://alpha.example.test/42"
        assert source["content_hash"]
        assert "text" not in source
        if storage_mode == "no_store":
            with get_session(database_url) as session:
                stored_run = session.get(RunRecord, data["run_id"])
                assert stored_run.result_json["output"] == {"stored": False, "status": "omitted"}
                assert "grounded_evidence" not in json.dumps(stored_run.result_json)


@pytest.mark.parametrize("mutation", ["disabled", "missing", "bad_schema"])
def test_grounded_contract_cannot_downgrade_to_optional_style(tmp_path, mutation):
    _, client, provider = _build_client(tmp_path)
    payload = _grounded_payload()
    request = payload["input"]["operation_contract"]["request"]
    if mutation == "disabled":
        request["site_knowledge_reference"]["enabled"] = False
    elif mutation == "missing":
        request.pop("site_knowledge_reference")
    else:
        request["task_contract"]["output_schema"]["properties"]["answer"] = []
    response = _execute(client, payload, idempotency_key="grounded-contract-" + mutation)
    assert response.status_code == 400
    assert response.json()["error_code"] == "wordpress_operation.grounded_context_required"
    assert not provider.requests


def test_grounded_queued_failure_has_same_evidence_semantics(tmp_path, monkeypatch):
    database_url, client, provider = _build_client(tmp_path, price_text=True)
    payload = _grounded_payload()
    payload["execution_pattern"] = "whole_run_offload"
    payload["task_backend"] = {
        "enabled": True,
        "mode": "queue",
        "callback_mode": "polling_preferred",
        "polling_interval_sec": 1,
    }

    def execute(self, **kwargs):
        assert self.budget_guard is not None
        assert self.budget_run is not None
        assert self.budget_run.run_id == kwargs["run_id"]
        return {
            "status": "ready",
            "evidence_gate": {"status": "insufficient_evidence"},
            "results": [],
        }

    monkeypatch.setattr(SiteKnowledgeService, "execute", execute)
    response = _execute(client, payload, idempotency_key="grounded-queued")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "queued"
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=database_url,
        admin_session_secret=TEST_ADMIN_SESSION_SECRET,
        portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
    )
    worker = RuntimeService(database_url, settings=settings, providers={"openai": provider})
    processed = worker.process_queued_runs(max_runs=1, timeout_seconds=0)
    assert processed[0]["status"] == "failed"
    assert not provider.requests
    with get_session(database_url) as session:
        assert session.get(RunRecord, data["run_id"]).error_code == "grounded_answer.no_evidence"


def test_reference_image_edit_rejects_new_runs_without_removing_saved_binding(
    tmp_path: Path,
) -> None:
    database_url, client, provider = _build_client(tmp_path)
    with get_session(database_url) as session:
        binding = session.get(RoutingBinding, "wp-ai.image-editing")
        assert binding is not None
        binding.candidate_instance_ids = ["openai-wp-ai-image-test"]
        instance = session.get(CatalogInstance, "openai-wp-ai-image-test")
        assert instance is not None
        instance.endpoint_variant = "image_edits"
        session.commit()
    payload = _payload(
        {
            "task": "image_editing",
            "request": {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Retain the background.",
            },
        }
    )
    for response in (
        _execute(client, payload, idempotency_key="wp-ai-reference-edit-paused"),
        client.post(
            "/internal/admin/v1/runtime-profiles/capability-probe",
            headers=build_internal_headers(idempotency_key="paused-edit-probe"),
            json={"capability": "image_generation", "instance_id": "openai-wp-ai-image-test"},
        ),
    ):
        assert response.status_code == 409, response.text
        assert response.json()["error_code"] == "runtime.feature_paused"
    assert not provider.requests
    response = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    )
    profiles = {item["profile_id"]: item for item in response.json()["data"]["profiles"]}
    editing = profiles["wp-ai.image-editing"]
    assert editing["availability_state"] == "paused"
    assert editing["configured_candidate_instance_ids"] == ["openai-wp-ai-image-test"]
    assert profiles["wp-ai.image-generation"]["availability_state"] == "active"


def test_reference_image_edit_executes_signed_runtime_and_delivers_artifact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Preserve the underlying contract and fake-provider regression for unpause.
    monkeypatch.setattr(
        availability,
        "PAUSED_RUNTIME_FEATURES",
        availability.PAUSED_RUNTIME_FEATURES - {"wordpress_image_editing"},
    )
    database_url, client, provider = _build_client(tmp_path)
    _seed_alt_text_artifact(tmp_path, database_url)
    with get_session(database_url) as session:
        instance = session.get(CatalogInstance, "openai-wp-ai-image-test")
        assert instance is not None
        instance.endpoint_variant = "image_edits"
        evidence = session.scalar(
            select(CatalogCapabilityEvidence).where(
                CatalogCapabilityEvidence.instance_id == instance.instance_id,
                CatalogCapabilityEvidence.capability == "image_generation",
            )
        )
        assert evidence is not None
        evidence.route_fingerprint = image_generation_probe_fingerprint(
            provider_connection_id="openai",
            model_id=instance.model_id,
            endpoint_variant="image_edits",
        )
        binding = session.get(RoutingBinding, "wp-ai.image-editing")
        assert binding is not None
        binding.candidate_instance_ids = [instance.instance_id]
        session.commit()

    payload = _payload(
        {
            "task": "image_editing",
            "request": {
                "source_artifact_id": ALT_TEXT_SOURCE_ARTIFACT_ID,
                "prompt": "Change the blue rectangle to green; preserve the white background.",
            },
        }
    )
    # The validated task must select image execution even if the caller sends a
    # stale text hint; the public endpoint is part of the regression surface.
    response = _execute(client, payload, idempotency_key="wp-ai-reference-edit")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "succeeded", data
    assert data["profile_id"] == "wp-ai.image-editing"
    assert data["result"]["contract_version"] == "cloud_connector_result.v1"
    output = data["result"]["output"]
    assert output["operation"] == "image.edit.v1"
    assert output["suggestion_only"] is True
    assert output["artifacts"][0]["operation"] == "image.edit.v1"
    assert len(provider.requests) == 1
    dispatched = provider.requests[0]
    assert dispatched.execution_kind == "image_generation"
    assert dispatched.endpoint_variant == "image_edits"
    assert dispatched.input_payload["image_bytes"] == _generated_png_bytes()
    assert (
        dispatched.input_payload["prompt"]
        == (payload["input"]["operation_contract"]["request"]["prompt"])
    )
    assert dispatched.policy["max_retries"] == 0
    assert dispatched.policy["allow_fallback"] is False
    with get_session(database_url) as session:
        run = session.get(RunRecord, data["run_id"])
        assert run is not None
        artifacts = session.scalars(
            select(MediaArtifact).where(MediaArtifact.run_id == run.run_id)
        ).all()
        assert len(artifacts) == 1
        assert artifacts[0].operation == "image.edit.v1"
        assert artifacts[0].status == "available"
        assert "image_bytes" not in json.dumps(run.result_json)
        calls = session.scalars(
            select(ProviderCallRecord).where(ProviderCallRecord.run_id == run.run_id)
        ).all()
        assert len(calls) == 1
    artifact_id = output["artifacts"][0]["artifact_id"]
    download_path = f"/v1/runtime/media/artifacts/{artifact_id}/download"
    download = client.get(
        download_path,
        headers=build_auth_headers(
            "GET",
            download_path,
            site_id="site_alpha",
            nonce="reference-edit-download",
        ),
    )
    assert download.status_code == 200
    assert hashlib.sha256(download.content).hexdigest() == output["artifacts"][0]["checksum"][7:]
    ack_path = f"/v1/runtime/media/artifacts/{artifact_id}/delivery-ack"
    ack_body = json.dumps(
        {
            "contract_version": "media_artifact_delivery_ack.v1",
            "delivery_id": download.headers["x-npcink-delivery-id"],
            "received_byte_size": len(download.content),
            "received_checksum": output["artifacts"][0]["checksum"],
        }
    ).encode()
    ack = client.post(
        ack_path,
        content=ack_body,
        headers=merge_json_headers(
            build_auth_headers(
                "POST",
                ack_path,
                body=ack_body,
                site_id="site_alpha",
                nonce="reference-edit-ack",
                idempotency_key="reference-edit-ack",
            )
        ),
    )
    assert ack.status_code == 200, ack.text
    assert ack.json()["data"]["acknowledgement_scope"] == "verified_transfer_only"
    replay = _execute(
        client,
        payload,
        idempotency_key="wp-ai-reference-edit",
        trace_id="tracewpaiimagerefineretry00000001",
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["run_id"] == data["run_id"]
    assert len(provider.requests) == 1


@pytest.mark.parametrize("remove_whole_supplier", [False, True])
def test_admin_supplier_save_confirms_before_interrupting_active_usage(
    tmp_path: Path,
    remove_whole_supplier: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.domain.provider_connections.admission import _DIRECT

    monkeypatch.setitem(_DIRECT, "openai", ("openai_compatible", ("https://api.openai.test/v1",)))
    database_url, client, provider = _build_client(tmp_path)
    short = TEXT_MODEL_SOURCE_PROFILE_ID
    with get_session(database_url) as session:
        for binding in session.scalars(select(RoutingBinding)):
            if binding.profile_id == short:
                binding.candidate_instance_ids = [
                    "openai-wp-ai-connector-test",
                    "openai-wp-ai-connector-fallback-test",
                ]
            elif binding.profile_id == "wp-ai.image-editing":
                binding.candidate_instance_ids = ["openai-wp-ai-image-test"]
            else:
                binding.candidate_instance_ids = []
        connection = session.get(ProviderConnection, "openai")
        assert connection is not None
        payload = {
            "provider_id": "openai",
            "kind": "openai_compatible",
            "base_url": connection.base_url,
            "enabled": True,
            "config": {"model_ids": ["gpt-wp-ai-connector-test"]},
        }
        session.commit()

    def save(body: dict[str, Any], key: str):
        return client.patch(
            "/internal/admin/v1/provider-connections/openai",
            headers=build_internal_headers(idempotency_key=key),
            json=body,
        )

    # Merely removing a redundant candidate does not block saving.
    partial = save(payload, "safe-remove-fallback")
    assert partial.status_code == 200, partial.text
    interrupted = {
        **payload,
        **({"enabled": False} if remove_whole_supplier else {"config": {"model_ids": []}}),
    }
    for ids in ([], ["cloud.text-runtime"]):
        rejected = save(
            {**interrupted, "confirm_interrupted_profile_ids": ids},
            f"reject-{len(ids)}",
        )
        assert rejected.status_code == 409, rejected.text
        assert rejected.json()["error_code"] == "provider_connection.last_runtime_candidate"
        assert rejected.json()["data"]["interrupted_profile_ids"] == [short]
    with get_session(database_url) as session:
        connection = session.get(ProviderConnection, "openai")
        assert connection and connection.enabled and connection.config_json["model_ids"]
    acknowledged = save(
        {**interrupted, "confirm_interrupted_profile_ids": [short]},
        "confirmed-interruption",
    )
    assert acknowledged.status_code == 200, acknowledged.text
    assert not provider.requests


@pytest.mark.parametrize("same_second", [False, True])
def test_admin_usage_run_evidence_is_limited_to_current_exact_binding(
    tmp_path: Path,
    same_second: bool,
) -> None:
    database_url, client, _ = _build_client(tmp_path)
    short = TEXT_MODEL_SOURCE_PROFILE_ID
    editorial = WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID
    now = datetime.now(UTC)
    saved = (now - timedelta(days=1)).replace(microsecond=0)
    fallback_started_at = saved if same_second else now - timedelta(hours=2)
    with get_session(database_url) as session:
        for profile_id in (short,):
            binding = session.get(RoutingBinding, profile_id)
            assert binding is not None
            binding.updated_at = saved
            binding.candidate_instance_ids = [
                "openai-wp-ai-connector-test",
                "openai-wp-ai-connector-fallback-test",
            ]
        for run_id, profile, started_at, status in (
            ("old-binding", short, saved - timedelta(minutes=1), "succeeded"),
            ("use-fallback", short, fallback_started_at, "succeeded"),
            ("still-running", short, now - timedelta(hours=1), "running"),
            ("another-route", "cloud.text-runtime", now - timedelta(minutes=1), "succeeded"),
        ):
            session.add(
                RunRecord(
                    run_id=run_id,
                    site_id="site_alpha",
                    ability_name="text-evidence-test",
                    profile_id=profile,
                    channel="test",
                    execution_kind="text",
                    status=status,
                    trace_id=run_id,
                    # SQLite's server clock stores whole seconds without a fractional suffix.
                    started_at=func.datetime(started_at.isoformat())
                    if same_second and run_id == "use-fallback"
                    else started_at,
                    finished_at=started_at + timedelta(minutes=2) if status != "running" else None,
                    selected_model_id="planned-but-not-proof",
                    selected_instance_id="openai-wp-ai-connector-test",
                    input_json={"test_marker": "not-for-admin-projection"},
                )
            )
        session.flush()
        session.add(
            ProviderCallRecord(
                run_id="use-fallback",
                provider_id="openai",
                model_id="gpt-wp-ai-connector-fallback-test",
                instance_id="openai-wp-ai-connector-fallback-test",
                region="global",
                latency_ms=12,
            )
        )
        session.commit()
    response = client.get(
        "/internal/admin/v1/runtime-profiles",
        headers=build_internal_headers(),
    )
    assert response.status_code == 200, response.text
    profiles = {item["profile_id"]: item for item in response.json()["data"]["profiles"]}
    assert profiles[editorial]["latest_run"] is None
    evidence = profiles[short]["latest_run"]
    assert evidence["run_id"] == "use-fallback"
    assert evidence["status"] == "succeeded"
    assert evidence["model_id"] == "gpt-wp-ai-connector-fallback-test"
    assert evidence["fallback_used"] is True
    assert "not-for-admin-projection" not in response.text


def test_commercial_override_cannot_reopen_connector_slot_retries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.domain.commercial.service import CommercialService

    database_url, client, provider = _build_client(tmp_path, price_text=True)
    with get_session(database_url) as session:
        profile = session.get(RoutingProfile, TEXT_RUNTIME_PROFILE_ID)
        assert profile is not None
        profile.default_policy_json = {
            **profile.default_policy_json,
            "max_retries": 1,
            "timeout_ms": 12_001,
        }
        session.commit()

    authorize = CommercialService.authorize_runtime_request

    def authorize_with_override(self, **kwargs):
        decision = authorize(self, **kwargs)
        decision["runtime_policy_overrides"] = {"retry_max": 1, "max_retries": 1}
        return decision

    def rate_limited(request: ProviderExecutionRequest) -> ProviderExecutionResult:
        provider.requests.append(request)
        raise ProviderExecutionError("provider.rate_limited", "busy", retryable=True)

    monkeypatch.setattr(CommercialService, "authorize_runtime_request", authorize_with_override)
    monkeypatch.setattr(provider, "execute", rate_limited)
    plan = _resolve(client, _payload(), idempotency_key="override-plan").json()["data"]["policy"]
    result = _execute(client, _payload(), idempotency_key="override-run").json()["data"]
    assert [(r.retry_count, r.timeout_ms) for r in provider.requests] == [(0, 12_001)]
    with get_session(database_url) as session:
        run = session.get(RunRecord, result["run_id"])
        assert run is not None and run.status == "failed"
        for policy in (plan, run.policy_json):
            assert policy["execution_contract"]["retry_max"] == 1
            assert policy["retry_max"] == policy["max_retries"] == 0
            assert policy["timeout_ms"] == 12_001 and policy["timeout_seconds"] == 13


@pytest.mark.parametrize("case", ["second-instance", "wrong-endpoint"])
def test_first_image_quote_requires_one_generation_instance(tmp_path, case):
    url, client, provider = _build_client(tmp_path)
    with get_session(url) as session:
        instance = session.get_one(CatalogInstance, "openai-wp-ai-image-test")
        evidence = session.scalars(
            select(CatalogCapabilityEvidence).where(
                CatalogCapabilityEvidence.instance_id == instance.instance_id,
                CatalogCapabilityEvidence.capability == "image_generation",
            )
        ).one()
        session.delete(evidence)
        if case == "second-instance":
            session.add(
                CatalogInstance(
                    instance_id="second-image",
                    model_id=instance.model_id,
                    provider_id=instance.provider_id,
                    endpoint_variant="image_edits",
                    region=instance.region,
                )
            )
        else:
            instance.endpoint_variant = "image_edits"
        session.commit()
    _price_image(url, client, price=0.125, budget=False, expected_status=409)
    assert not provider.requests


def _assert_image_probe_claims(url, run_id, status, actual):
    with get_session(url) as session:
        claims = session.scalars(
            select(ProviderBudgetClaim).where(
                ProviderBudgetClaim.run_id == run_id,
            )
        ).all()
        assert len(claims) == 2
        assert {
            (c.period_kind, c.unit, c.reserved_cost, c.status, c.actual_cost) for c in claims
        } == {(period, "CNY", 0.125, status, actual) for period in ("day", "month")}
        for table in (RunRecord, ProviderCallRecord, UsageMeterEvent):
            assert not session.scalar(select(table))


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "no-price",
        "stale-price",
        "daily_cny",
        "monthly_cny",
        "base_url",
        "image_output_hosts",
        "changed-host",
        "model_namespace_prefix",
        "connection_route",
    ],
)
def test_image_quote_uses_current_capability_probe_not_provider_name(tmp_path: Path, case) -> None:
    database_url, client, provider = _build_client(tmp_path)
    instance_id = "openai-wp-ai-image-test"
    provider.image_output_hosts = ()
    with get_session(database_url) as session:
        instance = session.get_one(CatalogInstance, instance_id)
        evidence = session.scalars(
            select(CatalogCapabilityEvidence).where(
                CatalogCapabilityEvidence.instance_id == instance_id,
                CatalogCapabilityEvidence.capability == "image_generation",
            )
        ).one()
        evidence.route_fingerprint = image_generation_probe_fingerprint(
            provider_connection_id="openai",
            model_id=instance.model_id,
            endpoint_variant=instance.endpoint_variant,
        )
        session.commit()
    if case != "no-price":
        _price_image(database_url, client, price=0.125)
    else:
        with get_session(database_url) as session:
            session.add(
                ServiceSetting(
                    setting_id="provider_account_spend_budget",
                    setting_kind="runtime",
                    enabled=True,
                    status="ready",
                    config_json={"providers": {"openai": {"daily_cny": 1, "monthly_cny": 5}}},
                )
            )
            session.commit()
    if case == "stale-price":
        with get_session(database_url) as session:
            instance = session.get_one(CatalogInstance, instance_id)
            session.get_one(CatalogModel, instance.model_id).revision = "changed-after-quote"
            session.commit()
    if case in ("daily_cny", "monthly_cny"):
        with get_session(database_url) as session:
            setting = session.get_one(ServiceSetting, "provider_account_spend_budget")
            limits = dict(setting.config_json["providers"]["openai"])
            del limits[case]
            setting.config_json = {"providers": {"openai": limits}}
            session.commit()
    if case == "changed-host":
        with get_session(database_url) as session:
            session.get_one(ProviderConnection, "openai").base_url = "https://different.invalid/v1"
            session.commit()
        bind_fixture_provider_route(database_url, provider)
    elif case == "base_url":
        provider.base_url += "/changed"
    elif case == "image_output_hosts":
        provider.image_output_hosts = ("unexpected.invalid",)
    elif case == "model_namespace_prefix":
        provider.model_namespace_prefix = "wrong/"
    elif case == "connection_route":
        provider.connection_route = None
    # Registration cannot turn legacy provider-name evidence into route eligibility.
    refused = _execute(client, _image_payload(), idempotency_key="old-image-proof")
    assert refused.status_code == 400, refused.text
    assert refused.json()["error_code"] == "routing.no_candidates"
    assert not provider.requests
    probe = client.post(
        "/internal/admin/v1/runtime-profiles/capability-probe",
        headers=build_internal_headers(idempotency_key="probe-for-price"),
        json={"capability": "image_generation", "instance_id": instance_id},
    )
    if case != "valid":
        assert probe.status_code == 400, probe.text
        assert probe.json()["data"]["routing_eligible"] is False
        assert not provider.requests
        with get_session(database_url) as session:
            assert not session.scalar(select(ProviderBudgetClaim))
        return
    assert probe.status_code == 200, probe.text
    assert probe.json()["data"]["routing_eligible"] is True
    (request,) = provider.requests
    assert request.input_payload == {"prompt": "A simple solid blue square.", "n": 1}
    _assert_image_probe_claims(database_url, request.run_id, "reconciled", 0.125)


@pytest.mark.parametrize("queued", [False, True])
@pytest.mark.parametrize("missing", ["quote", "budget"])
def test_hosted_image_requires_operator_price_before_acceptance(tmp_path, queued, missing):
    url, client, provider = _build_client(tmp_path)
    if missing == "budget":
        _price_image(url, client, budget=False)
    else:
        with get_session(url) as session:
            session.add(
                ServiceSetting(
                    setting_id="provider_account_spend_budget",
                    setting_kind="runtime",
                    enabled=True,
                    status="ready",
                    config_json={"providers": {"openai": {"daily_cny": 1, "monthly_cny": 5}}},
                )
            )
            session.commit()
    payload = _image_payload()
    if queued:
        payload.update(
            execution_pattern="whole_run_offload",
            task_backend={
                "enabled": True,
                "mode": "queue",
                "callback_mode": "polling_preferred",
                "polling_interval_sec": 1,
            },
        )
    response = _execute(client, payload, idempotency_key="unpriced-image")
    assert response.status_code == 503 and not provider.requests
    with get_session(url) as session:
        for table in (RunRecord, ProviderBudgetClaim, ProviderCallRecord, UsageMeterEvent):
            assert not session.scalar(select(table))


@pytest.mark.parametrize("queued", [False, True])
@pytest.mark.parametrize("case", ["free", "paid", "timeout", "no-model", "usd", "wrong-model"])
def test_signed_hosted_image_one_post_and_one_native_settlement(
    tmp_path, monkeypatch, queued, case
):
    url, client, provider = _build_client(tmp_path)
    price = 0 if case in ("free", "usd") else 0.125
    _price_image(url, client, price=price)
    sent = []

    def send(request):
        sent.append(request.url.path)
        body = json.loads(request.content)
        assert body["n"] == 1 and body["model"] == "grok-imagine-wp-ai-test"
        assert "price_per_image" not in body
        with get_session(url) as session:
            assert {
                (c.period_kind, c.reserved_cost, c.unit, c.status)
                for c in session.scalars(select(ProviderBudgetClaim))
            } == {(period, price, "CNY", "claimed") for period in ("day", "month")}
        if case == "timeout":
            raise httpx.ReadTimeout("mock")
        response = {"data": [{"b64_json": base64.b64encode(_generated_png_bytes()).decode()}]}
        if case != "no-model":
            response["model"] = "wrong" if case == "wrong-model" else body["model"]
        if case == "usd":
            response["usage"] = {"cost_usd": 0.002}
        return httpx.Response(200, json=response)

    adapter = OpenAIProviderAdapter(
        base_url=provider.base_url, api_key="fixture", transport=httpx.MockTransport(send)
    )
    bind_fixture_provider_route(url, adapter)
    adapter.provider_connection_id = "openai"
    monkeypatch.setitem(client.app.state.services.providers, "openai", adapter)
    payload = _image_payload()
    if queued:
        payload.update(
            execution_pattern="whole_run_offload",
            task_backend={
                "enabled": True,
                "mode": "queue",
                "callback_mode": "polling_preferred",
                "polling_interval_sec": 1,
            },
        )
    response = _execute(client, payload, idempotency_key="signed-image")
    assert response.status_code == 200, response.text
    if queued:
        assert not sent
        worker = RuntimeService(
            url, settings=client.app.state.services.settings, providers={"openai": adapter}
        )
        assert len(worker.process_queued_runs(max_runs=1, timeout_seconds=0)) == 1
    replay = _execute(client, payload, idempotency_key="signed-image", trace_id="image-replay-001")
    assert replay.json()["data"]["idempotent_replay"]
    assert sent == ["/v1/images/generations"]
    known = case in ("free", "paid")
    with get_session(url) as session:
        run = session.scalars(select(RunRecord)).one()
        assert run.status == ("succeeded" if known else "failed"), run.error_code
        assert (
            run.policy_json["routing_candidates"][0]["image_price_cny"]["price_per_image"] == price
        )
        assert [
            (c.status, c.actual_cost) for c in session.scalars(select(ProviderBudgetClaim))
        ] == [
            ("reconciled", price if known else None),
        ] * 2
        call = session.scalars(select(ProviderCallRecord)).one()
        costs = session.scalars(
            select(UsageMeterEvent).where(
                UsageMeterEvent.provider_call_id == call.id,
                UsageMeterEvent.meter_key.in_(["cost", "cost_cny"]),
            )
        ).all()
        assert [(e.meter_key, e.currency, e.quantity) for e in costs] == (
            [("cost_cny", "CNY", price)] if known else []
        )


@pytest.mark.parametrize("change", ["reprice", "adapter", "missing-snapshot"])
def test_queued_image_stops_before_dispatch_on_drift(tmp_path, change):
    url, client, provider = _build_client(tmp_path)
    _price_image(url, client, price=0.125)
    payload = _image_payload()
    payload.update(
        execution_pattern="whole_run_offload",
        task_backend={
            "enabled": True,
            "mode": "queue",
            "callback_mode": "polling_preferred",
            "polling_interval_sec": 1,
        },
    )
    assert _execute(client, payload, idempotency_key="queued-image").status_code == 200
    if change == "reprice":
        _price_image(url, client, price=0.2, budget=False)
    elif change == "adapter":
        provider.base_url += "/other"
    else:
        with get_session(url) as session:
            run = session.scalars(select(RunRecord)).one()
            run.policy_json = {
                k: v for k, v in run.policy_json.items() if k != "routing_candidates"
            }
            session.commit()
    worker = RuntimeService(
        url, settings=client.app.state.services.settings, providers={"openai": provider}
    )
    assert len(worker.process_queued_runs(max_runs=1, timeout_seconds=0)) == 1
    assert not provider.requests
    with get_session(url) as session:
        assert session.scalars(select(RunRecord)).one().status == "failed"
        assert not session.scalar(select(ProviderCallRecord))
        assert not session.scalar(select(ProviderBudgetClaim))


@pytest.mark.parametrize(
    "case",
    ["free", "mirror", "different", "paid", "gateway", "conflict", "bad-media", "bad-host", "two"],
)
def test_signed_kolors_no_model_echo_requires_direct_free_verified_image(
    tmp_path, monkeypatch, case
):
    import socket

    from app.adapters.providers.registry import _instantiate_connection_adapter
    from app.adapters.providers.route_identity import provider_connection_route
    from app.adapters.providers.siliconflow import SiliconFlowProviderAdapter
    from app.domain.image_generation.provider_fetch import fetch_provider_image_url

    def no_network(*args, **kwargs):
        pytest.fail("live network disabled in image fixture")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "getaddrinfo", no_network)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_network)
    url, client, _ = _build_client(tmp_path)
    model_id = "siliconflow/Kwai-Kolors/Kolors"
    instance_id = "openai-wp-ai-image-test"
    price = 0.125 if case == "paid" else 0
    sent = []
    fetched = []
    host = "images.example.org"
    with get_session(url) as session:
        # Saved provider ID deliberately differs from the protocol namespace.
        row = session.get_one(ProviderConnection, "openai")
        row.provider_type = "siliconflow"
        row.base_url = (
            "https://gateway.invalid/v1" if case == "gateway" else "https://api.siliconflow.cn/v1"
        )
        row.config_json = {
            **row.config_json,
            "kind": "siliconflow",
            "model_ids": [model_id],
            "image_output_hosts": [host],
        }
        # Inject the adapter explicitly to exercise the independent settlement guard.
        adapter = _instantiate_connection_adapter(
            client.app.state.services.settings,
            provider_id="openai",
            display_name="test",
            kind="siliconflow",
            base_url=row.base_url,
            credential="mock",
            secretless=False,
            config=row.config_json,
        )
        assert adapter is not None
        adapter.provider_connection_id = row.connection_id
        adapter.connection_route = provider_connection_route(row)
        assert isinstance(adapter, SiliconFlowProviderAdapter)
        session.add(
            CatalogModel(
                model_id=model_id,
                provider_id="openai",
                family="kolors",
                feature="image_generation",
                status="available",
                revision="fixture",
            )
        )
        session.flush()
        session.get_one(CatalogInstance, instance_id).model_id = model_id
        session.add(
            CatalogCapabilityEvidence(
                instance_id=instance_id,
                capability="image_generation",
                state="verified",
                source="test_probe",
                route_fingerprint=image_generation_probe_fingerprint(
                    provider_connection_id=adapter.connection_route.image_identity,
                    model_id=model_id,
                    endpoint_variant="image_generations",
                ),
                revision="fixture",
                checked_at=datetime.now(UTC),
            )
        )
        session.commit()
    _price_image(url, client, price=price)

    def generate(request):
        sent.append(request.method)
        assert request.url.path == "/v1/images/generations"
        assert json.loads(request.content) == {
            "model": "Kwai-Kolors/Kolors",
            "prompt": _image_payload()["input"]["prompt"],
            "image_size": "1536x864",
        }
        target = "other.example.org" if case == "bad-host" else host
        body = {"images": [{"url": f"https://{target}/image.png"}], "timings": {}, "seed": 9}
        if case == "mirror":
            body["data"] = body["images"]
        if case == "different":
            body["data"] = [{"url": f"https://{target}/different.png"}]
        if case == "conflict":
            body["model"] = "another"
        return httpx.Response(200, json=body)

    def download(request):
        assert request.headers["Host"] == host and request.url.host == "8.8.8.8"
        fetched.append(request.method)
        data = b"not-image" if case == "bad-media" else _generated_png_bytes()
        return httpx.Response(200, content=data, headers={"Content-Type": "image/png"})

    def fetch(source_url, **kwargs):
        return fetch_provider_image_url(
            source_url,
            **kwargs,
            resolver=lambda *_: ["8.8.8.8"],
            transport=httpx.MockTransport(download),
        )

    monkeypatch.setattr(
        "app.domain.image_generation.materialization.fetch_provider_image_url", fetch
    )
    adapter.transport = httpx.MockTransport(generate)
    monkeypatch.setitem(client.app.state.services.providers, "openai", adapter)
    payload = _image_payload({"resolution": "high", "n": 2 if case == "two" else 1})
    response = _execute(client, payload, idempotency_key="kolors-mock")
    if case == "two":
        assert response.status_code == 503 and not sent and not fetched
        with get_session(url) as session:
            assert not session.scalar(select(RunRecord)) and not session.scalar(
                select(ProviderBudgetClaim)
            )
        return
    assert response.status_code == 200, response.text
    success = case in ("free", "mirror")
    assert sent == ["POST"] and fetched == (["GET"] if success or case == "bad-media" else [])
    with get_session(url) as session:
        run = session.scalars(select(RunRecord)).one()
        assert run.status == ("succeeded" if success else "failed"), run.error_code
        assert bool(session.scalar(select(MediaArtifact))) is success
        assert [c.actual_cost for c in session.scalars(select(ProviderBudgetClaim))] == [
            0 if success else None
        ] * 2
        costs = session.scalars(
            select(UsageMeterEvent).where(UsageMeterEvent.meter_key.in_(["cost", "cost_cny"]))
        ).all()
        assert [(e.meter_key, e.quantity) for e in costs] == ([("cost_cny", 0)] if success else [])
        if costs:
            assert costs[0].payload_json["image_model_evidence"] == "direct_request"


@pytest.mark.parametrize("case", ["paid", "free", "unpriced", "timeout", "changed", "stale"])
def test_signed_image_translation_uses_separate_frozen_text_receipt(tmp_path, monkeypatch, case):
    url, client, provider = _build_client(tmp_path, price_text=True)
    _price_image(url, client, price=0.125, budget=False)
    with get_session(url) as session:
        model = session.get_one(CatalogModel, "gpt-wp-ai-connector-test")
        if case == "unpriced":
            model.raw_json = {}
        elif case == "free":
            model.raw_json = {
                "text_price_cny": {
                    **model.raw_json["text_price_cny"],
                    "price_input": 0,
                    "price_output": 0,
                }
            }
        session.commit()
    sent = []

    def send(request):
        sent.append(request.url.path)
        body = json.loads(request.content)
        with get_session(url) as session:
            claims = list(session.scalars(select(ProviderBudgetClaim)))
            assert len(claims) == 2 * len(sent)
            assert [c.status for c in claims].count("claimed") == 2
        if request.url.path == "/v1/responses":
            assert body["max_output_tokens"] == 700
            if case == "timeout":
                raise httpx.ReadTimeout("mock")
            return httpx.Response(
                200,
                json={
                    "status": "completed",
                    "output_text": "A calm office scene",
                    "usage": {"input_tokens": 100, "output_tokens": 10},
                },
            )
        assert body["prompt"] == "A calm office scene"
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "data": [
                    {"b64_json": base64.b64encode(_generated_png_bytes()).decode()},
                ],
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url=provider.base_url, api_key="fixture", transport=httpx.MockTransport(send)
    )
    bind_fixture_provider_route(url, adapter)
    adapter.provider_connection_id = "openai"
    monkeypatch.setitem(client.app.state.services.providers, "openai", adapter)
    payload = _image_payload(
        {
            "prompt": "办公室插图",
            "review": {
                "source_prompt_reviewed_by_operator": True,
                "prompt_translation_mode": "required",
            },
        }
    )
    if case in ("changed", "stale"):
        payload.update(
            execution_pattern="whole_run_offload",
            task_backend={
                "enabled": True,
                "mode": "queue",
                "callback_mode": "polling_preferred",
                "polling_interval_sec": 1,
            },
        )
    response = _execute(client, payload, idempotency_key="translate")
    assert response.status_code == 200, response.text
    if case in ("changed", "stale"):
        assert not sent
        with get_session(url) as session:
            if case == "changed":
                session.get_one(CatalogModel, "gpt-wp-ai-connector-test").raw_json = {}
            else:
                session.get_one(ProviderConnection, "openai").base_url = "https://changed.invalid"
            session.commit()
        worker = RuntimeService(
            url, settings=client.app.state.services.settings, providers={"openai": adapter}
        )
        assert len(worker.process_queued_runs(max_runs=1, timeout_seconds=0)) == 1
    assert _execute(
        client, payload, idempotency_key="translate", trace_id="image-replay-002"
    ).json()["data"]["idempotent_replay"]
    success = case in ("changed", "free", "paid")
    assert sent == (
        ["/v1/responses", "/v1/images/generations"]
        if success
        else ["/v1/responses"]
        if case == "timeout"
        else []
    )
    with get_session(url) as session:
        run = session.scalars(select(RunRecord)).one()
        assert run.status == ("succeeded" if success else "failed"), run.error_code
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2 * len(sent) and all(
            c.run_id == run.run_id and c.unit == "CNY" for c in claims
        )
        assert len(list(session.scalars(select(ProviderCallRecord)))) == len(sent)
        if case == "timeout":
            assert all(c.actual_cost is None and c.reserved_cost > 0 for c in claims)
        events = list(session.scalars(select(UsageMeterEvent).order_by(UsageMeterEvent.id)))
        assert not any(e.meter_key == "cost" for e in events)
        assert [e.quantity for e in events if e.meter_key == "cost_cny"] == (
            [0 if case == "free" else 0.00028, 0.125] if success else []
        )
        if sent:
            assert (
                next(e for e in events if e.meter_key == "provider_calls").payload_json[
                    "source_type"
                ]
                == "image_prompt_translation"
            )


def test_text_price_on_vision_model_does_not_authorize_image_input(tmp_path: Path) -> None:
    url, client, provider = _build_client(tmp_path, qualify_text=False)
    with get_session(url) as session:
        session.query(CatalogCapabilityEvidence).filter_by(
            instance_id="openai-wp-ai-vision-test",
            capability="vision",
        ).delete()
        session.commit()
    _price_first_probe(url, client, provider, feature="vision")
    provider._http_enabled = True
    response = client.post(
        "/internal/admin/v1/runtime-profiles/capability-probe",
        headers=build_internal_headers(idempotency_key="vision-text-only"),
        json={"capability": "vision", "instance_id": "openai-wp-ai-vision-test"},
    )
    assert not provider.requests
    assert response.status_code == 400, response.text
    assert response.json()["error_code"] == "provider.budget_configuration_missing"
    assert response.json()["data"]["routing_eligible"] is False


def test_signed_workspace_readonly_round_trip_projects_one_declared_call(tmp_path: Path) -> None:
    database_url, client, provider = _build_client(tmp_path, price_text=True)

    def execute_workspace(request: ProviderExecutionRequest) -> ProviderExecutionResult:
        assert request.endpoint_variant == "responses"
        assert request.input_payload["tools"][0]["type"] == "function"
        assert request.input_payload["tools"][0]["function"]["name"] == "wpab__ai__search-content"
        return ProviderExecutionResult(
            output={
                "response_status": "completed",
                "tool_calls": [
                    {
                        "id": "call_workspace_001",
                        "type": "function",
                        "function": {
                            "name": "wpab__ai__search-content",
                            "arguments": '{"search":"fixture"}',
                        },
                    }
                ],
            },
            latency_ms=12,
            tokens_in=14,
            tokens_out=5,
            cost=0,
        )

    provider.execute = execute_workspace  # type: ignore[method-assign]
    payload = _payload()
    payload["profile_id"] = TEXT_MODEL_SOURCE_PROFILE_ID
    payload["storage_mode"] = "no_store"
    payload["retention_ttl"] = 0
    payload["input"]["operation_contract"] = {
        "contract_version": "wordpress_operation.v1",
        "task": "workspace_readonly",
        "request": {
            "messages": [
                {"role": "user", "parts": [{"type": "text", "text": "Find fixture content."}]}
            ],
            "tools": [
                {
                    "type": "function",
                    "name": "wpab__ai__search-content",
                    "description": "Search public content.",
                    "parameters": {"type": "object", "properties": {"search": {"type": "string"}}},
                    "annotations": {"readonly": True, "destructive": False, "open_world": False},
                }
            ],
            "system_instruction": "Use only the declared read-only tool.",
            "max_tokens": 256,
        },
    }
    response = _execute(client, payload, idempotency_key="workspace-round-trip")
    assert response.status_code == 200, response.text
    body = response.json()
    output = body["data"]["result"]["output"]
    assert output["function_calls"] == [
        {
            "id": "call_workspace_001",
            "name": "wpab__ai__search-content",
            "arguments": {"search": "fixture"},
        }
    ]
    assert body["data"]["result"]["operation_contract"]["task"] == "workspace_readonly"

    def finish(request: ProviderExecutionRequest) -> ProviderExecutionResult:
        assert "tools" not in request.input_payload
        assert request.input_payload["input"][-1]["role"] == "tool"
        assert "fixture-link" in request.input_payload["input"][-1]["content"]
        return ProviderExecutionResult(
            output={"response_status": "completed", "output_text": "See fixture-link"},
            latency_ms=10,
            tokens_in=24,
            tokens_out=5,
            cost=0,
        )

    provider.execute = finish  # type: ignore[method-assign]
    scene = payload["input"]["operation_contract"]["request"]
    scene["final_answer"] = True
    call = output["function_calls"][0]
    scene["messages"].extend(
        [
            {"role": "model", "parts": [{"type": "function_call", **call}]},
            {
                "role": "user",
                "parts": [
                    {
                        "type": "function_response",
                        "name": call["name"],
                        "id": call["id"],
                        "response": {"link": "fixture-link"},
                    }
                ],
            },
        ]
    )
    runtime = WordPressOperationRuntime()
    final_input = runtime.build_provider_input(payload["input"])
    unexpected = runtime.prepare_provider_output(
        input_payload=final_input,
        provider_output={
            "tool_calls": [
                {
                    "id": "new-call",
                    "type": "function",
                    "function": {"name": call["name"], "arguments": "{}"},
                }
            ]
        },
    )
    assert not unexpected.accepted and unexpected.output == {}
    assert unexpected.error_code == "provider.workspace_tool_undeclared"

    body_bytes = json.dumps(payload).encode("utf-8")
    final = client.post(
        "/v1/runtime/execute",
        content=body_bytes,
        headers=merge_json_headers(
            build_auth_headers(
                "POST",
                "/v1/runtime/execute",
                body=body_bytes,
                site_id="site_alpha",
                key_id=TEST_KEY_ID,
                secret=TEST_SECRET,
                nonce="nonce-workspace-final",
                idempotency_key="workspace-final",
            )
        ),
    )
    assert final.status_code == 200, final.text
    assert final.json()["data"]["result"]["output"] == {"output_text": "See fixture-link"}


def test_workspace_readonly_rejects_unknown_tool_before_provider(tmp_path: Path) -> None:
    database_url, client, provider = _build_client(tmp_path, price_text=True)
    payload = _payload()
    payload["profile_id"] = TEXT_MODEL_SOURCE_PROFILE_ID
    payload["storage_mode"] = "no_store"
    payload["retention_ttl"] = 0
    payload["input"]["operation_contract"] = {
        "contract_version": "wordpress_operation.v1",
        "task": "workspace_readonly",
        "request": {
            "messages": [{"role": "user", "parts": [{"type": "text", "text": "Do something."}]}],
            "tools": [
                {
                    "type": "function",
                    "name": "wpab__npcink-abilities-toolkit__search-posts",
                    "description": "",
                    "parameters": {"type": "object"},
                }
            ],
            "system_instruction": "",
            "max_tokens": 128,
        },
    }
    response = _execute(client, payload, idempotency_key="workspace-unknown-tool")
    assert response.status_code == 400
    assert response.json()["error_code"] == "wordpress_operation.workspace_tool_invalid"
    assert not provider.requests


def test_workspace_readonly_rejects_missing_response_name_and_unresolved_call(
    tmp_path: Path,
) -> None:
    _, client, provider = _build_client(tmp_path, price_text=True)
    tool = {
        "type": "function",
        "name": "wpab__ai__get-site-info",
        "description": "Read site info.",
        "parameters": {"type": "object"},
        "annotations": {"readonly": True, "destructive": False, "open_world": False},
    }

    def payload(messages: list[dict[str, object]]) -> dict[str, object]:
        value = _payload()
        value["profile_id"] = TEXT_MODEL_SOURCE_PROFILE_ID
        value["storage_mode"] = "no_store"
        value["retention_ttl"] = 0
        value["input"]["operation_contract"] = {
            "contract_version": "wordpress_operation.v1",
            "task": "workspace_readonly",
            "request": {"messages": messages, "tools": [tool], "max_tokens": 128},
        }
        return value

    response = _execute(
        client,
        payload(
            [
                {
                    "role": "user",
                    "parts": [
                        {
                            "type": "function_response",
                            "id": "unknown",
                            "response": {"name": "demo"},
                        }
                    ],
                }
            ]
        ),
        idempotency_key="workspace-missing-response-name",
    )
    assert response.status_code == 400
    assert response.json()["error_code"] == "wordpress_operation.workspace_response_invalid"

    second_dir = tmp_path / "unresolved"
    second_dir.mkdir()
    _, second_client, second_provider = _build_client(second_dir, price_text=True)
    response = _execute(
        second_client,
        payload(
            [
                {
                    "role": "model",
                    "parts": [
                        {
                            "type": "function_call",
                            "id": "open",
                            "name": "wpab__ai__get-site-info",
                            "arguments": {},
                        }
                    ],
                }
            ]
        ),
        idempotency_key="workspace-unresolved-call",
    )
    assert response.status_code == 400
    assert response.json()["error_code"] == "wordpress_operation.workspace_call_invalid"
    assert not provider.requests
    assert not second_provider.requests


def test_workspace_readonly_accepts_two_wrapper_calls_and_discards_text(
    tmp_path: Path,
) -> None:
    _, client, provider = _build_client(tmp_path, price_text=True)
    names = [
        "wpab__ai__search-content",
        "wpab__ai__read-content-bodies",
        "wpab__ai__get-site-info",
        "wpab__ai__find-admin-screens",
        "wpab__npcink-workspace__list-posts",
        "wpab__npcink-workspace__check-post",
        "wpab__npcink-workspace__list-terms",
    ]
    tools = [
        {
            "type": "function",
            "name": name,
            "description": "Read-only workspace wrapper.",
            "parameters": {"type": "object"},
            "annotations": {"readonly": True, "destructive": False, "open_world": False},
        }
        for name in names
    ]

    def execute_workspace(request: ProviderExecutionRequest) -> ProviderExecutionResult:
        assert len(request.input_payload["tools"]) == 7
        return ProviderExecutionResult(
            output={
                "response_status": "completed",
                "output_text": "discard this explanatory text",
                "tool_calls": [
                    {
                        "id": "call_workspace_001",
                        "type": "function",
                        "function": {
                            "name": "wpab__npcink-workspace__list-posts",
                            "arguments": "{}",
                        },
                    },
                    {
                        "id": "call_workspace_002",
                        "type": "function",
                        "function": {
                            "name": "wpab__npcink-workspace__list-terms",
                            "arguments": "{}",
                        },
                    },
                ],
            },
            latency_ms=12,
            tokens_in=14,
            tokens_out=5,
            cost=0,
        )

    provider.execute = execute_workspace  # type: ignore[method-assign]
    payload = _payload()
    payload["profile_id"] = TEXT_MODEL_SOURCE_PROFILE_ID
    payload["storage_mode"] = "no_store"
    payload["retention_ttl"] = 0
    payload["input"]["operation_contract"] = {
        "contract_version": "wordpress_operation.v1",
        "task": "workspace_readonly",
        "request": {
            "messages": [{"role": "user", "parts": [{"type": "text", "text": "Read site facts."}]}],
            "tools": tools,
            "system_instruction": "Use only declared read-only tools.",
            "max_tokens": 256,
        },
    }
    response = _execute(client, payload, idempotency_key="workspace-two-wrapper-calls")
    assert response.status_code == 200, response.text
    assert response.json()["data"]["result"]["output"]["function_calls"] == [
        {
            "id": "call_workspace_001",
            "name": "wpab__npcink-workspace__list-posts",
            "arguments": {},
        },
        {
            "id": "call_workspace_002",
            "name": "wpab__npcink-workspace__list-terms",
            "arguments": {},
        },
    ]


def test_workspace_readonly_rejects_more_than_seven_declarations(tmp_path: Path) -> None:
    _, client, provider = _build_client(tmp_path, price_text=True)
    tool = {
        "type": "function",
        "name": "wpab__ai__get-site-info",
        "description": "Read site info.",
        "parameters": {"type": "object"},
        "annotations": {"readonly": True, "destructive": False, "open_world": False},
    }
    payload = _payload()
    payload["profile_id"] = TEXT_MODEL_SOURCE_PROFILE_ID
    payload["storage_mode"] = "no_store"
    payload["retention_ttl"] = 0
    payload["input"]["operation_contract"] = {
        "contract_version": "wordpress_operation.v1",
        "task": "workspace_readonly",
        "request": {
            "messages": [{"role": "user", "parts": [{"type": "text", "text": "Read site facts."}]}],
            "tools": [tool] * 8,
            "system_instruction": "Use only declared read-only tools.",
            "max_tokens": 256,
        },
    }
    response = _execute(client, payload, idempotency_key="workspace-eight-declarations")
    assert response.status_code == 400
    assert response.json()["error_code"] == "wordpress_operation.workspace_request_invalid"
    assert not provider.requests


def test_workspace_readonly_rejects_truncated_provider_output() -> None:
    decision = WordPressOperationRuntime().prepare_provider_output(
        input_payload={"metadata": {"task": "workspace_readonly"}, "tools": []},
        provider_output={"response_status": "completed", "output_text": "partial"},
        finish_reason="length",
    )
    assert not decision.accepted
    assert decision.error_code == "provider.output_incomplete"


def test_workspace_readonly_rejects_unresolved_call_overflow_and_model_response() -> None:
    tool = {
        "type": "function",
        "name": "wpab__ai__get-site-info",
        "description": "Read site info.",
        "parameters": {"type": "object"},
        "annotations": {"readonly": True, "destructive": False, "open_world": False},
    }

    def contract(messages: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "contract_version": "wordpress_operation.v1",
            "task": "workspace_readonly",
            "request": {
                "messages": messages,
                "tools": [tool],
                "system_instruction": "Use only the declared read-only tool.",
                "max_tokens": 128,
            },
        }

    def call(call_id: str) -> dict[str, Any]:
        return {
            "type": "function_call",
            "id": call_id,
            "name": "wpab__ai__get-site-info",
            "arguments": {},
        }

    with pytest.raises(WordPressOperationContractViolation) as overflow:
        validate_wordpress_operation_contract(
            contract(
                [
                    {"role": "model", "parts": [call("one"), call("two")]},
                    {"role": "model", "parts": [call("three")]},
                ]
            )
        )
    assert overflow.value.error_code == "wordpress_operation.workspace_call_invalid"

    with pytest.raises(WordPressOperationContractViolation) as response:
        validate_wordpress_operation_contract(
            contract(
                [
                    {"role": "model", "parts": [call("one")]},
                    {
                        "role": "model",
                        "parts": [
                            {
                                "type": "function_response",
                                "id": "one",
                                "name": "wpab__ai__get-site-info",
                                "response": {},
                            }
                        ],
                    },
                ]
            )
        )
    assert response.value.error_code == "wordpress_operation.workspace_response_invalid"

    with pytest.raises(WordPressOperationContractViolation) as whitespace:
        validate_wordpress_operation_contract(contract([{"role": "model", "parts": [call(" ")]}]))
    assert whitespace.value.error_code == "wordpress_operation.workspace_call_invalid"


def test_workspace_readonly_rejects_tool_markup_as_final_text() -> None:
    decision = WordPressOperationRuntime().prepare_provider_output(
        input_payload={"metadata": {"task": "workspace_readonly"}},
        provider_output={"output_text": "<｜｜DSML｜｜ calls>\n<｜｜DSML｜｜ invoke name=read>"},
        finish_reason="stop",
    )
    assert not decision.accepted
    assert decision.output == {}
    assert decision.error_code == "provider.workspace_output_invalid"


def test_workspace_readonly_rejects_tool_calls_finish_without_calls() -> None:
    decision = WordPressOperationRuntime().prepare_provider_output(
        input_payload={"metadata": {"task": "workspace_readonly"}, "tools": []},
        provider_output={"response_status": "completed", "output_text": "partial"},
        finish_reason="tool_calls",
    )
    assert not decision.accepted
    assert decision.error_code == "provider.workspace_tool_call_invalid"


@pytest.mark.parametrize(
    ("count", "name", "args", "reason"),
    [
        (3, "read", "{}", "count_invalid"),
        (1, "other", "{}", "undeclared"),
        (1, "read", "{", "arguments_json"),
        (1, "read", "[]", "arguments_shape"),
        (2, "read", "{}", "identity_invalid"),
    ],
)
def test_workspace_readonly_rejects_invalid_batch_without_payload(
    count: int,
    name: str,
    args: str,
    reason: str,
) -> None:
    call = {"type": "function", "id": "opaque", "function": {"name": name, "arguments": args}}
    decision = WordPressOperationRuntime().prepare_provider_output(
        input_payload={"metadata": {"task": "workspace_readonly"}, "tools": [{"name": "read"}]},
        provider_output={"tool_calls": [call] * count, "output_text": "partial"},
    )
    assert not decision.accepted and decision.output == {}
    assert decision.error_code == "provider.workspace_tool_" + reason


def test_workspace_identifier_family_is_bounded_and_not_an_ability_dispatcher() -> None:
    name = "wpab__npcink-workspace__public-identifiers"
    choices = ["fixture:scope=public", "another:include_builtin=false"]
    schema: dict[str, Any] = {
        "type": "object",
        "required": ["selection"],
        "additionalProperties": False,
        "properties": {"selection": {"type": "string", "enum": choices}},
    }
    tool = {
        "name": name,
        "parameters": schema,
        "description": "Public identifiers",
        "annotations": {"readonly": True, "destructive": False, "open_world": False},
    }
    call: dict[str, Any] = {
        "type": "function_call",
        "id": "a",
        "name": name,
        "arguments": {"selection": choices[1]},
    }
    result: dict[str, Any] = {
        "ability": "npcink-workspace/public-identifiers",
        "status": "success",
        "data": {"names": ["book"], "truncated": False},
    }
    response = {
        "type": "function_response",
        "id": "a",
        "name": name,
        "response": {"wp_tool_result": result},
    }
    contract = {
        "contract_version": "wordpress_operation.v1",
        "task": "workspace_readonly",
        "request": {
            "tools": [tool],
            "messages": [
                {"role": "user", "parts": [{"type": "text", "text": "Which types?"}]},
                {"role": "model", "parts": [call]},
                {"role": "user", "parts": [response]},
            ],
        },
    }
    for names, truncated in [([], False), (["book"], True), (["book"], False)]:
        result["data"] = {"names": names, "truncated": truncated}
        validated = validate_wordpress_operation_contract(contract)
        payload = WordPressOperationRuntime().build_provider_input(
            {"operation_contract": validated}
        )
        assert payload["tools"][0]["function"]["parameters"] == schema
    first = {
        "type": "function",
        "id": "b",
        "function": {"name": name, "arguments": json.dumps({"selection": choices[0]})},
    }
    for arguments in [
        call["arguments"],
        {},
        {"selection": "other:scope=public"},
        {"selection": choices[0], "raw": True},
        {"selection": []},
    ]:
        second = {
            "type": "function",
            "id": "c",
            "function": {"name": name, "arguments": json.dumps(arguments)},
        }
        decision = WordPressOperationRuntime().prepare_provider_output(
            input_payload=payload,
            provider_output={"tool_calls": [first, second], "output_text": "partial"},
        )
        if arguments == call["arguments"]:
            assert decision.accepted and len(decision.output["function_calls"]) == 2
        else:
            assert not decision.accepted and decision.output == {}
            assert decision.error_code == "provider.workspace_tool_arguments_shape"
    for target, key, invalid in [
        (schema, "additionalProperties", True),
        (schema["properties"]["selection"], "enum", ["arbitrary/ability"]),
        (schema["properties"]["selection"], "enum", ["x:y=z"] * 21),
        (tool, "name", "wpab__npcink-workspace__another"),
        (call, "arguments", {"selection": "unknown:scope=public"}),
        (call, "arguments", {"selection": choices[0], "raw": True}),
        (result, "ability", "other/tool"),
        (result, "data", {"names": ["private@example.test"], "truncated": False}),
        (result, "data", {"names": ["book"] * 21, "truncated": True}),
        (result, "data", {"names": [], "truncated": 0}),
        (result, "data", {"names": [], "truncated": False, "debug": "private"}),
    ]:
        original = target[key]
        target[key] = invalid
        with pytest.raises(WordPressOperationContractViolation):
            validate_wordpress_operation_contract(contract)
        target[key] = original
