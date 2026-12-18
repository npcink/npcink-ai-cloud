from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.adapters.providers.base import ProviderExecutionRequest
from scripts.configure_m4_ollama_preview import (
    _embedding_connection_payload,
    _probe_embedding,
    _validate_environment,
    configure,
    configure_embedding_only,
    embedding_config,
)


def test_m4_ollama_preview_embedding_connection_is_secretless_and_bounded() -> None:
    payload = _embedding_connection_payload()

    assert payload["connection_id"] == "ollama_m4_embedding"
    assert payload["provider_id"] == "ollama-m4-embedding"
    assert payload["base_url"] == "http://host.docker.internal:11434/v1"
    assert payload["capability_ids"] == ["embedding"]
    assert payload["runtime_profile_ids"] == ["embed.default"]
    assert payload["secretless"] is True
    assert payload["config"] == {
        "model_ids": ["npcink-qwen3-vl-embedding:8b-q4_k_m-mmproj-q8"],
        "site_knowledge_model_id": "npcink-qwen3-vl-embedding:8b-q4_k_m-mmproj-q8",
        "local_preview_profile_id": "site-knowledge.local-preview.v1",
        "local_preview_probe_revision": "site-knowledge-local-preview-probe.v2",
        "dimensions": 4096,
        "metric": "COSINE",
        "timeout_seconds": 30,
    }
    assert "credential" not in payload
    assert "secret" not in payload


def test_m4_ollama_preview_embedding_probe_requires_expected_dimensions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = SimpleNamespace(
        connection_id="ollama_m4_embedding", config_json=embedding_config({}),
        base_url="http://host.docker.internal:11434/v1", secret_ciphertext=None,
    )
    request_seen: dict[str, object] = {}

    class Session:
        def __enter__(self) -> Session:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def get(self, _model: object, connection_id: str) -> object | None:
            assert connection_id == "ollama_m4_embedding"
            return connection

    class Adapter:
        def execute(self, request: object) -> object:
            request_seen["request"] = request
            return SimpleNamespace(
                output={"embedding": [0.1] * 4096},
                latency_ms=27,
            )

    monkeypatch.setattr(
        "scripts.configure_m4_ollama_preview.get_session",
        lambda _database_url: Session(),
    )
    monkeypatch.setattr(
        "scripts.configure_m4_ollama_preview.build_provider_adapter_from_connection",
        lambda _settings, received_connection: (
            Adapter() if received_connection is connection else None
        ),
    )

    latency_ms = _probe_embedding(SimpleNamespace(database_url="sqlite://"))  # type: ignore[arg-type]

    assert latency_ms == 27
    request = request_seen["request"]
    assert isinstance(request, ProviderExecutionRequest)
    assert request.endpoint_variant == "ollama_embeddings"
    assert request.execution_kind == "embedding"
    assert request.model_id == "npcink-qwen3-vl-embedding:8b-q4_k_m-mmproj-q8"
    assert request.input_payload == {"text": "猫咪媒体语义搜索"}
    assert request.policy == {"storage_mode": "no_store"}


def test_m4_ollama_preview_configuration_rejects_production() -> None:
    with pytest.raises(RuntimeError, match="development-only"):
        _validate_environment(SimpleNamespace(environment="production"))  # type: ignore[arg-type]


def test_existing_connection_is_restricted_to_local_vectors(monkeypatch) -> None:
    row = SimpleNamespace(
        enabled=True, status="ready", secret_ciphertext=None,
        base_url="http://host.docker.internal:11434/v1",
        config_json={**embedding_config({}), "model_ids": ["obsolete"],
                     "model_metadata_overrides": {"obsolete": {}}, "timeout_seconds": 42},
    )
    commits = []

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def get(self, _model, key):
            assert key == "ollama_m4_embedding"
            return row

        def commit(self):
            commits.append(row.config_json)

    monkeypatch.setattr("scripts.configure_m4_ollama_preview.get_session", lambda _: Session())
    monkeypatch.setattr("scripts.configure_m4_ollama_preview._probe_embedding", lambda _: 27)
    settings = SimpleNamespace(environment="development", database_url="sqlite://")
    result = configure(settings)
    assert result["probe_latency_ms"] == 27
    assert commits == [embedding_config({"timeout_seconds": 42})]
    assert row.config_json["model_ids"] == [result["embedding_model_id"]]
    assert row.config_json["capability_ids"] == ["embedding"]
    assert row.config_json["runtime_profile_ids"] == ["embed.default"]
    assert "model_metadata_overrides" not in row.config_json
    row.config_json["provider_id"] = "deepseek"
    with pytest.raises(RuntimeError, match="secretless M4"):
        configure(settings)
    assert len(commits) == 1


def test_embedding_only_rejects_production_before_probe(monkeypatch) -> None:
    def unexpected(settings):
        pytest.fail("production must not probe or mutate")
    monkeypatch.setattr("scripts.configure_m4_ollama_preview._probe_embedding", unexpected)
    with pytest.raises(RuntimeError, match="development-only"):
        configure_embedding_only(SimpleNamespace(environment="production"))


@pytest.mark.parametrize("probe_failed", [False, True])
def test_bootstrap_only_saves_local_vectors(monkeypatch, probe_failed: bool) -> None:
    from contextlib import nullcontext

    saved = []

    def lookup(_model, key):
        assert key == "ollama_m4_embedding"
        return None

    class Service:
        def save_connection(self, payload):
            saved.append(payload)
            return {"status": "ready" if payload["enabled"] else "disabled"}

        def test_connection(self, _key):
            pytest.fail("Catalog publication can rewrite other suppliers' routes")

    def probe(_settings):
        assert saved == [{**_embedding_connection_payload(), "enabled": False}]
        if probe_failed:
            raise RuntimeError("probe failed")
        return 27

    module = "scripts.configure_m4_ollama_preview"
    monkeypatch.setattr(f"{module}.get_session", lambda _: nullcontext(SimpleNamespace(get=lookup)))
    monkeypatch.setattr(f"{module}.ProviderConnectionAdminService", lambda *_: Service())
    monkeypatch.setattr(f"{module}._probe_embedding", probe)
    settings = SimpleNamespace(environment="development", database_url="sqlite://")
    if probe_failed:
        with pytest.raises(RuntimeError, match="probe failed"):
            configure(settings)
        assert saved == [{**_embedding_connection_payload(), "enabled": False}]
        return
    result = configure(settings)
    assert saved == [{**_embedding_connection_payload(), "enabled": False},
                     _embedding_connection_payload()]
    assert result["embedding_probe_latency_ms"] == 27


@pytest.mark.parametrize("environment", ["development", "dev", "test"])
def test_m4_ollama_preview_configuration_accepts_development_environments(
    environment: str,
) -> None:
    _validate_environment(SimpleNamespace(environment=environment))  # type: ignore[arg-type]
