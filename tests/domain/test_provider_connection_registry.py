from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import select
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
from app.adapters.providers.minimax import MiniMaxProviderAdapter
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.adapters.providers.registry import (
    build_provider_adapter_from_connection,
    build_provider_adapters,
    resolve_execution_provider_adapters,
)
from app.adapters.repositories.catalog_repository import (
    CatalogRepository,
    provider_route_identities,
)
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.config import Settings
from app.core.db import dispose_engine, get_engine, get_session, init_schema
from app.core.models import (
    CatalogInstance,
    ProviderBudgetClaim,
    ProviderConnection,
    RunRecord,
    ServiceSetting,
    Site,
)
from app.domain.catalog.service import CatalogService
from app.domain.image_generation.provider_fetch import ProviderFetchedImage
from app.domain.model_capabilities.evidence import capability_route_fingerprint
from app.domain.model_capabilities.probes import (
    text_model_probe_fingerprint,
    vision_probe_fingerprint,
)
from app.domain.provider_connections import service as connection_service_module
from app.domain.provider_connections.model_allowlist import (
    PROJECTED_ID_LIMIT,
    connection_model_ids,
    provider_model_allowlist_from_connections,
)
from app.domain.provider_connections.runtime_settings import (
    apply_provider_connection_runtime_settings,
)
from app.domain.provider_connections.service import (
    ProviderConnectionAdminError,
    ProviderConnectionAdminService,
)
from app.domain.runtime.provider_budget import ProviderBudgetService
from app.domain.site_knowledge.vector_profile_contract import (
    SITE_KNOWLEDGE_VECTOR_DIMENSIONS,
    SITE_KNOWLEDGE_VECTOR_METRIC,
    SITE_KNOWLEDGE_VECTOR_PROFILE_ID,
    SITE_KNOWLEDGE_VECTOR_STORE_COLLECTION,
    SITE_KNOWLEDGE_VECTOR_STORE_PROBE_REVISION,
)
from scripts.configure_m4_ollama_preview import _embedding_connection_payload
from tests.conftest import (
    TEST_ADMIN_SESSION_SECRET,
    TEST_INTERNAL_AUTH_TOKEN,
    TEST_PORTAL_JWT_SECRET,
)


def _sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'provider-connection-registry.sqlite3'}"


def _settings(database_url: str) -> Settings:
    # Use test env so optional env openai credentials remain available for
    # dual-channel adapter tests; production-like Settings reject those keys.
    return Settings(
        _env_file=None,
        environment="test",
        database_url=database_url,
        redis_url="redis://localhost:6379/0",
        internal_auth_token=TEST_INTERNAL_AUTH_TOKEN,
        admin_key_sha256="a" * 64,
        admin_session_secret=TEST_ADMIN_SESSION_SECRET,
        portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
        browser_origin_allowlist="https://cloud.example.com",
        trusted_host_allowlist="cloud.example.com",
        openai_api_key="env-openai-key",
        openai_base_url="https://env-openai.example/v1",
    )


def _png_bytes(*, width: int = 8, height: int = 6) -> bytes:
    image = Image.new("RGB", (width, height), "blue")
    output = io.BytesIO()
    try:
        image.save(output, format="PNG")
        return output.getvalue()
    finally:
        image.close()
        output.close()


def _configure_image_probe_connection(
    database_url: str,
    settings: Settings,
    *,
    image_response_format: str = "url",
    image_output_hosts: list[str] | None = None,
) -> ProviderConnectionAdminService:
    service = ProviderConnectionAdminService(database_url, settings)
    image_config: dict[str, object] = {
        "model_ids": ["siliconflow/Kwai-Kolors/Kolors"],
        "image_response_format": image_response_format,
    }
    if image_output_hosts is not None:
        image_config["image_output_hosts"] = image_output_hosts
    service.save_connection(
        {
            "connection_id": "siliconflow_primary",
            "provider_id": "siliconflow",
            "provider_type": "siliconflow",
            "kind": "siliconflow",
            "display_name": "SiliconFlow",
            "enabled": True,
            "base_url": "https://api.siliconflow.cn/v1",
            "capability_ids": ["image_generation"],
            "runtime_profile_ids": ["grok-imagine-image-quality"],
            "config": image_config,
            "credential": "siliconflow-key",
        }
    )
    CatalogService(database_url, providers={}, settings=settings).store_provider_snapshot(
        ProviderCatalogSnapshot(
            provider_id="siliconflow",
            display_name="SiliconFlow",
            adapter_type="siliconflow",
            models=[
                CatalogModelSeed(
                    model_id="siliconflow/Kwai-Kolors/Kolors",
                    family="kolors",
                    feature="image_generation",
                    status="active",
                    instances=[
                        CatalogInstanceSeed(
                            instance_id="siliconflow-kolors-image-generations",
                            endpoint_variant="image_generations",
                            region="default",
                            capability_tags=["image_generation", "default"],
                            is_default=True,
                        )
                    ],
                )
            ],
        )
    )
    return service


def test_empty_model_allowlist_only_accepts_injected_execution_providers() -> None:
    empty = provider_model_allowlist_from_connections([])
    assert empty.enforced is False
    assert not empty.allows(provider_id="openai", model_id="gpt-4.1-mini")

    injected = provider_model_allowlist_from_connections([], execution_provider_ids={"openai"})
    assert injected.enforced is False
    assert injected.allows(provider_id="openai", model_id="gpt-4.1-mini")
    assert not injected.allows(provider_id="anthropic", model_id="claude-3-5-sonnet")


def test_provider_model_allowlist_enforces_enabled_execution_connection_models(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    ProviderConnectionAdminService(database_url, settings).save_connection(
        {
            "connection_id": "openai_primary",
            "provider_id": "openai",
            "provider_type": "openai_compatible",
            "kind": "openai_compatible",
            "display_name": "OpenAI primary",
            "enabled": True,
            "base_url": "https://db-openai.example/v1",
            "capability_ids": ["text_generation"],
            "runtime_profile_ids": ["text.balanced"],
            "config": {"model_ids": ["gpt-4.1-mini"]},
            "credential": "db-openai-key",
        }
    )

    with get_session(database_url) as session:
        allowlist = provider_model_allowlist_from_connections(
            CatalogRepository(session).list_enabled_provider_connections(),
        )

    assert allowlist.enforced is True
    assert allowlist.allows(provider_id="openai", model_id="gpt-4.1-mini") is True
    assert allowlist.allows(provider_id="openai", model_id="gpt-4o") is False

    dispose_engine(database_url)


def test_provider_model_allowlist_uses_declared_models_without_decrypting_secret(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    with get_session(database_url) as session:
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
                    "model_ids": ["gpt-wp-ai-connector-test"],
                },
                secret_ciphertext="configured-in-test",
                status="ready",
                source_role="execution_source",
                metadata_json={},
            )
        )
        session.commit()

    with get_session(database_url) as session:
        allowlist = provider_model_allowlist_from_connections(
            CatalogRepository(session).list_enabled_provider_connections(),
        )

    assert allowlist.enforced is True
    assert (
        allowlist.allows(
            provider_id="openai",
            model_id="gpt-wp-ai-connector-test",
        )
        is True
    )
    assert allowlist.allows(provider_id="openai", model_id="gpt-4o") is False

    dispose_engine(database_url)


def test_catalog_id_limit_does_not_shorten_execution_allowlist() -> None:
    model = "a" * 128 + "-exact"
    metadata = {"model_ids": f" {model}, ,old, old"}
    assert connection_model_ids({}, metadata) == [model, "old"]
    assert connection_model_ids({}, metadata, max_length=PROJECTED_ID_LIMIT) == ["a" * 128, "old"]
    assert connection_model_ids({"model_ids": []}, metadata) == []


