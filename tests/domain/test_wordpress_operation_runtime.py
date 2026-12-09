from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.domain.media_artifacts.input_loading import LoadedArtifactInput
from app.domain.runtime.errors import RuntimeExecutionContractError
from app.domain.wordpress_ai_connector.contracts import (
    WP_AI_CONNECTOR_MAX_SOURCE_TEXT_CHARS,
    WordPressOperationContractViolation,
    validate_wordpress_operation_contract,
)
from app.domain.wordpress_ai_connector.routing_profiles import (
    WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID,
)
from app.domain.wordpress_ai_connector.runtime import WordPressOperationRuntime


def _runtime() -> WordPressOperationRuntime:
    settings = Settings(
        environment="test",
        database_url="sqlite+pysqlite:///:memory:",
        redis_url="redis://localhost:6379/0",
        admin_session_secret="test-admin-session-secret-at-least-32-bytes",
        portal_jwt_secret="test-portal-jwt-secret-at-least-32-bytes",
    )
    return WordPressOperationRuntime(settings=settings, providers={})


def _operation_payload(
    *,
    task: str = "title_generation",
    request: dict[str, Any] | None = None,
) -> dict[str, Any]:
    scene_text_field = (
        "source_text"
        if task
        in {
            "title_generation",
            "content_summary",
            "content_rewrite",
            "content_translation",
            "text_generation",
            "editorial_updates",
            "excerpt_generation",
            "meta_description",
        }
        else "prompt"
    )
    scene_request: dict[str, Any] = {
        scene_text_field: "<content>当前文章说明云端运行时如何提供可审阅的内容建议。</content>",
        "task_contract": {
            "contract_version": "ai_task_contract.v1",
            "ability_name": "npcink/title-generation",
            "task": task,
            "task_family": "generation",
            "context_requirements": ["current_content"],
            "constraints": ["single_value", "source_grounded"],
            "output_schema": {"type": "string"},
            "write_posture": "suggestion_only",
        },
    }
    if request:
        scene_request.update(request)
    return {
        "site_id": "site_alpha",
        "site_url": "https://alpha.example.test",
        "platform_kind": "wordpress",
        "connector_id": "npcink-cloud-addon",
        "connector_version": "2.0.0-test",
        "object_ref": {
            "object_type": "post",
            "object_id": "42",
            "object_revision": "7",
        },
        "operation_contract": {
            "contract_version": "wordpress_operation.v1",
            "task": task,
            "request": scene_request,
        },
    }


@pytest.mark.parametrize(
    ("task", "source_text", "expected_max_tokens"),
    [
        (
            "title_generation",
            "<content>当前文章说明云端运行时如何提供可审阅的标题建议。</content>",
            256,
        ),
        (
            "content_summary",
            "<content>当前文章详细解释了托管运行时与本地审阅边界。</content>",
            512,
        ),
        (
            "content_rewrite",
            "<block-content>这段文字需要改写得更加清晰。</block-content>",
            512,
        ),
    ],
)
def test_p2_text_provider_input_projects_source_text_once(
    task: str,
    source_text: str,
    expected_max_tokens: int,
) -> None:
    runtime = _runtime()
    provider_input = runtime.build_provider_input(
        _operation_payload(
            task=task,
            request={
                "source_text": source_text,
                "system_instruction": "  Apply the local Ability instruction.  \n",
            },
        )
    )

    serialized = json.dumps(provider_input, ensure_ascii=False)
    assert provider_input["text"] == source_text
    assert provider_input["input"].count(source_text) == 1
    assert provider_input["input"].count("Apply the local Ability instruction.") == 1
    assert "  Apply the local Ability instruction." not in provider_input["input"]
    assert provider_input["metadata"]["task"] == task
    assert provider_input["metadata"]["suggestion_only"] is True
    assert provider_input["max_tokens"] == expected_max_tokens
    if task == "title_generation":
        assert "Do not copy or return the exact wording" in provider_input["input"]
    assert "site_alpha" not in serialized
    assert "alpha.example.test" not in serialized
    assert "object_revision" not in serialized
    assert "connector_version" not in serialized


def test_editorial_updates_provider_input_forbids_process_explanations() -> None:
    runtime = _runtime()
    provider_input = runtime.build_provider_input(
        _operation_payload(
            task="editorial_updates",
            request={
                "source_text": "This paragraph needs a concise editorial update.",
                "system_instruction": "Editorial notes to apply: Make the paragraph clearer.",
                "task_contract": {
                    "contract_version": "ai_task_contract.v1",
                    "ability_name": "ai/editorial-updates",
                    "task": "editorial_updates",
                    "task_family": "transformation",
                    "context_requirements": ["current_content"],
                    "constraints": ["single_value", "source_grounded", "no_new_numbers"],
                    "output_schema": {"type": "string"},
                    "write_posture": "suggestion_only",
                },
            },
        )
    )

    assert provider_input["max_tokens"] == 512
    assert "Return only the final revised content" in provider_input["input"]
    assert "never say that the task is impossible" in provider_input["input"]
    assert "Editorial notes to apply: Make the paragraph clearer." in provider_input["input"]


def test_standard_text_forwards_wordpress_contract_without_cloud_task_semantics() -> None:
    runtime = _runtime()
    provider_input = runtime.build_provider_input(
        _operation_payload(
            task="text_generation",
            request={
                "source_text": "  Native Ability content.  ",
                "system_instruction": "  Follow the WordPress Ability instruction.  ",
                "output_schema": {
                    "type": "object",
                    "properties": {"value": {"type": "string"}},
                    "required": ["value"],
                },
                "output_mime_type": "application/json",
            },
        )
    )

    messages = [
        {"role": "system", "content": "Follow the WordPress Ability instruction."},
        {"role": "user", "content": "Native Ability content."},
    ]
    assert provider_input["input"] == provider_input["messages"] == messages
    assert provider_input["text"] == "Native Ability content."
    assert provider_input["metadata"]["task"] == "text_generation"
    assert provider_input["metadata"]["suggestion_only"] is True
    assert provider_input["response_format"]["type"] == "json_schema"
    assert provider_input["response_format"]["json_schema"]["schema"]["properties"]["value"] == {
        "type": "string"
    }
    assert "ability_name" not in provider_input["metadata"]
    assert "site_knowledge" not in json.dumps(provider_input)


def test_standard_text_generation_normalizes_only_transport_and_validates_schema() -> None:
    runtime = _runtime()
    input_payload = {
        "metadata": {
            "task": "text_generation",
            "ability_output_schema": {
                "type": "object",
                "properties": {"value": {"type": "string"}},
                "required": ["value"],
            },
        },
        "text": "Ability source",
    }

    normalized = runtime.normalize_provider_output(
        {"output_text": '{"value":"  Native result  "}'},
        input_payload=input_payload,
    )
    assert normalized["output_text"] == '{"value":"  Native result  "}'

    rejected = runtime.normalize_provider_output(
        {"output_text": '{"wrong":true}'},
        input_payload=input_payload,
    )
    assert rejected == {}


@pytest.mark.parametrize(
    ("scene", "code"),
    [
        ({"source_text": " "}, "source_text_required"),
        ({"system_instruction": "x" * 12001}, "system_instruction_too_large"),
        ({"output_schema": ["object"]}, "output_schema_invalid"),
        ({"output_schema": {"description": "x" * 12001}}, "output_schema_too_large"),
        ({"output_mime_type": "image/png"}, "output_mime_type_invalid"),
        ({"max_tokens": True}, "max_tokens_invalid"),
        ({"temperature": 3}, "temperature_invalid"),
        ({"scene_gate": {"task": "meta_description"}}, "text_fields_forbidden"),
        ({"site_knowledge_reference": {"enabled": True}}, "text_fields_forbidden"),
        ({"review_types": ["seo"]}, "text_fields_forbidden"),
        ({"messages": []}, "chat_or_secret_field_forbidden"),
        ({"tools": []}, "chat_or_secret_field_forbidden"),
        ({"credentials": {}}, "chat_or_secret_field_forbidden"),
        ({"direct_wordpress_write": True}, "control_field_forbidden"),
    ],
)
def test_standard_text_enforces_bounded_contract(scene: dict[str, Any], code: str) -> None:
    with pytest.raises(WordPressOperationContractViolation) as error:
        validate_wordpress_operation_contract({
            "contract_version": "wordpress_operation.v1", "task": "text_generation",
            "request": {"source_text": "WordPress prompt", **scene},
        })
    assert error.value.error_code == f"wordpress_operation.{code}"


def test_standard_text_json_mime_rejects_malformed_and_nonobject_output() -> None:
    runtime = _runtime()
    input_payload = {
        "metadata": {"task": "text_generation", "output_mime_type": "application/json"},
    }
    for invalid in ("invalid", "[]", '{"value":NaN}', '```json\n{"value":1}\n```'):
        decision = runtime.prepare_provider_output(
            input_payload=input_payload, provider_output={"output_text": invalid},
        )
        assert not decision.accepted
    output = '{ "value": 1 }'
    decision = runtime.prepare_provider_output(
        input_payload=input_payload, provider_output={"output_text": output},
    )
    assert decision.accepted and decision.output["output_text"] == output


@pytest.mark.parametrize("task", ["excerpt_generation", "meta_description"])
def test_short_text_generation_provider_input_preserves_source_facts(task: str) -> None:
    runtime = _runtime()
    provider_input = runtime.build_provider_input(
        _operation_payload(
            task=task,
            request={
                "source_text": (
                    "A bounded connector maps WordPress AI abilities to a hosted provider."
                ),
                "system_instruction": "Generate a concise excerpt or SEO description.",
                "task_contract": {
                    "task_family": "generation",
                    "constraints": ["single_value", "source_grounded", "no_new_numbers"],
                },
            },
        )
    )

    assert "Use only facts, names, products, organizations, and claims" in provider_input["input"]
    assert "do not introduce concepts" in provider_input["input"].lower()
    assert "Return only the" in provider_input["input"]
    expected_source = "A bounded connector maps WordPress AI abilities to a hosted provider."
    assert provider_input["text"] == expected_source
    assert provider_input["input"].count(expected_source) == 1
    assert "Generate a concise excerpt or SEO description." in provider_input["input"]


@pytest.mark.parametrize(
    "task",
    ["content_translation", "content_classification", "editorial_notes", "slug_generation"],
)
def test_structure_sensitive_connector_tasks_default_to_deterministic_temperature(
    task: str,
) -> None:
    runtime = _runtime()
    provider_input = runtime.build_provider_input(
        _operation_payload(
            task=task,
            request={
                "prompt": "Review this fixed connector sample.",
                "source_text": "Review this fixed connector sample.",
                "task_contract": {
                    "task_family": "analysis" if task == "editorial_notes" else "generation",
                    "constraints": (
                        ["json_object"]
                        if task in {"content_classification", "editorial_notes", "slug_generation"}
                        else []
                    ),
                    "output_schema": {
                        "type": "object",
                        "properties": {"suggestions": {"type": "array"}},
                    }
                    if task in {"content_classification", "editorial_notes"}
                    else {},
                },
            },
        )
    )

    assert provider_input["temperature"] == 0.0


