from __future__ import annotations

import json

import httpx
import pytest

from app.adapters.providers.anthropic import AnthropicProviderAdapter
from app.adapters.providers.base import (
    ProviderCatalogRefreshError,
    ProviderExecutionError,
    ProviderExecutionRequest,
)
from app.adapters.providers.litellm_gateway import LiteLLMGatewayProviderAdapter
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.adapters.providers.registry import (
    build_provider_adapter_from_connection,
    build_provider_adapters,
)
from app.adapters.providers.siliconflow import SiliconFlowProviderAdapter
from app.adapters.providers.tei import TEIProviderAdapter
from app.core.config import Settings
from app.core.models import ProviderConnection
from app.core.secrets import encrypt_provider_connection_secret


def _build_request(
    *,
    execution_kind: str,
    endpoint_variant: str,
    model_id: str,
    input_payload: dict[str, object],
) -> ProviderExecutionRequest:
    return ProviderExecutionRequest(
        run_id="run_hosted_upstream_provider_test",
        site_id="site_alpha",
        ability_name="npcink-abilities-toolkit/build-article-block-plan",
        profile_id="text.balanced",
        execution_kind=execution_kind,
        model_id=model_id,
        instance_id=f"{endpoint_variant}-instance",
        endpoint_variant=endpoint_variant,
        trace_id="trace_hosted_upstream_provider_test",
        input_payload=input_payload,
        policy={},
        timeout_ms=5_000,
        price_input=0.4,
        price_output=1.6,
    )


@pytest.mark.parametrize(("adapter_type", "path"), [
    (OpenAIProviderAdapter, "/models"),
    (AnthropicProviderAdapter, "/v1/models"),
    (LiteLLMGatewayProviderAdapter, "/model/info"),
])
@pytest.mark.parametrize(("status", "body", "failure", "detail"), [
    (0, "", "timeout", "timed out"),
    (-1, "", "network_error", "offline"),
    (503, '{"error":{"message":"busy"}}', "http_503", "503: busy"),
    (200, "not-json", "invalid_response", "not valid JSON"),
    (200, "[]", "invalid_response", "missing data list"),
    (200, '{"data":[null,{}]}', "invalid_response", "no usable models"),
])
def test_catalog_failure_is_not_a_sample_or_execution_retry(
    adapter_type: type[OpenAIProviderAdapter], path: str, status: int, body: str,
    failure: str, detail: str,
) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if status == 0:
            raise httpx.ReadTimeout("late")
        if status < 0:
            raise httpx.ConnectError("offline")
        return httpx.Response(status, text=body)

    adapter = adapter_type(
        base_url="https://mock.invalid", api_key="test", transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ProviderCatalogRefreshError, match=detail) as exc:
        adapter.fetch_catalog()
    assert (exc.value.provider_id, exc.value.failure_type) == (adapter.provider_id, failure)
    assert calls == [("GET", path)]


def test_litellm_provider_fetches_model_info_and_executes_with_raw_model_id() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            assert request.url.path.endswith("/model/info")
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "model_name": "openai/gpt-4.1-mini",
                            "litellm_params": {
                                "model": "openai/gpt-4.1-mini",
                                "custom_llm_provider": "openai",
                            },
                            "model_info": {
                                "mode": "chat",
                                "supports_function_calling": True,
                            },
                        }
                    ]
                },
            )

        assert request.url.path.endswith("/chat/completions")
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["model"] == "gpt-4.1-mini"
        return httpx.Response(
            200,
            json={
                "model": "gpt-4.1-mini",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "gateway ok"},
                    }
                ],
                "usage": {"prompt_tokens": 8, "completion_tokens": 4},
            },
        )

    adapter = LiteLLMGatewayProviderAdapter(
        base_url="http://litellm.local",
        transport=httpx.MockTransport(handler),
    )

    snapshot = adapter.fetch_catalog()
    assert [model.model_id for model in snapshot.models] == ["litellm/gpt-4.1-mini"]
    assert snapshot.models[0].raw_json["upstream_model_id"] == "gpt-4.1-mini"

    result = adapter.execute(
        _build_request(
            execution_kind="text",
            endpoint_variant="chat_completions",
            model_id="litellm/gpt-4.1-mini",
            input_payload={"messages": [{"role": "user", "content": "hello"}]},
        )
    )
    assert result.output["output_text"] == "gateway ok"


