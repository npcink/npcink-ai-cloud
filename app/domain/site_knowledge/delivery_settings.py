"""Operator attestation for the existing shared WordPress delivery policies."""

from __future__ import annotations

import json
from hashlib import sha256
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer

from app.adapters.providers.base import ProviderExecutionError
from app.adapters.providers.registry import execution_connections_by_provider
from app.adapters.repositories.commercial_service_audit_repository import (
    CommercialServiceAuditRepository,
)
from app.core.config import Settings
from app.core.db import begin_sqlite_write, get_session
from app.core.models import ProviderConnection, ServiceSetting, Site
from app.domain.commercial.audit_context import ServiceAuditContext
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
    ProviderBudgetService,
)
from app.domain.site_knowledge import article_projection, media_projection, native_zilliz
from app.domain.site_knowledge.article_embedding import (
    NEW_ARTICLE_POLICY,
    ArticleEmbeddingGrant,
    _article_policy,
    account_revision,
    bind_new_article_index,
    matches_source,
    source_binding,
)
from app.domain.site_knowledge.native_media import (
    NEW_MEDIA_POLICY,
    _media_policy,
    _ready_provider,
    bind_new_media_index,
    media_index_id,
)
from app.domain.site_knowledge.vector_profile_contract import (
    SITE_KNOWLEDGE_VECTOR_PROVIDER_ID,
    VL_CONNECTION_ID,
    VL_MODEL,
    VL_PROBE_REVISION,
)

POLICIES = {"article": NEW_ARTICLE_POLICY, "media": NEW_MEDIA_POLICY}
PROVIDER = SITE_KNOWLEDGE_VECTOR_PROVIDER_ID


class DeliveryChange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    kind: Literal["article", "media"]
    operation: Literal["delivery", "search"] = "delivery"
    revision: str = Field(pattern="^[0-9a-f]{64}$")
    enabled: bool
    confirmed: bool
    evidence: str | None = Field(default=None, pattern="^[0-9]{3,12}$")
    text_price: float | None = Field(default=None, gt=0, le=1e9)
    image_price: float | None = Field(default=None, gt=0, le=1e9)

    @model_validator(mode="after")
    def check_fields(self) -> DeliveryChange:
        if self.operation == "search":
            rates = {"evidence", "text_price", "image_price"}
            if not self.confirmed or self.model_fields_set & rates:
                raise ValueError("Confirm search separately without changing rates")
            return self
        if (
            not self.confirmed
            or self.enabled != bool(self.evidence)
            or self.enabled != (self.text_price is not None)
            or (self.enabled and self.kind == "media") != (self.image_price is not None)
        ):
            raise ValueError("Confirm scope, evidence and applicable rates")
        return self


class DeliveryConflict(ValueError):
    pass


def _source(
    db: Session, settings: Settings, lock: bool,
) -> tuple[ProviderConnection | None, str, dict[str, Any]]:
    if (
        settings.environment not in {"production", "development"}
        or (settings.environment == "development" and (
            not settings.internal_auth_token or settings.allow_dev_admin_internal_token_fallback
        ))
        or settings.site_knowledge_vector_backend != "zilliz_cloud"
    ):
        return None, "environment", {}
    return _provider_budget(db, settings, lock)


def _provider_budget(
    db: Session, settings: Settings, lock: bool
) -> tuple[ProviderConnection | None, str, dict[str, Any]]:
    if settings.commercial_emergency_stop:
        return None, "emergency_stop", {}
    query = select(ProviderConnection).where(ProviderConnection.enabled.is_(True))
    if lock:
        db.scalars(
            query.where(ProviderConnection.provider_type == PROVIDER).with_for_update()
        ).all()
    rows = execution_connections_by_provider(
        db.scalars(query.options(defer(ProviderConnection.secret_ciphertext)))
    ).get(PROVIDER, [])
    if len(rows) != 1:
        return None, "provider", {}
    row = rows[0]
    if row.connection_id == VL_CONNECTION_ID or not _ready_provider(row):
        return None, "provider", {}
    try:
        limits, _ = ProviderBudgetService().native_limits(db, [PROVIDER])
    except ProviderExecutionError:
        return None, "budget", {}
    return row, "", limits


