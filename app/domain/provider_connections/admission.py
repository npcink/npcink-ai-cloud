"""One direct model connection contract for Admin and stored connections."""

from app.core.models import ProviderConnection
from app.domain.provider_connections.model_identity import connection_runtime_provider_id
from app.domain.site_knowledge.vector_profile_contract import (
    RERANK_MODEL,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_BASE_URL,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID,
    SITE_KNOWLEDGE_VECTOR_BASE_URL,
    SITE_KNOWLEDGE_VECTOR_PROVIDER_ID,
)

# First URL is the Admin preset. An omitted URL must not inherit an environment endpoint.
_DIRECT = {
    "deepseek": ("openai_compatible", ("https://api.deepseek.com/v1", "https://api.deepseek.com")),
    "qwen": ("openai_compatible", ("https://dashscope.aliyuncs.com/compatible-mode/v1",)),
    SITE_KNOWLEDGE_VECTOR_PROVIDER_ID: ("siliconflow", (SITE_KNOWLEDGE_VECTOR_BASE_URL,)),
    "ollama": (
        "openai_compatible",
        (
            "http://localhost:11434/v1",
            "http://127.0.0.1:11434/v1",
            SITE_KNOWLEDGE_LOCAL_PREVIEW_BASE_URL,
        ),
    ),
}


def _available(provider: str, environment: str) -> bool:
    return provider != "ollama" or environment in {"dev", "development", "test"}


def model_presets(environment: str) -> list[dict[str, str]]:
    return [
        dict(id=provider, kind=kind, base_url=urls[0])
        for provider, (kind, urls) in _DIRECT.items()
        if _available(provider, environment)
    ]


def connection_allowed(environment: str, provider_id: str, kind: str, base_url: str) -> bool:
    if kind in {"web_search_provider", "image_source_provider", "vector_store_provider"}:
        return True  # Independent service contracts, not model adapters.
    url = (base_url or "").removesuffix("/")
    if kind == "rerank_provider":
        return (
            provider_id == SITE_KNOWLEDGE_VECTOR_PROVIDER_ID
            and url == SITE_KNOWLEDGE_VECTOR_BASE_URL
        )
    if provider_id in {"ollama-m4", SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID}:
        if url != SITE_KNOWLEDGE_LOCAL_PREVIEW_BASE_URL:
            return False
        provider_id = "ollama"
    if kind == "openai-compatible":
        kind = "openai_compatible"
    preset = _DIRECT.get(provider_id)
    return bool(
        preset and _available(provider_id, environment) and kind == preset[0] and url in preset[1]
    )


def valid_rerank_config(provider_type: str, role: str, config: dict[str, object]) -> bool:
    kind = str(config.get("kind") or provider_type).strip().lower()
    if "rerank_provider" not in (kind, provider_type):
        return True
    return (
        provider_type == kind == "rerank_provider"
        and role == "execution_source"
        and config.get("provider_id") == SITE_KNOWLEDGE_VECTOR_PROVIDER_ID
        and config.get("model_id") == RERANK_MODEL
        and config.get("capability_ids") == ["site_knowledge_rerank"]
        and config.get("runtime_profile_ids") == ["site-knowledge.rerank"]
        and not config.get("secretless")
        and not config.keys() & {"model_ids", "model", "rerank_model", "rerank_price_cny"}
    )


def saved_connection_allowed(environment: str, row: ProviderConnection) -> bool:
    config = row.config_json if isinstance(row.config_json, dict) else {}
    kind = str(config.get("kind") or row.provider_type).strip().lower()
    if not valid_rerank_config(row.provider_type, row.source_role, config):
        return False
    return connection_allowed(
        environment,
        connection_runtime_provider_id(row.connection_id, config),
        kind,
        row.base_url or "",
    )