def test_provider_model_allowlist_matches_custom_openai_catalog_namespace(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    with get_session(database_url) as session:
        session.add(
            ProviderConnection(
                connection_id="kimi",
                provider_type="openai_compatible",
                display_name="Kimi",
                enabled=True,
                base_url="https://api.moonshot.test/v1",
                config_json={
                    "provider_id": "kimi",
                    "kind": "openai_compatible",
                    "model_ids": ["kimi-k2.6"],
                },
                secret_ciphertext="configured-in-test",
                status="ready",
                source_role="execution_source",
                metadata_json={},
            )
        )
        session.commit()

    with get_session(database_url) as session:
        allowlist = provider_model_allowlist_from_connections(
            CatalogRepository(session).list_enabled_provider_connections(),
        )

    assert allowlist.allows(provider_id="kimi", model_id="kimi/kimi-k2.6") is True
    assert allowlist.allows(provider_id="kimi", model_id="kimi-k2.6") is False

    dispose_engine(database_url)


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ({"timeout_seconds": 7, "timeout": 11}, 7),
        ({"timeout": "11.5"}, 11.5),
        ({}, 43),
        ({"timeout_seconds": 0, "timeout": 11}, 11),
        ({"timeout_seconds": "invalid", "timeout": 11}, 30),
        ({"timeout_seconds": -1}, 0.001),
    ],
)
def test_connection_timeout_precedence_and_identity(
    config: dict[str, object], expected: float,
) -> None:
    settings = _settings("sqlite+pysqlite:///:memory:")
    settings.openai_timeout_seconds = 43
    connection = ProviderConnection(
        connection_id="local",
        provider_type="openai_compatible",
        display_name="Local test",
        base_url="http://127.0.0.1:11434/v1",
        config_json={"secretless": True, "organization": "test-org", **config},
    )
    adapter = build_provider_adapter_from_connection(settings, connection)
    assert isinstance(adapter, OpenAIProviderAdapter)
    assert adapter.timeout_seconds == expected
    assert adapter.organization == "test-org"
    assert adapter.display_name == "Local test"


@pytest.mark.parametrize("url, model, endpoint, effort, changed", [
    ("https://api.deepseek.com/v1/", "deepseek-flash", "responses", " NONE ", True),
    ("https://api.deepseek.com", "deepseek-flash", "responses", None, False),
    ("https://api.deepseek.com", "deepseek-flash", "responses", "high", False),
    ("https://api.deepseek.com", "deepseek-flash", "chat_completions", "none", False),
    ("https://api.deepseek.com", "deepseek-v4-flash", "responses", "none", False),
    ("https://api.deepseek.com", "other/deepseek-flash", "responses", "none", False),
    ("https://api.deepseek.com.example", "deepseek-flash", "responses", "none", False),
    ("", "deepseek-flash", "responses", "none", False),
])
def test_flash_responses_default_only_expires_evidence_for_changed_requests(
    url: str, model: str, endpoint: str, effort: str | None, changed: bool,
) -> None:
    settings = _settings("sqlite+pysqlite:///:memory:")
    settings.openai_base_url = "https://api.deepseek.com"
    connection = ProviderConnection(
        connection_id="direct", provider_type="openai_compatible", base_url=url,
        config_json={"secretless": True, "default_reasoning_effort": effort},
    )
    adapter = build_provider_adapter_from_connection(settings, connection)
    assert isinstance(adapter, OpenAIProviderAdapter)
    assert adapter.base_url == (url or settings.openai_base_url).rstrip("/")
    routes = provider_route_identities([connection])
    route = routes["direct"]
    instance = CatalogInstance(
        provider_id="direct", model_id=f"direct/{model}", endpoint_variant=endpoint,
    )
    for capability, builder, old_identity in (
        ("text", text_model_probe_fingerprint, route.text_identity),
        ("vision", vision_probe_fingerprint, route.identity),
    ):
        _, body = adapter._build_http_request(ProviderExecutionRequest(
            run_id="probe", site_id="site", ability_name="probe", profile_id="text.probe",
            execution_kind=capability, model_id=instance.model_id, instance_id="instance",
            endpoint_variant=endpoint, trace_id="trace", input_payload={"input": "test"},
            policy={}, timeout_ms=5000,
        ))
        assert body["model"] == model
        if changed:
            assert body["reasoning"] == {"effort": "none"}
        else:
            assert "reasoning" not in body
        if endpoint == "chat_completions":
            assert body["reasoning_effort"] == "none"
        old = builder(
            provider_connection_id=old_identity, model_id=instance.model_id,
            endpoint_variant=endpoint,
        )
        current = capability_route_fingerprint(
            capability=capability, instance=instance, route_identities=routes,
        )
        assert current and (current != old) is changed


def test_provider_registry_uses_enabled_provider_connections_instead_of_env_fallback(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)

    ProviderConnectionAdminService(database_url, settings).save_connection(
        {
            "connection_id": "openai_primary",
            "provider_id": "openai",
            "provider_type": "openai_compatible",
            "kind": "openai_compatible",
            "display_name": "OpenAI primary from DB",
            "enabled": True,
            "base_url": "https://db-openai.example/v1",
            "capability_ids": ["text_generation", "image_generation"],
            "runtime_profile_ids": ["text.ai", "image.generation.default"],
            "config": {
                "image_output_hosts": ["cdn.openai.example", "assets.openai.example"],
                "image_response_format": "b64_json",
                "default_reasoning_effort": "none",
                "model_metadata_overrides": {
                    "gpt-gateway": {
                        "context_window": 64000,
                        "source": "operator declaration",
                    }
                },
            },
            "credential": "db-openai-key",
        }
    )

    providers = build_provider_adapters(settings, include_enabled_connections=True)
    openai = providers["openai"]

    assert isinstance(openai, OpenAIProviderAdapter)
    assert openai.display_name == "OpenAI primary from DB"
    assert openai.base_url == "https://db-openai.example/v1"
    assert openai.api_key == "db-openai-key"
    assert openai.image_output_hosts == (
        "cdn.openai.example",
        "assets.openai.example",
    )
    assert openai.image_response_format == "b64_json"
    assert openai.default_reasoning_effort == "none"
    assert openai.model_metadata_overrides == {
        "gpt-gateway": {
            "context_window": 64000,
            "source": "operator declaration",
        }
    }

    # Test env keeps optional env credentials for dual-channel adapter tests, so the
    # env-only build still sees them; the Admin connection above is what wins.
    env_only_providers = build_provider_adapters(settings, include_enabled_connections=False)
    assert env_only_providers["openai"] is not openai
    # Production can no longer fall back to env provider keys: config rejects them.
    with pytest.raises(ValueError, match="openai_api_key must not be set outside development/test"):
        Settings(
            _env_file=None,
            environment="production",
            database_url=settings.database_url,
            redis_url="redis://localhost:6379/0",
            internal_auth_token=TEST_INTERNAL_AUTH_TOKEN,
            admin_key_sha256="a" * 64,
            admin_session_secret=TEST_ADMIN_SESSION_SECRET,
            portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
            browser_origin_allowlist="https://cloud.example.com",
            trusted_host_allowlist="cloud.example.com",
            openai_api_key="env-openai-key",
        )

    execution_providers = resolve_execution_provider_adapters(
        settings,
        base_providers={
            "openai": OpenAIProviderAdapter(
                base_url="https://base-openai.example/v1",
                api_key="base-openai-key",
            )
        },
    )
    execution_openai = execution_providers["openai"]

    assert isinstance(execution_openai, OpenAIProviderAdapter)
    assert execution_openai.base_url == "https://db-openai.example/v1"
    assert execution_openai.api_key == "db-openai-key"

    dispose_engine(database_url)


