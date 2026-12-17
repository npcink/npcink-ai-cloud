from __future__ import annotations

import base64
import json
from typing import Any

import httpx
import pytest

from app.adapters.providers import openai as openai_provider
from app.adapters.providers.base import ProviderExecutionError, ProviderExecutionRequest
from app.adapters.providers.compatibility import NormalizedProviderUsage
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.adapters.providers.siliconflow import SiliconFlowProviderAdapter
from app.domain.hosted_model_defaults import GROK_IMAGINE_IMAGE_MODEL_ID


@pytest.mark.parametrize("endpoint", ["responses", "chat_completions"])
@pytest.mark.parametrize("model", ["Qwen3-VL:2b", "qwen4-max"])
def test_legacy_think_switch_is_specific_to_the_runtime_model(endpoint: str, model: str) -> None:
    adapter = OpenAIProviderAdapter(model_namespace_prefix="qwen3-vl-gateway")
    path, payload = adapter._build_http_request(_build_request(
        execution_kind="text", endpoint_variant=endpoint, model_id=f"qwen3-vl-gateway/{model}",
        input_payload={
            "input": "Describe", "temperature": 0, "max_tokens": 41, "max_output_tokens": 42,
            "extra": {"reasoning_effort": "low"},
        },
    ))
    assert payload["model"] == model and payload["temperature"] == 0
    assert payload["reasoning_effort"] == "low"
    if model == "Qwen3-VL:2b":
        assert payload["think"] is False
    else:
        assert "think" not in payload
    if endpoint == "responses":
        assert path == "/responses" and payload["max_output_tokens"] == 42
        assert "max_tokens" not in payload and "messages" not in payload
    else:
        assert path == "/chat/completions" and payload["max_tokens"] == 41
        assert "max_output_tokens" not in payload and "input" not in payload


@pytest.mark.parametrize("effort", ["none", "high"])
def test_deepseek_chat_preserves_explicit_provider_reasoning_effort(effort: str) -> None:
    adapter = OpenAIProviderAdapter(default_reasoning_effort=effort)
    request = _build_request(
        execution_kind="text",
        endpoint_variant="chat_completions",
        model_id="deepseek-v4-flash",
        input_payload={
            "input": "标题",
            "metadata": {
                "source_surface": "wordpress_ai_connector",
                "task": "text_generation",
            },
        },
    )
    request.ability_name = "npcink-cloud/connector-runtime"
    _, payload = adapter._build_http_request(request)
    assert payload["reasoning_effort"] == effort
    assert "thinking" not in payload


@pytest.mark.parametrize(
    "endpoint_variant,explicit",
    [
        ("responses", {"reasoning": {"effort": "high"}}),
        ("chat_completions", {"thinking": {"type": "enabled"}}),
    ],
)
def test_deepseek_preserves_explicit_request_reasoning(
    endpoint_variant: str, explicit: dict[str, object]
) -> None:
    request = _build_request(
        execution_kind="text",
        endpoint_variant=endpoint_variant,
        model_id="deepseek-v4-flash",
        input_payload={
            "input": "标题",
            "extra": explicit,
            "metadata": {"source_surface": "wordpress_ai_connector", "task": "text_generation"},
        },
    )
    request.ability_name = "npcink-cloud/connector-runtime"
    _, payload = OpenAIProviderAdapter()._build_http_request(request)
    for key, value in explicit.items():
        assert payload[key] == value
    assert ("thinking" in payload) == ("thinking" in explicit)
    assert ("reasoning" in payload) == ("reasoning" in explicit)
    assert "reasoning_effort" not in payload


@pytest.mark.parametrize("endpoint_variant", ["responses", "chat_completions"])
def test_standard_wordpress_text_does_not_impose_deepseek_reasoning(endpoint_variant: str) -> None:
    request = _build_request(
        execution_kind="text",
        endpoint_variant=endpoint_variant,
        model_id="deepseek-v4-flash",
        input_payload={
            "input": "Host-owned prompt",
            "metadata": {"source_surface": "wordpress_ai_connector", "task": "text_generation"},
        },
    )
    request.ability_name = "npcink-cloud/connector-runtime"
    _, payload = OpenAIProviderAdapter()._build_http_request(request)
    assert not {"reasoning", "thinking", "reasoning_effort"} & payload.keys()


@pytest.mark.parametrize("finish_reason", ["length", "max_tokens", "content_filter", None])
def test_chat_completions_incomplete_or_missing_finish_reason_fails_closed(
    finish_reason: str | None,
) -> None:
    choice = {"message": {"role": "assistant", "content": "partial answer"}}
    if finish_reason is not None:
        choice["finish_reason"] = finish_reason
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="mock-key",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={
                    "model": "gpt-6.2-sol",
                    "choices": [choice],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 34},
                },
            )
        ),
    )
    with pytest.raises(ProviderExecutionError) as error:
        adapter.execute(_build_request(
            execution_kind="text",
            endpoint_variant="chat_completions",
            model_id="gpt-6.2-sol",
            input_payload={"messages": [{"role": "user", "content": "Answer"}]},
        ))
    assert error.value.error_code == "provider.output_contract_invalid"
    assert error.value.tokens_in == 12
    assert error.value.tokens_out == 34
    assert error.value.usage_context["finish_reason"] == (finish_reason or "missing")


def test_chat_completions_complete_finish_reason_returns_result() -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="mock-key",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={
                    "model": "gpt-6.2-sol",
                    "choices": [{
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "complete"},
                    }],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 3},
                },
            )
        ),
    )
    result = adapter.execute(_build_request(
        execution_kind="text",
        endpoint_variant="chat_completions",
        model_id="gpt-6.2-sol",
        input_payload={"messages": [{"role": "user", "content": "Answer"}]},
    ))
    assert result.finish_reason == "stop"
    assert result.output["output_text"] == "complete"


def test_flash_responses_default_keeps_output_limit_and_rejects_incomplete() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.deepseek.com/responses"
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={
            "status": "incomplete",
            "incomplete_details": {"reason": "max_output_tokens"},
            "usage": {"input_tokens": 539, "output_tokens": 663},
        })

    adapter = OpenAIProviderAdapter(
        base_url="https://api.deepseek.com/", api_key="mock-key",
        default_reasoning_effort="none", transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ProviderExecutionError) as error:
        adapter.execute(_build_request(
            execution_kind="text", endpoint_variant="responses", model_id="deepseek-flash",
            input_payload={"input": "摘要", "max_output_tokens": 663},
        ))
    assert error.value.error_code == "provider.output_contract_invalid"
    assert error.value.tokens_out == 663
    assert len(sent) == 1
    assert sent[0]["reasoning"] == {"effort": "none"}
    assert sent[0]["max_output_tokens"] == 663
    assert not {"thinking", "reasoning_effort", "max_tokens"}.intersection(sent[0])


@pytest.mark.parametrize("options, expected", [
    ({"params": {"thinking": {"budget": "high"}}}, {"reasoning": {"effort": "high"}}),
    ({"thinking": {}}, {}),
    ({"extra": {"reasoning": {"effort": "max"}}}, {"reasoning": {"effort": "max"}}),
    ({"extra": {"reasoning": None}}, {"reasoning": None}),
    ({"extra": {"thinking": {"type": "enabled"}}}, {"thinking": {"type": "enabled"}}),
    ({"extra": {"reasoning_effort": "low"}}, {"reasoning_effort": "low"}),
    ({"extra": {"think": True}}, {"think": True}),
    ({"extra": {"max_reasoning_tokens": 50}}, {"max_reasoning_tokens": 50}),
])
def test_flash_responses_default_never_overwrites_explicit_options(
    options: dict[str, object], expected: dict[str, object],
) -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://api.deepseek.com", default_reasoning_effort="none",
    )
    _, payload = adapter._build_http_request(_build_request(
        execution_kind="text", endpoint_variant="responses", model_id="deepseek-flash",
        input_payload={"input": "test", **options},
    ))
    assert payload == {"model": "deepseek-flash", "input": "test", **expected}


@pytest.mark.parametrize("budget", [48, 140])
def test_deepseek_incomplete_keeps_reasoning_usage_and_fails_closed(budget: int) -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="mock-key",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={
                    "status": "incomplete",
                    "incomplete_details": {"reason": "max_output_tokens"},
                    "output": [{"type": "reasoning", "summary": []}],
                    "usage": {
                        "input_tokens": 925,
                        "output_tokens": budget,
                        "output_tokens_details": {"reasoning_tokens": budget},
                    },
                },
            )
        ),
    )
    request = _build_request(
        execution_kind="text",
        endpoint_variant="responses",
        model_id="deepseek/deepseek-v4-flash",
        input_payload={
            "input": "标题",
            "max_output_tokens": budget,
            "extra": {"reasoning": {"effort": "high"}},
            "metadata": {"source_surface": "wordpress_ai_connector", "task": "text_generation"},
        },
    )
    request.ability_name = "npcink-cloud/connector-runtime"
    with pytest.raises(ProviderExecutionError) as error:
        adapter.execute(request)
    assert error.value.error_code == "provider.output_contract_invalid"
    assert error.value.tokens_in == 925
    assert error.value.tokens_out == budget
    assert error.value.usage_context["reasoning_tokens"] == budget
    assert error.value.reported_usage == NormalizedProviderUsage(925, budget, 925, 0, 0, budget)
    assert error.value.usage_context["response_status"] == "incomplete"
    assert error.value.cost > 0


def test_openai_chat_projection_prefers_complete_input_over_source_text() -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key")

    messages = adapter._resolve_chat_messages(
        {
            "input": "Apply the editorial notes.\n\nScene input:\nOriginal paragraph.",
            "text": "Original paragraph.",
        }
    )

    assert messages == [
        {
            "role": "user",
            "content": "Apply the editorial notes.\n\nScene input:\nOriginal paragraph.",
        }
    ]


def test_openai_adapter_fetches_catalog_over_http() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models")
        assert request.headers["Authorization"] == "Bearer test-api-key"
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "gpt-4.1-mini",
                        "context_window": 128000,
                        "pricing": {
                            "cache_read_per_million": 0.04,
                            "cache_write_per_million": 0.4,
                        },
                    },
                    {
                        "id": "gpt-4.1",
                        "context_window": 128000,
                        "input_modalities": ["text", "image"],
                    },
                    {
                        "id": "text-embedding-3-small",
                        "context_window": 8192,
                    },
                    {
                        "id": GROK_IMAGINE_IMAGE_MODEL_ID,
                    },
                ]
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    snapshot = adapter.fetch_catalog()

    assert snapshot.provider_id == "openai"
    assert [model.model_id for model in snapshot.models] == [
        "gpt-4.1-mini",
        "gpt-4.1",
        GROK_IMAGINE_IMAGE_MODEL_ID,
        "text-embedding-3-small",
    ]
    assert snapshot.models[0].instances[0].endpoint_variant == "chat_completions"
    assert snapshot.models[0].instances[0].capability_tags == ["text", "balanced"]
    assert snapshot.models[0].raw_json["runtime_pricing"] == {
        "cache_read": 0.04,
        "cache_write": 0.4,
    }
    assert snapshot.models[1].feature == "vision"
    assert snapshot.models[1].instances[0].endpoint_variant == "chat_completions"
    assert snapshot.models[2].feature == "image_generation"
    assert snapshot.models[2].instances[0].endpoint_variant == "image_generations"
    assert snapshot.models[3].feature == "embedding"
    assert snapshot.models[3].instances[0].endpoint_variant == "embeddings"


