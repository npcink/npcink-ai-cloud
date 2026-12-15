from __future__ import annotations

from datetime import UTC, datetime

from app.adapters.repositories.catalog_repository import (
    CatalogRepository,
    provider_route_identities,
)
from app.core.db import get_session
from app.domain.catalog.pricing import catalog_cache_price, read_text_price_cny
from app.domain.model_capabilities.contracts import model_supports_execution_kind
from app.domain.model_capabilities.evidence import verified_route_instance_ids
from app.domain.provider_connections.model_allowlist import (
    ProviderModelAllowlist,
    hosted_candidate_catalog_block,
    provider_model_allowlist_from_connections,
)
from app.domain.routing.errors import (
    RoutingExecutionKindMismatchError,
    RoutingNoCandidatesError,
    RoutingProfileNotFoundError,
)
from app.domain.routing.models import RoutingCandidate, RoutingResolution
from app.domain.wordpress_ai_connector.routing_profiles import TEXT_MODEL_PROFILE_IDS


class RoutingService:
    def __init__(
        self,
        database_url: str,
        *,
        execution_provider_ids: set[str] | None = None,
    ) -> None:
        self.database_url = database_url
        self.execution_provider_ids = execution_provider_ids or set()

    def resolve(
        self,
        *,
        profile_id: str,
        execution_kind: str,
        proposed_allowlist: ProviderModelAllowlist | None = None,
    ) -> RoutingResolution:
        with get_session(self.database_url) as session:
            repository = CatalogRepository(session)
            profile = repository.get_routing_profile(profile_id)
            if profile is None:
                raise RoutingProfileNotFoundError(profile_id)

            if profile.execution_kind != execution_kind:
                raise RoutingExecutionKindMismatchError(
                    profile_id,
                    profile.execution_kind,
                    execution_kind,
                )

            binding = repository.get_runtime_routing_binding(profile_id)
            if binding is None:
                raise RoutingNoCandidatesError(profile_id)

            instances = repository.list_instances_by_ids(binding.candidate_instance_ids)
            models_by_id = repository.models_by_id({row.model_id for row in instances})
            # The full text qualification includes the same vision request path.
            uses_text_model = profile_id in TEXT_MODEL_PROFILE_IDS
            # The shared chain includes vision.ai, not independent vision routes.
            uses_text_pricing = uses_text_model or execution_kind == "text"
            needs_evidence = uses_text_model or execution_kind in {
                "vision", "image_generation", "audio_generation",
            }
            connections = repository.list_enabled_provider_connections()
            allowlist = proposed_allowlist or provider_model_allowlist_from_connections(
                connections, execution_provider_ids=self.execution_provider_ids,
            )
            verified = verified_route_instance_ids(
                repository, instances=instances,
                capability="text" if uses_text_model else execution_kind,
                route_identities=provider_route_identities(connections), now=datetime.now(UTC),
            ) if needs_evidence else set()

        candidates = []
        for instance in instances:
            model = models_by_id.get(instance.model_id)
            if model is None or hosted_candidate_catalog_block(instance, model, allowlist):
                continue
            if (
                self.execution_provider_ids
                and instance.provider_id not in self.execution_provider_ids
            ):
                continue
            if needs_evidence and instance.instance_id not in verified:
                continue
            supports_text = model_supports_execution_kind(model.feature, "text")
            if uses_text_model and not supports_text:
                continue
            candidates.append(RoutingCandidate(
                provider_id=instance.provider_id,
                model_id=instance.model_id,
                instance_id=instance.instance_id,
                endpoint_variant=instance.endpoint_variant,
                region=instance.region,
                weight=instance.weight,
                health_status=instance.health_status,
                context_window=model.context_window,
                price_input=model.price_input,
                price_output=model.price_output,
                price_cache_read=catalog_cache_price(model, "cache_read"),
                price_cache_write=catalog_cache_price(model, "cache_write"),
                capability_tags=instance.capability_tags,
                text_price_cny=(
                    read_text_price_cny(model.raw_json)
                    if uses_text_pricing and supports_text else None
                ),
            ))

        if not candidates:
            raise RoutingNoCandidatesError(profile_id)

        return RoutingResolution(
            profile_id=profile.profile_id,
            execution_kind=profile.execution_kind,
            revision=binding.revision,
            default_policy=profile.default_policy_json or {},
            selection_policy=binding.selection_policy_json or {},
            candidates=candidates,
            configured_candidate_ids=tuple(binding.candidate_instance_ids),
        )
