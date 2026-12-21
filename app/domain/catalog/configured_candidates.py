"""Complete a partial upstream catalog without fetching or persisting anything."""

import re
from typing import Any

from app.adapters.providers.base import (
    CatalogInstanceSeed,
    CatalogModelSeed,
    ProviderCatalogSnapshot,
)
from app.adapters.providers.openai import LEGACY_IMAGE_MODEL_HINTS, OpenAIProviderAdapter
from app.core.models import ProviderConnection
from app.domain.provider_connections.model_allowlist import PROJECTED_ID_LIMIT, connection_model_ids
from app.domain.provider_connections.model_identity import (
    catalog_model_namespace,
    resolve_catalog_model_id,
    resolve_runtime_model_id,
)


def merge_configured_catalog_candidates(
    row: ProviderConnection,
    snapshot: ProviderCatalogSnapshot,
    *,
    adapter: object = None,
) -> ProviderCatalogSnapshot:
    """Keep enabled models visible when an upstream catalog response is partial."""

    config = row.config_json if isinstance(row.config_json, dict) else {}
    metadata = row.metadata_json if isinstance(row.metadata_json, dict) else {}
    selected_model_ids = connection_model_ids(config, metadata, max_length=PROJECTED_ID_LIMIT)
    if not selected_model_ids:
        return snapshot

    provider_id = str(
        snapshot.provider_id or config.get("provider_id") or row.connection_id
    ).strip()
    namespace_prefix = catalog_model_namespace(provider_id, config, row.provider_type)
    upstream_models = list(snapshot.models or [])
    seen_model_ids = {
        resolve_catalog_model_id(model.model_id, namespace_prefix) for model in upstream_models
    }
    preview = metadata.get("model_catalog_preview")
    models = preview.get("models") if isinstance(preview, dict) else None
    preview_models = {
        resolve_catalog_model_id(model_id, namespace_prefix): item
        for item in (models if isinstance(models, list) else [])
        if isinstance(item, dict) and (model_id := str(item.get("model_id") or "").strip())
    }

    configured_candidates: list[CatalogModelSeed] = []
    for selected_model_id in selected_model_ids:
        catalog_model_id = resolve_catalog_model_id(selected_model_id, namespace_prefix)
        if catalog_model_id in seen_model_ids:
            continue
        seen_model_ids.add(catalog_model_id)
        preview_model = preview_models.get(catalog_model_id, {})
        if str(preview_model.get("feature") or "").strip().lower() in {"audio", "audio_generation"}:
            continue  # Retired candidates must not fall through to text.
        if isinstance(adapter, OpenAIProviderAdapter):
            candidate = adapter.build_configured_catalog_candidate(
                selected_model_id, preview=preview_model,
            )
            if candidate is None:
                # Never replace an adapter rejection with a guessed endpoint.
                continue
            if adapter.adapter_type == "openai" or candidate.feature == "image_generation":
                configured_candidates.append(candidate)
                continue
        feature = _configured_candidate_feature(selected_model_id, preview_model)
        configured_candidates.append(
            CatalogModelSeed(
                model_id=catalog_model_id,
                family=str(preview_model.get("family") or "").strip()
                or selected_model_id.split("/", 1)[-1].split("-", 1)[0],
                feature=feature,
                status="available",
                context_window=_optional_int(preview_model.get("context_window")),
                price_input=None,
                price_output=None,
                is_deprecated=bool(preview_model.get("is_deprecated")),
                fallback_candidate=False,
                raw_json={
                    "catalog_source": "configured_selection",
                    "upstream_status": "missing_from_latest_catalog",
                    "upstream_model_id": resolve_runtime_model_id(
                        selected_model_id, namespace_prefix,
                    ),
                    "reference_source": "saved_provider_catalog_preview"
                    if preview_model
                    else "configured_model_id",
                },
                instances=[
                    CatalogInstanceSeed(
                        instance_id=(
                            f"{_catalog_slug(provider_id)}-global-{_catalog_slug(catalog_model_id)}"
                        ),
                        endpoint_variant=_configured_candidate_endpoint(feature),
                        region="global",
                        capability_tags=[
                            feature,
                            "configured_candidate",
                            "upstream_missing",
                        ],
                        health_status="unknown",
                        is_default=False,
                        weight=50,
                    )
                ],
            )
        )

    if not configured_candidates:
        return snapshot
    return ProviderCatalogSnapshot(
        provider_id=snapshot.provider_id,
        display_name=snapshot.display_name,
        adapter_type=snapshot.adapter_type,
        models=[*upstream_models, *configured_candidates],
    )


def _configured_candidate_feature(model_id: str, preview_model: dict[str, Any]) -> str:
    preview_feature = str(preview_model.get("feature") or "").strip().lower()
    if preview_feature in {"text", "vision", "embedding", "image_generation"}:
        return preview_feature
    model_key = model_id.lower()
    if any(keyword in model_key for keyword in LEGACY_IMAGE_MODEL_HINTS):
        return "image_generation"
    return "text"


def _configured_candidate_endpoint(feature: str) -> str:
    if feature == "image_generation":
        return "image_generations"
    if feature == "embedding":
        return "embeddings"
    return "responses"


def _catalog_slug(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return normalized or "model"


def _optional_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None