@pytest.mark.parametrize("model_id,tier", [
    ("sample-pro", "quality"), ("sample-flash", "balanced"), ("sample-mini", "quality"),
])
def test_text_protocol_ignores_tier_name_and_upstream_endpoint(model_id: str, tier: str) -> None:
    payload = {"id": model_id, "tier": tier, "endpoint_variant": "responses"}
    for declaration, expected in [
        ({}, "chat_completions"),
        ({"endpoint_variant": "responses"}, "chat_completions"),
        ({"endpoint_variant": "responses", "source": "operator", "revision": "1"}, "responses"),
    ]:
        adapter = OpenAIProviderAdapter(
            model_namespace_prefix="custom", model_metadata_overrides={model_id: declaration},
        )
        seed = adapter._build_catalog_model_seed(payload)
        assert seed is not None and seed.instances[0].endpoint_variant == expected
        assert tier in seed.instances[0].capability_tags
        path, body = adapter._build_http_request(_build_request(
            execution_kind="text", endpoint_variant=seed.instances[0].endpoint_variant,
            model_id=seed.model_id, input_payload={"input": "example"},
        ))
        assert path.endswith("responses" if expected == "responses" else "chat/completions")
        assert body["model"] == model_id


@pytest.mark.parametrize("endpoint", ["responses", "ollama_chat"])
def test_stale_text_protocol_rejected_without_dispatch(endpoint: str) -> None:
    overrides = {"custom/model": {
        "endpoint_variant": "chat_completions", "source": "ops", "revision": "1",
    }} if endpoint == "responses" else {}
    adapter = OpenAIProviderAdapter(
        model_namespace_prefix="custom", model_metadata_overrides=overrides,
    )
    with pytest.raises(ProviderExecutionError, match="endpoint") as error:
        adapter.execute(_build_request(
            execution_kind="text", endpoint_variant=endpoint, model_id="custom/model",
            input_payload={"input": "example"},
        ))
    assert not error.value.retryable


@pytest.mark.parametrize(("payload", "feature"), [
    ({"id": "vendor-vl", "mode": "text"}, "text"),
    ({"id": "private-name", "metadata": {"mode": "embedding"}}, "embedding"),
    ({"id": "gpt-image-encoder", "capabilities": ["embeddings"]}, "embedding"),
    ({"id": "private-name", "metadata": {"input_modalities": ["text", "image"]}}, "vision"),
    ({"id": "model-embedding", "metadata": {"output_modalities": ["image"]}}, "image_generation"),
    ({"id": "vendor-vl", "feature": "text", "mode": "vision"}, "text"),
    ({"id": "vendor-vl", "mode": "unknown", "capability_tags": None}, "vision"),
])
def test_catalog_declarations_precede_model_name_hints(payload: dict, feature: str) -> None:
    seed = OpenAIProviderAdapter()._build_catalog_model_seed(payload)
    assert seed is not None and seed.feature == feature
    assert seed.instances[0].capability_tags[0] == feature


def test_openai_adapter_classifies_qwen_vl_catalog_models_as_vision() -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="",
        allow_http_without_api_key=True,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={"data": [{"id": "qwen3-vl:2b"}]},
            )
        ),
    )

    model = adapter.fetch_catalog().models[0]

    assert model.feature == "vision"
    assert model.instances[0].endpoint_variant == "chat_completions"
    assert model.instances[0].capability_tags[0] == "vision"


@pytest.mark.parametrize("declared", [True, False])
def test_ollama_native_catalog_route_requires_operator_evidence_and_survives_refresh(
    declared: bool,
) -> None:
    override = {"endpoint_variant": "ollama_chat"}
    if declared:
        override.update(source="m4_preview_operator_config", revision="native-chat-v1")
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        model_metadata_overrides={"qwen3.5:9b": override},
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={
            "data": [{"id": "qwen3.5:9b", "endpoint_variant": "ollama_chat"}],
        })),
    )
    for _ in range(2):
        model = adapter.fetch_catalog().models[0]
        assert model.instances[0].endpoint_variant == (
            "ollama_chat" if declared else "chat_completions"
        )


@pytest.mark.parametrize("response_format,expected", [
    ({"type": "json_object"}, "json"),
    ({"type": "json_schema", "json_schema": {"schema": {"type": "object"}}},
     {"type": "object"}),
])
def test_ollama_native_text_disables_thinking_and_preserves_structured_output(
    response_format: dict[str, object], expected: object,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        payload = json.loads(request.content)
        assert payload["think"] is False
        assert payload["format"] == expected
        assert payload["options"]["num_predict"] == 512
        assert "reasoning_effort" not in payload
        return httpx.Response(200, json={
            "model": "qwen3.5:9b", "done": True, "done_reason": "stop",
            "message": {"role": "assistant", "content": '{"title":"clear"}'},
            "prompt_eval_count": 20, "eval_count": 8,
        })
    adapter = OpenAIProviderAdapter(
        base_url="http://ollama.example/v1", api_key="test-api-key",
        model_metadata_overrides={"qwen3.5:9b": {
            "endpoint_variant": "ollama_chat", "source": "operator", "revision": "v1",
        }},
        default_reasoning_effort="none", transport=httpx.MockTransport(handler),
    )
    result = adapter.execute(ProviderExecutionRequest(
        run_id="native-text", site_id="local", ability_name="rewrite",
        profile_id="wp-ai.editorial", execution_kind="text", model_id="qwen3.5:9b",
        instance_id="local-qwen", endpoint_variant="ollama_chat", trace_id="native-text",
        input_payload={"messages": [{"role": "user", "content": "Rewrite clearly"}],
                       "params": {"max_tokens": 512, "response_format": response_format}},
        policy={}, timeout_ms=60000,
    ))
    assert result.output["output_text"] == '{"title":"clear"}'
    assert result.tokens_in == 20 and result.tokens_out == 8
    assert "input_tokens_uncached" not in result.usage_context()
    assert result.budget_cost_usd() is None
    assert result.finish_reason == "stop"


def test_openai_adapter_applies_bounded_operator_model_metadata_overrides() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models")
        return httpx.Response(200, json={"data": [{"id": "gateway-model"}]})

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        model_metadata_overrides={
            "gateway-model": {
                "context_window": 64000,
                "feature": "vision",
                "endpoint_variant": "responses",
                "price_input": 1.25,
                "price_output": 5,
                "price_cache_read": 0.125,
                "price_cache_write": 1.25,
                "source": "gateway billing console",
                "revision": "2026-07-25",
                "ignored_nested": {"secret": "must-not-project"},
            }
        },
        transport=httpx.MockTransport(handler),
    )

    model = adapter.fetch_catalog().models[0]

    assert model.context_window == 64000
    assert model.feature == "vision"
    assert model.instances[0].endpoint_variant == "responses"
    assert model.instances[0].capability_tags[0] == "vision"
    assert model.price_input == 1.25
    assert model.price_output == 5.0
    assert model.raw_json["runtime_pricing"] == {
        "cache_read": 0.125,
        "cache_write": 1.25,
    }
    assert model.raw_json["operator_metadata_override"] == {
        "source": "gateway billing console",
        "revision": "2026-07-25",
    }
    assert "ignored_nested" not in model.raw_json


@pytest.mark.parametrize("raw_override", [False, True])
def test_model_override_prefers_whole_upstream_record_before_catalog_id(raw_override: bool) -> None:
    overrides: dict[str, dict[str, object]] = {
        "gateway/model": {
            "feature": "vision", "source": "saved", "revision": "v1", "context_window": 4096,
        },
    }
    if raw_override:
        overrides["model"] = {"feature": "text", "source": "current", "revision": "v2"}
    adapter = OpenAIProviderAdapter(
        model_namespace_prefix="gateway", model_metadata_overrides=overrides,
    )
    model = adapter._build_catalog_model_seed({
        "id": "model", "context_window": 1024, "capability_tags": ["vision", "text", "custom"],
    })
    assert model is not None
    assert model.model_id == "gateway/model"
    assert model.context_window == (1024 if raw_override else 4096)
    evidence = model.raw_json["operator_metadata_override"]
    assert evidence["revision"] == ("v2" if raw_override else "v1")
    assert model.instances[0].capability_tags == (
        ["text", "balanced", "custom"]
        if raw_override else ["vision", "default", "quality", "custom"]
    )


def test_openai_adapter_requires_evidence_for_feature_override() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models")
        return httpx.Response(200, json={"data": [{"id": "gateway-model"}]})

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        model_metadata_overrides={
            "gateway-model": {
                "feature": "vision",
                "context_window": 64000,
            }
        },
        transport=httpx.MockTransport(handler),
    )

    model = adapter.fetch_catalog().models[0]

    assert model.feature == "text"
    assert model.instances[0].endpoint_variant == "chat_completions"
    assert model.instances[0].capability_tags == ["text", "balanced"]
    assert adapter.model_metadata_overrides == {
        "gateway-model": {"context_window": 64000}
    }


def test_openai_adapter_classifies_bge_catalog_models_as_embeddings() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models")
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "BAAI/bge-m3",
                        "context_window": 8192,
                    }
                ]
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    snapshot = adapter.fetch_catalog()

    assert snapshot.models[0].model_id == "BAAI/bge-m3"
    assert snapshot.models[0].feature == "embedding"
    assert snapshot.models[0].raw_json["tier"] == "default"
    assert snapshot.models[0].instances[0].endpoint_variant == "embeddings"
    assert snapshot.models[0].instances[0].capability_tags == ["embedding", "default"]


def test_openai_adapter_classifies_kolors_catalog_models_as_image_generation() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models")
        return httpx.Response(200, json={"data": [{"id": "Kwai-Kolors/Kolors"}]})

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        model_namespace_prefix="siliconflow",
        transport=httpx.MockTransport(handler),
    )

    model = adapter.fetch_catalog().models[0]

    assert model.model_id == "siliconflow/Kwai-Kolors/Kolors"
    assert model.feature == "image_generation"
    assert model.instances[0].endpoint_variant == "image_generations"
    assert model.instances[0].capability_tags == [
        "image_generation",
        "default",
        "quality",
    ]


def test_openai_adapter_rejects_sample_catalog_when_fallback_is_disabled() -> None:
    adapter = OpenAIProviderAdapter(
        allow_sample_catalog=False,
        allow_sample_execution=False,
    )

    try:
        adapter.fetch_catalog()
    except RuntimeError as error:
        assert "configured upstream credentials" in str(error)
    else:
        raise AssertionError("expected runtime error")


def test_openai_adapter_free_gpt55_sample_catalog_profile() -> None:
    adapter = OpenAIProviderAdapter(sample_catalog_profile="free-gpt55")

    snapshot = adapter.fetch_catalog()

    assert snapshot.models[0].model_id == "gpt-5.5"
    assert snapshot.models[0].price_input == 0.0
    assert snapshot.models[0].price_output == 0.0
    assert snapshot.models[0].instances[0].instance_id == "openai-global-free-gpt55"
    assert snapshot.models[0].instances[0].endpoint_variant == "responses"
    assert "free-gpt55" in snapshot.models[0].instances[0].capability_tags
    assert "hosted-free" in snapshot.models[0].instances[0].capability_tags


def test_openai_adapter_sample_catalog_includes_hosted_image_generation() -> None:
    adapter = OpenAIProviderAdapter()

    snapshot = adapter.fetch_catalog()
    model = next(item for item in snapshot.models if item.model_id == GROK_IMAGINE_IMAGE_MODEL_ID)

    assert model.feature == "image_generation"
    assert model.instances[0].endpoint_variant == "image_generations"
    assert "z-image" in model.instances[0].capability_tags
    assert model.raw_json is not None
    assert "response_formats" not in model.raw_json


def test_openai_adapter_rejects_non_exact_image_output_hosts() -> None:
    with pytest.raises(ValueError, match="exact host names"):
        OpenAIProviderAdapter(image_output_hosts=["*.provider.example"])


