from __future__ import annotations

import json

import httpx
import pytest

from app.adapters.providers.base import (
    ProviderCatalogRefreshError,
    ProviderExecutionError,
    ProviderExecutionRequest,
)
from app.adapters.providers.minimax import (
    MINIMAX_OFFICIAL_SCHEMA_SOURCES,
    MiniMaxProviderAdapter,
)
from app.domain.hosted_model_defaults import AUDIO_NARRATION_MODEL_ID


def _schema_payload(model_ids: list[str]) -> dict[str, object]:
    return {
        "openapi": "3.1.0",
        "components": {
            "schemas": {
                "Request": {
                    "properties": {
                        "model": {
                            "type": "string",
                            "enum": model_ids,
                        }
                    }
                }
            }
        },
    }


def _build_catalog_transport(
    *,
    official_models: list[dict[str, object]],
    schema_models: dict[str, list[str]],
    assert_auth: bool = True,
) -> httpx.MockTransport:
    source_by_url = {source.url: source for source in MINIMAX_OFFICIAL_SCHEMA_SOURCES}

    def handler(request: httpx.Request) -> httpx.Response:
        request_url = str(request.url)
        if request.url.path.endswith("/v1/models"):
            if assert_auth:
                assert request.headers["Authorization"] == "Bearer test-api-key"
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": official_models,
                },
            )
        source = source_by_url.get(request_url)
        if source is not None:
            assert "Authorization" not in request.headers
            return httpx.Response(200, json=_schema_payload(schema_models.get(source.name, [])))
        return httpx.Response(404, json={"message": f"unexpected URL: {request_url}"})

    return httpx.MockTransport(handler)


def _build_request(
    *,
    input_payload: dict[str, object] | None = None,
) -> ProviderExecutionRequest:
    return ProviderExecutionRequest(
        run_id="run_audio_provider_test",
        site_id="site_alpha",
        ability_name="npcink-cloud/generate-audio",
        profile_id="audio.narration.default",
        execution_kind="audio_generation",
        model_id=AUDIO_NARRATION_MODEL_ID,
        instance_id="minimax-global-speech-28-turbo",
        endpoint_variant="t2a_v2",
        trace_id="trace-audio-provider",
        input_payload=input_payload
        or {
            "contract_version": "audio_generation_request.v1",
            "intent": "article_narration",
            "text": "这是一段文章旁白。",
            "voice_id": "male-qn-qingse",
            "format": "mp3",
            "response_format": "url",
        },
        policy={"allow_fallback": False},
        timeout_ms=30000,
    )


def test_minimax_adapter_fetches_official_model_catalog_and_enriches_metadata() -> None:
    adapter = MiniMaxProviderAdapter(
        api_key="test-api-key",
        group_id="test-group",
        transport=_build_catalog_transport(
            official_models=[
                {"id": "speech-2.8-turbo", "object": "model", "owned_by": "minimax"},
                {"id": "MiniMax-M3", "object": "model", "owned_by": "minimax"},
                {"id": "image-01", "object": "model", "owned_by": "minimax"},
            ],
            schema_models={
                "speech_t2a_asyncapi": ["speech-2.8-turbo", "speech-2.8-hd"],
            },
        ),
    )
    snapshot = adapter.fetch_catalog()
    assert snapshot.provider_id == "minimax"
    assert snapshot.display_name == "MiniMax"
    models = {model.model_id: model for model in snapshot.models}
    assert [model.model_id for model in snapshot.models] == ["speech-2.8-turbo", "speech-2.8-hd"]
    assert models["speech-2.8-turbo"].feature == "audio_generation"
    assert models["speech-2.8-turbo"].status == "available"
    assert models["speech-2.8-turbo"].instances[0].endpoint_variant == "t2a_v2"
    assert models["speech-2.8-turbo"].raw_json["source"] == "official_models_endpoint"
    assert models["speech-2.8-hd"].feature == "audio_generation"
    assert models["speech-2.8-hd"].instances[0].endpoint_variant == "t2a_v2"
    assert models["speech-2.8-hd"].raw_json["source"] == "official_schema_model_enum"
    assert models["speech-2.8-hd"].raw_json["official_schema_source_names"] == [
        "speech_t2a_asyncapi"
    ]


