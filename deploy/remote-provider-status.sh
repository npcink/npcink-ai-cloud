#!/usr/bin/env bash
set -euo pipefail

SCRIPT_SOURCE="${BASH_SOURCE[0]:-}"
if [ -n "${SCRIPT_SOURCE}" ] && [ "${SCRIPT_SOURCE}" != "bash" ] && [ -e "${SCRIPT_SOURCE}" ]; then
	ROOT_DIR="$(cd "$(dirname "${SCRIPT_SOURCE}")/.." && pwd -P)"
else
	ROOT_DIR="$(pwd -P)"
fi
. "${ROOT_DIR}/deploy/common.sh"

npcink_ai_cloud_require_cmd docker

npcink_ai_cloud_compose "${ROOT_DIR}" exec -T api python - <<'PY'
from __future__ import annotations

import json
from dataclasses import asdict

from sqlalchemy import func, select

from app.adapters.providers.registry import resolve_live_provider_adapters
from app.core.config import Settings
from app.core.db import get_session
from app.core.models import CatalogInstance, CatalogModel, CatalogProvider
from app.domain.provider_connections.runtime_settings import (
    apply_provider_connection_runtime_settings,
)
from app.domain.provider_connections.service import ProviderConnectionAdminService


settings = Settings()
runtime_projection = apply_provider_connection_runtime_settings(settings)
providers = resolve_live_provider_adapters(settings, include_enabled_connections=True)
provider_connections = ProviderConnectionAdminService(
    settings.database_url,
    settings,
).list_connections()["connections"]

connection_provider_ids = {row["provider_id"] for row in provider_connections if row["provider_id"]}
provider_ids = connection_provider_ids | providers.keys()
ready_ids = {
    row["provider_id"] for row in provider_connections if row["enabled"] and row["configured"]
}

with get_session(settings.database_url) as session:
    catalog_rows = session.execute(
        select(
            CatalogProvider.provider_id,
            CatalogProvider.adapter_type,
            CatalogProvider.status,
            CatalogProvider.last_refreshed_at,
        ).where(CatalogProvider.provider_id.in_(provider_ids))
    ).all()
    model_counts = dict(
        session.execute(
            select(CatalogModel.provider_id, func.count())
            .where(CatalogModel.provider_id.in_(provider_ids))
            .group_by(CatalogModel.provider_id)
        ).all()
    )
    instance_counts = dict(
        session.execute(
            select(CatalogInstance.provider_id, func.count())
            .where(CatalogInstance.provider_id.in_(provider_ids))
            .group_by(CatalogInstance.provider_id)
        ).all()
    )

catalog = {
    provider_id: {
        "provider_id": provider_id,
        "adapter_type": adapter_type,
        "catalog_status": status,
        "catalog_last_refreshed_at": refreshed.isoformat() if refreshed else None,
        "catalog_models_total": model_counts.get(provider_id, 0),
        "catalog_instances_total": instance_counts.get(provider_id, 0),
    }
    for provider_id, adapter_type, status, refreshed in catalog_rows
}

payload = {
    "environment": settings.environment,
    "database": {
        "configured": bool(settings.database_url),
        "secret_exposure": "redacted",
    },
    "providers": [
        {
            "provider_id": provider_id,
            "configured": provider_id in ready_ids,
            "registered": provider_id in providers,
            "catalog": catalog.get(provider_id),
        }
        for provider_id in sorted(provider_ids)
    ],
    "provider_connections": [
        {
            "connection_id": item.get("connection_id"),
            "provider_id": item.get("provider_id"),
            "kind": item.get("kind"),
            "source_role": item.get("source_role"),
            "enabled": item.get("enabled"),
            "configured": item.get("configured"),
            "status": item.get("status"),
            "capability_ids": item.get("capability_ids"),
            "runtime_profile_ids": item.get("runtime_profile_ids"),
        }
        for item in provider_connections
    ],
    "runtime_provider_projection": asdict(runtime_projection),
    "provider_truth": "db_managed_provider_connections",
    "secret_exposure": "none",
}

print(json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True))
PY
