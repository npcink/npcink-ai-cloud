from __future__ import annotations

import base64
import json
import math
import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

from app.adapters.providers.compatibility import estimate_text_tokens
from app.domain.media_artifacts.input_loading import LoadedArtifactInput
from app.domain.runtime.errors import RuntimeExecutionContractError
from app.domain.runtime.models import model_max_retries, model_timeout_ms, runtime_int
from app.domain.runtime.provider_execution import ProviderOutputDecision
from app.domain.site_knowledge.contracts import (
    SITE_KNOWLEDGE_CONTRACTS,
    SITE_KNOWLEDGE_SEARCH_ABILITY,
)
from app.domain.wordpress_ai_connector.contracts import (
    EDITORIAL_REVIEW_TYPES,
    WORDPRESS_OPERATION_CONTRACT,
    WORKSPACE_IDENTIFIERS,
    WP_AI_STANDARD_TEXT_MAX_TOKENS,
    WordPressOperationContractViolation,
    contains_inline_media_transport,
    valid_identifier_arguments,
    workspace_identifier_choices,
)
from app.domain.wordpress_ai_connector.grounded_context import (
    build_evidence_pack,
    normalize_grounded_output,
    render_evidence_pack,
    requires_evidence,
)
from app.domain.wordpress_ai_connector.routing_profiles import (
    HOSTED_PROFILE_CONTRACT,
    HOSTED_PROFILE_SURFACE,
    WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID,
)

if TYPE_CHECKING:
    from app.domain.site_knowledge.service import SiteKnowledgeService


def _reject_non_json_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


