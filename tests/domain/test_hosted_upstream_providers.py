from __future__ import annotations

import json

import httpx
import pytest

from app.adapters.providers.base import (
    ProviderCatalogRefreshError,
    ProviderExecutionError,
    ProviderExecutionRequest,
)
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.adapters.providers.registry import (
    _instantiate_connection_adapter,
    build_provider_adapters,
)
from app.adapters.providers.siliconflow import SiliconFlowProviderAdapter
from app.core.config import Settings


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
        profile_id="cloud.text-runtime",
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


@pytest.mark.parametrize(("status", "body", "failure", "detail"), [
    (0, "", "timeout", "timed out"),
    (-1, "", "network_error", "offline"),
    (503, '{"error":{"message":"busy"}}', "http_503", "503: busy"),
    (200, "not-json", "invalid_response", "not valid JSON"),
    (200, "[]", "invalid_response", "missing data list"),
    (200, '{"data":[null,{}]}', "invalid_response", "no usable models"),
])
def test_catalog_failure_is_not_a_sample_or_execution_retry(
    status: int, body: str,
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

    adapter = OpenAIProviderAdapter(
        base_url="https://mock.invalid", api_key="test", transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ProviderCatalogRefreshError, match=detail) as exc:
        adapter.fetch_catalog()
    assert (exc.value.provider_id, exc.value.failure_type) == (adapter.provider_id, failure)
    assert calls == [("GET", "/models")]


@pytest.mark.parametrize(
    "kind", ["litellm", "litellm_gateway", "vllm", "openrouter", "tei", "anthropic"]
)
def test_retired_gateway_has_no_adapter_even_with_explicit_endpoint(kind: str) -> None:
    assert _instantiate_connection_adapter(
        Settings(_env_file=None, environment="test"),
        provider_id="deepseek", display_name="retired", kind=kind,
        base_url="https://api.deepseek.com/v1", credential="synthetic", secretless=False,
        config={"model_ids": ["BAAI/bge-m3"]},
    ) is None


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


def test_provider_registry_does_not_register_optional_upstreams_from_env_flags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Old deployments may still export these without an endpoint or a key.
    for name in ("LITELLM", "VLLM", "OPENROUTER", "TEI"):
        monkeypatch.setenv(f"NPCINK_CLOUD_{name}_PROVIDER_ENABLED", "true")
    settings = Settings(
        _env_file=None,
        environment="development",
        openai_sample_catalog_profile="free-gpt55",
        siliconflow_provider_enabled=True,
        siliconflow_api_key="sf-key",
    )

    providers = build_provider_adapters(settings)

    assert isinstance(providers["openai"], OpenAIProviderAdapter)
    assert all(m.model_id != "gpt-5.5" for m in providers["openai"].fetch_catalog().models)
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


@pytest.mark.parametrize(("options", "expected"), [
    ({}, "1024x1024"),
    ({"aspect_ratio": "16:9"}, "1024x576"),
    ({"resolution": "low"}, "512x512"),
    ({"size": "768x768"}, "768x768"),
    ({"aspect_ratio": "16:9", "resolution": "high"}, "1536x864"),
])
def test_kolors_default_preserves_explicit_dimensions(options: dict, expected: str) -> None:
    adapter = SiliconFlowProviderAdapter(api_key="fixture")
    _, payload = adapter._build_http_request(_build_request(
        execution_kind="image_generation", endpoint_variant="image_generations",
        model_id="siliconflow/Kwai-Kolors/Kolors",
        input_payload={"prompt": "test", "n": 1, **options},
    ))
    assert payload == {"model": "Kwai-Kolors/Kolors", "prompt": "test", "image_size": expected}


@pytest.mark.parametrize(("extra", "reason"), [
    ({"usage": None}, "usage_shape"),
    ({"usage": {"image_count": True}}, "count_conflict"),
    ({"model": "private-upstream-value"}, "model_conflict"),
    ({"usage": {"model_id": "private-upstream-value"}}, "model_conflict"),
    ({"usage": {"cost": 0}}, "cost_field"),
    ({"data": ["https://example.test/private"]}, "ambiguous_lists"),
    ({"images": ["https://example.test/private"] * 2}, "candidate_count"),
    ({}, "direct_price_not_zero"),
    ({}, "unconfirmed_origin"),
])
def test_kolors_probe_rejects_with_fixed_detail(monkeypatch, extra, reason):
    from contextlib import nullcontext
    from unittest.mock import Mock

    from app.domain.model_capabilities import probes
    from app.domain.runtime import provider_budget

    body = {"images": ["https://example.test/private"], "private": "redact-me", **extra}
    upstream = Mock(return_value=httpx.Response(200, json=body))
    adapter = SiliconFlowProviderAdapter(
        api_key="fixture", transport=httpx.MockTransport(upstream),
        base_url="https://gateway.invalid/v1" if reason == "unconfirmed_origin"
        else SiliconFlowProviderAdapter.direct_image_origin,
    )
    session = Mock()
    session.get.return_value = None
    monkeypatch.setattr(probes, "get_session", lambda _: nullcontext(session))
    budget = Mock()
    receipt = budget.claim_native_image.return_value
    receipt.estimated_cost_cny = 0.1 if reason == "direct_price_not_zero" else 0
    receipt.require_dispatch.side_effect = (
        lambda: budget.claim_native_image.call_args.kwargs["request"]
    )
    budget.native_image_settlement.return_value = nullcontext()
    monkeypatch.setattr(provider_budget, "ProviderBudgetService", lambda: budget)
    monkeypatch.setattr(probes, "fetch_provider_image_url", lambda **kw: pytest.fail("download"))
    result = probes.probe_image_generation(
        provider=adapter, run_id="run_probe", site_id="site_probe", trace_id="trace_probe",
        model_id="siliconflow/Kwai-Kolors/Kolors", instance_id="fixture",
        endpoint_variant="image_generations", budget_database_url="sqlite://",
    )
    upstream.assert_called_once()
    assert result.state == "verification_failed"
    assert result.error_code == "capability_probe.image_invalid"
    assert result.detail == f"image generation provider request failed ({reason})"
    outcome = budget.native_image_settlement.call_args.kwargs["outcome"]
    assert isinstance(outcome, ProviderExecutionError)
    assert outcome.usage_context == {"image_probe_issue": reason}


def test_kolors_free_direct_single_image_has_no_probe_issue():
    adapter = SiliconFlowProviderAdapter(api_key="fixture")
    request = _build_request(
        execution_kind="image_generation", endpoint_variant="image_generations",
        model_id="siliconflow/Kwai-Kolors/Kolors", input_payload={"prompt": "fixture", "n": 1},
    )
    request.profile_id = "image-generation.probe"
    _, payload = adapter._build_http_request(request)
    result = adapter._build_http_result(
        request, {"images": ["https://example.test/private"]}, 1, sent_payload=payload,
    )
    assert result.confirms_single_image(0) and not result.confirms_single_image(0.1)
    assert result.image_probe_issue is None


@pytest.mark.parametrize(
    ("mirror", "confirmed"),
    [
        ([{"url": "https://example.test/one?sign=1"}], True),
        ([{"url": "https://example.test/one?sign=2"}], False),
        ([{"url": "https://example.test/one?sign=1", "b64_json": "other"}], False),
        ([{"url": "https://example.test/one?sign=1"}] * 2, False),
        (None, False),
    ],
)
def test_kolors_accepts_only_exact_single_url_mirror(mirror, confirmed):
    adapter = SiliconFlowProviderAdapter(api_key="fixture")
    request = _build_request(
        execution_kind="image_generation",
        endpoint_variant="image_generations",
        model_id="siliconflow/Kwai-Kolors/Kolors",
        input_payload={"prompt": "fixture", "n": 1},
    )
    _, payload = adapter._build_http_request(request)
    body = {"data": [{"url": "https://example.test/one?sign=1"}], "images": mirror}
    result = adapter._build_http_result(request, body, 1, sent_payload=payload)
    assert result.confirms_single_image(0) is confirmed
    assert not result.confirms_single_image(0.1)
    assert len(result.media_candidates) == 1 and "data" in body
    if confirmed:
        for conflict in ({"usage": {"cost": 0}}, {"image_count": 2}, {"model": "other"}):
            invalid = adapter._build_http_result(
                request, {**body, **conflict}, 1, sent_payload=payload
            )
            assert not invalid.confirms_single_image(0)
