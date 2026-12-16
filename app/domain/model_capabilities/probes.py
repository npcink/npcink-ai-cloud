from __future__ import annotations

import base64
import binascii
import json
import math
import re
from dataclasses import dataclass
from io import BytesIO
from time import monotonic
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from PIL import Image, ImageDraw

from app.adapters.providers.base import (
    ProviderAdapter,
    ProviderExecutionError,
    ProviderExecutionRequest,
    ProviderExecutionResult,
)
from app.adapters.providers.openai import normalize_provider_image_output_hosts
from app.core.db import get_session
from app.core.models import RunRecord
from app.domain.audio_generation.artifacts import (
    AUDIO_ARTIFACT_DEFAULT_MAX_BYTES,
    AudioArtifactMaterializationConfig,
    AudioArtifactMaterializationError,
    _audio_bytes_for_candidate,
)
from app.domain.image_generation.materialization import clean_provider_image
from app.domain.image_generation.provider_fetch import (
    PROVIDER_IMAGE_DEFAULT_MAX_BYTES,
    ProviderImageFetchError,
    fetch_provider_image_url,
)
from app.domain.model_capabilities.contracts import (
    CapabilityEvidenceState,
    build_route_fingerprint,
)

if TYPE_CHECKING:
    from app.domain.runtime.provider_execution import ProviderBudgetGuard

