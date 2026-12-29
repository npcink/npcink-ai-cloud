"""Trusted deployment operations only. No runtime selection or WordPress input."""

from __future__ import annotations

import json
import re
from typing import Literal

from app.core.config import Settings
from app.core.db import get_session
from app.core.models import ServiceSetting
from app.core.secrets import decrypt_service_setting_secret, encrypt_service_setting_secret
from app.domain.site_knowledge import article_projection, media_projection
from app.domain.site_knowledge.backends import (
    SiteKnowledgeBackendError,
    ZillizCloudSiteKnowledgeBackend,
)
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
        or not endpoint
        or not endpoint.isascii()
        or validated_zilliz_endpoint(endpoint) != endpoint
        or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", database)
    ):
        raise _invalid()
    return {"endpoint": endpoint, "database": database, **COLLECTIONS}


def _check_owner(row: ServiceSetting) -> None:
    if row.setting_kind != SETTING or row.enabled or row.status != "staged":
        raise _invalid()


def stage(
    settings: Settings, *, endpoint: str, database: str, article_token: str, media_token: str
) -> None:
    """Atomically stage both scoped credentials, without contacting the cluster."""
    binding = _binding(settings, endpoint, database)
    tokens = {"article": article_token.strip(), "media": media_token.strip()}
    if not all(tokens.values()) or tokens["article"] == tokens["media"]:
        raise _invalid()
    secrets = {
        scope: encrypt_service_setting_secret(
            json.dumps({"binding": binding, "scope": scope, "token": token}), settings=settings
        )
        for scope, token in tokens.items()
    }
    with get_session(settings.database_url) as session:
        row = session.get(ServiceSetting, SETTING, with_for_update=True)
        if row is None:
            row = ServiceSetting(
                setting_id=SETTING, setting_kind=SETTING, enabled=False, status="staged"
            )
            session.add(row)
        else:
            _check_owner(row)
        row.config_json = binding
        row.secret_ciphertext_json = secrets
        session.commit()


def verify(
    settings: Settings, *, endpoint: str, database: str, scope: Literal["article", "media"]
) -> None:
    """Explicit metadata-only probe of one expected target. Never promote on success."""
    binding = _binding(settings, endpoint, database)
    if scope not in COLLECTIONS:
        raise _invalid()
    with get_session(settings.database_url) as session:
        row = session.get(ServiceSetting, SETTING)
        if row is None or row.config_json != binding:
            raise _invalid()
        _check_owner(row)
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
    scoped = settings.model_copy(
        update={
            "site_knowledge_zilliz_uri": endpoint,
            "site_knowledge_zilliz_database": database,
            "site_knowledge_zilliz_token": token,
            "site_knowledge_zilliz_collection": COLLECTIONS[scope],
            "site_knowledge_embedding_dimensions": VL_DIMENSIONS,
            "site_knowledge_vector_metric_type": VL_METRIC,
        }
    )
    try:
        backend = ZillizCloudSiteKnowledgeBackend(scoped)
        backend.client.close()
    except SiteKnowledgeBackendError as exc:
        raise SiteKnowledgeBackendError(exc.error_code, exc.message) from None
    except Exception:
        raise SiteKnowledgeBackendError(
            "site_knowledge.zilliz_connection_failed", "Production metadata probe failed"
        ) from None
