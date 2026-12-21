from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import (
    DEFAULT_EMBEDDING_DIMENSIONS,
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_EMBEDDING_PROVIDER,
    Settings,
)
from app.core.db import get_session
from app.core.models import ProviderConnection
from app.core.secrets import decrypt_provider_connection_secret
from app.domain.provider_connections.admission import saved_connection_allowed
from app.domain.site_knowledge.vector_profile_contract import (
    SITE_KNOWLEDGE_LOCAL_PREVIEW_BASE_URL,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_DIMENSIONS,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_METRIC,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_MODEL_ID,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_PROBE_REVISION,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_PROFILE_ID,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID,
)


@dataclass(slots=True)
class RuntimeProviderSettingsProjection:
    applied_count: int = 0
    web_search_count: int = 0
    image_source_count: int = 0
    embedding_count: int = 0
    rerank_count: int = 0
    vector_store_count: int = 0


def load_runtime_connections(settings: Settings) -> list[ProviderConnection]:
    database_url = str(getattr(settings, "database_url", "") or "").strip()
    if not database_url:
        return []
    try:
        with get_session(database_url) as session:
            return list(session.scalars(
                select(ProviderConnection).order_by(ProviderConnection.connection_id.asc())
            ))
    except SQLAlchemyError:
        return []


def apply_provider_connection_runtime_settings(
    settings: Settings, *, connections: list[ProviderConnection] | None = None,
) -> RuntimeProviderSettingsProjection:
    """Project DB-managed provider connections onto legacy Settings fields.

    Runtime modules still consume Settings. This bridge lets DB-managed provider
    connections become the primary source without turning Cloud into a second
    ability/workflow/router control plane.
    """

    projection = RuntimeProviderSettingsProjection()
    settings.site_knowledge_rerank_provider = "disabled"
    all_rows = load_runtime_connections(settings) if connections is None else connections

    # An initially empty registry preserves explicit settings. Losing a managed
    # row must never restore environment credentials or retain an old projection.
    if all_rows or settings._vector_settings_db_owned:
        settings._vector_settings_db_owned = True
        _reset_vector_settings(settings)
    if not all_rows:
        return projection

    rows = [row for row in all_rows if row.enabled]
    settings.image_source_provider = "disabled"
    # Include disabled rows: a previously selected key must not survive a reload.
    if any(
        _string(_dict(row.config_json).get("kind") or row.provider_type).lower()
        == "image_source_provider" for row in all_rows
    ):
        settings.image_source_unsplash_access_key = None
        settings.image_source_pixabay_api_key = None
        settings.image_source_pexels_api_key = None
    image_source_seen = False
    embedding_seen = False
    rerank_count = sum(row.provider_type == "rerank_provider" for row in rows)
    applied_provider_channels: set[tuple[str, str]] = set()
    for row in rows:
        config = _dict(row.config_json)
        kind = _string(config.get("kind") or row.provider_type).lower()
        provider_id = _string(config.get("provider_id") or row.connection_id).lower()
        provider_channel_key = (kind, provider_id)
        if provider_channel_key in applied_provider_channels:
            continue
        capability_ids = _string_list(config.get("capability_ids"))
        runtime_profile_ids = _string_list(config.get("runtime_profile_ids"))
        # Runtime resolves priced search connections directly. Never copy their secrets to Settings.
        if kind == "web_search_provider" or not saved_connection_allowed(settings.environment, row):
            continue
        if kind not in {"rerank_provider", "image_source_provider"} and (
            provider_id != SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID
            or "embedding" not in capability_ids or "embed.default" not in runtime_profile_ids
        ):
            continue
        credential = _decrypt_connection_credential(settings, row)
        if not _string(credential) and not config.get("secretless"):
            continue
        if kind == "rerank_provider":
            if rerank_count == 1 and credential and row.status == "ready":
                settings.site_knowledge_rerank_provider = provider_id
                projection.rerank_count += 1
                projection.applied_count += 1
            continue
        if kind == "image_source_provider":
            applied = _apply_image_source_connection(
                settings,
                row=row,
                provider_id=provider_id,
                credential=credential,
                config=config,
                provider_seen=image_source_seen,
            )
            if applied:
                projection.image_source_count += 1
                projection.applied_count += 1
                applied_provider_channels.add(provider_channel_key)
                image_source_seen = True
            continue
        if not embedding_seen and is_local_preview_embedding_connection(settings, row):
            settings.site_knowledge_embedding_provider = provider_id
            settings.site_knowledge_embedding_model = SITE_KNOWLEDGE_LOCAL_PREVIEW_MODEL_ID
            settings.site_knowledge_embedding_dimensions = SITE_KNOWLEDGE_LOCAL_PREVIEW_DIMENSIONS
            projection.embedding_count += 1
            projection.applied_count += 1
            embedding_seen = True
    return projection