def test_openai_adapter_tags_free_gpt55_from_http_catalog() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models")
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "gpt-5.5",
                        "context_window": 256000,
                        "metadata": {"commercial_tier": "free"},
                    }
                ]
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    snapshot = adapter.fetch_catalog()

    assert snapshot.models[0].model_id == "gpt-5.5"
    assert "free-gpt55" in snapshot.models[0].instances[0].capability_tags
    assert "hosted-free" in snapshot.models[0].instances[0].capability_tags


def test_openai_adapter_executes_chat_with_hosted_params_tools_and_thinking() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        assert request.url.path.endswith("/chat/completions")
        assert payload["temperature"] == 0.2
        assert payload["max_tokens"] == 123
        assert payload["top_p"] == 0.9
        assert payload["response_format"] == {"type": "json_object"}
        assert payload["tools"][0]["function"]["name"] == "lookup_docs"
        assert payload["tool_choice"] == {
            "type": "function",
            "function": {"name": "lookup_docs"},
        }
        assert payload["metadata"] == {"purpose": "contract"}
        assert payload["parallel_tool_calls"] is False
        assert payload["reasoning"] == {"effort": "medium", "max_reasoning_tokens": 64}
        assert payload["max_reasoning_tokens"] == 64
        return httpx.Response(
            200,
            json={
                "model": "gpt-4.1-mini",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "ok"},
                    }
                ],
                "usage": {"prompt_tokens": 8, "completion_tokens": 3},
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    result = adapter.execute(
        _build_request(
            execution_kind="text",
            endpoint_variant="chat_completions",
            model_id="gpt-4.1-mini",
            input_payload={
                "messages": [{"role": "user", "content": "hello"}],
                "params": {
                    "temperature": 0.2,
                    "max_tokens": 123,
                    "top_p": 0.9,
                    "response_format": {"type": "json_object"},
                    "metadata": {"purpose": "contract"},
                    "parallel_tool_calls": False,
                },
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "lookup_docs",
                            "description": "Look up docs",
                            "parameters": {"type": "object"},
                        },
                    }
                ],
                "tool_choice": {
                    "type": "function",
                    "function": {"name": "lookup_docs"},
                },
                "thinking": {"budget": "medium", "max_reasoning_tokens": 64},
            },
        )
    )

    assert result.output["output_text"] == "ok"


def test_openai_adapter_applies_provider_default_reasoning_effort() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["reasoning_effort"] == "none"
        return httpx.Response(
            200,
            json={
                "model": "qwen3.5:9b",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "正文"},
                    }
                ],
                "usage": {"prompt_tokens": 8, "completion_tokens": 2},
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        default_reasoning_effort="none",
        transport=httpx.MockTransport(handler),
    )

    result = adapter.execute(
        _build_request(
            execution_kind="text",
            endpoint_variant="chat_completions",
            model_id="qwen3.5:9b",
            input_payload={"messages": [{"role": "user", "content": "给出正文"}]},
        )
    )

    assert result.output["output_text"] == "正文"


def test_openai_adapter_does_not_emit_unverified_thinking_defaults() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["reasoning_effort"] == "none"
        assert "thinking" not in payload
        assert "reasoning" not in payload
        return httpx.Response(
            200,
            json={
                "model": "gpt-5.5",
                "choices": [
                    {"finish_reason": "stop", "message": {"role": "assistant", "content": "正文"}}
                ],
                "usage": {"prompt_tokens": 8, "completion_tokens": 2},
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        default_reasoning_effort="none",
        transport=httpx.MockTransport(handler),
    )

    result = adapter.execute(
        _build_request(
            execution_kind="text",
            endpoint_variant="chat_completions",
            model_id="deepseek-flash",
            input_payload={"messages": [{"role": "user", "content": "给出正文"}]},
        )
    )

    assert result.output["output_text"] == "正文"


def test_openai_adapter_does_not_apply_chat_reasoning_default_to_responses() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        assert "reasoning_effort" not in payload
        assert "reasoning" not in payload
        assert "thinking" not in payload
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "status": "completed",
                        "content": [{"type": "output_text", "text": "响应正文"}],
                    }
                ],
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        default_reasoning_effort="none",
        transport=httpx.MockTransport(handler),
    )

    result = adapter.execute(
        _build_request(
            execution_kind="text",
            endpoint_variant="responses",
            model_id="gpt-5.5",
            input_payload={"input": "给出正文"},
        )
    )

    assert result.output["output_text"] == "响应正文"


def test_openai_adapter_request_extra_overrides_provider_default_reasoning_effort() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["reasoning_effort"] == "high"
        return httpx.Response(
            200,
            json={
                "model": "reasoning-model",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "ok"},
                    }
                ],
                "usage": {},
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        default_reasoning_effort="none",
        transport=httpx.MockTransport(handler),
    )

    adapter.execute(
        _build_request(
            execution_kind="text",
            endpoint_variant="chat_completions",
            model_id="reasoning-model",
            input_payload={
                "messages": [{"role": "user", "content": "think"}],
                "params": {"extra": {"reasoning_effort": "high"}},
            },
        )
    )


@pytest.mark.parametrize(
    "model_id", ["gpt-6.1-sol", "gpt-6.1-sol-2026-10-29", "mqzj/gpt-6.1-sol"],
)
@pytest.mark.parametrize(
    "default_effort,expected", [("none", "low"), ("high", "high"), (None, None)],
)
def test_gpt61_sol_uses_supported_connection_reasoning_default(
    model_id: str, default_effort: str | None, expected: str | None,
) -> None:
    adapter = OpenAIProviderAdapter(
        default_reasoning_effort=default_effort, model_namespace_prefix="mqzj",
    )
    _, payload = adapter._build_http_request(_build_request(
        execution_kind="text", endpoint_variant="chat_completions", model_id=model_id,
        input_payload={"messages": [{"role": "user", "content": "Answer from evidence"}]},
    ))
    assert payload.get("reasoning_effort") == expected


@pytest.mark.parametrize("explicit", [
    {"extra": {"reasoning_effort": "none"}},
    {"extra": {"reasoning_effort": "high"}},
    {"extra": {"reasoning": {"effort": "medium"}}},
    {"thinking": {"budget": "medium"}},
])
def test_gpt61_sol_preserves_explicit_reasoning_choices(explicit: dict[str, Any]) -> None:
    adapter = OpenAIProviderAdapter(default_reasoning_effort="none")
    _, payload = adapter._build_http_request(_build_request(
        execution_kind="text", endpoint_variant="chat_completions", model_id="gpt-6.1-sol",
        input_payload={"messages": [{"role": "user", "content": "Answer"}], "params": explicit},
    ))
    extra = explicit.get("extra", {})
    if "reasoning_effort" in extra:
        assert payload["reasoning_effort"] == extra["reasoning_effort"]
    else:
        assert "reasoning_effort" not in payload
        assert payload["reasoning"]["effort"] == "medium"


@pytest.mark.parametrize("model_id", ["gpt-5.5", "gpt-6-sol", "gpt-6.1-sol-custom"])
def test_gpt61_sol_default_does_not_change_other_models(model_id: str) -> None:
    adapter = OpenAIProviderAdapter(default_reasoning_effort="none")
    _, payload = adapter._build_http_request(_build_request(
        execution_kind="text", endpoint_variant="chat_completions", model_id=model_id,
        input_payload={"messages": [{"role": "user", "content": "Answer"}]},
    ))
    assert payload["reasoning_effort"] == "none"


@pytest.mark.parametrize("model_id", ["gpt-6.1-sol", "gpt-6.2-sol"])
def test_sol_chat_does_not_send_reasoning_without_an_explicit_choice(model_id: str) -> None:
    def assert_outbound(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["model"] == model_id
        assert not {"reasoning_effort", "reasoning", "thinking"} & body.keys()
        return httpx.Response(
            200,
            json={
                "choices": [{
                    "finish_reason": "stop",
                    "message": {"content": "ok"},
                }],
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test", transport=httpx.MockTransport(assert_outbound))
    adapter.execute(_build_request(
        execution_kind="text", endpoint_variant="chat_completions", model_id=model_id,
        input_payload={"messages": [{"role": "user", "content": "Answer"}]},
    ))


def test_openai_adapter_rejects_unknown_default_reasoning_effort() -> None:
    with pytest.raises(ValueError, match="default_reasoning_effort"):
        OpenAIProviderAdapter(default_reasoning_effort="disabled")


def _build_request(
    *,
    execution_kind: str,
    endpoint_variant: str,
    model_id: str,
    input_payload: dict[str, object],
) -> ProviderExecutionRequest:
    return ProviderExecutionRequest(
        run_id="run_http_provider_test",
        site_id="site_alpha",
        ability_name="npcink-abilities-toolkit/build-article-block-plan",
        profile_id="text.balanced",
        execution_kind=execution_kind,
        model_id=model_id,
        instance_id=f"{endpoint_variant}-instance",
        endpoint_variant=endpoint_variant,
        trace_id="trace_http_provider_test",
        input_payload=input_payload,
        policy={},
        timeout_ms=5_000,
        price_input=0.4,
        price_output=1.6,
    )


def test_provider_execution_request_repr_hides_input_payload() -> None:
    request = _build_request(
        execution_kind="vision",
        endpoint_variant="responses",
        model_id="gpt-4.1",
        input_payload={
            "input": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_image",
                            "image_url": "data:image/png;base64,c2Vuc2l0aXZlLWltYWdl",
                        }
                    ],
                }
            ]
        },
    )

    serialized = repr(request)

    assert "input_payload" not in serialized
    assert "c2Vuc2l0aXZlLWltYWdl" not in serialized


def test_openai_adapter_executes_chat_completions_over_http() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        assert request.headers["Authorization"] == "Bearer test-api-key"
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["model"] == "gpt-4.1-mini"
        assert payload["messages"][0]["content"] == "write a short draft"
        return httpx.Response(
            200,
            json={
                "model": "gpt-4.1-mini",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": "real hosted response",
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                },
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    result = adapter.execute(
        _build_request(
            execution_kind="text",
            endpoint_variant="chat_completions",
            model_id="gpt-4.1-mini",
            input_payload={"messages": [{"role": "user", "content": "write a short draft"}]},
        )
    )

    assert result.output["output_text"] == "real hosted response"
    assert result.tokens_in == 10
    assert result.tokens_out == 5
    assert result.cost == 0.000012


@pytest.mark.parametrize("body", [b"[]", b"null", b"<html>upstream error</html>"])
def test_openai_adapter_classifies_malformed_text_success_responses(body: bytes) -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(lambda _request: httpx.Response(200, content=body)),
    )

    with pytest.raises(ProviderExecutionError) as error:
        adapter.execute(
            _build_request(
                execution_kind="text",
                endpoint_variant="chat_completions",
                model_id="gpt-4.1-mini",
                input_payload={"messages": [{"role": "user", "content": "hello"}]},
            )
        )

    assert error.value.error_code == "provider.output_contract_invalid"
    assert error.value.message == "provider response must be a JSON object"