def test_content_translation_provider_input_protects_gutenberg_structure() -> None:
    runtime = _runtime()
    provider_input = runtime.build_provider_input(
        _operation_payload(
            task="content_translation",
            request={
                "source_text": "<!-- wp:paragraph --><p>需要翻译。</p><!-- /wp:paragraph -->",
                "target_language": "en-us",
            },
        )
    )

    assert "copy every block delimiter" in provider_input["input"]
    assert "same number and order of blocks" in provider_input["input"]
    assert provider_input["temperature"] == 0.0


@pytest.mark.parametrize("target_language", ["en-us", "de-de", "ja", "zh-tw", "zh-cn"])
def test_translation_target_language_is_not_overridden_by_chinese_source(
    target_language: str,
) -> None:
    source = '<p>这是一段需要翻译的中文，保留链接和数字 2026。</p>'
    local_instruction = f"Translate into {target_language}. Keep the HTML structure."
    payload = _operation_payload(
        task="content_translation",
        request={
            "source_text": source,
            "target_language": target_language,
            "system_instruction": local_instruction,
        },
    )
    payload["operation_contract"] = validate_wordpress_operation_contract(
        payload["operation_contract"]
    )
    provider_input = _runtime().build_provider_input(payload)
    assert f"WordPress target language: {target_language}." in provider_input["input"]
    assert "Write every human-readable part of the result in Simplified Chinese" not in (
        provider_input["input"]
    )
    assert local_instruction in provider_input["input"]
    assert provider_input["text"] == source
    assert provider_input["metadata"]["target_language"] == target_language


def test_translation_legacy_target_in_local_instruction_is_preserved() -> None:
    provider_input = _runtime().build_provider_input(
        _operation_payload(
            task="content_translation",
            request={
                "source_text": "这段中文要翻译成英文。",
                "system_instruction": "Translate to English.",
            },
        )
    )
    assert "Translate to English." in provider_input["input"]
    assert "Write every human-readable part of the result in Simplified Chinese" not in (
        provider_input["input"]
    )


def test_editorial_notes_provider_input_requires_suggestion_for_objective_issue() -> None:
    runtime = _runtime()
    provider_input = runtime.build_provider_input(
        _operation_payload(
            task="editorial_notes",
            request={
                "prompt": "These sentence are hard to reads.",
                "task_contract": {
                    "task_family": "analysis",
                    "constraints": ["json_object"],
                    "output_schema": {
                        "type": "object",
                        "properties": {"suggestions": {"type": "array"}},
                    },
                },
            },
        )
    )

    assert "an empty suggestions array is invalid" in provider_input["input"]


def test_content_rewrite_provider_input_preserves_scope_and_source_length() -> None:
    runtime = _runtime()
    provider_input = runtime.build_provider_input(
        _operation_payload(
            task="content_rewrite",
            request={
                "source_text": "这是一段需要改写的短内容。",
                "system_instruction": "让表达更加清晰。",
            },
        )
    )

    assert "Return exactly one rewritten version" in provider_input["input"]
    assert "Follow the local Ability's requested length change" in provider_input["input"]
    assert "Do not turn the result into an explanation" in provider_input["input"]
    assert (
        "Preserve the original meaning, facts, names, numbers, links, and structure"
        in provider_input["input"]
    )


@pytest.mark.parametrize("action", ["shorten", "expand", "rephrase"])
def test_rewrite_action_survives_validation_and_controls_length(action: str) -> None:
    payload = _operation_payload(
        task="content_rewrite",
        request={"source_text": "原始选区内容。" * 200, "rewrite_action": action},
    )
    payload["operation_contract"] = validate_wordpress_operation_contract(
        payload["operation_contract"]
    )
    provider_input = _runtime().build_provider_input(payload)
    assert provider_input["metadata"]["rewrite_action"] == action
    assert f"Requested rewrite action: {action}." in provider_input["input"]
    if action == "shorten":
        assert "roughly half" in provider_input["input"]
        assert "Keep the result close to the source length" not in provider_input["input"]
    elif action == "expand":
        assert "1.5 to 2 times" in provider_input["input"]
        assert "Keep the result close to the source length" not in provider_input["input"]
        baseline = _runtime().build_provider_input(
            _operation_payload(
                task="content_rewrite", request={"source_text": "原始选区内容。" * 200}
            )
        )
        assert provider_input["max_tokens"] > baseline["max_tokens"]
    else:
        assert "Keep the result close to the source length" in provider_input["input"]


@pytest.mark.parametrize("action", ["", "invent", None, [], 1])
def test_rewrite_action_rejects_invalid_values(action: object) -> None:
    with pytest.raises(WordPressOperationContractViolation, match="rewrite_action"):
        validate_wordpress_operation_contract(
            _operation_payload(task="content_rewrite", request={"rewrite_action": action})[
                "operation_contract"
            ]
        )


@pytest.mark.parametrize("explicit_budget", [1024, 100000])
def test_expand_preserves_explicit_budget_with_existing_ceiling(explicit_budget: int) -> None:
    provider_input = _runtime().build_provider_input(
        _operation_payload(
            task="content_rewrite",
            request={
                "source_text": "原始内容。" * 200,
                "rewrite_action": "expand",
                "max_tokens": explicit_budget,
            },
        )
    )
    assert provider_input["max_tokens"] == min(explicit_budget, 65536)
    assert provider_input["max_output_tokens"] == provider_input["max_tokens"]


def test_expand_default_budget_cannot_exceed_existing_ceiling() -> None:
    provider_input = _runtime().build_provider_input(
        _operation_payload(
            task="content_rewrite",
            request={"source_text": "文" * 50000, "rewrite_action": "expand"},
        )
    )
    assert provider_input["max_tokens"] == 65536


def test_rewrite_action_cannot_change_other_tasks() -> None:
    with pytest.raises(WordPressOperationContractViolation, match="rewrite_action"):
        validate_wordpress_operation_contract(
            _operation_payload(request={"rewrite_action": "expand"})["operation_contract"]
        )


def test_title_transport_contract_resolves_local_plain_text_instruction() -> None:
    local_instruction = "Output only the title text. Do not wrap it in quotes."
    provider_input = _runtime().build_provider_input(
        _operation_payload(
            request={
                "system_instruction": local_instruction,
                "task_contract": {
                    "task_family": "generation",
                    "output_schema": {
                        "type": "object",
                        "properties": {"title": {"type": "string"}},
                    },
                },
            }
        )
    )
    prompt = provider_input["input"]
    assert local_instruction in prompt
    assert prompt.index("Transport serialization takes precedence") > prompt.index(
        local_instruction
    )
    assert "plain title text requirements apply to the value of `title`" in prompt
    assert provider_input["response_format"]["type"] == "json_schema"


def test_editorial_updates_provider_input_preserves_scope_and_source_length() -> None:
    runtime = _runtime()
    provider_input = runtime.build_provider_input(
        _operation_payload(
            task="editorial_updates",
            request={
                "source_text": "这是一段需要改写的短内容。",
                "system_instruction": "编辑建议：让表达更加清晰。",
            },
        )
    )

    assert "Return only the final revised content" in provider_input["input"]
    assert "Keep the result close to the source length" in provider_input["input"]
    assert "do not expand a short paragraph into an explanation" in provider_input["input"]
    assert "add background, product names, workflow claims" in provider_input["input"]
    assert (
        "Return the revised paragraph itself and retain its substantive words"
        in provider_input["input"]
    )


def test_editorial_updates_rejects_bounded_completion_wording_without_source_facts() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {"output_text": "This paragraph has been updated to provide clarity."},
        input_payload={
            "metadata": {"task": "editorial_updates", "task_constraints": ["single_value"]},
            "text": "This paragraph needs a concise editorial update.",
        },
    )

    assert normalized == {}


def test_editorial_updates_accepts_bounded_revised_paragraph_with_source_facts() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {
            "output_text": (
                "The connector sends a clear suggestion to WordPress, and the editor reviews "
                "it before saving."
            )
        },
        input_payload={
            "metadata": {"task": "editorial_updates", "task_constraints": ["single_value"]},
            "text": (
                "The connector sends a suggestion to WordPress. The editor reviews it "
                "before saving."
            ),
        },
    )

    assert "WordPress" in normalized["output_text"]


def test_editorial_updates_accepts_generic_wording_with_source_facts() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {
            "output_text": (
                "The plugin schedule should be updated quarterly, and the editor reviews "
                "the report before saving."
            )
        },
        input_payload={
            "metadata": {"task": "editorial_updates"},
            "text": (
                "The plugin schedule changes quarterly, and the editor reviews the report "
                "before saving."
            ),
        },
    )

    assert "updated quarterly" in normalized["output_text"]


def test_editorial_updates_rejects_source_without_substantive_tokens() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {"output_text": "A revision improves clarity."},
        input_payload={
            "metadata": {"task": "editorial_updates"},
            "text": "the and of",
        },
    )

    assert normalized == {}


def test_editorial_updates_does_not_ground_on_control_wrapper_content() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {
            "output_text": "The report includes quarterly metrics and editor review.",
        },
        input_payload={
            "metadata": {"task": "editorial_updates"},
            "text": "<notes>The report includes quarterly metrics and editor review.</notes>",
        },
    )

    assert normalized == {}


def test_editorial_updates_grounds_on_all_block_content_sections() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {"output_text": "Quarterly release schedule requires review."},
        input_payload={
            "metadata": {"task": "editorial_updates"},
            "text": (
                "<block-content>The</block-content>"
                "<block-content>Quarterly release schedule requires review.</block-content>"
            ),
        },
    )

    assert normalized["output_text"] == "Quarterly release schedule requires review."


def test_editorial_updates_preserves_legal_user_markup_without_block_wrapper() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {"output_text": "Quarterly release schedule requires review."},
        input_payload={
            "metadata": {"task": "editorial_updates"},
            "text": ("<task-list><li>Quarterly release schedule requires review.</li></task-list>"),
        },
    )

    assert normalized["output_text"] == "Quarterly release schedule requires review."


def test_content_rewrite_extracts_block_content_before_control_wrappers() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {"output_text": "Quarterly release schedule requires review."},
        input_payload={
            "metadata": {"task": "content_rewrite"},
            "text": (
                "<block-content>Quarterly release schedule requires review.</block-content>"
                "<notes>Make the paragraph concise.</notes>"
            ),
        },
    )

    assert normalized["output_text"] == "Quarterly release schedule requires review."