def _reset_vector_settings(settings: Settings) -> None:
    settings.siliconflow_provider_enabled = False
    settings.siliconflow_api_key = None
    settings.site_knowledge_zilliz_uri = None
    settings.site_knowledge_zilliz_token = None
    settings.site_knowledge_embedding_provider = DEFAULT_EMBEDDING_PROVIDER
    settings.site_knowledge_embedding_model = DEFAULT_EMBEDDING_MODEL
    settings.site_knowledge_embedding_dimensions = DEFAULT_EMBEDDING_DIMENSIONS
    settings.site_knowledge_vector_backend = "postgres_json"


def _apply_image_source_connection(
    settings: Settings,
    *,
    row: ProviderConnection,
    provider_id: str,
    credential: str,
    config: dict[str, Any],
    provider_seen: bool,
) -> bool:
    if not credential:
        return False
    if provider_id == "unsplash":
        settings.image_source_unsplash_base_url = (
            row.base_url or settings.image_source_unsplash_base_url
        )
        settings.image_source_unsplash_access_key = credential
    elif provider_id == "pixabay":
        settings.image_source_pixabay_base_url = (
            row.base_url or settings.image_source_pixabay_base_url
        )
        settings.image_source_pixabay_api_key = credential
    elif provider_id == "pexels":
        settings.image_source_pexels_base_url = (
            row.base_url or settings.image_source_pexels_base_url
        )
        settings.image_source_pexels_api_key = credential
    else:
        return False

    settings.image_source_timeout_seconds = _positive_float(
        config.get("timeout_seconds"), settings.image_source_timeout_seconds
    )
    if not provider_seen:
        settings.image_source_provider = _string(config.get("provider_mode") or "auto").lower()
    return True


def is_local_preview_embedding_connection(settings: Settings, row: ProviderConnection) -> bool:
    config = _dict(row.config_json)
    environment = str(settings.environment or "").strip().lower()
    if environment not in {"development", "dev", "test"}:
        return False
    if (
        row.status != "ready"
        or _string(config.get("kind") or row.provider_type) != "openai_compatible"
    ):
        return False
    if not bool(config.get("secretless")):
        return False
    if str(row.base_url or "").rstrip("/") != SITE_KNOWLEDGE_LOCAL_PREVIEW_BASE_URL:
        return False
    if str(config.get("local_preview_profile_id") or "") != (
        SITE_KNOWLEDGE_LOCAL_PREVIEW_PROFILE_ID
    ):
        return False
    if str(config.get("local_preview_probe_revision") or "") != (
        SITE_KNOWLEDGE_LOCAL_PREVIEW_PROBE_REVISION
    ):
        return False
    if _site_knowledge_embedding_model(
        config,
        fallback=settings.site_knowledge_embedding_model,
    ) != SITE_KNOWLEDGE_LOCAL_PREVIEW_MODEL_ID:
        return False
    if _int(config.get("dimensions"), 0) != SITE_KNOWLEDGE_LOCAL_PREVIEW_DIMENSIONS:
        return False
    if _string(config.get("metric")).upper() != SITE_KNOWLEDGE_LOCAL_PREVIEW_METRIC:
        return False

    return True


def _site_knowledge_embedding_model(config: dict[str, Any], *, fallback: object) -> str:
    requested = _string(config.get("site_knowledge_model_id"))
    declared_models = _string_list(config.get("model_ids"))
    if requested:
        if declared_models and requested not in declared_models:
            return ""
        return requested
    return _string(config.get("model_id") or config.get("model") or fallback)


def _decrypt_connection_credential(settings: Settings, row: ProviderConnection) -> str:
    ciphertext = _string(row.secret_ciphertext)
    if not ciphertext:
        return ""
    try:
        return decrypt_provider_connection_secret(ciphertext, settings=settings)
    except RuntimeError:
        return ""


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _string(value: object) -> str:
    return str(value or "").strip()


def _string_list(value: object) -> list[str]:
    if isinstance(value, list):
        raw_items = value
    elif isinstance(value, str):
        raw_items = value.split(",")
    else:
        raw_items = []
    normalized: list[str] = []
    for item in raw_items:
        text = str(item or "").strip()
        if text and text not in normalized:
            normalized.append(text)
    return normalized


def _positive_float(value: object, default: object) -> float:
    raw_value: Any = value
    raw_default: Any = default
    try:
        number = float(raw_value)
    except (TypeError, ValueError):
        number = float(raw_default or 0)
    return max(0.001, number)


def _int(value: object, default: object) -> int:
    raw_value: Any = value
    raw_default: Any = default
    try:
        return int(raw_value)
    except (TypeError, ValueError):
        return int(raw_default or 0)
