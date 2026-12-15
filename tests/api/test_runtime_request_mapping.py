"""Cloud defaults and forced fields must not be confused at ingress."""

from typing import Any

import pytest
from fastapi import Request

from app.api.routes.runtime import RuntimePayload, _build_runtime_request
from app.core.security import RequestAuthContext
from app.domain.runtime.models import RuntimeRequest


def _mapped(**fields: Any) -> RuntimeRequest:
    return _build_runtime_request(
        Request({"type": "http", "headers": []}),
        RuntimePayload(site_id="test", **fields),
        RequestAuthContext("test", "key", "trace", "", "nonce", "idem", "", ""),
    )


@pytest.mark.parametrize(
    ("task", "family", "kind", "profile"),
    [
        ("text_generation", "text", "text", "wp-ai.short-text"),
        ("alt_text_suggest", "vision", "vision", "vision.ai"),
        ("image_editing", "text", "image_generation", "wp-ai.image-editing"),
    ],
)
def test_connector_owns_mapping_but_preserves_sensitive_data(
    task: str,
    family: str,
    kind: str,
    profile: str,
) -> None:
    request = _mapped(
        ability_name="npcink-cloud/connector-runtime",
        input={"operation_contract": {"task": task}},
        execution_kind="custom",
        profile_id="custom",
        data_classification="pii",
    )
    assert (request.ability_family, request.execution_kind, request.profile_id) == (
        family,
        kind,
        profile,
    )
    assert request.data_classification == "pii"


def test_image_profile_override_is_not_a_blanket_execution_override() -> None:
    request = _mapped(
        ability_name="npcink-cloud/generate-image",
        input={"task": "image_generation"},
        execution_kind="custom",
        profile_id="custom",
        data_classification="secret",
    )
    assert request.profile_id == "wp-ai.image-generation"
    assert request.execution_kind == "custom"
    assert request.data_classification == "secret"


def test_custom_routing_values_survive_for_validation_and_artifacts_change_classification() -> None:
    name = "npcink-cloud/image-context-evidence"
    assert _mapped(ability_name=name).data_classification == "public_site_media_metadata"
    request = _mapped(
        ability_name=name,
        execution_kind="custom",
        profile_id="custom",
        input={"items": [{"source_artifact_id": "example"}]},
    )
    assert request.data_classification == "internal"
    assert (request.execution_kind, request.profile_id) == ("custom", "custom")


def test_queue_defaults_do_not_replace_explicit_backend_or_apply_to_inline() -> None:
    name = "npcink-cloud/site-knowledge-sync"
    assert _mapped(ability_name=name).task_backend == {}
    backend = {"enabled": False, "polling_interval_sec": 17}
    request = _mapped(
        ability_name=name, execution_pattern="whole_run_offload", task_backend=backend,
    )
    assert request.task_backend == backend
