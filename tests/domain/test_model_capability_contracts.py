from datetime import UTC, datetime

import pytest

from app.adapters.providers.base import (
    ProviderExecutionError,
    ProviderExecutionResult,
    ProviderMediaCandidate,
)
from app.domain.model_capabilities.contracts import (
    CapabilityEvidence,
    build_route_fingerprint,
)
from app.domain.model_capabilities.probes import (
    probe_audio_generation,
    probe_embedding,
    probe_image_generation,
    probe_text_model,
    probe_vision,
)


class _OfflineSample:
    allow_sample_execution = True
    _http_enabled = False


class _ProbeProvider(_OfflineSample):
    def __init__(self, *, error: ProviderExecutionError | None = None) -> None:
        self.error = error
        self.request = None

    def execute(self, request):
        self.request = request
        if self.error:
            raise self.error
        return ProviderExecutionResult(
            output={"output_text": "circle" if request.run_id.endswith("_1") else "square"},
            latency_ms=1,
            tokens_in=1,
            tokens_out=1,
            cost=0.0,
        )


def test_route_fingerprint_is_stable_and_route_specific() -> None:
    first = build_route_fingerprint(
        provider_connection_id="mqzj",
        model_id="gpt-5.4",
        capability="vision",
        endpoint_variant="responses",
        request_format="image_url",
    )
    same = build_route_fingerprint(
        provider_connection_id="mqzj",
        model_id="gpt-5.4",
        capability="vision",
        endpoint_variant="responses",
        request_format="image_url",
    )
    different_capability = build_route_fingerprint(
        provider_connection_id="mqzj",
        model_id="gpt-5.4",
        capability="text",
        endpoint_variant="responses",
        request_format="text",
    )

    assert first.value == same.value
    assert first.value != different_capability.value
    assert len(first.value) == 64


def test_only_verified_evidence_is_routing_eligible() -> None:
    evidence = CapabilityEvidence(
        capability="vision",
        state="verified",
        route_fingerprint="abc123",
        source="provider_probe",
        revision="2026-08-26",
        checked_at=datetime.now(UTC),
    )

    assert evidence.routing_eligible is True


def test_vision_probe_uses_image_input_and_marks_success() -> None:
    provider = _ProbeProvider()

    result = probe_vision(
        provider=provider,
        run_id="run_probe",
        site_id="site_probe",
        model_id="gpt-5.4",
        instance_id="mqzj-gpt-5-4",
        endpoint_variant="responses",
        trace_id="trace_probe",
    )

    assert result.state == "verified"
    assert provider.request is not None
    content = provider.request.input_payload["input"][0]["content"]
    assert content[1]["type"] == "input_image"
    assert content[1]["image_url"].startswith("data:image/png;base64,")


def test_vision_probe_keeps_transient_provider_failures_retryable() -> None:
    provider = _ProbeProvider(
        error=ProviderExecutionError("provider.timeout", "timed out")
    )

    result = probe_vision(
        provider=provider,
        run_id="run_probe",
        site_id="site_probe",
        model_id="gpt-5.4",
        instance_id="mqzj-gpt-5-4",
        endpoint_variant="responses",
        trace_id="trace_probe",
    )

    assert result.state == "verification_failed"
    assert result.error_code == "provider.timeout"


@pytest.mark.parametrize(
    "probe,responses,expected_error",
    [
        (probe_text_model, ["READY", '{"status":"ready"}'], None),
        (probe_text_model, ["READY", "ready"], "capability_probe.schema_output_mismatch"),
        (probe_vision, ["circle", "circle"], "capability_probe.vision_output_mismatch"),
    ],
)
def test_generation_probes_isolate_text_and_vision(
    probe, responses: list[str], expected_error: str | None,
) -> None:
    class Provider(_OfflineSample):
        def __init__(self) -> None:
            self.requests = []

        def execute(self, request):
            response = responses[len(self.requests)]
            self.requests.append(request)
            return ProviderExecutionResult(
                output={"output_text": response}, latency_ms=1, tokens_in=1, tokens_out=1, cost=0,
            )

    provider = Provider()
    result = probe(
        provider=provider,
        run_id="run_probe",
        site_id="site_probe",
        model_id="multimodal-model",
        instance_id="multimodal-instance",
        endpoint_variant="responses",
        trace_id="trace_probe",
    )

    assert result.error_code == expected_error
    assert result.state == ("verified" if expected_error is None else "verification_failed")
    assert len(provider.requests) == 2
    assert len({request.run_id for request in provider.requests}) == 2
    assert all(request.retry_count == 0 for request in provider.requests)
    assert {request.instance_id for request in provider.requests} == {"multimodal-instance"}
    if probe is probe_text_model:
        plain, structured = provider.requests
        assert "response_format" not in plain.input_payload
        assert structured.input_payload["response_format"]["type"] == "json_schema"
        for request in provider.requests:
            assert request.execution_kind == "text"
            assert isinstance(request.input_payload["input"][0]["content"], str)
    else:
        assert all(req.execution_kind == "vision" for req in provider.requests)
        first, second = (req.input_payload["input"][0]["content"] for req in provider.requests)
        assert first[0] == second[0]
        assert first[1]["image_url"] != second[1]["image_url"]


