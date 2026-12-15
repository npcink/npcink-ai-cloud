from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.orm import Session

from app.adapters.providers.base import ProviderCatalogSnapshot
from app.adapters.providers.openai import (
    model_metadata_override,
    normalize_model_metadata_overrides,
    responses_nonthinking_model,
    text_endpoint_matches,
)
from app.core.models import (
    CatalogCapabilityEvidence,
    CatalogInstance,
    CatalogModel,
    CatalogProvider,
    CatalogRevision,
    HealthSnapshot,
    ProviderCallRecord,
    ProviderConnection,
    RoutingBinding,
    RoutingProfile,
    RunRecord,
)
from app.domain.model_capabilities.contracts import build_provider_connection_route_identity
from app.domain.provider_connections.model_identity import (
    OPENAI_COMPATIBLE_CONNECTION_KINDS,
    connection_model_namespace,
    resolve_runtime_model_id,
)
from app.domain.wordpress_ai_connector.routing_profiles import (
    runtime_candidate_source_profile_id,
)

# Only connection settings that can change the text request itself. Model lists,
# capability labels and image-delivery settings must not expire text evidence.
_TEXT_ROUTE_CONFIG_KEYS = frozenset({
    "kind", "organization", "group_id", "api_version", "model_namespace_prefix",
    "default_reasoning_effort", "supports_prompt_cache_key",
})


@dataclass(frozen=True)
class ProviderRoute:
    identity: str
    text_identity: str
    namespace: str
    overrides: dict[str, dict[str, object]]
    responses_nonthinking_model: str | None

    def identity_for(self, instance: CatalogInstance, capability: str) -> str | None:
        if capability not in {"text", "vision"}:
            return self.identity
        upstream_id = resolve_runtime_model_id(instance.model_id, self.namespace)
        identity = self.identity
        if capability == "text":
            # Block a pending protocol change even before catalog refresh.
            override = model_metadata_override(self.overrides, upstream_id, instance.model_id)
            if not text_endpoint_matches(instance.endpoint_variant, override):
                return None
            identity = self.text_identity
        # Older probes did not send the opt-out even with identical saved config.
        if (
            instance.endpoint_variant == "responses"
            and upstream_id == self.responses_nonthinking_model
        ):
            return f"{identity}:responses-effort-none:v1"
        return identity


def provider_route_identities(connections: list[ProviderConnection]) -> dict[str, ProviderRoute]:
    """Use the same ordered connection rows as the model allowlist."""
    routes: dict[str, ProviderRoute] = {}
    for connection in connections:
        config = connection.config_json if isinstance(connection.config_json, dict) else {}
        provider_id = str(config.get("provider_id") or connection.connection_id or "").strip()
        if not provider_id or provider_id in routes:
            continue
        base_url = str(connection.base_url or "").strip()
        kind = str(config.get("kind") or connection.provider_type).strip().lower()
        compatible = kind in OPENAI_COMPATIBLE_CONNECTION_KINDS
        routes[provider_id] = ProviderRoute(
            identity=(
                provider_id if connection.connection_id == provider_id else
                build_provider_connection_route_identity(
                    connection_id=connection.connection_id, base_url=base_url, config=config,
                )
            ),
            text_identity=build_provider_connection_route_identity(
                connection_id=connection.connection_id, base_url=base_url,
                config={"kind": connection.provider_type, **{
                    key: value for key, value in config.items()
                    if key in _TEXT_ROUTE_CONFIG_KEYS
                }},
            ),
            namespace=connection_model_namespace(provider_id, config, kind),
            overrides=(
                normalize_model_metadata_overrides(config.get("model_metadata_overrides"))
                if compatible else {}
            ),
            responses_nonthinking_model=(
                responses_nonthinking_model(base_url, config.get("default_reasoning_effort"))
                if compatible else None
            ),
        )
    return routes

class CatalogRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_latest_revision(self) -> CatalogRevision | None:
        statement = select(CatalogRevision).order_by(
            CatalogRevision.created_at.desc(),
            CatalogRevision.id.desc(),
        )
        return self.session.scalar(statement)

    def get_capability_evidence(
        self,
        *,
        instance_id: str,
        capability: str,
        route_fingerprint: str,
    ) -> CatalogCapabilityEvidence | None:
        statement = select(CatalogCapabilityEvidence).where(
            CatalogCapabilityEvidence.instance_id == instance_id,
            CatalogCapabilityEvidence.capability == capability,
            CatalogCapabilityEvidence.route_fingerprint == route_fingerprint,
        )
        return self.session.scalar(statement)

    def latest_capability_evidence(
        self, instance_ids: Collection[str], capabilities: Collection[str],
    ) -> dict[str, dict[str, CatalogCapabilityEvidence]]:
        """Diagnostics use the latest attempt per capability, even when it failed."""
        if not instance_ids:
            return {}
        statement = select(CatalogCapabilityEvidence).where(
            CatalogCapabilityEvidence.instance_id.in_(instance_ids),
            CatalogCapabilityEvidence.capability.in_(capabilities),
        ).order_by(
            CatalogCapabilityEvidence.checked_at.desc().nullslast(),
            CatalogCapabilityEvidence.id.desc(),
        )
        result: dict[str, dict[str, CatalogCapabilityEvidence]] = {}
        for row in self.session.scalars(statement):
            result.setdefault(row.instance_id, {}).setdefault(row.capability, row)
        return result

    def route_evidence(
        self, capability: str, fingerprints: dict[str, str],
    ) -> list[CatalogCapabilityEvidence]:
        if not fingerprints:
            return []
        statement = select(CatalogCapabilityEvidence).where(
            CatalogCapabilityEvidence.capability == capability,
            tuple_(
                CatalogCapabilityEvidence.instance_id, CatalogCapabilityEvidence.route_fingerprint,
            ).in_(list(fingerprints.items())),
        )
        return list(self.session.scalars(statement))

    def upsert_capability_evidence(
        self,
        *,
        instance_id: str,
        capability: str,
        state: str,
        route_fingerprint: str,
        source: str,
        revision: str,
        checked_at: datetime | None,
        error_code: str | None = None,
        error_detail: str | None = None,
    ) -> CatalogCapabilityEvidence:
        evidence = self.get_capability_evidence(
            instance_id=instance_id,
            capability=capability,
            route_fingerprint=route_fingerprint,
        )
        if evidence is None:
            evidence = CatalogCapabilityEvidence(
                instance_id=instance_id,
                capability=capability,
                state=state,
                route_fingerprint=route_fingerprint,
                source=source,
                revision=revision,
                checked_at=checked_at,
                error_code=error_code,
                error_detail=error_detail,
            )
            self.session.add(evidence)
        else:
            evidence.state = state
            evidence.source = source
            evidence.revision = revision
            evidence.checked_at = checked_at
            evidence.error_code = error_code
            evidence.error_detail = error_detail
        return evidence

    def list_provider_connections(self, *, enabled_only: bool) -> list[ProviderConnection]:
        statement = select(ProviderConnection).order_by(ProviderConnection.connection_id.asc())
        if enabled_only:
            statement = statement.where(ProviderConnection.enabled.is_(True))
        return list(self.session.scalars(statement))

    def list_enabled_provider_connections(self) -> list[ProviderConnection]:
        return self.list_provider_connections(enabled_only=True)

    def list_models(
        self,
        *,
        provider_id: str | None = None,
        feature: str | None = None,
        status: str | None = None,
        search: str | None = None,
        fallback_candidate: bool | None = None,
        deprecated_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[CatalogModel], int]:
        statement = select(CatalogModel).order_by(
            CatalogModel.provider_id.asc(),
            CatalogModel.model_id.asc(),
        )

        if provider_id:
            statement = statement.where(CatalogModel.provider_id == provider_id)
        if feature:
            statement = statement.where(CatalogModel.feature == feature)
        if status:
            statement = statement.where(CatalogModel.status == status)
        if search:
            search_term = f"%{search.lower()}%"
            statement = statement.where(func.lower(CatalogModel.model_id).like(search_term))
        if fallback_candidate is not None:
            statement = statement.where(CatalogModel.fallback_candidate == fallback_candidate)
        if deprecated_only:
            statement = statement.where(CatalogModel.is_deprecated.is_(True))

        count_statement = select(func.count()).select_from(statement.subquery())
        total = int(self.session.scalar(count_statement) or 0)

        paged_statement = statement.limit(limit).offset(offset)
        items = list(self.session.scalars(paged_statement))
        return items, total

    def list_all_models(self) -> list[CatalogModel]:
        statement = select(CatalogModel).order_by(
            CatalogModel.provider_id.asc(),
            CatalogModel.model_id.asc(),
        )
        return list(self.session.scalars(statement))

    def providers_by_id(self, provider_ids: set[str]) -> dict[str, CatalogProvider]:
        if not provider_ids:
            return {}
        statement = select(CatalogProvider).where(CatalogProvider.provider_id.in_(provider_ids))
        return {row.provider_id: row for row in self.session.scalars(statement)}

    def get_model(self, model_id: str) -> CatalogModel | None:
        return self.session.get(CatalogModel, model_id)

    def list_instances_for_model(self, model_id: str) -> list[CatalogInstance]:
        statement = (
            select(CatalogInstance)
            .where(CatalogInstance.model_id == model_id)
            .order_by(CatalogInstance.instance_id.asc())
        )
        return list(self.session.scalars(statement))

    def list_instances_for_provider(
        self,
        provider_id: str | None = None,
    ) -> list[CatalogInstance]:
        statement = select(CatalogInstance).order_by(
            CatalogInstance.provider_id.asc(),
            CatalogInstance.instance_id.asc(),
        )
        if provider_id:
            statement = statement.where(CatalogInstance.provider_id == provider_id)
        return list(self.session.scalars(statement))

    def list_instances_by_ids(self, instance_ids: list[str]) -> list[CatalogInstance]:
        if not instance_ids:
            return []

        statement = select(CatalogInstance).where(CatalogInstance.instance_id.in_(instance_ids))
        instances_by_id = {
            instance.instance_id: instance for instance in self.session.scalars(statement)
        }
        return [
            instances_by_id[instance_id]
            for instance_id in instance_ids
            if instance_id in instances_by_id
        ]

    def models_by_id(self, model_ids: Collection[str]) -> dict[str, CatalogModel]:
        if not model_ids:
            return {}
        statement = select(CatalogModel).where(CatalogModel.model_id.in_(model_ids))
        return {row.model_id: row for row in self.session.scalars(statement)}

    def model_ids_by_instance(self, instance_ids: set[str]) -> dict[str, str]:
        if not instance_ids:
            return {}
        statement = select(CatalogInstance.instance_id, CatalogInstance.model_id).where(
            CatalogInstance.instance_id.in_(instance_ids)
        )
        return {key: value for key, value in self.session.execute(statement)}

    def list_provider_calls_for_instances(
        self,
        instance_ids: list[str],
        site_id: str | None = None,
        *,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
    ) -> list[ProviderCallRecord]:
        if not instance_ids:
            return []

        statement = select(ProviderCallRecord).where(
            ProviderCallRecord.instance_id.in_(instance_ids)
        )
        if site_id:
            statement = statement.join(RunRecord, RunRecord.run_id == ProviderCallRecord.run_id)
            statement = statement.where(RunRecord.site_id == site_id)
        if start_at is not None:
            statement = statement.where(ProviderCallRecord.created_at >= start_at)
        if end_at is not None:
            statement = statement.where(ProviderCallRecord.created_at <= end_at)
        statement = statement.order_by(
            ProviderCallRecord.created_at.asc(),
            ProviderCallRecord.id.asc(),
        )
        return list(self.session.scalars(statement))

    def profiles_by_id(self, profile_ids: set[str]) -> dict[str, RoutingProfile]:
        statement = select(RoutingProfile).where(RoutingProfile.profile_id.in_(profile_ids))
        return {row.profile_id: row for row in self.session.scalars(statement)}

    def bindings_by_id(self, profile_ids: set[str]) -> dict[str, RoutingBinding]:
        statement = select(RoutingBinding).where(RoutingBinding.profile_id.in_(profile_ids))
        return {row.profile_id: row for row in self.session.scalars(statement)}

    def get_routing_profile(self, profile_id: str) -> RoutingProfile | None:
        return self.session.get(RoutingProfile, profile_id)

    def get_routing_binding(self, profile_id: str) -> RoutingBinding | None:
        return self.session.get(RoutingBinding, profile_id)

    def get_runtime_routing_binding(self, profile_id: str) -> RoutingBinding | None:
        return self.get_routing_binding(runtime_candidate_source_profile_id(profile_id))

    def _resolve_text_endpoints(
        self, snapshot: ProviderCatalogSnapshot, existing: dict[str, CatalogInstance],
        prior_models: dict[str, CatalogModel],
    ) -> None:
        """Apply operator > saved route > new default, never guess for a missing model."""
        routes: dict[str, list[CatalogInstance]] = {}
        for instance in existing.values():
            routes.setdefault(instance.model_id, []).append(instance)
        for model in snapshot.models:
            metadata = model.raw_json or {}
            source = metadata.get("text_endpoint_source")
            if not source or len(model.instances) != 1:
                continue
            candidate = model.instances[0]
            previous = None
            missing = metadata.get("upstream_status") == "missing_from_latest_catalog"
            prior = prior_models.get(model.model_id)
            if prior is not None:
                previous = existing.get(candidate.instance_id)
                old = prior.raw_json or {}
                if missing:
                    model.is_deprecated |= prior.is_deprecated
                    model.status = prior.status
                    if len(routes[model.model_id]) == 1:
                        previous = routes[model.model_id][0]
                        candidate.instance_id = previous.instance_id
                        candidate.region = previous.region
                # Legacy partial entries hardcoded Responses, not an observed protocol.
                if old.get("catalog_source") == "configured_selection" and not old.get(
                    "text_endpoint_source"
                ):
                    previous = None
            if source == "operator":
                continue
            if (
                previous is not None and previous.model_id == model.model_id
                and previous.endpoint_variant in {"chat_completions", "responses"}
            ):
                candidate.endpoint_variant = previous.endpoint_variant
                metadata["text_endpoint_source"] = "stored"
            elif missing:
                # Keep the saved choice visible, without inventing a callable endpoint.
                metadata["text_endpoint_source"] = "unconfirmed"
                model.status = "unavailable"
                model.instances = []

    def lock_publish_footprint(
        self, provider_ids: set[str], model_ids: set[str], instance_ids: set[str],
    ) -> tuple[set[str], list[tuple[str, dict[str, Any] | None]]]:
        # A publish can delete omitted IDs under its provider or merge a global ID
        # already owned by someone else. Inspect both, including models with no instances.
        targets = self.session.execute(select(
            CatalogInstance.provider_id, CatalogInstance.model_id,
        ).where(or_(
            CatalogInstance.provider_id.in_(provider_ids),
            CatalogInstance.instance_id.in_(instance_ids),
        )))
        owners = set(provider_ids)
        touched_models = set(model_ids)
        for owner, model_id in targets:
            owners.add(owner)
            touched_models.add(model_id)
        statement = select(CatalogModel.provider_id, CatalogModel.raw_json).where(or_(
            CatalogModel.provider_id.in_(provider_ids),
            CatalogModel.model_id.in_(touched_models),
        )).order_by(CatalogModel.model_id).with_for_update(of=CatalogModel)
        return owners, list(self.session.execute(statement).tuples())

    def upsert_provider_snapshot(self, snapshot: ProviderCatalogSnapshot, revision: str) -> None:
        incoming_model_ids = [model_seed.model_id for model_seed in snapshot.models]
        self.session.merge(
            CatalogProvider(
                provider_id=snapshot.provider_id,
                display_name=snapshot.display_name,
                adapter_type=snapshot.adapter_type,
                status="active",
                last_refreshed_at=datetime.now(UTC),
                metadata_json={"revision": revision},
            )
        )
        self.session.flush()

        saved = select(CatalogInstance, CatalogModel).join(CatalogModel).where(
            CatalogInstance.provider_id == snapshot.provider_id,
        )
        existing: dict[str, CatalogInstance] = {}
        prior_models: dict[str, CatalogModel] = {}
        for instance, prior in self.session.execute(saved):
            existing[instance.instance_id] = instance
            if prior.provider_id == snapshot.provider_id:
                prior_models[prior.model_id] = prior
        self._resolve_text_endpoints(snapshot, existing, prior_models)
        incoming_instance_ids = {
            item.instance_id for model in snapshot.models for item in model.instances
        }
        for stale_id in existing.keys() - incoming_instance_ids:
            self.session.delete(existing[stale_id])

        stale_models_statement = select(CatalogModel).where(
            CatalogModel.provider_id == snapshot.provider_id
        )
        if incoming_model_ids:
            stale_models_statement = stale_models_statement.where(
                CatalogModel.model_id.not_in(incoming_model_ids)
            )
        stale_models = list(self.session.scalars(stale_models_statement))
        for model in stale_models:
            self.session.delete(model)

        for model_seed in snapshot.models:
            self.session.merge(
                CatalogModel(
                    model_id=model_seed.model_id,
                    provider_id=snapshot.provider_id,
                    family=model_seed.family,
                    feature=model_seed.feature,
                    status=model_seed.status,
                    context_window=model_seed.context_window,
                    price_input=model_seed.price_input,
                    price_output=model_seed.price_output,
                    is_deprecated=model_seed.is_deprecated,
                    fallback_candidate=model_seed.fallback_candidate,
                    revision=revision,
                    raw_json=model_seed.raw_json,
                )
            )
        self.session.flush()

        for model_seed in snapshot.models:
            for instance_seed in model_seed.instances:
                self.session.merge(
                    CatalogInstance(
                        instance_id=instance_seed.instance_id,
                        model_id=model_seed.model_id,
                        provider_id=snapshot.provider_id,
                        endpoint_variant=instance_seed.endpoint_variant,
                        region=instance_seed.region,
                        capability_tags=instance_seed.capability_tags,
                        health_status=instance_seed.health_status,
                        is_default=instance_seed.is_default,
                        weight=instance_seed.weight,
                    )
                )

    def create_revision(
        self,
        revision: str,
        provider_id: str | None,
        source: str,
        notes: str | None = None,
    ) -> None:
        self.session.add(
            CatalogRevision(
                revision=revision,
                provider_id=provider_id,
                source=source,
                notes=notes,
            )
        )

    def upsert_routing_profile(
        self,
        *,
        profile_id: str,
        execution_kind: str,
        default_policy_json: dict[str, object] | None = None,
    ) -> None:
        self.session.merge(
            RoutingProfile(
                profile_id=profile_id,
                execution_kind=execution_kind,
                default_policy_json=default_policy_json,
            )
        )

    def upsert_routing_binding(
        self,
        *,
        profile_id: str,
        candidate_instance_ids: list[str],
        selection_policy_json: dict[str, object] | None,
        revision: str,
    ) -> None:
        self.session.merge(
            RoutingBinding(
                profile_id=profile_id,
                candidate_instance_ids=candidate_instance_ids,
                selection_policy_json=selection_policy_json,
                revision=revision,
            )
        )

    def record_health_snapshot(
        self,
        provider_id: str,
        instance_id: str | None,
        status: str,
        reason: str,
    ) -> None:
        self.session.add(
            HealthSnapshot(
                provider_id=provider_id,
                instance_id=instance_id,
                status=status,
                reason=reason,
            )
        )

    def update_instance_health_status(
        self,
        instance_id: str,
        health_status: str,
    ) -> None:
        instance = self.session.get(CatalogInstance, instance_id)
        if instance is None:
            return
        instance.health_status = health_status
        self.session.flush()