def test_content_rewrite_does_not_reject_common_instruction_word_with_source_facts() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {
            "output_text": "Use WordPress to send a concise suggestion before review.",
        },
        input_payload={
            "metadata": {"task": "content_rewrite"},
            "text": "The connector sends a suggestion to WordPress before review.",
        },
    )

    assert normalized["output_text"] == "Use WordPress to send a concise suggestion before review."


def test_content_rewrite_rejects_chinese_boilerplate_with_only_particle_overlap() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {"output_text": "该段落已完成优化，内容清晰易读。"},
        input_payload={
            "metadata": {"task": "content_rewrite"},
            "text": "这是一个测试。",
        },
    )

    assert normalized == {}


def test_content_rewrite_rejects_generic_summary_without_source_facts() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {
            "output_text": (
                "This condensed paragraph eliminates repetition to produce a clear version "
                "suitable for an article."
            )
        },
        input_payload={
            "metadata": {"task": "content_rewrite"},
            "text": (
                "<block-content>This paragraph repeats the same idea. The same idea is repeated "
                "again for emphasis.</block-content>"
            ),
        },
    )

    assert normalized == {}


def test_content_rewrite_rejects_explanation_from_real_acceptance() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {
            "output_text": (
                "This redundant sentence requires condensation into one concise statement. "
                "To make it read well in print or on screen, we suggest removing unnecessary "
                "repetition that only adds length and confusion to the piece."
            )
        },
        input_payload={
            "metadata": {"task": "content_rewrite"},
            "text": (
                "<block-content>This paragraph repeats the same idea. The same idea is repeated "
                "again for emphasis.</block-content>"
            ),
        },
    )

    assert normalized == {}


def test_editorial_updates_rejects_concise_completion_from_real_acceptance() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {"output_text": "This paragraph has been concisely updated for clarity."},
        input_payload={
            "metadata": {"task": "editorial_updates"},
            "text": "The connector sends a suggestion to WordPress before review.",
        },
    )

    assert normalized == {}


def test_content_rewrite_rejects_replacement_instruction_from_real_acceptance() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {"output_text": "This sentence repeats itself; use a concise replacement instead."},
        input_payload={
            "metadata": {"task": "content_rewrite"},
            "text": "This paragraph repeats the same idea for emphasis.",
        },
    )

    assert normalized == {}


def test_content_rewrite_rejects_generic_revision_without_editable_source_overlap() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {
            "output_text": (
                "This duplicate sentence requires a more concise revision suitable for publication."
            )
        },
        input_payload={
            "metadata": {"task": "content_rewrite"},
            "text": (
                "<content>This fixed paragraph repeats the same idea and needs a shorter, "
                "clearer version for an article.</content>"
            ),
        },
    )

    assert normalized == {}


def test_content_rewrite_rejects_generic_revision_with_only_context_words() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {
            "output_text": (
                "This redundant paragraph requires a concise rewrite to clarify its single "
                "main point within the article."
            )
        },
        input_payload={
            "metadata": {"task": "content_rewrite"},
            "text": (
                "<content>This fixed paragraph repeats the same idea and needs a shorter, "
                "clearer version for an article.</content>"
            ),
        },
    )

    assert normalized == {}


def test_content_rewrite_rejects_condensing_explanation_from_real_acceptance() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {
            "output_text": (
                "This redundant paragraph requires condensing into a concise version "
                "suitable for publication."
            )
        },
        input_payload={
            "metadata": {"task": "content_rewrite"},
            "text": (
                "<content>This fixed paragraph repeats the same idea and needs a shorter, "
                "clearer version for an article.</content>"
            ),
        },
    )

    assert normalized == {}


def test_content_rewrite_rejects_compound_revision_explanation_from_real_acceptance() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {
            "output_text": (
                "This repetitive paragraph requires a more concise and clear revision "
                "for the article."
            )
        },
        input_payload={
            "metadata": {"task": "content_rewrite"},
            "text": (
                "<content>This fixed paragraph repeats the same idea and needs a shorter, "
                "clearer version for an article.</content>"
            ),
        },
    )

    assert normalized == {}


def test_content_rewrite_rejects_condensed_instruction_from_real_acceptance() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {
            "output_text": (
                "This paragraph needs to be condensed into a clear, concise note without "
                "redundancy while retaining its meaning."
            )
        },
        input_payload={
            "metadata": {"task": "content_rewrite"},
            "text": (
                "<content>This fixed paragraph repeats the same idea and needs a shorter, "
                "clearer version for an article.</content>"
            ),
        },
    )

    assert normalized == {}


def test_content_rewrite_rejects_should_be_shortened_instruction_from_real_acceptance() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {
            "output_text": (
                "This redundant paragraph states one idea unnecessarily and should be "
                "shortened to improve clarity in the article."
            )
        },
        input_payload={
            "metadata": {"task": "content_rewrite"},
            "text": (
                "<content>This fixed paragraph repeats the same idea and needs a shorter, "
                "clearer version for an article.</content>"
            ),
        },
    )

    assert normalized == {}


def test_editorial_updates_rejects_reader_facing_summary_from_real_acceptance() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {
            "output_text": (
                "This paragraph offers a clear and concise statement for readers to "
                "understand easily."
            )
        },
        input_payload={
            "metadata": {"task": "editorial_updates"},
            "text": "The connector sends a suggestion to WordPress before review.",
        },
    )

    assert normalized == {}


def test_editorial_updates_rejects_long_reader_facing_completion() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {
            "output_text": (
                "This paragraph provides a concise and clear statement for readers to "
                "understand easily, avoiding unnecessary words while maintaining clarity "
                "throughout every sentence within each line presented here now without "
                "extra details that might distract from what matters most right away."
            )
        },
        input_payload={
            "metadata": {"task": "editorial_updates"},
            "text": (
                "<block-type>core/paragraph</block-type>"
                "<block-content>This paragraph needs a concise editorial update.</block-content>"
                "<notes>Make the paragraph clearer.</notes>"
            ),
        },
    )

    assert normalized == {}


def test_transformation_quality_reason_reports_missing_source_grounding() -> None:
    runtime = _runtime()

    reason = runtime.output_quality_reason(
        input_payload={
            "metadata": {"task": "editorial_updates"},
            "text": "The connector sends a suggestion to WordPress before review.",
        },
        provider_output={
            "output_text": "This paragraph has been revised for clarity.",
        },
    )

    assert reason == "output_not_grounded"


def test_editorial_updates_rejects_unbounded_expansion() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {"output_text": "This paragraph is clear. " * 40},
        input_payload={
            "metadata": {"task": "editorial_updates"},
            "text": "This paragraph needs a concise editorial update.",
        },
    )

    assert normalized == {}


def test_editorial_updates_accepts_bounded_revised_paragraph() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {"output_text": "This paragraph now offers a concise editorial update."},
        input_payload={
            "metadata": {"task": "editorial_updates"},
            "text": "This paragraph needs a concise editorial update.",
        },
    )

    assert normalized["output_text"] == "This paragraph now offers a concise editorial update."


def test_alt_text_provider_input_builds_transient_vision_shapes_from_artifact() -> None:
    runtime = _runtime()
    source_artifact = LoadedArtifactInput(
        artifact_id="art_0123456789abcdef0123456789abcdef",
        content_type="image/png",
        byte_size=11,
        content_bytes=b"image-bytes",
    )
    provider_input = runtime.build_provider_input(
        _operation_payload(
            task="alt_text_suggest",
            request={
                "prompt": "描述主要视觉内容",
                "source_artifact_id": source_artifact.artifact_id,
                "filename": "image.jpg",
                "max_tokens": 96,
            },
        ),
        source_artifact=source_artifact,
    )

    responses_content = provider_input["input"][0]["content"]
    chat_content = provider_input["messages"][0]["content"]
    assert responses_content[-1] == {
        "type": "input_image",
        "image_url": "data:image/png;base64,aW1hZ2UtYnl0ZXM=",
    }
    assert chat_content[-1] == {
        "type": "image_url",
        "image_url": {"url": "data:image/png;base64,aW1hZ2UtYnl0ZXM="},
    }
    assert provider_input["max_tokens"] == 1536
    assert provider_input["temperature"] == 0.0
    assert "image-bytes" not in repr(source_artifact)


def test_image_editing_provider_input_keeps_reference_pixels_transient() -> None:
    runtime = _runtime()
    source_artifact = LoadedArtifactInput(
        artifact_id="art_0123456789abcdef0123456789abcdef",
        content_type="image/png",
        byte_size=11,
        content_bytes=b"image-bytes",
    )

    provider_input = runtime.build_provider_input(
        _operation_payload(
            task="image_editing",
            request={
                "source_artifact_id": source_artifact.artifact_id,
                "prompt": "  Remove the background and keep the subject.  ",
            },
        ),
        source_artifact=source_artifact,
    )

    assert provider_input["prompt"] == "Remove the background and keep the subject."
    assert provider_input["image_bytes"] == b"image-bytes"
    assert provider_input["image_mime_type"] == "image/png"
    assert provider_input["image_filename"] == source_artifact.artifact_id + ".source"
    assert provider_input["metadata"] == {
        "source_surface": "wordpress_ai_connector",
        "task": "image_editing",
        "source_artifact_id": source_artifact.artifact_id,
        "suggestion_only": True,
    }
    assert "image-bytes" not in repr(source_artifact)


def test_image_editing_contract_normalizes_and_rejects_inline_media() -> None:
    normalized = validate_wordpress_operation_contract(
        {
            "contract_version": "wordpress_operation.v1",
            "task": "image_editing",
            "request": {
                "source_artifact_id": "art_0123456789abcdef0123456789abcdef",
                "prompt": "  Make the sky warmer.  ",
            },
        }
    )
    assert normalized["request"] == {
        "source_artifact_id": "art_0123456789abcdef0123456789abcdef",
        "prompt": "Make the sky warmer.",
    }

    invalid_requests = [
        {},
        {"source_artifact_id": "art_0123456789abcdef0123456789abcdef"},
        {
            "source_artifact_id": "art_0123456789abcdef0123456789abcdef",
            "prompt": "x" * 4001,
        },
        {
            "source_artifact_id": "art_0123456789abcdef0123456789abcdef",
            "prompt": "Edit this.",
            "image_url": "https://example.test/private.png",
        },
        {
            "source_artifact_id": "art_0123456789abcdef0123456789abcdef",
            "prompt": "data:image/png;base64,aW1hZ2U=",
        },
    ]
    expected_codes = [
        "wordpress_operation.image_editing_source_artifact_id_invalid",
        "wordpress_operation.image_editing_prompt_required",
        "wordpress_operation.image_editing_prompt_too_large",
        "wordpress_operation.image_editing_fields_forbidden",
        "wordpress_operation.image_editing_inline_media_forbidden",
    ]
    for request, expected_code in zip(invalid_requests, expected_codes, strict=True):
        with pytest.raises(WordPressOperationContractViolation) as error:
            validate_wordpress_operation_contract(
                {
                    "contract_version": "wordpress_operation.v1",
                    "task": "image_editing",
                    "request": request,
                }
            )
        assert error.value.error_code == expected_code