def test_minimax_catalog_keeps_unverified_speech_only() -> None:
    assert [source.name for source in MINIMAX_OFFICIAL_SCHEMA_SOURCES] == ["speech_t2a_asyncapi"]
    adapter = MiniMaxProviderAdapter(
        api_key="test-api-key",
        transport=_build_catalog_transport(
            official_models=[{"id": "MiniMax-M2"}, {"id": "unknown"}],
            schema_models={"speech_t2a_asyncapi": ["MiniMax-M3", "speech-01", "image-01"]},
        ),
    )
    (model,) = adapter.fetch_catalog().models
    assert model.model_id == "speech-01" and model.is_deprecated
    assert model.feature == "audio_generation" and not model.instances
    assert model.raw_json["runtime_support"] == "not_verified"


def test_minimax_non_audio_catalog_fails_without_sample_fallback() -> None:
    adapter = MiniMaxProviderAdapter(
        api_key="test-api-key",
        transport=_build_catalog_transport(
            official_models=[{"id": "MiniMax-M2"}], schema_models={}
        ),
        allow_sample_catalog=True,
    )
    with pytest.raises(ProviderCatalogRefreshError, match="no usable models"):
        adapter.fetch_catalog()


def test_minimax_sample_catalog_is_audio_only() -> None:
    models = MiniMaxProviderAdapter(allow_sample_catalog=True).fetch_catalog().models
    assert {model.model_id for model in models} == {"speech-2.8-turbo", "speech-2.8-hd"}
    assert all(model.feature == "audio_generation" for model in models)


@pytest.mark.parametrize("api_key", [None, "test-api-key"])
@pytest.mark.parametrize(
    ("field", "value"),
    [("execution_kind", "text"), ("endpoint_variant", "responses"), ("model_id", "MiniMax-M3")],
)
def test_minimax_rejects_non_audio_before_dispatch(api_key, field, value) -> None:
    def unexpected(request: httpx.Request) -> httpx.Response:
        pytest.fail("unexpected provider dispatch")

    adapter = MiniMaxProviderAdapter(
        api_key=api_key, transport=httpx.MockTransport(unexpected), allow_sample_execution=True
    )
    request = _build_request()
    setattr(request, field, value)
    with pytest.raises(ProviderExecutionError) as exc:
        adapter.execute(request)
    assert exc.value.error_code == "provider.unsupported_operation"
    assert exc.value.retryable is False