def _view(
    db: Session, settings: Settings, *, lock: bool = False,
) -> tuple[dict[str, Any], ProviderConnection | None]:
    source, blocked, limits = _source(db, settings, lock)
    result: dict[str, Any] = {"model": VL_MODEL, "blocked": blocked}
    for kind, key in POLICIES.items():
        row = db.get(ServiceSetting, key)
        cfg = row.config_json if row and isinstance(row.config_json, dict) else {}
        enabled = bool(row and row.enabled)
        valid = None
        if enabled:
            valid = (_article_policy(db, settings.environment) if kind == "article"
                     else _media_policy(db, settings.environment))
        meta = row.metadata_json if row and isinstance(row.metadata_json, dict) else {}
        search = cfg.get("native_search") is True
        rate_key = "price_revision" if kind == "article" else "revision"
        reason = ""
        if row and cfg.get("deployment") != settings.environment:
            reason = "environment"
            valid = None
        elif search and (
            not enabled or not meta.get("delivery_revision")
            or not meta.get("search_price_revision")
            or meta["search_price_revision"] != cfg.get(rate_key)
        ):
            reason = "search_policy"
        elif row and (
            row.setting_kind != key
            or row.status != "ready"
            or not cfg
            or type(cfg.get("native_search", False)) is not bool
            or (row.metadata_json is not None and not isinstance(row.metadata_json, dict))
            or (enabled and not valid)
            or (not enabled and not (row.metadata_json or {}).get("delivery_revision"))
        ):
            reason = "invalid"
        elif row and source and not matches_source(source, cfg.get("account_revision")):
            reason = "account_changed"
        elif settings.environment == "development" and not _mounted(kind):
            reason = kind + "_mount"
        material = [
            settings.environment,
            key,
            account_revision(source) if source else "",
            source_binding(source) if source else "",
            limits,
            blocked,
            enabled,
            reason,
            cfg,
            row.metadata_json if row else None,
        ]
        result[kind] = {
            "revision": sha256(json.dumps(material, sort_keys=True).encode()).hexdigest(),
            "configured": row is not None,
            "native_search": search,
            "search_managed": bool(enabled and meta.get("delivery_revision")
                                   and reason not in ("invalid", "search_policy", "environment")),
            "enabled": enabled,
            "blocked": reason,
            "text_price": cfg.get("price_input" if kind == "article" else "query_price")
            if valid
            else None,
            "image_price": cfg.get("image_price") if valid and kind == "media" else None,
        }
    return result, source


def _mounted(kind: str) -> bool:
    return (article_projection if kind == "article" else media_projection).SECRET.is_file()


def bind_new_delivery(db: Session, settings: Settings, site: Site) -> None:
    """Only a new activation may consume the matching operator policies."""
    env = settings.environment
    if env == "production":
        bind_new_article_index(db, site)
        bind_new_media_index(db, site, deployment=env)
        return
    if env != "development":
        return
    article = _article_policy(db, env)
    media = _media_policy(db, env)
    if not article and not media:
        return
    source, blocked, _ = _source(db, settings, False)
    if blocked or not source:
        return
    if article and matches_source(source, article["account_revision"]) and _mounted("article"):
        bind_new_article_index(db, site, deployment=env)
    if media and matches_source(source, media["account_revision"]) and _mounted("media"):
        bind_new_media_index(db, site, deployment=env)


def site_delivery_state(
    db: Session,
    settings: Settings,
    site_id: str,
    reader: ArticleEmbeddingGrant | None,
    media: dict[str, Any] | None,
) -> dict[str, str]:
    """Static availability only. Never issue a grant or reserve spend on a status read."""
    state = {"article": "unbound", "media": "unbound"}
    if not reader and not media:
        return state
    if settings.environment == "development":
        source, blocked, _ = _provider_budget(db, settings, False)
        active = not blocked and settings.site_knowledge_vector_backend == "zilliz_cloud"
        article_active = active and _mounted("article")
        media_active = active and _mounted("media")
        if reader and not reader.development_policy:
            reader = None
    else:
        source, blocked, _ = _source(db, settings, False)
        article_active = media_active = not blocked and native_zilliz.activated(db)
    if reader:
        index = db.get(Site, reader.read_index) if reader.read_index else None
        ready = (
            article_active
            and index is not None
            and (index.metadata_json or {}).get(article_projection.PENDING, []) == []
            and reader.incremental
            and reader.price_revision
            and source is not None and matches_source(source, reader.account_revision)
        )
        state["article"] = "ready" if ready else "paused"
    if media:
        row = db.get(ServiceSetting, media_index_id(site_id))
        ready_media = (
            media_active
            and media["enabled"]
            and row
            and (row.metadata_json or {}).get(media_projection.STATE, "ready") == "ready"
            and row.config_json
            and source is not None
            and matches_source(source, row.config_json.get("account_revision"))
        )
        state["media"] = "ready" if ready_media else "paused"
    return state


