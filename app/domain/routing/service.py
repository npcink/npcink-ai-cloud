from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import UTC, datetime

from app.adapters.repositories.catalog_repository import CatalogRepository
from app.core.config import Settings
from app.core.db import get_session
from app.domain.model_capabilities.contracts import model_supports_execution_kind
from app.domain.model_capabilities.evidence import capability_evidence_is_current
from app.domain.model_capabilities.probes import (
    audio_generation_probe_fingerprint,
    image_generation_probe_fingerprint,
    text_model_probe_fingerprint,
    vision_probe_fingerprint,
)
from app.domain.provider_connections.model_allowlist import (
    ProviderModelAllowlist,
    build_provider_model_allowlist,
)
from app.domain.routing.errors import (
    RoutingExecutionKindMismatchError,
    RoutingNoCandidatesError,
    RoutingProfileNotFoundError,
)
from app.domain.routing.models import RoutingCandidate, RoutingResolution
from app.domain.wordpress_ai_connector.routing_profiles import TEXT_MODEL_PROFILE_IDS

ROUTER_VERSION = "hosted_router.v1"


class RoutingService:
    def __init__(
        self,
        database_url: str,
        *,
        settings: Settings | None = None,
        execution_provider_ids: set[str] | None = None,
    ) -> None:
        self.database_url = database_url
        self.settings = settings
        self.execution_provider_ids = execution_provider_ids or set()

    def resolve(
        self,
        *,
        profile_id: str,
        execution_kind: str,
        proposed_allowlist: ProviderModelAllowlist | None = None,
    ) -> RoutingResolution:
        provider_model_allowlist = proposed_allowlist or build_provider_model_allowlist(
            self.database_url,
            settings=self.settings,
            execution_provider_ids=self.execution_provider_ids,
        )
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
            models = repository.list_models_by_ids([instance.model_id for instance in instances])
            models_by_id = {model.model_id: model for model in models}
            # The full text qualification includes the same vision request path.
            uses_text_model = profile_id in TEXT_MODEL_PROFILE_IDS
            needs_evidence = uses_text_model or execution_kind in {
                "vision", "image_generation", "audio_generation",
            }
            evidence_by_instance = self._current_capability_evidence(
                repository,
                instances=instances,
                capability="text" if uses_text_model else execution_kind,
            ) if needs_evidence else {}

        candidates = [
            RoutingCandidate(
                provider_id=instance.provider_id,
                model_id=instance.model_id,
                instance_id=instance.instance_id,
                endpoint_variant=instance.endpoint_variant,
                region=instance.region,
                weight=instance.weight,
                health_status=instance.health_status,
                context_window=models_by_id[instance.model_id].context_window,
                price_input=models_by_id[instance.model_id].price_input,
                price_output=models_by_id[instance.model_id].price_output,
                price_cache_read=self._runtime_cache_price(
                    models_by_id[instance.model_id].raw_json,
                    "cache_read",
                ),
                price_cache_write=self._runtime_cache_price(
                    models_by_id[instance.model_id].raw_json,
                    "cache_write",
                ),
                capability_tags=instance.capability_tags,
            )
            for instance in instances
            if instance.health_status != "unhealthy"
            and instance.model_id in models_by_id
            and models_by_id[instance.model_id].status == "available"
            and not models_by_id[instance.model_id].is_deprecated
            and provider_model_allowlist.allows(
                provider_id=instance.provider_id,
                model_id=instance.model_id,
            )
            and self._provider_is_executable(instance.provider_id)
            and (not needs_evidence or evidence_by_instance.get(instance.instance_id, False))
            and (
                not uses_text_model
                or model_supports_execution_kind(models_by_id[instance.model_id].feature, "text")
            )
        ]

        if not candidates:
            raise RoutingNoCandidatesError(profile_id)

        return RoutingResolution(
            profile_id=profile.profile_id,
            execution_kind=profile.execution_kind,
            revision=binding.revision,
            default_policy=profile.default_policy_json or {},
            selection_policy=binding.selection_policy_json or {},
            candidates=candidates,
            router_version=ROUTER_VERSION,
            configured_candidate_ids=tuple(binding.candidate_instance_ids),
        )

    @staticmethod
    def _current_capability_evidence(
        repository: CatalogRepository,
        *,
        instances: Sequence[object],
        capability: str,
    ) -> dict[str, bool]:
        fingerprint_builder = {
            "text": text_model_probe_fingerprint,
            "vision": vision_probe_fingerprint,
            "image_generation": image_generation_probe_fingerprint,
            "audio_generation": audio_generation_probe_fingerprint,
        }.get(capability)
        if fingerprint_builder is None:
            return {}
        current: dict[str, bool] = {}
        now = datetime.now(UTC)
        connection_ids_by_provider = repository.provider_route_identities(
            include_connection_config=capability == "text"
        )
        for raw_instance in instances:
            instance = raw_instance
            instance_id = str(getattr(instance, "instance_id", "") or "")
            provider_id = str(getattr(instance, "provider_id", "") or "")
            if capability == "text" and provider_id not in connection_ids_by_provider:
                continue
            fingerprint = fingerprint_builder(
                provider_connection_id=connection_ids_by_provider.get(provider_id, provider_id),
                model_id=str(getattr(instance, "model_id", "") or ""),
                endpoint_variant=str(getattr(instance, "endpoint_variant", "") or ""),
            )
            evidence = repository.get_capability_evidence(
                instance_id=instance_id,
                capability=capability,
                route_fingerprint=fingerprint,
            )
            current[instance_id] = capability_evidence_is_current(
                evidence,
                route_fingerprint=fingerprint,
                now=now,
            )
        return current

    def _provider_is_executable(self, provider_id: str) -> bool:
        if not self.execution_provider_ids:
            return True
        return provider_id in self.execution_provider_ids

    @staticmethod
    def _runtime_cache_price(
        raw_json: object,
        price_key: str,
    ) -> float | None:
        if not isinstance(raw_json, dict):
            return None
        runtime_pricing = raw_json.get("runtime_pricing")
        if not isinstance(runtime_pricing, dict):
            return None
        value = runtime_pricing.get(price_key)
        if isinstance(value, bool) or not isinstance(value, int | float):
            return None
        normalized = float(value)
        if not math.isfinite(normalized) or normalized < 0:
            return None
        return normalized