@pytest.mark.parametrize(
    "model_id, rates, cost, mode",
    [
        ("deepseek-v4-flash", (None, None, None), 0.001123, "provider_model_cache_rates"),
        ("gateway/deepseek-chat", (2.0, None, None), 0.001123, "provider_model_cache_rates"),
        ("deepseek-v4-pro", (None, None, None), 0.003484, "provider_model_cache_rates"),
        ("gateway/deepseek-v4-flash", (2.0, 3.0, 0.5), 0.0135, "cache_rates"),
        ("deepseek-reasoner", (2.0, 3.0, None), 0.015, "conservative_input_rate"),
        ("deepseek-chat", (-1.0, 3.0, None), 0.001123, "provider_model_cache_rates"),
        ("deepseek-v4-flash", (0.0, 0.0, 0.0), 0.0, "cache_rates"),
        ("unlisted", (None, None, None), 0.0, "unpriced"),
    ],
)
def test_openai_adapter_estimates_deepseek_cache_aware_pricing(
    model_id: str,
    rates: tuple[float | None, float | None, float | None],
    cost: float,
    mode: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        return httpx.Response(
            200,
            json={
                "model": model_id,
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": "deepseek response",
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 3000,
                    "prompt_cache_hit_tokens": 1000,
                    "prompt_cache_miss_tokens": 2000,
                    "completion_tokens": 3000,
                },
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    request = _build_request(
        execution_kind="text",
        endpoint_variant="chat_completions",
        model_id=model_id,
        input_payload={"messages": [{"role": "user", "content": "ops summary"}]},
    )
    request.price_input, request.price_output, request.price_cache_read = rates
    result = adapter.execute(request)

    assert result.tokens_in == 3000
    assert result.tokens_out == 3000
    assert result.cost == cost
    assert result.cost_estimate_mode == mode
    assert result.budget_cost_usd() == (None if mode == "unpriced" else cost)
    assert result.output["usage"]["prompt_cache_hit_tokens"] == 1000


def test_legacy_rates_count_uncached_remainder_when_only_cache_hits_are_reported() -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 3000, "prompt_cache_hit_tokens": 1000},
        })),
    )
    request = _build_request(
        execution_kind="text", endpoint_variant="chat_completions", model_id="deepseek-chat",
        input_payload={"messages": [{"role": "user", "content": "test"}]},
    )
    request.price_input = request.price_output = None
    result = adapter.execute(request)
    assert result.uncached_input_tokens == 2000
    assert result.cost == 0.000283


def test_openai_adapter_executes_responses_over_http() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/responses")
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["model"] == "gpt-4.1"
        assert payload["input"][0]["content"] == "describe this image"
        return httpx.Response(
            200,
            json={
                "model": "gpt-4.1",
                "output": [
                    {
                        "type": "message",
                        "status": "completed",
                        "content": [
                            {
                                "type": "output_text",
                                "text": "vision summary",
                            }
                        ],
                    }
                ],
                "usage": {
                    "input_tokens": 21,
                    "output_tokens": 9,
                },
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    result = adapter.execute(
        _build_request(
            execution_kind="vision",
            endpoint_variant="responses",
            model_id="gpt-4.1",
            input_payload={"messages": [{"role": "user", "content": "describe this image"}]},
        )
    )

    assert result.output["output_text"] == "vision summary"
    assert result.output["requested_model_id"] == "gpt-4.1"
    assert result.output["reported_model_id"] == "gpt-4.1"
    assert result.tokens_in == 21
    assert result.tokens_out == 9


def test_openai_adapter_accepts_only_typed_responses_message_text() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/responses")
        return httpx.Response(
            200,
            json={
                "model": "deepseek-flash",
                "output": [
                    {
                        "type": "message",
                        "status": "completed",
                        "content": [{"type": "output_text", "text": "nested text"}],
                    }
                ],
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    result = adapter.execute(
        _build_request(
            execution_kind="text",
            endpoint_variant="responses",
            model_id="gpt-5.5",
            input_payload={"input": "return one title"},
        )
    )

    assert result.output["output_text"] == "nested text"
    assert result.output["requested_model_id"] == "gpt-5.5"
    assert result.output["reported_model_id"] == "deepseek-flash"


def test_openai_adapter_rejects_reasoning_and_chat_completion_fallback_shapes() -> None:
    responses = iter(
        [
            {
                "model": "gpt-5.5",
                "output": [
                    {
                        "type": "reasoning",
                        "status": "completed",
                        "content": [{"type": "reasoning_text", "text": "internal plan"}],
                    }
                ],
            },
            {
                "model": "gpt-5.5",
                "choices": [{"message": {"role": "assistant", "content": "gateway text"}}],
            },
        ]
    )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(200, json=next(responses))
        ),
    )

    for _ in range(2):
        result = adapter.execute(
            _build_request(
                execution_kind="text",
                endpoint_variant="responses",
                model_id="gpt-5.5",
                input_payload={"input": "return one title"},
            )
        )
        assert result.output["output_text"] == ""


def test_openai_adapter_rejects_incomplete_responses_text() -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200,
                json={
                    "model": "gpt-5.5",
                    "status": "incomplete",
                    "incomplete_details": {"reason": "max_output_tokens"},
                    "output_text": "partial title",
                    "output": [
                        {
                            "type": "message",
                            "status": "incomplete",
                            "content": [{"type": "output_text", "text": "partial title"}],
                        }
                    ],
                },
            )
        ),
    )

    with pytest.raises(ProviderExecutionError) as error:
        adapter.execute(
            _build_request(
                execution_kind="text",
                endpoint_variant="responses",
                model_id="gpt-5.5",
                input_payload={"input": "return one title"},
            )
        )

    assert error.value.error_code == "provider.output_contract_invalid"
    assert error.value.tokens_in == 0
    assert error.value.usage_context["response_status"] == "incomplete"


def test_openai_adapter_prefers_responses_message_over_reasoning_output() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/responses")
        return httpx.Response(
            200,
            json={
                "model": "deepseek-flash",
                "output": [
                    {
                        "type": "reasoning",
                        "status": "completed",
                        "content": [{"type": "reasoning_text", "text": "internal plan"}],
                    },
                    {
                        "type": "message",
                        "status": "completed",
                        "content": [{"type": "output_text", "text": "usable title"}],
                    },
                ],
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    result = adapter.execute(
        _build_request(
            execution_kind="text",
            endpoint_variant="responses",
            model_id="gpt-5.5",
            input_payload={"input": "return one title"},
        )
    )

    assert result.output["output_text"] == "usable title"
    assert result.output["requested_model_id"] == "gpt-5.5"
    assert result.output["reported_model_id"] == "deepseek-flash"
    assert result.output["output"] == [
        {
            "type": "message",
            "status": "completed",
            "role": "assistant",
            "content": [{"type": "output_text", "text": "usable title"}],
        }
    ]
    assert "internal plan" not in json.dumps(result.output)


@pytest.mark.parametrize(("status", "message", "error_code"), [
    (400, "Unsupported parameter: metadata", "provider.invalid_request"),
    (400, "Temperature: only 1 is allowed", "provider.invalid_request"),
    (503, "Unsupported parameter: metadata", "provider.upstream_unavailable"),
])
def test_responses_rejection_does_not_rewrite_or_resend_payload(
    status: int, message: str, error_code: str,
) -> None:
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/responses")
        sent.append(json.loads(request.content))
        return httpx.Response(status, json={"error": {"message": message}})

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test", transport=httpx.MockTransport(handler))
    request = _build_request(
        execution_kind="text", endpoint_variant="responses", model_id="compatible",
        input_payload={"input": "title", "metadata": {"task": "title"}, "temperature": 0.2},
    )
    with pytest.raises(ProviderExecutionError) as exc:
        adapter.execute(request)
    payload, = sent
    assert payload["metadata"] == {"task": "title"}
    assert payload["temperature"] == 0.2
    assert exc.value.error_code == error_code
    assert exc.value.retryable is (status == 503)
    assert exc.value.usage_context == {"upstream_http_status": status}


def test_openai_adapter_normalizes_request_metadata_for_compatible_providers() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["metadata"] == {
            "source_surface": "wordpress_ai_connector",
            "suggestion_only": "true",
            "reference_count": "2",
        }
        return httpx.Response(
            200,
            json={
                "model": "kimi-k2.6",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "normalized"},
                    }
                ],
                "usage": {"prompt_tokens": 8, "completion_tokens": 2},
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    result = adapter.execute(
        _build_request(
            execution_kind="text",
            endpoint_variant="chat_completions",
            model_id="kimi-k2.6",
            input_payload={
                "messages": [{"role": "user", "content": "hello"}],
                "metadata": {
                    "source_surface": " wordpress_ai_connector ",
                    "suggestion_only": True,
                    "reference_count": 2,
                    "nested": {"omit": True},
                },
            },
        )
    )

    assert result.output["output_text"] == "normalized"


def test_unknown_protocol_does_not_default_to_chat() -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test", transport=httpx.MockTransport(lambda _: pytest.fail("unexpected HTTP")),
    )
    with pytest.raises(ProviderExecutionError) as error:
        adapter.execute(_build_request(
            execution_kind="text", endpoint_variant="responses_typo", model_id="model",
            input_payload={"input": "hello"},
        ))
    assert error.value.error_code == "provider.invalid_request"
    assert not error.value.retryable


def test_openai_adapter_does_not_downgrade_responses_404_to_chat_completions() -> None:
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        payload = json.loads(request.content.decode("utf-8"))
        assert request.url.path.endswith("/responses")
        assert payload["model"] == "gpt-4.1"
        return httpx.Response(404, json={"error": {"message": "not found"}})

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ProviderExecutionError) as error:
        adapter.execute(
            _build_request(
                execution_kind="vision",
                endpoint_variant="responses",
                model_id="gpt-4.1",
                input_payload={
                    "input": [
                        {
                            "role": "user",
                            "content": [{"type": "input_text", "text": "Write alt text."}],
                        }
                    ],
                    "messages": [{"role": "user", "content": "Write alt text."}],
                },
            )
        )

    assert seen_paths == ["/v1/responses"]
    assert error.value.error_code == "provider.endpoint_not_found"


