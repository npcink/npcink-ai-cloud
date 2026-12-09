from __future__ import annotations

import base64
import binascii
import math
import re
import time
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.adapters.providers.base import (
    IMAGE_GENERATION_PROVIDER_ERROR_MESSAGE,
    VISION_PROVIDER_ERROR_MESSAGE,
    CatalogInstanceSeed,
    CatalogModelSeed,
    ProviderCatalogRefreshError,
    ProviderCatalogSnapshot,
    ProviderExecutionError,
    ProviderExecutionRequest,
    ProviderExecutionResult,
    ProviderMediaCandidate,
)
from app.adapters.providers.compatibility import (
    NormalizedProviderUsage,
    TokenCostEstimate,
    build_prompt_cache_key,
    estimate_token_cost,
    normalize_openai_usage,
    normalize_provider_error_code,
)
from app.adapters.providers.image_capabilities import (
    IMAGE_ENDPOINTS,
    image_capability_declarations,
)
from app.domain.hosted_model_defaults import GROK_IMAGINE_IMAGE_MODEL_ID
from app.domain.site_knowledge.vector_profile_contract import (
    SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID,
)

DEEPSEEK_MODEL_PRICING_PER_MILLION: dict[str, dict[str, float]] = {
    "deepseek-v4-flash": {
        "input_cache_hit": 0.0028,
        "input_cache_miss": 0.14,
        "output": 0.28,
    },
    "deepseek-chat": {
        "input_cache_hit": 0.0028,
        "input_cache_miss": 0.14,
        "output": 0.28,
    },
    "deepseek-reasoner": {
        "input_cache_hit": 0.0028,
        "input_cache_miss": 0.14,
        "output": 0.28,
    },
    "deepseek-v4-pro": {
        "input_cache_hit": 0.003625,
        "input_cache_miss": 0.435,
        "output": 0.87,
    },
}
MAX_UPSTREAM_ERROR_MESSAGE_CHARS = 4000
MAX_REQUEST_METADATA_ENTRIES = 16
MAX_REQUEST_METADATA_KEY_CHARS = 64
MAX_REQUEST_METADATA_VALUE_CHARS = 512
MAX_PROVIDER_IMAGE_COUNT = 4
MAX_PROVIDER_IMAGE_BYTES = 24 * 1024 * 1024
MAX_PROVIDER_IMAGE_TOTAL_BYTES = 64 * 1024 * 1024
MAX_PROVIDER_IMAGE_BASE64_CHARS = ((MAX_PROVIDER_IMAGE_BYTES + 2) // 3) * 4
MAX_PROVIDER_IMAGE_RESPONSE_BYTES = (((MAX_PROVIDER_IMAGE_TOTAL_BYTES + 2) // 3) * 4) + (
    1024 * 1024
)
ALLOWED_PROVIDER_IMAGE_RESPONSE_FORMATS = frozenset({"url", "b64_json"})
ALLOWED_REASONING_EFFORTS = frozenset({"none", "low", "medium", "high", "max"})
ALLOWED_MODEL_METADATA_OVERRIDE_FIELDS = frozenset(
    {
        "context_window",
        "feature",
        "endpoint_variant",
        "endpoint_variants",
        "image_capabilities",
        "image_response_format",
        "price_input",
        "price_output",
        "price_cache_read",
        "price_cache_write",
        "source",
        "revision",
    }
)
MAX_MODEL_METADATA_OVERRIDES = 100
ALLOWED_PROVIDER_IMAGE_USAGE_FIELDS = frozenset(
    {
        "cost",
        "cost_in_usd",
        "cost_in_usd_ticks",
        "image_count",
        "input_tokens",
        "output_tokens",
        "prompt_tokens",
        "total_tokens",
    }
)
SAMPLE_IMAGE_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010804000000b51c0c02"
    "0000000b4944415478da6364f80f00010501012718e3660000000049454e44ae426082"
)


def _truncate_upstream_error_message(value: str) -> str:
    if len(value) <= MAX_UPSTREAM_ERROR_MESSAGE_CHARS:
        return value
    return f"{value[:MAX_UPSTREAM_ERROR_MESSAGE_CHARS]}...[truncated]"


def _normalize_model_metadata_overrides(
    value: object,
) -> dict[str, dict[str, object]]:
    if not isinstance(value, dict):
        return {}
    normalized: dict[str, dict[str, object]] = {}
    for raw_model_id, raw_override in list(value.items())[:MAX_MODEL_METADATA_OVERRIDES]:
        model_id = str(raw_model_id or "").strip()
        if not model_id or len(model_id) > 191 or not isinstance(raw_override, dict):
            continue
        override: dict[str, object] = {}
        for raw_key, raw_value in raw_override.items():
            key = str(raw_key or "").strip()
            if key not in ALLOWED_MODEL_METADATA_OVERRIDE_FIELDS:
                continue
            if key == "context_window":
                if isinstance(raw_value, bool):
                    continue
                try:
                    context_window = int(raw_value)
                except (TypeError, ValueError):
                    continue
                if context_window > 0:
                    override[key] = context_window
                continue
            if key.startswith("price_"):
                if isinstance(raw_value, bool):
                    continue
                try:
                    price = float(raw_value)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(price) and price >= 0:
                    override[key] = price
                continue
            if key == "feature":
                feature = str(raw_value or "").strip().lower()
                if feature in {"embedding", "text", "vision", "image_generation"}:
                    override[key] = feature
                continue
            if key == "endpoint_variant":
                if raw_value in ("ollama_chat", "image_generations", "image_edits"):
                    override[key] = raw_value
                continue
            if key == "endpoint_variants":
                if (
                    isinstance(raw_value, list)
                    and 1 <= len(raw_value) <= 2
                    and all(item in ("image_generations", "image_edits") for item in raw_value)
                ):
                    override[key] = list(dict.fromkeys(raw_value))
                continue
            if key == "image_capabilities":
                if (
                    isinstance(raw_value, dict) and set(raw_value) == set(IMAGE_ENDPOINTS)
                    and all(isinstance(enabled, bool) for enabled in raw_value.values())
                ):
                    override[key] = dict(raw_value)
                continue
            if key == "image_response_format":
                response_format = str(raw_value or "").strip().lower()
                if response_format in (
                    ALLOWED_PROVIDER_IMAGE_RESPONSE_FORMATS | {"provider_default"}
                ):
                    override[key] = response_format
                continue
            text = str(raw_value or "").strip()
            if text:
                override[key] = text[:191]
        if not all(
            isinstance(override.get(evidence_key), str)
            and bool(str(override[evidence_key]).strip())
            for evidence_key in ("source", "revision")
        ):
            override.pop("feature", None)
            override.pop("endpoint_variant", None)
            override.pop("endpoint_variants", None)
            override.pop("image_response_format", None)
        if override:
            normalized[model_id] = override
    return normalized


def normalize_provider_output_hosts(value: Iterable[str]) -> tuple[str, ...]:
    """Normalize exact provider-owned hosts for private media fetch seams."""

    normalized_hosts: list[str] = []
    for raw_host in value:
        host = str(raw_host or "").strip().rstrip(".").lower()
        if (
            not host
            or any(character.isspace() for character in host)
            or any(marker in host for marker in ("://", "/", "*", "@", "?", "#", ":"))
        ):
            raise ValueError("provider output hosts must contain exact host names")
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError as error:
            raise ValueError(
                "provider output hosts must contain valid exact host names"
            ) from error
        if host not in normalized_hosts:
            normalized_hosts.append(host)
    return tuple(normalized_hosts)


def normalize_provider_image_output_hosts(value: Iterable[str]) -> tuple[str, ...]:
    """Backward-compatible image output host normalizer."""

    return normalize_provider_output_hosts(value)


class OpenAIProviderAdapter:
    provider_id = "openai"
    display_name = "OpenAI Compatible"
    adapter_type = "openai"

    def __init__(
        self,
        *,
        base_url: str = "https://api.openai.com/v1",
        api_key: str | None = None,
        organization: str | None = None,
        timeout_seconds: float = 30.0,
        sample_catalog_profile: str = "",
        app_name: str = "npcink-ai-cloud",
        allow_http_without_api_key: bool = False,
        allow_sample_catalog: bool = True,
        allow_sample_execution: bool = True,
        extra_headers: dict[str, str] | None = None,
        model_namespace_prefix: str = "",
        provider_label: str = "",
        image_output_hosts: Iterable[str] = (),
        image_response_format: str | None = None,
        default_reasoning_effort: str | None = None,
        prompt_cache_affinity_enabled: bool | None = None,
        model_metadata_overrides: object = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.organization = organization
        self.timeout_seconds = timeout_seconds
        self.sample_catalog_profile = str(sample_catalog_profile or "").strip().lower()
        self.app_name = app_name
        self.allow_http_without_api_key = allow_http_without_api_key
        self.allow_sample_catalog = allow_sample_catalog
        self.allow_sample_execution = allow_sample_execution
        self.extra_headers = {
            str(key).strip(): str(value).strip()
            for key, value in (extra_headers or {}).items()
            if str(key).strip() and str(value).strip()
        }
        self.model_namespace_prefix = str(model_namespace_prefix or "").strip().strip("/")
        self.provider_label = str(provider_label or "").strip()
        self.image_output_hosts = normalize_provider_image_output_hosts(image_output_hosts)
        normalized_image_response_format = str(image_response_format or "").strip().lower()
        if (
            normalized_image_response_format
            and normalized_image_response_format not in ALLOWED_PROVIDER_IMAGE_RESPONSE_FORMATS
        ):
            raise ValueError("image_response_format must be url or b64_json")
        self.image_response_format = normalized_image_response_format or None
        normalized_reasoning_effort = str(default_reasoning_effort or "").strip().lower()
        if (
            normalized_reasoning_effort
            and normalized_reasoning_effort not in ALLOWED_REASONING_EFFORTS
        ):
            raise ValueError(
                "default_reasoning_effort must be none, low, medium, high, or max"
            )
        self.default_reasoning_effort = normalized_reasoning_effort or None
        self.prompt_cache_affinity_enabled = (
            self.provider_id == "openai"
            if prompt_cache_affinity_enabled is None
            else bool(prompt_cache_affinity_enabled)
        )
        self._prompt_cache_key_supported = self.prompt_cache_affinity_enabled
        self.model_metadata_overrides = _normalize_model_metadata_overrides(
            model_metadata_overrides
        )
        if self.provider_label:
            self.display_name = self.provider_label
        self.transport = transport

    def fetch_catalog(self) -> ProviderCatalogSnapshot:
        if self._http_enabled:
            return self._fetch_http_catalog()
        if not self.allow_sample_catalog:
            raise ProviderCatalogRefreshError(
                self.provider_id,
                "credentials_unavailable",
                "provider catalog refresh requires configured upstream credentials",
            )

        return self._build_sample_catalog()

    def _build_sample_catalog(self) -> ProviderCatalogSnapshot:
        models = [
            CatalogModelSeed(
                model_id="gpt-4.1-mini",
                family="gpt-4.1",
                feature="text",
                status="available",
                context_window=128000,
                price_input=0.4,
                price_output=1.6,
                fallback_candidate=True,
                raw_json={"tier": "balanced"},
                instances=[
                    CatalogInstanceSeed(
                        instance_id="openai-us-east-text-economy",
                        endpoint_variant="chat_completions",
                        region="us-east",
                        capability_tags=["text", "economy"],
                        is_default=False,
                        weight=80,
                    ),
                    CatalogInstanceSeed(
                        instance_id="openai-us-east-text-balanced",
                        endpoint_variant="chat_completions",
                        region="us-east",
                        capability_tags=["text", "balanced"],
                        is_default=True,
                        weight=100,
                    ),
                    CatalogInstanceSeed(
                        instance_id="openai-us-east-text-quality",
                        endpoint_variant="responses",
                        region="us-east",
                        capability_tags=["text", "quality"],
                        is_default=False,
                        weight=120,
                    ),
                ],
            ),
            CatalogModelSeed(
                model_id="gpt-4.1",
                family="gpt-4.1",
                feature="vision",
                status="available",
                context_window=128000,
                price_input=2.0,
                price_output=8.0,
                fallback_candidate=False,
                raw_json={"tier": "quality"},
                instances=[
                    CatalogInstanceSeed(
                        instance_id="openai-us-east-vision-default",
                        endpoint_variant="responses",
                        region="us-east",
                        capability_tags=["vision", "default", "quality"],
                        is_default=True,
                        weight=100,
                    )
                ],
            ),
            CatalogModelSeed(
                model_id="text-embedding-3-small",
                family="text-embedding-3",
                feature="embedding",
                status="available",
                context_window=8192,
                price_input=0.02,
                price_output=0.0,
                fallback_candidate=False,
                raw_json={"tier": "embedding"},
                instances=[
                    CatalogInstanceSeed(
                        instance_id="openai-us-east-embed-default",
                        endpoint_variant="embeddings",
                        region="us-east",
                        capability_tags=["embedding", "default"],
                        is_default=True,
                        weight=100,
                    )
                ],
            ),
            CatalogModelSeed(
                model_id=GROK_IMAGINE_IMAGE_MODEL_ID,
                family="z-image",
                feature="image_generation",
                status="available",
                context_window=None,
                price_input=None,
                price_output=None,
                fallback_candidate=False,
                raw_json={
                    "tier": "quality",
                    "surface": "image_generation",
                },
                instances=[
                    CatalogInstanceSeed(
                        instance_id=f"openai-global-{self._slugify(GROK_IMAGINE_IMAGE_MODEL_ID)}",
                        endpoint_variant="image_generations",
                        region="global",
                        capability_tags=[
                            "image_generation",
                            "default",
                            "quality",
                            "z-image",
                        ],
                        is_default=True,
                        weight=120,
                    )
                ],
            ),
        ]

        if self.sample_catalog_profile == "free-gpt55":
            models.insert(
                0,
                CatalogModelSeed(
                    model_id="gpt-5.5",
                    family="gpt-5.5",
                    feature="text",
                    status="available",
                    context_window=256000,
                    price_input=0.0,
                    price_output=0.0,
                    fallback_candidate=True,
                    raw_json={
                        "tier": "quality",
                        "commercial_tier": "free",
                        "surface": "free_gpt55_tools",
                    },
                    instances=[
                        CatalogInstanceSeed(
                            instance_id="openai-global-free-gpt55",
                            endpoint_variant="responses",
                            region="global",
                            capability_tags=[
                                "text",
                                "quality",
                                "free-gpt55",
                                "hosted-free",
                            ],
                            is_default=True,
                            weight=140,
                        )
                    ],
                ),
            )

        return ProviderCatalogSnapshot(
            provider_id=self.provider_id,
            display_name=self.display_name,
            adapter_type=self.adapter_type,
            models=models,
        )

    def _fetch_http_catalog(self) -> ProviderCatalogSnapshot:
        try:
            with self._build_catalog_client() as client:
                response = client.get("/models")
                response.raise_for_status()
        except httpx.TimeoutException as error:
            raise ProviderCatalogRefreshError(
                self.provider_id, "timeout", "provider catalog refresh timed out"
            ) from error
        except httpx.HTTPStatusError as error:
            message = self._extract_http_error_message(error.response)
            raise ProviderCatalogRefreshError(
                self.provider_id,
                f"http_{error.response.status_code}",
                f"provider catalog refresh failed with {error.response.status_code}: {message}",
            ) from error
        except httpx.RequestError as error:
            raise ProviderCatalogRefreshError(
                self.provider_id,
                "network_error",
                f"provider catalog refresh network error: {error}",
            ) from error

        try:
            response_json = response.json()
        except ValueError as error:
            raise ProviderCatalogRefreshError(
                self.provider_id,
                "invalid_response",
                "provider catalog response was not valid JSON",
            ) from error
        raw_models = response_json.get("data") if isinstance(response_json, dict) else None
        if not isinstance(raw_models, list):
            raise ProviderCatalogRefreshError(
                self.provider_id,
                "invalid_response",
                "provider catalog response missing data list",
            )

        catalog_models: list[CatalogModelSeed] = []
        for raw_model in raw_models:
            model_seed = self._build_catalog_model_seed(raw_model)
            if model_seed is None:
                continue
            catalog_models.append(model_seed)

        if not catalog_models:
            raise ProviderCatalogRefreshError(
                self.provider_id,
                "invalid_response",
                "provider catalog refresh returned no usable models",
            )

        catalog_models.sort(key=self._catalog_sort_key)

        return ProviderCatalogSnapshot(
            provider_id=self.provider_id,
            display_name=self.display_name,
            adapter_type=self.adapter_type,
            models=catalog_models,
        )

    def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
        capability = next((
            name for name, endpoint in IMAGE_ENDPOINTS.items()
            if endpoint == request.endpoint_variant
        ), None)
        if capability:
            upstream_id = self._resolve_runtime_model_id(request.model_id)
            override = self.model_metadata_overrides.get(
                upstream_id, self.model_metadata_overrides.get(request.model_id, {}),
            )
            choices = override.get("image_capabilities")
            if isinstance(choices, dict) and choices.get(capability) is False:
                # A stale catalog/binding must not dispatch an operation the
                # operator just disabled, even if its next refresh fails.
                raise ProviderExecutionError(
                    "provider.invalid_request", "image capability disabled by operator",
                    retryable=False,
                )
        self._maybe_raise_simulated_error(request)
        if not self._http_enabled:
            if not self.allow_sample_execution:
                raise ProviderExecutionError(
                    "provider.auth_invalid",
                    "provider execution requires configured upstream credentials",
                )
            return self._execute_sample(request)

        return self._execute_http(request)

    @property
    def _http_enabled(self) -> bool:
        return bool(self.api_key) or self.allow_http_without_api_key

    def _build_http_headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "User-Agent": self.app_name,
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self.organization:
            headers["OpenAI-Organization"] = self.organization
        headers.update(self.extra_headers)
        return headers

    def _build_catalog_client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self.base_url,
            headers=self._build_http_headers(),
            timeout=max(self.timeout_seconds, 0.001),
            transport=self.transport,
        )

    def _execute_http(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
        endpoint_path, payload = self._build_http_request(request)
        result_request = request
        started_at = time.monotonic()

        try:
            with self._build_client(request.timeout_ms, request.endpoint_variant) as client:
                # A strict budget includes compatibility resends. The chat
                # rewrites also do not apply to probes or multipart image edits.
                response = (
                    self._post_provider_request(client, endpoint_path, payload)
                    if (
                        request.single_provider_attempt
                        or request.policy.get("capability_probe")
                        or request.endpoint_variant == "image_edits"
                    )
                    else self._post_with_compatibility_retry(client, endpoint_path, payload)
                )
                response.raise_for_status()
        except httpx.TimeoutException as error:
            raise ProviderExecutionError(
                "provider.timeout",
                f"provider call exceeded timeout budget for {request.instance_id}",
            ) from error
        except httpx.HTTPStatusError as error:
            upstream_error_message = self._extract_http_error_message(error.response)
            error_code = normalize_provider_error_code(
                self._map_http_status_error(error.response.status_code),
                message=upstream_error_message,
                error_type=self._extract_http_error_type(error.response),
                status_code=error.response.status_code,
            )
            error_message = (
                IMAGE_GENERATION_PROVIDER_ERROR_MESSAGE
                if result_request.endpoint_variant in {"image_generations", "image_edits"}
                else (
                    VISION_PROVIDER_ERROR_MESSAGE
                    if result_request.execution_kind == "vision"
                    else upstream_error_message
                )
            )
            raise ProviderExecutionError(
                error_code,
                error_message,
                retryable=error.response.status_code >= 500 or error.response.status_code == 429,
                usage_context={"upstream_http_status": error.response.status_code},
            ) from error
        except httpx.RequestError as error:
            raise ProviderExecutionError(
                "provider.network_error",
                str(error),
            ) from error

        try:
            response_json = response.json()
        except ValueError as error:
            raise ProviderExecutionError(
                "provider.output_contract_invalid",
                "provider response must be a JSON object",
            ) from error
        if not isinstance(response_json, dict):
            raise ProviderExecutionError(
                "provider.output_contract_invalid",
                "provider response must be a JSON object",
            )
        latency_ms = max(1, int((time.monotonic() - started_at) * 1000))
        result = self._build_http_result(result_request, response_json, latency_ms)
        if result_request.endpoint_variant in {"responses", "chat_completions", "ollama_chat"}:
            result.cache_affinity_applied = bool(
                payload.get("prompt_cache_key")
                and self._prompt_cache_key_supported
            )
        if result_request.endpoint_variant == "responses" and result.output.get(
            "response_status"
        ) in {"incomplete", "failed", "cancelled"}:
            raise ProviderExecutionError(
                "provider.output_contract_invalid",
                f"Responses response ended with {result.finish_reason}",
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                cost=result.cost,
                usage_context={
                    **result.usage_context(),
                    "response_status": result.output.get("response_status", "unknown"),
                },
            )
        return result

    def _post_with_compatibility_retry(
        self,
        client: httpx.Client,
        endpoint_path: str,
        payload: dict[str, Any],
    ) -> httpx.Response:
        response = self._post_provider_request(client, endpoint_path, payload)
        for _compatibility_attempt in range(3):
            if response.status_code != 400:
                break
            retry_payload = dict(payload)
            if (
                "prompt_cache_key" in payload
                and self._response_reports_unsupported_parameter(
                    response,
                    "prompt_cache_key",
                )
            ):
                retry_payload.pop("prompt_cache_key", None)
                self._prompt_cache_key_supported = False
            elif (
                "metadata" in payload
                and self._response_reports_unsupported_parameter(response, "metadata")
            ):
                retry_payload.pop("metadata", None)
            elif (
                "response_format" in payload
                and self._response_reports_unavailable_parameter(response, "response_format")
            ):
                # Some OpenAI-compatible runtimes advertise JSON mode but
                # reject the requested format at execution time. Retry once
                # without the transport hint; the Cloud output contract still
                # validates and normalizes the returned text.
                retry_payload.pop("response_format", None)
            elif (
                payload.get("temperature") != 1
                and self._response_requires_temperature_one(response)
            ):
                retry_payload["temperature"] = 1
            else:
                break
            payload = retry_payload
            response = self._post_provider_request(client, endpoint_path, payload)
        return response

    @staticmethod
    def _response_reports_unavailable_parameter(
        response: httpx.Response,
        parameter: str,
    ) -> bool:
        try:
            payload = response.json()
        except ValueError:
            return False
        error_payload = payload.get("error") if isinstance(payload, dict) else None
        values: list[object] = [error_payload]
        if isinstance(error_payload, dict):
            values.extend(
                [
                    error_payload.get("message"),
                    error_payload.get("param"),
                    error_payload.get("code"),
                    error_payload.get("type"),
                ]
            )
        needle = parameter.lower()
        return any(
            needle in str(value).lower()
            and any(
                marker in str(value).lower()
                for marker in ("unavailable", "not available", "unsupported")
            )
            for value in values
        )

    def _post_provider_request(
        self,
        client: httpx.Client,
        endpoint_path: str,
        payload: dict[str, Any],
    ) -> httpx.Response:
        if endpoint_path not in {"/images/generations", "/images/edits"}:
            return client.post(endpoint_path, json=payload)

        request_options: dict[str, Any] = {"json": payload}
        if endpoint_path == "/images/edits" and not self._uses_xai_json_image_edits():
            files = payload.get("_multipart_files")
            if not isinstance(files, list) or not files:
                raise ProviderExecutionError(
                    "provider.input_contract_invalid",
                    "image edit request requires one source image",
                )
            form = {key: value for key, value in payload.items() if key != "_multipart_files"}
            request_options = {"data": form, "files": files}

        with client.stream(
            "POST",
            endpoint_path,
            headers={"Accept-Encoding": "identity"},
            **request_options,
        ) as streamed_response:
            content_length = streamed_response.headers.get("content-length")
            if content_length is not None:
                try:
                    declared_length = int(content_length)
                except ValueError:
                    declared_length = 0
                if declared_length > MAX_PROVIDER_IMAGE_RESPONSE_BYTES:
                    raise ProviderExecutionError(
                        "provider.output_contract_invalid",
                        "image generation response exceeds the encoded response byte limit",
                    )

            response_content = bytearray()
            for chunk in streamed_response.iter_bytes():
                response_content.extend(chunk)
                if len(response_content) > MAX_PROVIDER_IMAGE_RESPONSE_BYTES:
                    raise ProviderExecutionError(
                        "provider.output_contract_invalid",
                        "image generation response exceeds the encoded response byte limit",
                    )
            return httpx.Response(
                status_code=streamed_response.status_code,
                headers=streamed_response.headers,
                content=bytes(response_content),
                request=streamed_response.request,
                extensions=streamed_response.extensions,
            )

    def _uses_xai_json_image_edits(self) -> bool:
        """xAI's image edit endpoint uses JSON ImageUrl inputs, not multipart."""
        try:
            return urlsplit(self.base_url).hostname == "api.x.ai"
        except ValueError:
            return False

    @staticmethod
    def _response_reports_unsupported_parameter(
        response: httpx.Response,
        parameter: str,
    ) -> bool:
        try:
            payload = response.json()
        except ValueError:
            return False
        error_payload = payload.get("error") if isinstance(payload, dict) else None
        values: list[object] = [error_payload]
        if isinstance(error_payload, dict):
            values.extend(
                [
                    error_payload.get("message"),
                    error_payload.get("param"),
                    error_payload.get("code"),
                    error_payload.get("type"),
                ]
            )
        values.append(payload)
        needle = parameter.lower()
        return any(
            needle in str(value).lower() and "unsupported" in str(value).lower()
            for value in values
        )

    @staticmethod
    def _response_requires_temperature_one(response: httpx.Response) -> bool:
        try:
            payload = response.json()
        except ValueError:
            return False
        error_payload = payload.get("error") if isinstance(payload, dict) else None
        message = (
            error_payload.get("message")
            if isinstance(error_payload, dict)
            else error_payload
        )
        normalized = str(message or "").strip().lower()
        return "temperature" in normalized and "only 1 is allowed" in normalized

    def _build_client(self, request_timeout_ms: int, endpoint_variant: str = "") -> httpx.Client:
        timeout_seconds = min(
            max(request_timeout_ms / 1000, 0.001),
            max(self.timeout_seconds, 0.001),
        )

        base_url = self.base_url
        if endpoint_variant in {"ollama_chat", "ollama_embeddings"} and base_url.endswith("/v1"):
            base_url = base_url[:-3]
        headers = self._build_http_headers()
        if endpoint_variant == "image_edits":
            # Let httpx set the matching JSON type or multipart boundary.
            headers = {
                key: value for key, value in headers.items() if key.lower() != "content-type"
            }
        return httpx.Client(
            base_url=base_url,
            headers=headers,
            timeout=timeout_seconds,
            transport=self.transport,
        )

    def _build_http_request(
        self,
        request: ProviderExecutionRequest,
    ) -> tuple[str, dict[str, Any]]:
        options = self._resolve_request_options(request.input_payload)
        runtime_model_id = self._resolve_runtime_model_id(request.model_id)
        if request.endpoint_variant == "ollama_embeddings":
            image = request.input_payload.get("image_base64")
            return "/api/embed", {
                "model": runtime_model_id,
                "input": {"image": image} if image else self._resolve_embedding_input(options),
                "truncate": False,
                # Keep the local development model warm between editor checks.
                # Other Ollama connections retain their existing residency.
                "keep_alive": (
                    "10m" if self.provider_id == SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID else "2m"
                ),
                "options": {"num_ctx": 8192},
            }
        if request.endpoint_variant == "embeddings":
            embedding_payload: dict[str, Any] = {
                "model": runtime_model_id,
                "input": self._resolve_embedding_input(options),
            }
            if isinstance(options.get("encoding_format"), str):
                embedding_payload["encoding_format"] = options["encoding_format"]
            return "/embeddings", embedding_payload

        if request.endpoint_variant == "image_edits":
            image_bytes = options.get("image_bytes")
            image_mime_type = options.get("image_mime_type")
            if not isinstance(image_bytes, bytes) or not image_bytes:
                raise ProviderExecutionError(
                    "provider.input_contract_invalid",
                    "image edit source bytes are required",
                )
            if not isinstance(image_mime_type, str) or not image_mime_type.strip():
                raise ProviderExecutionError(
                    "provider.input_contract_invalid",
                    "image edit source mime type is required",
                )
            image_payload: dict[str, Any] = {
                "model": runtime_model_id,
                "prompt": self._resolve_image_generation_prompt(options),
            }
            if self._uses_xai_json_image_edits():
                encoded_image = base64.b64encode(image_bytes).decode("ascii")
                image_payload["image"] = {
                    "url": f"data:{image_mime_type.strip()};base64,{encoded_image}"
                }
            else:
                image_payload["_multipart_files"] = [
                    (
                        "image",
                        (
                            str(options.get("image_filename") or "source-image"),
                            image_bytes,
                            image_mime_type.strip(),
                        ),
                    )
                ]
            self._apply_image_edit_request_options(
                image_payload, options, xai_json=self._uses_xai_json_image_edits()
            )
            return "/images/edits", image_payload

        if request.endpoint_variant == "image_generations":
            image_payload = {
                "model": runtime_model_id,
                "prompt": self._resolve_image_generation_prompt(options),
            }
            self._apply_image_generation_request_options(image_payload, options)
            return "/images/generations", image_payload

        if request.endpoint_variant == "ollama_chat":
            native_options: dict[str, Any] = {"num_predict": int(options.get("max_tokens", 512))}
            if isinstance(options.get("temperature"), (int, float)):
                native_options["temperature"] = options["temperature"]
            native_payload: dict[str, Any] = {
                "model": runtime_model_id,
                "messages": self._resolve_ollama_messages(options),
                "stream": False,
                "think": False,
                "options": native_options,
            }
            response_format = options.get("response_format")
            if isinstance(response_format, dict):
                if response_format.get("type") == "json_object":
                    native_payload["format"] = "json"
                elif response_format.get("type") == "json_schema":
                    schema = response_format.get("json_schema")
                    if isinstance(schema, dict) and isinstance(schema.get("schema"), dict):
                        native_payload["format"] = schema["schema"]
            return "/api/chat", native_payload

        if request.endpoint_variant == "responses":
            responses_payload: dict[str, Any] = {
                "model": runtime_model_id,
                "input": self._resolve_responses_input(options),
            }
            # Ollama's Qwen-VL models emit reasoning until the output budget is
            # exhausted unless thinking is explicitly disabled.  The OpenAI
            # compatible endpoint accepts this provider extension and keeps the
            # final text available to the WordPress vision contract.
            if "qwen3-vl" in runtime_model_id.lower():
                responses_payload["think"] = False
                responses_payload.pop("reasoning_effort", None)
                responses_payload.pop("reasoning", None)
                responses_payload.pop("max_reasoning_tokens", None)
            if isinstance(options.get("temperature"), (int, float)):
                responses_payload["temperature"] = options["temperature"]
            if isinstance(options.get("max_output_tokens"), int):
                responses_payload["max_output_tokens"] = options["max_output_tokens"]
            self._apply_responses_request_options(responses_payload, options)
            self._apply_deepseek_editor_reasoning_default(responses_payload, options, request)
            self._apply_prompt_cache_affinity(responses_payload, request)
            return "/responses", responses_payload

        chat_payload: dict[str, Any] = {
            "model": runtime_model_id,
            "messages": self._resolve_chat_messages(options),
        }
        if "qwen3-vl" in runtime_model_id.lower():
            chat_payload["think"] = False
            # Ollama's OpenAI-compatible Qwen-VL route uses `think` as the
            # provider switch. Do not send the generic reasoning fields as
            # they can re-enable hidden reasoning on older Ollama builds.
            chat_payload.pop("reasoning_effort", None)
            chat_payload.pop("reasoning", None)
            chat_payload.pop("max_reasoning_tokens", None)
        if isinstance(options.get("temperature"), (int, float)):
            chat_payload["temperature"] = options["temperature"]
        if isinstance(options.get("max_tokens"), int):
            chat_payload["max_tokens"] = options["max_tokens"]
        self._apply_chat_request_options(chat_payload, options)
        self._apply_deepseek_editor_reasoning_default(chat_payload, options, request)
        self._apply_prompt_cache_affinity(chat_payload, request)
        return "/chat/completions", chat_payload

    def _apply_deepseek_editor_reasoning_default(
        self,
        payload: dict[str, Any],
        options: dict[str, Any],
        request: ProviderExecutionRequest,
    ) -> None:
        metadata = request.input_payload.get("metadata")
        if (
            request.ability_name != "npcink-cloud/connector-runtime"
            or not isinstance(metadata, dict)
            or metadata.get("source_surface") != "wordpress_ai_connector"
            or metadata.get("task") not in {"title_generation", "excerpt_generation"}
            or self._normalize_deepseek_model_id(request.model_id)
            not in {"deepseek-flash", "deepseek-v4-flash", "deepseek-v4-pro"}
        ):
            return
        # Titles and excerpts need visible output within their short allowance;
        # DeepSeek's hidden reasoning can consume it before emitting any text.
        # Keep explicit request/provider choices;
        # only supply a task default using the endpoint's documented dialect.
        explicit_mode = options.get("thinking") is not None or any(
            key in payload for key in ("reasoning", "thinking")
        )
        extra = options.get("extra")
        if explicit_mode and not (isinstance(extra, dict) and "reasoning_effort" in extra):
            # Chat's generic provider default must not contradict an explicit
            # per-request mode (for example thinking=enabled with default none).
            payload.pop("reasoning_effort", None)
        if explicit_mode or "reasoning_effort" in payload:
            return
        if request.endpoint_variant == "responses":
            payload["reasoning"] = {"effort": self.default_reasoning_effort or "none"}
        else:
            payload["thinking"] = {"type": "disabled"}

    def _apply_prompt_cache_affinity(
        self,
        payload: dict[str, Any],
        request: ProviderExecutionRequest,
    ) -> None:
        if not self._prompt_cache_key_supported:
            return
        prompt_cache_key = build_prompt_cache_key(
            site_id=request.site_id,
            profile_id=request.profile_id,
            model_id=request.model_id,
            ability_name=request.ability_name,
            contract_version=request.contract_version,
            input_payload=request.input_payload,
        )
        if prompt_cache_key:
            payload["prompt_cache_key"] = prompt_cache_key

    def _build_http_result(
        self,
        request: ProviderExecutionRequest,
        response_json: dict[str, Any],
        latency_ms: int,
    ) -> ProviderExecutionResult:
        if request.endpoint_variant in {"embeddings", "ollama_embeddings"}:
            data = response_json.get("data")
            first_embedding = data[0] if isinstance(data, list) and data else {}
            embedding = (
                first_embedding.get("embedding") if isinstance(first_embedding, dict) else []
            )
            if request.endpoint_variant == "ollama_embeddings":
                vectors = response_json.get("embeddings")
                embedding = vectors[0] if isinstance(vectors, list) and len(vectors) == 1 else []
                response_json = {
                    **response_json,
                    "usage": {"prompt_tokens": response_json.get("prompt_eval_count", 0)},
                }
            usage = response_json.get("usage", {})
            normalized_usage = normalize_openai_usage(
                usage,
                input_field="prompt_tokens",
                output_field="completion_tokens",
            )
            cost_estimate = self._estimate_cost_details(
                request,
                normalized_usage,
                usage=usage,
            )
            output = {
                "embedding": embedding if isinstance(embedding, list) else [],
                "dimensions": len(embedding) if isinstance(embedding, list) else 0,
                "model_id": response_json.get("model", request.model_id),
                "requested_model_id": request.model_id,
                "reported_model_id": self._optional_string(response_json.get("model")),
                "usage": usage if isinstance(usage, dict) else {},
            }
            return ProviderExecutionResult(
                output=output,
                latency_ms=latency_ms,
                tokens_in=normalized_usage.total_input_tokens,
                tokens_out=normalized_usage.output_tokens,
                cost=cost_estimate.total_cost,
                uncached_input_tokens=normalized_usage.uncached_input_tokens,
                cache_read_tokens=normalized_usage.cache_read_tokens,
                cache_write_tokens=normalized_usage.cache_write_tokens,
                reasoning_tokens=normalized_usage.reasoning_tokens,
                cost_estimate_mode=cost_estimate.mode,
            )

        if request.endpoint_variant in {"image_generations", "image_edits"}:
            usage = response_json.get("usage", {})
            normalized_usage = normalize_openai_usage(
                usage,
                input_field="prompt_tokens",
                output_field="completion_tokens",
            )
            cost = self._extract_image_generation_cost(usage)
            usage_for_cost = usage if isinstance(usage, dict) else {}
            cost_estimate = self._estimate_cost_details(
                request,
                normalized_usage,
                usage=usage_for_cost,
            )
            resolved_cost = cost if cost > 0 else cost_estimate.total_cost
            cost_estimate_mode = "provider_reported" if cost > 0 else cost_estimate.mode
            try:
                media_candidates = self._build_image_media_candidates(response_json)
            except ProviderExecutionError as error:
                raise ProviderExecutionError(
                    error.error_code,
                    error.message,
                    retryable=error.retryable,
                    tokens_in=normalized_usage.total_input_tokens,
                    cost=resolved_cost,
                    usage_context={
                        **self._usage_context(normalized_usage),
                        "cost_estimate_mode": cost_estimate_mode,
                    },
                ) from error
            output = {
                "model_id": self._optional_string(response_json.get("model")) or request.model_id,
                "candidate_count": len(media_candidates),
                "usage": self._sanitize_image_generation_usage(usage),
            }
            if request.endpoint_variant == "image_edits":
                output["operation"] = "image.edit.v1"
            return ProviderExecutionResult(
                output=output,
                latency_ms=latency_ms,
                tokens_in=normalized_usage.total_input_tokens,
                tokens_out=normalized_usage.output_tokens,
                cost=resolved_cost,
                media_candidates=media_candidates,
                uncached_input_tokens=normalized_usage.uncached_input_tokens,
                cache_read_tokens=normalized_usage.cache_read_tokens,
                cache_write_tokens=normalized_usage.cache_write_tokens,
                reasoning_tokens=normalized_usage.reasoning_tokens,
                cost_estimate_mode=cost_estimate_mode,
            )

        if request.endpoint_variant == "ollama_chat":
            message = response_json.get("message")
            output_text = self._extract_message_content(message)
            usage = {
                "prompt_tokens": response_json.get("prompt_eval_count", 0),
                "completion_tokens": response_json.get("eval_count", 0),
            }
            normalized_usage = normalize_openai_usage(
                usage,
                input_field="prompt_tokens",
                output_field="completion_tokens",
            )
            cost_estimate = self._estimate_cost_details(
                request,
                normalized_usage,
                usage=usage,
            )
            return ProviderExecutionResult(
                output={
                    "output_text": output_text,
                    "messages": [message] if isinstance(message, dict) else [],
                    "model_id": response_json.get("model", request.model_id),
                    "requested_model_id": request.model_id,
                    "reported_model_id": self._optional_string(response_json.get("model")),
                    "usage": usage,
                },
                latency_ms=latency_ms,
                tokens_in=normalized_usage.total_input_tokens,
                tokens_out=normalized_usage.output_tokens,
                cost=cost_estimate.total_cost,
                finish_reason=str(
                    response_json.get("done_reason")
                    or ("stop" if response_json.get("done") is True else "unknown")
                ),
                reasoning_tokens=normalized_usage.reasoning_tokens,
                cost_estimate_mode=cost_estimate.mode,
            )

        if request.endpoint_variant == "responses":
            usage = response_json.get("usage", {})
            output_text = self._extract_responses_output_text(response_json)
            response_output = response_json.get("output")
            response_status = self._extract_responses_status(response_json)
            reported_model_id = self._optional_string(response_json.get("model"))
            output = {
                "output_text": output_text,
                "messages": [{"role": "assistant", "content": output_text}],
                # Keep the legacy model_id projection for existing callers, but
                # expose the two evidence values separately. A gateway's
                # reported model is not proof of the physical model used.
                "model_id": reported_model_id or request.model_id,
                "requested_model_id": request.model_id,
                "reported_model_id": reported_model_id,
                "response_status": response_status,
                "usage": usage if isinstance(usage, dict) else {},
            }
            if isinstance(response_output, list):
                output["output"] = self._sanitize_responses_output(response_output)
                tool_calls = self._extract_responses_tool_calls(response_output)
                if tool_calls:
                    output["tool_calls"] = tool_calls
                    output["messages"] = [
                        {
                            "role": "assistant",
                            "content": output_text,
                            "tool_calls": tool_calls,
                        }
                    ]
            normalized_usage = normalize_openai_usage(
                usage,
                input_field="input_tokens",
                output_field="output_tokens",
            )
            cost_estimate = self._estimate_cost_details(
                request,
                normalized_usage,
                usage=usage,
            )
            return ProviderExecutionResult(
                output=output,
                latency_ms=latency_ms,
                tokens_in=normalized_usage.total_input_tokens,
                tokens_out=normalized_usage.output_tokens,
                cost=cost_estimate.total_cost,
                finish_reason=self._extract_responses_finish_reason(response_json),
                uncached_input_tokens=normalized_usage.uncached_input_tokens,
                cache_read_tokens=normalized_usage.cache_read_tokens,
                cache_write_tokens=normalized_usage.cache_write_tokens,
                reasoning_tokens=normalized_usage.reasoning_tokens,
                cost_estimate_mode=cost_estimate.mode,
            )

        choices = response_json.get("choices")
        first_choice = choices[0] if isinstance(choices, list) and choices else {}
        message = first_choice.get("message") if isinstance(first_choice, dict) else {}
        usage = response_json.get("usage", {})
        output_text = self._extract_message_content(message)
        output = {
            "output_text": output_text,
            "messages": [message] if isinstance(message, dict) else [],
            "model_id": response_json.get("model", request.model_id),
            "requested_model_id": request.model_id,
            "reported_model_id": self._optional_string(response_json.get("model")),
            "usage": usage if isinstance(usage, dict) else {},
        }
        normalized_usage = normalize_openai_usage(
            usage,
            input_field="prompt_tokens",
            output_field="completion_tokens",
        )
        cost_estimate = self._estimate_cost_details(
            request,
            normalized_usage,
            usage=usage,
        )
        return ProviderExecutionResult(
            output=output,
            latency_ms=latency_ms,
            tokens_in=normalized_usage.total_input_tokens,
            tokens_out=normalized_usage.output_tokens,
            cost=cost_estimate.total_cost,
            finish_reason=(
                first_choice.get("finish_reason", "stop")
                if isinstance(first_choice, dict)
                else "stop"
            ),
            uncached_input_tokens=normalized_usage.uncached_input_tokens,
            cache_read_tokens=normalized_usage.cache_read_tokens,
            cache_write_tokens=normalized_usage.cache_write_tokens,
            reasoning_tokens=normalized_usage.reasoning_tokens,
            cost_estimate_mode=cost_estimate.mode,
        )

    def _build_image_media_candidates(
        self,
        response_json: dict[str, Any],
    ) -> tuple[ProviderMediaCandidate, ...]:
        raw_candidates = response_json.get("data")
        if not isinstance(raw_candidates, list):
            raw_candidates = response_json.get("images")
        if not isinstance(raw_candidates, list) or not raw_candidates:
            raise ProviderExecutionError(
                "provider.output_contract_invalid",
                "image generation response must contain a non-empty data or images list",
            )
        if len(raw_candidates) > MAX_PROVIDER_IMAGE_COUNT:
            raise ProviderExecutionError(
                "provider.output_contract_invalid",
                f"image generation response exceeds {MAX_PROVIDER_IMAGE_COUNT} candidates",
            )

        decoded_total = 0
        candidates: list[ProviderMediaCandidate] = []
        for index, raw_candidate in enumerate(raw_candidates, start=1):
            candidate_payload: dict[str, Any]
            if isinstance(raw_candidate, dict):
                candidate_payload = raw_candidate
            elif isinstance(raw_candidate, str):
                candidate_payload = {"url": raw_candidate}
            else:
                raise ProviderExecutionError(
                    "provider.output_contract_invalid",
                    f"image generation candidate {index} must be an object or URL string",
                )

            encoded_image = candidate_payload.get("b64_json")
            raw_source_url = candidate_payload.get("url")
            if encoded_image not in (None, "") and raw_source_url not in (None, ""):
                raise ProviderExecutionError(
                    "provider.output_contract_invalid",
                    f"image generation candidate {index} contains ambiguous media sources",
                )
            claimed_mime_type = self._optional_string(
                candidate_payload.get("mime_type") or candidate_payload.get("content_type")
            )
            revised_prompt = self._optional_string(candidate_payload.get("revised_prompt"))
            claimed_width = self._optional_positive_int(candidate_payload.get("width"))
            claimed_height = self._optional_positive_int(candidate_payload.get("height"))
            if encoded_image not in (None, ""):
                content_bytes = self._decode_provider_image_base64(encoded_image, index=index)
                decoded_total += len(content_bytes)
                if decoded_total > MAX_PROVIDER_IMAGE_TOTAL_BYTES:
                    raise ProviderExecutionError(
                        "provider.output_contract_invalid",
                        "image generation response exceeds the aggregate decoded byte limit",
                    )
                candidates.append(
                    ProviderMediaCandidate(
                        index=index,
                        content_bytes=content_bytes,
                        provider_connection_id=str(
                            getattr(self, "provider_connection_id", "") or ""
                        ),
                        claimed_mime_type=claimed_mime_type,
                        revised_prompt=revised_prompt,
                        claimed_width=claimed_width,
                        claimed_height=claimed_height,
                    )
                )
                continue

            source_url = self._validate_provider_image_url(
                raw_source_url,
                index=index,
            )
            candidates.append(
                ProviderMediaCandidate(
                    index=index,
                    source_url=source_url,
                    image_output_hosts=self.image_output_hosts,
                    provider_connection_id=str(
                        getattr(self, "provider_connection_id", "") or ""
                    ),
                    claimed_mime_type=claimed_mime_type,
                    revised_prompt=revised_prompt,
                    claimed_width=claimed_width,
                    claimed_height=claimed_height,
                )
            )

        return tuple(candidates)

    @staticmethod
    def _decode_provider_image_base64(value: object, *, index: int) -> bytes:
        if not isinstance(value, str) or not value:
            raise ProviderExecutionError(
                "provider.output_contract_invalid",
                f"image generation candidate {index} b64_json must be a non-empty string",
            )
        if len(value) > MAX_PROVIDER_IMAGE_BASE64_CHARS:
            raise ProviderExecutionError(
                "provider.output_contract_invalid",
                f"image generation candidate {index} exceeds the decoded byte limit",
            )
        try:
            content_bytes = base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError) as error:
            raise ProviderExecutionError(
                "provider.output_contract_invalid",
                f"image generation candidate {index} contains invalid Base64",
            ) from error
        if len(content_bytes) > MAX_PROVIDER_IMAGE_BYTES:
            raise ProviderExecutionError(
                "provider.output_contract_invalid",
                f"image generation candidate {index} exceeds the decoded byte limit",
            )
        return content_bytes

    @staticmethod
    def _validate_provider_image_url(value: object, *, index: int) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ProviderExecutionError(
                "provider.output_contract_invalid",
                f"image generation candidate {index} has no supported media source",
            )
        source_url = value.strip()
        try:
            parsed = urlsplit(source_url)
            parsed_port = parsed.port
        except ValueError as error:
            raise ProviderExecutionError(
                "provider.output_contract_invalid",
                f"image generation candidate {index} URL is invalid",
            ) from error
        if (
            parsed.scheme.lower() != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
            or (parsed_port is not None and parsed_port != 443)
        ):
            raise ProviderExecutionError(
                "provider.output_contract_invalid",
                f"image generation candidate {index} URL must be HTTPS",
            )
        return source_url

    @staticmethod
    def _optional_string(value: object) -> str:
        return value.strip() if isinstance(value, str) else ""

    @staticmethod
    def _optional_positive_int(value: object) -> int | None:
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            return None
        if isinstance(value, float) and not math.isfinite(value):
            return None
        try:
            normalized = int(value)
        except (OverflowError, TypeError, ValueError):
            return None
        return normalized if normalized > 0 else None

    @staticmethod
    def _sanitize_image_generation_usage(value: object) -> dict[str, int | float]:
        if not isinstance(value, dict):
            return {}
        return {
            key: item
            for key, item in value.items()
            if key in ALLOWED_PROVIDER_IMAGE_USAGE_FIELDS
            and isinstance(item, (int, float))
            and not isinstance(item, bool)
            and (not isinstance(item, float) or math.isfinite(item))
        }

    def _execute_sample(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
        source_text = self._collect_source_text(request.input_payload) or request.ability_name
        tokens_in = max(1, len(source_text.split()))
        latency_ms = 80 + (request.retry_count * 25)
        media_candidates: tuple[ProviderMediaCandidate, ...] = ()

        if request.execution_kind == "embedding":
            seed = sum(ord(character) for character in source_text)
            output = {
                "embedding": [
                    round(((seed + (index * 17)) % 1000) / 1000, 3) for index in range(4)
                ],
                "dimensions": 4,
                "model_id": request.model_id,
            }
            tokens_out = 0
            latency_ms += 10
        elif request.execution_kind == "image_generation":
            output = {
                "model_id": request.model_id,
                "candidate_count": 1,
            }
            media_candidates = (
                ProviderMediaCandidate(
                    index=1,
                    content_bytes=SAMPLE_IMAGE_PNG,
                    provider_connection_id=str(
                        getattr(self, "provider_connection_id", "") or ""
                    ),
                    claimed_mime_type="image/png",
                    revised_prompt=source_text,
                    claimed_width=1,
                    claimed_height=1,
                ),
            )
            tokens_out = 0
            latency_ms += 120
        elif request.execution_kind == "vision":
            output_text = f"[hosted:{request.model_id}] vision summary for {source_text}"
            output = {
                "output_text": output_text,
                "messages": [{"role": "assistant", "content": output_text}],
                "model_id": request.model_id,
            }
            tokens_out = max(1, len(output_text.split()))
            latency_ms += 25
        else:
            output_text = f"[hosted:{request.model_id}] {source_text}"
            output = {
                "output_text": output_text,
                "messages": [{"role": "assistant", "content": output_text}],
                "model_id": request.model_id,
            }
            tokens_out = max(1, len(output_text.split()))

        if request.timeout_ms > 0 and latency_ms > request.timeout_ms:
            raise ProviderExecutionError(
                "provider.timeout",
                f"provider call exceeded timeout budget for {request.instance_id}",
            )

        return ProviderExecutionResult(
            output=output,
            latency_ms=latency_ms,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost=self._estimate_cost(request, tokens_in, tokens_out),
            media_candidates=media_candidates,
        )

    def _resolve_request_options(self, payload: dict[str, Any]) -> dict[str, Any]:
        options: dict[str, Any] = {}
        nested_params = payload.get("params")
        if isinstance(nested_params, dict):
            options.update(nested_params)

        for key in (
            "messages",
            "input",
            "text",
            "encoding_format",
            "temperature",
            "max_tokens",
            "max_output_tokens",
            "top_p",
            "presence_penalty",
            "frequency_penalty",
            "response_format",
            "stop",
            "seed",
            "stream",
            "logit_bias",
            "stream_options",
            "metadata",
            "extra",
            "parallel_tool_calls",
            "max_completion_tokens",
            "n",
            "user",
            "tools",
            "tool_choice",
            "thinking",
            "prompt",
            "aspect_ratio",
            "resolution",
            "quality",
            "size",
            "image_bytes",
            "image_mime_type",
            "image_filename",
        ):
            if key in payload and key not in options:
                options[key] = payload[key]

        return options

    def _apply_chat_request_options(
        self,
        payload: dict[str, Any],
        options: dict[str, Any],
    ) -> None:
        self._apply_common_request_options(
            payload,
            options,
            include_provider_reasoning_defaults=True,
        )
        if isinstance(options.get("response_format"), dict):
            payload["response_format"] = options["response_format"]
        tools = self._normalize_chat_tools(options.get("tools"))
        if tools:
            payload["tools"] = tools
            tool_choice = self._normalize_chat_tool_choice(options.get("tool_choice"))
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice

    def _apply_responses_request_options(
        self,
        payload: dict[str, Any],
        options: dict[str, Any],
    ) -> None:
        self._apply_common_request_options(payload, options)
        response_format = self._normalize_responses_text_format(options.get("response_format"))
        if response_format is not None:
            payload["text"] = {"format": response_format}
        tools = self._normalize_responses_tools(options.get("tools"))
        if tools:
            payload["tools"] = tools
            tool_choice = self._normalize_responses_tool_choice(options.get("tool_choice"))
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice

    def _apply_common_request_options(
        self,
        payload: dict[str, Any],
        options: dict[str, Any],
        *,
        include_provider_reasoning_defaults: bool = False,
    ) -> None:
        for numeric_key in ("top_p", "presence_penalty", "frequency_penalty"):
            if isinstance(options.get(numeric_key), (int, float)):
                payload[numeric_key] = options[numeric_key]
        if isinstance(options.get("stop"), str):
            payload["stop"] = options["stop"]
        elif isinstance(options.get("stop"), list):
            payload["stop"] = options["stop"]
        if isinstance(options.get("seed"), int):
            payload["seed"] = options["seed"]
        if isinstance(options.get("stream"), bool):
            payload["stream"] = options["stream"]
        if isinstance(options.get("logit_bias"), dict):
            payload["logit_bias"] = options["logit_bias"]
        if isinstance(options.get("stream_options"), dict):
            payload["stream_options"] = options["stream_options"]
        metadata = self._normalize_request_metadata(options.get("metadata"))
        if metadata:
            payload["metadata"] = metadata
        if isinstance(options.get("extra"), dict):
            for key, value in options["extra"].items():
                if isinstance(key, str) and key not in payload:
                    payload[key] = value
        if (
            include_provider_reasoning_defaults
            and self.default_reasoning_effort
            and "reasoning_effort" not in payload
        ):
            effort = self.default_reasoning_effort
            # GPT-6.1 Sol rejects the connection-wide non-reasoning default.
            # Adapt only that inherited default; explicit request choices must
            # remain visible to the upstream, including invalid choices.
            is_gpt61_sol = re.fullmatch(
                r"gpt-6\.1-sol(?:-\d{4}-\d{2}-\d{2})?", str(payload.get("model", ""))
            ) is not None
            explicit_mode = options.get("thinking") is not None or any(
                key in payload for key in ("reasoning", "thinking")
            )
            if not (is_gpt61_sol and explicit_mode):
                payload["reasoning_effort"] = "low" if is_gpt61_sol and effort == "none" else effort
        if "parallel_tool_calls" in options:
            payload["parallel_tool_calls"] = bool(options.get("parallel_tool_calls"))
        if isinstance(options.get("max_completion_tokens"), int):
            payload["max_completion_tokens"] = options["max_completion_tokens"]
        if isinstance(options.get("n"), int):
            payload["n"] = options["n"]
        if isinstance(options.get("user"), str) and options["user"].strip():
            payload["user"] = options["user"].strip()

        reasoning = self._normalize_reasoning(options.get("thinking"))
        if reasoning is not None:
            payload["reasoning"] = reasoning
        if reasoning is not None and isinstance(reasoning.get("max_reasoning_tokens"), int):
            payload["max_reasoning_tokens"] = reasoning["max_reasoning_tokens"]

    def _apply_image_generation_request_options(
        self,
        payload: dict[str, Any],
        options: dict[str, Any],
    ) -> None:
        if isinstance(options.get("n"), int):
            payload["n"] = max(1, min(MAX_PROVIDER_IMAGE_COUNT, int(options["n"])))
        for key in (
            "aspect_ratio",
            "resolution",
            "quality",
            "size",
            "user",
        ):
            value = options.get(key)
            if isinstance(value, str) and value.strip():
                payload[key] = value.strip()
        model_id = str(payload["model"])
        model_override = self.model_metadata_overrides.get(
            model_id,
            self.model_metadata_overrides.get(self._namespace_catalog_model_id(model_id), {}),
        )
        response_format = model_override.get("image_response_format", self.image_response_format)
        if response_format and response_format != "provider_default":
            payload["response_format"] = response_format
        metadata = self._normalize_request_metadata(options.get("metadata"))
        if metadata:
            payload["metadata"] = metadata
        if isinstance(options.get("extra"), dict):
            for key, value in options["extra"].items():
                if isinstance(key, str) and key not in payload and key != "response_format":
                    payload[key] = value

    @staticmethod
    def _apply_image_edit_request_options(
        payload: dict[str, Any],
        options: dict[str, Any],
        *,
        xai_json: bool,
    ) -> None:
        if isinstance(options.get("n"), int):
            payload["n"] = max(1, min(MAX_PROVIDER_IMAGE_COUNT, int(options["n"])))
        for key in (("user",) if xai_json else ("size", "quality", "user")):
            value = options.get(key)
            if isinstance(value, str) and value.strip():
                payload[key] = value.strip()

    @staticmethod
    def _normalize_request_metadata(value: object) -> dict[str, str]:
        if not isinstance(value, dict):
            return {}

        normalized: dict[str, str] = {}
        for raw_key, raw_value in value.items():
            if len(normalized) >= MAX_REQUEST_METADATA_ENTRIES:
                break
            if not isinstance(raw_key, str):
                continue
            key = raw_key.strip()[:MAX_REQUEST_METADATA_KEY_CHARS]
            if not key:
                continue
            if isinstance(raw_value, bool):
                item = "true" if raw_value else "false"
            elif isinstance(raw_value, str):
                item = raw_value.strip()
            elif isinstance(raw_value, (int, float)):
                item = str(raw_value)
            else:
                continue
            if item:
                normalized[key] = item[:MAX_REQUEST_METADATA_VALUE_CHARS]
        return normalized

    def _resolve_image_generation_prompt(self, options: dict[str, Any]) -> str:
        prompt = options.get("prompt")
        if isinstance(prompt, str) and prompt.strip():
            return prompt.strip()
        text = options.get("text")
        if isinstance(text, str) and text.strip():
            return text.strip()
        input_value = options.get("input")
        if isinstance(input_value, str) and input_value.strip():
            return input_value.strip()
        messages = options.get("messages")
        if isinstance(messages, list):
            collected: list[str] = []
            for message in messages:
                if not isinstance(message, dict):
                    continue
                content = message.get("content")
                if isinstance(content, str) and content.strip():
                    collected.append(content.strip())
            if collected:
                return "\n".join(collected)
        return ""

    def _normalize_reasoning(self, value: object) -> dict[str, Any] | None:
        if not isinstance(value, dict):
            return None
        reasoning: dict[str, Any] = {}
        budget = value.get("budget")
        if isinstance(budget, str) and budget.strip():
            reasoning["effort"] = budget.strip()
        max_reasoning_tokens = value.get("max_reasoning_tokens")
        if isinstance(max_reasoning_tokens, int) and max_reasoning_tokens > 0:
            reasoning["max_reasoning_tokens"] = max_reasoning_tokens
        return reasoning or None

    def _normalize_chat_tools(self, value: object) -> list[dict[str, Any]]:
        if not isinstance(value, list):
            return []
        return [tool for tool in value if isinstance(tool, dict)]

    def _normalize_chat_tool_choice(self, value: object) -> str | dict[str, Any] | None:
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            return value
        return None

    def _normalize_responses_tools(self, value: object) -> list[dict[str, Any]]:
        if not isinstance(value, list):
            return []
        normalized: list[dict[str, Any]] = []
        for tool in value:
            if not isinstance(tool, dict):
                continue
            tool_type = str(tool.get("type") or "").strip()
            function_payload = tool.get("function")
            if tool_type == "function" and isinstance(function_payload, dict):
                normalized_tool = {
                    "type": "function",
                    "name": function_payload.get("name"),
                    "description": function_payload.get("description"),
                    "parameters": function_payload.get("parameters"),
                }
                if "strict" in function_payload:
                    normalized_tool["strict"] = function_payload.get("strict")
                normalized.append(
                    {
                        key: value
                        for key, value in normalized_tool.items()
                        if value is not None and value != ""
                    }
                )
                continue
            normalized.append(tool)
        return normalized

    def _normalize_responses_tool_choice(self, value: object) -> str | dict[str, Any] | None:
        if isinstance(value, str) and value.strip():
            return value.strip()
        if not isinstance(value, dict):
            return None
        if str(value.get("type") or "").strip() != "function":
            return value
        function_payload = value.get("function")
        if isinstance(function_payload, dict):
            name = str(function_payload.get("name") or "").strip()
            if name:
                return {"type": "function", "name": name}
        name = str(value.get("name") or "").strip()
        if name:
            return {"type": "function", "name": name}
        return value

    def _normalize_responses_text_format(self, value: object) -> dict[str, Any] | None:
        if isinstance(value, dict) and value:
            if value.get("type") == "json_schema" and isinstance(
                value.get("json_schema"),
                dict,
            ):
                return {
                    **value["json_schema"],
                    "type": "json_schema",
                }
            return value
        if isinstance(value, str) and value.strip():
            return {"type": value.strip()}
        return None

    def _extract_responses_tool_calls(self, output: list[Any]) -> list[dict[str, Any]]:
        tool_calls: list[dict[str, Any]] = []
        for item in output:
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("type") or "").strip()
            if item_type not in {"function_call", "custom_tool_call"}:
                continue
            tool_call = {
                "id": item.get("id") or item.get("call_id") or "",
                "type": "function",
                "function": {
                    "name": item.get("name") or "",
                    "arguments": item.get("arguments")
                    or item.get("input")
                    or item.get("arguments_json")
                    or "",
                },
            }
            tool_calls.append(tool_call)
        return tool_calls

    def _build_catalog_model_seed(
        self,
        payload: Any,
    ) -> CatalogModelSeed | None:
        if not isinstance(payload, dict):
            return None

        model_id = payload.get("id")
        if not isinstance(model_id, str) or not model_id:
            return None
        catalog_model_id = self._namespace_catalog_model_id(model_id)
        metadata_override = self.model_metadata_overrides.get(
            model_id,
            self.model_metadata_overrides.get(catalog_model_id, {}),
        )
        effective_payload = {
            **payload,
            **{
                key: value
                for key, value in metadata_override.items()
                if key not in {"source", "revision"}
            },
        }

        feature = self._infer_catalog_feature(model_id, effective_payload)
        image_declarations = image_capability_declarations(
            payload, metadata_override, image_feature=feature == "image_generation",
        )
        if any(item["supported"] for item in image_declarations.values()):
            feature = "image_generation"
        tier = self._infer_catalog_tier(model_id, feature, effective_payload)
        region = self._infer_catalog_region(effective_payload)
        status = self._infer_catalog_status(effective_payload)
        is_deprecated = self._infer_catalog_deprecated(status, effective_payload)
        endpoint_variant = self._select_catalog_endpoint_variant(feature, tier)
        if feature == "vision" and "qwen3-vl" in model_id.lower():
            endpoint_variant = "chat_completions"
        # Native Ollama transport is an explicit operator declaration, never
        # inferred from a model name or an untrusted upstream catalog field.
        if feature in {"text", "vision"} and metadata_override.get(
            "endpoint_variant"
        ) == "ollama_chat":
            endpoint_variant = "ollama_chat"
        endpoint_variants = [endpoint_variant]
        if feature == "image_generation":
            endpoint_variants = [
                variant for capability, variant in IMAGE_ENDPOINTS.items()
                if image_declarations[capability]["supported"]
            ]
        runtime_pricing = self._runtime_cache_pricing(effective_payload)
        override_evidence = {
            key: metadata_override[key]
            for key in ("source", "revision")
            if key in metadata_override
        }

        return CatalogModelSeed(
            model_id=catalog_model_id,
            family=self._infer_catalog_family(model_id),
            feature=feature,
            status=status,
            context_window=self._coerce_int(
                self._lookup_nested(
                    effective_payload,
                    ("context_window",),
                    ("context_length",),
                    ("max_context_tokens",),
                    ("metadata", "context_window"),
                    ("metadata", "context_length"),
                )
            ),
            price_input=self._coerce_float(
                self._lookup_nested(
                    effective_payload,
                    ("price_input",),
                    ("pricing", "input"),
                    ("pricing", "input_per_million"),
                    ("metadata", "price_input"),
                )
            ),
            price_output=self._coerce_float(
                self._lookup_nested(
                    effective_payload,
                    ("price_output",),
                    ("pricing", "output"),
                    ("pricing", "output_per_million"),
                    ("metadata", "price_output"),
                )
            ),
            is_deprecated=is_deprecated,
            fallback_candidate=(
                feature == "text"
                and tier in {"economy", "balanced"}
                and status == "available"
                and not is_deprecated
            ),
            raw_json={
                "catalog_source": "provider_api",
                "tier": tier,
                "owned_by": payload.get("owned_by"),
                "upstream_model_id": model_id,
                "image_capability_declarations": image_declarations,
                **({"runtime_pricing": runtime_pricing} if runtime_pricing else {}),
                **(
                    {"operator_metadata_override": override_evidence}
                    if override_evidence
                    else {}
                ),
            },
            instances=[
                CatalogInstanceSeed(
                    instance_id=(
                        f"{self._slugify(self.provider_id)}-"
                        f"{self._slugify(region)}-"
                        f"{self._slugify(catalog_model_id)}"
                        + (
                            f"-{self._slugify(variant)}"
                            if variant == "image_edits"
                            and metadata_override.get("endpoint_variant") != "image_edits"
                            else ""
                        )
                    ),
                    endpoint_variant=variant,
                    region=region,
                    capability_tags=self._build_catalog_capability_tags(
                        model_id,
                        feature,
                        tier,
                        effective_payload,
                    ),
                    is_default=True,
                    weight=self._catalog_weight_for_tier(tier),
                )
                for variant in endpoint_variants
            ],
        )

    def build_configured_catalog_candidate(self, model_id: str) -> CatalogModelSeed | None:
        """Reuse declarations for enabled models missing from a partial list."""
        upstream_id = self._resolve_runtime_model_id(model_id)
        seed = self._build_catalog_model_seed({"id": upstream_id})
        if seed is None:
            return None
        seed.raw_json = {
            **(seed.raw_json or {}),
            "catalog_source": "configured_selection",
            "upstream_status": "missing_from_latest_catalog",
        }
        for instance in seed.instances:
            instance.health_status = "unknown"
            instance.is_default = False
            instance.capability_tags = [
                *instance.capability_tags, "configured_candidate", "upstream_missing",
            ]
        return seed

    def _runtime_cache_pricing(self, payload: dict[str, Any]) -> dict[str, float]:
        cache_read = self._coerce_float(
            self._lookup_nested(
                payload,
                ("price_cache_read",),
                ("pricing", "cache_read"),
                ("pricing", "cache_read_per_million"),
                ("metadata", "price_cache_read"),
            )
        )
        cache_write = self._coerce_float(
            self._lookup_nested(
                payload,
                ("price_cache_write",),
                ("pricing", "cache_write"),
                ("pricing", "cache_write_per_million"),
                ("metadata", "price_cache_write"),
            )
        )
        return {
            key: value
            for key, value in (
                ("cache_read", cache_read),
                ("cache_write", cache_write),
            )
            if value is not None
        }

    def _catalog_sort_key(self, model_seed: CatalogModelSeed) -> tuple[int, int, str]:
        feature_rank = {"text": 0, "vision": 1, "image_generation": 2, "embedding": 3}.get(
            model_seed.feature,
            99,
        )
        tier = "default"
        if model_seed.raw_json:
            raw_tier = model_seed.raw_json.get("tier")
            if isinstance(raw_tier, str):
                tier = raw_tier
        tier_rank = {"economy": 0, "balanced": 1, "quality": 2, "default": 3}.get(
            tier,
            99,
        )
        return (feature_rank, tier_rank, model_seed.model_id)

    def _infer_catalog_feature(self, model_id: str, payload: dict[str, Any]) -> str:
        model_key = model_id.lower()
        explicit_feature = self._lookup_nested(
            payload,
            ("feature",),
            ("type",),
            ("metadata", "feature"),
        )
        if isinstance(explicit_feature, str):
            normalized_feature = explicit_feature.strip().lower()
            if normalized_feature in {"embedding", "text", "vision", "image_generation"}:
                return normalized_feature
            if normalized_feature in {"image", "images"}:
                return "image_generation"

        mode = self._lookup_nested(payload, ("mode",), ("metadata", "mode"))
        if isinstance(mode, str) and mode.strip().lower() in {
            "image",
            "image_generation",
        }:
            return "image_generation"

        image_generation_keywords = (
            "grok-imagine",
            "image-quality",
            "gpt-image",
            "kolors",
            "qwen-image",
            "z-image",
            "ernie-image",
            "image-generation",
        )
        if any(keyword in model_key for keyword in image_generation_keywords):
            return "image_generation"

        output_modalities = set(self._collect_catalog_output_modalities(payload))
        if "image" in output_modalities:
            return "image_generation"

        capability_values = set(self._collect_catalog_capability_values(payload))
        if capability_values.intersection({"embedding", "embeddings"}):
            return "embedding"
        if "image_generation" in capability_values:
            return "image_generation"

        if "embedding" in model_key or self._looks_like_embedding_model(model_key):
            return "embedding"

        modalities = set(self._collect_catalog_modalities(payload))
        if "image" in modalities or "vision" in modalities:
            return "vision"

        if any(
            keyword in model_key
            for keyword in ("vision", "multimodal", "omni", "qwen3-vl", "-vl", ":vl")
        ):
            return "vision"

        return "text"

    def _looks_like_embedding_model(self, model_key: str) -> bool:
        tokens = [token for token in re.split(r"[^a-z0-9]+", model_key) if token]
        return "bge" in tokens

    def _infer_catalog_tier(
        self,
        model_id: str,
        feature: str,
        payload: dict[str, Any],
    ) -> str:
        explicit_tier = self._lookup_nested(
            payload,
            ("tier",),
            ("metadata", "tier"),
            ("raw", "tier"),
        )
        if isinstance(explicit_tier, str):
            normalized_tier = explicit_tier.strip().lower()
            if normalized_tier in {"economy", "balanced", "quality", "default"}:
                return normalized_tier

        if feature == "embedding":
            return "default"
        if feature in {"vision", "image_generation"}:
            return "quality"

        model_key = model_id.lower()
        economy_keywords = ("nano", "small", "haiku", "flash-lite", "chat")
        balanced_keywords = ("mini", "medium", "flash", "turbo", "v3")
        quality_keywords = (
            "gpt-5",
            "gpt-4.5",
            "gpt-4.1",
            "gpt-4o",
            "o1",
            "o3",
            "opus",
            "sonnet",
            "pro",
            "large",
            "r1",
            "reasoner",
        )

        if any(keyword in model_key for keyword in economy_keywords):
            return "economy"
        if any(keyword in model_key for keyword in balanced_keywords):
            return "balanced"
        if any(keyword in model_key for keyword in quality_keywords):
            return "quality"
        return "balanced"

    def _infer_catalog_family(self, model_id: str) -> str:
        normalized = model_id.strip().lower()
        if not normalized:
            return model_id

        parts = [part for part in re.split(r"[-_]", normalized) if part]
        if "embedding" in parts:
            embedding_index = parts.index("embedding")
            family_parts = parts[: min(len(parts), embedding_index + 2)]
            if len(family_parts) >= 2:
                return "-".join(family_parts)
        if len(parts) >= 2 and any(character.isdigit() for character in parts[1]):
            return "-".join(parts[:2])
        if parts:
            return parts[0]
        return model_id

    def _namespace_catalog_model_id(self, model_id: str) -> str:
        normalized = str(model_id or "").strip()
        if not normalized or not self.model_namespace_prefix:
            return normalized
        prefix = f"{self.model_namespace_prefix}/"
        if normalized.lower().startswith(prefix.lower()):
            return normalized
        return f"{self.model_namespace_prefix}/{normalized}"

    def _resolve_runtime_model_id(self, model_id: str) -> str:
        normalized = str(model_id or "").strip()
        if not normalized or not self.model_namespace_prefix:
            return normalized
        prefix = f"{self.model_namespace_prefix}/"
        if normalized.lower().startswith(prefix.lower()):
            return normalized[len(prefix) :]
        return normalized

    def _infer_catalog_region(self, payload: dict[str, Any]) -> str:
        region = self._lookup_nested(
            payload,
            ("region",),
            ("metadata", "region"),
            ("deployment", "region"),
        )
        if isinstance(region, str) and region.strip():
            return self._slugify(region)
        return "global"

    def _infer_catalog_status(self, payload: dict[str, Any]) -> str:
        status = self._lookup_nested(
            payload,
            ("status",),
            ("metadata", "status"),
        )
        if isinstance(status, str) and status.strip():
            normalized = status.strip().lower()
            if normalized in {"available", "unavailable", "deprecated"}:
                return "deprecated" if normalized == "deprecated" else normalized

        if payload.get("archived") is True:
            return "unavailable"
        return "available"

    def _infer_catalog_deprecated(
        self,
        status: str,
        payload: dict[str, Any],
    ) -> bool:
        if status == "deprecated":
            return True
        deprecated = self._lookup_nested(
            payload,
            ("deprecated",),
            ("metadata", "deprecated"),
        )
        return deprecated is True

    def _select_catalog_endpoint_variant(self, feature: str, tier: str) -> str:
        if feature == "embedding":
            return "embeddings"
        if feature == "image_generation":
            return "image_generations"
        if feature == "vision" or tier == "quality":
            return "responses"
        return "chat_completions"

    def _build_catalog_capability_tags(
        self,
        model_id: str,
        feature: str,
        tier: str,
        payload: dict[str, Any],
    ) -> list[str]:
        tags: list[str] = [feature]
        if feature == "embedding":
            tags.append("default")
        elif feature == "image_generation":
            tags.extend(["default", "quality"])
        elif feature == "vision":
            tags.extend(["default", "quality"])
        else:
            tags.append(tier)

        explicit_tags = self._lookup_nested(
            payload,
            ("capability_tags",),
            ("metadata", "capability_tags"),
        )
        feature_override = self.model_metadata_overrides.get(
            model_id,
            self.model_metadata_overrides.get(self._namespace_catalog_model_id(model_id), {}),
        ).get("feature")
        if isinstance(explicit_tags, list):
            for tag in explicit_tags:
                if not isinstance(tag, str) or not tag or tag in tags:
                    continue
                if (
                    feature_override
                    and tag in {"text", "vision", "embedding", "image_generation"}
                    and tag != feature
                ):
                    continue
                tags.append(tag)

        model_key = str(model_id or "").strip().lower()
        commercial_tier = self._lookup_nested(
            payload,
            ("commercial_tier",),
            ("metadata", "commercial_tier"),
            ("billing", "tier"),
        )
        if model_key in {"gpt-5.5", "openai/gpt-5.5"} or (
            model_key.startswith("gpt-5.5")
            and isinstance(commercial_tier, str)
            and commercial_tier.strip().lower() == "free"
        ):
            for tag in ("free-gpt55", "hosted-free"):
                if tag not in tags:
                    tags.append(tag)

        return tags

    def _collect_catalog_output_modalities(self, payload: dict[str, Any]) -> list[str]:
        values: list[str] = []
        raw = payload.get("output_modalities")
        if isinstance(raw, list):
            values.extend(str(item).strip().lower() for item in raw if str(item).strip())
        metadata = payload.get("metadata")
        if isinstance(metadata, dict):
            raw = metadata.get("output_modalities")
            if isinstance(raw, list):
                values.extend(str(item).strip().lower() for item in raw if str(item).strip())
        return values

    def _collect_catalog_capability_values(self, payload: dict[str, Any]) -> list[str]:
        values: list[str] = []
        for raw in (
            payload.get("capabilities"),
            payload.get("capability_tags"),
            self._lookup_nested(payload, ("metadata", "capabilities")),
            self._lookup_nested(payload, ("metadata", "capability_tags")),
        ):
            if isinstance(raw, list):
                values.extend(str(item).strip().lower() for item in raw if str(item).strip())
        return values

    def _catalog_weight_for_tier(self, tier: str) -> int:
        return {
            "economy": 80,
            "balanced": 100,
            "quality": 120,
            "default": 100,
        }.get(tier, 100)

    def _extract_image_generation_cost(self, usage: Any) -> float:
        if not isinstance(usage, dict):
            return 0.0
        for key in ("cost_in_usd", "cost_usd", "cost"):
            value = self._coerce_float(usage.get(key))
            if value is not None and value > 0:
                return round(value, 6)
        ticks = self._coerce_float(usage.get("cost_in_usd_ticks"))
        if ticks is not None and ticks > 0:
            return round(ticks / 100_000_000, 6)
        return 0.0

    def _estimate_cost(
        self,
        request: ProviderExecutionRequest,
        tokens_in: int,
        tokens_out: int,
        *,
        usage: dict[str, Any] | None = None,
    ) -> float:
        normalized_usage = NormalizedProviderUsage(
            total_input_tokens=max(0, int(tokens_in or 0)),
            output_tokens=max(0, int(tokens_out or 0)),
            uncached_input_tokens=max(0, int(tokens_in or 0)),
            cache_read_tokens=0,
            cache_write_tokens=0,
        )
        return self._estimate_cost_details(
            request,
            normalized_usage,
            usage=usage or {},
        ).total_cost

    def _estimate_cost_details(
        self,
        request: ProviderExecutionRequest,
        normalized_usage: NormalizedProviderUsage,
        *,
        usage: object = None,
    ) -> TokenCostEstimate:
        raw_usage = usage if isinstance(usage, dict) else {}
        deepseek_cost = self._estimate_deepseek_cost(
            request=request,
            tokens_in=normalized_usage.total_input_tokens,
            tokens_out=normalized_usage.output_tokens,
            usage=raw_usage,
        )
        if deepseek_cost is not None:
            cache_aware = (
                normalized_usage.cache_read_tokens > 0
                or normalized_usage.cache_write_tokens > 0
            )
            return TokenCostEstimate(
                total_cost=deepseek_cost,
                mode=(
                    "provider_model_cache_rates"
                    if cache_aware
                    else "provider_model_rates"
                ),
            )

        return estimate_token_cost(
            normalized_usage,
            price_input=request.price_input,
            price_output=request.price_output,
            price_cache_read=request.price_cache_read,
            price_cache_write=request.price_cache_write,
        )

    @staticmethod
    def _usage_context(usage: NormalizedProviderUsage) -> dict[str, object]:
        context: dict[str, object] = {}
        has_cache_evidence = usage.cache_read_tokens > 0 or usage.cache_write_tokens > 0
        if has_cache_evidence:
            context.update(
                {
                    "input_tokens_uncached": usage.uncached_input_tokens,
                    "cache_read_tokens": usage.cache_read_tokens,
                    "cache_write_tokens": usage.cache_write_tokens,
                }
            )
        if usage.reasoning_tokens > 0:
            context["reasoning_tokens"] = usage.reasoning_tokens
        if has_cache_evidence and usage.total_input_tokens > 0:
            context["cache_hit_ratio"] = round(
                min(usage.cache_read_tokens, usage.total_input_tokens)
                / usage.total_input_tokens,
                6,
            )
        return context

    def _estimate_deepseek_cost(
        self,
        *,
        request: ProviderExecutionRequest,
        tokens_in: int,
        tokens_out: int,
        usage: dict[str, Any],
    ) -> float | None:
        pricing = DEEPSEEK_MODEL_PRICING_PER_MILLION.get(
            self._normalize_deepseek_model_id(request.model_id)
        )
        if pricing is None:
            return None

        cache_hit_tokens = self._coerce_int(
            usage.get("prompt_cache_hit_tokens")
            or usage.get("cache_hit_tokens")
            or usage.get("input_cache_hit_tokens")
        )
        cache_miss_tokens = self._coerce_int(
            usage.get("prompt_cache_miss_tokens")
            or usage.get("cache_miss_tokens")
            or usage.get("input_cache_miss_tokens")
        )
        if cache_hit_tokens == 0 and cache_miss_tokens == 0:
            cache_miss_tokens = max(0, int(tokens_in or 0))

        input_hit_cost = (pricing["input_cache_hit"] * max(0, cache_hit_tokens)) / 1_000_000
        input_miss_cost = (pricing["input_cache_miss"] * max(0, cache_miss_tokens)) / 1_000_000
        output_cost = (pricing["output"] * max(0, int(tokens_out or 0))) / 1_000_000
        return round(input_hit_cost + input_miss_cost + output_cost, 6)

    def _normalize_deepseek_model_id(self, model_id: str) -> str:
        normalized = str(model_id or "").strip().lower()
        if "/" in normalized:
            normalized = normalized.rsplit("/", 1)[-1]
        if ":" in normalized:
            normalized = normalized.rsplit(":", 1)[-1]
        if normalized.startswith("deepseek-v4-flash"):
            return "deepseek-v4-flash"
        if normalized.startswith("deepseek-v4-pro"):
            return "deepseek-v4-pro"
        return normalized

    def _maybe_raise_simulated_error(self, request: ProviderExecutionRequest) -> None:
        input_payload = request.input_payload
        if input_payload.get("simulate_timeout") is True:
            raise ProviderExecutionError(
                "provider.timeout",
                f"simulated timeout for {request.instance_id}",
            )

        fail_instances = input_payload.get("simulate_error_for_instances", [])
        if isinstance(fail_instances, list) and request.instance_id in fail_instances:
            raise ProviderExecutionError(
                "provider.simulated_error",
                f"simulated provider failure for {request.instance_id}",
            )

        fail_models = input_payload.get("simulate_error_for_models", [])
        if isinstance(fail_models, list) and request.model_id in fail_models:
            raise ProviderExecutionError(
                "provider.simulated_error",
                f"simulated provider failure for {request.model_id}",
            )

    def _resolve_chat_messages(
        self,
        payload: dict[str, Any],
    ) -> list[dict[str, Any]]:
        messages = payload.get("messages")
        if isinstance(messages, list):
            normalized = [message for message in messages if isinstance(message, dict)]
            if normalized:
                return normalized

        # Runtime projections use `input` for the complete, instruction-bearing
        # prompt and `text` for the bounded source text. Prefer the complete
        # input for chat providers; falling back to `text` silently discarded
        # task instructions and made editorial/translation models ask for the
        # source content again.
        explicit_input = payload.get("input")
        if isinstance(explicit_input, str) and explicit_input.strip():
            return [{"role": "user", "content": explicit_input}]

        source_text = self._collect_source_text(payload)
        return [{"role": "user", "content": source_text or "empty input"}]

    def _resolve_ollama_messages(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        messages = self._resolve_chat_messages(payload)
        native: list[dict[str, Any]] = []
        for message in messages:
            role = str(message.get("role") or "user")
            content = message.get("content")
            if isinstance(content, str):
                native.append({"role": role, "content": content})
                continue
            text_parts: list[str] = []
            images: list[str] = []
            if isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    block_type = str(block.get("type") or "")
                    if block_type in {"text", "input_text"} and isinstance(block.get("text"), str):
                        text_parts.append(block["text"])
                    image = block.get("image_url")
                    image_url = ""
                    if block_type == "input_image" and isinstance(image, str):
                        image_url = image
                    elif isinstance(image, dict) and isinstance(image.get("url"), str):
                        image_url = image["url"]
                    if isinstance(image_url, str) and image_url.startswith("data:"):
                        encoded = image_url.split(",", 1)[1] if "," in image_url else ""
                        if encoded:
                            images.append(encoded)
            item: dict[str, Any] = {"role": role, "content": " ".join(text_parts)}
            if images:
                item["images"] = images
            native.append(item)
        return native

    def _resolve_responses_input(self, payload: dict[str, Any]) -> Any:
        if "input" in payload:
            return payload["input"]

        messages = payload.get("messages")
        if isinstance(messages, list) and messages:
            return messages

        source_text = self._collect_source_text(payload)
        return source_text or payload

    def _resolve_embedding_input(self, payload: dict[str, Any]) -> Any:
        if "input" in payload:
            return payload["input"]

        source_text = self._collect_source_text(payload)
        return source_text or payload

    def _extract_message_content(self, message: Any) -> str:
        if not isinstance(message, dict):
            return ""

        content = message.get("content")
        if isinstance(content, str):
            return content

        if isinstance(content, list):
            fragments: list[str] = []
            for block in content:
                if not isinstance(block, dict):
                    continue
                if isinstance(block.get("text"), str):
                    fragments.append(block["text"])
                    continue
                if isinstance(block.get("content"), str):
                    fragments.append(block["content"])

            return " ".join(fragment for fragment in fragments if fragment).strip()

        return ""

    def _extract_responses_output_text(self, payload: dict[str, Any]) -> str:
        response_status = self._extract_responses_status(payload)
        if response_status in {"incomplete", "failed", "cancelled"}:
            return ""

        output_text = payload.get("output_text")
        if isinstance(output_text, str) and output_text:
            return output_text

        output = payload.get("output")
        fragments: list[str] = []
        if isinstance(output, list):
            for item in output:
                if not isinstance(item, dict):
                    continue
                if item.get("type") != "message":
                    continue
                item_status = item.get("status")
                if isinstance(item_status, str) and item_status != "completed":
                    continue
                content = item.get("content")
                if isinstance(content, dict):
                    content = [content]
                if not isinstance(content, list):
                    continue
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") != "output_text":
                        continue
                    text = block.get("text")
                    if isinstance(text, str) and text:
                        fragments.append(text)

        return " ".join(fragment for fragment in fragments if fragment).strip()

    @staticmethod
    def _extract_responses_status(payload: dict[str, Any]) -> str:
        status = payload.get("status")
        if isinstance(status, str) and status.strip():
            return status.strip().lower()
        output = payload.get("output")
        if not isinstance(output, list):
            return "unknown"
        statuses = {
            str(item.get("status") or "").strip().lower()
            for item in output
            if isinstance(item, dict) and item.get("status")
        }
        if "failed" in statuses:
            return "failed"
        if "incomplete" in statuses:
            return "incomplete"
        if "cancelled" in statuses:
            return "cancelled"
        if "completed" in statuses:
            return "completed"
        return "unknown"

    @staticmethod
    def _sanitize_responses_output(output: list[Any]) -> list[dict[str, Any]]:
        """Keep final message and tool-call fields while dropping reasoning text."""
        safe_items: list[dict[str, Any]] = []
        allowed_types = {"message", "function_call", "custom_tool_call"}
        for item in output:
            if not isinstance(item, dict) or item.get("type") not in allowed_types:
                continue
            item_type = item["type"]
            if item_type == "message":
                content = item.get("content")
                safe_content: list[dict[str, str]] = []
                if isinstance(content, list):
                    for block in content:
                        if (
                            isinstance(block, dict)
                            and block.get("type") == "output_text"
                            and isinstance(block.get("text"), str)
                        ):
                            safe_content.append({"type": "output_text", "text": block["text"]})
                safe_item = {
                    "type": "message",
                    "status": item.get("status", "completed"),
                    "role": item.get("role", "assistant"),
                    "content": safe_content,
                }
            else:
                safe_item = {
                    key: item[key]
                    for key in ("type", "id", "call_id", "name", "arguments", "status")
                    if key in item
                }
            safe_items.append(safe_item)
        return safe_items

    def _extract_responses_finish_reason(self, payload: dict[str, Any]) -> str:
        status = self._extract_responses_status(payload)
        if status == "completed":
            output = payload.get("output")
            if isinstance(output, list) and any(
                isinstance(item, dict) and item.get("type") in {"function_call", "custom_tool_call"}
                for item in output
            ):
                return "tool_calls"
            return "stop"
        if status == "incomplete":
            details = payload.get("incomplete_details")
            if isinstance(details, dict) and isinstance(details.get("reason"), str):
                return details["reason"]
            return "incomplete"
        if status == "failed":
            return "error"
        if status == "cancelled":
            return "cancelled"
        return "unknown"

    def _map_http_status_error(self, status_code: int) -> str:
        if status_code == 401:
            return "provider.auth_invalid"
        if status_code == 403:
            return "provider.access_denied"
        if status_code == 404:
            return "provider.endpoint_not_found"
        if status_code == 408:
            return "provider.timeout"
        if status_code == 422:
            return "provider.invalid_request"
        if status_code == 429:
            return "provider.rate_limited"
        if status_code in {502, 503, 504}:
            return "provider.upstream_unavailable"
        if status_code >= 500:
            return "provider.upstream_error"
        return "provider.invalid_request"

    def _extract_http_error_message(self, response: httpx.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            return self._bounded_response_text(response) or f"http {response.status_code}"

        error = payload.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return self._bounded_error_message(error["message"])

        if isinstance(payload.get("message"), str):
            return self._bounded_error_message(payload["message"])

        return self._bounded_response_text(response) or f"http {response.status_code}"

    @staticmethod
    def _extract_http_error_type(response: httpx.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            return ""
        error = payload.get("error") if isinstance(payload, dict) else None
        if not isinstance(error, dict):
            return ""
        for key in ("type", "code"):
            value = error.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ""

    def _bounded_response_text(self, response: httpx.Response) -> str:
        return self._bounded_error_message(response.text)

    def _bounded_error_message(self, message: str) -> str:
        return _truncate_upstream_error_message(message)

    def _collect_catalog_modalities(self, payload: dict[str, Any]) -> list[str]:
        values: list[str] = []
        for key in ("modalities", "input_modalities", "output_modalities"):
            raw_value = payload.get(key)
            if isinstance(raw_value, list):
                values.extend(
                    value.strip().lower()
                    for value in raw_value
                    if isinstance(value, str) and value.strip()
                )

        metadata_modalities = self._lookup_nested(payload, ("metadata", "modalities"))
        if isinstance(metadata_modalities, list):
            values.extend(
                value.strip().lower()
                for value in metadata_modalities
                if isinstance(value, str) and value.strip()
            )

        return values

    def _lookup_nested(
        self,
        payload: dict[str, Any],
        *paths: tuple[str, ...],
    ) -> Any:
        for path in paths:
            current: Any = payload
            found = True
            for segment in path:
                if not isinstance(current, dict) or segment not in current:
                    found = False
                    break
                current = current[segment]
            if found:
                return current
        return None

    def _slugify(self, value: str) -> str:
        normalized = re.sub(r"[^a-z0-9]+", "-", value.strip().lower())
        normalized = normalized.strip("-")
        return normalized or "default"

    def _coerce_float(self, value: Any) -> float | None:
        if value is None or value == "":
            return None
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            try:
                normalized = float(value)
            except (OverflowError, ValueError):
                return None
            return normalized if math.isfinite(normalized) else None
        if isinstance(value, str):
            try:
                normalized = float(value)
            except (OverflowError, ValueError):
                return None
            return normalized if math.isfinite(normalized) else None
        return None

    def _collect_source_text(self, payload: dict[str, Any]) -> str:
        messages = payload.get("messages")
        if isinstance(messages, list):
            fragments: list[str] = []
            for message in messages:
                if not isinstance(message, dict):
                    continue

                content = message.get("content")
                if isinstance(content, str):
                    fragments.append(content)
                    continue

                if isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict) and isinstance(block.get("text"), str):
                            fragments.append(block["text"])

            if fragments:
                return " ".join(fragments).strip()

        if isinstance(payload.get("input_text"), str):
            return payload["input_text"]
        if isinstance(payload.get("text"), str):
            return payload["text"]

        return ""

    def _coerce_int(self, value: object | None) -> int:
        if isinstance(value, bool):
            return 0
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            if not math.isfinite(value):
                return 0
            return int(value)
        return 0
