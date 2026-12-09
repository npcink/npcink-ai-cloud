from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.domain.hosted_model_defaults import VISION_AI_PROFILE_ID

WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID = "wp-ai.short-text"
WP_AI_CONNECTOR_EDITORIAL_PROFILE_ID = "wp-ai.editorial"
WP_AI_CONNECTOR_CLASSIFICATION_PROFILE_ID = "wp-ai.classification"
WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID = "wp-ai.image-generation"
WP_AI_CONNECTOR_IMAGE_EDITING_PROFILE_ID = "wp-ai.image-editing"
WP_AI_CONNECTOR_AUDIO_GENERATION_PROFILE_ID = "wp-ai.audio-generation"


def wordpress_ai_profile_supports_endpoint(profile_id: str, endpoint_variant: str) -> bool:
    if profile_id == WP_AI_CONNECTOR_IMAGE_EDITING_PROFILE_ID:
        return endpoint_variant == "image_edits"
    if profile_id == WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID:
        return endpoint_variant != "image_edits"
    return True


WP_AI_CONNECTOR_PROFILE_IDS = (
    WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID,
    WP_AI_CONNECTOR_EDITORIAL_PROFILE_ID,
    WP_AI_CONNECTOR_CLASSIFICATION_PROFILE_ID,
    VISION_AI_PROFILE_ID,
    WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID,
    WP_AI_CONNECTOR_IMAGE_EDITING_PROFILE_ID,
    WP_AI_CONNECTOR_AUDIO_GENERATION_PROFILE_ID,
)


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


WP_AI_CONNECTOR_PROFILE_SPECS: tuple[WordPressAIConnectorProfileSpec, ...] = (
    WordPressAIConnectorProfileSpec(
        profile_id=WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID,
        group_id="short_text",
        routing_intent="content.short_text",
        label="Short text",
        execution_kind="text",
        tasks=(
            "content_translation",
            "text_generation",
            "excerpt_generation",
            "image_prompt_generation",
            "meta_description",
            "slug_generation",
            "title_generation",
            "audio_summary_script",
        ),
        ordered_tiers=("free-gpt55", "hosted-free", "balanced", "economy"),
        timeout_ms=45_000,
        max_timeout_ms=60_000,
        allow_fallback=True,
        max_retries=1,
        description=(
            "Low-latency WordPress AI suggestions for titles, SEO text, excerpts, "
            "and audio summary scripts."
        ),
    ),
    WordPressAIConnectorProfileSpec(
        profile_id=WP_AI_CONNECTOR_EDITORIAL_PROFILE_ID,
        group_id="editorial_text",
        routing_intent="content.editorial",
        label="Editorial text",
        execution_kind="text",
        tasks=(
            "comment_reply_suggest",
            "content_rewrite",
            "content_summary",
            "editorial_updates",
        ),
        ordered_tiers=("free-gpt55", "hosted-free", "balanced", "economy", "quality"),
        timeout_ms=60_000,
        max_timeout_ms=60_000,
        allow_fallback=True,
        max_retries=1,
        description=(
            "Bounded editorial suggestions for summaries, rewrites, and reviewable "
            "replies."
        ),
    ),
    WordPressAIConnectorProfileSpec(
        profile_id=WP_AI_CONNECTOR_CLASSIFICATION_PROFILE_ID,
        group_id="classification",
        routing_intent="content.classification",
        label="Classification",
        execution_kind="text",
        tasks=(
            "comment_moderation",
            "content_classification",
            "editorial_notes",
        ),
        ordered_tiers=("free-gpt55", "hosted-free", "balanced", "economy"),
        timeout_ms=25_000,
        max_timeout_ms=60_000,
        allow_fallback=True,
        max_retries=1,
        description="Structured taxonomy and moderation suggestions for WordPress AI tasks.",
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
