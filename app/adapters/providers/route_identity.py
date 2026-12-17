from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.adapters.providers.openai import (
    model_metadata_override,
    normalize_model_metadata_overrides,
    responses_nonthinking_model,
    text_endpoint_matches,
)
from app.core.models import ProviderConnection
from app.domain.model_capabilities.contracts import build_provider_connection_route_identity
from app.domain.provider_connections.model_identity import (
    OPENAI_COMPATIBLE_CONNECTION_KINDS,
    connection_model_namespace,
    connection_runtime_provider_id,
    resolve_runtime_model_id,
)

# Model selection is checked separately. Changing another model must not expire a route.
_ROUTE_CONFIG_KEYS = frozenset({
    "kind", "organization", "group_id", "api_version", "model_namespace_prefix",
})
_TEXT_ROUTE_CONFIG_KEYS = _ROUTE_CONFIG_KEYS | frozenset({
    "default_reasoning_effort", "supports_prompt_cache_key",
})


class ProviderRouteTarget(Protocol):
    provider_id: str
    model_id: str
    instance_id: str
    endpoint_variant: str


@dataclass(frozen=True, slots=True)
class ProviderRoute:
    identity: str
    image_identity: str
    text_identity: str
    namespace: str
    overrides: dict[str, dict[str, object]]
    responses_nonthinking_model: str | None

    def identity_for(self, instance: ProviderRouteTarget, capability: str) -> str | None:
        if capability == "image_generation" and instance.endpoint_variant == "image_generations":
            return self.image_identity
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


def provider_connection_route(connection: ProviderConnection) -> ProviderRoute:
    config = connection.config_json if isinstance(connection.config_json, dict) else {}
    provider_id = connection_runtime_provider_id(connection.connection_id, config)
    base_url = str(connection.base_url or "").strip()
    kind = str(config.get("kind") or connection.provider_type).strip().lower()
    compatible = kind in OPENAI_COMPATIBLE_CONNECTION_KINDS

    def request_identity(keys: frozenset[str]) -> str:
        return build_provider_connection_route_identity(
            connection_id=connection.connection_id,
            base_url=base_url,
            config={
                "kind": connection.provider_type,
                **{k: v for k, v in config.items() if k in keys},
            },
        )

    return ProviderRoute(
        identity=(
            provider_id if connection.connection_id == provider_id else
            build_provider_connection_route_identity(
                connection_id=connection.connection_id, base_url=base_url, config=config,
            )
        ),
        image_identity=request_identity(_ROUTE_CONFIG_KEYS | {"provider_id"}),
        text_identity=request_identity(_TEXT_ROUTE_CONFIG_KEYS),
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
