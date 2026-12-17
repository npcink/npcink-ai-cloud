from __future__ import annotations

from app.core.config import BGE_M3_DIMENSIONS, BGE_M3_MODEL_ID

SITE_KNOWLEDGE_VECTOR_PROFILE_ID = "site-knowledge.zh.v1"
SITE_KNOWLEDGE_VECTOR_CONNECTION_ID = "site_knowledge_vector_siliconflow"
RERANK_MODEL = "Qwen/Qwen3-Reranker-0.6B"
SITE_KNOWLEDGE_VECTOR_PROVIDER_ID = "siliconflow"
SITE_KNOWLEDGE_VECTOR_PROVIDER_NAME = "SiliconFlow"
SITE_KNOWLEDGE_VECTOR_BASE_URL = "https://api.siliconflow.cn/v1"
SITE_KNOWLEDGE_VECTOR_MODEL_ID = BGE_M3_MODEL_ID
SITE_KNOWLEDGE_VECTOR_DIMENSIONS = BGE_M3_DIMENSIONS
SITE_KNOWLEDGE_VECTOR_METRIC = "COSINE"
SITE_KNOWLEDGE_VECTOR_PRODUCTION_BACKEND = "zilliz_cloud"
SITE_KNOWLEDGE_VECTOR_LOCAL_TEST_BACKEND = "postgres_json"
SITE_KNOWLEDGE_VECTOR_PROBE_REVISION = "site-knowledge-vector-probe.v1"
SITE_KNOWLEDGE_VECTOR_STORE_CONNECTION_ID = "site_knowledge_vector_zilliz"
SITE_KNOWLEDGE_VECTOR_STORE_PROVIDER_ID = "zilliz"
SITE_KNOWLEDGE_VECTOR_STORE_PROVIDER_NAME = "Zilliz Cloud"
SITE_KNOWLEDGE_VECTOR_STORE_COLLECTION = "site_knowledge_zh_v1"
SITE_KNOWLEDGE_VECTOR_STORE_PROBE_REVISION = "site-knowledge-vector-store-probe.v1"

SITE_KNOWLEDGE_LOCAL_PREVIEW_PROFILE_ID = "site-knowledge.local-preview.v1"
SITE_KNOWLEDGE_LOCAL_PREVIEW_CONNECTION_ID = "ollama_m4_embedding"
SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID = "ollama-m4-embedding"
SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_NAME = "Ollama M4 Embedding"
SITE_KNOWLEDGE_LOCAL_PREVIEW_BASE_URL = "http://host.docker.internal:11434/v1"
SITE_KNOWLEDGE_LOCAL_PREVIEW_MODEL_ID = "npcink-qwen3-vl-embedding:8b-q4_k_m-mmproj-q8"
SITE_KNOWLEDGE_LOCAL_PREVIEW_DIMENSIONS = 4096
SITE_KNOWLEDGE_LOCAL_PREVIEW_METRIC = "COSINE"
SITE_KNOWLEDGE_LOCAL_PREVIEW_PROBE_REVISION = (
    "site-knowledge-local-preview-probe.v2"
)

SITE_KNOWLEDGE_VECTOR_VERIFICATION_CONFIG_KEYS = frozenset(
    {
        "site_knowledge_profile_id",
        "site_knowledge_probe_revision",
        "site_knowledge_probe_dimensions",
        "site_knowledge_probe_metric",
        "site_knowledge_vector_store_profile_id",
        "site_knowledge_vector_store_probe_revision",
        "site_knowledge_vector_store_dimensions",
        "site_knowledge_vector_store_metric",
    }
)


def embedding_space_id(*, provider_id: str, model_id: str) -> str:
    provider = str(provider_id or "").strip().lower()
    model = str(model_id or "").strip()
    return f"{provider}:{model}"[:191]


SITE_KNOWLEDGE_VECTOR_SPACE_ID = embedding_space_id(
    provider_id=SITE_KNOWLEDGE_VECTOR_PROVIDER_ID,
    model_id=SITE_KNOWLEDGE_VECTOR_MODEL_ID,
)


def matches_vector_endpoint(config: dict[str, object], provider_type: str, base_url: str) -> bool:
    return (
        provider_type == SITE_KNOWLEDGE_VECTOR_PROVIDER_ID
        and config.get("kind", provider_type) == provider_type
        and config.get("provider_id") == SITE_KNOWLEDGE_VECTOR_PROVIDER_ID
        and (base_url or "").removesuffix("/") == SITE_KNOWLEDGE_VECTOR_BASE_URL
    )


def matches_vector_profile(config: dict[str, object], provider_type: str, base_url: str) -> bool:
    """The fixed slot needs explicit identity; never infer it from local defaults."""
    model = SITE_KNOWLEDGE_VECTOR_MODEL_ID
    dimensions = SITE_KNOWLEDGE_VECTOR_DIMENSIONS
    metric = SITE_KNOWLEDGE_VECTOR_METRIC
    return (
        matches_vector_endpoint(config, provider_type, base_url)
        and config.get("site_knowledge_profile_id") == SITE_KNOWLEDGE_VECTOR_PROFILE_ID
        and config.get("site_knowledge_probe_revision") == SITE_KNOWLEDGE_VECTOR_PROBE_REVISION
        and config.get("site_knowledge_model_id") == model
        and config.get("model_id", model) == model
        and config.get("model", model) == model
        and config.get("model_ids", [model]) == [model]
        and config.get("dimensions") == dimensions
        and config.get("site_knowledge_probe_dimensions", dimensions) == dimensions
        and str(config.get("metric")).upper() == metric
        and str(config.get("site_knowledge_probe_metric", metric)).upper() == metric
    )
