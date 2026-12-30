from __future__ import annotations

import hashlib
import json
import re
from typing import Any

WORDPRESS_OPERATION_CONTRACT = "wordpress_operation.v1"
WORDPRESS_OPERATION_FIELDS = frozenset({"contract_version", "task", "request"})
WP_AI_CONNECTOR_EXECUTION_KIND = "text"
WP_AI_CONNECTOR_ABILITY_FAMILY = "text"
WP_AI_CONNECTOR_DATA_CLASSIFICATION = "internal"
WP_AI_CONNECTOR_VISION_EXECUTION_KIND = "vision"
WP_AI_CONNECTOR_VISION_ABILITY_FAMILY = "vision"
WP_AI_CONNECTOR_VISION_DATA_CLASSIFICATION = "internal"
WP_AI_CONNECTOR_MAX_PROMPT_CHARS = 12000
WP_AI_CONNECTOR_MAX_SOURCE_TEXT_CHARS = 50000
WP_AI_CONNECTOR_MAX_SYSTEM_INSTRUCTION_CHARS = WP_AI_CONNECTOR_MAX_PROMPT_CHARS
WP_AI_CONNECTOR_MAX_OUTPUT_SCHEMA_BYTES = 12_000
WP_AI_STANDARD_TEXT_MAX_TOKENS = 16_384
WP_AI_STANDARD_TEXT_FIELDS = frozenset({
    "source_text", "system_instruction", "output_schema", "output_mime_type",
    "max_tokens", "temperature",
})
WP_AI_CONNECTOR_MAX_TIMEOUT_SECONDS = 60
WP_AI_CONNECTOR_SOURCE_ARTIFACT_ID_CHARS = 36
WP_AI_CONNECTOR_SOURCE_ARTIFACT_ID_PATTERN = re.compile(r"^art_[0-9a-f]{32}$")
WP_AI_CONNECTOR_ALT_TEXT_REQUEST_FIELDS = frozenset(
    {
        "existing_alt",
        "existing_caption",
        "filename",
        "locale",
        "max_tokens",
        "prompt",
        "source_artifact_id",
        "task_contract",
        "title",
    }
)
WP_AI_CONNECTOR_ALT_TEXT_OPTIONAL_STRING_LIMITS = {
    "filename": 160,
    "title": 160,
    "existing_alt": 240,
    "existing_caption": 240,
    "locale": 32,
}
WP_AI_CONNECTOR_IMAGE_EDITING_REQUEST_FIELDS = frozenset(
    {"prompt", "source_artifact_id"}
)
WP_AI_CONNECTOR_IMAGE_EDITING_MAX_PROMPT_CHARS = 4000
WP_AI_CONNECTOR_INLINE_MEDIA_PATTERN = re.compile(
    r"data:image/[a-z0-9.+-]+(?:;[^,]*)?;base64,",
    re.IGNORECASE,
)
WP_AI_CONNECTOR_B64_JSON_PATTERN = re.compile(
    r"\bb64[\s_-]*json\s*[:=]",
    re.IGNORECASE,
)
WP_AI_CONNECTOR_LONG_BASE64_PATTERN = re.compile(
    r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{128,}={0,2}(?![A-Za-z0-9+/=])"
)
WP_AI_CONNECTOR_IMAGE_BASE64_MAGIC_PATTERN = re.compile(
    r"(?<![A-Za-z0-9+/])(?:iVBORw0KGgo|/9j/|UklGR)[A-Za-z0-9+/=]*"
)

WP_AI_CONNECTOR_ALLOWED_TASKS = frozenset(
    {
        "alt_text_suggest",
        "text_generation",
        "editorial_notes",
        "image_editing",
        "workspace_readonly",
    }
)
EDITORIAL_REVIEW_TYPES = frozenset({"readability", "grammar", "accessibility"})
WORKSPACE_IDENTIFIERS = "wpab__npcink-workspace__public-identifiers"
WORKSPACE_ALLOWED_TOOLS = frozenset(
    {
        WORKSPACE_IDENTIFIERS,
        "wpab__ai__search-content",
        "wpab__ai__read-content-bodies",
        "wpab__ai__get-site-info",
        "wpab__ai__find-admin-screens",
        "wpab__npcink-workspace__list-posts",
        "wpab__npcink-workspace__check-post",
        "wpab__npcink-workspace__list-terms",
    }
)

# A projected Ability must not reopen any of the old native editor routes.
RETIRED_NATIVE_TEXT_TASKS = frozenset(
    {
        "meta_description",
        "seo_title",
        "seo_headline",
        "seo_description",
        "seo_metadata",
        "aeo_summary",
        "answer_summary",
        "geo_summary",
        "structured_data_hints",
        "content_discoverability",
        "audio_summary_script",
        "block_container_label_generation",
        "comment_moderation",
        "comment_reply_suggest",
        "content_translation",
        "content_classification",
        "content_rewrite",
        "content_summary",
        "editorial_updates",
        "excerpt_generation",
        "image_prompt_generation",
        "revision_change_summary",
        "slug_generation",
        "title_generation",
    }
)

