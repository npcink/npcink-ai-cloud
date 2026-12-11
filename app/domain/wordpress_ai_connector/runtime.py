from __future__ import annotations

import base64
import json
import math
import re
from collections.abc import Callable
from typing import Any, cast

from sqlalchemy.orm import Session

from app.adapters.providers.base import (
    ProviderAdapter,
    ProviderExecutionError,
    ProviderExecutionRequest,
    ProviderExecutionResult,
)
from app.adapters.providers.compatibility import estimate_text_tokens
from app.core.config import Settings
from app.domain.media_artifacts.input_loading import LoadedArtifactInput
from app.domain.runtime.errors import RuntimeExecutionContractError
from app.domain.runtime.provider_execution import ProviderOutputDecision
from app.domain.site_knowledge.contracts import (
    SITE_KNOWLEDGE_CONTRACTS,
    SITE_KNOWLEDGE_SEARCH_ABILITY,
)
from app.domain.site_knowledge.repository import SiteKnowledgeRepository
from app.domain.site_knowledge.service import SiteKnowledgeService
from app.domain.wordpress_ai_connector.contracts import (
    WORDPRESS_OPERATION_CONTRACT,
    WP_AI_STANDARD_TEXT_MAX_TOKENS,
    contains_inline_media_transport,
)
from app.domain.wordpress_ai_connector.grounded_context import (
    build_evidence_pack,
    normalize_grounded_output,
    render_evidence_pack,
    requires_evidence,
)
from app.domain.wordpress_ai_connector.routing_profiles import (
    resolve_wordpress_ai_connector_profile_spec,
)

EmbeddingUsageCallback = Callable[
    [str, ProviderExecutionRequest, ProviderExecutionResult | None, ProviderExecutionError | None],
    None,
]

def _reject_non_json_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