def test_openai_adapter_executes_embeddings_over_http() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/embeddings")
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["model"] == "text-embedding-3-small"
        assert payload["input"] == "hello embeddings"
        return httpx.Response(
            200,
            json={
                "model": "text-embedding-3-small",
                "data": [{"embedding": [0.1, 0.2, 0.3, 0.4]}],
                "usage": {"prompt_tokens": 4},
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    result = adapter.execute(
        _build_request(
            execution_kind="embedding",
            endpoint_variant="embeddings",
            model_id="text-embedding-3-small",
            input_payload={"text": "hello embeddings"},
        )
    )

    assert result.output["embedding"] == [0.1, 0.2, 0.3, 0.4]
    assert result.output["dimensions"] == 4
    assert result.usage_context()["input_tokens_uncached"] == 4
    assert result.tokens_in == 4
    assert result.tokens_out == 0
    assert result.cost == 0 and result.budget_cost_usd() is None


@pytest.mark.parametrize("image", [False, True])
@pytest.mark.parametrize("local_preview", [False, True])
def test_ollama_embeddings_use_native_multimodal_transport_and_usage(
    image: bool, local_preview: bool,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/embed"
        payload = json.loads(request.content)
        assert payload["input"] == ({"image": "encoded-image"} if image else "hello")
        assert payload["truncate"] is False
        assert payload["keep_alive"] == ("10m" if local_preview else "2m")
        assert payload["options"]["num_ctx"] == 8192
        return httpx.Response(200, json={
            "model": "local-vl", "embeddings": [[0.1, 0.2]], "prompt_eval_count": 7,
        })

    adapter = OpenAIProviderAdapter(
        base_url="http://ollama.example/v1", api_key="test",
        transport=httpx.MockTransport(handler),
    )
    if local_preview:
        adapter.provider_id = "ollama-m4-embedding"
    result = adapter.execute(_build_request(
        execution_kind="embedding", endpoint_variant="ollama_embeddings", model_id="local-vl",
        input_payload={"image_base64": "encoded-image"} if image else {"text": "hello"},
    ))
    assert result.output["embedding"] == [0.1, 0.2]
    assert result.tokens_in == 7
    assert result.tokens_out == 0
    assert result.cost == 0 and result.budget_cost_usd() is None


def test_sample_embedding_does_not_apply_legacy_text_prices() -> None:
    request = _build_request(
        execution_kind="embedding", endpoint_variant="embeddings",
        model_id="synthetic", input_payload={"text": "one two three four"},
    )
    result = OpenAIProviderAdapter().execute(request)
    assert result.tokens_in == 4
    assert result.cost == 0 and result.budget_cost_usd() is None


def test_openai_adapter_executes_image_generation_over_http() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/images/generations")
        assert request.headers["accept-encoding"] == "identity"
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["model"] == GROK_IMAGINE_IMAGE_MODEL_ID
        assert payload["prompt"] == "A clean product photo of a red running shoe"
        assert payload["aspect_ratio"] == "16:9"
        assert payload["resolution"] == "high"
        assert payload["response_format"] == "url"
        assert payload["n"] == 2
        return httpx.Response(
            200,
            json={
                "model": GROK_IMAGINE_IMAGE_MODEL_ID,
                "data": [
                    {
                        "url": "https://example.test/generated-one.png",
                        "revised_prompt": "A clean studio product photo",
                        "mime_type": "image/png",
                    }
                ],
                "usage": {
                    "prompt_tokens": 12,
                    "cost_in_usd_ticks": 130000,
                    "url": "https://provider.example/raw-usage",
                    "b64_json": "must-not-escape",
                    "provider_response_format": "url",
                },
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        image_output_hosts=["EXAMPLE.test."],
        image_response_format="url",
        transport=httpx.MockTransport(handler),
    )

    result = adapter.execute(
        _build_request(
            execution_kind="image_generation",
            endpoint_variant="image_generations",
            model_id=GROK_IMAGINE_IMAGE_MODEL_ID,
            input_payload={
                "prompt": "A clean product photo of a red running shoe",
                "aspect_ratio": "16:9",
                "resolution": "high",
                "n": 2,
            },
        )
    )

    assert result.output == {
        "model_id": GROK_IMAGINE_IMAGE_MODEL_ID,
        "candidate_count": 1,
        "usage": {"prompt_tokens": 12},
    }
    assert len(result.media_candidates) == 1
    candidate = result.media_candidates[0]
    assert candidate.source_url == "https://example.test/generated-one.png"
    assert candidate.content_bytes is None
    assert candidate.image_output_hosts == ("example.test",)
    assert candidate.claimed_mime_type == "image/png"
    assert candidate.revised_prompt == "A clean studio product photo"
    assert "generated-one.png" not in repr(candidate)
    assert result.tokens_in == 12
    assert result.tokens_out == 0
    assert result.budget_cost_usd() is None


@pytest.mark.parametrize("declared", [
    ["image_generations", "image_edits"], ["image_edits", "image_generations"],
])
def test_image_model_can_keep_generation_and_independent_edit_route(declared: list[str]) -> None:
    payload = {"id": "gpt-image-2.5-flare"}
    original = OpenAIProviderAdapter()._build_catalog_model_seed(payload)
    adapter = OpenAIProviderAdapter(model_metadata_overrides={
        payload["id"]: {"endpoint_variants": declared, "source": "operator", "revision": "v1"},
    })
    model = adapter._build_catalog_model_seed(payload)
    assert original is not None and model is not None
    assert model.instances[0] == original.instances[0]
    assert [instance.endpoint_variant for instance in model.instances] == [
        "image_generations", "image_edits",
    ]
    assert model.instances[1].instance_id == original.instances[0].instance_id + "-image-edits"
    # Re-fetching the same declaration must preserve both route identities.
    assert adapter._build_catalog_model_seed(payload) == model


def test_explicit_edit_only_model_survives_metadata_normalization() -> None:
    adapter = OpenAIProviderAdapter(model_metadata_overrides={
        "grok-imagine-edit": {
            "endpoint_variant": "image_edits", "source": "operator", "revision": "v1",
        },
    })
    model = adapter._build_catalog_model_seed({"id": "grok-imagine-edit"})
    assert model is not None
    assert [instance.endpoint_variant for instance in model.instances] == ["image_edits"]


@pytest.mark.parametrize("override", [
    {"endpoint_variants": ["image_generations", "image_edits"]},
    {"endpoint_variants": ["image_edits", "chat_completions"],
     "source": "operator", "revision": "v1"},
])
def test_image_edit_route_requires_valid_operator_declaration(override: dict[str, object]) -> None:
    adapter = OpenAIProviderAdapter(model_metadata_overrides={"gpt-image-custom-unknown": override})
    model = adapter._build_catalog_model_seed({
        "id": "gpt-image-custom-unknown", "endpoint_variants": ["image_generations", "image_edits"],
    })
    assert model is not None
    assert [instance.endpoint_variant for instance in model.instances] == ["image_generations"]


@pytest.mark.parametrize(("endpoint_variant", "probe"), [
    ("image_edits", True), ("image_generations", True), ("image_edits", False),
])
def test_paid_image_probe_or_edit_sends_rejected_request_once(
    endpoint_variant: str, probe: bool,
) -> None:
    attempts = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        return httpx.Response(400, json={"error": {"message": "temperature: only 1 is allowed"}})

    request = _build_request(
        execution_kind="image_generation", endpoint_variant=endpoint_variant,
        model_id="image-test", input_payload={
            "prompt": "Edit the reference",
            "image_bytes": b"reference-image-bytes", "image_mime_type": "image/png",
        },
    )
    request.policy["capability_probe"] = probe
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-key", transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderExecutionError) as error:
        adapter.execute(request)
    assert error.value.error_code == "provider.invalid_request"
    assert len(attempts) == 1


@pytest.mark.parametrize("extra_headers", [{}, {"content-type": "application/json"}])
def test_openai_adapter_executes_image_edit_as_bounded_multipart(
    extra_headers: dict[str, str],
) -> None:
    source_bytes = b"reference-image-bytes"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/images/edits")
        assert request.headers["accept-encoding"] == "identity"
        assert request.headers["authorization"] == "Bearer test-api-key"
        content_type = request.headers["content-type"]
        assert content_type.startswith("multipart/form-data; boundary=")
        boundary = content_type.split("boundary=", 1)[1].encode("ascii")
        body = request.content
        assert body.startswith(b"--" + boundary + b"\r\n")
        assert body.endswith(b"--" + boundary + b"--\r\n")
        assert b'name="model"' in body
        assert b"grok-imagine-1" in body
        assert b'name="prompt"' in body
        assert b"Remove the background" in body
        assert b'name="image"; filename="source.png"' in body
        assert b"Content-Type: image/png" in body
        assert source_bytes in body
        return httpx.Response(
            200,
            json={
                "usage": {"cost": 5, "prompt_tokens": 9},
                "model": "grok-imagine-1",
                "data": [
                    {
                        "b64_json": base64.b64encode(openai_provider.SAMPLE_IMAGE_PNG).decode(
                            "ascii"
                        ),
                        "mime_type": "image/png",
                    }
                ],
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
        extra_headers=extra_headers,
    )
    result = adapter.execute(
        _build_request(
            execution_kind="image_generation",
            endpoint_variant="image_edits",
            model_id="grok-imagine-1",
            input_payload={
                "prompt": "Remove the background",
                "image_bytes": source_bytes,
                "image_mime_type": "image/png",
                "image_filename": "source.png",
            },
        )
    )

    assert result.budget_cost_usd() is None
    assert result.output == {
        "model_id": "grok-imagine-1",
        "candidate_count": 1,
        "usage": {"prompt_tokens": 9},
        "operation": "image.edit.v1",
    }
    assert len(result.media_candidates) == 1
    assert result.media_candidates[0].content_bytes == openai_provider.SAMPLE_IMAGE_PNG


def test_xai_image_edit_uses_json_image_url_payload() -> None:
    source_bytes = b"reference-image-bytes"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/images/edits")
        assert request.headers["content-type"] == "application/json"
        payload = json.loads(request.content)
        assert payload == {
            "model": "grok-imagine-image",
            "prompt": "Remove the background",
            "n": 1,
            "image": {
                "url": (
                    "data:image/png;base64," + base64.b64encode(source_bytes).decode("ascii")
                )
            },
        }
        return httpx.Response(
            200,
            json={
                "model": "grok-imagine-image",
                "data": [
                    {
                        "b64_json": base64.b64encode(openai_provider.SAMPLE_IMAGE_PNG).decode(
                            "ascii"
                        ),
                        "mime_type": "image/png",
                    }
                ],
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://api.x.ai/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
        extra_headers={"Content-Type": "multipart/form-data"},
    )
    result = adapter.execute(
        _build_request(
            execution_kind="image_generation",
            endpoint_variant="image_edits",
            model_id="grok-imagine-image",
            input_payload={
                "prompt": "Remove the background",
                "image_bytes": source_bytes,
                "image_mime_type": "image/png",
                "params": {"n": 1, "size": "1024x1024", "quality": "high"},
            },
        )
    )

    assert result.output["operation"] == "image.edit.v1"
    assert len(result.media_candidates) == 1


@pytest.mark.parametrize(
    ("field", "value"),
    [("image_bytes", b""), ("image_mime_type", "")],
)
def test_openai_adapter_rejects_incomplete_image_edit_multipart_input(
    field: str, value: object
) -> None:
    options: dict[str, object] = {
        "prompt": "Edit this image",
        "image_bytes": b"reference",
        "image_mime_type": "image/png",
    }
    options[field] = value
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key")
    with pytest.raises(ProviderExecutionError) as error:
        adapter._build_http_request(
            _build_request(
                execution_kind="image_generation",
                endpoint_variant="image_edits",
                model_id="grok-imagine-1",
                input_payload=options,
            )
        )
    assert error.value.error_code == "provider.input_contract_invalid"


@pytest.mark.parametrize("field", ["cost_in_usd", "cost_usd", "cost", "cost_in_usd_ticks", None])
def test_image_does_not_consume_provider_amount_or_text_rates(field: str | None) -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "b64_json": base64.b64encode(
                                openai_provider.SAMPLE_IMAGE_PNG
                            ).decode("ascii")
                        }
                    ],
                    "model": GROK_IMAGINE_IMAGE_MODEL_ID,
                    "usage": {"prompt_tokens": 11, **({field: 0.004321} if field else {})},
                },
            )
        ),
    )

    result = adapter.execute(
        _build_request(
            execution_kind="image_generation",
            endpoint_variant="image_generations",
            model_id=GROK_IMAGINE_IMAGE_MODEL_ID,
            input_payload={"prompt": "A small web illustration"},
        )
    )

    assert result.tokens_in == 11
    assert result.cost == 0 and result.budget_cost_usd() is None
    assert result.output["usage"] == {"prompt_tokens": 11}
    assert result.image_model_evidence == (None if field else "reported")


def test_openai_adapter_discards_non_finite_image_usage_and_dimensions() -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                content=json.dumps(
                    {
                        "data": [
                            {
                                "b64_json": base64.b64encode(
                                    openai_provider.SAMPLE_IMAGE_PNG
                                ).decode("ascii"),
                                "width": float("inf"),
                                "height": float("nan"),
                            }
                        ],
                        "usage": {
                            "prompt_tokens": float("nan"),
                            "total_tokens": float("-inf"),
                            "cost_in_usd": float("inf"),
                        },
                    }
                ).encode("utf-8"),
            )
        ),
    )

    result = adapter.execute(
        _build_request(
            execution_kind="image_generation",
            endpoint_variant="image_generations",
            model_id=GROK_IMAGINE_IMAGE_MODEL_ID,
            input_payload={"prompt": "A small web illustration"},
        )
    )

    assert result.tokens_in == 0
    assert result.cost == 0.0
    assert result.output["usage"] == {}
    assert result.media_candidates[0].claimed_width is None
    assert result.media_candidates[0].claimed_height is None