WORDPRESS_OPERATION_REQUEST_CONTROL_FIELDS = frozenset(
    {
        "source_surface",
        "connector_id",
        "connector_version",
        "site_url",
        "platform_kind",
        "object_ref",
        "operation_contract",
        "expected_response_contract",
        "suggestion_only",
        "write_posture",
        "no_conversation",
        "direct_wordpress_write",
    }
)

AI_TASK_CONTRACT = "ai_task_contract.v1"
AI_TASK_ALLOWED_FAMILIES = frozenset(
    {"generation", "classification", "transformation", "analysis"}
)
AI_TASK_ALLOWED_CONTEXTS = frozenset(
    {
        "current_content",
        "site_style_profile",
        "site_knowledge_evidence",
        "taxonomy_candidates",
        "none",
    }
)
AI_TASK_ALLOWED_CONSTRAINTS = frozenset(
    {
        "single_value",
        "source_grounded",
        "no_new_numbers",
        "json_object",
        "existing_terms_only",
    }
)
AI_TASK_ALLOWED_SOURCES = frozenset(
    {"wordpress_abilities_api", "npcink_abilities_toolkit"}
)
AI_TASK_ALLOWED_VERIFICATION_STATES = frozenset(
    {
        "registered",
        "mapped",
        "schema_valid",
        "mapping_current",
        "contract_drift",
        "unsupported",
    }
)
AI_TASK_MAX_OUTPUT_SCHEMA_BYTES = 12_000

WP_AI_CONNECTOR_FORBIDDEN_KEYS = frozenset(
    {
        "api_key",
        "authorization",
        "base64",
        "b64",
        "b64_json",
        "callback_secret",
        "chat_id",
        "conversation_id",
        "cookie",
        "credentials",
        "direct_wordpress_write",
        "function_call",
        "functions",
        "headers",
        "image_base64",
        "image_data",
        "messages",
        "nonce",
        "password",
        "provider_key",
        "provider_secret",
        "secret",
        "session_id",
        "stream",
        "thread_id",
        "tool_calls",
        "tools",
        "update_attachment_metadata",
        "wordpress_write_policy",
        "wordpress_write_target",
        "write_control",
        "write_controls",
        "x_magick_signature",
        "x_npcink_signature",
    }
)


class WordPressOperationContractViolation(ValueError):
    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


def workspace_identifier_choices(schema: dict[str, Any]) -> set[str]:
    props = schema.get("properties")
    rule = props.get("selection") if isinstance(props, dict) else None
    options = rule.get("enum") if isinstance(rule, dict) else None
    if (
        not isinstance(options, list)
        or not 1 <= len(options) <= 20
        or not all(
            isinstance(option, str)
            and re.fullmatch(r"[a-z0-9_-]{1,48}:[a-z0-9_-]{1,32}=[a-z0-9_-]{1,32}", option)
            for option in options
        )
        or len(set(options)) != len(options)
        or schema.get("additionalProperties") is not False
        or schema != {
            "type": "object",
            "properties": {"selection": {"type": "string", "enum": options}},
            "required": ["selection"],
            "additionalProperties": False,
        }
    ):
        raise WordPressOperationContractViolation(
            "wordpress_operation.workspace_tool_invalid", "Invalid identifier choices"
        )
    return set(options)


def valid_identifier_arguments(args: dict[str, Any], choices: set[str]) -> bool:
    return (
        set(args) == {"selection"}
        and isinstance(args["selection"], str)
        and args["selection"] in choices
    )


def _valid_identifier_response(response: dict[str, Any]) -> bool:
    result = response.get("wp_tool_result")
    if (
        set(response) != {"wp_tool_result"}
        or not isinstance(result, dict)
        or set(result) != {"ability", "status", "data"}
        or result["ability"] != "npcink-workspace/public-identifiers"
        or result["status"] != "success"
    ):
        return False
    data = result["data"]
    return (
        isinstance(data, dict)
        and set(data) == {"names", "truncated"}
        and isinstance(data["truncated"], bool)
        and isinstance(data["names"], list)
        and len(data["names"]) <= 20
        and all(
            isinstance(item, str) and re.fullmatch(r"[a-z0-9_-]{1,32}", item)
            for item in data["names"]
        )
    )


