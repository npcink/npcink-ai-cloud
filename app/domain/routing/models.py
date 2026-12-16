from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

FROZEN_TEXT_ROUTES = "frozen_text_routes"


@dataclass(slots=True)
class RoutingCandidate:
    provider_id: str
    model_id: str
    instance_id: str
    endpoint_variant: str
    region: str
    weight: int
    health_status: str
    context_window: int | None = None
    price_input: float | None = None
    price_output: float | None = None
    price_cache_read: float | None = None
    price_cache_write: float | None = None
    capability_tags: list[str] = field(default_factory=list)
    image_price_cny: dict[str, object] | None = None
    text_price_cny: dict[str, object] | None = None
    text_dispatch_fingerprint: str | None = None

    def __post_init__(self) -> None:
        # A native marker owns the complete quote. Keep this invariant at
        # the value boundary so resolve, snapshots and execution share one rule.
        if self.text_price_cny is not None or self.image_price_cny is not None:
            self.price_input = None
            self.price_output = None
            self.price_cache_read = None
            self.price_cache_write = None


@dataclass(slots=True)
class RoutingResolution:
    profile_id: str
    execution_kind: str
    revision: str
    default_policy: dict[str, Any]
    selection_policy: dict[str, Any]
    candidates: list[RoutingCandidate] = field(default_factory=list)
    router_version: str = "hosted_router.v1"
    configured_candidate_ids: tuple[str, ...] = ()

    @property
    def selected_candidate(self) -> RoutingCandidate:
        return self.candidates[0]
