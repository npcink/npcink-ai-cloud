from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import InvalidOperation
from typing import Any
from uuid import uuid4

from app.adapters.providers.base import ProviderAdapter, ProviderCatalogSnapshot
from app.adapters.providers.compatibility import TEXT_ENDPOINTS
from app.adapters.providers.registry import (
    EXECUTION_PROVIDER_SOURCE_ROLES,
    build_provider_adapters,
    connection_can_supply_credential,
    execution_connections_by_provider,
)
from app.adapters.providers.route_identity import provider_connection_route
from app.adapters.repositories.catalog_repository import CatalogRepository
from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.models import ProviderCallRecord, ProviderConnection
from app.domain.catalog.configured_candidates import merge_configured_catalog_candidates
from app.domain.catalog.pricing import (
    IMAGE_PRICE_CNY,
    IMAGE_PRICE_SOURCE,
    TEXT_PRICE_CNY,
    TEXT_PRICE_FIELDS,
    cny_image_rate,
    cny_text_rates,
    has_native_price,
    project_image_price_cny,
    project_text_price_cny,
)
from app.domain.health.scoring import assess_instance_health
from app.domain.hosted_model_defaults import (
    AUDIO_NARRATION_MODEL_ID,
    AUDIO_NARRATION_PROFILE_ID,
    AUDIO_NARRATION_QUALITY_MODEL_ID,
    AUDIO_NARRATION_QUALITY_PROFILE_ID,
    CATALOG_IMAGE_GENERATION_MODEL_ID,
    DEFAULT_MODEL_TIMEOUT_MS,
    FREE_GPT55_TEXT_PROFILE_ID,
    LEGACY_BALANCED_TEXT_PROFILE_ID,
    LEGACY_IMAGE_GENERATION_PROFILE_ID,
    TEXT_AI_PROFILE_ID,
    VISION_AI_PROFILE_ID,
)
from app.domain.model_capabilities.contracts import model_supports_execution_kind
from app.domain.model_capabilities.evidence import (
    capability_evidence_is_current,
    capability_route_fingerprint,
    image_dispatch_fingerprint,
    text_dispatch_fingerprint,
)
from app.domain.provider_connections.cost_evidence import native_quote_overrides
from app.domain.provider_connections.model_allowlist import (
    hosted_candidate_catalog_block,
    provider_model_allowlist_from_connections,
)
from app.domain.provider_connections.model_identity import connection_runtime_provider_id
from app.domain.wordpress_ai_connector.routing_profiles import (
    ADMIN_PROFILE_REVISION_PREFIX,
    TEXT_MODEL_CONSUMER_PROFILE_IDS,
    WP_AI_CONNECTOR_AUDIO_GENERATION_PROFILE_ID,
    WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID,
    WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID,
    WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID,
    runtime_candidate_source_profile_id,
    wordpress_ai_profile_supports_endpoint,
)

# Existing catalog clients still consume these tiers. Do not use them for protocol
# selection or the WordPress text chain. See docs/engineering/provider-simplification.md.
_LEGACY_TEXT_TIERS = {
    "text.economy": ("economy", "balanced"),
    LEGACY_BALANCED_TEXT_PROFILE_ID: ("balanced", "economy", "quality"),
    "text.quality": ("quality", "balanced"),
}

DEFAULT_RECOMMENDED_PROFILE_IDS = (
    TEXT_AI_PROFILE_ID,
    FREE_GPT55_TEXT_PROFILE_ID,
    *_LEGACY_TEXT_TIERS,
    VISION_AI_PROFILE_ID,
    "vision.default",
    AUDIO_NARRATION_PROFILE_ID,
    AUDIO_NARRATION_QUALITY_PROFILE_ID,
    LEGACY_IMAGE_GENERATION_PROFILE_ID,
    "embed.default",
)

_PREFERRED_MODEL_BY_PROFILE = {
    LEGACY_IMAGE_GENERATION_PROFILE_ID: CATALOG_IMAGE_GENERATION_MODEL_ID,
    WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID: CATALOG_IMAGE_GENERATION_MODEL_ID,
    AUDIO_NARRATION_PROFILE_ID: AUDIO_NARRATION_MODEL_ID,
    WP_AI_CONNECTOR_AUDIO_GENERATION_PROFILE_ID: AUDIO_NARRATION_MODEL_ID,
    AUDIO_NARRATION_QUALITY_PROFILE_ID: AUDIO_NARRATION_QUALITY_MODEL_ID,
}