def validate_wordpress_operation_contract(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise WordPressOperationContractViolation(
            "wordpress_operation.invalid",
            "WordPress operation contract must be an object",
        )
    if set(value) != WORDPRESS_OPERATION_FIELDS:
        raise WordPressOperationContractViolation(
            "wordpress_operation.fields_invalid",
            "WordPress operation contract requires exactly contract_version, task, and request",
        )
    if str(value.get("contract_version") or "") != WORDPRESS_OPERATION_CONTRACT:
        raise WordPressOperationContractViolation(
            "wordpress_operation.contract_mismatch",
            "WordPress operation contract_version is not supported",
        )

    task = str(value.get("task") or "").strip()
    request = value.get("request")
    if not isinstance(request, dict):
        raise WordPressOperationContractViolation(
            "wordpress_operation.request_required",
            "WordPress operation contract requires a scene request object",
        )
    if task in RETIRED_NATIVE_TEXT_TASKS:
        raise WordPressOperationContractViolation(
            "wordpress_operation.task_not_allowed",
            "This WordPress editor task uses text_generation",
        )
    if task == "editorial_notes" and isinstance(request.get("review_types"), list):
        types = request["review_types"]
        supported = [
            item for item in types if str(item).strip().lower() in EDITORIAL_REVIEW_TYPES
        ]
        if types and not supported:
            raise WordPressOperationContractViolation(
                "wordpress_operation.task_not_allowed", "Unsupported editorial review types"
            )
        request = {**request, "review_types": supported}
    if task == "alt_text_suggest":
        request = validate_alt_text_suggest_request(request)
    elif task == "image_editing":
        request = validate_image_editing_request(request)

    if task == "workspace_readonly":
        allowed = {"messages", "tools", "system_instruction", "max_tokens", "final_answer"}
        if (
            set(request) - allowed
            or ("final_answer" in request and request["final_answer"] is not True)
            or not isinstance(request.get("messages"), list)
            or not isinstance(request.get("tools"), list)
        ):
            raise WordPressOperationContractViolation(
                "wordpress_operation.workspace_request_invalid",
                "Workspace read-only request requires bounded messages and tools",
            )
        if not 1 <= len(request["messages"]) <= 24 or not 1 <= len(request["tools"]) <= 7:
            raise WordPressOperationContractViolation(
                "wordpress_operation.workspace_request_invalid",
                "Workspace read-only history or tool count exceeds the limit",
            )
        if (
            not isinstance(request.get("system_instruction", ""), str)
            or len(request.get("system_instruction", "")) > 12000
        ):
            raise WordPressOperationContractViolation(
                "wordpress_operation.workspace_request_invalid",
                "Workspace system instruction exceeds the limit",
            )
        if (
            isinstance(request.get("max_tokens", 16384), bool)
            or not isinstance(request.get("max_tokens", 16384), int)
            or not 1 <= request.get("max_tokens", 16384) <= 16384
        ):
            raise WordPressOperationContractViolation(
                "wordpress_operation.workspace_request_invalid",
                "Workspace max_tokens is outside the limit",
            )
        identifier_choices: set[str] = set()
        declared_tools = set()
        for tool in request["tools"]:
            if (
                not isinstance(tool, dict)
                or set(tool) - {"type", "name", "description", "parameters", "annotations"}
                or tool.get("type", "function") != "function"
            ):
                raise WordPressOperationContractViolation(
                    "wordpress_operation.workspace_tool_invalid",
                    "Workspace tool declaration is invalid",
                )
            name = tool.get("name")
            if (
                not isinstance(name, str)
                or name not in WORKSPACE_ALLOWED_TOOLS
                or name in declared_tools
            ):
                raise WordPressOperationContractViolation(
                    "wordpress_operation.workspace_tool_invalid",
                    "Workspace tool is not in the read-only allowlist",
                )
            if not isinstance(tool.get("parameters"), dict) or not isinstance(
                tool.get("description", ""), str
            ):
                raise WordPressOperationContractViolation(
                    "wordpress_operation.workspace_tool_invalid", "Workspace tool schema is invalid"
                )
            annotations = tool.get("annotations")
            if (
                not isinstance(annotations, dict)
                or annotations.get("readonly") is not True
                or annotations.get("destructive") is not False
                or annotations.get("open_world") is not False
            ):
                raise WordPressOperationContractViolation(
                    "wordpress_operation.workspace_tool_invalid",
                    "Workspace tool annotations are invalid",
                )
            if name == WORKSPACE_IDENTIFIERS:
                identifier_choices = workspace_identifier_choices(tool["parameters"])
            declared_tools.add(name)
        pending: dict[str, str] = {}
        seen_call_ids: set[str] = set()
        for message in request["messages"]:
            message_call_count = 0
            if (
                not isinstance(message, dict)
                or set(message) != {"role", "parts"}
                or not isinstance(message.get("role"), str)
                or message["role"] not in {"user", "model"}
                or not isinstance(message["parts"], list)
                or not message["parts"]
            ):
                raise WordPressOperationContractViolation(
                    "wordpress_operation.workspace_message_invalid",
                    "Workspace message shape is invalid",
                )
            for part in message["parts"]:
                if (
                    not isinstance(part, dict)
                    or not isinstance(part.get("type"), str)
                    or part.get("type") not in {"text", "function_call", "function_response"}
                ):
                    raise WordPressOperationContractViolation(
                        "wordpress_operation.workspace_part_invalid",
                        "Workspace message part is invalid",
                    )
                kind = part.get("type")
                if kind == "text" and (
                    not isinstance(part.get("text"), str) or not part.get("text")
                ):
                    raise WordPressOperationContractViolation(
                        "wordpress_operation.workspace_part_invalid",
                        "Workspace text part is invalid",
                    )
                if kind == "function_call":
                    call_id, name = part.get("id"), part.get("name")
                    message_call_count += 1
                    if (
                        message_call_count > 2
                        or message.get("role") != "model"
                        or not isinstance(call_id, str)
                        or not call_id.strip()
                        or call_id in seen_call_ids
                        or not isinstance(name, str)
                        or name not in declared_tools
                        or not isinstance(part.get("arguments"), dict)
                    ):
                        raise WordPressOperationContractViolation(
                            "wordpress_operation.workspace_call_invalid",
                            "Workspace function call is invalid",
                        )
                    if name == WORKSPACE_IDENTIFIERS and not valid_identifier_arguments(
                        part["arguments"], identifier_choices
                    ):
                        raise WordPressOperationContractViolation(
                            "wordpress_operation.workspace_call_invalid",
                            "Identifier selection was not declared",
                        )
                    if len(pending) >= 2:
                        raise WordPressOperationContractViolation(
                            "wordpress_operation.workspace_call_invalid",
                            "Workspace has too many unresolved function calls",
                        )
                    pending[call_id] = name
                    seen_call_ids.add(call_id)
                if kind == "function_response":
                    call_id, name = part.get("id"), part.get("name")
                    if (
                        message.get("role") != "user"
                        or not isinstance(call_id, str)
                        or call_id not in pending
                        or pending.get(call_id) != name
                        or not isinstance(part.get("response"), dict)
                        or (
                            name == WORKSPACE_IDENTIFIERS
                            and not _valid_identifier_response(part["response"])
                        )
                    ):
                        raise WordPressOperationContractViolation(
                            "wordpress_operation.workspace_response_invalid",
                            "Workspace function response does not match a prior call",
                        )
                    del pending[call_id]
        if pending:
            raise WordPressOperationContractViolation(
                "wordpress_operation.workspace_call_invalid",
                "Workspace function calls must have paired responses",
            )
        return {**value, "task": task, "request": request}

    task_contract = request.get("task_contract")
    if task_contract is not None:
        validate_ai_task_contract(task_contract, task=task)
    elif task not in WP_AI_CONNECTOR_ALLOWED_TASKS:
        raise WordPressOperationContractViolation(
            "wordpress_operation.task_not_allowed",
            "WordPress operation task is not supported",
        )

    forbidden_control_path = find_forbidden_wordpress_operation_control_field(
        request
    )
    if forbidden_control_path:
        raise WordPressOperationContractViolation(
            "wordpress_operation.control_field_forbidden",
            "WordPress operation request may not include connector envelope, result, "
            f"or write-control field '{forbidden_control_path}'",
        )

    forbidden_path = find_forbidden_wordpress_ai_connector_field(value)
    if forbidden_path:
        raise WordPressOperationContractViolation(
            "wordpress_operation.chat_or_secret_field_forbidden",
            "WordPress operation contract may not include generic chat, tool, stream, "
            f"credential, or signed-header field '{forbidden_path}'",
        )

    if task == "text_generation":
        return {**value, "task": task, "request": validate_standard_text_request(request)}

    if {"existing_title", "rewrite_action", "target_language"} & request.keys():
        raise WordPressOperationContractViolation(
            "wordpress_operation.control_field_forbidden",
            "WordPress operation does not accept retired editor context fields",
        )
    if len(str(request.get("prompt") or "")) > WP_AI_CONNECTOR_MAX_PROMPT_CHARS:
        raise WordPressOperationContractViolation(
            "wordpress_operation.prompt_too_large",
            "WordPress operation prompt exceeds the scene runtime size limit",
        )
    validate_site_knowledge_reference(
        request,
        task_contract=task_contract if isinstance(task_contract, dict) else {},
    )
    return {
        "contract_version": WORDPRESS_OPERATION_CONTRACT,
        "task": task,
        "request": request,
    }


def validate_standard_text_request(request: dict[str, Any]) -> dict[str, Any]:
    if set(request) - WP_AI_STANDARD_TEXT_FIELDS:
        raise WordPressOperationContractViolation(
            "wordpress_operation.text_fields_forbidden",
            "Standard text generation accepts only text, output format and model settings",
        )
    normalized = {**request, "source_text": validate_source_text_request(request)}
    if "system_instruction" in request:
        normalized["system_instruction"] = validate_system_instruction(request)
    if "output_mime_type" in request:
        mime = request["output_mime_type"]
        if not isinstance(mime, str) or mime.strip().lower() not in {
            "text/plain", "application/json",
        }:
            raise WordPressOperationContractViolation(
                "wordpress_operation.output_mime_type_invalid",
                "Standard text generation accepts text/plain or application/json",
            )
        normalized["output_mime_type"] = mime.strip().lower()
    if "output_schema" in request:
        schema = request["output_schema"]
        if (
            not isinstance(schema, dict) or not schema
            or normalized.get("output_mime_type") == "text/plain"
        ):
            raise WordPressOperationContractViolation(
                "wordpress_operation.output_schema_invalid",
                "Standard text generation requires a nonempty JSON schema object for JSON output",
            )
        try:
            size = len(json.dumps(schema, ensure_ascii=False, separators=(",", ":"),
                                  allow_nan=False).encode("utf-8"))
        except (TypeError, ValueError, RecursionError) as error:
            raise WordPressOperationContractViolation(
                "wordpress_operation.output_schema_invalid", "Output schema must be JSON",
            ) from error
        if size > WP_AI_CONNECTOR_MAX_OUTPUT_SCHEMA_BYTES:
            raise WordPressOperationContractViolation(
                "wordpress_operation.output_schema_too_large", "Output schema exceeds 12000 bytes",
            )
    if "max_tokens" in request:
        tokens = request["max_tokens"]
        if type(tokens) is not int or not 1 <= tokens <= WP_AI_STANDARD_TEXT_MAX_TOKENS:
            raise WordPressOperationContractViolation(
                "wordpress_operation.max_tokens_invalid", "max_tokens must be in [1, 16384]",
            )
    if "temperature" in request:
        temperature = request["temperature"]
        if type(temperature) not in (int, float) or not 0 <= temperature <= 2:
            raise WordPressOperationContractViolation(
                "wordpress_operation.temperature_invalid", "temperature must be in [0, 2]",
            )
    return normalized


def validate_source_text_request(request: dict[str, Any]) -> str:
    if "prompt" in request:
        raise WordPressOperationContractViolation(
            "wordpress_operation.prompt_forbidden",
            "WordPress text scene tasks require source_text and do not accept prompt",
        )
    source_text = request.get("source_text")
    if not isinstance(source_text, str) or not source_text.strip():
        raise WordPressOperationContractViolation(
            "wordpress_operation.source_text_required",
            "WordPress text scene tasks require source_text as a nonempty string",
        )
    normalized = source_text.strip()
    if len(normalized) > WP_AI_CONNECTOR_MAX_SOURCE_TEXT_CHARS:
        raise WordPressOperationContractViolation(
            "wordpress_operation.source_text_too_large",
            "WordPress text scene source_text exceeds the "
            f"{WP_AI_CONNECTOR_MAX_SOURCE_TEXT_CHARS} character limit",
        )
    return normalized


def validate_image_editing_request(request: dict[str, Any]) -> dict[str, Any]:
    """Validate the artifact-referenced single-image edit scene.

    Reference pixels stay in the Cloud artifact store. The connector contract
    carries only the artifact id and bounded user instruction; Provider-specific
    multipart fields are assembled transiently by the runtime adapter.
    """
    if set(request) - WP_AI_CONNECTOR_IMAGE_EDITING_REQUEST_FIELDS:
        raise WordPressOperationContractViolation(
            "wordpress_operation.image_editing_fields_forbidden",
            "Image editing accepts only source_artifact_id and prompt",
        )
    source_artifact_id = request.get("source_artifact_id")
    if not isinstance(source_artifact_id, str) or not (
        WP_AI_CONNECTOR_SOURCE_ARTIFACT_ID_PATTERN.fullmatch(source_artifact_id)
    ):
        raise WordPressOperationContractViolation(
            "wordpress_operation.image_editing_source_artifact_id_invalid",
            "Image editing requires a valid source_artifact_id",
        )
    prompt = request.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise WordPressOperationContractViolation(
            "wordpress_operation.image_editing_prompt_required",
            "Image editing requires a nonempty prompt",
        )
    normalized_prompt = prompt.strip()
    if len(normalized_prompt) > WP_AI_CONNECTOR_IMAGE_EDITING_MAX_PROMPT_CHARS:
        raise WordPressOperationContractViolation(
            "wordpress_operation.image_editing_prompt_too_large",
            "Image editing prompt exceeds the scene runtime size limit",
        )
    if contains_inline_media_transport(request):
        raise WordPressOperationContractViolation(
            "wordpress_operation.image_editing_inline_media_forbidden",
            "Image editing does not accept inline media transport",
        )
    return {
        "source_artifact_id": source_artifact_id,
        "prompt": normalized_prompt,
    }


def validate_system_instruction(request: dict[str, Any]) -> str:
    system_instruction = request.get("system_instruction")
    if not isinstance(system_instruction, str):
        raise WordPressOperationContractViolation(
            "wordpress_operation.system_instruction_invalid",
            "WordPress text scene system_instruction must be a string",
        )
    normalized = system_instruction.strip()
    if len(normalized) > WP_AI_CONNECTOR_MAX_SYSTEM_INSTRUCTION_CHARS:
        raise WordPressOperationContractViolation(
            "wordpress_operation.system_instruction_too_large",
            "WordPress text scene system_instruction exceeds the 12000 character limit",
        )
    return normalized


def find_forbidden_wordpress_operation_control_field(
    value: Any,
    *,
    path: str = "request",
    depth: int = 0,
) -> str:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized_key = str(key or "").strip().lower().replace("-", "_")
            current_path = f"{path}.{normalized_key}"
            if (
                depth == 0
                and normalized_key in WORDPRESS_OPERATION_REQUEST_CONTROL_FIELDS
            ) or normalized_key == "direct_wordpress_write":
                return current_path
            nested = find_forbidden_wordpress_operation_control_field(
                item,
                path=current_path,
                depth=depth + 1,
            )
            if nested:
                return nested
    if isinstance(value, list):
        for index, item in enumerate(value):
            nested = find_forbidden_wordpress_operation_control_field(
                item,
                path=f"{path}[{index}]",
                depth=depth + 1,
            )
            if nested:
                return nested
    return ""


def validate_ai_task_contract(value: Any, *, task: str) -> None:
    if not isinstance(value, dict):
        raise WordPressOperationContractViolation(
            "wordpress_operation.ai_task_contract_invalid",
            "AI task contract must be an object",
        )
    allowed_fields = {
        "ability_id",
        "contract_source",
        "risk_level",
        "requires_approval",
        "verification_state",
        "contract_version",
        "ability_name",
        "task",
        "task_family",
        "context_requirements",
        "constraints",
        "input_schema",
        "output_schema",
        "schema_hash",
        "write_posture",
    }
    if set(value) - allowed_fields:
        raise WordPressOperationContractViolation(
            "wordpress_operation.ai_task_contract_fields_forbidden",
            "AI task contract contains unsupported fields",
        )
    if str(value.get("contract_version") or "") != AI_TASK_CONTRACT:
        raise WordPressOperationContractViolation(
            "wordpress_operation.ai_task_contract_version_invalid",
            "AI task contract requires ai_task_contract.v1",
        )
    ability_name = str(value.get("ability_name") or "").strip()
    ability_id = str(value.get("ability_id") or ability_name).strip()
    contract_source = str(value.get("contract_source") or "wordpress_abilities_api").strip()
    verification_state = str(value.get("verification_state") or "mapping_current").strip()
    projected_task = str(value.get("task") or "").strip()
    family = str(value.get("task_family") or "").strip()
    valid_ability_name = re.fullmatch(r"[a-z0-9_-]+/[a-z0-9_-]+", ability_name) is not None
    valid_task = re.fullmatch(r"[a-z0-9_]{1,64}", projected_task) is not None
    if (
        not valid_ability_name
        or ability_id != ability_name
        or contract_source not in AI_TASK_ALLOWED_SOURCES
        or verification_state not in AI_TASK_ALLOWED_VERIFICATION_STATES
        or not valid_task
        or projected_task != task
        or family not in AI_TASK_ALLOWED_FAMILIES
    ):
        raise WordPressOperationContractViolation(
            "wordpress_operation.ai_task_contract_identity_invalid",
            "AI task contract identity does not match the registered task projection",
        )
    if verification_state != "mapping_current":
        raise WordPressOperationContractViolation(
            "wordpress_operation.ai_task_contract_not_current",
            "AI task contract verification must be mapping_current before Cloud execution",
        )
    risk_level = str(value.get("risk_level") or "read").strip()
    if risk_level not in {"read", "write", "destructive"}:
        raise WordPressOperationContractViolation(
            "wordpress_operation.ai_task_contract_risk_invalid",
            "AI task contract risk_level is not supported",
        )
    if "requires_approval" in value and not isinstance(value["requires_approval"], bool):
        raise WordPressOperationContractViolation(
            "wordpress_operation.ai_task_contract_approval_invalid",
            "AI task contract requires_approval must be boolean",
        )
    if str(value.get("write_posture") or "") != "suggestion_only":
        raise WordPressOperationContractViolation(
            "wordpress_operation.ai_task_contract_write_posture_invalid",
            "AI task contract must remain suggestion_only",
        )
    contexts = value.get("context_requirements")
    constraints = value.get("constraints")
    if (
        not isinstance(contexts, list)
        or not all(isinstance(item, str) and item in AI_TASK_ALLOWED_CONTEXTS for item in contexts)
        or not isinstance(constraints, list)
        or not all(
            isinstance(item, str) and item in AI_TASK_ALLOWED_CONSTRAINTS
            for item in constraints
        )
    ):
        raise WordPressOperationContractViolation(
            "wordpress_operation.ai_task_contract_vocabulary_invalid",
            "AI task contract contains an unsupported context requirement or constraint",
        )
    if "none" in contexts and len(contexts) != 1:
        raise WordPressOperationContractViolation(
            "wordpress_operation.ai_task_contract_none_invalid",
            "AI task contract context none cannot be combined with other values",
        )
    output_schema = value.get("output_schema")
    if not isinstance(output_schema, dict):
        raise WordPressOperationContractViolation(
            "wordpress_operation.ai_task_contract_output_schema_invalid",
            "AI task contract requires an Ability-owned output schema",
        )
    try:
        encoded_schema = json.dumps(output_schema, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError) as error:
        raise WordPressOperationContractViolation(
            "wordpress_operation.ai_task_contract_output_schema_invalid",
            "AI task contract output schema must be JSON serializable",
        ) from error
    if len(encoded_schema.encode("utf-8")) > AI_TASK_MAX_OUTPUT_SCHEMA_BYTES:
        raise WordPressOperationContractViolation(
            "wordpress_operation.ai_task_contract_output_schema_too_large",
            "AI task contract output schema exceeds the runtime projection limit",
        )
    input_schema = value.get("input_schema")
    if input_schema is not None and not isinstance(input_schema, dict):
        raise WordPressOperationContractViolation(
            "wordpress_operation.ai_task_contract_input_schema_invalid",
            "AI task contract input schema must be an object when provided",
        )
    schema_hash = str(value.get("schema_hash") or "")
    if schema_hash and re.fullmatch(r"sha256:[0-9a-f]{64}", schema_hash) is None:
        raise WordPressOperationContractViolation(
            "wordpress_operation.ai_task_contract_schema_hash_invalid",
            "AI task contract schema_hash must be a sha256 digest when provided",
        )
    if schema_hash:
        # Keep the digest byte-compatible with Addon/Toolkit: recursively sort
        # object keys, preserve array order, then use compact escaped JSON.
        canonical_schema = _canonicalize_schema(
            {
                "input_schema": input_schema if isinstance(input_schema, dict) else {},
                "output_schema": output_schema,
            }
        )
        canonical_schema_json = json.dumps(
            canonical_schema,
            ensure_ascii=True,
            separators=(",", ":"),
        ).replace("/", "\\/")
        expected_hash = (
            "sha256:" + hashlib.sha256(canonical_schema_json.encode("utf-8")).hexdigest()
        )
        if expected_hash != schema_hash:
            raise WordPressOperationContractViolation(
                "wordpress_operation.ai_task_contract_schema_hash_mismatch",
                "AI task contract schema_hash does not match its input and output schemas",
            )


def _canonicalize_schema(value: Any) -> Any:
    """Sort JSON object keys without changing array order."""
    if isinstance(value, dict):
        return {key: _canonicalize_schema(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_canonicalize_schema(item) for item in value]
    return value


def validate_site_knowledge_reference(
    request: dict[str, Any],
    *,
    task_contract: dict[str, Any] | None = None,
) -> None:
    reference = request.get("site_knowledge_reference")
    evidence_required = bool(
        task_contract and "site_knowledge_evidence" in task_contract.get("context_requirements", [])
    )
    if evidence_required and task_contract:
        schema = task_contract.get("output_schema", {})
        schema = schema if isinstance(schema, dict) else {}
        properties = schema.get("properties", {})
        properties = properties if isinstance(properties, dict) else {}
        answer = properties.get("answer", {})
        citations = properties.get("citations", {})
        items = citations.get("items", {}) if isinstance(citations, dict) else {}
        citation_fields = items.get("properties", {}) if isinstance(items, dict) else {}
        citation_fields = citation_fields if isinstance(citation_fields, dict) else {}
        valid_citation_fields = all(
            isinstance(citation_fields.get(key), dict)
            and citation_fields[key].get("type") == "string"
            for key in ("id", "quote")
        )
        if (
            not {"json_object", "source_grounded"}.issubset(task_contract.get("constraints", []))
            or schema.get("type") != "object"
            or not isinstance(answer, dict) or answer.get("type") != "string"
            or not isinstance(citations, dict) or citations.get("type") != "array"
            or not isinstance(items, dict) or items.get("type") != "object"
            or not valid_citation_fields
            or not isinstance(reference, dict) or reference.get("enabled") is not True
        ):
            raise WordPressOperationContractViolation(
                "wordpress_operation.grounded_context_required",
                "Evidence tasks require enabled factual references "
                "and an answer/citations JSON schema",
            )
    if reference is None:
        return
    if not isinstance(reference, dict):
        raise WordPressOperationContractViolation(
            "wordpress_operation.site_knowledge_reference_invalid",
            "WordPress AI connector site_knowledge_reference must be an object",
        )

    unknown_fields = set(reference) - {"enabled", "mode"}
    if unknown_fields:
        raise WordPressOperationContractViolation(
            "wordpress_operation.site_knowledge_reference_fields_forbidden",
            "WordPress AI connector site_knowledge_reference accepts only enabled and mode",
        )

    enabled = reference.get("enabled")
    if not isinstance(enabled, bool):
        raise WordPressOperationContractViolation(
            "wordpress_operation.site_knowledge_reference_enabled_invalid",
            "WordPress AI connector site_knowledge_reference.enabled must be boolean",
        )
    if not evidence_required:
        raise WordPressOperationContractViolation(
            "wordpress_operation.site_knowledge_reference_task_not_allowed",
            "Only grounded answers accept Site Knowledge references",
        )
    if reference.get("mode") != "site_factual_evidence":
        raise WordPressOperationContractViolation(
            "wordpress_operation.site_knowledge_reference_mode_invalid",
            "WordPress AI connector requires site_factual_evidence for grounded answers",
        )


def find_forbidden_wordpress_ai_connector_field(value: Any, *, path: str = "") -> str:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized_key = str(key or "").strip().lower().replace("-", "_")
            current_path = f"{path}.{normalized_key}" if path else normalized_key
            if normalized_key in WP_AI_CONNECTOR_FORBIDDEN_KEYS:
                return current_path
            nested = find_forbidden_wordpress_ai_connector_field(item, path=current_path)
            if nested:
                return nested
    if isinstance(value, list):
        for index, item in enumerate(value):
            nested = find_forbidden_wordpress_ai_connector_field(item, path=f"{path}[{index}]")
            if nested:
                return nested
    return ""


def validate_alt_text_suggest_request(request: dict[str, Any]) -> dict[str, Any]:
    inline_candidates = {
        raw_key: item
        for raw_key, item in request.items()
        if not isinstance(raw_key, str)
        or re.sub(r"[-\s]+", "_", raw_key.strip().lower()) != "source_artifact_id"
    }
    if contains_inline_media_transport(inline_candidates):
        raise WordPressOperationContractViolation(
            "wordpress_operation.alt_text_inline_media_forbidden",
            "WordPress AI alt text suggestions do not accept inline media transport",
        )

    normalized_request: dict[str, Any] = {}
    for raw_key, item in request.items():
        if not isinstance(raw_key, str):
            raise WordPressOperationContractViolation(
                "wordpress_operation.alt_text_request_fields_forbidden",
                "WordPress AI alt text scene request fields must use canonical names",
            )
        stripped_key = raw_key.strip()
        canonical_key = re.sub(r"[-\s]+", "_", stripped_key.lower())
        if (
            raw_key != canonical_key
            or canonical_key in normalized_request
            or canonical_key not in WP_AI_CONNECTOR_ALT_TEXT_REQUEST_FIELDS
        ):
            raise WordPressOperationContractViolation(
                "wordpress_operation.alt_text_request_fields_forbidden",
                "WordPress AI alt text scene request contains an unsupported, aliased, "
                "or duplicate field",
            )
        normalized_request[canonical_key] = item

    artifact_id = normalized_request.get("source_artifact_id")
    if not isinstance(artifact_id, str):
        raise WordPressOperationContractViolation(
            "wordpress_operation.alt_text_source_artifact_required",
            "WordPress AI alt text suggestions require source_artifact_id",
        )
    normalized = artifact_id.strip()
    if (
        not normalized
        or len(normalized) != WP_AI_CONNECTOR_SOURCE_ARTIFACT_ID_CHARS
        or WP_AI_CONNECTOR_SOURCE_ARTIFACT_ID_PATTERN.fullmatch(normalized) is None
    ):
        raise WordPressOperationContractViolation(
            "wordpress_operation.alt_text_source_artifact_required",
            "WordPress AI alt text suggestions require a valid source_artifact_id",
        )
    normalized_request["source_artifact_id"] = normalized

    prompt = normalized_request.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise WordPressOperationContractViolation(
            "wordpress_operation.alt_text_prompt_invalid",
            "WordPress AI alt text prompt must be a nonempty string",
        )
    normalized_prompt = prompt.strip()
    if len(normalized_prompt) > 500:
        raise WordPressOperationContractViolation(
            "wordpress_operation.alt_text_prompt_too_large",
            "WordPress AI alt text prompt exceeds the 500 character limit",
        )
    normalized_request["prompt"] = normalized_prompt

    for field_name, max_chars in WP_AI_CONNECTOR_ALT_TEXT_OPTIONAL_STRING_LIMITS.items():
        if field_name not in normalized_request:
            continue
        field_value = normalized_request[field_name]
        if not isinstance(field_value, str):
            raise WordPressOperationContractViolation(
                "wordpress_operation.alt_text_request_value_invalid",
                f"WordPress AI alt text {field_name} must be a string",
            )
        normalized_value = field_value.strip()
        if len(normalized_value) > max_chars:
            raise WordPressOperationContractViolation(
                "wordpress_operation.alt_text_request_value_too_large",
                f"WordPress AI alt text {field_name} exceeds its character limit",
            )
        normalized_request[field_name] = normalized_value

    if "max_tokens" in normalized_request:
        max_tokens = normalized_request["max_tokens"]
        if (
            isinstance(max_tokens, bool)
            or not isinstance(max_tokens, int)
            or not 1 <= max_tokens <= 96
        ):
            raise WordPressOperationContractViolation(
                "wordpress_operation.alt_text_max_tokens_invalid",
                "WordPress AI alt text max_tokens must be an integer from 1 to 96",
            )
    return normalized_request


def contains_inline_media_transport(value: Any) -> bool:
    if isinstance(value, str):
        compacted = re.sub(r"\s+", "", value)
        return bool(
            WP_AI_CONNECTOR_INLINE_MEDIA_PATTERN.search(compacted)
            or WP_AI_CONNECTOR_B64_JSON_PATTERN.search(value)
            or WP_AI_CONNECTOR_LONG_BASE64_PATTERN.search(value)
            or WP_AI_CONNECTOR_IMAGE_BASE64_MAGIC_PATTERN.search(compacted)
        )
    if isinstance(value, dict):
        return any(contains_inline_media_transport(item) for item in value.values())
    if isinstance(value, list):
        return any(contains_inline_media_transport(item) for item in value)
    return False