def test_minimax_adapter_executes_t2a_over_http() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/v1/t2a_v2")
        assert "GroupId" not in request.url.params
        assert request.headers["Authorization"] == "Bearer test-api-key"
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["model"] == AUDIO_NARRATION_MODEL_ID
        assert payload["text"] == "这是一段文章旁白。"
        assert payload["stream"] is False
        assert payload["voice_setting"]["voice_id"] == "male-qn-qingse"
        assert payload["voice_setting"]["speed"] == 1
        assert payload["voice_setting"]["vol"] == 1
        assert payload["voice_setting"]["pitch"] == 0
        assert payload["audio_setting"]["format"] == "mp3"
        return httpx.Response(
            200,
            json={
                "trace_id": "trace-from-minimax",
                "data": {
                    "audio_url": "https://example.test/audio/run.mp3",
                    "extra_info": {
                        "usage_characters": 9,
                        "audio_length": 2400,
                        "audio_format": "mp3",
                    },
                },
                "base_resp": {"status_code": 0, "status_msg": "success"},
            },
        )

    adapter = MiniMaxProviderAdapter(
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    audio = _build_request()
    audio.price_input = 100
    result = adapter.execute(audio)
    assert result.budget_cost_usd() is None
    assert result.cost == 0

    assert result.output["artifact_type"] == "audio_generation_candidates"
    assert result.output["direct_wordpress_write"] is False
    assert result.output["provider_response_format"] == "url"
    assert result.output["audios"][0]["url"] == "https://example.test/audio/run.mp3"
    assert result.output["audios"][0]["duration_seconds"] == 2.4
    assert result.tokens_in == 9
    assert result.tokens_out == 0


def test_sample_narration_does_not_price_characters_as_text_tokens() -> None:
    request = _build_request()
    request.price_input = 100
    result = MiniMaxProviderAdapter(allow_sample_execution=True).execute(request)
    assert result.tokens_in == result.output["usage"]["characters"] == 9
    assert result.cost == 0 and result.budget_cost_usd() is None


def test_minimax_adapter_derives_audio_output_host_for_legacy_connections() -> None:
    adapter = MiniMaxProviderAdapter(base_url="https://Api.Minimax.Test./v1")

    assert adapter.audio_output_hosts == ("api.minimax.test",)


def test_minimax_adapter_keeps_explicit_audio_output_hosts_authoritative() -> None:
    adapter = MiniMaxProviderAdapter(
        base_url="https://api.minimax.test",
        audio_output_hosts=("Audio.Cdn.Minimax.Test.",),
    )

    assert adapter.audio_output_hosts == ("audio.cdn.minimax.test",)


@pytest.mark.parametrize("base_url", ["ftp://api.minimax.test", "https://[invalid"])
def test_minimax_adapter_does_not_derive_unsafe_audio_output_hosts(base_url: str) -> None:
    adapter = MiniMaxProviderAdapter(base_url=base_url)

    assert adapter.audio_output_hosts == ()


def test_minimax_adapter_preserves_optional_group_id_for_legacy_accounts() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/v1/t2a_v2")
        assert request.url.params["GroupId"] == "test-group"
        return httpx.Response(
            200,
            json={
                "data": {
                    "audio": "000102",
                    "extra_info": {
                        "usage_characters": 9,
                        "audio_length": 2400,
                        "audio_format": "mp3",
                    },
                },
                "base_resp": {"status_code": 0, "status_msg": "success"},
            },
        )

    adapter = MiniMaxProviderAdapter(
        api_key="test-api-key",
        group_id="test-group",
        transport=httpx.MockTransport(handler),
    )

    result = adapter.execute(_build_request())

    assert result.output["provider_response_format"] == "b64_json"
    assert result.output["audios"][0]["b64_json"]


def test_minimax_adapter_reads_top_level_extra_info() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {"audio": "000102"},
                "extra_info": {
                    "usage_characters": 11,
                    "audio_length": 3200,
                    "audio_format": "mp3",
                },
                "base_resp": {"status_code": 0, "status_msg": "success"},
            },
        )

    adapter = MiniMaxProviderAdapter(
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    result = adapter.execute(_build_request())

    assert result.tokens_in == 11
    assert result.output["audios"][0]["duration_seconds"] == 3.2


def test_minimax_adapter_reads_domestic_audio_url_from_audio_field() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {
                    "audio": "https://minimax.example/audio/run.mp3",
                    "status": 1,
                    "ced": "",
                },
                "extra_info": {
                    "usage_characters": 11,
                    "audio_length": 3200,
                    "audio_format": "mp3",
                },
                "base_resp": {"status_code": 0, "status_msg": "success"},
            },
        )

    adapter = MiniMaxProviderAdapter(
        api_key="test-api-key",
        transport=httpx.MockTransport(handler),
    )

    result = adapter.execute(_build_request())

    assert result.output["provider_response_format"] == "url"
    assert result.output["audios"][0]["url"] == "https://minimax.example/audio/run.mp3"
    assert result.output["audios"][0]["b64_json"] == ""