def test_alt_text_contract_normalizes_values_without_materializing_omissions() -> None:
    normalized = validate_wordpress_operation_contract(
        {
            "contract_version": "wordpress_operation.v1",
            "task": "alt_text_suggest",
            "request": {
                "source_artifact_id": "art_0123456789abcdef0123456789abcdef",
                "prompt": "  Generate useful alt text.  ",
                "filename": "  blue-mug.jpg  ",
                "existing_alt": "   ",
                "locale": "  en_US  ",
                "max_tokens": 96,
            },
        }
    )

    assert normalized["request"] == {
        "source_artifact_id": "art_0123456789abcdef0123456789abcdef",
        "prompt": "Generate useful alt text.",
        "filename": "blue-mug.jpg",
        "existing_alt": "",
        "locale": "en_US",
        "max_tokens": 96,
    }
    assert "title" not in normalized["request"]
    assert "existing_caption" not in normalized["request"]


@pytest.mark.parametrize(
    ("field_name", "field_value", "expected_error"),
    [
        ("prompt", "   ", "wordpress_operation.alt_text_prompt_invalid"),
        (
            "prompt",
            ("word " * 101).strip(),
            "wordpress_operation.alt_text_prompt_too_large",
        ),
        (
            "filename",
            ("x " * 81).strip(),
            "wordpress_operation.alt_text_request_value_too_large",
        ),
        (
            "existing_caption",
            ("x " * 121).strip(),
            "wordpress_operation.alt_text_request_value_too_large",
        ),
        (
            "locale",
            ("x " * 17).strip(),
            "wordpress_operation.alt_text_request_value_too_large",
        ),
        ("max_tokens", 0, "wordpress_operation.alt_text_max_tokens_invalid"),
        ("max_tokens", 97, "wordpress_operation.alt_text_max_tokens_invalid"),
    ],
)
def test_alt_text_contract_rejects_values_outside_strict_bounds(
    field_name: str,
    field_value: Any,
    expected_error: str,
) -> None:
    request: dict[str, Any] = {
        "source_artifact_id": "art_0123456789abcdef0123456789abcdef",
        "prompt": "Generate useful alt text.",
        field_name: field_value,
    }

    with pytest.raises(WordPressOperationContractViolation) as error:
        validate_wordpress_operation_contract(
            {
                "contract_version": "wordpress_operation.v1",
                "task": "alt_text_suggest",
                "request": request,
            }
        )

    assert error.value.error_code == expected_error


@pytest.mark.parametrize(
    "extra_request",
    [
        {"Image_URL": "https://example.test/image.png"},
        {"Mime-Type": "image/png"},
        {"Storage-Key": "obj_private"},
        {"Raw-Bytes": "private"},
        {"Source-Artifact-ID": "art_abcdefabcdefabcdefabcdefabcdefab"},
        {"unknown_field": "private"},
    ],
)
def test_alt_text_contract_rejects_legacy_alias_and_unknown_fields(
    extra_request: dict[str, Any],
) -> None:
    request = {
        "source_artifact_id": "art_0123456789abcdef0123456789abcdef",
        "prompt": "Generate alt text.",
        **extra_request,
    }

    with pytest.raises(WordPressOperationContractViolation) as error:
        validate_wordpress_operation_contract(
            {
                "contract_version": "wordpress_operation.v1",
                "task": "alt_text_suggest",
                "request": request,
            }
        )

    assert error.value.error_code == ("wordpress_operation.alt_text_request_fields_forbidden")


def test_alt_text_contract_accepts_ability_schema_projection() -> None:
    input_schema = {"type": "object", "properties": {"attachment_id": {"type": "integer"}}}
    output_schema = {
        "type": "object",
        "properties": {
            "alt_text": {"type": "string"},
            "is_decorative": {"type": "boolean"},
        },
    }
    canonical = json.dumps(
        {"input_schema": input_schema, "output_schema": output_schema},
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).replace("/", "\\/")
    request = {
        "source_artifact_id": "art_0123456789abcdef0123456789abcdef",
        "prompt": "Generate alt text.",
        "task_contract": {
            "contract_version": "ai_task_contract.v1",
            "ability_name": "ai/alt-text-generation",
            "task": "alt_text_suggest",
            "task_family": "generation",
            "context_requirements": [],
            "constraints": ["single_value", "source_grounded"],
            "input_schema": input_schema,
            "output_schema": output_schema,
            "schema_hash": "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            "write_posture": "suggestion_only",
        },
    }
    normalized = validate_wordpress_operation_contract(
        {
            "contract_version": "wordpress_operation.v1",
            "task": "alt_text_suggest",
            "request": request,
        }
    )
    assert normalized["request"]["task_contract"]["schema_hash"].startswith("sha256:")


@pytest.mark.parametrize(
    "inline_value",
    [
        "DaTa : ImAgE / PnG ; BaSe64 , cHJpdmF0ZQ==",
        "b64-json = cHJpdmF0ZQ==",
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB",
        "A" * 128,
    ],
)
def test_alt_text_contract_recursively_rejects_obfuscated_inline_media(
    inline_value: str,
) -> None:
    with pytest.raises(WordPressOperationContractViolation) as error:
        validate_wordpress_operation_contract(
            {
                "contract_version": "wordpress_operation.v1",
                "task": "alt_text_suggest",
                "request": {
                    "source_artifact_id": "art_0123456789abcdef0123456789abcdef",
                    "prompt": {"nested": inline_value},
                },
            }
        )

    assert error.value.error_code == ("wordpress_operation.alt_text_inline_media_forbidden")


def test_alt_text_provider_output_is_strict_text_only_projection() -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {
            "output_text": "**Blue mug on a white table**",
            "model_id": "gpt-vision-test",
            "messages": [{"role": "assistant", "content": "raw"}],
            "usage": {"nested": {"private": "raw"}},
            "output": {"private": "raw"},
        },
        input_payload={"metadata": {"task": "alt_text_suggest"}},
    )

    assert normalized == {"output_text": "Blue mug on a white table"}


@pytest.mark.parametrize(
    "output_text",
    [
        "data : image / png ; base64 , c2Vuc2l0aXZlLXByb3ZpZGVyLWVjaG8=",
        "b64_json: c2Vuc2l0aXZlLXByb3ZpZGVyLWVjaG8=",
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB",
        "iVBO Rw0K GgoA AAAN SUhE UgAA AAEA A AAB",
        "A" * 128,
    ],
)
def test_alt_text_provider_output_rejects_inline_media_echo(output_text: str) -> None:
    runtime = _runtime()

    normalized = runtime.normalize_provider_output(
        {
            "output_text": output_text,
            "model_id": "gpt-vision-test",
        },
        input_payload={"metadata": {"task": "alt_text_suggest"}},
    )

    assert normalized == {}


def test_registered_task_provider_input_projects_profile_metadata() -> None:
    runtime = _runtime()
    provider_input = runtime.build_provider_input(
        _operation_payload(
            task="article_headline",
            request={
                "prompt": "Write one accurate headline for this article.",
                "task_contract": {
                    "contract_version": "ai_task_contract.v1",
                    "ability_name": "example/article-headline",
                    "task": "article_headline",
                    "task_family": "generation",
                    "context_requirements": ["current_content", "site_style_profile"],
                    "constraints": [
                        "single_value",
                        "source_grounded",
                        "no_new_numbers",
                    ],
                    "output_schema": {"type": "string"},
                    "write_posture": "suggestion_only",
                },
            },
        )
    )

    assert provider_input["metadata"] == {
        "source_surface": "wordpress_ai_connector",
        "task": "article_headline",
        "ability_name": "example/article-headline",
        "task_family": "generation",
        "task_constraints": ["no_new_numbers", "single_value", "source_grounded"],
        "suggestion_only": True,
    }
    assert "Generate the requested value" in provider_input["input"]
    assert "Do not introduce a number" in provider_input["input"]
    assert provider_input["max_tokens"] == 160


@pytest.mark.parametrize(
    ("task", "provider_text", "accepted", "quality_evidence"),
    [
        ("content_summary", "OneBlog 主题部署方法。", True, {}),
        ("content_summary", "", False, {"output_quality_reason": "empty_output_text"}),
        ("title_generation", "现有标题", False, {"output_quality_reason": "title_unchanged"}),
        (
            "title_generation",
            "OneBlog Typecho Theme Deployment Guide 部署指南",
            True,
            {"title_quality_reasons": ["title_mixed_language"]},
        ),
    ],
)
def test_operation_output_decision_preserves_blocking_and_review_only_evidence(
    task: str,
    provider_text: str,
    accepted: bool,
    quality_evidence: dict[str, object],
) -> None:
    input_payload = {
        "metadata": {"task": task, "existing_title": "现有标题"},
        "text": "这篇文章介绍 OneBlog Typecho 主题的部署方法。",
    }
    provider_output = {"output_text": provider_text}
    original_input = json.dumps(input_payload, ensure_ascii=False)
    original_output = dict(provider_output)

    decision = _runtime().prepare_provider_output(
        input_payload=input_payload,
        provider_output=provider_output,
    )

    assert decision.accepted is accepted
    assert decision.usage_context == quality_evidence
    assert decision.error_code == ("" if accepted else "provider.output_quality_rejected")
    if accepted:
        assert decision.error_message == ""
        assert decision.output["output_text"] == provider_text
    else:
        assert decision.error_message == (
            "provider returned the existing title instead of a new suggestion"
            if task == "title_generation"
            else "provider returned no usable WordPress AI connector text"
        )
    assert json.dumps(input_payload, ensure_ascii=False) == original_input
    assert provider_output == original_output


def test_operation_output_decision_ignores_grounding_supplied_in_provider_input() -> None:
    # Only the service's separate Cloud-owned snapshot may supply grounding.
    decision = _runtime().prepare_provider_output(
        input_payload={
            "metadata": {"task": "content_summary"},
            "text": "OneBlog 主题部署方法。",
            "_grounded_context": {"untrusted": True},
        },
        provider_output={"output_text": "OneBlog 主题部署方法。"},
    )

    assert decision.accepted
    assert decision.output["output_text"] == "OneBlog 主题部署方法。"
    assert decision.usage_context == {}