class WordPressOperationRuntime:
    """Adapts bounded WordPress capabilities and registered evidence requests."""

    def __init__(
        self,
        *,
        settings: Settings,
        providers: dict[str, ProviderAdapter],
    ) -> None:
        self.settings = settings
        self.providers = providers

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
        if task == "editorial_notes":
            fragments.append(
                "Review the supplied block and return strict JSON matching the Ability "
                "schema. Do not return Markdown or explanations. When review_types are "
                "provided and the block contains a clear readability, grammar, or "
                "accessibility issue, return a concrete suggestion. Use the requested "
                "review type and include review_type, text, and priority in each "
                "suggestion. If an objective issue is present, an empty suggestions array "
                "is invalid; return at least one actionable suggestion. An empty suggestions "
                "array is valid only when there is no material, objective issue. "
                "SEO/AEO/GEO review is paused. Review only readability, grammar, and "
                "accessibility; never return search-ranking or AI-visibility suggestions."
            )
            review_types = request.get("review_types")
            if isinstance(review_types, list) and review_types:
                fragments.append("Requested review types: " + ", ".join(map(str, review_types)))
        else:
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
        if self._is_predominantly_cjk(prompt):
            fragments.append(
                "The scene is predominantly Simplified Chinese. Use Simplified Chinese, "
                "preserving technical identifiers and quotes."
            )
        if request.get("system_instruction"):
            fragments.append(str(request["system_instruction"]).strip())
        if prompt:
            fragments.append(f"Scene input:\n{prompt}")
        tokens = self._coerce_int(request.get("max_tokens"), default=0)
        if tokens <= 0:
            tokens = {"classification": 220, "transformation": 512, "analysis": 220}.get(
                family, 160
            )
        provider_input: dict[str, Any] = {
            "input": "\n\n".join(fragments), "text": prompt, "metadata": metadata,
            "max_tokens": tokens, "max_output_tokens": tokens,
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
            provider_input["messages"] = messages
            provider_input["input"] = messages
        max_tokens = scene_request.get("max_tokens") or min(
            WP_AI_STANDARD_TEXT_MAX_TOKENS,
            max(512, (estimate_text_tokens(source_text) * 5 + 3) // 4 + 256),
        )
        provider_input.update(max_tokens=max_tokens, max_output_tokens=max_tokens)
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
        session: Session,
        input_payload: dict[str, Any],
        provider_input: dict[str, Any],
        embedding_usage_callback: EmbeddingUsageCallback,
    ) -> dict[str, Any]:
        operation_contract = self._dict_or_empty(input_payload.get("operation_contract"))
        scene_request = self._dict_or_empty(operation_contract.get("request"))
        task_contract = self._dict_or_empty(scene_request.get("task_contract"))
        if requires_evidence(task_contract):
            return self._apply_factual_evidence(
                site_id=site_id, run_id=run_id, session=session,
                scene_request=scene_request, provider_input=provider_input,
                embedding_usage_callback=embedding_usage_callback,
            )
        return provider_input

    def _apply_factual_evidence(
        self, *, site_id: str, run_id: str, session: Session,
        scene_request: dict[str, Any], provider_input: dict[str, Any],
        embedding_usage_callback: EmbeddingUsageCallback,
    ) -> dict[str, Any]:
        reference = self._dict_or_empty(scene_request.get("site_knowledge_reference"))
        if reference.get("enabled") is not True or reference.get("mode") != "site_factual_evidence":
            raise RuntimeExecutionContractError(
                "grounded_answer.reference_required", "Factual evidence must be enabled"
            )
        try:
            result = SiteKnowledgeService(
                session, settings=self.settings, providers=self.providers,
                embedding_usage_callback=embedding_usage_callback,
            ).execute(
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
            metadata = SiteKnowledgeRepository(session).grounding_metadata_for_post_ids(
                site_id=site_id, post_ids=post_ids,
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
                and str(item.get("review_type") or "").lower().strip() not in {"seo", "aeo", "geo"}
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
        if default_policy.get("managed_surface") != "hosted_runtime_profiles":
            return merged_policy
        if (
            default_policy.get("platform_kind") != "wordpress"
            or default_policy.get("connector_id") != "wordpress_ai_connector"
            or default_policy.get("operation_contract_version") != WORDPRESS_OPERATION_CONTRACT
        ):
            raise RuntimeExecutionContractError(
                "runtime_profiles.managed_contract_invalid",
                (
                    "hosted runtime profile requires platform_kind=wordpress, "
                    "connector_id=wordpress_ai_connector, and "
                    f"operation_contract_version={WORDPRESS_OPERATION_CONTRACT}"
                ),
            )

        policy = dict(merged_policy)
        spec = resolve_wordpress_ai_connector_profile_spec(profile_id)
        timeout_ms = max(1, self._coerce_int(default_policy.get("timeout_ms"), default=30_000))
        timeout_seconds = max(1, int((timeout_ms + 999) / 1000))
        max_retries = max(0, self._coerce_int(default_policy.get("max_retries"), default=0))
        task_group = str(default_policy.get("task_group") or (spec.group_id if spec else ""))
        routing_intent = str(
            default_policy.get("routing_intent") or (spec.routing_intent if spec else "")
        )
        platform_kind = "wordpress"
        connector_id = "wordpress_ai_connector"
        operation_contract_version = WORDPRESS_OPERATION_CONTRACT
        policy["timeout_ms"] = timeout_ms
        policy["timeout_seconds"] = timeout_seconds
        policy["max_retries"] = max_retries
        policy["retry_max"] = max_retries
        policy["allow_fallback"] = bool(default_policy.get("allow_fallback", True))
        policy["managed_surface"] = "hosted_runtime_profiles"
        policy["platform_kind"] = platform_kind
        policy["connector_id"] = connector_id
        policy["operation_contract_version"] = operation_contract_version
        if task_group:
            policy["task_group"] = task_group
        if routing_intent:
            policy["routing_intent"] = routing_intent

        execution_contract = policy.get("execution_contract")
        if isinstance(execution_contract, dict):
            execution_contract = dict(execution_contract)
            execution_contract["timeout_seconds"] = timeout_seconds
            execution_contract["retry_max"] = max_retries
            execution_contract["managed_surface"] = "hosted_runtime_profiles"
            execution_contract["platform_kind"] = platform_kind
            execution_contract["connector_id"] = connector_id
            execution_contract["operation_contract_version"] = operation_contract_version
            if task_group:
                execution_contract["task_group"] = task_group
            if routing_intent:
                execution_contract["routing_intent"] = routing_intent
            policy["execution_contract"] = execution_contract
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
        chat_content = [
            {"type": "text", "text": instruction},
            {"type": "text", "text": context_text},
            {"type": "image_url", "image_url": {"url": provider_image_url}},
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
            "messages": [{"role": "user", "content": chat_content}],
            "text": prompt,
            "max_tokens": max_tokens,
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
    def _coerce_int(value: object | None, *, default: int) -> int:
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return int(value)
        if isinstance(value, str):
            try:
                return int(value)
            except ValueError:
                return default
        return default


    @staticmethod
    def _dict_or_empty(value: object | None) -> dict[str, object]:
        return value if isinstance(value, dict) else {}
