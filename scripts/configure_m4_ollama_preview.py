from __future__ import annotations

import argparse
import json
import math

from app.adapters.providers.base import ProviderExecutionRequest
from app.adapters.providers.registry import build_provider_adapter_from_connection
from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.models import ProviderConnection
from app.domain.provider_connections.service import ProviderConnectionAdminService
from app.domain.site_knowledge.vector_profile_contract import (
    SITE_KNOWLEDGE_LOCAL_PREVIEW_BASE_URL,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_CONNECTION_ID,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_DIMENSIONS,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_METRIC,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_MODEL_ID,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_PROBE_REVISION,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_PROFILE_ID,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_NAME,
)

ALLOWED_ENVIRONMENTS = frozenset({"development", "dev", "test"})


def _embedding_connection_payload() -> dict[str, object]:
    return {
        "connection_id": SITE_KNOWLEDGE_LOCAL_PREVIEW_CONNECTION_ID,
        "provider_id": SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID,
        "provider_type": "openai_compatible",
        "kind": "openai_compatible",
        "display_name": SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_NAME,
        "enabled": True,
        "base_url": SITE_KNOWLEDGE_LOCAL_PREVIEW_BASE_URL,
        "source_role": "execution_source",
        "capability_ids": ["embedding"],
        "runtime_profile_ids": ["embed.default"],
        "config": {
            "model_ids": [SITE_KNOWLEDGE_LOCAL_PREVIEW_MODEL_ID],
            "site_knowledge_model_id": SITE_KNOWLEDGE_LOCAL_PREVIEW_MODEL_ID,
            "local_preview_profile_id": SITE_KNOWLEDGE_LOCAL_PREVIEW_PROFILE_ID,
            "local_preview_probe_revision": (
                SITE_KNOWLEDGE_LOCAL_PREVIEW_PROBE_REVISION
            ),
            "dimensions": SITE_KNOWLEDGE_LOCAL_PREVIEW_DIMENSIONS,
            "metric": SITE_KNOWLEDGE_LOCAL_PREVIEW_METRIC,
            "timeout_seconds": 30,
        },
        "metadata": {"operator_surface": "m4_preview"},
        "secretless": True,
    }


def _validate_environment(settings: Settings) -> None:
    environment = str(settings.environment or "").strip().lower()
    if environment not in ALLOWED_ENVIRONMENTS:
        raise RuntimeError("M4 Ollama preview configuration is development-only")


def _require_local(connection: ProviderConnection) -> None:
    config = connection.config_json or {}
    if (
        connection.base_url != SITE_KNOWLEDGE_LOCAL_PREVIEW_BASE_URL
        or config.get("provider_id") != SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID
        or config.get("secretless") is not True
        or connection.secret_ciphertext
    ):
        raise RuntimeError("Expected the secretless M4 Ollama embedding connection")


def _probe_embedding(settings: Settings) -> int:
    with get_session(settings.database_url) as session:
        connection = session.get(
            ProviderConnection,
            SITE_KNOWLEDGE_LOCAL_PREVIEW_CONNECTION_ID,
        )
        if connection is None:
            raise RuntimeError("M4 Ollama embedding connection is missing")
        _require_local(connection)
        adapter = build_provider_adapter_from_connection(settings, connection)
    if adapter is None:
        raise RuntimeError("M4 Ollama embedding adapter is unavailable")
    result = adapter.execute(
        ProviderExecutionRequest(
            run_id="m4-preview-ollama-embedding-probe",
            site_id="m4_preview",
            ability_name="npcink-cloud/site-knowledge-local-preview-probe",
            profile_id=SITE_KNOWLEDGE_LOCAL_PREVIEW_PROFILE_ID,
            execution_kind="embedding",
            model_id=SITE_KNOWLEDGE_LOCAL_PREVIEW_MODEL_ID,
            instance_id=SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID,
            endpoint_variant="ollama_embeddings",
            trace_id="m4-preview-ollama-embedding-probe",
            input_payload={"text": "猫咪媒体语义搜索"},
            policy={"storage_mode": "no_store"},
            timeout_ms=30_000,
        )
    )
    embedding = result.output.get("embedding")
    if not isinstance(embedding, list) or len(embedding) != (
        SITE_KNOWLEDGE_LOCAL_PREVIEW_DIMENSIONS
    ):
        raise RuntimeError("M4 Ollama embedding probe returned unexpected dimensions")
    if not all(math.isfinite(float(value)) for value in embedding) or not any(embedding):
        raise RuntimeError("M4 Ollama embedding probe returned invalid values")
    return max(0, int(result.latency_ms))


def embedding_config(config: dict[str, object]) -> dict[str, object]:
    """Keep only the dedicated local vector connection's settings."""
    payload = _embedding_connection_payload()
    options = payload["config"]
    assert isinstance(options, dict)
    return {
        **options,
        "provider_id": payload["provider_id"],
        "kind": payload["kind"],
        "capability_ids": payload["capability_ids"],
        "runtime_profile_ids": payload["runtime_profile_ids"],
        "secretless": True,
        "timeout_seconds": config.get("timeout_seconds", options["timeout_seconds"]),
    }


def configure_embedding_only(settings: Settings) -> dict[str, object]:
    _validate_environment(settings)
    latency = _probe_embedding(settings)
    with get_session(settings.database_url) as session:
        connection = session.get(ProviderConnection, SITE_KNOWLEDGE_LOCAL_PREVIEW_CONNECTION_ID)
        if connection is None or not connection.enabled or connection.status != "ready":
            raise RuntimeError("Existing Ollama embedding connection must be ready")
        _require_local(connection)
        connection.config_json = embedding_config(connection.config_json or {})
        session.commit()
    return {
        "status": "configured",
        "embedding_model_id": SITE_KNOWLEDGE_LOCAL_PREVIEW_MODEL_ID,
        "dimensions": SITE_KNOWLEDGE_LOCAL_PREVIEW_DIMENSIONS,
        "probe_latency_ms": latency,
    }


def configure(settings: Settings) -> dict[str, object]:
    _validate_environment(settings)
    with get_session(settings.database_url) as session:
        connection = session.get(ProviderConnection, SITE_KNOWLEDGE_LOCAL_PREVIEW_CONNECTION_ID)
        if connection is not None:
            _require_local(connection)
            ready = connection.enabled and connection.status == "ready"
        else:
            ready = False
    if ready:
        return configure_embedding_only(settings)

    service = ProviderConnectionAdminService(settings.database_url, settings)
    payload = _embedding_connection_payload()
    service.save_connection({**payload, "enabled": False})
    latency = _probe_embedding(settings)  # Failure leaves the new connection disabled.
    # A catalog test republishes global default routes, including unrelated suppliers.
    result = service.save_connection(payload)
    if result.get("status") != "ready":
        raise RuntimeError("M4 Ollama embedding connection did not become ready")
    return {
        "status": "configured",
        "embedding_provider_id": SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID,
        "embedding_model_id": SITE_KNOWLEDGE_LOCAL_PREVIEW_MODEL_ID,
        "embedding_dimensions": SITE_KNOWLEDGE_LOCAL_PREVIEW_DIMENSIONS,
        "embedding_probe_latency_ms": latency,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Configure local Ollama embeddings only")
    parser.add_argument("--embedding-only", action="store_true", help="Update a ready connection")
    args = parser.parse_args()
    action = configure_embedding_only if args.embedding_only else configure
    print(json.dumps(action(get_settings()), ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