def test_provider_output_normalizes_title_summary_and_classification() -> None:
    runtime = _runtime()

    title = runtime.normalize_provider_output(
        {"output_text": "# 云端连接器重构\n\n摘要：不应进入标题"},
        input_payload={"metadata": {"task": "title_generation"}, "text": "当前文章内容"},
    )
    summary_source = "这篇文章说明云端运行时如何为编辑器提供可靠且可审阅的内容建议。"
    summary = runtime.normalize_provider_output(
        {"output_text": "标题建议\n1. 云端连接器\n2. 编辑器助手"},
        input_payload={"metadata": {"task": "content_summary"}, "text": summary_source},
    )
    rewrite = runtime.normalize_provider_output(
        {"output_text": "建议改写为：\n\n**这段文字现在更加清晰。**\n\n说明：已完成"},
        input_payload={
            "metadata": {"task": "content_rewrite"},
            "text": "<block-content>这段文字需要改写得更加清晰。</block-content>",
        },
    )
    classification = runtime.normalize_provider_output(
        {
            "output_text": json.dumps(
                {
                    "suggestions": [
                        {"term": "WordPress", "confidence": 2, "is_new": False},
                        {"term": "Cloud Runtime", "confidence": 0.4},
                    ]
                }
            )
        },
        input_payload={"metadata": {"task": "content_classification"}, "text": ""},
    )

    assert title["output_text"] == "云端连接器重构"
    assert summary["output_text"] == summary_source
    assert rewrite["output_text"] == "这段文字现在更加清晰。"
    assert json.loads(classification["output_text"]) == {
        "suggestions": [
            {"term": "WordPress", "confidence": 1.0, "is_new": False},
            {"term": "Cloud Runtime", "confidence": 0.4, "is_new": True},
        ]
    }


def test_excerpt_replaces_unknown_source_boilerplate_with_source_sentence() -> None:
    runtime = _runtime()
    source = "A short article about reliable WordPress AI provider contracts."

    normalized = runtime.normalize_provider_output(
        {
            "output_text": (
                "The content provided is merely a description of an unknown source and "
                "contains no specific facts."
            )
        },
        input_payload={
            "metadata": {"task": "excerpt_generation"},
            "text": source,
        },
    )

    assert normalized["output_text"] == source


def test_title_schema_rejects_plain_text_from_compatible_gateway() -> None:
    runtime = _runtime()
    title_schema = {
        "type": "object",
        "properties": {"title": {"type": "string"}},
    }

    normalized = runtime.normalize_provider_output(
        {"output_text": "Hosted Runtime Connector Verified"},
        input_payload={
            "metadata": {
                "task": "title_generation",
                "ability_output_schema": title_schema,
            },
            "text": "Verify the hosted runtime connector.",
        },
    )

    assert normalized == {}


@pytest.mark.parametrize(
    ("output_text", "accepted"),
    [
        ("Review AI suggestions before saving", False),
        ('"Review AI suggestions before saving"', False),
        ('{"title":"Review AI suggestions before saving"}', True),
    ],
)
def test_title_output_decision_uses_composed_ability_metadata(
    output_text: str, accepted: bool
) -> None:
    runtime = _runtime()
    payload = _operation_payload(
        request={
            "source_text": "Authors review AI suggestions before saving changes to the site.",
            "task_contract": {
                "contract_version": "ai_task_contract.v1",
                "ability_name": "ai/title-generation",
                "task": "title_generation",
                "task_family": "generation",
                "constraints": ["single_value", "source_grounded", "no_new_numbers"],
                "output_schema": {
                    "type": "object",
                    "properties": {"title": {"type": "string"}},
                },
                "write_posture": "suggestion_only",
            },
        },
    )
    provider_input = runtime.build_provider_input(payload)
    decision = runtime.prepare_provider_output(
        input_payload=provider_input, provider_output={"output_text": output_text}
    )

    assert decision.accepted is accepted
    if accepted:
        assert decision.output["output_text"] == "Review AI suggestions before saving"
    else:
        assert decision.output == {}
        assert decision.error_code == "provider.output_quality_rejected"
        assert str(decision.usage_context["output_quality_reason"]).startswith("title_schema_")


def test_title_generation_rejects_an_existing_scene_heading() -> None:
    runtime = _runtime()
    source = "# OneBlog - Typecho文字博客主题\n\n这是文章正文。"
    provider_input = runtime.build_provider_input(
        _operation_payload(task="title_generation", request={"source_text": source})
    )

    assert runtime.is_empty_text_output(
        input_payload=provider_input,
        provider_output={"output_text": "OneBlog - Typecho文字博客主题"},
    )
    assert (
        runtime.output_quality_reason(
            input_payload=provider_input,
            provider_output={"output_text": "OneBlog - Typecho文字博客主题"},
        )
        == "title_unchanged"
    )


def test_title_generation_uses_existing_title_context_for_prompt_and_guard() -> None:
    runtime = _runtime()
    provider_input = runtime.build_provider_input(
        _operation_payload(
            task="title_generation",
            request={
                "source_text": "这是文章正文。",
                "existing_title": "OneBlog - Typecho文字博客主题",
            },
        )
    )

    assert "Existing WordPress title: OneBlog - Typecho文字博客主题" in provider_input["input"]
    assert provider_input["metadata"]["existing_title"] == "OneBlog - Typecho文字博客主题"
    assert runtime.is_empty_text_output(
        input_payload=provider_input,
        provider_output={"output_text": "OneBlog - Typecho文字博客主题"},
    )
    empty_source_payload = dict(provider_input)
    empty_source_payload["text"] = ""
    assert runtime.is_empty_text_output(
        input_payload=empty_source_payload,
        provider_output={"output_text": "OneBlog - Typecho文字博客主题"},
    )


def test_title_generation_prompt_retains_source_identifiers_and_qualifiers() -> None:
    runtime = _runtime()
    source = (
        "<content>2026年11月，NPCINK_ACCEPTANCE_PHASE1_20261126 的标题观察"
        "（仅用于本机，不能外推到生产）。</content>"
    )
    existing = (
        "2026年11月本地验收：NPCINK_ACCEPTANCE_PHASE1_20261126 的标题与摘要观察"
        "（仅用于本机，不能外推到生产）"
    )
    provider_input = runtime.build_provider_input(
        _operation_payload(
            task="title_generation",
            request={"source_text": source, "existing_title": existing},
        )
    )
    prompt = provider_input["input"]
    assert "Do not copy or return the exact wording" in prompt
    assert "meaningfully different alternative" in prompt
    assert "do not invent names, versions, dates, or numbers absent" in prompt
    assert "under 80 characters" in prompt
    assert "prefer no more than 36 characters" in prompt
    assert "normally use no more than 36 characters" not in prompt
    assert "must not cause you to drop identifiers" in prompt
    assert "retain those facts in the new title" in prompt
    assert "not omitting salient source facts" in prompt
    assert "not dropping identifiers, dates, numbers, or qualifiers" in prompt
    # Generation from content, not a rewrite of the current title.
    assert "rewrite the existing title" not in prompt.lower()
    assert "copy the existing title" not in prompt.lower()


def test_title_generation_schema_prompt_retains_source_facts() -> None:
    runtime = _runtime()
    provider_input = runtime.build_provider_input(
        _operation_payload(
            task="title_generation",
            request={
                "source_text": (
                    "<content>NPCINK_ACCEPTANCE_PHASE1_20261126 于 2026年11月验收，"
                    "仅用于本机。</content>"
                ),
                "existing_title": "旧标题",
                "task_contract": {
                    "contract_version": "ai_task_contract.v1",
                    "ability_name": "ai/title-generation",
                    "task": "title_generation",
                    "task_family": "generation",
                    "context_requirements": ["current_content"],
                    "constraints": ["single_value", "source_grounded", "json_object"],
                    "output_schema": {
                        "type": "object",
                        "properties": {"title": {"type": "string"}},
                    },
                    "write_posture": "suggestion_only",
                },
            },
        )
    )
    prompt = provider_input["input"]
    assert "must not cause you to drop identifiers" in prompt
    assert "retain those facts in the new title" in prompt
    assert "Return one strict JSON object with exactly one string field named `title`" in prompt
    assert "prefer no more than 36 characters" in prompt
    assert "not dropping identifiers, dates, numbers, or qualifiers" in prompt


def test_title_generation_normalize_keeps_identifier_date_and_qualifier() -> None:
    runtime = _runtime()
    source = (
        "2026年11月本地验收：NPCINK_ACCEPTANCE_PHASE1_20261126 的标题观察"
        "（仅用于本机，不能外推到生产）。"
    )
    generated = (
        "NPCINK_ACCEPTANCE_PHASE1_20261126：2026年11月本机标题验收（不能外推到生产）"
    )
    normalized = runtime._normalize_plain_text_output(
        generated,
        limit=80,
        strip_explanation=True,
        source_text=source,
        task="title_generation",
    )
    assert "NPCINK_ACCEPTANCE_PHASE1_20261126" in normalized
    assert "2026年11月" in normalized
    assert "不能外推到生产" in normalized
    reasons = runtime.title_quality_reasons(
        input_payload={"metadata": {"task": "title_generation"}, "text": source},
        provider_output={"output_text": generated},
    )
    assert "title_length_exceeded" not in reasons
    assert "title_unsupported_claim" not in reasons
    assert "title_unchanged" not in reasons
    assert runtime.blocking_title_quality_reasons(reasons) == ()


@pytest.mark.parametrize(
    ("provider_text", "expected_reason"),
    [
        (
            "这是一个用于验证标题长度边界的文章标题，包含了非常多的补充说明和无关的扩展信息。" * 3,
            "title_length_exceeded",
        ),
        ("云端标题！！？？", "title_repeated_punctuation"),
        ("OneBlog 主题 V9.9 部署指南", "title_unsupported_claim"),
        ("标题建议", "title_vague"),
    ],
)
def test_title_generation_reports_deterministic_quality_reasons(
    provider_text: str,
    expected_reason: str,
) -> None:
    runtime = _runtime()
    input_payload = {
        "metadata": {"task": "title_generation"},
        "text": "这篇文章介绍 OneBlog Typecho 主题的部署方法。",
    }

    assert (
        runtime.title_quality_reasons(
            input_payload=input_payload,
            provider_output={"output_text": provider_text},
        )[0]
        == expected_reason
    )
    assert runtime.is_empty_text_output(
        input_payload=input_payload,
        provider_output={"output_text": provider_text},
    )
    assert (
        runtime.output_quality_reason(
            input_payload=input_payload,
            provider_output={"output_text": provider_text},
        )
        == expected_reason
    )


def test_title_generation_keeps_mixed_language_as_review_evidence() -> None:
    runtime = _runtime()
    input_payload = {
        "metadata": {"task": "title_generation"},
        "text": "这篇文章介绍 OneBlog Typecho 主题的部署方法。",
    }
    provider_output = {"output_text": "OneBlog Typecho Theme Deployment Guide 部署指南"}

    assert runtime.title_quality_reasons(
        input_payload=input_payload,
        provider_output=provider_output,
    ) == ("title_mixed_language",)
    assert not runtime.is_empty_text_output(
        input_payload=input_payload,
        provider_output=provider_output,
    )