def test_vllm_provider_works_without_api_key_and_namespaces_model_ids() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in {key.lower(): value for key, value in request.headers.items()}
        if request.method == "GET":
            assert request.url.path.endswith("/models")
            return httpx.Response(
                200,
                json={"data": [{"id": "Qwen/Qwen2.5-7B-Instruct", "context_window": 32768}]},
            )

        payload = json.loads(request.content.decode("utf-8"))
        assert payload["model"] == "Qwen/Qwen2.5-7B-Instruct"
        return httpx.Response(
            200,
            json={
                "model": "Qwen/Qwen2.5-7B-Instruct",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "vllm ok"},
                    }
                ],
                "usage": {"prompt_tokens": 6, "completion_tokens": 3},
            },
        )

    adapter = build_provider_adapter_from_connection(
        Settings(_env_file=None, environment="test"),
        ProviderConnection(
            connection_id="local-qwen", provider_type="vllm", base_url="http://vllm.local/v1",
            config_json={"secretless": True},
        ),
    )
    assert isinstance(adapter, OpenAIProviderAdapter)
    assert not adapter.prompt_cache_affinity_enabled
    adapter.transport = httpx.MockTransport(handler)

    snapshot = adapter.fetch_catalog()
    assert snapshot.provider_id == "local-qwen"
    assert snapshot.adapter_type == "vllm"
    assert [model.model_id for model in snapshot.models] == ["vllm/Qwen/Qwen2.5-7B-Instruct"]

    result = adapter.execute(
        _build_request(
            execution_kind="text",
            endpoint_variant="chat_completions",
            model_id="vllm/Qwen/Qwen2.5-7B-Instruct",
            input_payload={"messages": [{"role": "user", "content": "hello"}]},
        )
    )
    assert result.output["output_text"] == "vllm ok"


def test_tei_provider_uses_configured_catalog_and_embeddings_endpoint() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/embeddings")
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["model"] == "BAAI/bge-m3"
        assert payload["input"] == "hello embeddings"
        return httpx.Response(
            200,
            json={
                "model": "BAAI/bge-m3",
                "data": [{"embedding": [0.1, 0.2, 0.3]}],
                "usage": {"prompt_tokens": 3},
            },
        )

    adapter = TEIProviderAdapter(
        base_url="http://tei.local",
        model_ids=["BAAI/bge-m3"],
        transport=httpx.MockTransport(handler),
    )

    snapshot = adapter.fetch_catalog()
    assert [model.model_id for model in snapshot.models] == ["tei/BAAI/bge-m3"]
    assert snapshot.models[0].feature == "embedding"

    result = adapter.execute(
        _build_request(
            execution_kind="embedding",
            endpoint_variant="embeddings",
            model_id="tei/BAAI/bge-m3",
            input_payload={"text": "hello embeddings"},
        )
    )
    assert result.output["dimensions"] == 3


def test_siliconflow_provider_executes_openai_compatible_embeddings() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/embeddings")
        assert request.headers["Authorization"] == "Bearer sf-key"
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["model"] == "BAAI/bge-m3"
        assert payload["input"] == "hello embeddings"
        return httpx.Response(
            200,
            json={
                "model": "BAAI/bge-m3",
                "data": [{"embedding": [0.1, 0.2, 0.3]}],
                "usage": {"prompt_tokens": 3},
            },
        )

    adapter = SiliconFlowProviderAdapter(
        api_key="sf-key",
        transport=httpx.MockTransport(handler),
    )

    result = adapter.execute(
        _build_request(
            execution_kind="embedding",
            endpoint_variant="embeddings",
            model_id="siliconflow/BAAI/bge-m3",
            input_payload={"text": "hello embeddings"},
        )
    )
    assert result.output["dimensions"] == 3


def test_siliconflow_image_generation_uses_images_list_without_forcing_response_format() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/images/generations")
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["model"] == "Tongyi-MAI/Z-Image-Turbo"
        assert payload["prompt"] == "An editorial landscape"
        assert payload["image_size"] == "512x512"
        assert "response_format" not in payload
        return httpx.Response(
            200,
            json={
                "model": "Tongyi-MAI/Z-Image-Turbo",
                "images": [{"url": "https://images.siliconflow.test/generated.png"}],
            },
        )

    adapter = SiliconFlowProviderAdapter(
        api_key="sf-key",
        image_output_hosts=["images.siliconflow.test"],
        transport=httpx.MockTransport(handler),
    )
    result = adapter.execute(
        _build_request(
            execution_kind="image_generation",
            endpoint_variant="image_generations",
            model_id="siliconflow/Tongyi-MAI/Z-Image-Turbo",
            input_payload={"prompt": "An editorial landscape"},
        )
    )

    assert result.output == {
        "model_id": "Tongyi-MAI/Z-Image-Turbo",
        "candidate_count": 1,
        "usage": {},
    }
    assert len(result.media_candidates) == 1
    candidate = result.media_candidates[0]
    assert candidate.source_url == "https://images.siliconflow.test/generated.png"
    assert candidate.image_output_hosts == ("images.siliconflow.test",)


