from __future__ import annotations

DEFAULT_MODEL_TIMEOUT_MS = 30_000

FREE_GPT55_MODEL_ID = "gpt-5.5"
FREE_GPT55_TEXT_PROFILE_ID = "text.free-gpt55"
# Legacy catalog and explicit requests only. Not a WordPress default.
RETIRED_TEXT_PROFILES = frozenset({"text.economy", "text.quality"})
LEGACY_BALANCED_TEXT_PROFILE_ID = "text.balanced"
TEXT_AI_PROFILE_ID = "text.ai"
VISION_AI_PROFILE_ID = "vision.ai"
AUDIO_NARRATION_MODEL_ID = "speech-2.8-turbo"
AUDIO_NARRATION_QUALITY_MODEL_ID = "speech-2.8-hd"
AUDIO_NARRATION_PROFILE_ID = "audio.narration.default"
AUDIO_NARRATION_QUALITY_PROFILE_ID = "audio.narration.quality"
# Catalog seed, not a live route. The old profile ID is still a client contract.
CATALOG_IMAGE_GENERATION_MODEL_ID = "Tongyi-MAI/Z-Image-Turbo"
LEGACY_IMAGE_GENERATION_PROFILE_ID = "grok-imagine-image-quality"

WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID = "wp-ai.image-generation"
WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID = "wp-ai.short-text"
WP_AI_CONNECTOR_EDITORIAL_PROFILE_ID = "wp-ai.editorial"
WP_AI_CONNECTOR_CLASSIFICATION_PROFILE_ID = "wp-ai.classification"

# These profiles retain distinct execution contracts but use one candidate chain.
TEXT_MODEL_CONSUMER_PROFILE_IDS = frozenset({
    WP_AI_CONNECTOR_EDITORIAL_PROFILE_ID,
    WP_AI_CONNECTOR_CLASSIFICATION_PROFILE_ID,
    TEXT_AI_PROFILE_ID,
    VISION_AI_PROFILE_ID,
})


def runtime_candidate_source_profile_id(profile_id: str) -> str:
    if profile_id in TEXT_MODEL_CONSUMER_PROFILE_IDS:
        return WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID
    return profile_id


def requires_native_image_pricing(profile_id: str, execution_kind: str) -> bool:
    return (
        execution_kind == "image_generation"
        and profile_id == WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID
    )