class WordPressOperationRuntime:
    """Adapts bounded WordPress capabilities and registered evidence requests."""

    def source_artifact_id(self, input_payload: dict[str, Any]) -> str:
        operation_contract = self._dict_or_empty(input_payload.get("operation_contract"))
        if str(operation_contract.get("task") or "").strip() not in {
            "alt_text_suggest",
            "image_editing",
        }:
            return ""
        scene_request = self._dict_or_empty(operation_contract.get("request"))
        return str(scene_request.get("source_artifact_id") or "").strip()


    def build_provider_input(
        self,
        input_payload: dict[str, Any],
        *,
        source_artifact: LoadedArtifactInput | None = None,
    ) -> dict[str, Any]:
        operation_contract = self._dict_or_empty(input_payload.get("operation_contract"))
        scene_request = operation_contract.get("request")
        scene_request = scene_request if isinstance(scene_request, dict) else {}
        task = str(operation_contract.get("task") or "").strip()
        if task == "alt_text_suggest":
            if source_artifact is None:
                raise ValueError("alt text provider input requires loaded source artifact")
            return self._build_alt_text_provider_input(
                scene_request=scene_request,
                source_artifact=source_artifact,
            )
        if task == "image_editing":
            if source_artifact is None:
                raise ValueError("image editing provider input requires loaded source artifact")
            prompt = str(scene_request.get("prompt") or "").strip()
            return {
                # These fields are transient runtime input. They never appear
                # in the external wordpress_operation.v1 request or its policy
                # snapshot; the adapter uses them to encode the upstream request.
                "prompt": prompt,
                "image_bytes": source_artifact.content_bytes,
                "image_mime_type": source_artifact.content_type,
                "image_filename": f"{source_artifact.artifact_id}.source",
                "metadata": {
                    "source_surface": "wordpress_ai_connector",
                    "task": "image_editing",
                    "source_artifact_id": source_artifact.artifact_id,
                    "suggestion_only": True,
                },
            }

        if task == "text_generation":
            return self._build_standard_text_generation_provider_input(
                scene_request=scene_request,
            )
        if task == "workspace_readonly":
            tools = []
            for tool in scene_request.get("tools", []):
                if not isinstance(tool, dict):
                    continue
                name = str(tool.get("name") or "").strip()
                if not name or not name.startswith("wpab__"):
                    continue
                tools.append(
                    {
                        "type": "function",
                        "function": {
                            "name": name,
                            "description": str(tool.get("description") or "")[:1000],
                            "parameters": tool.get("parameters")
                            if isinstance(tool.get("parameters"), dict)
                            else {"type": "object"},
                            "strict": False,
                        },
                    }
                )
            responses_input = []
            system_instruction = str(scene_request.get("system_instruction") or "").strip()
            if system_instruction:
                responses_input.append({"role": "system", "content": system_instruction})
            for message in scene_request["messages"]:
                role = "user" if message.get("role") == "user" else "assistant"
                text_parts = []
                calls = []
                for part in message["parts"]:
                    if part.get("type") == "text":
                        text_parts.append(str(part.get("text") or ""))
                    elif part.get("type") == "function_call":
                        calls.append(
                            {
                                "type": "function",
                                "id": part.get("id"),
                                "function": {
                                    "name": part.get("name"),
                                    "arguments": json.dumps(
                                        part.get("arguments") or {},
                                        ensure_ascii=False,
                                        separators=(",", ":"),
                                    ),
                                },
                            }
                        )
                    elif part.get("type") == "function_response":
                        responses_input.append(
                            {
                                "role": "tool",
                                "tool_call_id": part.get("id"),
                                "content": json.dumps(
                                    part.get("response") or {},
                                    ensure_ascii=False,
                                    separators=(",", ":"),
                                ),
                            }
                        )
                if text_parts or calls:
                    item: dict[str, Any] = {"role": role, "content": "\n".join(text_parts)}
                    if calls:
                        item["tool_calls"] = calls
                    responses_input.append(item)
            return {
                "input": responses_input,
                **({} if scene_request.get("final_answer") is True else {"tools": tools}),
                "max_output_tokens": int(scene_request.get("max_tokens") or 16384),
                "temperature": 0.0,
                "metadata": {
                    "source_surface": "wordpress_ai_connector",
                    "task": "workspace_readonly",
                    "suggestion_only": True,
                },
            }

        return self._build_registered_or_editorial_input(task, scene_request)

    def _build_registered_or_editorial_input(
        self, task: str, request: dict[str, object],
    ) -> dict[str, Any]:
        prompt = str(request.get("prompt") or "").strip()
        contract = self._dict_or_empty(request.get("task_contract"))
        raw_constraints = contract.get("constraints")
        constraints = sorted(
            {item for item in raw_constraints if isinstance(item, str)}
            if isinstance(raw_constraints, list) else set()
        )
        family = str(contract.get("task_family") or "")
        metadata: dict[str, Any] = {
            "source_surface": "wordpress_ai_connector",
            "task": task,
            "ability_name": str(contract.get("ability_name") or ""),
            "task_family": family,
            "task_constraints": constraints,
            "suggestion_only": True,
        }
        for source, target in (
            ("ability_id", "ability_id"), ("contract_source", "contract_source"),
            ("contract_version", "contract_version"), ("schema_hash", "ability_schema_hash"),
            ("verification_state", "contract_status"),
        ):
            if contract.get(source) and (
                source != "contract_version" or contract.get("ability_id")
            ):
                metadata[target] = str(contract[source])
        fragments = []
        # WordPress supplies the filtered block, review types and editorial instructions.
        if task != "editorial_notes":
            fragments.append("Generate the requested value for the registered Ability.")
        if "json_object" in constraints:
            fragments.append("Return one JSON object matching the Ability output schema.")
        if "single_value" in constraints:
            fragments.append("Return exactly one value, not a list of alternatives.")
        if "source_grounded" in constraints:
            fragments.append("Keep factual claims grounded in the supplied input and evidence.")
        if "no_new_numbers" in constraints:
            fragments.append("Do not introduce a number absent from the supplied input.")
        if "existing_terms_only" in constraints:
            fragments.append("Choose only from the supplied existing taxonomy candidates.")
        if task != "editorial_notes" and self._is_predominantly_cjk(prompt):
            fragments.append(
                "The scene is predominantly Simplified Chinese. Use Simplified Chinese, "
                "preserving technical identifiers and quotes."
            )
        if request.get("system_instruction"):
            fragments.append(str(request["system_instruction"]).strip())
        if prompt:
            fragments.append(f"Scene input:\n{prompt}")
        tokens = runtime_int(request.get("max_tokens"))
        if tokens <= 0:
            tokens = {"classification": 220, "transformation": 512, "analysis": 220}.get(
                family, 160
            )
        provider_input: dict[str, Any] = {
            "input": "\n\n".join(fragments), "text": prompt, "metadata": metadata,
            "max_output_tokens": tokens,
        }
        if "json_object" in constraints:
            schema = self._provider_json_output_schema(
                task=task, output_schema=self._dict_or_empty(contract.get("output_schema")),
            )
            metadata["ability_output_schema"] = schema
            provider_input["response_format"] = (
                {"type": "json_schema", "json_schema": {
                    "name": "wordpress_ability_output", "schema": schema, "strict": False,
                }} if schema else {"type": "json_object"}
            )
        temperature = request.get("temperature")
        if isinstance(temperature, (int, float)):
            provider_input["temperature"] = float(temperature)
        elif task == "editorial_notes":
            provider_input["temperature"] = 0.0
        return provider_input

    def _build_standard_text_generation_provider_input(
        self,
        *,
        scene_request: dict[str, Any],
    ) -> dict[str, Any]:
        """Forward the WordPress AI text model contract without task semantics.

        WordPress owns the Ability prompt, system instruction, output schema, and
        review/write flow. Cloud only supplies the provider-facing transport shape
        and bounded runtime metadata; it must not infer title, summary, rewrite,
        translation, or site-style semantics from the caller.
        """
        source_text = str(scene_request.get("source_text") or "").strip()
        system_instruction = str(scene_request.get("system_instruction") or "").strip()
        output_schema = self._dict_or_empty(scene_request.get("output_schema"))
        output_mime_type = str(scene_request.get("output_mime_type") or "").strip().lower()
        provider_input: dict[str, Any] = {
            "input": source_text,
            "text": source_text,
            "metadata": {
                "source_surface": "wordpress_ai_connector",
                "task": "text_generation",
                "suggestion_only": True,
            },
        }
        if system_instruction:
            # Internal provider input only; clients cannot submit messages or roles.
            messages = [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": source_text},
            ]
            provider_input["input"] = messages
        max_tokens = scene_request.get("max_tokens") or min(
            WP_AI_STANDARD_TEXT_MAX_TOKENS,
            max(512, (estimate_text_tokens(source_text) * 5 + 3) // 4 + 256),
        )
        provider_input["max_output_tokens"] = max_tokens
        if "temperature" in scene_request:
            provider_input["temperature"] = scene_request["temperature"]
        if output_schema:
            provider_input["metadata"]["ability_output_schema"] = output_schema
            provider_input["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "wordpress_ai_text_generation_output",
                    "schema": output_schema,
                    "strict": False,
                },
            }
        elif output_mime_type == "application/json":
            provider_input["response_format"] = {"type": "json_object"}
        if output_mime_type:
            provider_input["metadata"]["output_mime_type"] = output_mime_type
        return provider_input


    def apply_site_knowledge_reference(
        self,
        *,
        site_id: str,
        run_id: str,
        input_payload: dict[str, Any],
        provider_input: dict[str, Any],
        site_knowledge_for_run: Callable[[], SiteKnowledgeService],
    ) -> dict[str, Any]:
        operation_contract = self._dict_or_empty(input_payload.get("operation_contract"))
        scene_request = self._dict_or_empty(operation_contract.get("request"))
        task_contract = self._dict_or_empty(scene_request.get("task_contract"))
        if requires_evidence(task_contract):
            return self._apply_factual_evidence(
                site_id=site_id, run_id=run_id,
                scene_request=scene_request, provider_input=provider_input,
                site_knowledge_for_run=site_knowledge_for_run,
            )
        return provider_input

    def _apply_factual_evidence(
        self, *, site_id: str, run_id: str,
        scene_request: dict[str, Any], provider_input: dict[str, Any],
        site_knowledge_for_run: Callable[[], SiteKnowledgeService],
    ) -> dict[str, Any]:
        reference = self._dict_or_empty(scene_request.get("site_knowledge_reference"))
        if reference.get("enabled") is not True or reference.get("mode") != "site_factual_evidence":
            raise RuntimeExecutionContractError(
                "grounded_answer.reference_required", "Factual evidence must be enabled"
            )
        try:
            site_knowledge = site_knowledge_for_run()
            result = site_knowledge.execute(
                site_id=site_id, run_id=run_id,
                ability_name=SITE_KNOWLEDGE_SEARCH_ABILITY,
                contract_version=SITE_KNOWLEDGE_CONTRACTS[SITE_KNOWLEDGE_SEARCH_ABILITY],
                input_payload={
                    "query": str(scene_request.get("prompt") or "")[:1200],
                    "intent": "writing_context", "max_results": 6,
                    "write_posture": "suggestion_only",
                    "result_granularity": "chunk",
                    "filters": {"post_types": ["post", "page"], "status": ["publish"],
                                "source_types": ["post", "page"]},
                    "evidence_policy": {"min_score": 0.35, "required_sources": 1,
                                        "no_hit_policy": "abstain"},
                },
            )
            post_ids = [
                item["post_id"] for item in result.get("results", []) if isinstance(item, dict)
            ]
            metadata = site_knowledge.repository.grounding_metadata_for_post_ids(
                site_id=site_knowledge.text_site(site_id), post_ids=post_ids,
            )
        except Exception as error:
            raise RuntimeExecutionContractError(
                "grounded_answer.retrieval_failed", "Site evidence retrieval failed"
            ) from error
        pack = build_evidence_pack(result, metadata)
        return {
            **provider_input,
            "input": render_evidence_pack(pack) + "\n\n" + str(provider_input.get("input") or ""),
            "_grounded_context": pack,
        }


    def prepare_provider_output(
        self,
        *,
        input_payload: dict[str, Any],
        provider_output: dict[str, Any],
        grounded_context: dict[str, Any] | None = None,
        finish_reason: str | None = None,
    ) -> ProviderOutputDecision:
        """Judge WordPress output without mutating run state or persisting diagnostics."""
        normalization_input = {**input_payload}
        normalization_input.pop("_grounded_context", None)
        if grounded_context is not None:
            normalization_input["_grounded_context"] = grounded_context
        metadata = self._dict_or_empty(input_payload.get("metadata"))
        task = metadata.get("task")
        if task == "workspace_readonly":
            if provider_output.get("response_status") in ("incomplete", "failed", "cancelled"):
                return ProviderOutputDecision(
                    accepted=False,
                    output={},
                    error_code="provider.output_incomplete",
                    error_message="Workspace output is incomplete",
                )
            calls = provider_output.get("tool_calls")
            if finish_reason and finish_reason.lower() not in {
                "stop", "end_turn", "stop_sequence", "completed", "complete", "end",
                "tool_calls",
            }:
                return ProviderOutputDecision(
                    accepted=False,
                    output={},
                    error_code="provider.output_incomplete",
                    error_message="Workspace output is incomplete",
                )
            if finish_reason and finish_reason.lower() == "tool_calls" and (
                not isinstance(calls, list) or not calls
            ):
                return ProviderOutputDecision(
                    accepted=False,
                    output={},
                    error_code="provider.workspace_tool_call_invalid",
                    error_message="Workspace tool call result is empty",
                )
            if calls is not None:
                if not isinstance(calls, list) or not calls or len(calls) > 2:
                    return ProviderOutputDecision(
                        accepted=False,
                        output={},
                        error_code="provider.workspace_tool_count_invalid",
                        error_message="Workspace returned too many tool calls",
                    )
                identifier_choices: set[str] = set()
                declared = set()
                for tool in input_payload.get("tools", []):
                    if not isinstance(tool, dict):
                        continue
                    function = tool.get("function")
                    name = function.get("name") if isinstance(function, dict) else tool.get("name")
                    if isinstance(name, str) and name:
                        declared |= {name}
                    if name == WORKSPACE_IDENTIFIERS:
                        declaration = function if isinstance(function, dict) else tool
                        schema = declaration.get("parameters")
                        if isinstance(schema, dict):
                            try:
                                identifier_choices = workspace_identifier_choices(schema)
                            except WordPressOperationContractViolation:
                                identifier_choices = set()
                projected = []
                seen_call_ids = {
                    call.get("id")
                    for item in input_payload.get("input", [])
                    if isinstance(item, dict)
                    for call in item.get("tool_calls", [])
                    if isinstance(call, dict) and isinstance(call.get("id"), str)
                }
                for call in calls:
                    if (
                        not isinstance(call, dict)
                        or call.get("type") != "function"
                        or not isinstance(call.get("id"), str)
                        or not call["id"].strip()
                        or call.get("id") in seen_call_ids
                    ):
                        return ProviderOutputDecision(
                            accepted=False,
                            output={},
                            error_code="provider.workspace_tool_identity_invalid",
                            error_message="Workspace tool call is invalid",
                        )
                    function = call.get("function")
                    if (
                        not isinstance(function, dict)
                        or not isinstance(function.get("name"), str)
                        or not isinstance(function.get("arguments"), str)
                    ):
                        return ProviderOutputDecision(
                            accepted=False,
                            output={},
                            error_code="provider.workspace_tool_function_invalid",
                            error_message="Workspace tool call is invalid",
                        )
                    if function["name"] not in declared:
                        return ProviderOutputDecision(
                            accepted=False, output={},
                            error_code="provider.workspace_tool_undeclared",
                            error_message="Workspace tool was not declared",
                        )
                    try:
                        args = json.loads(
                            function["arguments"], parse_constant=_reject_non_json_constant
                        )
                    except (json.JSONDecodeError, ValueError):
                        return ProviderOutputDecision(
                            accepted=False,
                            output={},
                            error_code="provider.workspace_tool_arguments_json",
                            error_message="Workspace tool arguments are invalid",
                        )
                    if not isinstance(args, dict) or (
                        function["name"] == WORKSPACE_IDENTIFIERS
                        and not valid_identifier_arguments(args, identifier_choices)
                    ):
                        return ProviderOutputDecision(
                            accepted=False,
                            output={},
                            error_code="provider.workspace_tool_arguments_shape",
                            error_message="Workspace tool arguments are invalid",
                        )
                    projected.append(
                        {"id": call["id"], "name": function["name"], "arguments": args}
                    )
                    seen_call_ids |= {call["id"]}
                return ProviderOutputDecision(accepted=True, output={"function_calls": projected})
            text = self._extract_provider_output_text(provider_output)
            # A serialized tool frame is neither an answer nor an executable call.
            if not text or len(text) > 24000 or re.search(r"<[/]?｜｜DSML｜｜", text):
                return ProviderOutputDecision(
                    accepted=False,
                    output={},
                    error_code="provider.workspace_output_invalid",
                    error_message="Workspace returned no usable text",
                )
            return ProviderOutputDecision(accepted=True, output={"output_text": text})
        if task == "text_generation" and (
            provider_output.get("response_status") in ("incomplete", "failed", "cancelled")
            or (finish_reason and finish_reason.lower() not in {
                "stop", "end_turn", "stop_sequence", "completed", "complete", "end",
            })
        ):
            return ProviderOutputDecision(
                accepted=False, output={}, error_code="provider.output_incomplete",
                error_message="WordPress text output is incomplete",
                usage_context={"output_quality_reason": "output_incomplete"},
            )
        normalized = self.normalize_provider_output(
            provider_output, input_payload=normalization_input
        )
        if not normalized or (
            task == "alt_text_suggest"
            and self._looks_like_provider_reasoning(self._extract_provider_output_text(normalized))
        ):
            return ProviderOutputDecision(
                accepted=False, output={}, error_code="provider.output_quality_rejected",
                error_message="provider returned no usable WordPress AI connector output",
                usage_context={"output_quality_reason": "normalized_text_empty"},
            )
        return ProviderOutputDecision(accepted=True, output=normalized)

    def normalize_provider_output(
        self,
        output: dict[str, Any],
        *,
        input_payload: dict[str, Any],
    ) -> dict[str, Any]:
        metadata = input_payload.get("metadata")
        metadata = metadata if isinstance(metadata, dict) else {}
        task = str(metadata.get("task") or "").strip()
        constraints = {
            str(item).strip()
            for item in metadata.get("task_constraints", [])
            if isinstance(item, str) and str(item).strip()
        }
        output_text = self._extract_provider_output_text(output)
        pack = input_payload.get("_grounded_context")
        if isinstance(pack, dict):
            schema = self._dict_or_empty(metadata.get("ability_output_schema"))
            normalized_json = self._normalize_json_schema_output(output_text, output_schema=schema)
            return normalize_grounded_output(output, normalized_json, pack)
        if task == "text_generation":
            schema = self._dict_or_empty(metadata.get("ability_output_schema"))
            if schema or metadata.get("output_mime_type") == "application/json":
                try:
                    parsed = json.loads(output_text, parse_constant=_reject_non_json_constant)
                except (ValueError, RecursionError):
                    return {}
                if schema:
                    if not self._json_value_matches_schema(parsed, schema):
                        return {}
                elif not isinstance(parsed, dict):
                    return {}
            normalized_text = output_text.strip()
            if not normalized_text:
                return {}
            normalized = dict(output)
            normalized["output_text"] = normalized_text
            normalized["messages"] = [{"role": "assistant", "content": normalized_text}]
            normalized.pop("output", None)
            normalized.pop("response_status", None)
            return normalized
        if task == "alt_text_suggest":
            return self._normalize_alt_text_provider_output(
                output_text=output_text,
            )
        schema = self._dict_or_empty(metadata.get("ability_output_schema"))
        if "json_object" in constraints and schema:
            output_text = self._normalize_json_schema_output(output_text, output_schema=schema)
        if task == "editorial_notes":
            notes = self._parse_json_object(output_text)
            if notes is None or not isinstance(notes.get("suggestions"), list):
                return {}
            notes["suggestions"] = [
                item for item in notes["suggestions"]
                if isinstance(item, dict)
                and str(item.get("review_type") or "").lower().strip() in EDITORIAL_REVIEW_TYPES
            ]
            output_text = json.dumps(notes, ensure_ascii=False, separators=(",", ":"))
        if not output_text:
            return output if task == "image_editing" else {}
        normalized = dict(output)
        normalized["output_text"] = output_text
        normalized["messages"] = [{"role": "assistant", "content": output_text}]
        normalized.pop("output", None)
        normalized.pop("response_status", None)
        return normalized

    def _normalize_alt_text_provider_output(
        self,
        *,
        output_text: str,
    ) -> dict[str, Any]:
        if not output_text or contains_inline_media_transport(output_text):
            return {}
        text = self._strip_markdown(self._strip_reasoning_noise(output_text))
        text = re.split(
            r"\s+(?:说明|解释|理由|Explanation|Reasoning)\s*[:：]", text, maxsplit=1,
        )[0].strip()
        normalized_text = self._trim_incomplete_tail(self._truncate_text(text, limit=240))
        if not normalized_text or contains_inline_media_transport(normalized_text):
            return {}
        return {"output_text": normalized_text}


    @staticmethod
    def _provider_json_output_schema(
        *, task: str, output_schema: dict[str, object]
    ) -> dict[str, object]:
        """Add provider-only fields required by an Ability's execution parser."""
        if task != "editorial_notes" or not output_schema:
            return output_schema
        schema = json.loads(json.dumps(output_schema, ensure_ascii=False))
        properties = schema.get("properties")
        suggestions = properties.get("suggestions") if isinstance(properties, dict) else None
        item_schema = suggestions.get("items") if isinstance(suggestions, dict) else None
        if not isinstance(item_schema, dict):
            return schema
        item_schema.setdefault("type", "object")
        item_properties = item_schema.setdefault("properties", {})
        if not isinstance(item_properties, dict):
            item_properties = {}
            item_schema["properties"] = item_properties
        item_properties.setdefault("priority", {"type": "integer", "minimum": 1, "maximum": 5})
        required = item_schema.setdefault("required", ["review_type", "text", "priority"])
        if isinstance(required, list) and "priority" not in required:
            required.append("priority")
        return schema


    @staticmethod
    def _normalize_json_schema_output(
        output_text: str,
        *,
        output_schema: dict[str, object],
    ) -> str:
        """Accept only JSON that matches the Ability-owned root schema."""
        candidates = [output_text.strip()]
        fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", output_text, flags=re.S | re.I)
        if fenced:
            candidates.insert(0, fenced.group(1).strip())
        for candidate in candidates:
            try:
                parsed = json.loads(candidate)
                # Python accepts NaN/Infinity and overflowed exponents when
                # decoding. Reject them anywhere, including open object fields.
                normalized = json.dumps(
                    parsed,
                    ensure_ascii=False,
                    separators=(",", ":"),
                    allow_nan=False,
                )
            except ValueError:
                continue
            if WordPressOperationRuntime._json_value_matches_schema(parsed, output_schema):
                return normalized
        return ""


    @staticmethod
    def _json_value_matches_schema(value: object, schema: dict[str, object]) -> bool:
        schema_type = str(schema.get("type") or "")
        if schema_type == "object":
            if not isinstance(value, dict):
                return False
            required = schema.get("required")
            if isinstance(required, list) and any(
                isinstance(name, str) and name not in value for name in required
            ):
                return False
            properties = schema.get("properties")
            if isinstance(properties, dict):
                for key, child_schema in properties.items():
                    if key in value and isinstance(child_schema, dict):
                        if not WordPressOperationRuntime._json_value_matches_schema(
                            value[key], child_schema
                        ):
                            return False
            if schema.get("additionalProperties") is False and isinstance(properties, dict):
                if any(key not in properties for key in value):
                    return False
            return True
        if schema_type == "array":
            if not isinstance(value, list):
                return False
            minimum = schema.get("minItems")
            maximum = schema.get("maxItems")
            if isinstance(minimum, int) and len(value) < minimum:
                return False
            if isinstance(maximum, int) and len(value) > maximum:
                return False
            item_schema = schema.get("items")
            return not isinstance(item_schema, dict) or all(
                WordPressOperationRuntime._json_value_matches_schema(item, item_schema)
                for item in value
            )
        if schema_type == "string":
            if not isinstance(value, str):
                return False
            minimum = schema.get("minLength")
            maximum = schema.get("maxLength")
            if isinstance(minimum, int) and len(value) < minimum:
                return False
            if isinstance(maximum, int) and len(value) > maximum:
                return False
            enum = schema.get("enum")
            return not isinstance(enum, list) or value in enum
        if schema_type in {"integer", "number"}:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return False
            if schema_type == "integer" and not isinstance(value, int):
                return False
            if isinstance(value, float) and not math.isfinite(value):
                return False
            for keyword in ("minimum", "maximum"):
                if keyword not in schema:
                    continue
                bound = schema[keyword]
                if isinstance(bound, bool) or not isinstance(bound, (int, float)):
                    return False
                if isinstance(bound, float) and not math.isfinite(bound):
                    return False
                if keyword == "minimum" and value < bound:
                    return False
                if keyword == "maximum" and value > bound:
                    return False
            return True
        if schema_type == "boolean":
            return isinstance(value, bool)
        enum = schema.get("enum")
        if isinstance(enum, list) and value not in enum:
            return False
        return True


    def apply_managed_policy(
        self,
        merged_policy: dict[str, object],
        *,
        default_policy: dict[str, object],
        profile_id: str,
    ) -> dict[str, object]:
        if default_policy.get("managed_surface") != HOSTED_PROFILE_SURFACE:
            return merged_policy
        if any(default_policy.get(k) != v for k, v in HOSTED_PROFILE_CONTRACT.items()):
            raise RuntimeExecutionContractError(
                "runtime_profiles.managed_contract_invalid",
                (
                    "hosted runtime profile requires platform_kind=wordpress, "
                    "connector_id=wordpress_ai_connector, and "
                    f"operation_contract_version={WORDPRESS_OPERATION_CONTRACT}"
                ),
            )

        policy = dict(merged_policy)
        spec = WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID.get(profile_id)
        timeout_ms = model_timeout_ms(default_policy)
        timeout_seconds = max(1, int((timeout_ms + 999) / 1000))
        max_retries = model_max_retries(default_policy)
        task_group = str(default_policy.get("task_group") or (spec.group_id if spec else ""))
        routing_intent = str(
            default_policy.get("routing_intent") or (spec.routing_intent if spec else "")
        )
        # Both views describe the same limits; execution keeps millisecond precision.
        managed: dict[str, object] = {
            "timeout_seconds": timeout_seconds,
            "retry_max": max_retries,
            "managed_surface": HOSTED_PROFILE_SURFACE,
            **HOSTED_PROFILE_CONTRACT,
        }
        if task_group:
            managed["task_group"] = task_group
        if routing_intent:
            managed["routing_intent"] = routing_intent
        policy.update(managed)
        policy["timeout_ms"] = timeout_ms
        policy["max_retries"] = max_retries
        policy["allow_fallback"] = bool(default_policy.get("allow_fallback", True))
        execution_contract = policy.get("execution_contract")
        if isinstance(execution_contract, dict):
            policy["execution_contract"] = {**execution_contract, **managed}
        return policy

    def _build_alt_text_provider_input(
        self,
        *,
        scene_request: dict[str, Any],
        source_artifact: LoadedArtifactInput,
    ) -> dict[str, Any]:
        prompt = cast(str, scene_request["prompt"])
        encoded_image = base64.b64encode(source_artifact.content_bytes).decode("ascii")
        provider_image_url = f"data:{source_artifact.content_type};base64,{encoded_image}"
        # Only send user-relevant media context to the model. Internal task and
        # write-posture markers are runtime policy, not generation context; in
        # small vision models they consume reasoning budget and can suppress
        # the visible answer entirely.
        instruction = "Write one concise accessible alt-text sentence. Return only the sentence."
        # The image is the source of truth. Keep the provider prompt to the
        # user's request; filenames and titles remain available in the local
        # contract and are not needed to describe the pixels.
        context_text = "User request: " + prompt
        responses_content = [
            {"type": "input_text", "text": instruction},
            {"type": "input_text", "text": context_text},
            {"type": "input_image", "image_url": provider_image_url},
        ]
        requested_max_tokens = cast(int, scene_request.get("max_tokens", 96))
        # Keep enough room for a small vision model to finish its visible
        # sentence after any bounded internal prefix. The image itself is
        # already resized by Addon, so this remains inside the preview budget.
        # Small vision models may spend part of the response budget on hidden
        # visual reasoning before emitting the final alt text. Keep enough
        # headroom for both phases while the connector still projects only
        # the final text to WordPress.
        max_tokens = max(requested_max_tokens, 1536)
        return {
            "input": [{"role": "user", "content": responses_content}],
            "text": prompt,
            "max_output_tokens": max_tokens,
            "temperature": 0.0,
            "metadata": {
                "source_surface": "wordpress_ai_connector",
                "task": "alt_text_suggest",
                "suggestion_only": True,
            },
        }


    @staticmethod
    def _parse_json_object(output_text: str) -> dict[str, Any] | None:
        candidates = [output_text.strip()]
        fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", output_text, flags=re.S | re.I)
        if fenced:
            candidates.insert(0, fenced.group(1).strip())
        for candidate in candidates:
            try:
                parsed = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                return parsed
        return None


    @staticmethod
    def _extract_provider_output_text(output: dict[str, Any]) -> str:
        for key in ("output_text", "text", "content"):
            value = output.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        choices = output.get("choices")
        if isinstance(choices, list) and choices:
            choice = choices[0]
            if isinstance(choice, dict):
                text = choice.get("text")
                if isinstance(text, str) and text.strip():
                    return text.strip()
                message = choice.get("message")
                if isinstance(message, dict):
                    content = message.get("content")
                    if isinstance(content, str) and content.strip():
                        return content.strip()
        return ""


    @staticmethod
    def _strip_markdown(output_text: str) -> str:
        """Remove suggestion markdown without destroying identifier characters.

        A previous character-class wipe of [*_`]+ stripped underscores inside
        tokens such as NPCINK_ACCEPTANCE_PHASE1_20261126. Unwrap paired
        markdown and drop leftover asterisks or backticks only.
        """
        text = output_text.strip()
        text = re.sub(r"^```(?:json|text|markdown)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
        text = re.sub(r"(?m)^\s*#{1,6}\s*", "", text)
        text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
        text = re.sub(r"(?<![A-Za-z0-9])\*(?!\*)([^*]+?)\*(?![A-Za-z0-9*])", r"\1", text)
        # Consume code spans before interpreting any underscores inside them.
        text = re.sub(
            r"`([^`]+)`|(?<![A-Za-z0-9])_(?!_)([^_`]+?)_(?![A-Za-z0-9_])",
            lambda match: match.group(1) or match.group(2),
            text,
        )
        text = re.sub(r"[*`]+", "", text)
        text = re.sub(r"\s+", " ", text)
        return text.strip()


    @staticmethod
    def _strip_reasoning_noise(output_text: str) -> str:
        text = output_text.strip()
        text = re.sub(r"(?is)<think\b[^>]*>.*?</think>", " ", text)
        text = re.sub(r"(?is)^\s*<think\b[^>]*>.*?(?:\r?\n\s*\r?\n|$)", "", text)
        text = re.sub(
            r"(?is)^\s*(?:reasoning|explanation|analysis)\s*[:：].*?"
            r"(?:\r?\n\s*\r?\n|$)",
            "",
            text,
        )
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


    @staticmethod
    def _looks_like_provider_reasoning(output_text: str) -> bool:
        """Reject gateway messages that expose response-planning instructions."""
        return bool(
            re.match(
                r"(?is)^\s*(?:"
                r"we need (?:to )?(?:answer|return|respond)|"
                r"need (?:to )?(?:answer|return|respond)|"
                r"the user wants (?:a |an )?(?:title|summary|rewrite|answer)|"
                r"the task\s*[:：]|"
                r"content (?:is|of)\b|"
                r"language of\b|"
                r"must (?:answer|return|output)|"
                r"return (?:only|exactly)|"
                r"same language|language (?:is|:)|"
                r"do not mention (?:this )?(?:instruction|request)"
                r")\b",
                output_text,
            )
        )


    @staticmethod
    def _is_predominantly_cjk(text: str) -> bool:
        cjk_count = len(re.findall(r"[\u4e00-\u9fff]", text))
        latin_count = len(re.findall(r"[A-Za-z]", text))
        return cjk_count >= 4 and latin_count <= max(24, cjk_count * 2)


    @staticmethod
    def _trim_incomplete_tail(text: str) -> str:
        return re.sub(r"\s+\d+[.)、]?$", "", text).strip()


    @staticmethod
    def _truncate_text(text: str, *, limit: int) -> str:
        text = text.strip()
        if len(text) <= limit:
            return text
        candidate = text[:limit].rstrip()
        punctuation_index = max(
            candidate.rfind("。"),
            candidate.rfind("！"),
            candidate.rfind("？"),
            candidate.rfind("."),
            candidate.rfind("!"),
            candidate.rfind("?"),
        )
        if punctuation_index >= 80:
            return candidate[: punctuation_index + 1].strip()
        return candidate[: max(0, limit - 3)].rstrip("，,；;：:、 ") + "..."


    @staticmethod
    def _dict_or_empty(value: object | None) -> dict[str, object]:
        return value if isinstance(value, dict) else {}