@pytest.mark.parametrize(
    ("options", "size"),
    [
        ({"aspect_ratio": "16:9", "resolution": "medium"}, "1024x576"),
        ({"aspect_ratio": "3:4", "resolution": "medium"}, "768x1024"),
        ({"aspect_ratio": "1:1", "resolution": "low"}, "512x512"),
        ({"aspect_ratio": "1:1", "resolution": "high"}, "1536x1536"),
        ({"size": "512x512"}, "512x512"),
        ({"extra": {"image_size": "1024x1024", "batch_size": 1}}, "1024x1024"),
    ],
)
def test_siliconflow_z_image_translates_platform_dimensions(options: dict, size: str) -> None:
    adapter = SiliconFlowProviderAdapter(api_key="sf-key", image_response_format="url")
    path, payload = adapter._build_http_request(
        _build_request(
            execution_kind="image_generation",
            endpoint_variant="image_generations",
            model_id="siliconflow/Tongyi-MAI/Z-Image-Turbo",
            input_payload={"prompt": "An editorial landscape", "n": 1, **options},
        )
    )
    assert path == "/images/generations"
    assert payload == {
        "model": "Tongyi-MAI/Z-Image-Turbo",
        "prompt": "An editorial landscape",
        "image_size": size,
    }


@pytest.mark.parametrize("options", [{"n": 2}, {"n": True}, {"size": "99999x99999"}])
def test_siliconflow_z_image_rejects_unsupported_work_before_dispatch(options: dict) -> None:
    adapter = SiliconFlowProviderAdapter(api_key="sf-key")
    with pytest.raises(ProviderExecutionError) as error:
        adapter._build_http_request(
            _build_request(
                execution_kind="image_generation",
                endpoint_variant="image_generations",
                model_id="siliconflow/Tongyi-MAI/Z-Image-Turbo",
                input_payload={"prompt": "An editorial landscape", **options},
            )
        )
    assert error.value.error_code == "provider.unsupported_operation"


def test_openrouter_provider_sets_router_headers_and_namespaces_model_ids() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer or-key"
        assert request.headers["HTTP-Referer"] == "https://magick.example.com"
        assert request.headers["X-Title"] == "Npcink AI Cloud"
        return httpx.Response(
            200,
            json={"data": [{"id": "openai/gpt-4.1-mini"}]},
        )

    settings = Settings(_env_file=None, environment="test")
    adapter = build_provider_adapter_from_connection(
        settings,
        ProviderConnection(
            connection_id="router", provider_type="openrouter",
            config_json={"site_url": "https://magick.example.com"},
            secret_ciphertext=encrypt_provider_connection_secret("or-key", settings=settings),
        ),
    )
    assert isinstance(adapter, OpenAIProviderAdapter)
    assert not adapter.prompt_cache_affinity_enabled
    adapter.transport = httpx.MockTransport(handler)

    snapshot = adapter.fetch_catalog()
    assert snapshot.provider_id == "router"
    assert snapshot.adapter_type == "openrouter"
    assert [model.model_id for model in snapshot.models] == ["openrouter/openai/gpt-4.1-mini"]


def test_provider_registry_does_not_register_optional_upstreams_from_env_flags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Old deployments may still export these without an endpoint or a key.
    for name in ("LITELLM", "VLLM", "OPENROUTER"):
        monkeypatch.setenv(f"NPCINK_CLOUD_{name}_PROVIDER_ENABLED", "true")
    settings = Settings(
        _env_file=None,
        environment="development",
        openai_sample_catalog_profile="free-gpt55",
        tei_provider_enabled=True,
        tei_base_url="http://tei.local",
        tei_model_ids="BAAI/bge-m3, jinaai/jina-embeddings-v3",
        siliconflow_provider_enabled=True,
        siliconflow_api_key="sf-key",
    )

    providers = build_provider_adapters(settings)

    assert isinstance(providers["openai"], OpenAIProviderAdapter)
    assert providers["openai"].sample_catalog_profile == "free-gpt55"
    assert "litellm" not in providers
    assert "vllm" not in providers
    assert "tei" not in providers
    assert "openrouter" not in providers
    assert "siliconflow" not in providers


def test_provider_registry_omits_default_openai_without_credentials_outside_dev_test() -> None:
    production_settings = Settings(
        _env_file=None,
        environment="production",
        database_url="sqlite+pysqlite:///:memory:",
        redis_url="redis://localhost:6379/0",
        internal_auth_token="npcink-cloud-internal-prod-token-32b",
        admin_key_sha256="a" * 64,
        admin_session_secret="npcink-cloud-ops-session-secret-prod-32b",
        portal_jwt_secret="npcink-cloud-portal-jwt-secret-prod-32b",
        browser_origin_allowlist="https://cloud.example.com",
        trusted_host_allowlist="cloud.example.com",
    )

    providers = build_provider_adapters(production_settings)

    assert "openai" not in providers
