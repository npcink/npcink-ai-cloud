"""Trusted deployment operations only. No runtime selection or WordPress input."""

from __future__ import annotations

import json
from typing import Literal

from app.core.config import Settings
from app.core.db import get_session
from app.core.models import ServiceSetting
from app.core.secrets import encrypt_service_setting_secret
from app.domain.site_knowledge.backends import (
    SiteKnowledgeBackendError,
    ZillizCloudSiteKnowledgeBackend,
)
from app.domain.site_knowledge.native_zilliz import (
    COLLECTIONS,
    SETTING,
    _binding,
    _invalid,
    scoped_settings,
)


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
            if row.config_json != binding:
                # Moving a dataset requires separate migration and readiness evidence.
                raise _invalid()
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
        _probe(scoped_settings(settings, row, binding, scope))


def _probe(scoped: Settings) -> None:
    try:
        backend = ZillizCloudSiteKnowledgeBackend(scoped)
        backend.client.close()
    except SiteKnowledgeBackendError as exc:
        raise SiteKnowledgeBackendError(exc.error_code, exc.message) from None
    except Exception:
        raise SiteKnowledgeBackendError(
            "site_knowledge.zilliz_connection_failed", "Production metadata probe failed"
        ) from None


def activate(settings: Settings, *, endpoint: str, database: str) -> None:
    """Explicit operator action after independent RBAC and dataset acceptance.

    Probe both staged identities under the same row lock. A successful verify()
    alone is never authorization, and no probe performs a data write.
    """
    binding = _binding(settings, endpoint, database)
    if (
        settings.site_knowledge_vector_backend != "zilliz_cloud"
        or settings.commercial_emergency_stop
    ):
        raise _invalid()
    with get_session(settings.database_url) as session, session.begin():
        row = session.get(ServiceSetting, SETTING, with_for_update=True)
        if not row:
            raise _invalid()
        _check_owner(row)
        article = scoped_settings(settings, row, binding, "article")
        media = scoped_settings(settings, row, binding, "media")
        if article.site_knowledge_zilliz_token == media.site_knowledge_zilliz_token:
            raise _invalid()
        _probe(article)
        _probe(media)
        row.enabled, row.status = True, "ready"


def deactivate(settings: Settings, *, endpoint: str, database: str) -> None:
    """Stop new clients without deleting encrypted credentials or calling the cluster."""
    binding = _binding(settings, endpoint, database)
    with get_session(settings.database_url) as session, session.begin():
        row = session.get(ServiceSetting, SETTING, with_for_update=True)
        if (
            not row
            or row.setting_kind != SETTING
            or row.config_json != binding
            or not row.enabled
            or row.status != "ready"
        ):
            raise _invalid()
        row.enabled, row.status = False, "staged"
