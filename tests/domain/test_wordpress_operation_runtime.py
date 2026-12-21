from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
from typing import Any, cast

import pytest

from app.domain.media_artifacts.input_loading import LoadedArtifactInput
from app.domain.runtime.errors import RuntimeExecutionContractError
from app.domain.wordpress_ai_connector.contracts import (
    WordPressOperationContractViolation,
    validate_wordpress_operation_contract,
)
from app.domain.wordpress_ai_connector.routing_profiles import (
    WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID,
)
from app.domain.wordpress_ai_connector.runtime import WordPressOperationRuntime


def _runtime() -> WordPressOperationRuntime:
    return WordPressOperationRuntime()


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
    assert provider_input["input"] == messages
    assert {"messages", "max_tokens"}.isdisjoint(provider_input)
    assert provider_input["max_output_tokens"] == 512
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


def test_editorial_notes_preserve_native_prompt_without_extra_review_rules() -> None:
    runtime = _runtime()
    provider_input = runtime.build_provider_input(
        _operation_payload(
            task="editorial_notes",
            request={
                "prompt": (
                    "<block-content>中文样例</block-content><review-types>grammar</review-types>"
                ),
                "system_instruction": "Native editorial instruction.",
                "review_types": ["grammar"],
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

    assert provider_input["input"].count("Native editorial instruction.") == 1
    assert provider_input["input"].count("中文样例") == 1
    assert provider_input["input"].count("grammar") == 1
    assert "an empty suggestions array is invalid" not in provider_input["input"]
    assert "Use Simplified Chinese" not in provider_input["input"]
    assert provider_input["response_format"]["type"] == "json_schema"


@pytest.mark.parametrize("reply", ['{"suggestions":[', '{"suggestions":{}}', '{"other":[]}'])
def test_editorial_notes_reject_incomplete_or_wrong_structure(reply: str) -> None:
    runtime = _runtime()
    metadata = {
        "task": "editorial_notes",
        "task_constraints": ["json_object"],
        "ability_output_schema": {
            "type": "object",
            "properties": {"suggestions": {"type": "array"}},
        },
    }
    assert (
        runtime.normalize_provider_output(
            {"output_text": reply}, input_payload={"metadata": metadata}
        )
        == {}
    )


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
    assert {"messages", "max_tokens"}.isdisjoint(provider_input)
    assert responses_content[-1] == {
        "type": "input_image",
        "image_url": "data:image/png;base64,aW1hZ2UtYnl0ZXM=",
    }
    assert [item["type"] for item in responses_content] == [
        "input_text", "input_text", "input_image",
    ]
    assert provider_input["max_output_tokens"] == 1536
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
    assert "max_tokens" not in provider_input
    assert provider_input["max_output_tokens"] == 160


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
        "prepare_provider_output",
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
