from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from app.domain.hosted_model_defaults import TEXT_AI_PROFILE_ID, VISION_AI_PROFILE_ID
from app.domain.wordpress_ai_connector.contracts import WORDPRESS_OPERATION_CONTRACT

# The revision prefix protects operator choices (including empty slots) on refresh.
ADMIN_PROFILE_REVISION_PREFIX = "runtime-profiles-admin-"
HOSTED_PROFILE_SURFACE = "hosted_runtime_profiles"
HOSTED_PROFILE_CONTRACT = MappingProxyType({
    "platform_kind": "wordpress",
    "connector_id": "wordpress_ai_connector",
    "operation_contract_version": WORDPRESS_OPERATION_CONTRACT,
})

WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID = "wp-ai.short-text"
WP_AI_CONNECTOR_EDITORIAL_PROFILE_ID = "wp-ai.editorial"
WP_AI_CONNECTOR_CLASSIFICATION_PROFILE_ID = "wp-ai.classification"
WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID = "wp-ai.image-generation"
WP_AI_CONNECTOR_IMAGE_EDITING_PROFILE_ID = "wp-ai.image-editing"
WP_AI_CONNECTOR_AUDIO_GENERATION_PROFILE_ID = "wp-ai.audio-generation"

# These profiles retain distinct execution contracts but use one candidate chain.
TEXT_MODEL_CONSUMER_PROFILE_IDS = frozenset({
    WP_AI_CONNECTOR_EDITORIAL_PROFILE_ID,
    WP_AI_CONNECTOR_CLASSIFICATION_PROFILE_ID,
    TEXT_AI_PROFILE_ID,
    VISION_AI_PROFILE_ID,
})
TEXT_MODEL_PROFILE_IDS = TEXT_MODEL_CONSUMER_PROFILE_IDS | {WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID}


def runtime_candidate_source_profile_id(profile_id: str) -> str:
    if profile_id in TEXT_MODEL_CONSUMER_PROFILE_IDS:
        return WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID
    return profile_id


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
    ordered_tiers: tuple[str, ...]
    timeout_ms: int
    max_timeout_ms: int
    allow_fallback: bool
    max_retries: int
    description: str

    def managed_policy_fields(self) -> dict[str, object]:
        """Shared by the profile and binding, for both bootstrap and Admin saves."""
        return {
            "managed_surface": HOSTED_PROFILE_SURFACE,
            **HOSTED_PROFILE_CONTRACT,
            "task_group": self.group_id,
        }


_TEXT_TIERS = ("free-gpt55", "hosted-free", "balanced", "economy", "quality")

WP_AI_CONNECTOR_PROFILE_SPECS: tuple[WordPressAIConnectorProfileSpec, ...] = (
    WordPressAIConnectorProfileSpec(
        profile_id=WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID,
        group_id="short_text",
        routing_intent="content.short_text",
        label="Short text",
        execution_kind="text",
        tasks=("text_generation",),
        ordered_tiers=_TEXT_TIERS,
        timeout_ms=45_000,
        max_timeout_ms=60_000,
        allow_fallback=True,
        max_retries=1,
        description="Text generation with WordPress-owned prompts and output formats.",
    ),
    WordPressAIConnectorProfileSpec(
        profile_id=WP_AI_CONNECTOR_EDITORIAL_PROFILE_ID,
        group_id="editorial_text",
        routing_intent="content.editorial",
        label="Editorial text",
        execution_kind="text",
        tasks=(),
        ordered_tiers=_TEXT_TIERS,
        timeout_ms=60_000,
        max_timeout_ms=60_000,
        allow_fallback=True,
        max_retries=1,
        description="Managed editorial model usage, including Toolbox Smart Ask.",
    ),
    WordPressAIConnectorProfileSpec(
        profile_id=WP_AI_CONNECTOR_CLASSIFICATION_PROFILE_ID,
        group_id="classification",
        routing_intent="content.classification",
        label="Classification",
        execution_kind="text",
        tasks=("editorial_notes",),
        ordered_tiers=("free-gpt55", "hosted-free", "balanced", "economy"),
        timeout_ms=25_000,
        max_timeout_ms=60_000,
        allow_fallback=True,
        max_retries=1,
        description="Structured Editorial Notes for WordPress AI.",
    ),
    WordPressAIConnectorProfileSpec(
        profile_id=VISION_AI_PROFILE_ID,
        group_id="alt_text_vision",
        routing_intent="media.alt_text_vision",
        label="Vision understanding",
        execution_kind="vision",
        tasks=("alt_text_suggest",),
        ordered_tiers=("default", "quality"),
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
        description=(
            "Cloud-managed text-to-image generation for the WordPress AI media "
            "library feature."
        ),
    ),
    WordPressAIConnectorProfileSpec(
        profile_id=WP_AI_CONNECTOR_IMAGE_EDITING_PROFILE_ID,
        group_id="image_editing",
        routing_intent="media.image_editing",
        label="Image editing",
        # Keep the global execution kind stable while the connector proves the
        # separate edit contract and provider endpoint. The task/profile remain
        # independent so generation evidence cannot masquerade as edit support.
        execution_kind="image_generation",
        tasks=("image_editing",),
        ordered_tiers=("image-editing", "quality", "default"),
        timeout_ms=90_000,
        max_timeout_ms=90_000,
        allow_fallback=False,
        max_retries=0,
        description=(
            "Cloud-managed single-reference image editing for the WordPress AI "
            "media library feature."
        ),
    ),
    WordPressAIConnectorProfileSpec(
        profile_id=WP_AI_CONNECTOR_AUDIO_GENERATION_PROFILE_ID,
        group_id="audio_generation",
        routing_intent="audio.generation",
        label="Audio generation",
        execution_kind="audio_generation",
        tasks=(
            "article_narration",
            "article_audio_summary",
        ),
        ordered_tiers=("default", "balanced", "narration", "quality"),
        timeout_ms=90_000,
        max_timeout_ms=120_000,
        allow_fallback=True,
        max_retries=0,
        description=(
            "Audio model used to generate WordPress article narration and audio "
            "summary playback."
        ),
    ),
)

WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID = {
    spec.profile_id: spec for spec in WP_AI_CONNECTOR_PROFILE_SPECS
}

WP_AI_CONNECTOR_PROFILE_IDS = tuple(WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID)

WP_AI_CONNECTOR_PROFILE_SPECS_BY_TASK = {
    task: spec for spec in WP_AI_CONNECTOR_PROFILE_SPECS for task in spec.tasks
}


def resolve_wordpress_ai_connector_profile_spec(
    profile_id: str,
) -> WordPressAIConnectorProfileSpec | None:
    return WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID.get(profile_id)


def resolve_wordpress_ai_connector_profile_id(input_payload: dict[str, Any]) -> str:
    task = str(input_payload.get("task") or "").strip()
    spec = WP_AI_CONNECTOR_PROFILE_SPECS_BY_TASK.get(task)
    if spec is None:
        return WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID
    return spec.profile_id
