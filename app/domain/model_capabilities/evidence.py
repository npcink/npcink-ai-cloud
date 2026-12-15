from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Protocol

from app.domain.model_capabilities.probes import (
    audio_generation_probe_fingerprint,
    embedding_probe_fingerprint,
    image_generation_probe_fingerprint,
    text_model_probe_fingerprint,
    vision_probe_fingerprint,
)

if TYPE_CHECKING:
    from app.adapters.repositories.catalog_repository import CatalogRepository, ProviderRoute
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
    *, capability: str, instance: CatalogInstance, route_identities: dict[str, ProviderRoute],
) -> str | None:
    builder = _PROBE_FINGERPRINTS.get(capability)
    if builder is None:
        return None
    route = route_identities.get(instance.provider_id)
    if capability == "text":
        identity = route.text_identity_for(instance) if route else None
        if not identity:
            return None
    else:
        identity = route.identity if route else instance.provider_id
    return builder(
        provider_connection_id=identity,
        model_id=instance.model_id,
        endpoint_variant=instance.endpoint_variant,
    )


def verified_route_instance_ids(
    repository: CatalogRepository,
    *,
    instances: list[CatalogInstance],
    capability: str,
    route_identities: dict[str, ProviderRoute],
    now: datetime | None = None,
) -> set[str]:
    """Admission needs the exact current route, not the latest attempt on another route."""
    fingerprints: dict[str, str] = {}
    for instance in instances:
        fingerprint = capability_route_fingerprint(
            capability=capability, instance=instance, route_identities=route_identities,
        )
        if fingerprint:
            fingerprints[instance.instance_id] = fingerprint
    return {
        row.instance_id for row in repository.route_evidence(capability, fingerprints)
        if capability_evidence_is_current(
            row, route_fingerprint=fingerprints[row.instance_id], now=now,
        )
    }