def delivery_profile(settings: Settings) -> dict[str, Any]:
    with get_session(settings.database_url) as db:
        return _view(db, settings)[0]


def save_delivery(
    settings: Settings, change: DeliveryChange, audit: ServiceAuditContext
) -> dict[str, Any]:
    key = POLICIES[change.kind]
    with get_session(settings.database_url) as db:
        begin_sqlite_write(db)
        if change.enabled:
            db.get(
                ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET, with_for_update=True
            )
        row = db.get(ServiceSetting, key, with_for_update=True)
        view, source = _view(db, settings, lock=change.enabled)
        old = view[change.kind]
        search = change.operation == "search"
        if (
            view["blocked"] == "environment"
            or old["revision"] != change.revision
            or (search and not old["search_managed"])
            or old["native_search" if search else "enabled"] == change.enabled
            or old["blocked"] in ("invalid", "search_policy", "environment")
            or (change.enabled and (view["blocked"] or old["blocked"]))
        ):
            raise DeliveryConflict
        if row is None:
            row = ServiceSetting(setting_id=key, setting_kind=key, status="ready")
            db.add(row)
        cfg = dict(row.config_json or {})
        meta = dict(row.metadata_json or {})
        if search:
            price_revision = cfg["price_revision" if change.kind == "article" else "revision"]
            cfg["native_search"] = change.enabled
            if change.enabled:
                meta["search_price_revision"] = price_revision
        elif change.enabled:
            if source is None:
                raise DeliveryConflict
            price_revision = uuid4().hex
            cfg.update(
                deployment=settings.environment,
                retrieval="milvus",
                incremental=True,
                account_revision=cfg.get("account_revision") or source_binding(source),
            )
            if change.kind == "article":
                cfg.update(
                    probe_revision=VL_PROBE_REVISION,
                    price_revision=price_revision,
                    price_input=change.text_price,
                )
            else:
                cfg.update(
                    probe="vl8b-pixels-4096.v1",
                    revision=price_revision,
                    query_price=change.text_price,
                    image_price=change.image_price,
                )
        else:
            price_revision = None
            cfg["native_search"] = False
        if not cfg.get("native_search"):
            meta.pop("search_price_revision", None)
        row.config_json = cfg
        if not search:
            row.enabled = change.enabled
        row.metadata_json = {**meta, "delivery_revision": uuid4().hex}
        try:
            db.flush()
            result, _ = _view(db, settings)
            if change.enabled and (result["blocked"] or result[change.kind]["blocked"]):
                raise DeliveryConflict
            CommercialServiceAuditRepository(db).record_service_audit_event(
                account_id=None,
                site_id=None,
                key_id=None,
                subscription_id=None,
                plan_id=None,
                plan_version_id=None,
                scope_kind="service_setting",
                scope_id=key,
                event_kind="site_knowledge.delivery.save",
                outcome="succeeded",
                method=audit.method,
                path=audit.path,
                trace_id=audit.trace_id,
                idempotency_key=audit.idempotency_key,
                actor_kind=audit.actor_kind,
                actor_ref=audit.actor_ref,
                payload_json={
                    "operation": change.operation,
                    "enabled": row.enabled,
                    "native_search": result[change.kind]["native_search"],
                    "operator_attested": change.enabled and not search,
                    "evidence_id": change.evidence,
                    "price_revision": price_revision,
                    "text_price": change.text_price,
                    "image_price": change.image_price,
                    "revision": result[change.kind]["revision"],
                },
            )
            db.commit()
        except IntegrityError as exc:
            raise DeliveryConflict from exc
        return result