# A deterministic, non-sensitive fixture. Probe requests must never persist it.
_PROBE_IMAGE = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010804000000b51c0c02"
    "0000000b4944415478da6364f80f00010501012718e3660000000049454e44ae426082"
)
_UNSUPPORTED_VISION_ERROR = re.compile(
    r"(?:unsupported|not supported|does not support|cannot process).*(?:image|vision|modalit)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class CapabilityProbeResult:
    state: CapabilityEvidenceState
    error_code: str | None = None
    detail: str = ""
    detected_image_host: str = ""


def execute_probe(
    provider: ProviderAdapter,
    request: ProviderExecutionRequest,
    *,
    budget_guard: ProviderBudgetGuard | None = None,
    budget_database_url: str | None = None,
    budget_run: RunRecord | None = None,
    budget_provider_id: str | None = None,
) -> ProviderExecutionResult:
    """Reserve, send once outside the DB session, then settle the adapter result."""
    if budget_guard is None:
        return provider.execute(request)
    if budget_database_url is None or budget_run is None:
        raise ValueError("budget database URL and run are required for provider probes")
    with get_session(budget_database_url) as session:
        claim = budget_guard.claim_for_dispatch(
            session=session,
            run=budget_run,
            provider_id=(
                str(getattr(provider, "provider_id", ""))
                if budget_provider_id is None
                else budget_provider_id
            ),
            model_id=request.model_id,
            request=request,
        )
        session.commit()

    adapter_error: ProviderExecutionError | None = None
    try:
        result = provider.execute(request)
    except ProviderExecutionError as error:
        adapter_error = error
        result = None
    if claim is not None and claim.claim_ids:
        with get_session(budget_database_url) as session:
            budget_guard.reconcile(
                session=session,
                claim_ids=claim.claim_ids,
                actual_cost_usd=result.budget_cost_usd() if result is not None else None,
            )
            session.commit()
    if adapter_error is not None:
        raise adapter_error
    assert result is not None
    return result


def probe_vision(
    *,
    provider: ProviderAdapter,
    run_id: str,
    site_id: str,
    model_id: str,
    instance_id: str,
    endpoint_variant: str,
    trace_id: str,
    timeout_ms: int = 30_000,
    budget_guard: ProviderBudgetGuard | None = None,
    budget_database_url: str | None = None,
    budget_run: RunRecord | None = None,
) -> CapabilityProbeResult:
    """Check image input on one exact route without writing any product data."""

    encoded = base64.b64encode(_PROBE_IMAGE).decode("ascii")
    image_url = f"data:image/png;base64,{encoded}"
    content = (
        [
            {"type": "input_text", "text": "Reply with the word OK."},
            {"type": "input_image", "image_url": image_url},
        ]
        if endpoint_variant == "responses"
        else [
            {"type": "text", "text": "Reply with the word OK."},
            {"type": "image_url", "image_url": {"url": image_url}},
        ]
    )
    request = ProviderExecutionRequest(
        run_id=run_id,
        site_id=site_id,
        ability_name="npcink-cloud/capability-probe",
        profile_id="vision.probe",
        execution_kind="vision",
        model_id=model_id,
        instance_id=instance_id,
        endpoint_variant=endpoint_variant,
        trace_id=trace_id,
        input_payload=(
            # Some local vision models spend a bounded prefix on reasoning;
            # leave enough output budget to reach the probe's short answer.
            {"input": [{"role": "user", "content": content}], "params": {"max_tokens": 512}}
            if endpoint_variant == "responses"
            else {"messages": [{"role": "user", "content": content}], "params": {"max_tokens": 512}}
        ),
        policy={"capability_probe": True},
        timeout_ms=timeout_ms,
    )
    try:
        result = execute_probe(
            provider,
            request,
            budget_guard=budget_guard,
            budget_database_url=budget_database_url,
            budget_run=budget_run,
        )
    except ProviderExecutionError as error:
        error_text = f"{error.error_code} {error.message}"
        state: CapabilityEvidenceState = (
            "unsupported"
            if error.error_code == "provider.unsupported_operation"
            or _UNSUPPORTED_VISION_ERROR.search(error_text)
            else "verification_failed"
        )
        return CapabilityProbeResult(state=state, error_code=error.error_code, detail=error.message)

    output_text = str(result.output.get("output_text") or result.output.get("text") or "").strip()
    if not output_text:
        return CapabilityProbeResult(
            state="verification_failed",
            error_code="capability_probe.empty_output",
            detail="Provider accepted the request but returned no text output",
        )
    return CapabilityProbeResult(state="verified")


def vision_probe_fingerprint(
    *, provider_connection_id: str, model_id: str, endpoint_variant: str
) -> str:
    return build_route_fingerprint(
        provider_connection_id=provider_connection_id,
        model_id=model_id,
        capability="vision",
        endpoint_variant=endpoint_variant,
        request_format="image_url:data_uri",
    ).value


def _text_probe_image(shape: str) -> str:
    image = Image.new("RGB", (256, 256), "white")
    draw = ImageDraw.Draw(image)
    bounds = (48, 48, 208, 208)
    if shape == "circle":
        draw.ellipse(bounds, fill="red")
    else:
        draw.rectangle(bounds, fill="blue")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def probe_text_model(
    *,
    provider: ProviderAdapter,
    run_id: str,
    site_id: str,
    model_id: str,
    instance_id: str,
    endpoint_variant: str,
    trace_id: str,
    timeout_ms: int = 30_000,
    budget_guard: ProviderBudgetGuard | None = None,
    budget_database_url: str | None = None,
    budget_run: RunRecord | None = None,
) -> CapabilityProbeResult:
    """Qualify one exact route for plain text, structured text and image input."""
    vision_prompt = (
        "What shape is in the image? Reply with exactly one word: circle or square."
    )
    checks = (
        ("plain", "Reply with exactly the word READY.", "ready"),
        ("schema", "Return a JSON object saying ready in its status field.", "ready"),
        ("vision", vision_prompt, "circle"),
        ("vision", vision_prompt, "square"),
    )
    deadline = monotonic() + timeout_ms / 1000
    for index, (kind, prompt, expected) in enumerate(checks, start=1):
        remaining_ms = int((deadline - monotonic()) * 1000)
        if remaining_ms <= 0:
            return CapabilityProbeResult("verification_failed", "capability_probe.timeout")
        content: Any = prompt
        if kind == "vision":
            image_url = _text_probe_image(expected)
            content = (
                [{"type": "input_text", "text": prompt},
                 {"type": "input_image", "image_url": image_url}]
                if endpoint_variant == "responses"
                else [{"type": "text", "text": prompt},
                      {"type": "image_url", "image_url": {"url": image_url}}]
            )
        message = [{"role": "user", "content": content}]
        payload: dict[str, Any] = {
            "input" if endpoint_variant == "responses" else "messages": message,
            "max_tokens": 512,
            "max_output_tokens": 512,
            "temperature": 0,
        }
        if kind == "schema":
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "text_model_probe",
                    "schema": {
                        "type": "object",
                        "properties": {"status": {"type": "string", "enum": [expected]}},
                        "required": ["status"],
                        "additionalProperties": False,
                    },
                    "strict": False,
                },
            }
        attempt_id = f"{run_id}_{index}"
        execution_kind = "vision" if kind == "vision" else "text"
        request = ProviderExecutionRequest(
            run_id=attempt_id,
            site_id=site_id,
            ability_name="npcink-cloud/capability-probe",
            profile_id="text.probe",
            execution_kind=execution_kind,
            model_id=model_id,
            instance_id=instance_id,
            endpoint_variant=endpoint_variant,
            trace_id=trace_id,
            input_payload=payload,
            policy={"capability_probe": True},
            timeout_ms=remaining_ms,
        )
        # The budget service keys reservations by run ID. Each actual dispatch
        # needs its own reservation, even though the admin sees one probe.
        budget_attempt = (
            RunRecord(
                run_id=attempt_id,
                site_id=budget_run.site_id,
                ability_name=budget_run.ability_name,
                profile_id=budget_run.profile_id,
                execution_kind=execution_kind,
                policy_json=budget_run.policy_json,
            )
            if budget_run is not None else None
        )
        try:
            result = execute_probe(
                provider,
                request,
                budget_guard=budget_guard,
                budget_database_url=budget_database_url,
                budget_run=budget_attempt,
            )
        except ProviderExecutionError as error:
            return CapabilityProbeResult("verification_failed", error.error_code)
        output = str(result.output.get("output_text") or result.output.get("text") or "").strip()
        if kind == "schema":
            try:
                matched = json.loads(output) == {"status": expected}
            except ValueError:
                matched = False
        else:
            matched = output.lower().rstrip(".!") == expected
        if not matched:
            return CapabilityProbeResult(
                "verification_failed", f"capability_probe.{kind}_output_mismatch"
            )
    return CapabilityProbeResult("verified")