@pytest.mark.parametrize(
    ("source_text", "title"),
    [
        # A candidate may normalize a version the source states more coarsely.
        ("插件要求 Python 3.5 及以上版本。", "Python 3.5.0 环境配置指南"),
        # Years that appear only inside tag attributes still ground the claim.
        ('<img src="report.png" alt="2024 年度报告封面">', "2024 年度报告要点"),
        # CJK spans tolerate re-spacing between candidate and source.
        ("本次更新引入了若干新特性与修复。", "【新 特性】一文看懂本次更新"),
        # Version prefix with a v- decoration in the source.
        ("WordPress v6.5 is now available.", "Upgrading to WordPress 6.5"),
    ],
)
def test_title_generation_accepts_grounded_claim_variants(
    source_text: str,
    title: str,
) -> None:
    runtime = _runtime()
    input_payload = {"metadata": {"task": "title_generation"}, "text": source_text}

    reasons = runtime.title_quality_reasons(
        input_payload=input_payload,
        provider_output={"output_text": title},
    )
    assert "title_unsupported_claim" not in reasons


def test_title_generation_still_rejects_invented_claims() -> None:
    runtime = _runtime()
    input_payload = {
        "metadata": {"task": "title_generation"},
        "text": "这篇笔记记录了本地开发环境的搭建过程。",
    }

    reasons = runtime.title_quality_reasons(
        input_payload=input_payload,
        provider_output={"output_text": "本地开发环境搭建指南（2024 版）"},
    )
    assert "title_unsupported_claim" in reasons


@pytest.mark.parametrize(
    "provider_text",
    [
        "审核说明中使用建议改写为：作为标签示例。正文必须保持完整。",
        "建议改写为一种更可靠的审阅流程，并保留全部操作要求。",
    ],
)
def test_content_rewrite_preserves_non_wrapper_suggestion_phrases(
    provider_text: str,
) -> None:
    runtime = _runtime()

    result = runtime.normalize_provider_output(
        {"output_text": provider_text},
        input_payload={
            "metadata": {"task": "content_rewrite"},
            "text": "<block-content>原始正文需要完整保留语义。</block-content>",
        },
    )

    assert result["output_text"] == provider_text


def test_content_rewrite_preserves_underscored_identifiers() -> None:
    runtime = _runtime()
    source = (
        "NPCINK_ACCEPTANCE_PHASE1_20261126 连接检查通过，只说明连接层面的检查结果。"
        "它不能保证每个任务都能运行，也不承诺 AI 自动保证事实正确。"
        "本轮观察里的示例数字是 3 段正文、1 处选中改写。"
    )
    # Provider kept the identifier and paraphrased the rest. The former
    # markdown wipe would have saved NPCINKACCEPTANCEPHASE120261126.
    paraphrased = (
        "NPCINK_ACCEPTANCE_PHASE1_20261126 连接检查已通过，这仅代表连接层面的检查结果，"
        "并不意味着每个任务都能运行，也不承诺 AI 会自动确保事实准确。"
        "本轮观察中的示例数字为 3 段正文、1 处选中改写。"
    )

    result = runtime.normalize_provider_output(
        {"output_text": paraphrased},
        input_payload={
            "metadata": {"task": "content_rewrite", "rewrite_action": "rephrase"},
            "text": f"<block-content>{source}</block-content>",
        },
    )

    assert result["output_text"] == paraphrased
    assert "NPCINK_ACCEPTANCE_PHASE1_20261126" in result["output_text"]
    assert "NPCINKACCEPTANCEPHASE120261126" not in result["output_text"]


def test_strip_markdown_unwraps_markers_but_keeps_identifier_underscores() -> None:
    runtime = _runtime()

    assert runtime._strip_markdown(
        "**这段文字现在更加清晰。**"
    ) == "这段文字现在更加清晰。"
    assert runtime._strip_markdown(
        "`NPCINK_ACCEPTANCE_PHASE1_20261126` 连接检查已通过。"
    ) == "NPCINK_ACCEPTANCE_PHASE1_20261126 连接检查已通过。"
    assert runtime._strip_markdown(
        "_hello_ NPCINK_ACCEPTANCE_PHASE1_20261126 and __init__."
    ) == "hello NPCINK_ACCEPTANCE_PHASE1_20261126 and __init__."
    assert runtime._strip_markdown(
        "_Use_ `_private_` and `__init__`."
    ) == "Use _private_ and __init__."
    assert runtime._strip_markdown(
        "```text\nNPCINK_ACCEPTANCE_PHASE1_20261126 passed\n```"
    ) == "NPCINK_ACCEPTANCE_PHASE1_20261126 passed"


def test_content_rewrite_output_preserves_long_selection_within_source_limit() -> None:
    runtime = _runtime()
    source_text = "<block-content>" + ("原始选中文本需要清晰改写。" * 120) + "</block-content>"
    rewritten_text = "改写后的长选区保持完整、清晰且可供本地审阅。" * 80

    assert 320 < len(rewritten_text) < WP_AI_CONNECTOR_MAX_SOURCE_TEXT_CHARS

    result = runtime.normalize_provider_output(
        {"output_text": rewritten_text},
        input_payload={
            "metadata": {"task": "content_rewrite"},
            "text": source_text,
        },
    )

    assert result["output_text"] == rewritten_text


def test_content_rewrite_output_remains_bounded_by_output_contract() -> None:
    runtime = _runtime()
    rewritten_text = "边界内的改写句子呀。" * 8_000

    result = runtime.normalize_provider_output(
        {"output_text": rewritten_text},
        input_payload={
            "metadata": {"task": "content_rewrite"},
            "text": "<block-content>原始选中文本。</block-content>",
        },
    )

    assert result == {}
    decision = runtime.prepare_provider_output(
        input_payload={"metadata": {"task": "content_rewrite"}, "text": "原始选区"},
        provider_output={"output_text": rewritten_text},
    )
    assert not decision.accepted
    assert decision.error_code == "provider.output_too_large"
    assert decision.output == {}
    # Every accepted provider text shape must be checked before normalization
    # can clip it into an apparently successful transformation.
    for output in (
        {"text": rewritten_text},
        {"content": rewritten_text},
        {"choices": [{"text": rewritten_text}]},
        {"choices": [{"message": {"content": rewritten_text}}]},
    ):
        payload = {"metadata": {"task": "content_rewrite"}, "text": "原始选区"}
        assert runtime.normalize_provider_output(output, input_payload=payload) == {}
        assert runtime.prepare_provider_output(
            input_payload=payload, provider_output=output,
        ).error_code == "provider.output_too_large"


def test_empty_text_output_judgement_is_task_bounded() -> None:
    runtime = _runtime()
    title_input = {"metadata": {"task": "title_generation"}}

    assert runtime.is_empty_text_output(
        input_payload=title_input,
        provider_output={"output_text": ""},
    )
    assert runtime.is_empty_text_output(
        input_payload=title_input,
        provider_output={
            "output_text": "partial title",
            "response_status": "incomplete",
        },
    )
    assert runtime.is_empty_text_output(
        input_payload=title_input,
        provider_output={"output_text": "The user wants a title in JSON. Content is English."},
    )
    assert runtime.is_empty_text_output(
        input_payload=title_input,
        provider_output={"output_text": "《未闭合的标题"},
    )
    assert runtime.is_empty_text_output(
        input_payload=title_input,
        provider_output={
            "output_text": "Short title",
            "usage": {"completion_tokens_details": {"reasoning_tokens": 128}},
        },
    )
    assert not runtime.is_empty_text_output(
        input_payload=title_input,
        provider_output={
            "output_text": "小团队如何验证人工智能写作能力",
            "usage": {"completion_tokens_details": {"reasoning_tokens": 128}},
        },
    )
    assert not runtime.is_empty_text_output(
        input_payload={"metadata": {"task": "comment_moderation"}},
        provider_output={},
    )


def test_output_quality_reason_identifies_provider_reasoning_leak() -> None:
    runtime = _runtime()

    assert (
        runtime.output_quality_reason(
            input_payload={"metadata": {"task": "content_summary"}},
            provider_output={
                "output_text": "We need answer only summary. Need follow constraints."
            },
        )
        == "provider_reasoning_leak"
    )


@pytest.mark.parametrize(
    ("provider_text", "expected_reason"),
    [
        (
            "I cannot complete this request. Per my instructions, I must refuse.",
            "translation_refusal_leak",
        ),
        (
            "我无法完成这个请求。",
            "translation_refusal_leak",
        ),
        (
            "<p>Translated paragraph</p>",
            "translation_structure_drift",
        ),
        (
            "<p>Translated paragraph</p>\n未翻译的中文段落。" * 12,
            "translation_untranslated_source",
        ),
    ],
)
def test_translation_quality_gate_rejects_unsafe_output(
    provider_text: str,
    expected_reason: str,
) -> None:
    runtime = _runtime()
    source_text = (
        "<content><p>这是一个需要完整翻译的中文段落，包含来源链接。"
        '<a href="https://example.test/docs">文档</a></p></content>'
    )
    if expected_reason == "translation_structure_drift":
        source_text = "<content><p>Translate this structured paragraph.</p></content>"
        provider_text = "Translated paragraph"
    if expected_reason == "translation_untranslated_source":
        source_text = "中文内容需要完整翻译。" * 40
        provider_text = "中文内容需要完整翻译。" * 30

    input_payload = {
        "metadata": {"task": "content_translation", "target_language": "en-us"},
        "text": source_text,
    }
    provider_output = {"output_text": provider_text}

    assert runtime.is_empty_text_output(
        input_payload=input_payload,
        provider_output=provider_output,
    )
    assert (
        runtime.output_quality_reason(
            input_payload=input_payload,
            provider_output=provider_output,
        )
        == expected_reason
    )


def test_translation_quality_gate_rejects_length_inflation() -> None:
    runtime = _runtime()
    source_text = "A concise source paragraph with a stable meaning. " * 8
    provider_output = {"output_text": "A translated paragraph with added noise. " * 24}
    input_payload = {
        "metadata": {"task": "content_translation", "target_language": "en-us"},
        "text": source_text,
    }

    assert (
        runtime.output_quality_reason(
            input_payload=input_payload,
            provider_output=provider_output,
        )
        == "translation_length_inflation"
    )


@pytest.mark.parametrize("target_language", ["en-us", "de-de"])
def test_translation_allows_alphabetic_expansion_of_chinese(
    target_language: str,
) -> None:
    source = "作者审阅建议后点击插入，这只修改草稿。保存文章是另一项操作，必须确认保存成功。" * 6
    translated = {
        "en-us": (
            "The author reviews the suggestion and clicks Insert, which changes only the draft. "
            "Saving the post is a separate action, and its success must be confirmed. "
        ),
        "de-de": (
            "Der Autor prüft den Vorschlag und klickt auf Einfügen. Dadurch wird nur der Entwurf "
            "geändert. Das Speichern des Beitrags ist ein eigener Schritt "
            "und muss bestätigt werden. "
        ),
    }[target_language] * 6
    assert len(source) >= 200
    assert len(translated) > len(source) * 2.2
    decision = _runtime().prepare_provider_output(
        input_payload={
            "text": source,
            "metadata": {"task": "content_translation", "target_language": target_language},
        },
        provider_output={"output_text": translated},
    )
    assert decision.accepted
    assert decision.output["output_text"].strip() == translated.strip()


