from __future__ import annotations

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import TYPE_CHECKING, Protocol

from app.domain.model_capabilities.probes import (
    audio_generation_probe_fingerprint,
    embedding_probe_fingerprint,
    image_generation_probe_fingerprint,
    text_model_probe_fingerprint,
    vision_probe_fingerprint,
)

if TYPE_CHECKING:
    from app.adapters.providers.route_identity import ProviderRoute, ProviderRouteTarget
    from app.adapters.repositories.catalog_repository import CatalogRepository
    from app.core.models import CatalogInstance

CAPABILITY_EVIDENCE_MAX_AGE = timedelta(days=30)


class CapabilityEvidenceLike(Protocol):
    state: str
    route_fingerprint: str
    checked_at: datetime | None


def capability_evidence_is_current(
    evidence: CapabilityEvidenceLike | None,
    *,
    route_fingerprint: str,
    now: datetime | None = None,
) -> bool:
    return bool(
        evidence is not None
        and evidence.state == "verified"
        and capability_evidence_is_fresh(
            evidence,
            route_fingerprint=route_fingerprint,
            now=now,
        )
    )


def capability_evidence_is_fresh(
    evidence: CapabilityEvidenceLike | None,
    *,
    route_fingerprint: str,
    now: datetime | None = None,
) -> bool:
    if evidence is None or evidence.checked_at is None:
        return False
    checked_at = evidence.checked_at
    if checked_at.tzinfo is None:
        checked_at = checked_at.replace(tzinfo=UTC)
    resolved_now = now or datetime.now(UTC)
    return bool(
        evidence.route_fingerprint == route_fingerprint
        and checked_at >= resolved_now - CAPABILITY_EVIDENCE_MAX_AGE
    )


_PROBE_FINGERPRINTS = {
    "text": text_model_probe_fingerprint,
    "vision": vision_probe_fingerprint,
    "embedding": embedding_probe_fingerprint,
    "image_generation": image_generation_probe_fingerprint,
    "audio_generation": audio_generation_probe_fingerprint,
}


def capability_route_fingerprint(
    *, capability: str, instance: ProviderRouteTarget, route_identities: dict[str, ProviderRoute],
) -> str | None:
    builder = _PROBE_FINGERPRINTS.get(capability)
    if builder is None:
        return None
    route = route_identities.get(instance.provider_id)
    if route is None and capability in {"text", "vision"}:
        return None
    identity = route.identity_for(instance, capability) if route else instance.provider_id
    if not identity:
        return None
    return builder(
        provider_connection_id=identity,
        model_id=instance.model_id,
        endpoint_variant=instance.endpoint_variant,
    )


def text_dispatch_fingerprint(instance: ProviderRouteTarget, route: ProviderRoute) -> str | None:
    return _dispatch_fingerprint(instance, route, "text")


def image_dispatch_fingerprint(instance: ProviderRouteTarget, route: ProviderRoute) -> str | None:
    if instance.endpoint_variant != "image_generations":
        return None
    return _dispatch_fingerprint(instance, route, "image_generation")


def _dispatch_fingerprint(
    instance: ProviderRouteTarget, route: ProviderRoute, capability: str
) -> str | None:
    fingerprint = capability_route_fingerprint(
        capability=capability, instance=instance, route_identities={instance.provider_id: route},
    )
    if fingerprint is None:
        return None
    # Capability evidence is also keyed by instance in its table; the frozen proof is standalone.
    return sha256(f"{instance.instance_id}\0{fingerprint}".encode()).hexdigest()


def verified_route_instance_ids(
    repository: CatalogRepository,
    *,
    instances: list[CatalogInstance],
    capability: str,
    route_identities: dict[str, ProviderRoute],
    now: datetime | None = None,
) -> set[str]:
    return verified_routes_by_capability(
        repository, instances=instances, capabilities=(capability,),
        route_identities=route_identities, now=now,
    )[capability]


def verified_routes_by_capability(
    repository: CatalogRepository,
    *,
    instances: list[CatalogInstance],
    capabilities: tuple[str, ...],
    route_identities: dict[str, ProviderRoute],
    now: datetime | None = None,
) -> dict[str, set[str]]:
    """Read exact route proofs in one query, never substitute another capability."""
    verified: dict[str, set[str]] = {kind: set() for kind in capabilities}
    fingerprints = {}
    for instance in instances:
        for kind in capabilities:
            fingerprint = capability_route_fingerprint(
                capability=kind, instance=instance, route_identities=route_identities,
            )
            if fingerprint:
                fingerprints[instance.instance_id, kind] = fingerprint
    for row in repository.route_evidence(fingerprints):
        if capability_evidence_is_current(
            row, route_fingerprint=fingerprints[row.instance_id, row.capability], now=now,
        ):
            verified[row.capability].add(row.instance_id)
    return verified