@pytest.mark.parametrize(
    "output, expected_state",
    [
        ({"embedding": [0.1, -0.2, 0.3]}, "verified"),
        ({"embedding": []}, "verification_failed"),
        ({"embedding": [0.1, "bad"]}, "verification_failed"),
    ],
)
def test_embedding_probe_requires_a_finite_numeric_vector(output, expected_state) -> None:
    class _EmbeddingProvider(_OfflineSample):
        def execute(self, request):
            self.request = request
            return ProviderExecutionResult(
                output=output,
                latency_ms=1,
                tokens_in=1,
                tokens_out=0,
                cost=0.0,
            )

    provider = _EmbeddingProvider()
    result = probe_embedding(
        provider=provider,
        run_id="run_probe",
        site_id="site_probe",
        model_id="text-embedding-3-small",
        instance_id="openai-embedding",
        endpoint_variant="embeddings",
        trace_id="trace_probe",
    )

    assert result.state == expected_state
    assert provider.request.input_payload["input"] == "Capability probe text."


def test_image_generation_probe_requires_a_decodable_transient_artifact(monkeypatch) -> None:
    class _ImageProvider(_OfflineSample):
        def execute(self, request):
            self.request = request
            return ProviderExecutionResult(
                output={"candidate_count": 1},
                media_candidates=(
                    ProviderMediaCandidate(
                        index=1,
                        content_bytes=bytes.fromhex(
                            "89504e470d0a1a0a0000000d4948445200000001000000010804000000b51c0c02"
                            "0000000b4944415478da6364f80f00010501012718e3660000000049454e44ae426082"
                        ),
                        claimed_mime_type="image/png",
                    ),
                ),
                latency_ms=1,
                tokens_in=1,
                tokens_out=0,
                cost=0.0,
            )

    provider = _ImageProvider()
    monkeypatch.setattr(
        "app.domain.model_capabilities.probes.execute_image_probe",
        lambda url, adapter, request: (adapter.execute(request), 0),
    )
    result = probe_image_generation(
        provider=provider, budget_database_url="sqlite://",
        run_id="run_probe",
        site_id="site_probe",
        model_id="image-model",
        instance_id="image-instance",
        endpoint_variant="image_generations",
        trace_id="trace_probe",
    )

    assert result.state == "verified"
    from app.domain.runtime.provider_budget import IMAGE_PROBE_PROMPT

    assert provider.request.input_payload == {"prompt": IMAGE_PROBE_PROMPT, "n": 1}


def test_image_generation_probe_rejects_edits_before_budget_or_dispatch() -> None:
    provider = _ProbeProvider()
    result = probe_image_generation(
        provider=provider, run_id="run_edit", site_id="site_probe", model_id="image-model",
        instance_id="image-instance", endpoint_variant="image_edits", trace_id="trace_edit",
    )
    assert result.state == "unsupported"
    assert result.error_code == "provider.unsupported_operation"
    assert provider.request is None


def test_audio_generation_probe_requires_a_valid_audio_candidate() -> None:
    class _AudioProvider(_OfflineSample):
        def execute(self, request):
            self.request = request
            return ProviderExecutionResult(
                output={
                    "artifact_type": "audio_generation_candidates",
                    "audios": [
                        {
                            "b64_json": "SUQzBAAAAAA=",
                            "format": "mp3",
                            "mime_type": "audio/mpeg",
                        }
                    ],
                },
                latency_ms=1,
                tokens_in=1,
                tokens_out=0,
                cost=0.0,
            )

    provider = _AudioProvider()
    result = probe_audio_generation(
        provider=provider,
        run_id="run_probe",
        site_id="site_probe",
        model_id="speech-model",
        instance_id="audio-instance",
        endpoint_variant="t2a_v2",
        trace_id="trace_probe",
    )

    assert result.state == "verified"
    assert provider.request.input_payload["response_format"] == "b64_json"


def test_vision_probe_only_marks_explicit_image_rejection_unsupported() -> None:
    provider = _ProbeProvider(
        error=ProviderExecutionError("provider.invalid_request", "invalid image_url shape")
    )

    result = probe_vision(
        provider=provider,
        run_id="run_probe",
        site_id="site_probe",
        model_id="gpt-5.4",
        instance_id="mqzj-gpt-5-4",
        endpoint_variant="responses",
        trace_id="trace_probe",
    )

    assert result.state == "verification_failed"


@pytest.mark.parametrize("state", ["unsupported", "verification_failed"])
def test_negative_evidence_requires_error_code(state: str) -> None:
    with pytest.raises(ValueError, match="requires an error code"):
        CapabilityEvidence(
            capability="vision",
            state=state,  # type: ignore[arg-type]
            route_fingerprint="abc123",
            source="provider_probe",
            revision="2026-08-26",
        )


@pytest.mark.parametrize(("status", "detail"), [
    (422, "image generation provider request failed (HTTP 422)"),
    ("422 private", "image generation provider request failed"),
    (600, "image generation provider request failed"),
])
def test_image_probe_keeps_only_safe_upstream_status(monkeypatch, status, detail):
    def fail(*args):
        raise ProviderExecutionError("provider.invalid_request", "private supplier message",
                                     usage_context={"upstream_http_status": status})

    monkeypatch.setattr("app.domain.model_capabilities.probes.execute_image_probe", fail)
    result = probe_image_generation(
        provider=_ProbeProvider(), budget_database_url="sqlite://", run_id="run_probe",
        site_id="site_probe", model_id="image-model", instance_id="image-instance",
        endpoint_variant="image_generations", trace_id="trace_probe",
    )
    assert result.error_code == "provider.invalid_request"
    assert result.detail == detail