@pytest.mark.parametrize("target_language", ["ja", "ja-JP", "ko", "ko_KR", "zh", ""])
def test_translation_cjk_is_valid_for_cjk_or_unspecified_target(target_language: str) -> None:
    # The unspecified legacy target may be supplied only in the local instruction.
    decision = _runtime().prepare_provider_output(
        input_payload={
            "text": "Save after reviewing the draft.",
            "metadata": {"task": "content_translation", "target_language": target_language},
        },
        provider_output={"output_text": "草稿を確認してから保存してください。"},
    )
    assert decision.accepted


def test_translation_does_not_reject_shared_kanji_as_untranslated_chinese() -> None:
    decision = _runtime().prepare_provider_output(
        input_payload={
            "text": "文章内容需要审阅，保存前确认当前标题和摘要。" * 6,
            "metadata": {"task": "content_translation", "target_language": "ja"},
        },
        provider_output={
            "output_text": (
                "記事内容の確認が必要です。"
                "保存前に現在の題名と要約を確認してください。"
            ) * 6
        },
    )
    assert decision.accepted


def test_translation_rejects_cjk_expansion_after_script_normalization() -> None:
    runtime = _runtime()
    source = "保存前に記事内容を確認してください。" * 15
    output = "保存前に記事内容と関係のない情報を大量に追加して確認してください。" * 40
    assert runtime._translation_quality_reason(
        source_text=source, output_text=output, target_language="ja"
    ) == "translation_length_inflation"


def test_translation_normalization_preserves_markup_and_links() -> None:
    runtime = _runtime()
    source_text = (
        "<content><!-- wp:paragraph --><p>Translate this paragraph.</p>"
        '<a href="https://example.test/docs">Docs</a><!-- /wp:paragraph --></content>'
    )
    translated_text = (
        "<!-- wp:paragraph --><p>Übersetze diesen Absatz.</p>"
        '<a href="https://example.test/docs">Dokumentation</a><!-- /wp:paragraph -->'
    )
    input_payload = {
        "metadata": {"task": "content_translation", "target_language": "de-de"},
        "text": source_text,
    }

    normalized = runtime.normalize_provider_output(
        {"output_text": translated_text},
        input_payload=input_payload,
    )

    assert normalized["output_text"] == translated_text
    assert not runtime.is_empty_text_output(
        input_payload=input_payload,
        provider_output=normalized,
    )


def test_managed_policy_projects_profile_runtime_controls() -> None:
    runtime = _runtime()
    merged_policy: dict[str, object] = {
        "timeout_ms": 99,
        "execution_contract": {"ability_name": "connector_runtime.execute"},
    }
    policy = runtime.apply_managed_policy(
        merged_policy,
        default_policy={
            "managed_surface": "hosted_runtime_profiles",
            "platform_kind": "wordpress",
            "connector_id": "wordpress_ai_connector",
            "operation_contract_version": "wordpress_operation.v1",
            "timeout_ms": 12_001,
            "max_retries": 1,
            "allow_fallback": False,
        },
        profile_id=WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID,
    )

    assert policy["timeout_ms"] == 12_001
    assert policy["timeout_seconds"] == 13
    assert policy["max_retries"] == 1
    assert policy["retry_max"] == 1
    assert policy["allow_fallback"] is False
    assert policy["managed_surface"] == "hosted_runtime_profiles"
    assert policy["platform_kind"] == "wordpress"
    assert policy["connector_id"] == "wordpress_ai_connector"
    assert policy["operation_contract_version"] == "wordpress_operation.v1"
    assert policy["task_group"]
    assert policy["routing_intent"]
    execution_contract = cast(dict[str, object], policy["execution_contract"])
    assert execution_contract["retry_max"] == 1
    assert {key: value for key, value in execution_contract.items() if key != "retry_max"} == {
        "ability_name": "connector_runtime.execute",
        "timeout_seconds": 13,
        "managed_surface": "hosted_runtime_profiles",
        "platform_kind": "wordpress",
        "connector_id": "wordpress_ai_connector",
        "operation_contract_version": "wordpress_operation.v1",
        "task_group": policy["task_group"],
        "routing_intent": policy["routing_intent"],
    }


@pytest.mark.parametrize(
    "default_policy",
    [
        {
            "managed_surface": "hosted_runtime_profiles",
            "connector_id": "wordpress_ai_connector",
        },
        {
            "managed_surface": "hosted_runtime_profiles",
            "platform_kind": "typecho",
            "connector_id": "wordpress_ai_connector",
        },
        {
            "managed_surface": "hosted_runtime_profiles",
            "platform_kind": "wordpress",
        },
        {
            "managed_surface": "hosted_runtime_profiles",
            "platform_kind": "wordpress",
            "connector_id": "npcink-cloud-addon",
        },
        {
            "managed_surface": "hosted_runtime_profiles",
            "platform_kind": "wordpress",
            "connector_id": "wordpress_ai_connector",
            "operation_contract_version": "wordpress_operation.v2",
        },
    ],
)
def test_managed_policy_fails_closed_for_incomplete_or_wrong_platform_contract(
    default_policy: dict[str, object],
) -> None:
    runtime = _runtime()
    merged_policy: dict[str, object] = {
        "timeout_ms": 99,
        "execution_contract": {"ability_name": "connector_runtime.execute"},
    }

    with pytest.raises(RuntimeExecutionContractError) as error:
        runtime.apply_managed_policy(
            merged_policy,
            default_policy=default_policy,
            profile_id=WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID,
        )

    assert error.value.error_code == "runtime_profiles.managed_contract_invalid"
    assert merged_policy == {
        "timeout_ms": 99,
        "execution_contract": {"ability_name": "connector_runtime.execute"},
    }


def test_site_knowledge_reference_applies_with_explicit_dependencies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _runtime()
    captured: dict[str, Any] = {}

    class FakeSiteKnowledgeService:
        def __init__(self, session: Session, **kwargs: Any) -> None:
            captured["session"] = session
            captured["usage_callback"] = kwargs["embedding_usage_callback"]

        def execute(self, **kwargs: Any) -> dict[str, Any]:
            captured["execute"] = kwargs
            return {
                "evidence_gate": {"status": "passed"},
                "results": [
                    {
                        "post_id": 11,
                        "title": "用云端能力增强 WordPress 编辑体验",
                        "chunk": "This private chunk must remain hidden.",
                        "score": 0.88,
                    }
                ],
            }

    class FakeSiteKnowledgeRepository:
        def __init__(self, session: Session) -> None:
            captured["repository_session"] = session

        def reference_metadata_for_post_ids(
            self,
            *,
            site_id: str,
            post_ids: list[int],
        ) -> dict[int, dict[str, Any]]:
            captured["metadata_request"] = (site_id, post_ids)
            return {}

    monkeypatch.setattr(
        "app.domain.wordpress_ai_connector.runtime.SiteKnowledgeService",
        FakeSiteKnowledgeService,
    )
    monkeypatch.setattr(
        "app.domain.wordpress_ai_connector.runtime.SiteKnowledgeRepository",
        FakeSiteKnowledgeRepository,
    )
    payload = _operation_payload(
        request={
            "site_knowledge_reference": {
                "enabled": True,
                "mode": "site_title_style",
            }
        }
    )
    provider_input = runtime.build_provider_input(payload)
    session = cast(Session, object())

    def record_usage(*args: Any) -> None:
        captured["usage"] = args

    result = runtime.apply_site_knowledge_reference(
        site_id="site_alpha",
        run_id="run_alpha",
        session=session,
        input_payload=payload,
        provider_input=provider_input,
        embedding_usage_callback=record_usage,
    )

    assert captured["session"] is session
    assert captured["usage_callback"] is record_usage
    assert captured["execute"]["site_id"] == "site_alpha"
    assert captured["execute"]["run_id"] == "run_alpha"
    assert captured["metadata_request"] == ("site_alpha", [11])
    assert "Aggregate style profile" in result["input"]
    assert "This private chunk" not in result["input"]
    assert result["metadata"]["generation_context_status"] == "applied"
    assert result["metadata"]["site_knowledge_reference_count"] == 1


def test_site_knowledge_reference_is_optional_when_retrieval_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _runtime()

    class FailingSiteKnowledgeService:
        def __init__(self, session: Session, **kwargs: Any) -> None:
            del session, kwargs

        def execute(self, **kwargs: Any) -> dict[str, Any]:
            del kwargs
            raise RuntimeError("retrieval unavailable")

    monkeypatch.setattr(
        "app.domain.wordpress_ai_connector.runtime.SiteKnowledgeService",
        FailingSiteKnowledgeService,
    )
    payload = _operation_payload(
        request={
            "site_knowledge_reference": {
                "enabled": True,
                "mode": "site_title_style",
            }
        }
    )
    provider_input = runtime.build_provider_input(payload)
    result = runtime.apply_site_knowledge_reference(
        site_id="site_alpha",
        run_id="run_alpha",
        session=cast(Session, object()),
        input_payload=payload,
        provider_input=provider_input,
        embedding_usage_callback=lambda *args: None,
    )

    assert "Generation context" not in result["input"]
    assert result["metadata"]["generation_context_status"] == "unavailable"
    assert result["metadata"]["generation_context_reason"] == "retrieval_failed"


