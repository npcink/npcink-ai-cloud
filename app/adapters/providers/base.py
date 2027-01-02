from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from app.adapters.providers.compatibility import (
    ContextBudgetAssessment,
    NormalizedProviderUsage,
    TokenCostEstimate,
    assess_context_budget,
)
from app.core.error_taxonomy import get_error_taxonomy

IMAGE_GENERATION_PROVIDER_ERROR_MESSAGE = "image generation provider request failed"
VISION_PROVIDER_ERROR_MESSAGE = "vision provider request failed"


@dataclass(slots=True)
class CatalogInstanceSeed:
    instance_id: str
    endpoint_variant: str
    region: str
    capability_tags: list[str] = field(default_factory=list)
    health_status: str = "healthy"
    is_default: bool = False
    weight: int = 100


@dataclass(slots=True)
class CatalogModelSeed:
    model_id: str
    family: str
    feature: str
    status: str
    context_window: int | None = None
    price_input: float | None = None
    price_output: float | None = None
    is_deprecated: bool = False
    fallback_candidate: bool = False
    raw_json: dict[str, object] | None = None
    instances: list[CatalogInstanceSeed] = field(default_factory=list)


@dataclass(slots=True)
class ProviderCatalogSnapshot:
    provider_id: str
    display_name: str
    adapter_type: str
    models: list[CatalogModelSeed]


class ProviderCatalogRefreshError(RuntimeError):
    """An upstream Provider catalog request or response could not be used."""

    def __init__(self, provider_id: str, failure_type: str, message: str) -> None:
        super().__init__(message)
        self.provider_id = str(provider_id or "").strip()
        self.failure_type = str(failure_type or "upstream_error").strip()


@dataclass(slots=True)
class ProviderExecutionRequest:
    run_id: str
    site_id: str
    ability_name: str
    profile_id: str
    execution_kind: str
    model_id: str
    instance_id: str
    endpoint_variant: str
    trace_id: str
    input_payload: dict[str, Any] = field(repr=False)
    policy: dict[str, Any]
    timeout_ms: int
    contract_version: str = ""
    context_window: int | None = None
    price_input: float | None = None
    price_output: float | None = None
    price_cache_read: float | None = None
    price_cache_write: float | None = None
    retry_count: int = 0
    # Optional stable identity for multiple non-retry dispatches within one parent run.
    budget_attempt_id: str = ""
    # Set by native text reservation only; never read from client options or sent on the wire.
    skip_legacy_text_cost: bool = field(default=False, repr=False)


def require_request_context_budget(
    request: ProviderExecutionRequest,
) -> ContextBudgetAssessment | None:
    assessment = assess_context_budget(
        request.input_payload,
        context_window=request.context_window,
        execution_kind=request.execution_kind,
        endpoint_variant=request.endpoint_variant,
    )
    if assessment is not None and not assessment.fits:
        raise ProviderExecutionError(
            "provider.context_overflow",
            "estimated context requirement exceeds the selected model budget",
            retryable=False,
            usage_context=assessment.usage_context(),
        )
    return assessment


@dataclass(frozen=True, slots=True)
class ProviderMediaCandidate:
    """Provider-edge media source that must never be serialized as runtime output."""

    index: int
    content_bytes: bytes | None = field(default=None, repr=False)
    source_url: str | None = field(default=None, repr=False)
    image_output_hosts: tuple[str, ...] = ()
    provider_connection_id: str = ""
    claimed_mime_type: str = ""
    revised_prompt: str = ""
    claimed_width: int | None = None
    claimed_height: int | None = None

    def __post_init__(self) -> None:
        if self.index < 1:
            raise ValueError("provider media candidate index must be positive")
        has_content = self.content_bytes is not None
        if self.source_url is not None and (
            not isinstance(self.source_url, str)
            or not self.source_url
            or self.source_url != self.source_url.strip()
        ):
            raise ValueError("provider media candidate source_url must be a normalized string")
        has_url = self.source_url is not None
        if has_content == has_url:
            raise ValueError("provider media candidate must contain exactly one transient source")
        if has_content and not isinstance(self.content_bytes, bytes):
            raise TypeError("provider media candidate content_bytes must be bytes")
        if any(not isinstance(host, str) or not host for host in self.image_output_hosts):
            raise ValueError("provider media candidate image_output_hosts must be exact hosts")
        if not isinstance(self.provider_connection_id, str):
            raise TypeError("provider media candidate provider_connection_id must be a string")


class ImageProbeIssue(StrEnum):
    CANDIDATE_COUNT = "candidate_count"
    AMBIGUOUS_LISTS = "ambiguous_lists"
    USAGE_SHAPE = "usage_shape"
    COUNT_CONFLICT = "count_conflict"
    MODEL_CONFLICT = "model_conflict"
    COST_FIELD = "cost_field"
    ORIGIN = "unconfirmed_origin"
    DIRECT_PRICE = "direct_price_not_zero"
    RESULT_COST = "result_cost_not_zero"