@pytest.mark.parametrize(
    ("status_code", "expected_error_code", "expected_retryable"),
    [
        (400, "provider.invalid_request", False),
        (500, "provider.upstream_error", True),
    ],
)
def test_openai_adapter_never_exposes_image_generation_error_bodies(
    status_code: int,
    expected_error_code: str,
    expected_retryable: bool,
) -> None:
    leaked_body = {
        "error": {
            "message": (
                "private prompt https://images.provider.test/generated.png?sig=secret "
                'b64_json="c2Vuc2l0aXZlLWltYWdl"'
            )
        }
    }
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(status_code, json=leaked_body)
        ),
    )

    with pytest.raises(ProviderExecutionError) as error:
        adapter.execute(
            _build_request(
                execution_kind="image_generation",
                endpoint_variant="image_generations",
                model_id=GROK_IMAGINE_IMAGE_MODEL_ID,
                input_payload={"prompt": "A private product concept"},
            )
        )

    assert error.value.error_code == expected_error_code
    assert error.value.message == openai_provider.IMAGE_GENERATION_PROVIDER_ERROR_MESSAGE
    assert error.value.retryable is expected_retryable
    serialized_error = repr(error.value.args)
    assert "images.provider.test" not in serialized_error
    assert "b64_json" not in serialized_error
    assert "private prompt" not in serialized_error


@pytest.mark.parametrize(
    ("status_code", "expected_error_code", "expected_retryable"),
    [
        (400, "provider.invalid_request", False),
        (500, "provider.upstream_error", True),
    ],
)
def test_openai_adapter_never_exposes_vision_error_bodies(
    status_code: int,
    expected_error_code: str,
    expected_retryable: bool,
) -> None:
    leaked_marker = "c2Vuc2l0aXZlLWltYWdl"
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                status_code,
                json={
                    "error": {
                        "message": (
                            "private image echoed as "
                            f"data:image/png;base64,{leaked_marker}"
                        )
                    }
                },
            )
        ),
    )

    with pytest.raises(ProviderExecutionError) as error:
        adapter.execute(
            _build_request(
                execution_kind="vision",
                endpoint_variant="responses",
                model_id="gpt-4.1",
                input_payload={
                    "input": [
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "input_image",
                                    "image_url": f"data:image/png;base64,{leaked_marker}",
                                }
                            ],
                        }
                    ]
                },
            )
        )

    assert error.value.error_code == expected_error_code
    assert error.value.message == openai_provider.VISION_PROVIDER_ERROR_MESSAGE
    assert error.value.retryable is expected_retryable
    assert leaked_marker not in repr(error.value.args)


def test_one_supplier_applies_each_image_models_wire_format_without_retry() -> None:
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append(payload)
        model = payload["model"]
        expected = {"native-image": None, "url-image": "url", "b64-image": "b64_json"}
        assert payload.get("response_format") == expected.get(model, "b64_json")
        if payload.get("response_format") == "url":
            data = {"url": "https://images.example.test/result.png"}
        else:
            data = {"b64_json": base64.b64encode(b"image").decode("ascii")}
        return httpx.Response(200, json={"data": [data]})

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-key",
        model_namespace_prefix="gateway",
        image_response_format="b64_json",
        image_output_hosts=["images.example.test"],
        model_metadata_overrides={
            "native-image": {
                "image_response_format": "provider_default",
                "source": "provider docs",
                "revision": "v1",
            },
            "gateway/url-image": {
                "image_response_format": "url", "source": "provider docs", "revision": "v1",
            },
            "b64-image": {
                "image_response_format": "b64_json", "source": "provider docs", "revision": "v1",
            },
        },
        transport=httpx.MockTransport(handler),
    )
    for model in ["native-image", "url-image", "b64-image", "fallback-image"]:
        result = adapter.execute(_build_request(
            execution_kind="image_generation", endpoint_variant="image_generations",
            model_id=f"gateway/{model}",
            input_payload={"prompt": "test", "extra": {"response_format": "untrusted"}},
        ))
        assert len(result.media_candidates) == 1
        assert "b64_json" not in result.output and "url" not in result.output
        if model == "url-image":
            assert result.media_candidates[0].source_url == "https://images.example.test/result.png"
        else:
            assert result.media_candidates[0].content_bytes == b"image"
    assert len(calls) == 4


@pytest.mark.parametrize("override", [
    {"image_response_format": "url"},
    {"image_response_format": "invalid", "source": "docs", "revision": "v1"},
])
def test_image_format_override_requires_valid_policy_and_evidence(override: dict) -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-key", model_metadata_overrides={"image-model": override}
    )
    _, payload = adapter._build_http_request(_build_request(
        execution_kind="image_generation",
        endpoint_variant="image_generations",
        model_id="image-model",
        input_payload={"prompt": "test"},
    ))
    assert "response_format" not in payload


def test_openai_adapter_strictly_decodes_provider_base64_without_serializing_it() -> None:
    image_bytes = b"provider-image-bytes"

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["response_format"] == "b64_json"
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "b64_json": base64.b64encode(image_bytes).decode("ascii"),
                        "mime_type": "image/webp",
                        "width": 512,
                        "height": 256,
                    }
                ]
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        image_response_format="b64_json",
        transport=httpx.MockTransport(handler),
    )
    result = adapter.execute(
        _build_request(
            execution_kind="image_generation",
            endpoint_variant="image_generations",
            model_id=GROK_IMAGINE_IMAGE_MODEL_ID,
            input_payload={"prompt": "A small web illustration"},
        )
    )

    assert result.output == {
        "model_id": GROK_IMAGINE_IMAGE_MODEL_ID,
        "candidate_count": 1,
        "usage": {},
    }
    assert "b64_json" not in json.dumps(result.output)
    candidate = result.media_candidates[0]
    assert candidate.content_bytes == image_bytes
    assert candidate.source_url is None
    assert candidate.claimed_mime_type == "image/webp"
    assert candidate.claimed_width == 512
    assert candidate.claimed_height == 256
    assert "provider-image-bytes" not in repr(candidate)


@pytest.mark.parametrize(
    "candidate_payload",
    [
        {"b64_json": "not strict base64"},
        {
            "b64_json": base64.b64encode(b"image").decode("ascii"),
            "url": "https://cdn.example.test/image.png",
        },
    ],
)
def test_openai_adapter_rejects_invalid_or_ambiguous_image_sources(
    candidate_payload: dict[str, str],
) -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200,
                json={
                    "data": [candidate_payload],
                    "usage": {"prompt_tokens": 7, "cost_in_usd_ticks": 230000},
                },
            )
        ),
    )

    with pytest.raises(ProviderExecutionError) as error:
        adapter.execute(
            _build_request(
                execution_kind="image_generation",
                endpoint_variant="image_generations",
                model_id=GROK_IMAGINE_IMAGE_MODEL_ID,
                input_payload={"prompt": "A small web illustration"},
            )
        )

    assert error.value.error_code == "provider.output_contract_invalid"
    assert error.value.tokens_in == 7
    assert error.value.cost == 0
    assert "cost_estimate_mode" not in (error.value.usage_context or {})


def test_openai_adapter_enforces_decoded_image_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(openai_provider, "MAX_PROVIDER_IMAGE_BYTES", 4)
    monkeypatch.setattr(openai_provider, "MAX_PROVIDER_IMAGE_BASE64_CHARS", 8)
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200,
                json={"data": [{"b64_json": base64.b64encode(b"12345").decode("ascii")}]},
            )
        ),
    )

    with pytest.raises(ProviderExecutionError) as error:
        adapter.execute(
            _build_request(
                execution_kind="image_generation",
                endpoint_variant="image_generations",
                model_id=GROK_IMAGINE_IMAGE_MODEL_ID,
                input_payload={"prompt": "A small web illustration"},
            )
        )

    assert error.value.error_code == "provider.output_contract_invalid"
    assert "decoded byte limit" in error.value.message


def test_openai_adapter_enforces_candidate_count_and_aggregate_image_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    encoded_image = base64.b64encode(b"1234").decode("ascii")
    responses = iter(
        [
            {"data": [{"b64_json": encoded_image}] * 5},
            {"data": [{"b64_json": encoded_image}, {"b64_json": encoded_image}]},
        ]
    )
    monkeypatch.setattr(openai_provider, "MAX_PROVIDER_IMAGE_TOTAL_BYTES", 7)
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(lambda _request: httpx.Response(200, json=next(responses))),
    )
    request = _build_request(
        execution_kind="image_generation",
        endpoint_variant="image_generations",
        model_id=GROK_IMAGINE_IMAGE_MODEL_ID,
        input_payload={"prompt": "A small web illustration"},
    )

    with pytest.raises(ProviderExecutionError, match="exceeds 4 candidates"):
        adapter.execute(request)
    with pytest.raises(ProviderExecutionError, match="aggregate decoded byte limit"):
        adapter.execute(request)


@pytest.mark.parametrize("endpoint_variant", ["image_generations", "image_edits"])
@pytest.mark.parametrize("declared_length", [True, False])
def test_openai_adapter_rejects_oversized_image_response_before_json_parsing(
    monkeypatch: pytest.MonkeyPatch, endpoint_variant: str, declared_length: bool,
) -> None:
    monkeypatch.setattr(openai_provider, "MAX_PROVIDER_IMAGE_RESPONSE_BYTES", 16)

    class OversizedStream(httpx.SyncByteStream):
        def __iter__(self):
            yield b"x" * 10
            yield b"x" * 7

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(lambda _request: httpx.Response(
            200, stream=OversizedStream(),
            headers={"content-length": "17"} if declared_length else {},
        )),
    )

    with pytest.raises(ProviderExecutionError) as error:
        adapter.execute(
            _build_request(
                execution_kind="image_generation",
                endpoint_variant=endpoint_variant,
                model_id=GROK_IMAGINE_IMAGE_MODEL_ID,
                input_payload={
                    "prompt": "A small web illustration",
                    "image_bytes": b"reference", "image_mime_type": "image/png",
                },
            )
        )

    assert error.value.error_code == "provider.output_contract_invalid"
    assert "encoded response byte limit" in error.value.message


def test_openai_adapter_sample_image_uses_typed_static_bytes() -> None:
    adapter = OpenAIProviderAdapter()

    result = adapter.execute(
        _build_request(
            execution_kind="image_generation",
            endpoint_variant="image_generations",
            model_id=GROK_IMAGINE_IMAGE_MODEL_ID,
            input_payload={"prompt": "A sample image"},
        )
    )

    assert result.budget_cost_usd() is None
    assert result.output == {
        "model_id": GROK_IMAGINE_IMAGE_MODEL_ID,
        "candidate_count": 1,
    }
    assert result.media_candidates[0].content_bytes == openai_provider.SAMPLE_IMAGE_PNG
    assert result.media_candidates[0].source_url is None


