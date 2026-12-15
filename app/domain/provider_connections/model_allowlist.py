from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from app.adapters.providers.registry import EXECUTION_PROVIDER_SOURCE_ROLES
from app.core.config import Settings
from app.core.db import get_session
from app.core.models import CatalogInstance, CatalogModel, ProviderConnection
from app.domain.provider_connections.model_identity import (
    connection_model_namespace,
    resolve_catalog_model_id,
)

PROJECTED_ID_LIMIT = 128


@dataclass(frozen=True, slots=True)
class ProviderModelAllowlist:
    allowed_model_ids_by_provider: dict[str, set[str]]
    fallback_execution_provider_ids: set[str]
    enforced: bool

    def allows(self, *, provider_id: str, model_id: str) -> bool:
        provider_models = self.allowed_model_ids_by_provider.get(provider_id)
        if provider_models is not None:
            return model_id in provider_models
        return provider_id in self.fallback_execution_provider_ids


def hosted_candidate_catalog_block(
    instance: CatalogInstance | None, model: CatalogModel | None,
    allowlist: ProviderModelAllowlist,
) -> str:
    """Catalog eligibility, not paid capability or real-use verification."""
    if instance is None or model is None:
        return "not_in_runtime_catalog"
    if not allowlist.allows(provider_id=instance.provider_id, model_id=instance.model_id):
        return "not_enabled_for_execution"
    if model.status != "available" or model.is_deprecated:
        return "catalog_unavailable"
    if instance.health_status == "unhealthy":
        return "unhealthy"
    return ""


def build_provider_model_allowlist(
    database_url: str,
    *,
    settings: Settings | None = None,
    execution_provider_ids: set[str] | None = None,
) -> ProviderModelAllowlist:
    fallback_execution_provider_ids = execution_provider_ids or set()
    if not database_url:
        return ProviderModelAllowlist(
            allowed_model_ids_by_provider={},
            fallback_execution_provider_ids=fallback_execution_provider_ids,
            enforced=False,
        )

    with get_session(database_url) as session:
        rows = list(
            session.scalars(
                select(ProviderConnection).where(ProviderConnection.enabled.is_(True))
            )
        )

    return provider_model_allowlist_from_connections(
        rows, execution_provider_ids=fallback_execution_provider_ids,
    )


def provider_model_allowlist_from_connections(
    rows: Iterable[ProviderConnection], *, execution_provider_ids: set[str] | None = None,
) -> ProviderModelAllowlist:
    fallback_execution_provider_ids = execution_provider_ids or set()
    allowed_model_ids_by_provider: dict[str, set[str]] = {}
    for row in rows:
        config = _dict(row.config_json)
        metadata = _dict(row.metadata_json)
        provider_id = str(config.get("provider_id") or row.connection_id or "").strip()
        if not provider_id or not _connection_execution_ready(
            row,
            config,
            execution_provider_ids=fallback_execution_provider_ids,
        ):
            continue
        model_ids = connection_model_ids(config, metadata)
        # An explicit empty choice must deny this provider, not fall through to defaults.
        if not model_ids and "model_ids" not in config:
            continue
        namespace = connection_model_namespace(provider_id, config, row.provider_type)
        allowed_model_ids_by_provider.setdefault(provider_id, set()).update(
            resolve_catalog_model_id(model_id, namespace) for model_id in model_ids
        )

    return ProviderModelAllowlist(
        allowed_model_ids_by_provider=allowed_model_ids_by_provider,
        fallback_execution_provider_ids=fallback_execution_provider_ids,
        enforced=bool(allowed_model_ids_by_provider),
    )


def _connection_execution_ready(
    row: ProviderConnection,
    config: dict[str, Any],
    *,
    execution_provider_ids: set[str],
) -> bool:
    provider_id = str(config.get("provider_id") or row.connection_id or "").strip()
    if str(row.source_role or "").strip() not in EXECUTION_PROVIDER_SOURCE_ROLES:
        return False
    if provider_id in execution_provider_ids:
        return True
    configured = (
        bool(str(row.secret_ciphertext or "").strip())
        or bool(config.get("secretless"))
        or provider_id == "jina_reader"
    )
    if not configured:
        return False
    return True


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _normalize_connection_ids(value: object, *, max_length: int | None = None) -> list[str]:
    items = value.split(",") if isinstance(value, str) else value
    if not isinstance(items, list):
        return []
    normalized: list[str] = []
    for item in items:
        text = str(item or "").strip()
        if text and text not in normalized:
            normalized.append(text[:max_length])
    return normalized


def normalize_projected_ids(value: object) -> list[str]:
    return _normalize_connection_ids(value, max_length=PROJECTED_ID_LIMIT)


def connection_model_ids(
    config: dict[str, Any], metadata: dict[str, Any], *, max_length: int | None = None,
) -> list[str]:
    """An explicit empty selection wins. Never truncate execution allowlist IDs."""
    selected = config.get("model_ids", metadata.get("model_ids"))
    return _normalize_connection_ids(selected, max_length=max_length)