def test_runtime_service_no_longer_defines_wordpress_operation_execution_details() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    service_path = repository_root / "app/domain/runtime/service.py"
    runtime_path = repository_root / "app/domain/wordpress_ai_connector/runtime.py"
    service_source = service_path.read_text(encoding="utf-8")
    runtime_source = runtime_path.read_text(encoding="utf-8")
    service_tree = ast.parse(service_source)
    runtime_tree = ast.parse(runtime_source)
    service_class = next(
        node
        for node in service_tree.body
        if isinstance(node, ast.ClassDef) and node.name == "RuntimeService"
    )
    runtime_class = next(
        node
        for node in runtime_tree.body
        if isinstance(node, ast.ClassDef) and node.name == "WordPressOperationRuntime"
    )
    service_methods = {
        node.name for node in service_class.body if isinstance(node, ast.FunctionDef)
    }
    runtime_methods = {
        node.name for node in runtime_class.body if isinstance(node, ast.FunctionDef)
    }
    imported_modules = {
        alias.name
        for node in ast.walk(runtime_tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    imported_modules.update(
        node.module
        for node in ast.walk(runtime_tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    )
    forbidden_import_prefixes = (
        "app.domain.runtime.service",
        "app.domain.commercial",
        "app.adapters.queue",
        "app.adapters.callbacks",
    )
    forbidden_transaction_calls = {
        node.func.attr
        for node in ast.walk(runtime_tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"commit", "rollback", "flush", "add", "delete"}
    }
    removed_methods = {
        "_build_wordpress_ai_connector_provider_input",
        "_build_wordpress_ai_connector_alt_text_provider_input",
        "_apply_wordpress_ai_site_knowledge_reference",
        "_wordpress_ai_generation_context_status",
        "_normalize_wordpress_ai_connector_provider_output",
        "_is_empty_wordpress_ai_connector_text_output",
        "_has_unbalanced_wordpress_ai_title_quote",
        "_normalize_wordpress_ai_meta_description",
        "_normalize_wordpress_ai_plain_text_output",
        "_normalize_wordpress_ai_classification_output",
        "_has_wordpress_ai_available_terms",
        "_parse_wordpress_ai_classification_json",
        "_sanitize_wordpress_ai_classification_suggestions",
        "_extract_wordpress_ai_classification_terms",
        "_strip_wordpress_ai_markdown",
        "_extract_wordpress_ai_task_candidate",
        "_extract_wordpress_ai_title_heading",
        "_extract_wordpress_ai_bold_candidate",
        "_extract_wordpress_ai_first_list_item",
        "_is_wordpress_ai_boilerplate_output",
        "_looks_like_wordpress_ai_title_bundle",
        "_strip_wordpress_ai_reasoning_noise",
        "_has_wordpress_ai_reasoning_noise",
        "_extract_wordpress_ai_cjk_text",
        "_trim_incomplete_wordpress_ai_tail",
        "_truncate_wordpress_ai_text",
        "_apply_wordpress_ai_connector_managed_policy",
    }

    assert service_methods.isdisjoint(removed_methods)
    assert {
        "build_provider_input",
        "apply_site_knowledge_reference",
        "normalize_provider_output",
        "is_empty_text_output",
        "apply_managed_policy",
    } <= runtime_methods
    assert not {
        module
        for module in imported_modules
        if any(
            module == prefix or module.startswith(f"{prefix}.")
            for prefix in forbidden_import_prefixes
        )
    }
    assert forbidden_transaction_calls == set()
    assert len(service_source.splitlines()) <= 8_296


@pytest.mark.parametrize(
    ("title_schema", "title", "accepted"),
    [
        ({"enum": ["Hosted runtime guide"]}, "Hosted runtime guide", True),
        ({"enum": ["Another valid title"]}, "Hosted runtime guide", False),
        ({"minLength": 20}, "Hosted runtime guide", True),
        ({"minLength": 21}, "Hosted runtime guide", False),
        ({"maxLength": 20}, "Hosted runtime guide", True),
        ({"maxLength": 19}, "Hosted runtime guide", False),
        ({"enum": ["**Hosted runtime guide**"]}, "**Hosted runtime guide**", False),
        ({"minLength": 0}, "**", False),
        ({"minLength": 23}, "**Hosted runtime guide**", False),
        ({"minLength": 22}, " Hosted runtime guide ", False),
    ],
)
def test_title_property_schema_validates_raw_and_normalized_value(
    title_schema: dict[str, Any],
    title: str,
    accepted: bool,
) -> None:
    runtime = _runtime()
    schema = {
        "type": "object",
        "properties": {"title": {"type": "string", **title_schema}},
    }
    normalized = runtime.normalize_provider_output(
        {"output_text": json.dumps({"title": title})},
        input_payload={
            "metadata": {"task": "title_generation", "ability_output_schema": schema},
            "text": "This article explains hosted runtime validation.",
        },
    )
    assert bool(normalized) is accepted
    if accepted:
        assert normalized["output_text"] == title


def test_title_projection_does_not_require_non_title_root_fields() -> None:
    runtime = _runtime()
    schema = {
        "type": "object",
        "properties": {"title": {"type": "string"}, "explanation": {"type": "string"}},
        "required": ["title", "explanation"],
    }
    original = json.dumps(schema, sort_keys=True)
    normalized = runtime.normalize_provider_output(
        {"output_text": '{"title":"Hosted runtime guide"}'},
        input_payload={"metadata": {"task": "title_generation", "ability_output_schema": schema}},
    )
    assert normalized["output_text"] == "Hosted runtime guide"
    assert runtime._provider_title_output_schema(schema) == {
        "type": "object",
        "properties": {"title": {"type": "string"}},
        "required": ["title"],
        "additionalProperties": False,
    }
    assert json.dumps(schema, sort_keys=True) == original


@pytest.mark.parametrize("schema_type", ["number", "integer"])
@pytest.mark.parametrize(
    ("value", "accepted"),
    [
        (-1, False),
        (0, True),
        (1, True),
        (2, False),
        (True, False),
        (float("nan"), False),
        (float("inf"), False),
        (float("-inf"), False),
    ],
)
def test_ability_numeric_bounds_reject_invalid_nested_values(
    schema_type: str,
    value: object,
    accepted: bool,
) -> None:
    schema = {
        "type": "object",
        "properties": {
            "scores": {
                "type": "array",
                "items": {"type": schema_type, "minimum": 0, "maximum": 1},
            }
        },
        "required": ["scores"],
    }
    assert _runtime()._json_value_matches_schema({"scores": [value]}, schema) is accepted


@pytest.mark.parametrize("raw", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_ability_output_rejects_non_json_numbers_even_in_open_fields(raw: str) -> None:
    schema = {"type": "object", "properties": {"label": {"type": "string"}}}
    assert (
        _runtime()._normalize_json_schema_output(
            '{"label":"valid","extra":' + raw + "}",
            output_schema=schema,
        )
        == ""
    )


@pytest.mark.parametrize("schema_type", ["integer", "number"])
def test_ability_numeric_bounds_preserve_arbitrary_precision_integers(schema_type: str) -> None:
    value = 10**1000
    schema = {"type": schema_type, "minimum": value - 1, "maximum": value}
    assert _runtime()._json_value_matches_schema(value, schema)
    assert not _runtime()._json_value_matches_schema(value + 1, schema)


@pytest.mark.parametrize(("value", "accepted"), [(-0.1, False), (0.5, True), (1.1, False)])
def test_ability_number_bounds_preserve_fractional_values(value: float, accepted: bool) -> None:
    assert (
        _runtime()._json_value_matches_schema(
            value,
            {"type": "number", "minimum": 0, "maximum": 1},
        )
        is accepted
    )


@pytest.mark.parametrize("task", ["content_rewrite", "content_translation", "editorial_updates"])
def test_long_transformation_is_preserved_without_the_old_output_clipper(task: str) -> None:
    runtime = _runtime()
    source = "这是有关版本更新和发布检查的明确记录。" * 700
    assert len(source) > 12000
    normalized = runtime.normalize_provider_output(
        {"output_text": source},
        input_payload={
            "metadata": {"task": task, "task_constraints": ["single_value"]},
            "text": source,
        },
    )
    assert normalized
    assert normalized["output_text"] == source


@pytest.mark.parametrize("task", ["content_rewrite", "content_translation", "editorial_updates"])
@pytest.mark.parametrize("source", ["文" * 12000, "Long input. " * 1000], ids=["cjk", "ascii"])
def test_transformation_default_budget_scales_with_source(task: str, source: str) -> None:
    runtime = _runtime()
    provider_input = runtime.build_provider_input(
        _operation_payload(task=task, request={"source_text": source})
    )
    assert provider_input["max_tokens"] > 512
    assert provider_input["max_tokens"] == provider_input["max_output_tokens"]
    assert provider_input["text"] == source.strip()


def test_transformation_explicit_output_budget_remains_authoritative() -> None:
    provider_input = _runtime().build_provider_input(
        _operation_payload(
            task="content_rewrite", request={"source_text": "文" * 12000, "max_tokens": 800}
        )
    )
    assert provider_input["max_tokens"] == 800


@pytest.mark.parametrize("language", ["en", "zh"])
def test_summary_keeps_complete_multi_paragraph_output_beyond_old_clip(language: str) -> None:
    first = (
        "Authors review generated suggestions before inserting them into the draft. "
        "Only an explicit save persists those edits; autosave and final save are distinct."
        if language == "en"
        else (
            "作者需要先审阅生成建议，再将其插入草稿。只有明确保存才会把修改写入站点，"
            "自动保存和正式保存是不同操作。"
        ) * 4
    )
    last = (
        "Connection checks validate the connection only. Individual tasks still depend on "
        "the current ability, model support and input size. Open the linked settings or "
        "diagnostics when a task fails instead of repeatedly checking the connection."
        if language == "en"
        else (
            "连接检查只验证连接层面，具体任务仍取决于当前能力、模型支持和输入长度。"
            "任务失败时应打开错误提示的设置或排障入口。"
        )
    )
    summary = first + "\n\n" + last
    assert len(summary) > 220
    runtime = _runtime()
    provider_input = runtime.build_provider_input(_operation_payload(
        task="content_summary", request={"source_text": summary},
    ))
    assert provider_input["max_tokens"] == 512
    decision = runtime.prepare_provider_output(
        input_payload=provider_input, provider_output={"output_text": summary},
        finish_reason="stop",
    )
    assert decision.accepted
    assert decision.output["output_text"] == summary


@pytest.mark.parametrize("finish_reason,status", [
    ("length", None), ("max_tokens", None), ("stop", "incomplete"),
    ("stop", "cancelled"), ("stop", "failed"),
])
def test_summary_rejects_incomplete_output_before_trimming(
    finish_reason: str, status: str | None,
) -> None:
    runtime = _runtime()
    provider_input = runtime.build_provider_input(_operation_payload(
        task="content_summary",
        request={"source_text": "Connection checks do not prove task support."},
    ))
    output = {"output_text": "The first point is complete. The important limitation is"}
    if status:
        output["response_status"] = status
    decision = runtime.prepare_provider_output(
        input_payload=provider_input, provider_output=output, finish_reason=finish_reason,
    )
    assert not decision.accepted
    assert decision.error_code == "provider.output_incomplete"
    assert decision.output == {}


def test_summary_rejects_oversized_output_without_silently_clipping() -> None:
    runtime = _runtime()
    payload = runtime.build_provider_input(_operation_payload(
        task="content_summary", request={"source_text": "The article covers draft safety."},
    ))
    for output in (
        {"output_text": "A" * 2001},
        {"choices": [{"message": {"content": "A" * 2001}}]},
    ):
        decision = runtime.prepare_provider_output(
            input_payload=payload, provider_output=output, finish_reason="stop",
        )
        assert not decision.accepted
        assert decision.error_code == "provider.output_too_large"
        assert decision.output == {}


def test_summary_respects_explicit_caller_budget() -> None:
    provider_input = _runtime().build_provider_input(_operation_payload(
        task="content_summary", request={"source_text": "Only summarize this.", "max_tokens": 300},
    ))
    assert provider_input["max_tokens"] == 300