def text_model_probe_fingerprint(
    *, provider_connection_id: str, model_id: str, endpoint_variant: str
) -> str:
    return build_route_fingerprint(
        provider_connection_id=provider_connection_id,
        model_id=model_id,
        capability="text",
        endpoint_variant=endpoint_variant,
        request_format="plain+json_schema+image_pair:v1",
    ).value


def probe_embedding(
    *,
    provider: ProviderAdapter,
    run_id: str,
    site_id: str,
    model_id: str,
    instance_id: str,
    endpoint_variant: str,
    trace_id: str,
    timeout_ms: int = 30_000,
    budget_guard: ProviderBudgetGuard | None = None,
    budget_database_url: str | None = None,
    budget_run: RunRecord | None = None,
) -> CapabilityProbeResult:
    """Check that an embeddings route returns a finite, stable-dimension vector."""

    request = ProviderExecutionRequest(
        run_id=run_id,
        site_id=site_id,
        ability_name="npcink-cloud/capability-probe",
        profile_id="embedding.probe",
        execution_kind="embedding",
        model_id=model_id,
        instance_id=instance_id,
        endpoint_variant=endpoint_variant,
        trace_id=trace_id,
        input_payload={"input": "Capability probe text.", "params": {"encoding_format": "float"}},
        policy={"capability_probe": True},
        timeout_ms=timeout_ms,
    )
    try:
        result = execute_probe(
            provider,
            request,
            budget_guard=budget_guard,
            budget_database_url=budget_database_url,
            budget_run=budget_run,
        )
    except ProviderExecutionError as error:
        return CapabilityProbeResult(
            state="verification_failed",
            error_code=error.error_code,
            detail=error.message,
        )

    vector = result.output.get("embedding")
    if not isinstance(vector, list) or not vector:
        return CapabilityProbeResult(
            state="verification_failed",
            error_code="capability_probe.embedding_invalid",
            detail="Provider returned no embedding vector",
        )
    if any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        for value in vector
    ):
        return CapabilityProbeResult(
            state="verification_failed",
            error_code="capability_probe.embedding_invalid",
            detail="Provider returned a non-numeric or non-finite embedding value",
        )
    return CapabilityProbeResult(state="verified")


