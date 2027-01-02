from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from app.domain.hosted_model_defaults import (
    TEXT_MODEL_CONSUMER_PROFILE_IDS,
    TEXT_MODEL_SOURCE_PROFILE_ID,
    TEXT_RUNTIME_PROFILE_ID,
    VISION_RUNTIME_PROFILE_ID,
    WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID,
)
from app.domain.hosted_model_defaults import (
    runtime_candidate_source_profile_id as runtime_candidate_source_profile_id,
)
from app.domain.wordpress_ai_connector.contracts import WORDPRESS_OPERATION_CONTRACT

ADMIN_PROFILE_REVISION_PREFIX = "runtime-profiles-admin-"
HOSTED_PROFILE_SURFACE = "hosted_runtime_profiles"
HOSTED_PROFILE_CONTRACT = MappingProxyType({
    "platform_kind": "wordpress",
    "connector_id": "wordpress_ai_connector",
    "operation_contract_version": WORDPRESS_OPERATION_CONTRACT,
})

WP_AI_CONNECTOR_IMAGE_EDITING_PROFILE_ID = "wp-ai.image-editing"
TEXT_MODEL_PROFILE_IDS = TEXT_MODEL_CONSUMER_PROFILE_IDS | {TEXT_MODEL_SOURCE_PROFILE_ID}


def profile_uses_text_pricing(profile_id: str, execution_kind: str) -> bool:
    return profile_id in TEXT_MODEL_PROFILE_IDS or execution_kind == "text"


def wordpress_ai_profile_supports_endpoint(profile_id: str, endpoint_variant: str) -> bool:
    if profile_id == WP_AI_CONNECTOR_IMAGE_EDITING_PROFILE_ID:
        return endpoint_variant == "image_edits"
    if profile_id == WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID:
        return endpoint_variant != "image_edits"
    return True


@dataclass(frozen=True, slots=True)
class WordPressAIConnectorProfileSpec:
    profile_id: str
    group_id: str
    routing_intent: str
    label: str
    execution_kind: str
    tasks: tuple[str, ...]
    timeout_ms: int
    max_timeout_ms: int
    allow_fallback: bool
    max_retries: int
    description: str
    ordered_tiers: tuple[str, ...] = ()

    def managed_policy_fields(self) -> dict[str, object]:
        return {
            "managed_surface": HOSTED_PROFILE_SURFACE,
            **HOSTED_PROFILE_CONTRACT,
            "task_group": self.group_id,
        }


WP_AI_CONNECTOR_PROFILE_SPECS: tuple[WordPressAIConnectorProfileSpec, ...] = (
    WordPressAIConnectorProfileSpec(
        profile_id=TEXT_MODEL_SOURCE_PROFILE_ID,
        group_id="text_model_source",
        routing_intent="content.text_model_source",
        label="Text model source",
        execution_kind="text",
        tasks=(),
        timeout_ms=45_000,
        max_timeout_ms=60_000,
        allow_fallback=True,
        max_retries=1,
        description="Internal candidate source for WordPress-owned text tasks.",
    ),
    WordPressAIConnectorProfileSpec(
        profile_id=TEXT_RUNTIME_PROFILE_ID,
        group_id="text_runtime",
        routing_intent="content.text_runtime",
        label="Text runtime",
        execution_kind="text",
        tasks=(
            "text_generation", "content_summary", "content_rewrite",
            "editorial_notes", "article_review", "workspace_readonly", "smart_ask",
        ),
        timeout_ms=45_000,
        max_timeout_ms=60_000,
        allow_fallback=True,
        max_retries=1,
        description="Runtime boundary for WordPress and Toolbox text tasks.",
    ),
    WordPressAIConnectorProfileSpec(
        profile_id=VISION_RUNTIME_PROFILE_ID,
        group_id="alt_text_vision",
        routing_intent="media.alt_text_vision",
        label="Vision understanding",
        execution_kind="vision",
        tasks=("alt_text_suggest",),
        timeout_ms=60_000,
        max_timeout_ms=60_000,
        allow_fallback=True,
        max_retries=0,
        description=(
            "Understands image subjects, scenes, and visible text for WordPress alt text, "
            "site media recognition, and image semantic search."
        ),
    ),
    WordPressAIConnectorProfileSpec(
        profile_id=WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID,
        group_id="image_generation",
        routing_intent="media.image_generation",
        label="Image generation",
        execution_kind="image_generation",
        tasks=("image_generation",),
        ordered_tiers=("z-image", "quality", "default"),
        timeout_ms=90_000,
        max_timeout_ms=90_000,
        allow_fallback=False,
        max_retries=0,
        description="Cloud-managed text-to-image generation for WordPress.",
    ),
    WordPressAIConnectorProfileSpec(
        profile_id=WP_AI_CONNECTOR_IMAGE_EDITING_PROFILE_ID,
        group_id="image_editing",
        routing_intent="media.image_editing",
        label="Image editing",
        execution_kind="image_generation",
        tasks=("image_editing",),
        ordered_tiers=("image-editing", "quality", "default"),
        timeout_ms=90_000,
        max_timeout_ms=90_000,
        allow_fallback=False,
        max_retries=0,
        description="Cloud-managed single-reference image editing for WordPress.",
    ),
)

WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID = {
    spec.profile_id: spec for spec in WP_AI_CONNECTOR_PROFILE_SPECS
}
WP_AI_CONNECTOR_PROFILE_SPECS_BY_TASK = {
    task: spec for spec in WP_AI_CONNECTOR_PROFILE_SPECS for task in spec.tasks
}


def resolve_wordpress_ai_connector_profile_id(input_payload: dict[str, Any]) -> str:
    task = str(input_payload.get("task") or "").strip()
    spec = WP_AI_CONNECTOR_PROFILE_SPECS_BY_TASK.get(task)
    return spec.profile_id if spec is not None else TEXT_RUNTIME_PROFILE_ID