WP_AI_EXECUTION_CAPABILITY_BY_KIND = {
    "text": "text_generation",
    "vision": "vision",
    "image_generation": "image_generation",
    "audio_generation": "audio_generation",
}


class CatalogPublishConflict(RuntimeError):
    """The prepared batch cannot be published without crossing the pricing boundary."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code


class CatalogService:
    def __init__(
        self,
        database_url: str,
        providers: dict[str, ProviderAdapter] | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.database_url = database_url
        self.settings = settings or get_settings()
        self.providers = (
            providers if providers is not None else build_provider_adapters(self.settings)
        )

    def get_revision(self) -> dict[str, str]:
        with get_session(self.database_url) as session:
            repository = CatalogRepository(session)
            latest = repository.get_latest_revision()

        if latest is None:
            return {"revision": "bootstrap", "source": "bootstrap"}

        return {
            "revision": latest.revision,
            "source": latest.source,
        }

    def list_models(
        self,
        *,
        provider_id: str | None = None,
        feature: str | None = None,
        status: str | None = None,
        search: str | None = None,
        fallback_candidate: bool | None = None,
        recommended_for: str | None = None,
        deprecated_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        with get_session(self.database_url) as session:
            repository = CatalogRepository(session)
            recommended_sets = self._build_recommended_sets(repository)
            recommended_index = self._build_recommended_index(recommended_sets)
            revision = repository.get_latest_revision()

            if recommended_for:
                model_ids = recommended_sets.get(recommended_for, {}).get("model_ids", [])
                by_id = repository.models_by_id(model_ids)
                models = self._filter_models(
                    [by_id[key] for key in model_ids if key in by_id],
                    provider_id=provider_id,
                    feature=feature,
                    status=status,
                    search=search,
                    fallback_candidate=fallback_candidate,
                    deprecated_only=deprecated_only,
                )
                total = len(models)
                models = models[offset : offset + limit]
            else:
                models, total = repository.list_models(
                    provider_id=provider_id,
                    feature=feature,
                    status=status,
                    search=search,
                    fallback_candidate=fallback_candidate,
                    deprecated_only=deprecated_only,
                    limit=limit,
                    offset=offset,
                )

            items = []
            for model in models:
                serialized = self._serialize_model(
                    model,
                    recommended_index,
                    selected_profile_id=recommended_for,
                )
                items.append(
                    {
                        **serialized,
                        "platform_model": {
                            "surface": "platform_models",
                            "provider_id": serialized["provider_id"],
                            "model_id": serialized["model_id"],
                        },
                    }
                )

        return {
            "items": items,
            "total": total,
            "revision": revision.revision if revision is not None else "bootstrap",
            "recommended_sets": recommended_sets,
            "recommended_for": recommended_for,
            "platform_models": {
                "surface": "platform_models",
                "total": total,
                "recommended_for": recommended_for,
            },
        }

    def get_model(self, model_id: str) -> dict[str, Any] | None:
        with get_session(self.database_url) as session:
            repository = CatalogRepository(session)
            model = repository.get_model(model_id)

            if model is None:
                return None

            instances = repository.list_instances_for_model(model_id)
            recommended_sets = self._build_recommended_sets(repository)
            recommended_index = self._build_recommended_index(recommended_sets)

        serialized = self._serialize_model(model, recommended_index)

        return {
            **serialized,
            "instances": [
                {
                    "instance_id": instance.instance_id,
                    "provider_id": instance.provider_id,
                    "endpoint_variant": instance.endpoint_variant,
                    "region": instance.region,
                    "capability_tags": instance.capability_tags,
                    "health_status": instance.health_status,
                    "is_default": instance.is_default,
                    "weight": instance.weight,
                }
                for instance in instances
            ],
            "recommended_sets": recommended_sets,
            "platform_model": {
                "surface": "platform_models",
                "provider_id": serialized["provider_id"],
                "model_id": serialized["model_id"],
            },
        }

    def refresh_catalog(self, provider_ids: list[str] | None = None) -> dict[str, Any]:
        selected_ids = provider_ids or list(self.providers.keys())
        unknown_providers = sorted(set(selected_ids) - self.providers.keys())
        if unknown_providers:
            raise ValueError(f"unknown providers: {', '.join(unknown_providers)}")

        # Fetch before opening the write transaction. A failed fetch publishes nothing.
        snapshots = [(key, self.providers[key].fetch_catalog()) for key in selected_ids]
        return self._store_snapshots(snapshots, source="provider_refresh")

    def store_provider_snapshot(
        self,
        snapshot: ProviderCatalogSnapshot,
        *,
        source: str = "provider_connection_test",
        notes: str | None = None,
        expected_provider_id: str | None = None,
    ) -> dict[str, Any]:
        """Publish a prepared snapshot for its selected provider, without inferring a connection."""
        provider_id = (
            str(snapshot.provider_id or "").strip()
            if expected_provider_id is None else expected_provider_id
        )
        return self._store_snapshots(
            [(provider_id, snapshot)], source=source, notes=notes, single_provider_id=provider_id,
        )

    def write_model_price_cny(
        self,
        *,
        capability: str,
        connection_id: str,
        model_id: str,
        instance_id: str,
        endpoint_variant: str,
        expected_connection_updated_at: str,
        expected_model_revision: str,
        price: dict[str, object],
    ) -> dict[str, Any]:
        """One locked publication path for operator-verified catalog prices."""
        revision = self._build_catalog_revision()
        image = capability == "image_generation"
        if capability not in {"text", "image_generation"}:
            raise ValueError("unsupported pricing capability")
        marker = IMAGE_PRICE_CNY if image else TEXT_PRICE_CNY
        source = IMAGE_PRICE_SOURCE if image else "operator_text_price_cny"
        kind = "image" if image else "text"
        fields = {"price_per_image"} if image else set(TEXT_PRICE_FIELDS)
        if price.keys() - {"unit", *fields}:
            raise ValueError(f"only CNY {kind} rates may be supplied")
        quote = {**price, "source": source, "revision": revision}
        try:
            if image:
                rates: dict[str, float | None] = {"price_per_image": cny_image_rate(quote)}
            else:
                rates = cny_text_rates(quote)
                if rates["price_input"] is None or rates["price_output"] is None:
                    raise ValueError("incomplete text rates")
        except (InvalidOperation, OverflowError, ValueError) as error:
            message = (
                "explicit CNY price per image required"
                if image
                else "explicit CNY input and output rates are required"
            )
            raise ValueError(message) from error

        with get_session(self.database_url) as session:
            repository = CatalogRepository(session)
            repository.begin_publication()
            connection = session.get(ProviderConnection, connection_id, with_for_update=True)
            if (
                connection is None
                or connection.updated_at.isoformat() != expected_connection_updated_at
            ):
                raise CatalogPublishConflict(
                    f"catalog.{kind}_price_stale", "reload the connection and catalog model"
                )
            config = connection.config_json if isinstance(connection.config_json, dict) else {}
            provider_id = connection_runtime_provider_id(connection_id, config)
            repository.lock_provider_model_identity(provider_id)
            sources = execution_connections_by_provider(
                repository.list_enabled_provider_connections()
            )
            model = repository.get_model(model_id, for_update=True)
            if model is not None and model.revision != expected_model_revision:
                raise CatalogPublishConflict(
                    f"catalog.{kind}_price_stale", "reload the connection and catalog model"
                )

            def unverified() -> CatalogPublishConflict:
                return CatalogPublishConflict(
                    f"catalog.{kind}_price_route_unverified",
                    f"quote requires a unique verified {kind} route",
                )

            if (
                sources.get(provider_id) != [connection] or not (connection.base_url or "").strip()
                or not connection_can_supply_credential(connection)
                or model is None or model.provider_id != provider_id
                or not model_supports_execution_kind(model.feature, capability)
                or (model.raw_json is not None and not isinstance(model.raw_json, dict))
            ):
                raise unverified()
            # A catalog model has one tariff. Do not copy it to a second protocol or route.
            endpoints = {"image_generations"} if image else TEXT_ENDPOINTS
            instances = repository.list_instances_for_model(model_id)
            targets = [row for row in instances if row.endpoint_variant in endpoints]
            if len(targets) != 1:
                raise unverified()
            target = targets[0]
            if (target.instance_id, target.provider_id, target.endpoint_variant) != (
                instance_id,
                provider_id,
                endpoint_variant,
            ) or hosted_candidate_catalog_block(
                target, model, provider_model_allowlist_from_connections([connection])
            ):
                raise unverified()
            route = provider_connection_route(connection)
            fingerprint = capability_route_fingerprint(
                capability=capability, instance=target, route_identities={provider_id: route},
            )
            binding = (image_dispatch_fingerprint if image else text_dispatch_fingerprint)(
                target, route
            )
            if fingerprint is None or binding is None:
                raise unverified()
            # Bootstrap one bound tariff for the first fixed text or image probe. A price
            # is not capability evidence; consumers must verify the route separately.
            can_price_before_probe = (
                len(instances) == 1
                and (capability, model.feature, target.endpoint_variant) in {
                    ("text", "text", "responses"),
                    ("image_generation", "image_generation", "image_generations"),
                }
            )
            if not can_price_before_probe and not capability_evidence_is_current(
                repository.get_capability_evidence(
                    instance_id=instance_id, capability=capability, route_fingerprint=fingerprint,
                    for_update=True,
                ), route_fingerprint=fingerprint,
            ):
                raise unverified()

            model.raw_json = {
                **(model.raw_json or {}),
                marker: {
                    "unit": quote["unit"],
                    "source": source,
                    "revision": revision,
                    "route_fingerprint": binding,
                    **{key: rate for key, rate in rates.items() if rate is not None},
                },
            }
            model.revision = revision
            repository.create_revision(
                revision,
                provider_id,
                source=source,
                notes=f"model={model_id};instance={instance_id}",
            )
            result = {
                "connection_id": connection_id,
                "provider_id": provider_id,
                "model_id": model_id,
                "instance_id": instance_id,
                "endpoint_variant": endpoint_variant,
                "revision": revision,
                marker: project_image_price_cny(model) if image else project_text_price_cny(model),
            }
            session.commit()
            return result

    def _store_snapshots(
        self,
        snapshots: list[tuple[str, ProviderCatalogSnapshot]],
        *,
        source: str,
        notes: str | None = None,
        single_provider_id: str | None = None,
    ) -> dict[str, Any]:
        revision = self._build_catalog_revision()
        refreshed = [key for key, _ in snapshots if key]
        with get_session(self.database_url) as session:
            repository = CatalogRepository(session)
            repository.begin_publication()
            # Disabled or diagnostic rows can still hold price evidence, but only
            # enabled rows participated in routing before this publication guard.
            all_connections = repository.list_provider_connections(enabled_only=False)
            connections = [row for row in all_connections if row.enabled]
            by_provider: dict[str, ProviderConnection] = {}
            if single_provider_id is None:
                # Refresh uses the first enabled connection in repository order.
                for row in connections:
                    config = row.config_json if isinstance(row.config_json, dict) else {}
                    key = connection_runtime_provider_id(row.connection_id, config)
                    by_provider.setdefault(key, row)

            prepared = []
            for key, snapshot in snapshots:
                if not key or snapshot.provider_id != key:
                    raise CatalogPublishConflict(
                        "catalog.snapshot_identity_conflict",
                        "catalog snapshot does not match the selected provider",
                    )
                if connection := by_provider.get(key):
                    snapshot = merge_configured_catalog_candidates(
                        connection, snapshot, adapter=self.providers[key],
                    )
                prepared.append(snapshot)

            self._assert_publish_preserves_cost_evidence(repository, prepared, all_connections)
            for snapshot in prepared:
                repository.upsert_provider_snapshot(snapshot, revision)

            repository.create_revision(
                revision, single_provider_id, source=source,
                notes=notes or "providers=" + ",".join(refreshed),
            )
            self._sync_default_routing(repository, revision, connections)
            session.commit()

        return {"revision": revision, "providers": refreshed, "refreshed_count": len(refreshed)}

    @staticmethod
    def _assert_publish_preserves_cost_evidence(
        repository: CatalogRepository,
        snapshots: list[ProviderCatalogSnapshot],
        connections: list[ProviderConnection],
    ) -> None:
        if not snapshots:
            return
        models = [model for snapshot in snapshots for model in snapshot.models]
        if any(has_native_price(model.raw_json) for model in models):
            raise CatalogPublishConflict(
                "catalog.untrusted_text_price",
                "ordinary catalog publication cannot accept native pricing",
            )

        provider_ids, existing_models = repository.lock_publish_footprint(
            {snapshot.provider_id for snapshot in snapshots},
            {model.model_id for model in models},
            {instance.instance_id for model in models for instance in model.instances},
        )
        provider_ids.update(owner for owner, _ in existing_models)
        if any(has_native_price(raw) for _, raw in existing_models) or any(
            (native_quote_overrides(row.config_json) or native_quote_overrides(row.metadata_json))
            and connection_runtime_provider_id(
                row.connection_id, row.config_json if isinstance(row.config_json, dict) else {},
            ) in provider_ids
            for row in connections
        ):
            raise CatalogPublishConflict(
                "catalog.cost_evidence_protected",
                "catalog publication would replace stored provider pricing evidence",
            )

    def _build_catalog_revision(self) -> str:
        timestamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
        return f"catalog-{timestamp}-{uuid4().hex[:8]}"

    def scan_provider_health(self, provider_ids: list[str] | None = None) -> dict[str, Any]:
        requested_ids = set(provider_ids or [])
        unknown_providers = sorted(requested_ids - set(self.providers.keys()))
        if unknown_providers:
            raise ValueError(f"unknown providers: {', '.join(unknown_providers)}")

        with get_session(self.database_url) as session:
            repository = CatalogRepository(session)
            instances = repository.list_instances_for_provider()
            now = datetime.now(UTC)

            selected_ids = requested_ids or {instance.provider_id for instance in instances}
            scanned_count = 0
            status_counts = {
                "healthy": 0,
                "degraded": 0,
                "unhealthy": 0,
            }
            selected_instances = [
                instance for instance in instances if instance.provider_id in selected_ids
            ]
            provider_calls = repository.list_provider_calls_for_instances(
                [instance.instance_id for instance in selected_instances],
                start_at=now - timedelta(hours=24),
                end_at=now,
            )
            provider_calls_by_instance: dict[str, list[ProviderCallRecord]] = {}
            for provider_call in provider_calls:
                provider_calls_by_instance.setdefault(provider_call.instance_id, []).append(
                    provider_call
                )

            for instance in selected_instances:
                assessment = assess_instance_health(
                    provider_calls_by_instance.get(instance.instance_id, []),
                    now=now,
                )
                repository.update_instance_health_status(
                    instance.instance_id,
                    assessment.status,
                )

                repository.record_health_snapshot(
                    provider_id=instance.provider_id,
                    instance_id=instance.instance_id,
                    status=assessment.status,
                    reason=assessment.reason,
                )
                scanned_count += 1
                status_counts[assessment.status] += 1

            session.commit()

        return {
            "providers": sorted(selected_ids),
            "scanned_count": scanned_count,
            "status_counts": status_counts,
        }

    def _serialize_model(
        self,
        model: Any,
        recommended_index: dict[str, dict[str, Any]],
        *,
        selected_profile_id: str | None = None,
    ) -> dict[str, Any]:
        recommended_data = recommended_index.get(
            model.model_id,
            {"profiles": [], "ranks": {}},
        )
        item = {
            "model_id": model.model_id,
            "provider_id": model.provider_id,
            "family": model.family,
            "feature": model.feature,
            "status": model.status,
            "context_window": model.context_window,
            TEXT_PRICE_CNY: project_text_price_cny(model),
            IMAGE_PRICE_CNY: project_image_price_cny(model),
            "is_deprecated": model.is_deprecated,
            "fallback_candidate": model.fallback_candidate,
            "revision": model.revision,
            "recommended_profiles": recommended_data["profiles"],
        }
        if selected_profile_id is not None:
            item["recommended_rank"] = recommended_data["ranks"].get(selected_profile_id)
        return item

    def _serialize_timestamp(self, value: Any) -> str:
        if isinstance(value, datetime):
            return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
        return datetime.now(UTC).isoformat().replace("+00:00", "Z")

    def _build_recommended_sets(
        self,
        repository: CatalogRepository,
    ) -> dict[str, dict[str, Any]]:
        sources = {
            profile_id: runtime_candidate_source_profile_id(profile_id)
            for profile_id in DEFAULT_RECOMMENDED_PROFILE_IDS
        }
        bindings = repository.bindings_by_id(set(sources.values()))
        model_by_instance = repository.model_ids_by_instance({
            key for binding in bindings.values() for key in binding.candidate_instance_ids
        })
        recommended_sets: dict[str, dict[str, Any]] = {}
        for profile_id, source in sources.items():
            binding = bindings.get(source)
            instance_ids = list(binding.candidate_instance_ids) if binding else []
            # Preserve saved slots, including missing instances, but rank each known model once.
            model_ids = dict.fromkeys(
                model_by_instance[key] for key in instance_ids if key in model_by_instance
            )
            recommended_sets[profile_id] = {
                "profile_id": profile_id,
                "model_ids": list(model_ids),
                "instance_ids": instance_ids,
            }
        return recommended_sets

    def _build_recommended_index(
        self,
        recommended_sets: dict[str, dict[str, Any]],
    ) -> dict[str, dict[str, Any]]:
        index: dict[str, dict[str, Any]] = {}
        for profile_id, recommended_set in recommended_sets.items():
            for rank, model_id in enumerate(recommended_set["model_ids"], start=1):
                entry = index.setdefault(model_id, {"profiles": [], "ranks": {}})
                if profile_id not in entry["profiles"]:
                    entry["profiles"].append(profile_id)
                entry["ranks"][profile_id] = rank
        return index

    def _filter_models(
        self,
        models: list[Any],
        *,
        provider_id: str | None,
        feature: str | None,
        status: str | None,
        search: str | None,
        fallback_candidate: bool | None,
        deprecated_only: bool,
    ) -> list[Any]:
        filtered = models
        if provider_id:
            filtered = [model for model in filtered if model.provider_id == provider_id]
        if feature:
            filtered = [model for model in filtered if model.feature == feature]
        if status:
            filtered = [model for model in filtered if model.status == status]
        if search:
            search_term = search.lower()
            filtered = [model for model in filtered if search_term in model.model_id.lower()]
        if fallback_candidate is not None:
            filtered = [
                model for model in filtered if model.fallback_candidate == fallback_candidate
            ]
        if deprecated_only:
            filtered = [model for model in filtered if model.is_deprecated]
        return filtered

    def _sync_default_routing(
        self,
        repository: CatalogRepository,
        revision: str,
        connections: list[ProviderConnection],
    ) -> None:
        repository.session.flush()
        instances = repository.list_instances_for_provider()
        model_allowlist = provider_model_allowlist_from_connections(connections)
        available_model_ids = {
            model.model_id
            for model in repository.models_by_id({row.model_id for row in instances}).values()
            if model.status == "available" and not model.is_deprecated
        }
        # Respect declared visibility before ranking and truncation. Undeclared
        # legacy/sample catalogs retain their existing fallback behavior.
        hosted_instance_ids = {
            instance.instance_id for instance in instances
            if instance.model_id in available_model_ids and instance.health_status != "unhealthy"
            and (
                instance.provider_id not in model_allowlist.allowed_model_ids_by_provider
                or model_allowlist.allows(
                    provider_id=instance.provider_id, model_id=instance.model_id,
                )
            )
        }
        provider_capabilities: dict[str, set[str]] = {}
        for connection in connections:
            if str(connection.source_role or "").strip() not in EXECUTION_PROVIDER_SOURCE_ROLES:
                continue
            config = connection.config_json if isinstance(connection.config_json, dict) else {}
            provider_id = str(config.get("provider_id") or connection.connection_id or "").strip()
            configured = bool(str(connection.secret_ciphertext or "").strip()) or bool(
                config.get("secretless")
            )
            if not provider_id or not configured:
                continue
            capability_ids = config.get("capability_ids")
            if not isinstance(capability_ids, list):
                capability_ids = []
            if (
                str(config.get("kind") or connection.provider_type or "").strip().lower()
                == "siliconflow"
                and "image_generation" not in capability_ids
            ):
                capability_ids = [*capability_ids, "image_generation"]
            provider_capabilities.setdefault(provider_id, set()).update(
                str(capability_id or "").strip()
                for capability_id in capability_ids
                if str(capability_id or "").strip()
            )

        instances_by_id = {instance.instance_id: instance for instance in instances}
        profile_specs: dict[str, tuple[str, list[str]]] = {
            TEXT_AI_PROFILE_ID: ("text", []),
            FREE_GPT55_TEXT_PROFILE_ID: ("text", ["free-gpt55"]),
            **{key: ("text", list(tiers)) for key, tiers in _LEGACY_TEXT_TIERS.items()},
            "vision.default": ("vision", ["default", "quality"]),
            AUDIO_NARRATION_PROFILE_ID: (
                "audio_generation",
                ["default", "balanced", "narration"],
            ),
            AUDIO_NARRATION_QUALITY_PROFILE_ID: (
                "audio_generation",
                ["quality", "narration"],
            ),
            LEGACY_IMAGE_GENERATION_PROFILE_ID: (
                "image_generation",
                ["z-image", "quality", "default"],
            ),
            "embed.default": ("embedding", ["default", "embedding"]),
        }
        profile_specs.update(
            {
                spec.profile_id: (spec.execution_kind, list(spec.ordered_tiers))
                for spec in WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID.values()
            }
        )

        for profile_id, (execution_kind, ordered_tiers) in profile_specs.items():
            binding = repository.get_routing_binding(profile_id)
            if binding and str(binding.revision or "").startswith(
                ADMIN_PROFILE_REVISION_PREFIX
            ):
                # An explicitly empty or development-pinned Admin chain is also a decision.
                # This applies to non-WordPress profiles such as embed.default too.
                continue
            spec = WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID.get(profile_id)

            managed = spec.managed_policy_fields() if spec else {}
            repository.upsert_routing_profile(
                profile_id=profile_id,
                execution_kind=execution_kind,
                default_policy_json={
                    "allow_fallback": spec.allow_fallback if spec else True,
                    "max_retries": spec.max_retries if spec else 0,
                    "timeout_ms": spec.timeout_ms if spec else DEFAULT_MODEL_TIMEOUT_MS,
                    **managed,
                    **({"tasks": list(spec.tasks)} if spec else {}),
                },
            )
            # Consumers own technical policies only, never an independent candidate list.
            if profile_id in TEXT_MODEL_CONSUMER_PROFILE_IDS:
                continue

            required_capability = (
                WP_AI_EXECUTION_CAPABILITY_BY_KIND.get(execution_kind)
                if spec and provider_capabilities else None
            )
            include_vision = profile_id == WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID
            scored: list[tuple[int, int, str]] = []
            for instance in instances:
                if spec and instance.instance_id not in hosted_instance_ids:
                    continue
                tags = set(instance.capability_tags)
                # Unlike text, embed.default also ranks the bare feature tag.
                if execution_kind == "embedding" and "upstream_missing" in tags:
                    continue
                if execution_kind not in tags and not (include_vision and "vision" in tags):
                    continue
                if required_capability and required_capability not in provider_capabilities.get(
                    instance.provider_id, set(),
                ):
                    continue
                tier_rank = next(
                    (rank for rank, tier in enumerate(ordered_tiers) if tier in tags), None,
                )
                if tier_rank is not None:
                    scored.append((tier_rank, -instance.weight, instance.instance_id))

            candidates = [instance_id for _, _, instance_id in sorted(scored)]
            preferred_model = _PREFERRED_MODEL_BY_PROFILE.get(profile_id)
            if preferred_model:
                exact = [
                    key for key in candidates if instances_by_id[key].model_id == preferred_model
                ]
                candidates = exact or candidates
            if spec:
                # Keep exact-model preference before endpoint filtering, and cap only
                # afterwards. An edit-only match must not promote another generator.
                candidates = [
                    key for key in candidates
                    if wordpress_ai_profile_supports_endpoint(
                        profile_id, instances_by_id[key].endpoint_variant,
                    )
                ][:2]
            repository.upsert_routing_binding(
                profile_id=profile_id,
                candidate_instance_ids=candidates,
                selection_policy_json={
                    "strategy": "ordered", "ordered_tiers": ordered_tiers, **managed,
                },
                revision=revision,
            )