def embedding_probe_fingerprint(
    *, provider_connection_id: str, model_id: str, endpoint_variant: str
) -> str:
    return build_route_fingerprint(
        provider_connection_id=provider_connection_id,
        model_id=model_id,
        capability="embedding",
        endpoint_variant=endpoint_variant,
        request_format="text",
    ).value


def probe_image_generation(
    *,
    provider: ProviderAdapter,
    run_id: str,
    site_id: str,
    model_id: str,
    instance_id: str,
    endpoint_variant: str,
    trace_id: str,
    timeout_ms: int = 90_000,
    budget_guard: ProviderBudgetGuard | None = None,
    budget_database_url: str | None = None,
    budget_run: RunRecord | None = None,
) -> CapabilityProbeResult:
    """Check one low-cost image route and decode its transient artifact."""

    request = ProviderExecutionRequest(
        run_id=run_id,
        site_id=site_id,
        ability_name="npcink-cloud/capability-probe",
        profile_id="image-generation.probe",
        execution_kind="image_generation",
        model_id=model_id,
        instance_id=instance_id,
        endpoint_variant=endpoint_variant,
        trace_id=trace_id,
        input_payload={
            "prompt": "A simple solid blue square.",
            "params": (
                {"n": 1}
                if endpoint_variant != "image_edits"
                else {
                    "n": 1,
                    "image_bytes": _PROBE_IMAGE,
                    "image_mime_type": "image/png",
                    "image_filename": "capability-probe.png",
                }
            ),
        },
        policy={"capability_probe": True, "paid_probe_confirmation": True},
        timeout_ms=timeout_ms,
    )
    try:
        result = execute_probe(
            provider,
            request,
            budget_guard=budget_guard,
            budget_database_url=budget_database_url,
            budget_run=budget_run,
        )
    except ProviderExecutionError as error:
        return CapabilityProbeResult(
            state=(
                "unsupported"
                if error.error_code == "provider.unsupported_operation"
                else "verification_failed"
            ),
            error_code=error.error_code,
            detail=error.message,
        )

    candidates = result.media_candidates
    if len(candidates) != 1:
        return CapabilityProbeResult(
            state="verification_failed",
            error_code="capability_probe.image_invalid",
            detail="Provider returned an unexpected image candidate count",
        )
    candidate = candidates[0]
    try:
        if candidate.content_bytes is not None:
            cleaned = clean_provider_image(
                BytesIO(candidate.content_bytes),
                declared_mime_types=tuple(
                    value for value in (candidate.claimed_mime_type,) if value
                ),
                max_output_bytes=PROVIDER_IMAGE_DEFAULT_MAX_BYTES,
            )
            cleaned.stream.close()
        elif candidate.source_url:
            fetched = fetch_provider_image_url(
                candidate.source_url,
                allowed_hosts=candidate.image_output_hosts,
                timeout_seconds=max(1.0, timeout_ms / 1000),
            )
            try:
                cleaned = clean_provider_image(
                    fetched.stream,
                    declared_mime_types=tuple(
                        value
                        for value in (candidate.claimed_mime_type, fetched.declared_mime_type)
                        if value
                    ),
                    max_output_bytes=PROVIDER_IMAGE_DEFAULT_MAX_BYTES,
                )
                cleaned.stream.close()
            finally:
                fetched.close()
        else:
            raise ValueError("image candidate has no transient source")
    except ProviderImageFetchError as error:
        if (
            endpoint_variant != "image_edits"
            and error.reason_code == "host_not_allowlisted"
            and candidate.source_url
        ):
            try:
                host = normalize_provider_image_output_hosts(
                    [urlsplit(candidate.source_url).hostname or ""]
                )[0]
            except (ValueError, IndexError):
                host = ""
            if host and len(host) <= 253:
                return CapabilityProbeResult(
                    state="verification_failed",
                    error_code="runtime_profiles.image_host_approval_required",
                    detected_image_host=host,
                )
        return CapabilityProbeResult(
            state="verification_failed",
            error_code="capability_probe.image_invalid",
            detail=error.reason_code,
        )
    except Exception:
        return CapabilityProbeResult(
            state="verification_failed",
            error_code="capability_probe.image_invalid",
        )
    return CapabilityProbeResult(state="verified")


