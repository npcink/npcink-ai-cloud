from types import SimpleNamespace

import pytest

from scripts.simplify_m4_routes import (
    DEEPSEEK_FLASH,
    KOLORS,
    OLLAMA_EMBEDDING,
    _validate_environment,
    plan_for,
)


def test_text_and_vision_share_one_strict_deepseek_route():
    for profile in ("text.ai", "wp-ai.short-text", "vision.ai"):
        plan = plan_for(profile, "vision" if profile == "vision.ai" else "text")
        assert plan.candidate_instance_ids == (DEEPSEEK_FLASH,)
        assert plan.allow_fallback is False
        assert plan.max_retries == 0


def test_development_embedding_is_one_local_ollama_route():
    plan = plan_for("embed.default", "embedding")
    assert plan.candidate_instance_ids == (OLLAMA_EMBEDDING,)


def test_image_generation_is_kolors_and_editing_is_disabled():
    assert (
        plan_for("wp-ai.image-generation", "image_generation").candidate_instance_ids
        == (KOLORS,)
    )
    plan = plan_for("wp-ai.image-editing", "image_generation")
    assert plan.candidate_instance_ids == ()
    assert plan.corrected_execution_kind == "image_editing"


def test_route_simplification_rejects_non_development():
    with pytest.raises(RuntimeError, match="development-only"):
        _validate_environment(SimpleNamespace(environment="production"))
