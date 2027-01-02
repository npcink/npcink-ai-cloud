from __future__ import annotations

DEFAULT_MODEL_TIMEOUT_MS = 30_000

TEXT_RUNTIME_PROFILE_ID = "cloud.text-runtime"
VISION_RUNTIME_PROFILE_ID = "cloud.vision-runtime"
TEXT_MODEL_SOURCE_PROFILE_ID = "cloud.text-model-source"

CATALOG_IMAGE_GENERATION_MODEL_ID = "Tongyi-MAI/Z-Image-Turbo"
LEGACY_IMAGE_GENERATION_PROFILE_ID = "grok-imagine-image-quality"
WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID = "wp-ai.image-generation"

# Only the text runtime consumes the text candidate source. Vision owns an
# independent candidate chain and capability evidence.
TEXT_MODEL_CONSUMER_PROFILE_IDS = frozenset({TEXT_RUNTIME_PROFILE_ID})


def runtime_candidate_source_profile_id(profile_id: str) -> str:
    if profile_id in TEXT_MODEL_CONSUMER_PROFILE_IDS:
        return TEXT_MODEL_SOURCE_PROFILE_ID
    return profile_id


def requires_native_image_pricing(profile_id: str, execution_kind: str) -> bool:
    return (
        execution_kind == "image_generation"
        and profile_id == WP_AI_CONNECTOR_IMAGE_GENERATION_PROFILE_ID
    )
