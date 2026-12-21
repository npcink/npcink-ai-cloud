"""Bounded release pauses, not an ability registry or operator feature console."""

from typing import Any

from pydantic import ValidationError

from app.domain.media_derivatives.batch_contract import BATCH_CONTRACT, BATCH_KIND, BATCH_PROFILE
from app.domain.media_derivatives.contracts import MediaJobRequest
from app.domain.runtime.errors import RuntimeErrorBase
from app.domain.wordpress_ai_connector.routing_profiles import (
    WP_AI_CONNECTOR_IMAGE_EDITING_PROFILE_ID,
)

# Retired inputs must not fall through to generic paid execution, even when
# reversible pauses are disabled.
RETIRED_INSPECTION_MARKERS = frozenset(
    {
        "npcink-toolbox/analyze-nightly-content-batch",
        "npcink-cloud/analyze-nightly-content-batch",
        "nightly_site_inspection",
        "cloud-batch-runtime.managed",
        "cloud_batch_runtime_request.v1",
        "npcink-toolbox/analyze-site-ops",
        "npcink-cloud/analyze-site-ops",
        "site_ops_cloud_analysis",
        "site-ops-analysis.managed",
        "site_ops_cloud_analysis_request.v1",
    }
)

RETIRED_AUDIO_MARKERS = frozenset(
    {
        "npcink-cloud/generate-audio",
        "npcink-toolbox/generate-audio",
        "audio_generation",
        "audio_generation_request.v1",
        "audio.narration.default",
        "audio.narration.quality",
        "audio.summary.default",
        "wp-ai.audio-generation",
    }
)

RETIRED_MEDIA_MARKERS = frozenset(
    {
        "media_derivative_batch",
        "media_derivative_batch_request.v1",
        "media.transform.batch.pilot",
        "media_image_batch_transform",
        "npcink-cloud/plan-media-derivative-batch",
        "npcink-toolbox/plan-media-derivative-batch",
        "media_derivative_batch_plan_request.v1",
        "media_derivative_batch_plan",
        "media-derivative-batch-plan.managed",
        "npcink-cloud/audit-media-governance",
        "npcink-toolbox/audit-media-governance",
        "media_governance_audit_request.v1",
        "media_governance_audit",
        "media-governance-audit.managed",
        "media_governance_canary.v1",
    }
)
RETIRED_MARKERS = RETIRED_INSPECTION_MARKERS | RETIRED_AUDIO_MARKERS | RETIRED_MEDIA_MARKERS

PAUSED_RUNTIME_FEATURES = frozenset(
    {
        "advanced_media",
        "wordpress_image_editing",
    }
)


def is_save_as_new_media_job(payload: dict[str, Any]) -> bool:
    """Validate the complete persisted preview contract, never a flag alone."""
    if payload.get("processing_purpose") != "save_as_new.v1":
        return False
    try:
        MediaJobRequest.model_validate(payload)
    except ValidationError:
        return False
    return True


def require_media_job_available(payload: dict[str, Any]) -> None:
    if not is_save_as_new_media_job(payload):
        require_runtime_available(ability_name="", execution_kind="media_derivative")


_FEATURE_MARKERS = {
    # Image generation shares the execution kind; only pause the editing profile.
    "wordpress_image_editing": frozenset({WP_AI_CONNECTOR_IMAGE_EDITING_PROFILE_ID}),
    "advanced_media": frozenset(
        {
            "media_derivative",
            # Only the dedicated signed preview endpoint accepts these.
            BATCH_KIND, BATCH_CONTRACT, BATCH_PROFILE,
        }
    ),
}


def paused_runtime_feature(
    *,
    ability_name: str,
    execution_kind: str = "",
    contract_version: str = "",
    profile_id: str = "",
) -> str | None:
    markers = {
        value.strip().lower()
        for value in (
            ability_name,
            execution_kind,
            contract_version,
            profile_id,
        )
    }
    if markers & RETIRED_MEDIA_MARKERS:
        return "advanced_media"
    if markers & RETIRED_AUDIO_MARKERS:
        return "audio_generation"
    if markers & RETIRED_INSPECTION_MARKERS:
        return "cloud_inspection"
    for feature in sorted(PAUSED_RUNTIME_FEATURES):
        if markers & _FEATURE_MARKERS[feature]:
            return feature
    return None


def require_runtime_available(
    *,
    ability_name: str,
    execution_kind: str = "",
    contract_version: str = "",
    profile_id: str = "",
) -> None:
    feature = paused_runtime_feature(
        ability_name=ability_name,
        execution_kind=execution_kind,
        contract_version=contract_version,
        profile_id=profile_id,
    )
    if feature:
        raise RuntimeErrorBase(409, "runtime.feature_paused", f"{feature} is temporarily paused")