def test_provider_connection_image_delivery_config_round_trips_and_stays_fail_closed(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    service = ProviderConnectionAdminService(database_url, _settings(database_url))
    payload = {
        "connection_id": "image_gateway",
        "provider_id": "openai",
        "provider_type": "openai_compatible",
        "kind": "openai_compatible",
        "display_name": "Image gateway",
        "enabled": True,
        "base_url": "https://gateway.example/v1",
        "capability_ids": ["image_generation"],
        "runtime_profile_ids": ["grok-imagine-image-quality"],
        "config": {
            "model_ids": ["Tongyi-MAI/Z-Image-Turbo"],
            "image_response_format": "URL",
            "image_output_hosts": [
                "Images.Example.",
                "images.example",
                "assets.example",
            ],
        },
        "credential": "gateway-key",
    }

    saved = service.save_connection(payload)
    listed = service.list_connections()["connections"][0]

    assert saved["config"]["image_response_format"] == "url"
    assert saved["config"]["image_output_hosts"] == [
        "images.example",
        "assets.example",
    ]
    assert listed["config"]["image_response_format"] == "url"
    assert listed["config"]["image_output_hosts"] == [
        "images.example",
        "assets.example",
    ]

    incomplete = service.save_connection(
        {
            **payload,
            "config": {
                "model_ids": ["Tongyi-MAI/Z-Image-Turbo"],
                "image_response_format": "url",
            },
        },
        connection_id="image_gateway",
    )
    assert incomplete["config"]["image_response_format"] == "url"
    assert "image_output_hosts" not in incomplete["config"]
    assert "image_output_hosts_missing" in incomplete["attention_reasons"]

    with pytest.raises(ProviderConnectionAdminError) as wildcard_host:
        service.save_connection(
            {
                **payload,
                "config": {
                    "model_ids": ["Tongyi-MAI/Z-Image-Turbo"],
                    "image_response_format": "url",
                    "image_output_hosts": ["*.example"],
                },
            },
            connection_id="image_gateway",
        )
    assert wildcard_host.value.error_code == ("provider_connection.image_output_hosts_invalid")

    dispose_engine(database_url)


def test_provider_connection_audio_output_hosts_round_trip_into_minimax_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    # A legacy env flag must neither register a provider nor override a saved connection.
    monkeypatch.setenv("NPCINK_CLOUD_MINIMAX_PROVIDER_ENABLED", "true")
    assert "minimax" not in build_provider_adapters(
        _settings(database_url), include_enabled_connections=True,
    )
    monkeypatch.setenv("NPCINK_CLOUD_MINIMAX_PROVIDER_ENABLED", "false")
    settings = _settings(database_url)
    service = ProviderConnectionAdminService(database_url, settings)
    payload = {
        "connection_id": "minimax_audio",
        "provider_id": "minimax",
        "provider_type": "minimax_audio",
        "kind": "minimax_audio",
        "display_name": "MiniMax audio",
        "enabled": True,
        "base_url": "https://api.minimax.test",
        "capability_ids": ["audio_generation"],
        "runtime_profile_ids": ["audio.narration.default"],
        "config": {
            "audio_output_hosts": [
                "Audio.Minimax.Test.",
                "audio.minimax.test",
            ],
        },
        "credential": "minimax-key",
    }

    saved = service.save_connection(payload)
    providers = build_provider_adapters(settings, include_enabled_connections=True)

    assert saved["config"]["audio_output_hosts"] == ["audio.minimax.test"]
    adapter = providers["minimax"]
    assert isinstance(adapter, MiniMaxProviderAdapter)
    assert adapter.audio_output_hosts == ("audio.minimax.test",)

    with pytest.raises(ProviderConnectionAdminError) as wildcard_host:
        service.save_connection(
            {
                **payload,
                "config": {"audio_output_hosts": ["*.minimax.test"]},
            },
            connection_id="minimax_audio",
        )
    assert wildcard_host.value.error_code == (
        "provider_connection.audio_output_hosts_invalid"
    )

    dispose_engine(database_url)


def test_legacy_minimax_connection_derives_audio_output_host_from_base_url(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    service = ProviderConnectionAdminService(database_url, settings)
    service.save_connection(
        {
            "connection_id": "minimax_audio",
            "provider_id": "minimax",
            "provider_type": "minimax_audio",
            "kind": "minimax_audio",
            "display_name": "MiniMax audio",
            "enabled": True,
            "base_url": "https://Api.Minimax.Test./v1",
            "capability_ids": ["audio_generation"],
            "runtime_profile_ids": ["audio.narration.default"],
            "config": {},
            "credential": "minimax-key",
        }
    )

    providers = build_provider_adapters(settings, include_enabled_connections=True)

    adapter = providers["minimax"]
    assert isinstance(adapter, MiniMaxProviderAdapter)
    assert adapter.audio_output_hosts == ("api.minimax.test",)

    dispose_engine(database_url)


def test_image_delivery_probe_detects_and_approves_server_observed_exact_host(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    service = _configure_image_probe_connection(database_url, settings)

    class ProbeAdapter:
        timeout_seconds = 30.0

        def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
            assert request.model_id == "siliconflow/Kwai-Kolors/Kolors"
            assert request.input_payload["extra"] == {
                "image_size": "1024x1024",
                "batch_size": 1,
            }
            return ProviderExecutionResult(
                output={"candidate_count": 1},
                latency_ms=321,
                tokens_in=0,
                tokens_out=0,
                cost=0.0123,
                media_candidates=(
                    ProviderMediaCandidate(
                        index=1,
                        source_url=(
                            "https://IMAGES.Provider.Example/generated/test.png?signature=secret"
                        ),
                        provider_connection_id="siliconflow_primary",
                    ),
                ),
            )

    monkeypatch.setattr(
        "app.domain.provider_connections.service.build_provider_adapter_from_connection",
        lambda settings, row: ProbeAdapter(),
    )

    result = service.test_image_delivery("siliconflow_primary")

    assert result["status"] == "approval_required"
    assert result["ok"] is False
    assert result["delivery_format"] == "url"
    assert result["detected_host"] == "images.provider.example"
    assert result["provider_call_billable"] is True
    assert result["model_id"] == "siliconflow/Kwai-Kolors/Kolors"
    assert "signature" not in str(result)
    listed = service.list_connections()["connections"][0]
    assert listed["image_delivery_probe"]["probe_id"] == result["probe_id"]
    assert listed["image_delivery_repair"] == {
        "status": "pending",
        "reason_code": "host_not_allowlisted",
        "detected_host": "images.provider.example",
        "evidence_kind": "admin_probe",
        "probe_id": result["probe_id"],
        "run_id": "",
        "observed_at": listed["image_delivery_repair"]["observed_at"],
        "approved_at": "",
    }

    approved = service.approve_detected_image_output_host(
        "siliconflow_primary",
        evidence_probe_id=result["probe_id"],
    )

    assert approved["approved_image_output_host"] == "images.provider.example"
    assert approved["connection"]["config"]["image_output_hosts"] == ["images.provider.example"]
    assert approved["connection"]["image_delivery_probe"]["status"] == "host_approved"
    dispose_engine(database_url)


def test_image_delivery_probe_validates_base64_image_bytes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    service = _configure_image_probe_connection(
        database_url,
        settings,
        image_response_format="b64_json",
    )

    class ProbeAdapter:
        timeout_seconds = 30.0

        def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
            return ProviderExecutionResult(
                output={"candidate_count": 1},
                latency_ms=123,
                tokens_in=0,
                tokens_out=0,
                cost=0.01,
                media_candidates=(
                    ProviderMediaCandidate(
                        index=1,
                        content_bytes=_png_bytes(width=8, height=6),
                        provider_connection_id="siliconflow_primary",
                        claimed_mime_type="image/png",
                    ),
                ),
            )

    monkeypatch.setattr(
        "app.domain.provider_connections.service.build_provider_adapter_from_connection",
        lambda settings, row: ProbeAdapter(),
    )

    result = service.test_image_delivery("siliconflow_primary")

    assert result["status"] == "ready"
    assert result["ok"] is True
    assert result["delivery_format"] == "base64"
    assert result["content_type"] == "image/png"
    assert (result["width"], result["height"]) == (8, 6)
    assert result["connection"]["image_delivery_repair"] == {}
    dispose_engine(database_url)


@pytest.mark.parametrize("provider_failure", [True, False])
def test_failed_image_probe_replaces_passed_evidence_and_survives_reload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider_failure: bool,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    service = _configure_image_probe_connection(
        database_url, settings, image_response_format="b64_json"
    )
    with get_session(database_url) as session:
        row = session.get(ProviderConnection, "siliconflow_primary")
        assert row is not None
        row.metadata_json = {"image_delivery_probe": {"status": "ready", "model_id": "old-model"}}
        session.commit()

    class FailedAdapter:
        timeout_seconds = 30.0

        def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
            if provider_failure:
                raise ProviderExecutionError("provider.timeout", "private upstream details")
            return ProviderExecutionResult(
                output={"candidate_count": 1}, latency_ms=1, tokens_in=0, tokens_out=0, cost=0.0,
                media_candidates=(ProviderMediaCandidate(index=1, content_bytes=b"not-an-image"),),
            )

    monkeypatch.setattr(
        "app.domain.provider_connections.service.build_provider_adapter_from_connection",
        lambda settings, row: FailedAdapter(),
    )
    with pytest.raises(ProviderConnectionAdminError):
        service.test_image_delivery("siliconflow_primary")
    reloaded = ProviderConnectionAdminService(database_url, settings).list_connections()[
        "connections"
    ]
    probe = next(x for x in reloaded if x["connection_id"] == "siliconflow_primary")[
        "image_delivery_probe"
    ]
    assert probe["status"] == "failed"
    assert probe["model_id"] == "siliconflow/Kwai-Kolors/Kolors"
    assert probe["tested_at"]
    assert "private upstream details" not in str(probe)
    dispose_engine(database_url)


@pytest.mark.parametrize("outcome", ["invalid_image", "changed_connection", "deleted_connection"])
def test_image_probe_settles_before_validation_and_stale_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    service = _configure_image_probe_connection(
        database_url, _settings(database_url), image_response_format="b64_json",
    )
    with get_session(database_url) as session:
        session.add(ServiceSetting(
            setting_id="provider_account_spend_budget", setting_kind="runtime", enabled=True,
            status="ready", config_json={"providers": {"siliconflow": {
                "daily_usd": 1, "monthly_usd": 1,
            }}},
        ))
        session.commit()

    costs: list[float | None] = []
    reconcile = ProviderBudgetService.reconcile

    def record_settlement(self, *, session, claim_ids, actual_cost_usd):
        costs.append(actual_cost_usd)
        return reconcile(self, session=session, claim_ids=claim_ids, actual_cost_usd=actual_cost_usd)

    class ProbeAdapter:
        provider_id = "adapter-alias"
        timeout_seconds = 30.0

        def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
            pool = get_engine(database_url).pool
            assert isinstance(pool, QueuePool) and pool.checkedout() == 0
            with get_session(database_url) as session:
                claims = list(session.scalars(select(ProviderBudgetClaim)))
                assert {claim.period_kind for claim in claims} == {"day", "month"}
                assert {(claim.status, claim.provider_id) for claim in claims} == {("claimed", "siliconflow")}
                assert {claim.dispatch_key for claim in claims} == {
                    f"{request.run_id}:siliconflow:siliconflow/Kwai-Kolors/Kolors:0:{period}"
                    for period in ("day", "month")
                }
                row = session.get_one(ProviderConnection, "siliconflow_primary")
                if outcome == "changed_connection":
                    row.enabled = False
                elif outcome == "deleted_connection":
                    session.delete(row)
                session.commit()
            return ProviderExecutionResult(
                output={}, latency_ms=1, tokens_in=0, tokens_out=0, cost=0.01,
                media_candidates=(ProviderMediaCandidate(
                    index=1,
                    content_bytes=b"not an image" if outcome == "invalid_image" else _png_bytes(width=8, height=6),
                    claimed_mime_type="image/png",
                ),),
            )

    inspect_media = connection_service_module._inspect_image_delivery_probe_candidate

    def inspect_after_settlement(media):
        assert costs == [0.01]
        with get_session(database_url) as session:
            claims = list(session.scalars(select(ProviderBudgetClaim)))
            assert len(claims) == 2
            assert {(claim.status, claim.actual_cost) for claim in claims} == {("reconciled", 0.01)}
        return inspect_media(media)

    monkeypatch.setattr(
        connection_service_module, "_inspect_image_delivery_probe_candidate", inspect_after_settlement,
    )
    monkeypatch.setattr(ProviderBudgetService, "reconcile", record_settlement)
    monkeypatch.setattr(
        "app.domain.provider_connections.service.build_provider_adapter_from_connection",
        lambda settings, row: ProbeAdapter(),
    )
    with pytest.raises(ProviderConnectionAdminError) as error:
        service.test_image_delivery("siliconflow_primary")
    assert (error.value.error_code, error.value.status_code) == (
        ("provider_connection.image_delivery_probe_failed", 502)
        if outcome == "invalid_image" else ("provider_connection.image_delivery_probe_stale", 409)
    )
    assert costs == [0.01]
    with get_session(database_url) as session:
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2
        assert {(claim.status, claim.actual_cost) for claim in claims} == {("reconciled", 0.01)}
        row = session.get(ProviderConnection, "siliconflow_primary")
        if outcome == "deleted_connection":
            assert row is None
        else:
            assert row is not None
            evidence = (row.metadata_json or {}).get("image_delivery_probe")
            if outcome == "changed_connection":
                assert not row.enabled and evidence is None
            else:
                assert evidence["status"] == "failed"
    dispose_engine(database_url)


def test_image_delivery_probe_fetches_and_validates_an_approved_url(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    service = _configure_image_probe_connection(
        database_url,
        settings,
        image_output_hosts=["images.provider.example"],
    )
    source_url = "https://images.provider.example/generated/test.png?signature=secret"

    class ProbeAdapter:
        timeout_seconds = 30.0

        def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
            return ProviderExecutionResult(
                output={"candidate_count": 1},
                latency_ms=234,
                tokens_in=0,
                tokens_out=0,
                cost=0.02,
                media_candidates=(
                    ProviderMediaCandidate(
                        index=1,
                        source_url=source_url,
                        image_output_hosts=("images.provider.example",),
                        provider_connection_id="siliconflow_primary",
                        claimed_mime_type="image/png",
                    ),
                ),
            )

    def fake_fetch(
        candidate_url: str,
        *,
        allowed_hosts: tuple[str, ...],
    ) -> ProviderFetchedImage:
        assert candidate_url == source_url
        assert allowed_hosts == ("images.provider.example",)
        payload = _png_bytes(width=9, height=7)
        return ProviderFetchedImage(
            stream=io.BytesIO(payload),
            byte_size=len(payload),
            declared_mime_type="image/png",
        )

    monkeypatch.setattr(
        "app.domain.provider_connections.service.build_provider_adapter_from_connection",
        lambda settings, row: ProbeAdapter(),
    )
    monkeypatch.setattr(
        "app.domain.provider_connections.service.fetch_provider_image_url",
        fake_fetch,
    )

    result = service.test_image_delivery("siliconflow_primary")

    assert result["status"] == "ready"
    assert result["ok"] is True
    assert result["delivery_format"] == "url"
    assert result["detected_host"] == "images.provider.example"
    assert result["content_type"] == "image/png"
    assert (result["width"], result["height"]) == (9, 7)
    assert "signature" not in str(result)
    dispose_engine(database_url)


def test_siliconflow_existing_connection_exposes_image_generation_capability(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    service = ProviderConnectionAdminService(database_url, _settings(database_url))
    service.save_connection(
        {
            "connection_id": "siliconflow_primary",
            "provider_id": "siliconflow",
            "provider_type": "siliconflow",
            "kind": "siliconflow",
            "display_name": "SiliconFlow",
            "enabled": True,
            "base_url": "https://api.siliconflow.cn/v1",
            "capability_ids": ["text_generation", "embedding"],
            "runtime_profile_ids": ["text.ai", "embed.default"],
            "config": {},
            "credential": "siliconflow-key",
        }
    )

    listed = service.list_connections()["connections"][0]

    assert listed["capability_ids"] == [
        "text_generation",
        "embedding",
        "image_generation",
    ]
    assert listed["attention_reasons"] == [
        "verification_not_observed",
        "image_delivery_unconfirmed",
    ]
    dispose_engine(database_url)


def test_approve_detected_image_host_revalidates_run_evidence_and_appends_exact_host(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    service = ProviderConnectionAdminService(database_url, settings)
    service.save_connection(
        {
            "connection_id": "siliconflow_primary",
            "provider_id": "siliconflow",
            "provider_type": "siliconflow",
            "kind": "siliconflow",
            "display_name": "SiliconFlow",
            "enabled": True,
            "base_url": "https://api.siliconflow.cn/v1",
            "capability_ids": ["text_generation", "embedding"],
            "runtime_profile_ids": ["text.ai", "embed.default"],
            "config": {},
            "metadata": {},
            "credential": "siliconflow-key",
        }
    )
    with get_session(database_url) as session:
        session.add(Site(site_id="site_image_repair", name="Image repair", status="active"))
        run = RuntimeRepository(session).create_run(
            run_id="run_image_host_repair",
            site_id="site_image_repair",
            account_id=None,
            subscription_id=None,
            plan_version_id=None,
            ability_name="image_generate",
            ability_family="image_generation",
            skill_id="",
            workflow_id="",
            contract_version="image_generation_request.v1",
            channel="wordpress_ai_connector",
            execution_kind="image_generation",
            execution_tier="cloud",
            execution_pattern="request_response",
            data_classification="internal",
            profile_id="image.generate.hosted",
            canonical_run_id=None,
            status="failed",
            idempotency_key="idem-image-host-repair",
            request_fingerprint="fingerprint-image-host-repair",
            trace_id="trace-image-host-repair",
            input_json={},
            execution_input_ciphertext=None,
            policy_json={},
            selected_provider_id="siliconflow",
        )
        run.error_code = "image_generation.artifact_materialization_failed"
        run.error_message = "provider image host is not allowlisted"
        row = session.get(ProviderConnection, "siliconflow_primary")
        assert row is not None
        row.metadata_json = {
            "image_delivery_repair": {
                "status": "pending",
                "reason_code": "host_not_allowlisted",
                "detected_host": "IMAGES.Provider.Example.",
                "run_id": run.run_id,
                "provider_id": "siliconflow",
                "observed_at": "2026-08-11T00:00:00+00:00",
            }
        }
        session.commit()

    with get_session(database_url) as session:
        run = session.get(RunRecord, "run_image_host_repair")
        assert run is not None
        run.error_code = "provider.output_contract_invalid"
        session.commit()
    with pytest.raises(ProviderConnectionAdminError) as mismatch:
        service.approve_detected_image_output_host(
            "siliconflow_primary",
            evidence_run_id="run_image_host_repair",
        )
    assert mismatch.value.error_code == "provider_connection.image_host_evidence_mismatch"
    with get_session(database_url) as session:
        run = session.get(RunRecord, "run_image_host_repair")
        assert run is not None
        run.error_code = "image_generation.artifact_materialization_failed"
        session.commit()

    approved = service.approve_detected_image_output_host(
        "siliconflow_primary",
        evidence_run_id="run_image_host_repair",
    )

    assert approved["approved_image_output_host"] == "images.provider.example"
    connection = approved["connection"]
    assert connection["config"]["image_response_format"] == "url"
    assert connection["config"]["image_output_hosts"] == ["images.provider.example"]
    assert "image_generation" in connection["capability_ids"]
    assert connection["image_delivery_repair"]["status"] == "approved"
    with pytest.raises(ProviderConnectionAdminError) as stale:
        service.approve_detected_image_output_host(
            "siliconflow_primary",
            evidence_run_id="run_image_host_repair",
        )
    assert stale.value.error_code == "provider_connection.image_host_evidence_stale"
    dispose_engine(database_url)


def test_provider_registry_namespaces_custom_openai_compatible_connections(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)

    ProviderConnectionAdminService(database_url, settings).save_connection(
        {
            "connection_id": "deepseek_primary",
            "provider_id": "deepseek",
            "provider_type": "openai_compatible",
            "kind": "openai_compatible",
            "display_name": "DeepSeek primary",
            "enabled": True,
            "base_url": "https://deepseek.example/v1",
            "capability_ids": ["text_generation"],
            "runtime_profile_ids": ["text.ai"],
            "credential": "deepseek-key",
        }
    )

    providers = build_provider_adapters(settings, include_enabled_connections=True)
    deepseek = providers["deepseek"]

    assert isinstance(deepseek, OpenAIProviderAdapter)
    assert deepseek.provider_id == "deepseek"
    assert deepseek.display_name == "DeepSeek primary"
    assert deepseek.model_namespace_prefix == "deepseek"
    assert deepseek.base_url == "https://deepseek.example/v1"
    assert deepseek.api_key == "deepseek-key"

    dispose_engine(database_url)


def test_provider_registry_reuses_openai_transport_for_compatible_text_providers(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    service = ProviderConnectionAdminService(database_url, settings)

    for provider_id, base_url in (
        ("kimi", "https://api.moonshot.cn/v1"),
        ("doubao", "https://ark.cn-beijing.volces.com/api/v3"),
        ("xiaomi_mimo", "https://api.xiaomimimo.com/v1"),
        ("longcat", "https://api.longcat.chat/openai/v1"),
        ("qwen", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        ("hunyuan", "https://tokenhub.tencentmaas.com/v1"),
        ("zhipu_glm", "https://open.bigmodel.cn/api/paas/v4"),
    ):
        service.save_connection(
            {
                "connection_id": f"{provider_id}_primary",
                "provider_id": provider_id,
                "provider_type": "openai_compatible",
                "kind": "openai_compatible",
                "display_name": f"{provider_id.title()} primary",
                "enabled": True,
                "base_url": base_url,
                "capability_ids": ["text_generation"],
                "runtime_profile_ids": ["text.ai"],
                "credential": f"{provider_id}-key",
            }
        )

    providers = build_provider_adapters(settings, include_enabled_connections=True)

    for provider_id, base_url in (
        ("kimi", "https://api.moonshot.cn/v1"),
        ("doubao", "https://ark.cn-beijing.volces.com/api/v3"),
        ("xiaomi_mimo", "https://api.xiaomimimo.com/v1"),
        ("longcat", "https://api.longcat.chat/openai/v1"),
        ("qwen", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        ("hunyuan", "https://tokenhub.tencentmaas.com/v1"),
        ("zhipu_glm", "https://open.bigmodel.cn/api/paas/v4"),
    ):
        adapter = providers[provider_id]
        assert isinstance(adapter, OpenAIProviderAdapter)
        assert adapter.provider_id == provider_id
        assert adapter.model_namespace_prefix == provider_id
        assert adapter.base_url == base_url
        assert adapter.api_key == f"{provider_id}-key"

    dispose_engine(database_url)


def test_runtime_settings_project_capability_provider_connections(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    settings.web_search_provider = "disabled"
    settings.image_source_provider = "disabled"
    settings.site_knowledge_embedding_provider = "deterministic"
    settings.site_knowledge_rerank_provider = "disabled"
    settings.site_knowledge_vector_backend = "postgres_json"
    service = ProviderConnectionAdminService(database_url, settings)

    service.save_connection(
        {
            "connection_id": "search_tavily",
            "provider_id": "tavily",
            "provider_type": "web_search_provider",
            "kind": "web_search_provider",
            "display_name": "Tavily",
            "enabled": True,
            "base_url": "https://api.tavily.example",
            "capability_ids": ["web_search"],
            "runtime_profile_ids": ["web-search.managed"],
            "config": {
                "provider_mode": "auto",
                "timeout_seconds": 9,
                "api_key_labels": "primary",
            },
            "credential": "tavily-secret",
        }
    )
    service.save_connection(
        {
            "connection_id": "search_zhihu",
            "provider_id": "zhihu",
            "provider_type": "web_search_provider",
            "kind": "web_search_provider",
            "display_name": "Zhihu Search",
            "enabled": True,
            "base_url": "https://developer.zhihu.example",
            "capability_ids": ["web_search"],
            "runtime_profile_ids": ["web-search.managed"],
            "config": {
                "provider_mode": "auto",
                "search_path": "/api/v1/content/zhihu_search",
                "global_search_path": "/api/v1/content/global_search",
                "hot_list_path": "/api/v1/content/hot_list",
                "direct_answer_path": "/v1/chat/completions",
                "hot_list_cache_ttl_seconds": 120,
            },
            "credential": "zhihu-secret",
        }
    )
    service.save_connection(
        {
            "connection_id": "image_unsplash",
            "provider_id": "unsplash",
            "provider_type": "image_source_provider",
            "kind": "image_source_provider",
            "display_name": "Unsplash",
            "enabled": True,
            "base_url": "https://api.unsplash.example",
            "capability_ids": ["image_source"],
            "runtime_profile_ids": ["image-source.managed"],
            "credential": "unsplash-secret",
        }
    )
    service.save_connection(
        {
            "connection_id": "embedding_siliconflow",
            "provider_id": "siliconflow",
            "provider_type": "embedding_provider",
            "kind": "embedding_provider",
            "display_name": "SiliconFlow Embedding",
            "enabled": True,
            "base_url": "https://siliconflow.example/v1",
            "capability_ids": ["embedding"],
            "runtime_profile_ids": ["embed.default"],
            "config": {"model_id": "BAAI/bge-m3", "dimensions": 1024},
            "credential": "siliconflow-secret",
        }
    )
    service.save_connection(
        {
            "connection_id": "embedding_tei",
            "provider_id": "tei",
            "provider_type": "embedding_provider",
            "kind": "embedding_provider",
            "display_name": "TEI Embedding",
            "enabled": True,
            "base_url": "http://tei.example",
            "capability_ids": ["embedding"],
            "runtime_profile_ids": ["embed.default"],
            "config": {
                "model_id": "BAAI/bge-m3",
                "model_ids": "BAAI/bge-m3,jinaai/jina-embeddings-v3",
                "timeout_seconds": 12,
                "region": "self-hosted-test",
                "context_window": 4096,
            },
            "secretless": True,
        }
    )
    service.save_connection(
        {
            "connection_id": "rerank_jina",
            "provider_id": "jina",
            "provider_type": "rerank_provider",
            "kind": "rerank_provider",
            "display_name": "Jina Rerank",
            "enabled": True,
            "base_url": "https://api.jina.example",
            "capability_ids": ["site_knowledge_rerank"],
            "runtime_profile_ids": ["site-knowledge.rerank"],
            "config": {"model_id": "jina-reranker-v3", "top_k": 20},
            "credential": "jina-secret",
        }
    )
    service.save_connection(
        {
            "connection_id": "vector_zilliz",
            "provider_id": "zilliz",
            "provider_type": "vector_store_provider",
            "kind": "vector_store_provider",
            "display_name": "Zilliz",
            "enabled": True,
            "base_url": "https://zilliz.example",
            "capability_ids": ["vector_store"],
            "runtime_profile_ids": ["site-knowledge.vector-store"],
            "config": {"database": "npcink", "collection": "site_chunks"},
            "credential": "zilliz-token",
        }
    )

    projection = apply_provider_connection_runtime_settings(settings)

    assert projection.applied_count == 3
    assert settings.web_search_provider == "auto"
    assert settings.web_search_zhihu_base_url == "https://developer.zhihu.example"
    assert settings.web_search_zhihu_access_secret == "zhihu-secret"
    assert settings.web_search_zhihu_hot_list_cache_ttl_seconds == 120
    assert settings.image_source_provider == "auto"
    assert settings.image_source_unsplash_access_key == "unsplash-secret"
    assert projection.embedding_count == 0
    assert settings.site_knowledge_embedding_provider == "deterministic"
    assert settings.site_knowledge_rerank_provider == "jina"
    assert settings.site_knowledge_jina_api_key == "jina-secret"
    assert projection.vector_store_count == 0
    assert settings.site_knowledge_vector_backend == "postgres_json"

    serialized = service.list_connections()
    serialized_connections = {item["connection_id"]: item for item in serialized["connections"]}
    assert serialized_connections["search_tavily"]["enabled"] is False
    assert serialized_connections["search_zhihu"]["enabled"] is True
    assert serialized_connections["search_tavily"]["runtime_effective"] is False
    assert serialized_connections["search_tavily"]["runtime_effective_reason"] == "disabled"
    assert serialized_connections["search_zhihu"]["runtime_effective"] is True
    assert serialized_connections["search_zhihu"]["runtime_effective_reason"] == "primary"
    assert serialized_connections["image_unsplash"]["runtime_effective"] is True
    assert serialized_connections["image_unsplash"]["runtime_effective_reason"] == "selectable"
    assert serialized_connections["embedding_siliconflow"]["enabled"] is False
    assert serialized_connections["embedding_tei"]["enabled"] is True
    serialized_text = str(serialized)
    assert "tavily-secret" not in serialized_text
    assert "zhihu-secret" not in serialized_text
    assert "unsplash-secret" not in serialized_text
    assert "siliconflow-secret" not in serialized_text
    assert "jina-secret" not in serialized_text
    assert "zilliz-token" not in serialized_text

    dispose_engine(database_url)


def test_runtime_settings_reject_generic_embedding_connection_without_profile_probe(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    settings.site_knowledge_embedding_provider = "deterministic"
    service = ProviderConnectionAdminService(database_url, settings)
    service.save_connection(
        {
            "connection_id": "openai_embedding",
            "provider_id": "openai",
            "provider_type": "openai_compatible",
            "kind": "openai_compatible",
            "display_name": "OpenAI-compatible embedding",
            "enabled": True,
            "base_url": "https://embedding.example/v1",
            "capability_ids": ["embedding"],
            "runtime_profile_ids": ["embed.default"],
            "config": {
                "model_id": "BAAI/bge-large-en-v1.5",
                "model_ids": ["BAAI/bge-large-en-v1.5", "BAAI/bge-m3"],
                "site_knowledge_model_id": "BAAI/bge-m3",
                "dimensions": 1024,
            },
            "credential": "embedding-secret",
        }
    )

    projection = apply_provider_connection_runtime_settings(settings)

    assert projection.embedding_count == 0
    assert settings.site_knowledge_embedding_provider == "deterministic"
    assert settings.site_knowledge_embedding_model == "BAAI/bge-m3"
    assert settings.site_knowledge_embedding_dimensions == 1024

    dispose_engine(database_url)


def test_runtime_settings_accept_m4_ollama_embedding_only_in_development(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    settings.environment = "development"
    service = ProviderConnectionAdminService(database_url, settings)
    service.save_connection(_embedding_connection_payload())
    with get_session(database_url) as session:
        row = session.get(ProviderConnection, "ollama_m4_embedding")
        assert row is not None
        row.status = "ready"
        session.commit()

    projection = apply_provider_connection_runtime_settings(settings)

    assert projection.embedding_count == 1
    assert settings.site_knowledge_embedding_provider == "ollama-m4-embedding"
    assert settings.site_knowledge_embedding_model == (
        "npcink-qwen3-vl-embedding:8b-q4_k_m-mmproj-q8"
    )
    assert settings.site_knowledge_embedding_dimensions == 4096
    providers = resolve_execution_provider_adapters(settings)
    assert "ollama-m4-embedding" in providers
    assert isinstance(providers["ollama-m4-embedding"], OpenAIProviderAdapter)

    settings.environment = "production"
    production_projection = apply_provider_connection_runtime_settings(settings)

    assert production_projection.embedding_count == 0
    assert settings.site_knowledge_embedding_provider == "deterministic"
    assert settings.site_knowledge_embedding_model == "BAAI/bge-m3"

    dispose_engine(database_url)


def test_runtime_settings_keep_m4_ollama_embedding_on_postgres_json(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    settings.environment = "development"
    service = ProviderConnectionAdminService(database_url, settings)
    service.save_connection(_embedding_connection_payload())
    service.save_connection(
        {
            "connection_id": "site_knowledge_vector_zilliz",
            "provider_id": "zilliz",
            "provider_type": "vector_store_provider",
            "kind": "vector_store_provider",
            "display_name": "Zilliz Cloud",
            "enabled": True,
            "base_url": "https://zilliz.example",
            "capability_ids": ["vector_store"],
            "runtime_profile_ids": ["site-knowledge.vector-store"],
            "config": {
                "site_knowledge_vector_store_profile_id": (SITE_KNOWLEDGE_VECTOR_PROFILE_ID),
                "site_knowledge_vector_store_probe_revision": (
                    SITE_KNOWLEDGE_VECTOR_STORE_PROBE_REVISION
                ),
                "site_knowledge_vector_store_dimensions": (SITE_KNOWLEDGE_VECTOR_DIMENSIONS),
                "site_knowledge_vector_store_metric": SITE_KNOWLEDGE_VECTOR_METRIC,
                "collection": SITE_KNOWLEDGE_VECTOR_STORE_COLLECTION,
                "uri": "https://zilliz.example",
            },
            "credential": "zilliz-token",
        }
    )
    with get_session(database_url) as session:
        for connection_id in (
            "ollama_m4_embedding",
            "site_knowledge_vector_zilliz",
        ):
            row = session.get(ProviderConnection, connection_id)
            assert row is not None
            row.status = "ready"
        session.commit()

    projection = apply_provider_connection_runtime_settings(settings)

    assert projection.embedding_count == 1
    assert projection.vector_store_count == 0
    assert settings.site_knowledge_embedding_provider == "ollama-m4-embedding"
    assert settings.site_knowledge_vector_backend == "postgres_json"

    dispose_engine(database_url)


def test_runtime_settings_reject_undeclared_site_knowledge_model(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    settings.site_knowledge_embedding_provider = "deterministic"
    service = ProviderConnectionAdminService(database_url, settings)
    service.save_connection(
        {
            "connection_id": "openai_embedding",
            "provider_id": "openai",
            "provider_type": "openai_compatible",
            "kind": "openai_compatible",
            "display_name": "OpenAI-compatible embedding",
            "enabled": True,
            "base_url": "https://embedding.example/v1",
            "capability_ids": ["embedding"],
            "runtime_profile_ids": ["embed.default"],
            "config": {
                "model_id": "BAAI/bge-large-en-v1.5",
                "model_ids": ["BAAI/bge-large-en-v1.5"],
                "site_knowledge_model_id": "BAAI/bge-m3",
                "dimensions": 1024,
            },
            "credential": "embedding-secret",
        }
    )

    projection = apply_provider_connection_runtime_settings(settings)

    assert projection.embedding_count == 0
    assert settings.site_knowledge_embedding_provider == "deterministic"

    dispose_engine(database_url)


def test_provider_connection_runtime_selection_uses_fixed_slots_without_priority(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    service = ProviderConnectionAdminService(database_url, settings)

    service.save_connection(
        {
            "connection_id": "search_tavily",
            "provider_id": "tavily",
            "provider_type": "web_search_provider",
            "kind": "web_search_provider",
            "display_name": "Tavily",
            "enabled": True,
            "base_url": "https://api.tavily.com",
            "capability_ids": ["web_search"],
            "runtime_profile_ids": ["web-search.managed"],
            "credential": "tavily-key",
        }
    )
    bocha_payload = {
        "connection_id": "search_bocha",
        "provider_id": "bocha",
        "provider_type": "web_search_provider",
        "kind": "web_search_provider",
        "display_name": "Bocha",
        "enabled": True,
        "base_url": "https://api.bochaai.com/v1",
        "capability_ids": ["web_search"],
        "runtime_profile_ids": ["web-search.managed"],
    }
    service.save_connection(bocha_payload)

    pending_connections = {
        item["connection_id"]: item for item in service.list_connections()["connections"]
    }
    assert pending_connections["search_tavily"]["enabled"] is True
    assert pending_connections["search_bocha"]["status"] == "missing_secret"

    service.save_connection({**bocha_payload, "credential": "bocha-key"})

    connections = {
        item["connection_id"]: item for item in service.list_connections()["connections"]
    }
    assert connections["search_tavily"]["enabled"] is False
    assert connections["search_bocha"]["enabled"] is True
    assert "note" not in connections["search_bocha"]
    assert "priority" not in connections["search_bocha"]

    projection = apply_provider_connection_runtime_settings(settings)

    assert projection.web_search_count == 1
    assert settings.web_search_bocha_api_key == "bocha-key"

    dispose_engine(database_url)


def test_runtime_settings_project_doubao_search_custom_connection(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    settings.web_search_provider = "disabled"
    service = ProviderConnectionAdminService(database_url, settings)

    service.save_connection(
        {
            "connection_id": "search_doubao_search",
            "provider_id": "doubao_search",
            "provider_type": "web_search_provider",
            "kind": "web_search_provider",
            "display_name": "Doubao Search",
            "enabled": True,
            "base_url": "https://open.feedcoopapi.com",
            "capability_ids": ["web_search"],
            "runtime_profile_ids": ["web-search.managed"],
            "config": {
                "provider_mode": "auto",
                "search_path": "/search_api/web_search",
                "timeout_seconds": 12,
                "cost_per_query": 0.02,
            },
            "credential": "doubao-search-key",
        }
    )

    projection = apply_provider_connection_runtime_settings(settings)

    assert projection.web_search_count == 1
    assert settings.web_search_provider == "auto"
    assert settings.web_search_doubao_base_url == "https://open.feedcoopapi.com"
    assert settings.web_search_doubao_api_key == "doubao-search-key"
    assert settings.web_search_doubao_search_path == "/search_api/web_search"
    assert settings.web_search_doubao_timeout_seconds == 12
    assert settings.web_search_doubao_cost_per_query == 0.02
    assert "doubao-search-key" not in str(service.list_connections())

    dispose_engine(database_url)


def test_runtime_settings_project_anysearch_connection(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    settings.web_search_provider = "disabled"
    service = ProviderConnectionAdminService(database_url, settings)

    service.save_connection(
        {
            "connection_id": "search_anysearch",
            "provider_id": "anysearch",
            "provider_type": "web_search_provider",
            "kind": "web_search_provider",
            "display_name": "AnySearch",
            "enabled": True,
            "base_url": "https://api.anysearch.com",
            "capability_ids": ["web_search"],
            "runtime_profile_ids": ["web-search.managed"],
            "config": {
                "provider_mode": "auto",
                "timeout_seconds": 18,
                "cost_per_query": 0.01,
            },
            "credential": "anysearch-key",
        }
    )

    projection = apply_provider_connection_runtime_settings(settings)

    assert projection.web_search_count == 1
    assert settings.web_search_provider == "auto"
    assert settings.web_search_anysearch_base_url == "https://api.anysearch.com"
    assert settings.web_search_anysearch_api_key == "anysearch-key"
    assert settings.web_search_anysearch_timeout_seconds == 18
    assert settings.web_search_anysearch_cost_per_query == 0.01
    assert "anysearch-key" not in str(service.list_connections())

    dispose_engine(database_url)


def test_image_source_connections_are_selectable_unless_pinned(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    settings.image_source_provider = "disabled"
    service = ProviderConnectionAdminService(database_url, settings)

    for provider_id, base_url, credential in (
        ("unsplash", "https://api.unsplash.com", "unsplash-key"),
        ("pexels", "https://api.pexels.com/v1", "pexels-key"),
    ):
        service.save_connection(
            {
                "connection_id": f"image_{provider_id}",
                "provider_id": provider_id,
                "provider_type": "image_source_provider",
                "kind": "image_source_provider",
                "display_name": provider_id.title(),
                "enabled": True,
                "base_url": base_url,
                "capability_ids": ["image_source"],
                "runtime_profile_ids": ["image-source.managed"],
                "credential": credential,
            }
        )

    connections = {
        item["connection_id"]: item for item in service.list_connections()["connections"]
    }
    assert connections["image_unsplash"]["enabled"] is True
    assert connections["image_pexels"]["enabled"] is True

    projection = apply_provider_connection_runtime_settings(settings)

    assert projection.image_source_count == 2
    assert settings.image_source_provider == "auto"
    assert settings.image_source_unsplash_access_key == "unsplash-key"
    assert settings.image_source_pexels_api_key == "pexels-key"
    assert all(connections[key]["runtime_effective_reason"] == "selectable"
               for key in ("image_pexels", "image_unsplash"))
    with get_session(database_url) as session:
        first = session.get_one(ProviderConnection, "image_pexels")
        first.config_json = {**first.config_json, "provider_mode": "unsplash"}
        session.commit()
    apply_provider_connection_runtime_settings(settings)
    assert settings.image_source_provider == "unsplash"
    pinned = {item["connection_id"]: item for item in service.list_connections()["connections"]}
    assert pinned["image_pexels"]["runtime_effective_reason"] == "restricted"
    assert not pinned["image_pexels"]["runtime_effective"]
    assert pinned["image_unsplash"]["runtime_effective"]
    with get_session(database_url) as session:
        session.get_one(ProviderConnection, "image_pexels").enabled = False
        session.commit()
    apply_provider_connection_runtime_settings(settings)
    assert settings.image_source_provider == "auto"
    assert not settings.image_source_pexels_api_key
    assert settings.image_source_unsplash_access_key == "unsplash-key"

    with get_session(database_url) as session:
        first = session.get_one(ProviderConnection, "image_pexels")
        first.enabled = True
        first.secret_ciphertext = None
        first.config_json = {**first.config_json, "secretless": True, "provider_mode": "pexels"}
        session.commit()
    assert apply_provider_connection_runtime_settings(settings).image_source_count == 1
    assert settings.image_source_provider == "auto"
    assert not settings.image_source_pexels_api_key
    states = {item["connection_id"]: item for item in service.list_connections()["connections"]}
    assert not states["image_pexels"]["runtime_effective"]
    assert states["image_unsplash"]["runtime_effective"]

    dispose_engine(database_url)


def test_jina_reader_remains_independent_when_primary_search_changes(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    service = ProviderConnectionAdminService(database_url, settings)

    for connection_id, provider_id, base_url, runtime_profile_ids, credential in (
        (
            "search_tavily",
            "tavily",
            "https://api.tavily.com",
            ["web-search.managed"],
            "tavily-key",
        ),
        (
            "search_jina_reader",
            "jina_reader",
            "https://r.jina.ai",
            ["web-search.reader"],
            None,
        ),
        (
            "search_bocha",
            "bocha",
            "https://api.bochaai.com/v1",
            ["web-search.managed"],
            "bocha-key",
        ),
    ):
        service.save_connection(
            {
                "connection_id": connection_id,
                "provider_id": provider_id,
                "provider_type": "web_search_provider",
                "kind": "web_search_provider",
                "display_name": provider_id,
                "enabled": True,
                "base_url": base_url,
                "capability_ids": ["web_search"],
                "runtime_profile_ids": runtime_profile_ids,
                "credential": credential,
            }
        )

    connections = {
        item["connection_id"]: item for item in service.list_connections()["connections"]
    }
    assert connections["search_tavily"]["enabled"] is False
    assert connections["search_bocha"]["enabled"] is True
    assert connections["search_jina_reader"]["enabled"] is True
    assert connections["search_jina_reader"]["configured"] is True

    projection = apply_provider_connection_runtime_settings(settings)

    assert projection.web_search_count == 2
    assert settings.web_search_provider == "auto"
    assert settings.web_search_bocha_api_key == "bocha-key"
    assert settings.web_search_jina_reader_enabled is True

    dispose_engine(database_url)


def test_clearing_external_service_credential_persists_disabled_runtime_state(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    service = ProviderConnectionAdminService(database_url, settings)
    payload = {
        "connection_id": "image_unsplash",
        "provider_id": "unsplash",
        "provider_type": "image_source_provider",
        "kind": "image_source_provider",
        "display_name": "Unsplash",
        "enabled": True,
        "base_url": "https://api.unsplash.com",
        "capability_ids": ["image_source"],
        "runtime_profile_ids": ["image-source.managed"],
    }

    service.save_connection({**payload, "credential": "unsplash-key"})
    assert apply_provider_connection_runtime_settings(settings).image_source_count == 1
    assert settings.image_source_provider == "auto"

    service.save_connection(
        {**payload, "enabled": False, "credential": ""},
        connection_id="image_unsplash",
    )

    stored = {item["connection_id"]: item for item in service.list_connections()["connections"]}[
        "image_unsplash"
    ]
    assert stored["enabled"] is False
    assert stored["configured"] is False
    assert stored["status"] == "disabled"

    apply_provider_connection_runtime_settings(settings)
    assert settings.image_source_provider == "disabled"
    assert not settings.image_source_unsplash_access_key

    reloaded_settings = _settings(database_url)
    projection = apply_provider_connection_runtime_settings(reloaded_settings)

    assert projection.image_source_count == 0
    assert reloaded_settings.image_source_provider == "disabled"
    assert not reloaded_settings.image_source_unsplash_access_key

    dispose_engine(database_url)


def test_generic_vector_connection_cannot_override_fixed_profile(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    service = ProviderConnectionAdminService(database_url, settings)

    vector_payload = {
        "connection_id": "vector_zilliz",
        "provider_id": "zilliz",
        "provider_type": "vector_store_provider",
        "kind": "vector_store_provider",
        "display_name": "Zilliz",
        "enabled": True,
        "base_url": "https://zilliz.example",
        "capability_ids": ["vector_store"],
        "runtime_profile_ids": ["site-knowledge.vector-store"],
        "config": {"database": "npcink", "collection": "site_chunks"},
        "credential": "zilliz-token",
    }
    rerank_payload = {
        "connection_id": "rerank_jina",
        "provider_id": "jina",
        "provider_type": "rerank_provider",
        "kind": "rerank_provider",
        "display_name": "Jina Rerank",
        "enabled": True,
        "base_url": "https://api.jina.ai",
        "capability_ids": ["site_knowledge_rerank"],
        "runtime_profile_ids": ["site-knowledge.rerank"],
        "config": {"model_id": "jina-reranker-v3"},
        "credential": "jina-token",
    }
    service.save_connection(vector_payload)
    service.save_connection(rerank_payload)

    initial_projection = apply_provider_connection_runtime_settings(settings)
    assert initial_projection.vector_store_count == 0
    assert settings.site_knowledge_vector_backend == "postgres_json"
    assert settings.site_knowledge_rerank_provider == "jina"

    service.save_connection({**vector_payload, "enabled": False}, connection_id="vector_zilliz")
    service.save_connection({**rerank_payload, "enabled": False}, connection_id="rerank_jina")
    apply_provider_connection_runtime_settings(settings)

    assert settings.site_knowledge_vector_backend == "postgres_json"
    assert settings.site_knowledge_rerank_provider == "disabled"

    dispose_engine(database_url)


def test_empty_provider_connection_registry_preserves_explicit_runtime_settings(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    settings.image_source_unsplash_access_key = "unmanaged-key"
    settings.image_source_provider = "unsplash"
    settings.site_knowledge_embedding_provider = "tei"
    settings.site_knowledge_embedding_model = "tei/BAAI/bge-m3"

    projection = apply_provider_connection_runtime_settings(settings)

    assert projection.applied_count == 0
    assert settings.image_source_provider == "unsplash"
    assert settings.site_knowledge_embedding_provider == "tei"
    assert settings.site_knowledge_embedding_model == "tei/BAAI/bge-m3"

    with get_session(database_url) as session:
        session.add(ProviderConnection(
            connection_id="unrelated", provider_type="openai", display_name="Other",
        ))
        session.commit()
    apply_provider_connection_runtime_settings(settings)
    assert settings.image_source_unsplash_access_key == "unmanaged-key"
    assert settings.image_source_provider == "disabled"  # Existing DB-owned selection policy.

    dispose_engine(database_url)


def test_runtime_projection_skips_unreadable_provider_connection_secret(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    settings.web_search_provider = "disabled"
    service = ProviderConnectionAdminService(database_url, settings)

    service.save_connection(
        {
            "connection_id": "search_zhihu",
            "provider_id": "zhihu",
            "provider_type": "web_search_provider",
            "kind": "web_search_provider",
            "display_name": "Zhihu Search",
            "enabled": True,
            "base_url": "https://developer.zhihu.example",
            "capability_ids": ["web_search"],
            "runtime_profile_ids": ["web-search.managed"],
            "credential": "zhihu-secret",
        }
    )
    with get_session(database_url) as session:
        row = session.get(ProviderConnection, "search_zhihu")
        assert row is not None
        row.secret_ciphertext = "not-a-valid-fernet-token"
        session.commit()

    projection = apply_provider_connection_runtime_settings(settings)

    assert projection.applied_count == 0
    assert projection.web_search_count == 0
    assert settings.web_search_provider == "disabled"
    assert not settings.web_search_zhihu_access_secret

    connections = {
        item["connection_id"]: item for item in service.list_connections()["connections"]
    }
    assert connections["search_zhihu"]["configured"] is False
    assert connections["search_zhihu"]["status"] == "saved_credential_unreadable"
    assert connections["search_zhihu"]["secrets"]["credential"]["display"] == "unreadable"

    dispose_engine(database_url)


@pytest.mark.parametrize(
    "kind_payload",
    [{"kind": "foobar"}, {}],
    ids=["unsupported-kind", "missing-kind-with-provider-specific-type"],
)
def test_save_connection_rejects_unsupported_kind(
    tmp_path: Path, kind_payload: dict[str, str]
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    service = ProviderConnectionAdminService(database_url, _settings(database_url))
    try:
        with pytest.raises(ProviderConnectionAdminError) as exc_info:
            service.save_connection(
                {
                    "connection_id": "invalid_kind",
                    "provider_id": "tavily",
                    "provider_type": "tavily",
                    **kind_payload,
                }
            )
        assert exc_info.value.status_code == 400
        assert exc_info.value.error_code == "provider_connection.kind_unsupported"
        with get_session(database_url) as session:
            assert session.get(ProviderConnection, "invalid_kind") is None
    finally:
        dispose_engine(database_url)


@pytest.mark.parametrize(
    "kind",
    [
        "web_search_provider",
        "image_source_provider",
        "embedding_provider",
        "rerank_provider",
        "vector_store_provider",
        "openai-compatible",
        "openai_compatible",
    ],
)
def test_save_connection_accepts_supported_runtime_and_compatible_kinds(
    tmp_path: Path, kind: str
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    service = ProviderConnectionAdminService(database_url, _settings(database_url))
    try:
        service.save_connection(
            {
                "connection_id": "supported_kind",
                "provider_id": "custom_provider",
                "provider_type": kind,
                "kind": kind,
                "enabled": False,
            }
        )
        with get_session(database_url) as session:
            row = session.get(ProviderConnection, "supported_kind")
            assert row is not None
            assert row.config_json["kind"] == kind
    finally:
        dispose_engine(database_url)


@pytest.mark.parametrize("kind", ["OPENAI_COMPATIBLE", "OpenAI-Compatible"])
def test_save_connection_preserves_case_insensitive_kind_on_resave(
    tmp_path: Path, kind: str
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    settings = _settings(database_url)
    service = ProviderConnectionAdminService(database_url, settings)
    payload = {
        "connection_id": "mixed_case_kind",
        "provider_id": "custom_provider",
        "provider_type": "openai_compatible",
        "kind": kind,
        "secretless": True,
    }
    try:
        service.save_connection(payload)
        service.save_connection(payload, connection_id="mixed_case_kind")
        with get_session(database_url) as session:
            row = session.get(ProviderConnection, "mixed_case_kind")
            assert row is not None
            assert row.config_json["kind"] == kind
            assert isinstance(
                build_provider_adapter_from_connection(settings, row), OpenAIProviderAdapter
            )
    finally:
        dispose_engine(database_url)