@pytest.mark.parametrize("strict", [True, False])
def test_openai_adapter_executes_responses_with_hosted_params_tools_and_text_format(
    strict: bool,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        assert request.url.path.endswith("/responses")
        assert payload["max_output_tokens"] == 256
        assert payload["text"]["format"] == {
            "type": "json_schema",
            "name": "vision_payload",
            "schema": {"type": "object"},
            "strict": strict,
        }
        assert payload["tools"] == [
            {
                "type": "function",
                "name": "lookup_docs",
                "description": "Look up docs",
                "parameters": {"type": "object"},
            }
        ]
        assert payload["tool_choice"] == {"type": "function", "name": "lookup_docs"}
        return httpx.Response(
            200,
            json={
                "model": "gpt-4.1",
                "output": [
                    {
                        "type": "function_call",
                        "id": "fc_123",
                        "call_id": "call_123",
                        "name": "lookup_docs",
                        "arguments": '{"query":"hello"}',
                    }
                ],
                "usage": {"input_tokens": 10, "output_tokens": 4},
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    result = adapter.execute(
        _build_request(
            execution_kind="vision",
            endpoint_variant="responses",
            model_id="gpt-4.1",
            input_payload={
                "messages": [{"role": "user", "content": "describe this image"}],
                "params": {
                    "max_output_tokens": 256,
                    "response_format": {
                        "type": "json_schema",
                        "json_schema": {
                            "name": "vision_payload",
                            "schema": {"type": "object"},
                            "strict": strict,
                        },
                    },
                },
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "lookup_docs",
                            "description": "Look up docs",
                            "parameters": {"type": "object"},
                        },
                    }
                ],
                "tool_choice": {
                    "type": "function",
                    "function": {"name": "lookup_docs"},
                },
            },
        )
    )

    assert result.output["tool_calls"] == [
        {
            "id": "call_123",
            "type": "function",
            "function": {
                "name": "lookup_docs",
                "arguments": '{"query":"hello"}',
            },
        }
    ]


def test_openai_adapter_maps_http_errors_to_runtime_taxonomy() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(
            429,
            json={"error": {"message": "too many requests"}},
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    try:
        adapter.execute(
            _build_request(
                execution_kind="text",
                endpoint_variant="chat_completions",
                model_id="gpt-4.1-mini",
                input_payload={"messages": [{"role": "user", "content": "rate limit me"}]},
            )
        )
    except ProviderExecutionError as error:
        assert error.error_code == "provider.rate_limited"
        assert error.retryable is True
    else:
        raise AssertionError("expected provider execution error")


def test_openai_adapter_bounds_upstream_error_text() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(500, text="x" * 5000)

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    try:
        adapter.execute(
            _build_request(
                execution_kind="text",
                endpoint_variant="chat_completions",
                model_id="gpt-4.1-mini",
                input_payload={"messages": [{"role": "user", "content": "fail"}]},
            )
        )
    except ProviderExecutionError as error:
        assert error.error_code == "provider.upstream_error"
        assert len(error.message) < 4100
        assert error.message.endswith("...[truncated]")
    else:
        raise AssertionError("expected provider execution error")


def test_openai_adapter_rejects_sample_execution_when_fallback_is_disabled() -> None:
    adapter = OpenAIProviderAdapter(
        allow_sample_catalog=False,
        allow_sample_execution=False,
    )

    try:
        adapter.execute(
            _build_request(
                execution_kind="text",
                endpoint_variant="chat_completions",
                model_id="gpt-4.1-mini",
                input_payload={"messages": [{"role": "user", "content": "hello"}]},
            )
        )
    except ProviderExecutionError as error:
        assert error.error_code == "provider.auth_invalid"
        assert error.retryable is False
    else:
        raise AssertionError("expected provider execution error")


def test_openai_adapter_applies_cache_affinity_and_normalizes_cached_usage() -> None:
    seen_payloads: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        seen_payloads.append(payload)
        return httpx.Response(
            200,
            json={
                "model": "gpt-4.1-mini",
                "output": [
                    {
                        "type": "message",
                        "status": "completed",
                        "content": [{"type": "output_text", "text": "cached response"}],
                    }
                ],
                "usage": {
                    "input_tokens": 1000,
                    "output_tokens": 50,
                    "input_tokens_details": {
                        "cached_tokens": 800,
                        "cache_write_tokens": 100,
                    },
                    "output_tokens_details": {"reasoning_tokens": 20},
                },
            },
        )

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )
    request = _build_request(
        execution_kind="text",
        endpoint_variant="responses",
        model_id="gpt-4.1-mini",
        input_payload={
            "input": (
                "Generate exactly one concise title faithful to the main topic. "
                "Return only the title text.\n\nScene input:\nA dynamic article."
            ),
            "max_output_tokens": 50,
        },
    )
    request.contract_version = "wordpress_operation.v1"
    request.price_cache_read = 0.1
    request.price_cache_write = 0.5

    result = adapter.execute(request)

    prompt_cache_key = seen_payloads[0]["prompt_cache_key"]
    assert isinstance(prompt_cache_key, str)
    assert prompt_cache_key.startswith("npcink-pc-v1-")
    assert "site_alpha" not in prompt_cache_key
    assert result.tokens_in == 1000
    assert result.tokens_out == 50
    assert result.uncached_input_tokens == 100
    assert result.cache_read_tokens == 800
    assert result.cache_write_tokens == 100
    assert result.reasoning_tokens == 20
    assert result.cost == 0.00025
    assert result.cost_estimate_mode == "cache_rates"
    assert result.usage_context() == {
        "input_tokens_uncached": 100,
        "cache_read_tokens": 800,
        "cache_write_tokens": 100,
        "reasoning_tokens": 20,
        "cache_hit_ratio": 0.8,
        "cost_estimate_mode": "cache_rates",
        "cache_affinity_applied": True,
    }


def test_prompt_cache_key_rejection_does_not_change_later_executions() -> None:
    cache_keys: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        cache_keys.append(payload.get("prompt_cache_key", ""))
        if len(cache_keys) == 1:
            return httpx.Response(400, json={"error": {
                "type": "invalid_request_error", "param": "prompt_cache_key",
                "message": "unsupported parameter prompt_cache_key",
            }})
        return httpx.Response(200, json={
            "model": "compatible-model", "output": [],
            "usage": {"input_tokens": 10, "output_tokens": 2},
        })

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key", transport=httpx.MockTransport(handler))
    stable_prefix = "Use this stable instruction and return only the final value.\n\nScene input:\n"
    request = _build_request(
        execution_kind="text", endpoint_variant="responses", model_id="compatible-model",
        input_payload={"input": stable_prefix + "first"},
    )
    with pytest.raises(ProviderExecutionError) as error:
        adapter.execute(request)
    assert error.value.error_code == "provider.invalid_request"
    first_key, = cache_keys
    assert first_key

    request.input_payload["input"] = stable_prefix + "second"
    result = adapter.execute(request)
    assert cache_keys == [first_key, first_key]
    assert result.cache_affinity_applied is True


def test_response_format_rejection_does_not_drop_the_hint_and_resend() -> None:
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        sent.append(json.loads(request.content))
        return httpx.Response(400, json={"error": {
            "type": "invalid_request_error",
            "message": "This response_format type is unavailable now",
        }})

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key", transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderExecutionError) as error:
        adapter.execute(_build_request(
            execution_kind="text", endpoint_variant="chat_completions", model_id="compatible-model",
            input_payload={
                "messages": [{"role": "user", "content": "return JSON"}],
                "params": {"response_format": {"type": "json_object"}},
            },
        ))
    payload, = sent
    assert payload["response_format"] == {"type": "json_object"}
    assert error.value.error_code == "provider.invalid_request"


def test_openai_adapter_maps_context_overflow_separately_from_invalid_request() -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test-api-key",
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                400,
                json={
                    "error": {
                        "type": "invalid_request_error",
                        "message": "Your input exceeds the context window of this model",
                    }
                },
            )
        ),
    )

    with pytest.raises(ProviderExecutionError) as error:
        adapter.execute(
            _build_request(
                execution_kind="text",
                endpoint_variant="responses",
                model_id="gpt-4.1-mini",
                input_payload={"input": "x"},
            )
        )

    assert error.value.error_code == "provider.context_overflow"
    assert error.value.retryable is False


@pytest.mark.parametrize(("endpoint", "provider_cls"), [
    ("responses", OpenAIProviderAdapter),
    ("chat_completions", OpenAIProviderAdapter),
    ("ollama_chat", OpenAIProviderAdapter),
    ("chat_completions", SiliconFlowProviderAdapter),
])
@pytest.mark.parametrize("status", [200, 400, 429, 503])
def test_http_text_reported_usage_is_independent_of_legacy_error_cost(
    endpoint: str, provider_cls: type[OpenAIProviderAdapter], status: int,
) -> None:
    body: dict[str, Any] = {
        "status": "completed", "output_text": "ok", "done": True,
        "message": {"role": "assistant", "content": "ok"},
        "choices": [{"finish_reason": "stop", "message": {"content": "ok"}}],
    }
    if endpoint == "ollama_chat":
        body.update(prompt_eval_count=1000, eval_count=0)
        expected = NormalizedProviderUsage(1000, 0, 1000, 0, 0)
    else:
        input_key, output_key = (("input_tokens", "output_tokens") if endpoint == "responses"
                                 else ("prompt_tokens", "completion_tokens"))
        body["usage"] = {input_key: 1000, output_key: 0, "total_tokens": 1000,
                         f"{input_key}_details": {"cached_tokens": 500, "cache_write_tokens": 100},
                         "prompt_cache_hit_tokens": 500, "prompt_cache_miss_tokens": 400,
                         "cost": 9876, "untrusted": "do-not-project"}
        expected = NormalizedProviderUsage(1000, 0, 400, 500, 100)
    if status != 200:
        body["error"] = {"message": "upstream rejected", "metadata": "do-not-project"}
    body_count = 0

    class FixtureResponse(httpx.Response):
        def json(self, **kwargs: Any) -> Any:
            nonlocal body_count
            body_count += 1
            assert body_count == 1
            return super().json(**kwargs)

    adapter = provider_cls(base_url="https://fixture.invalid/v1", api_key="test",
                           transport=httpx.MockTransport(
        lambda _: FixtureResponse(status, json=body),
    ))
    if endpoint == "ollama_chat":
        adapter.model_metadata_overrides = {"gpt-4.1": {
            "endpoint_variant": endpoint, "source": "operator", "revision": "fixture",
        }}
    request = _build_request(execution_kind="text", endpoint_variant=endpoint,
                             model_id="gpt-4.1", input_payload={"input": "test"})
    if status == 200:
        result = adapter.execute(request)
        assert result.reported_usage == expected
        assert (result.tokens_in, result.tokens_out, result.cost) == (1000, 0, 0.0004)
        assert "do-not-project" not in str(result.usage_context())
    else:
        with pytest.raises(ProviderExecutionError, match="^upstream rejected$") as raised:
            adapter.execute(request)
        error = raised.value
        assert error.reported_usage == expected
        assert error.usage_context == {"upstream_http_status": status}
        assert error.tokens_in == error.tokens_out == error.cost == 0
        assert error.retryable == (status in {429, 503})
        assert error.error_code == {
            400: "provider.invalid_request", 429: "provider.rate_limited",
            503: "provider.upstream_unavailable",
        }[status]
    assert body_count == 1


@pytest.mark.parametrize(("payload", "code"), [
    ([], "provider.invalid_request"), (None, "provider.invalid_request"),
    ("do-not-project", "provider.invalid_request"),
    ({"usage": {"arbitrary": "do-not-project"}}, "provider.invalid_request"),
    ({"error": {"code": "context_length_exceeded", "metadata": "do-not-project"}},
     "provider.context_overflow"),
])
def test_http_error_without_message_does_not_echo_json(payload: object, code: str) -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test", transport=httpx.MockTransport(
        lambda _: httpx.Response(400, json=payload) if payload is not None
        else httpx.Response(400, content="null"),
    ))
    with pytest.raises(ProviderExecutionError, match="^http 400$") as raised:
        adapter.execute(_build_request(execution_kind="text", endpoint_variant="responses",
                                       model_id="gpt-4.1", input_payload={"input": "test"}))
    assert raised.value.reported_usage is None
    assert raised.value.usage_context == {"upstream_http_status": 400}
    assert raised.value.error_code == code


