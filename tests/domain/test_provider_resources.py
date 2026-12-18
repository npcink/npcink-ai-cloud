from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import (
    CatalogInstance,
    CatalogModel,
    CatalogProvider,
    ProviderConnection,
    RoutingBinding,
)
from app.domain.hosted_model_defaults import AUDIO_NARRATION_MODEL_ID
from app.domain.provider_resources import build_admin_ai_resource_projection


@pytest.mark.parametrize(
    "scenario", ["bound", "absent", "empty", "missing-primary", "wrong-endpoint", "ambiguous"]
)
def test_text_resources_follow_only_the_shared_primary(tmp_path: Path, scenario: str) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'resources.db'}"
    init_schema(url)
    settings = Settings(_env_file=None, environment="test", database_url=url)
    with get_session(url) as session:
        for provider in ("deepseek", "qwen"):
            session.add(
                CatalogProvider(
                    provider_id=provider,
                    display_name=provider,
                    adapter_type="openai_compatible",
                )
            )
            session.flush()
            session.add(
                CatalogModel(
                    model_id=f"{provider}/actual",
                    provider_id=provider,
                    family="fixture",
                    feature="text",
                    status="available",
                    revision="fixture",
                )
            )
            session.flush()
            session.add(
                CatalogInstance(
                    instance_id=provider,
                    provider_id=provider,
                    model_id=f"{provider}/actual",
                    endpoint_variant=(
                        "embeddings"
                        if scenario == "wrong-endpoint" and provider == "qwen"
                        else "responses"
                    ),
                    region="test",
                )
            )
            session.add(
                ProviderConnection(
                    connection_id=f"slot-{provider}",
                    provider_type="openai_compatible",
                    display_name=provider,
                    config_json={
                        "provider_id": provider,
                        "runtime_profile_ids": ["text.ai", "text.free-gpt55"],
                    },
                )
            )
        if scenario == "ambiguous":
            session.add(
                ProviderConnection(
                    connection_id="second",
                    provider_type="openai_compatible",
                    display_name="second",
                    config_json={"provider_id": "qwen"},
                )
            )
        for profile in ("text.ai", "text.free-gpt55"):
            session.add(
                RoutingBinding(
                    profile_id=profile,
                    candidate_instance_ids=["deepseek"],
                    revision="old",
                )
            )
        if scenario != "absent":
            slots = {"empty": [], "missing-primary": ["gone", "deepseek"]}
            session.add(
                RoutingBinding(
                    profile_id="wp-ai.short-text",
                    revision="current",
                    candidate_instance_ids=slots.get(scenario, ["qwen", "deepseek"]),
                )
            )
        session.commit()

    data = build_admin_ai_resource_projection(settings)
    profiles = {row["profile_id"]: row for row in data["runtime_profiles"]}
    assert "text.free-gpt55" not in profiles
    assert "text.free-gpt55" not in json.dumps(data)
    assert "gpt-5.5" not in json.dumps(data)
    connections = {row["connection_id"]: row for row in data["connections"]}
    assert connections["slot-qwen"]["runtime_profile_ids"] == ["text.ai"]
    if scenario == "bound":
        assert connections["slot-qwen"]["model_usage_references"] == [
            {
                "model_id": "qwen/actual",
                "profile_id": "wp-ai.short-text",
                "role": "primary",
            }
        ]
    text = profiles["text.ai"]
    provider, model, connection = (
        ("qwen", "qwen/actual", "slot-qwen") if scenario == "bound" else ("", "", "")
    )
    assert text["selected_provider_id"] == provider
    assert text["selected_model_id"] == model
    assert text["selected_connection_id"] == connection
    assert text["status"] == "missing_provider"  # Saved metadata is not a live adapter.
    assert profiles["audio.summary.default"]["selected_model_id"] == (
        f"{model} + {AUDIO_NARRATION_MODEL_ID}" if model else ""
    )
    resolution = next(
        row for row in data["runtime_resolution"] if row["selected_profile_id"] == "text.ai"
    )
    assert resolution["selected_model_id"] == model
    assert resolution["selected_connection_ids"] == ([connection] if connection else [])
    for row in data["feature_model_usage"]:
        if row["profile_id"] == "text.ai":
            assert row["model_id"] == model
            assert row["connection_ids"] == ([connection] if connection else [])


@pytest.mark.parametrize(
    ("provider", "capability", "expected"),
    [
        ("deepseek", "text_generation", "missing_provider"),
        ("siliconflow", "image_generation", "ready"),
    ],
)
def test_image_readiness_is_independent_of_text(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    capability: str,
    expected: str,
) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'image.db'}"
    init_schema(url)
    settings = Settings(_env_file=None, environment="test", database_url=url)
    monkeypatch.setattr(
        "app.domain.provider_resources._managed_provider_connections",
        lambda *_: [
            {
                "provider_id": provider,
                "connection_id": "slot",
                "configured": True,
                "status": "ready",
                "enabled": True,
                "capability_ids": [capability],
            }
        ],
    )
    data = build_admin_ai_resource_projection(settings)
    for key in ("capabilities", "runtime_profiles"):
        (image,) = (row for row in data[key] if row["capability_id"] == "image_generation")
        assert image["status"] == expected
    assert image["selected_provider_id"] == (provider if expected == "ready" else "")
