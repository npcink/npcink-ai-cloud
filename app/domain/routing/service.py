from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

from app.adapters.providers.base import ProviderAdapter
from app.adapters.providers.registry import (
    connection_can_supply_credential,
    execution_connections_by_provider,
)
from app.adapters.providers.route_identity import ProviderRoute
from app.adapters.repositories.catalog_repository import (
    CatalogRepository,
    provider_route_identities,
)
from app.core.db import get_session
from app.domain.catalog.pricing import (
    catalog_cache_price,
    current_text_quote,
    read_image_price_cny,
    read_text_price_cny,
)
from app.domain.hosted_model_defaults import (
    LEGACY_IMAGE_GENERATION_PROFILE_ID,
    TEXT_MODEL_SOURCE_PROFILE_ID,
    TEXT_RUNTIME_PROFILE_ID,
    VISION_RUNTIME_PROFILE_ID,
    WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID,
)
from app.domain.model_capabilities.contracts import model_supports_execution_kind
from app.domain.model_capabilities.evidence import (
    text_dispatch_fingerprint,
    verified_route_instance_ids,
    verified_routes_by_capability,
)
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
from app.domain.routing.models import FROZEN_TEXT_ROUTES, RoutingCandidate, RoutingResolution
from app.domain.wordpress_ai_connector.routing_profiles import (
    TEXT_MODEL_PROFILE_IDS,
    WP_AI_CONNECTOR_IMAGE_EDITING_PROFILE_ID,
    profile_uses_text_pricing,
)


def frozen_text_routes_match(
    repository: CatalogRepository,
    *,
    policy: dict[str, object],
    candidates: Sequence[RoutingCandidate],
    adapters: Mapping[str, ProviderAdapter],
) -> bool:
    if FROZEN_TEXT_ROUTES not in policy:
        return True  # legacy queue snapshot
    frozen = policy[FROZEN_TEXT_ROUTES]
    serialized = policy.get("routing_candidates")
    candidate_order = [candidate.instance_id for candidate in candidates]
    evidence = policy.get("routing_explainability")
    if (
        not isinstance(frozen, dict)
        or not isinstance(serialized, list)
        or not candidates
        or len(serialized) != len(candidates)
        or len(frozen) != len(candidates)
        or frozen.keys() != set(candidate_order)
        or not isinstance(evidence, dict)
        or evidence.get("candidate_order") != candidate_order
    ):
        return False

    rows = repository.list_enabled_provider_connections()
    by_provider = execution_connections_by_provider(rows)
    unique = [sources[0] for sources in by_provider.values() if len(sources) == 1]
    routes = provider_route_identities(unique)
    allowlist = provider_model_allowlist_from_connections(unique)
    # Freeze the quote, not the right to dispatch after evidence expires or is revoked.
    instances, models = repository.routing_catalog(candidate_order)
    verified = verified_route_instance_ids(
        repository,
        instances=instances,
        capability="text",
        route_identities=routes,
    )
    if verified != set(candidate_order):
        return False
    for instance in instances:
        model = models.get(instance.model_id)
        if model is None or hosted_candidate_catalog_block(instance, model, allowlist):
            return False
        if not model_supports_execution_kind(model.feature, "text"):
            return False
        route = routes.get(instance.provider_id)
        if route is None or frozen[instance.instance_id] != text_dispatch_fingerprint(
            instance,
            route,
        ):
            return False
    for candidate in candidates:
        provider_id = candidate.provider_id
        expected = frozen[candidate.instance_id]
        adapter = adapters.get(provider_id)
        adapter_route = getattr(adapter, "connection_route", None)
        sources = by_provider.get(provider_id, [])
        route = routes.get(provider_id)
        base_url = sources[0].base_url.strip().rstrip("/") if route is not None else ""
        if (
            not isinstance(expected, str)
            or not expected
            or route is None
            or not isinstance(adapter_route, ProviderRoute)
            or text_dispatch_fingerprint(candidate, adapter_route) != expected
            or not connection_can_supply_credential(sources[0])
            or not base_url
            or str(getattr(adapter, "base_url", "")).rstrip("/") != base_url
            or expected != text_dispatch_fingerprint(candidate, route)
        ):
            return False
    return True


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
        active_profile_ids = {
            TEXT_MODEL_SOURCE_PROFILE_ID,
            TEXT_RUNTIME_PROFILE_ID,
            VISION_RUNTIME_PROFILE_ID,
            WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID,
            WP_AI_CONNECTOR_IMAGE_EDITING_PROFILE_ID,
            LEGACY_IMAGE_GENERATION_PROFILE_ID,
            "vision.default",
            "embed.default",
        }
        if profile_id not in active_profile_ids:
            raise RoutingProfileNotFoundError(profile_id)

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

            instances, models_by_id = repository.routing_catalog(binding.candidate_instance_ids)
            uses_text_model = profile_id in TEXT_MODEL_PROFILE_IDS
            uses_text_pricing = profile_uses_text_pricing(profile_id, execution_kind)
            needs_evidence = uses_text_pricing or execution_kind in {
                "vision",
                "image_generation",
            }
            connections = repository.list_enabled_provider_connections()
            allowlist = proposed_allowlist or provider_model_allowlist_from_connections(
                connections,
                execution_provider_ids=self.execution_provider_ids,
            )
            text_connections = (
                execution_connections_by_provider(connections) if uses_text_pricing else {}
            )
            routes = provider_route_identities(connections) if needs_evidence else {}
            required: tuple[str, ...] = (execution_kind,)
            if uses_text_model and execution_kind == "vision":
                required = ("text", "vision")
            proofs = (
                verified_routes_by_capability(
                    repository,
                    instances=instances,
                    capabilities=required,
                    route_identities=routes,
                    now=datetime.now(UTC),
                )
                if needs_evidence
                else {}
            )

        candidates = []
        for instance in instances:
            if execution_kind in {"text", "vision"} and instance.endpoint_variant != "responses":
                continue
            model = models_by_id.get(instance.model_id)
            if model is None or hosted_candidate_catalog_block(instance, model, allowlist):
                continue
            if (
                self.execution_provider_ids
                and instance.provider_id not in self.execution_provider_ids
            ):
                continue
            if len(text_connections.get(instance.provider_id, ())) > 1:
                raise RoutingNoCandidatesError(profile_id)
            text_route = routes.get(instance.provider_id) if uses_text_pricing else None
            fingerprint = text_dispatch_fingerprint(instance, text_route) if text_route else None
            if text_route is not None and fingerprint is None:
                continue
            if any(instance.instance_id not in ids for ids in proofs.values()):
                continue
            if uses_text_pricing and not model_supports_execution_kind(model.feature, "text"):
                continue
            text_price_cny = read_text_price_cny(model.raw_json) if uses_text_pricing else None
            if text_price_cny is not None and not current_text_quote(
                text_price_cny,
                model.revision,
                fingerprint or "",
            ):
                text_price_cny = {}  # Invalid at admission; never reprice an existing snapshot.
            candidates.append(
                RoutingCandidate(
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
                    text_dispatch_fingerprint=fingerprint,
                    text_price_cny=text_price_cny,
                    image_price_cny=(
                        read_image_price_cny(model.raw_json)
                        if execution_kind == "image_generation"
                        and instance.endpoint_variant == "image_generations"
                        else None
                    ),
                )
            )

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
