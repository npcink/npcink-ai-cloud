"""Resolve one fixed native collection from the operator's encrypted binding."""

from __future__ import annotations

import json
import re

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.db import get_session
from app.core.models import ServiceSetting
from app.core.secrets import decrypt_service_setting_secret
from app.domain.site_knowledge import article_projection, media_projection
from app.domain.site_knowledge.backends import SiteKnowledgeBackendError
from app.domain.site_knowledge.vector_profile import validated_zilliz_endpoint
from app.domain.site_knowledge.vector_profile_contract import VL_DIMENSIONS, VL_METRIC

SETTING = "native_zilliz_production_v1"
COLLECTIONS = {"article": article_projection.COLLECTION, "media": media_projection.COLLECTION}


def _invalid() -> SiteKnowledgeBackendError:
    return SiteKnowledgeBackendError(
        "site_knowledge.zilliz_config_missing", "Invalid production vector binding"
    )


def _binding(settings: Settings, endpoint: str, database: str) -> dict[str, str]:
    if (
        settings.environment != "production"
        or not isinstance(database, str)
        or not isinstance(endpoint, str)
        or not endpoint
        or not endpoint.isascii()
        or validated_zilliz_endpoint(endpoint) != endpoint
        or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", database)
    ):
        raise _invalid()
    return {"endpoint": endpoint, "database": database, **COLLECTIONS}


def scoped_settings(
    settings: Settings, row: ServiceSetting, binding: dict[str, str], scope: str
) -> Settings:
    if scope not in COLLECTIONS or row.setting_kind != SETTING or row.config_json != binding:
        raise _invalid()
    secrets = row.secret_ciphertext_json
    if not isinstance(secrets, dict) or set(secrets) != set(COLLECTIONS):
        raise _invalid()
    try:
        value = json.loads(decrypt_service_setting_secret(secrets[scope], settings=settings))
    except (ValueError, RuntimeError, TypeError):
        raise _invalid() from None
    if (
        not isinstance(value, dict)
        or value.get("scope") != scope
        or value.get("binding") != binding
    ):
        raise _invalid()
    token = value.get("token")
    if not isinstance(token, str) or not token.strip():
        raise _invalid()
    return settings.model_copy(
        update={
            "site_knowledge_zilliz_uri": binding["endpoint"],
            "site_knowledge_zilliz_database": binding["database"],
            "site_knowledge_zilliz_token": token,
            "site_knowledge_zilliz_collection": COLLECTIONS[scope],
            "site_knowledge_embedding_dimensions": VL_DIMENSIONS,
            "site_knowledge_vector_metric_type": VL_METRIC,
        }
    )


def activated(session: Session) -> bool:
    """Static delivery status, not a health probe. Never decrypt on a status read."""
    row = session.get(ServiceSetting, SETTING)
    return bool(row and row.setting_kind == SETTING and row.enabled and row.status == "ready")


def active_settings(settings: Settings, user: str, collection: str) -> Settings:
    scope = {"article_runtime": "article", "media_runtime": "media"}.get(user)
    if (
        not scope
        or COLLECTIONS[scope] != collection
        or settings.environment != "production"
        or settings.site_knowledge_vector_backend != "zilliz_cloud"
    ):
        raise _invalid()
    with get_session(settings.database_url) as session:
        row = session.get(ServiceSetting, SETTING)
        if (
            not row
            or not row.enabled
            or row.status != "ready"
            or not isinstance(row.config_json, dict)
        ):
            raise _invalid()
        binding = _binding(
            settings, row.config_json.get("endpoint", ""), row.config_json.get("database", "")
        )
        return scoped_settings(settings, row, binding, scope)