@pytest.mark.parametrize("usage", [
    [100, 50], {}, {"input_tokens": 100}, {"output_tokens": 50},
    {"input_tokens": 0, "output_tokens": 0},
    *({"input_tokens": 100, "output_tokens": count} for count in (
        -1, False, None, 1.25, "10", 2**31, 2**31 - 1,
    )),
    {"input_tokens": 100, "prompt_tokens": 101, "output_tokens": 50},
    {"input_tokens": 100, "output_tokens": 50, "total_tokens": 151},
    {"input_tokens": 100, "output_tokens": 50, "prompt_cache_miss_tokens": 20},
    {"input_tokens": 100, "output_tokens": 50, "input_tokens_details": ["bad details"]},
    {"input_tokens": 100, "output_tokens": 50, "input_tokens_details": {"cached_tokens": 120}},
    {"input_tokens": 100, "output_tokens": 50, "input_tokens_details": {"cached_tokens": 0},
     "prompt_cache_hit_tokens": 20},
    {"input_tokens": 100, "output_tokens": 50, "input_tokens_details": {"cached_tokens": 80},
     "cache_write_tokens": 21},
    {"input_tokens": 100, "output_tokens": 50, "output_tokens_details": {"reasoning_tokens": 51}},
    {"input_tokens": 100, "output_tokens": 50, "output_tokens_details": {"reasoning_tokens": 3},
     "completion_tokens_details": {"reasoning_tokens": 4}},
])
@pytest.mark.parametrize("status", [200, 503])
def test_invalid_or_missing_usage_is_not_reported_text_evidence(usage: object, status: int) -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test", transport=httpx.MockTransport(
        lambda _: httpx.Response(status, json={"usage": usage, "status": "completed",
                                               "output_text": "ok"}),
    ))
    request = _build_request(execution_kind="text", endpoint_variant="responses",
                             model_id="gpt-4.1", input_payload={"input": "test"})
    if status == 200:
        assert adapter.execute(request).reported_usage is None
    else:
        with pytest.raises(ProviderExecutionError) as raised:
            adapter.execute(request)
        assert raised.value.reported_usage is None
        assert raised.value.cost == 0


@pytest.mark.parametrize(("kind", "endpoint"), [
    ("vision", "responses"), ("embedding", "embeddings"),
])
def test_openai_non_text_does_not_create_text_evidence(kind: str, endpoint: str) -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="test", transport=httpx.MockTransport(
        lambda _: httpx.Response(200, json={
            "usage": {"input_tokens": 100, "output_tokens": 50}, "status": "completed",
            "output_text": "ok", "data": [{"embedding": [0.1]}],
        }),
    ))
    result = adapter.execute(_build_request(execution_kind=kind, endpoint_variant=endpoint,
                                            model_id="gpt-4.1", input_payload={"input": "test"}))
    assert result.reported_usage is None


def _responses_chat_call(call_id: str) -> dict[str, Any]:
    return {"id": call_id, "type": "function", "function": {"name": "lookup", "arguments": "{}"}}


@pytest.mark.parametrize("field", ["messages", "input"])
def test_responses_tools_convert_only_chat_envelopes(field: str) -> None:
    body = "原始正文  \n" * 1700
    history = [
        {"role": "user", "content": "Question"},
        {
            "role": "assistant",
            "content": "  Visible text\n",
            "reasoning": "not returned",
            "tool_calls": [_responses_chat_call("a"), _responses_chat_call("b")],
        },
        {"role": "tool", "tool_call_id": "b", "content": ""},
        {"role": "tool", "tool_call_id": "a", "content": body},
        {
            "type": "function_call",
            "id": "item-3",
            "call_id": "c",
            "name": "lookup",
            "arguments": "{}",
        },
        {"type": "function_call_output", "call_id": "c", "output": '{"status":"unavailable"}'},
    ]
    adapter = OpenAIProviderAdapter()
    endpoint, wire = adapter._build_http_request(_build_request(
        execution_kind="text", endpoint_variant="responses", model_id="gpt-4.1",
        input_payload={field: history},
    ))
    assert endpoint == "/responses"
    assert wire["input"] == [
        history[0], {"role": "assistant", "content": "  Visible text\n"},
        {"type": "function_call", "call_id": "a", "name": "lookup", "arguments": "{}"},
        {"type": "function_call", "call_id": "b", "name": "lookup", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "b", "output": ""},
        {"type": "function_call_output", "call_id": "a", "output": body}, *history[-2:],
    ]
    assert history[1]["reasoning"] == "not returned" and history[2]["role"] == "tool"
    assert not {"tools", "store", "previous_response_id", "conversation"} & wire.keys()


@pytest.mark.parametrize("case", [
    "missing-result", "wrong-id", "duplicate-result", "duplicate-call", "later-duplicate-call",
    "native-orphan", "missing-content", "null-content", "list-content", "missing-call-id",
    "interrupted-batch", "new-call-before-results-complete", "two-chat-batches-before-results",
    "invalid-assistant-content",
])
def test_responses_rejects_unpaired_history_before_transport(case: str) -> None:
    a = {"role": "assistant", "tool_calls": [_responses_chat_call("a")]}
    b = {"role": "assistant", "tool_calls": [_responses_chat_call("b")]}
    oa = {"role": "tool", "tool_call_id": "a", "content": ""}
    ob = {**oa, "tool_call_id": "b"}
    double = {"role": "assistant", "tool_calls": a["tool_calls"] + b["tool_calls"]}
    history = {
        "missing-result": [double, oa], "wrong-id": [a, {**oa, "tool_call_id": "never-echo"}],
        "duplicate-result": [a, oa, oa], "duplicate-call": [
            {"role": "assistant", "tool_calls": a["tool_calls"] * 2}, oa,
        ], "later-duplicate-call": [a, oa, a, oa],
        "native-orphan": [{"type": "function_call_output", "call_id": "a", "output": ""}],
        "missing-content": [a, {"role": "tool", "tool_call_id": "a"}],
        "null-content": [a, {**oa, "content": None}], "list-content": [a, {**oa, "content": ["x"]}],
        "missing-call-id": [a, {"role": "tool", "content": ""}],
        "interrupted-batch": [a, {"role": "user", "content": "next"}, oa],
        "new-call-before-results-complete": [double, oa, a, ob],
        "two-chat-batches-before-results": [a, b, ob, oa],
        "invalid-assistant-content": [{**a, "content": {"reasoning": "private"}}, oa],
    }[case]
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="fixture", transport=httpx.MockTransport(
        lambda _: pytest.fail("invalid tool history was sent"),
    ))
    with pytest.raises(ProviderExecutionError) as raised:
        adapter.execute(_build_request(execution_kind="text", endpoint_variant="responses",
                                       model_id="gpt-4.1", input_payload={"messages": history}))
    assert raised.value.error_code == "provider.input_contract_invalid"
    assert "never-echo" not in raised.value.message


@pytest.mark.parametrize(
    "case",
    [
        "missing-call-id",
        "same-call-id",
        "already-used-call-id",
        "child-incomplete",
        "child-in-progress",
        "queued",
        "failed",
        "cancelled",
        "incomplete",
        "unexpected",
        "empty",
        "empty-with-text",
    ],
)
def test_responses_rejects_bad_tool_or_incomplete_end_with_usage(case: str) -> None:
    valid = {"type": "function_call", "id": "fc_new", "call_id": "new",
             "name": "lookup", "arguments": "{}"}
    body: dict[str, Any] = {
        "status": "completed", "usage": {"input_tokens": 30, "output_tokens": 4},
        "output_text": "never echo", "output": [valid],
    }
    if case == "missing-call-id":
        body["output"] = [{k: v for k, v in valid.items() if k != "call_id"}]
    elif case == "same-call-id":
        body["output"].append({**valid, "id": "fc_duplicate"})
    elif case == "already-used-call-id":
        body["output"] = [{**valid, "call_id": "a"}]
    elif case in {"empty", "empty-with-text"}:
        if case == "empty":
            body.pop("output_text")
        body["output"] = []
    elif case.startswith("child-"):
        body["output"] = [{**valid, "status": case.removeprefix("child-").replace("-", "_")}]
    else:
        body["status"] = case
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="fixture", transport=httpx.MockTransport(
        lambda _: httpx.Response(200, json=body),
    ))
    with pytest.raises(ProviderExecutionError) as raised:
        adapter.execute(_build_request(execution_kind="text", endpoint_variant="responses",
            model_id="gpt-4.1", input_payload={"messages": [
                {"role": "assistant", "tool_calls": [_responses_chat_call("a")]},
                {"role": "tool", "tool_call_id": "a", "content": ""},
            ]},
        ))
    assert raised.value.error_code == "provider.output_contract_invalid"
    assert raised.value.reported_usage is not None
    assert (raised.value.tokens_in, raised.value.tokens_out) == (30, 4)
    assert "never echo" not in raised.value.message


@pytest.mark.parametrize("with_assistant", [True, False])
def test_responses_projects_only_typed_assistant_output_and_usage(with_assistant: bool) -> None:
    body = {
        "status": "completed",
        "output_text": "never echo top level",
        "output": [
            {"type": "reasoning", "summary": [{"type": "summary_text", "text": "never echo plan"}]},
            {
                "type": "message",
                "role": "user",
                "content": [{"type": "output_text", "text": "never echo user"}],
            },
        ],
        "usage": {
            "input_tokens": 100,
            "output_tokens": 12,
            "cost": 9000,
            "output_tokens_details": {"reasoning_tokens": 2, "private": "never echo usage"},
        },
    }
    if with_assistant:
        body["output"].append({"type": "message", "role": "assistant", "content": [
            {"type": "reasoning_text", "text": "never echo content"},
            {"type": "output_text", "text": "Visible answer"},
        ]})
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="fixture", transport=httpx.MockTransport(
        lambda _: httpx.Response(200, json=body),
    ))
    request = _build_request(execution_kind="text", endpoint_variant="responses",
                             model_id="gpt-4.1", input_payload={"input": "Question"})
    if not with_assistant:
        with pytest.raises(ProviderExecutionError, match="no usable assistant output") as raised:
            adapter.execute(request)
        assert raised.value.reported_usage is not None
        return
    result = adapter.execute(request)
    assert result.output["output_text"] == "Visible answer"
    assert result.finish_reason == "stop"
    assert "never echo" not in json.dumps(result.output)
    assert result.output["usage"] == {
        "input_tokens": 100, "output_tokens": 12, "output_tokens_details": {"reasoning_tokens": 2},
    }


@pytest.mark.parametrize(
    "state", [{"store": True}, {"previous_response_id": "previous"}, {"conversation": "thread"}]
)
def test_responses_tool_history_cannot_use_gateway_state(state: dict[str, Any]) -> None:
    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1",
        api_key="fixture", transport=httpx.MockTransport(
        lambda _: pytest.fail("stateful tool history was sent"),
    ))
    with pytest.raises(ProviderExecutionError, match="require stateless requests") as raised:
        adapter.execute(_build_request(execution_kind="text", endpoint_variant="responses",
            model_id="gpt-4.1", input_payload={"messages": [
                {"role": "assistant", "tool_calls": [_responses_chat_call("a")]},
                {"role": "tool", "tool_call_id": "a", "content": ""},
            ], "extra": state},
        ))
    assert raised.value.error_code == "provider.input_contract_invalid"


def test_http_requires_explicit_address_even_with_legacy_environment(monkeypatch):
    monkeypatch.setenv("NPCINK_CLOUD_OPENAI_BASE_URL", "https://ignored.invalid/v1")
    assert OpenAIProviderAdapter().base_url == ""
    with pytest.raises(ValueError, match="explicit base_url"):
        OpenAIProviderAdapter(api_key="synthetic")
    with pytest.raises(ValueError, match="explicit base_url"):
        OpenAIProviderAdapter(allow_http_without_api_key=True)
