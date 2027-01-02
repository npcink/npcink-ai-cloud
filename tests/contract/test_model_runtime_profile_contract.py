from __future__ import annotations

from app.domain.hosted_model_defaults import (
    TEXT_MODEL_SOURCE_PROFILE_ID,
    TEXT_RUNTIME_PROFILE_ID,
    VISION_RUNTIME_PROFILE_ID,
    runtime_candidate_source_profile_id,
)
from app.domain.wordpress_ai_connector.routing_profiles import (
    WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID,
    resolve_wordpress_ai_connector_profile_id,
)


def test_wordpress_tasks_resolve_to_runtime_boundaries_not_product_profiles() -> None:
    assert (
        resolve_wordpress_ai_connector_profile_id({"task": "text_generation"})
        == TEXT_RUNTIME_PROFILE_ID
    )
    assert (
        resolve_wordpress_ai_connector_profile_id({"task": "content_summary"})
        == TEXT_RUNTIME_PROFILE_ID
    )
    assert (
        resolve_wordpress_ai_connector_profile_id({"task": "content_rewrite"})
        == TEXT_RUNTIME_PROFILE_ID
    )
    assert (
        resolve_wordpress_ai_connector_profile_id({"task": "editorial_notes"})
        == TEXT_RUNTIME_PROFILE_ID
    )
    assert (
        resolve_wordpress_ai_connector_profile_id({"task": "article_review"})
        == TEXT_RUNTIME_PROFILE_ID
    )
    assert (
        resolve_wordpress_ai_connector_profile_id({"task": "workspace_readonly"})
        == TEXT_RUNTIME_PROFILE_ID
    )
    assert (
        resolve_wordpress_ai_connector_profile_id({"task": "smart_ask"})
        == TEXT_RUNTIME_PROFILE_ID
    )
    assert (
        resolve_wordpress_ai_connector_profile_id({"task": "alt_text_suggest"})
        == VISION_RUNTIME_PROFILE_ID
    )


def test_runtime_boundaries_and_candidate_sources_are_distinct() -> None:
    assert (
        runtime_candidate_source_profile_id(TEXT_RUNTIME_PROFILE_ID)
        == TEXT_MODEL_SOURCE_PROFILE_ID
    )
    assert (
        runtime_candidate_source_profile_id(VISION_RUNTIME_PROFILE_ID)
        == VISION_RUNTIME_PROFILE_ID
    )
    assert TEXT_RUNTIME_PROFILE_ID in WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID
    assert VISION_RUNTIME_PROFILE_ID in WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID
    assert WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID[TEXT_MODEL_SOURCE_PROFILE_ID].tasks == ()
    assert WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID[TEXT_RUNTIME_PROFILE_ID].tasks



def test_historical_profiles_are_not_active_specs() -> None:
    historical = {
        "wp-ai.short-text",
        "wp-ai.editorial",
        "wp-ai.classification",
        "vision.ai",
        "text.ai",
    }
    assert historical.isdisjoint(WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID)
