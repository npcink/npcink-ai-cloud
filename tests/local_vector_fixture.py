"""Pure test data for the legacy local vector contract; no probe or configuration writes."""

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
            "local_preview_probe_revision": (SITE_KNOWLEDGE_LOCAL_PREVIEW_PROBE_REVISION),
            "dimensions": SITE_KNOWLEDGE_LOCAL_PREVIEW_DIMENSIONS,
            "metric": SITE_KNOWLEDGE_LOCAL_PREVIEW_METRIC,
            "timeout_seconds": 30,
        },
        "metadata": {"operator_surface": "m4_preview"},
        "secretless": True,
    }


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