@dataclass(slots=True)
class ProviderExecutionResult:
    output: dict[str, Any]
    latency_ms: int
    tokens_in: int
    tokens_out: int
    cost: float
    finish_reason: str = "stop"
    media_candidates: tuple[ProviderMediaCandidate, ...] = ()
    uncached_input_tokens: int | None = None
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    cost_estimate_mode: str = ""
    cache_affinity_applied: bool | None = None
    reported_usage: NormalizedProviderUsage | None = field(default=None, repr=False)
    image_model_evidence: str | None = None
    image_probe_issue: ImageProbeIssue | None = None

    def confirms_single_image(self, price: float) -> bool:
        return self.cost == 0 and len(self.media_candidates) == 1 and (
            self.image_model_evidence == "reported"
            or (self.image_model_evidence == "direct_request" and price == 0)
        )

    @classmethod
    def from_usage(
        cls, *, output: dict[str, Any], latency_ms: int, usage: NormalizedProviderUsage,
        estimate: TokenCostEstimate | None, finish_reason: str = "stop",
        media_candidates: tuple[ProviderMediaCandidate, ...] = (),
        reported_usage: NormalizedProviderUsage | None = None,
    ) -> ProviderExecutionResult:
        return cls(
            output=output, latency_ms=latency_ms, finish_reason=finish_reason,
            media_candidates=media_candidates,
            tokens_in=usage.total_input_tokens, tokens_out=usage.output_tokens,
            uncached_input_tokens=usage.uncached_input_tokens,
            cache_read_tokens=usage.cache_read_tokens, cache_write_tokens=usage.cache_write_tokens,
            reasoning_tokens=usage.reasoning_tokens,
            cost=estimate.total_cost if estimate is not None else 0.0,
            cost_estimate_mode=estimate.mode if estimate is not None else "",
            reported_usage=reported_usage,
        )

    def usage_context(self) -> dict[str, object]:
        total_input_tokens = max(0, int(self.tokens_in or 0))
        cache_read_tokens = max(0, int(self.cache_read_tokens or 0))
        cache_write_tokens = max(0, int(self.cache_write_tokens or 0))
        uncached_input_tokens = (
            max(0, int(self.uncached_input_tokens or 0))
            if self.uncached_input_tokens is not None
            else max(0, total_input_tokens - cache_read_tokens - cache_write_tokens)
        )
        context: dict[str, object] = {}
        has_cache_evidence = cache_read_tokens > 0 or cache_write_tokens > 0
        if self.uncached_input_tokens is not None or has_cache_evidence:
            context.update(
                {
                    "input_tokens_uncached": uncached_input_tokens,
                    "cache_read_tokens": cache_read_tokens,
                    "cache_write_tokens": cache_write_tokens,
                }
            )
        reasoning_tokens = max(0, int(self.reasoning_tokens or 0))
        if reasoning_tokens > 0:
            context["reasoning_tokens"] = reasoning_tokens
        if has_cache_evidence and total_input_tokens > 0:
            context["cache_hit_ratio"] = round(
                min(cache_read_tokens, total_input_tokens) / total_input_tokens,
                6,
            )
        if self.cost_estimate_mode:
            context["cost_estimate_mode"] = self.cost_estimate_mode
        if self.cache_affinity_applied is not None:
            context["cache_affinity_applied"] = self.cache_affinity_applied
        return context


def is_offline_sample(provider: object) -> bool:
    """Only an explicit sample with transport disabled may run without a CNY claim."""
    return (
        getattr(provider, "allow_sample_execution", None) is True
        and getattr(provider, "_http_enabled", None) is False
    )


class ProviderExecutionError(Exception):
    def __init__(
        self,
        error_code: str,
        message: str,
        *,
        retryable: bool | None = None,
        tokens_in: int = 0,
        tokens_out: int = 0,
        cost: float = 0.0,
        usage_context: dict[str, object] | None = None,
        reported_usage: NormalizedProviderUsage | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        # Zero is unmeasured, not the configured timeout or proof of a dispatch.
        self.latency_ms = 0
        self.message = message
        self.retryable = (
            get_error_taxonomy(error_code).retryable if retryable is None else retryable
        )
        self.tokens_in = max(0, int(tokens_in))
        self.tokens_out = max(0, int(tokens_out))
        self.cost = max(0.0, float(cost))
        self.usage_context = dict(usage_context) if isinstance(usage_context, dict) else None
        self.reported_usage = reported_usage


class ProviderAdapter(Protocol):
    provider_id: str
    display_name: str
    adapter_type: str

    def fetch_catalog(self) -> ProviderCatalogSnapshot: ...

    def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult: ...