def image_generation_probe_fingerprint(
    *, provider_connection_id: str, model_id: str, endpoint_variant: str
) -> str:
    return build_route_fingerprint(
        provider_connection_id=provider_connection_id,
        model_id=model_id,
        capability="image_generation",
        endpoint_variant=endpoint_variant,
        request_format="prompt:b64_json",
    ).value


def probe_audio_generation(
    *,
    provider: ProviderAdapter,
    run_id: str,
    site_id: str,
    model_id: str,
    instance_id: str,
    endpoint_variant: str,
    trace_id: str,
    timeout_ms: int = 90_000,
    budget_guard: ProviderBudgetGuard | None = None,
    budget_database_url: str | None = None,
    budget_run: RunRecord | None = None,
) -> CapabilityProbeResult:
    """Check one short audio route and validate its transient bytes."""

    request = ProviderExecutionRequest(
        run_id=run_id,
        site_id=site_id,
        ability_name="npcink-cloud/capability-probe",
        profile_id="audio-generation.probe",
        execution_kind="audio_generation",
        model_id=model_id,
        instance_id=instance_id,
        endpoint_variant=endpoint_variant,
        trace_id=trace_id,
        input_payload={
            "text": "This is a short capability probe.",
            "format": "mp3",
            "response_format": "b64_json",
        },
        policy={"capability_probe": True, "paid_probe_confirmation": True},
        timeout_ms=timeout_ms,
    )
    try:
        result = execute_probe(
            provider,
            request,
            budget_guard=budget_guard,
            budget_database_url=budget_database_url,
            budget_run=budget_run,
        )
    except ProviderExecutionError as error:
        return CapabilityProbeResult(
            state=(
                "unsupported"
                if error.error_code == "provider.unsupported_operation"
                else "verification_failed"
            ),
            error_code=error.error_code,
            detail=error.message,
        )

    output = result.output
    audios = output.get("audios") if isinstance(output, dict) else None
    if not isinstance(audios, list) or len(audios) != 1 or not isinstance(audios[0], dict):
        return CapabilityProbeResult(
            state="verification_failed",
            error_code="capability_probe.audio_invalid",
            detail="Provider returned an invalid audio candidate envelope",
        )
    try:
        audio_bytes, _, _ = _audio_bytes_for_candidate(
            audios[0],
            config=AudioArtifactMaterializationConfig(
                max_bytes=AUDIO_ARTIFACT_DEFAULT_MAX_BYTES,
                timeout_seconds=max(1.0, timeout_ms / 1000),
                allowed_hosts=tuple(getattr(provider, "audio_output_hosts", ()) or ()),
            ),
        )
        if not audio_bytes:
            raise ValueError("audio candidate is empty")
        audio_format = str(audios[0].get("format") or "").strip().lower()
        if audio_format in {"mp3", "mpeg"} and not (
            audio_bytes.startswith(b"ID3") or audio_bytes[:2] in {b"\xff\xfb", b"\xff\xf3"}
        ):
            raise ValueError("audio candidate is not a recognizable MP3 stream")
        if audio_format in {"wav", "wave"} and not audio_bytes.startswith(b"RIFF"):
            raise ValueError("audio candidate is not a recognizable WAV stream")
    except (AudioArtifactMaterializationError, ValueError, binascii.Error, OSError) as error:
        return CapabilityProbeResult(
            state="verification_failed",
            error_code="capability_probe.audio_invalid",
            detail=str(error)[:500],
        )
    return CapabilityProbeResult(state="verified")


def audio_generation_probe_fingerprint(
    *, provider_connection_id: str, model_id: str, endpoint_variant: str
) -> str:
    return build_route_fingerprint(
        provider_connection_id=provider_connection_id,
        model_id=model_id,
        capability="audio_generation",
        endpoint_variant=endpoint_variant,
        request_format="text:b64_json",
    ).value
