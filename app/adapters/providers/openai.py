from __future__ import annotations

import base64
import binascii
import math
import re
import time
from collections.abc import Callable, Iterable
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
    DEFAULT_TEXT_ENDPOINT,
    TEXT_ENDPOINTS,
    NormalizedProviderUsage,
    TokenCostEstimate,
    build_prompt_cache_key,
    estimate_token_cost,
    normalize_openai_usage,
    normalize_provider_error_code,
    read_openai_usage,
)
from app.adapters.providers.image_capabilities import (
    IMAGE_ENDPOINTS,
    image_capability_declarations,
)
from app.domain.hosted_model_defaults import GROK_IMAGINE_IMAGE_MODEL_ID
from app.domain.provider_connections.model_identity import (
    normalize_namespace,
    resolve_catalog_model_id,
    resolve_runtime_model_id,
)
from app.domain.site_knowledge.vector_profile_contract import (
    SITE_KNOWLEDGE_LOCAL_PREVIEW_BASE_URL,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID,
)

# Frozen ID-only fallback. Dedicated adapters without a preview recognize only
# the shared subset; prefer a declared feature instead of extending either list.
LEGACY_IMAGE_MODEL_HINTS = (
    "grok-imagine", "image-quality", "gpt-image", "kolors", "qwen-image", "image-generation",
)
_OPENAI_IMAGE_MODEL_HINTS = (*LEGACY_IMAGE_MODEL_HINTS, "z-image", "ernie-image")

# Frozen compatibility only for previously priced IDs without a complete catalog rate.
# Do not add models here. See docs/engineering/provider-simplification.md.
_LEGACY_FLASH_RATES = (0.14, 0.28, 0.0028)  # input, output, cached input per million
_LEGACY_DEEPSEEK_RATES = {
    "deepseek-v4-flash": _LEGACY_FLASH_RATES,
    "deepseek-chat": _LEGACY_FLASH_RATES,
    "deepseek-reasoner": _LEGACY_FLASH_RATES,
    "deepseek-v4-pro": (0.435, 0.87, 0.003625),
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
# Chat Completions providers use a small family of compatible terminal reasons.
# Anything else is treated as an incomplete/unknown provider result so a partial
# answer cannot be published as a successful runtime result.
CHAT_COMPLETIONS_COMPLETE_FINISH_REASONS = frozenset(
    {"stop", "tool_calls", "function_call", "end_turn", "eos_token", "stop_sequence"}
)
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


def normalize_model_metadata_overrides(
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
                if raw_value in (*TEXT_ENDPOINTS, *IMAGE_ENDPOINTS.values()):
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


def model_metadata_override(
    overrides: dict[str, dict[str, object]], upstream_id: str, catalog_id: str,
) -> dict[str, object]:
    # Select a whole record: never mix declarations from different revisions.
    return overrides.get(upstream_id, overrides.get(catalog_id, {}))


def text_endpoint_matches(endpoint: str, override: dict[str, object]) -> bool:
    declared = override.get("endpoint_variant")
    if declared in TEXT_ENDPOINTS:
        return endpoint == declared
    return endpoint != "ollama_chat"  # Native Ollama always needs an explicit declaration.


def responses_nonthinking_model(base_url: str, default_effort: object) -> str | None:
    """ADR-054: only map an explicit opt-out on the documented direct route."""
    if (
        str(default_effort or "").strip().lower() == "none"
        and base_url.rstrip("/") in {"https://api.deepseek.com", "https://api.deepseek.com/v1"}
    ):
        return "deepseek-flash"
    return None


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
    direct_image_origin: str | None = None
    provider_id = "openai"
    display_name = "OpenAI Compatible"
    adapter_type = "openai"

    def __init__(
        self,
        *,
        base_url: str = "https://api.openai.com/v1",
        environment_base_url: str = "",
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
        # Environment fallback is not part of the saved, verifiable connection.
        self.base_url = (base_url or environment_base_url).rstrip("/")
        self._responses_nonthinking_model = responses_nonthinking_model(
            base_url, default_reasoning_effort,
        )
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
        self.model_namespace_prefix = normalize_namespace(model_namespace_prefix)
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
        self.model_metadata_overrides = normalize_model_metadata_overrides(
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
        return self._read_http_catalog("/models", self._build_catalog_model_seed)

    def _read_http_catalog(
        self, path: str, build_model: Callable[[Any], CatalogModelSeed | None],
    ) -> ProviderCatalogSnapshot:
        try:
            with self._build_catalog_client() as client:
                response = client.get(path)
                response.raise_for_status()
        except httpx.TimeoutException as error:
            raise ProviderCatalogRefreshError(
                self.provider_id, "timeout", "provider catalog refresh timed out"
            ) from error
        except httpx.HTTPStatusError as error:
            _, message, _ = self._read_http_error(error.response)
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
            model_seed = build_model(raw_model)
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
        upstream_id = resolve_runtime_model_id(request.model_id, self.model_namespace_prefix)
        override = model_metadata_override(
            self.model_metadata_overrides, upstream_id, request.model_id,
        )
        if request.endpoint_variant in TEXT_ENDPOINTS and not text_endpoint_matches(
            request.endpoint_variant, override,
        ):
            raise ProviderExecutionError(
                "provider.invalid_request", "text endpoint changed; refresh the model catalog",
                retryable=False,
            )
        if capability:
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
        started_at = time.monotonic()

        try:
            with self._build_client(request.timeout_ms, request.endpoint_variant) as client:
                response = self._post_provider_request(client, endpoint_path, payload)
                response.raise_for_status()
        except httpx.TimeoutException as error:
            raise ProviderExecutionError(
                "provider.timeout",
                f"provider call exceeded timeout budget for {request.instance_id}",
            ) from error
        except httpx.HTTPStatusError as error:
            error_body, upstream_error_message, upstream_error_type = self._read_http_error(
                error.response,
            )
            status_code = error.response.status_code
            error_code = normalize_provider_error_code(
                self._map_http_status_error(status_code),
                message=upstream_error_message,
                error_type=upstream_error_type,
                status_code=status_code,
            )
            reported_usage = None
            if request.execution_kind == "text" and request.endpoint_variant in TEXT_ENDPOINTS:
                _, _, reported_usage = self._read_text_usage(request, error_body)
            error_message = (
                IMAGE_GENERATION_PROVIDER_ERROR_MESSAGE
                if request.endpoint_variant in {"image_generations", "image_edits"}
                else (
                    VISION_PROVIDER_ERROR_MESSAGE
                    if request.execution_kind == "vision"
                    else upstream_error_message
                )
            )
            raise ProviderExecutionError(
                error_code,
                error_message,
                retryable=status_code >= 500 or status_code == 429,
                usage_context={"upstream_http_status": status_code},
                reported_usage=reported_usage,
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
        result = self._build_http_result(request, response_json, latency_ms, sent_payload=payload)
        if request.endpoint_variant in {"chat_completions", "ollama_chat"}:
            result.cache_affinity_applied = bool(payload.get("prompt_cache_key"))
        if request.endpoint_variant == "chat_completions":
            self._validate_chat_completion_finish_reason(result)
        return result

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
            trust_env=not (
                (
                    endpoint_variant == "ollama_embeddings"
                    and self.base_url == SITE_KNOWLEDGE_LOCAL_PREVIEW_BASE_URL
                )
                or (
                    endpoint_variant == "image_generations"
                    and self.base_url == self.direct_image_origin
                )
            ),
        )

    def _build_http_request(
        self,
        request: ProviderExecutionRequest,
    ) -> tuple[str, dict[str, Any]]:
        options = self._resolve_request_options(request.input_payload)
        runtime_model_id = resolve_runtime_model_id(request.model_id, self.model_namespace_prefix)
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

        payload: dict[str, Any] = {"model": runtime_model_id}
        # Preserve the legacy Ollama Qwen3-VL switch before merging extra options.
        # This does not select the protocol or discard explicit reasoning options.
        if "qwen3-vl" in runtime_model_id.lower():
            payload["think"] = False
        if isinstance(options.get("temperature"), (int, float)):
            payload["temperature"] = options["temperature"]

        if request.endpoint_variant == "responses":
            path = "/responses"
            payload["input"] = self._resolve_responses_input(options)
            if isinstance(options.get("max_output_tokens"), int):
                payload["max_output_tokens"] = options["max_output_tokens"]
            self._apply_responses_request_options(payload, options)
            if (payload.keys() & {"previous_response_id", "conversation"}
                    or payload.get("store", False) is not False):
                items = payload["input"]
                if payload.get("tools") or (
                    isinstance(items, list)
                    and any(
                        isinstance(item, dict)
                        and item.get("type") in ("function_call", "function_call_output")
                        for item in items
                    )
                ):
                    raise ProviderExecutionError(
                        "provider.input_contract_invalid",
                        "Responses function calls require stateless requests",
                    )
        elif request.endpoint_variant == "chat_completions":
            path = "/chat/completions"
            payload["messages"] = self._resolve_chat_messages(options)
            if isinstance(options.get("max_tokens"), int):
                payload["max_tokens"] = options["max_tokens"]
            self._apply_chat_request_options(payload, options)
        else:
            raise ProviderExecutionError(
                "provider.invalid_request", "unsupported text endpoint", retryable=False,
            )

        self._apply_prompt_cache_affinity(payload, request)
        return path, payload

    def _apply_prompt_cache_affinity(
        self,
        payload: dict[str, Any],
        request: ProviderExecutionRequest,
    ) -> None:
        if not self.prompt_cache_affinity_enabled:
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
        *,
        sent_payload: dict[str, Any],
    ) -> ProviderExecutionResult:
        cost_estimate: TokenCostEstimate | None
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
            cost_estimate = self._estimate_cost_details(request, normalized_usage)
            output = {
                "embedding": embedding if isinstance(embedding, list) else [],
                "dimensions": len(embedding) if isinstance(embedding, list) else 0,
                "model_id": response_json.get("model", request.model_id),
                "requested_model_id": request.model_id,
                "reported_model_id": self._optional_string(response_json.get("model")),
                "usage": usage if isinstance(usage, dict) else {},
            }
            return ProviderExecutionResult.from_usage(
                output=output, latency_ms=latency_ms,
                usage=normalized_usage, estimate=cost_estimate,
            )

        if request.endpoint_variant in {"image_generations", "image_edits"}:
            usage = response_json.get("usage", {})
            normalized_usage = normalize_openai_usage(
                usage,
                input_field="prompt_tokens",
                output_field="completion_tokens",
            )
            cost = self._extract_image_generation_cost(usage)
            cost_estimate = self._estimate_cost_details(request, normalized_usage)
            if cost > 0:
                cost_estimate = TokenCostEstimate(total_cost=cost, mode="provider_reported")
            try:
                media_candidates = self._build_image_media_candidates(response_json)
            except ProviderExecutionError as error:
                raise ProviderExecutionError(
                    error.error_code,
                    error.message,
                    retryable=error.retryable,
                    tokens_in=normalized_usage.total_input_tokens,
                    cost=cost_estimate.total_cost,
                    usage_context={
                        **self._usage_context(normalized_usage),
                        "cost_estimate_mode": cost_estimate.mode,
                    },
                ) from error
            output = {
                "model_id": self._optional_string(response_json.get("model")) or request.model_id,
                "candidate_count": len(media_candidates),
                "usage": self._sanitize_image_generation_usage(usage),
            }
            if request.endpoint_variant == "image_edits":
                output["operation"] = "image.edit.v1"
            result = ProviderExecutionResult.from_usage(
                output=output, latency_ms=latency_ms,
                usage=normalized_usage, estimate=cost_estimate,
                media_candidates=media_candidates,
            )

            # The display model_id above may be a local fallback, never billing evidence.
            model = resolve_runtime_model_id(request.model_id, self.model_namespace_prefix)
            if (
                request.endpoint_variant == "image_generations"
                and len(media_candidates) == 1
                and sent_payload.get("model") == model
                and isinstance(usage, dict)
                and not ("data" in response_json and "images" in response_json)
                and all(
                    type(info.get("image_count", 1)) is int
                    and info.get("image_count", 1) == 1
                    and info.get("model_id", model) == model
                    and info.get("model", model) == model
                    for info in (response_json, usage)
                )
                and not {"cost", "cost_in_usd", "cost_usd", "cost_in_usd_ticks"}.intersection(
                    usage.keys() | response_json.keys()
                )
            ):
                if response_json.get("model") == model:
                    result.image_model_evidence = "reported"
                elif "model" not in response_json and self.base_url == self.direct_image_origin:
                    result.image_model_evidence = "direct_request"
            return result

        usage, normalized_usage, reported_usage = self._read_text_usage(request, response_json)
        cost_estimate = (
            None if request.skip_legacy_text_cost
            else self._estimate_cost_details(request, normalized_usage)
        )
        if request.endpoint_variant == "ollama_chat":
            message = response_json.get("message")
            output_text = self._extract_message_content(message)
            return ProviderExecutionResult(
                output={
                    "output_text": output_text,
                    "messages": [message] if isinstance(message, dict) else [],
                    "model_id": response_json.get("model", request.model_id),
                    "requested_model_id": request.model_id,
                    "reported_model_id": self._optional_string(response_json.get("model")),
                    "usage": {"prompt_tokens": 0, "completion_tokens": 0, **usage},
                },
                latency_ms=latency_ms,
                tokens_in=normalized_usage.total_input_tokens,
                tokens_out=normalized_usage.output_tokens,
                cost=cost_estimate.total_cost if cost_estimate is not None else 0.0,
                finish_reason=str(
                    response_json.get("done_reason")
                    or ("stop" if response_json.get("done") is True else "unknown")
                ),
                reasoning_tokens=normalized_usage.reasoning_tokens,
                cost_estimate_mode=cost_estimate.mode if cost_estimate is not None else "",
                reported_usage=reported_usage,
            )

        if request.endpoint_variant == "responses":
            response_status = self._extract_responses_status(response_json)
            reported_model_id = self._optional_string(response_json.get("model"))
            result = ProviderExecutionResult.from_usage(
                output={}, latency_ms=latency_ms, usage=normalized_usage,
                estimate=cost_estimate, reported_usage=reported_usage,
            )
            result.cache_affinity_applied = bool(sent_payload.get("prompt_cache_key"))
            try:
                if response_status not in {"completed", "unknown"}:
                    details = response_json.get("incomplete_details")
                    reason = details.get("reason") if isinstance(details, dict) else None
                    label = reason if response_status == "incomplete" and reason in (
                        "max_output_tokens", "content_filter",
                    ) else response_status
                    raise ValueError(f"Responses response ended with {label}")
                response_output = response_json.get("output")
                safe_output = self._sanitize_responses_output(response_output)
                tool_calls = self._extract_responses_tool_calls(
                    safe_output, sent_payload.get("input")
                )
                output_text = self._extract_responses_output_text(response_json, safe_output)
                if response_status == "completed" and not (tool_calls or output_text.strip()):
                    raise ValueError("Completed Responses reply has no usable assistant output")
            except ValueError as error:
                raise ProviderExecutionError(
                    "provider.output_contract_invalid", str(error), retryable=False,
                    tokens_in=result.tokens_in, tokens_out=result.tokens_out, cost=result.cost,
                    usage_context={**result.usage_context(), "response_status": response_status},
                    reported_usage=reported_usage,
                ) from error
            assistant: dict[str, Any] = {"role": "assistant", "content": output_text}
            result.output = {
                "output_text": output_text, "messages": [assistant],
                "model_id": reported_model_id or request.model_id,
                "requested_model_id": request.model_id,
                "reported_model_id": reported_model_id,
                "response_status": response_status,
                "usage": self._sanitize_responses_usage(usage),
            }
            if isinstance(response_output, list):
                result.output["output"] = safe_output
            if tool_calls:
                result.output["tool_calls"] = assistant["tool_calls"] = tool_calls
            result.finish_reason = (
                "tool_calls" if tool_calls else "stop" if output_text else "unknown"
            )
            return result

        choices = response_json.get("choices")
        first_choice = choices[0] if isinstance(choices, list) and choices else {}
        message = first_choice.get("message") if isinstance(first_choice, dict) else {}
        output_text = self._extract_message_content(message)
        output = {
            "output_text": output_text,
            "messages": [message] if isinstance(message, dict) else [],
            "model_id": response_json.get("model", request.model_id),
            "requested_model_id": request.model_id,
            "reported_model_id": self._optional_string(response_json.get("model")),
            "usage": usage,
        }
        return ProviderExecutionResult.from_usage(
            output=output, latency_ms=latency_ms,
            usage=normalized_usage, estimate=cost_estimate,
            finish_reason=self._extract_chat_completion_finish_reason(first_choice),
            reported_usage=reported_usage,
        )

    @staticmethod
    def _read_text_usage(
        request: ProviderExecutionRequest, response_json: dict[str, Any],
    ) -> tuple[dict[str, Any], NormalizedProviderUsage, NormalizedProviderUsage | None]:
        endpoint = request.endpoint_variant
        if endpoint == "ollama_chat":
            usage = {
                key: response_json[source] for key, source in (
                    ("prompt_tokens", "prompt_eval_count"), ("completion_tokens", "eval_count"),
                ) if source in response_json
            }
        else:
            reported = response_json.get("usage")
            usage = reported if isinstance(reported, dict) else {}
        input_field, output_field = (
            ("input_tokens", "output_tokens") if endpoint == "responses"
            else ("prompt_tokens", "completion_tokens")
        )
        normalized, evidence = read_openai_usage(
            usage, input_field=input_field, output_field=output_field,
            verify_reported=request.execution_kind == "text" and endpoint in TEXT_ENDPOINTS,
        )
        return usage, normalized, evidence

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
            cost=(0.0 if request.skip_legacy_text_cost else self._estimate_cost_details(
                request,
                NormalizedProviderUsage(
                    total_input_tokens=tokens_in,
                    output_tokens=tokens_out,
                    uncached_input_tokens=tokens_in,
                    cache_read_tokens=0,
                    cache_write_tokens=0,
                ),
            ).total_cost),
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
        if (
            payload["model"] == self._responses_nonthinking_model
            and options.get("thinking") is None
            and not payload.keys() & {
                "reasoning", "reasoning_effort", "thinking", "think", "max_reasoning_tokens",
            }
        ):
            payload["reasoning"] = {"effort": "none"}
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
        model_override = model_metadata_override(
            self.model_metadata_overrides, model_id, self._namespace_catalog_model_id(model_id),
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

    @staticmethod
    def _extract_responses_tool_calls(
        output: list[dict[str, Any]], sent_input: object,
    ) -> list[dict[str, Any]]:
        tool_calls: list[dict[str, Any]] = []
        seen_call_ids = {
            item["call_id"] for item in sent_input
            if isinstance(item, dict) and item.get("type") == "function_call"
            and isinstance(item.get("call_id"), str)
        } if isinstance(sent_input, list) else set()
        for item in output:
            if item["type"] not in {"function_call", "custom_tool_call"}:
                continue
            call_id = item.get("call_id")
            name = item.get("name")
            arguments = item.get("arguments")
            if arguments is None:
                arguments = item.get("input", item.get("arguments_json"))
            # Arguments are opaque text here: the authorized tool host validates
            # them and may return a correction without this adapter inventing one.
            if (not isinstance(call_id, str) or not call_id.strip() or call_id in seen_call_ids
                    or not isinstance(name, str) or not name.strip()
                    or not isinstance(arguments, str)):
                raise ValueError("Responses function call is invalid or duplicated")
            seen_call_ids.add(call_id)
            tool_calls.append(
                {
                    "id": call_id,
                    "type": "function",
                    "function": {"name": name, "arguments": arguments},
                }
            )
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
        metadata_override = model_metadata_override(
            self.model_metadata_overrides, model_id, catalog_model_id,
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
        # Only validated operator metadata may choose a text transport. Upstream
        # catalog fields and quality labels are not protocol declarations.
        endpoint_source = ""
        if feature == "image_generation":
            endpoint_variants = [
                variant for capability, variant in IMAGE_ENDPOINTS.items()
                if image_declarations[capability]["supported"]
            ]
        elif feature == "embedding":
            endpoint_variants = ["embeddings"]
        else:
            declared = metadata_override.get("endpoint_variant")
            if isinstance(declared, str) and declared in TEXT_ENDPOINTS:
                endpoint_source, endpoint_variants = "operator", [declared]
            else:
                endpoint_source, endpoint_variants = "default", [DEFAULT_TEXT_ENDPOINT]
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
                **({"text_endpoint_source": endpoint_source} if endpoint_source else {}),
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
                        feature_overridden="feature" in metadata_override,
                    ),
                    is_default=True,
                    weight=self._catalog_weight_for_tier(tier),
                )
                for variant in endpoint_variants
            ],
        )

    def build_configured_catalog_candidate(
        self, model_id: str, *, preview: dict[str, Any] | None = None,
    ) -> CatalogModelSeed | None:
        """Reuse declarations for enabled models missing from a partial list."""
        payload: dict[str, Any] = {
            "id": resolve_runtime_model_id(model_id, self.model_namespace_prefix),
        }
        if preview and preview.get("feature") in ("text", "vision", "embedding"):
            payload["feature"] = preview["feature"]
            payload["context_window"] = preview.get("context_window")
            payload["deprecated"] = bool(preview.get("is_deprecated"))
        seed = self._build_catalog_model_seed(payload)
        if seed is None:
            return None
        seed.raw_json = {
            **(seed.raw_json or {}),
            "catalog_source": "configured_selection",
            "upstream_status": "missing_from_latest_catalog",
        }
        for instance in seed.instances:
            if seed.feature in {"text", "vision"}:
                # A missing entry must not win a fresh automatic tier selection.
                seed.fallback_candidate = False
                instance.capability_tags = [seed.feature]
                instance.weight = 50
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

    @staticmethod
    def _catalog_values(payload: dict[str, Any], *keys: str) -> set[str]:
        values: set[str] = set()
        for source in (payload, payload.get("metadata")):
            if not isinstance(source, dict):
                continue
            for key in keys:
                items = source.get(key)
                if isinstance(items, list):
                    values.update(item.strip().lower() for item in items if isinstance(item, str))
        return values

    def _infer_catalog_feature(self, model_id: str, payload: dict[str, Any]) -> str:
        # A validated operator feature has already replaced payload["feature"].
        for value in (
            payload.get("feature"), payload.get("type"),
            self._lookup_nested(payload, ("metadata", "feature")),
            payload.get("mode"), self._lookup_nested(payload, ("metadata", "mode")),
        ):
            if not isinstance(value, str):
                continue
            feature = value.strip().lower()
            if feature in {"embedding", "text", "vision", "image_generation"}:
                return feature
            if feature in {"image", "images"}:
                return "image_generation"

        outputs = self._catalog_values(payload, "output_modalities")
        if "image" in outputs:
            return "image_generation"
        capabilities = self._catalog_values(payload, "capabilities", "capability_tags")
        if capabilities.intersection({"embedding", "embeddings"}):
            return "embedding"
        if "image_generation" in capabilities:
            return "image_generation"

        # Legacy ID-only catalogs. Image input alone cannot distinguish a generator
        # or an embedding model from a vision chat model.
        model_key = model_id.lower()
        if any(keyword in model_key for keyword in _OPENAI_IMAGE_MODEL_HINTS):
            return "image_generation"
        if "embedding" in model_key or "bge" in re.split(r"[^a-z0-9]+", model_key):
            return "embedding"
        modalities = outputs | self._catalog_values(payload, "modalities", "input_modalities")
        if modalities.intersection({"image", "vision"}) or any(
            keyword in model_key for keyword in ("vision", "multimodal", "omni", "-vl", ":vl")
        ):
            return "vision"
        return "text"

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
        return resolve_catalog_model_id(model_id, self.model_namespace_prefix)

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

    def _build_catalog_capability_tags(
        self,
        model_id: str,
        feature: str,
        tier: str,
        payload: dict[str, Any],
        *,
        feature_overridden: bool = False,
    ) -> list[str]:
        tags: list[str] = [feature]
        if feature == "embedding":
            tags.append("default")
        elif feature in {"image_generation", "vision"}:
            tags.extend(["default", "quality"])
        else:
            tags.append(tier)

        explicit_tags = self._lookup_nested(
            payload,
            ("capability_tags",),
            ("metadata", "capability_tags"),
        )
        if isinstance(explicit_tags, list):
            for tag in explicit_tags:
                if not isinstance(tag, str) or not tag or tag in tags:
                    continue
                if (
                    feature_overridden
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

    def _estimate_cost_details(
        self,
        request: ProviderExecutionRequest,
        normalized_usage: NormalizedProviderUsage,
    ) -> TokenCostEstimate:
        input_rate, output_rate = request.price_input, request.price_output
        read_rate, write_rate = request.price_cache_read, request.price_cache_write
        legacy = None
        if not all(
            rate is not None and math.isfinite(rate) and rate >= 0
            for rate in (input_rate, output_rate)
        ):
            legacy = _LEGACY_DEEPSEEK_RATES.get(self._normalize_deepseek_model_id(request.model_id))
            if legacy:
                input_rate, output_rate, read_rate = legacy
                write_rate = None

        estimate = estimate_token_cost(
            normalized_usage,
            price_input=input_rate,
            price_output=output_rate,
            price_cache_read=read_rate,
            price_cache_write=write_rate,
        )
        if legacy:
            cached = normalized_usage.cache_read_tokens or normalized_usage.cache_write_tokens
            return TokenCostEstimate(
                total_cost=estimate.total_cost,
                mode="provider_model_cache_rates" if cached else "provider_model_rates",
            )
        return estimate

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
        items = payload.get("input", payload.get("messages"))
        if "input" not in payload and not (isinstance(items, list) and items):
            return self._collect_source_text(payload) or payload
        if not isinstance(items, list):
            return items

        # Native items and ordinary messages stay intact. Only the Chat tool
        # envelope is projected; both native and projected functions are paired
        # by their opaque call_id within this complete, stateless history.
        return self._normalize_responses_history(items)

    @staticmethod
    def _responses_input_items(item: Any) -> list[Any]:
        if not isinstance(item, dict):
            return [item]
        if item.get("role") == "tool":
            if not isinstance(item.get("content"), str):
                raise ProviderExecutionError(
                    "provider.input_contract_invalid",
                    "Responses tool result requires text content",
                )
            return [{
                "type": "function_call_output", "call_id": item.get("tool_call_id"),
                "output": item["content"],
            }]
        if "tool_calls" not in item:
            return [item]
        calls = item["tool_calls"]
        if item.get("role") != "assistant" or not isinstance(calls, list) or not calls:
            raise ProviderExecutionError(
                "provider.input_contract_invalid",
                "Responses tool calls require an assistant message",
            )
        content = item.get("content")
        if content is not None and not isinstance(content, str):
            raise ProviderExecutionError(
                "provider.input_contract_invalid",
                "Responses assistant tool history requires text content",
            )
        converted: list[Any] = [{"role": "assistant", "content": content}] if content else []
        for call in calls:
            function = call.get("function") if isinstance(call, dict) else None
            if not isinstance(function, dict) or call.get("type", "function") != "function":
                raise ProviderExecutionError(
                    "provider.input_contract_invalid",
                    "Responses tool history requires function calls",
                )
            converted.append({
                "type": "function_call", "call_id": call.get("id"),
                "name": function.get("name"), "arguments": function.get("arguments"),
            })
        return converted

    def _normalize_responses_history(self, items: list[Any]) -> list[Any]:
        converted: list[Any] = []
        seen: set[str] = set()
        pending: set[str] = set()
        returning = False
        for source in items:
            if pending and isinstance(source, dict) and "tool_calls" in source:
                raise ProviderExecutionError(
                    "provider.input_contract_invalid",
                    "Responses function call results are missing",
                )
            for item in self._responses_input_items(source):
                kind = item.get("type") if isinstance(item, dict) else None
                if kind == "function_call":
                    call_id = item.get("call_id")
                    name = item.get("name")
                    if (
                        (pending and returning) or not isinstance(call_id, str)
                        or not call_id.strip() or call_id in seen
                        or not isinstance(name, str) or not name.strip()
                        or not isinstance(item.get("arguments"), str)
                    ):
                        raise ProviderExecutionError(
                            "provider.input_contract_invalid",
                            "Responses function call is invalid or duplicated",
                        )
                    seen.add(call_id)
                    pending.add(call_id)
                    returning = False
                elif kind == "function_call_output":
                    call_id = item.get("call_id")
                    if (not isinstance(call_id, str) or call_id not in pending
                            or not isinstance(item.get("output"), (str, list))):
                        raise ProviderExecutionError(
                            "provider.input_contract_invalid",
                            "Responses function result does not match a pending call",
                        )
                    pending.remove(call_id)
                    returning = True
                elif pending:
                    raise ProviderExecutionError(
                        "provider.input_contract_invalid",
                        "Responses function call results are missing",
                    )
                converted.append(item)
        if pending:
            raise ProviderExecutionError(
                "provider.input_contract_invalid", "Responses function call results are missing",
            )
        return converted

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

    @staticmethod
    def _extract_chat_completion_finish_reason(choice: Any) -> str:
        if not isinstance(choice, dict):
            return ""
        reason = choice.get("finish_reason")
        return reason.strip().lower() if isinstance(reason, str) else ""

    @staticmethod
    def _validate_chat_completion_finish_reason(result: ProviderExecutionResult) -> None:
        reason = result.finish_reason
        if reason in CHAT_COMPLETIONS_COMPLETE_FINISH_REASONS:
            return
        reason_label = reason or "missing"
        raise ProviderExecutionError(
            "provider.output_contract_invalid",
            f"Chat Completions response ended with {reason_label}",
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
            cost=result.cost,
            usage_context={
                **result.usage_context(),
                "finish_reason": reason_label,
            },
            reported_usage=result.reported_usage,
        )

    @staticmethod
    def _extract_responses_output_text(
        payload: dict[str, Any], output: list[dict[str, Any]],
    ) -> str:
        # A top-level convenience string is only a fallback for gateways that
        # return no typed output; it cannot override or stand in for typed items.
        if "output" not in payload:
            text = payload.get("output_text")
            return text if isinstance(text, str) else ""
        return " ".join(
            block["text"] for item in output if item["type"] == "message"
            for block in item["content"] if block["text"]
        ).strip()

    @staticmethod
    def _extract_responses_status(payload: dict[str, Any]) -> str:
        output = payload.get("output")
        statuses = {
            str(item.get("status") or "").strip().lower()
            for item in output if isinstance(item, dict)
            and item.get("type") in ("message", "function_call", "custom_tool_call")
        } if isinstance(output, list) else set()
        top_status = str(payload.get("status") or "").strip().lower()
        statuses.add(top_status)
        for status in ("failed", "incomplete", "cancelled", "in_progress", "queued"):
            if status in statuses:
                return status
        if "status" in payload and top_status != "completed":
            return "invalid"
        return "completed" if "completed" in statuses else "unknown"

    @staticmethod
    def _sanitize_responses_output(output: object) -> list[dict[str, Any]]:
        """Expose assistant text and tool fields only, never a reasoning item."""
        if not isinstance(output, list):
            return []
        safe_items: list[dict[str, Any]] = []
        for item in output:
            if not isinstance(item, dict) or item.get("status", "completed") != "completed":
                continue
            kind = item.get("type")
            if kind == "message" and item.get("role", "assistant") == "assistant":
                content = item.get("content")
                blocks = content if isinstance(content, list) else [content]
                safe_items.append({
                    "type": "message", "status": "completed", "role": "assistant",
                    "content": [
                        {"type": "output_text", "text": block["text"]} for block in blocks
                        if isinstance(block, dict) and block.get("type") == "output_text"
                        and isinstance(block.get("text"), str)
                    ],
                })
            elif kind in ("function_call", "custom_tool_call"):
                safe_items.append(
                    {
                        key: item[key]
                        for key in (
                            "type",
                            "id",
                            "call_id",
                            "name",
                            "arguments",
                            "input",
                            "arguments_json",
                            "status",
                        )
                        if isinstance(item.get(key), str)
                    }
                )
        return safe_items

    @staticmethod
    def _sanitize_responses_usage(usage: dict[str, Any]) -> dict[str, Any]:
        # This is a display projection only; accounting uses the validated usage.
        safe: dict[str, Any] = {
            key: value
            for key, value in usage.items()
            if type(value) is int
            and value >= 0
            and key
            in {
                "input_tokens",
                "output_tokens",
                "total_tokens",
                "prompt_tokens",
                "completion_tokens",
                "prompt_cache_hit_tokens",
                "cache_hit_tokens",
                "input_cache_hit_tokens",
                "prompt_cache_miss_tokens",
                "cache_miss_tokens",
                "input_cache_miss_tokens",
                "cache_write_tokens",
                "cache_creation_input_tokens",
            }
        }
        for field, allowed in (
            ("input_tokens_details", {"cached_tokens", "cache_write_tokens"}),
            ("prompt_tokens_details", {"cached_tokens", "cache_write_tokens"}),
            ("output_tokens_details", {"reasoning_tokens"}),
            ("completion_tokens_details", {"reasoning_tokens"}),
        ):
            details = usage.get(field)
            if isinstance(details, dict):
                safe[field] = {
                    key: value for key, value in details.items()
                    if key in allowed and type(value) is int and value >= 0
                }
        return safe

    def _map_http_status_error(self, status_code: int) -> str:
        if status_code == 401:
            return "provider.auth_invalid"
        if status_code == 403:
            return "provider.access_denied"
        if status_code == 404:
            return "provider.endpoint_not_found"
        if status_code == 408:
            return "provider.timeout"
        if status_code == 429:
            return "provider.rate_limited"
        if status_code in {502, 503, 504}:
            return "provider.upstream_unavailable"
        if status_code >= 500:
            return "provider.upstream_error"
        return "provider.invalid_request"

    def _read_http_error(self, response: httpx.Response) -> tuple[dict[str, Any], str, str]:
        status_message = f"http {response.status_code}"
        try:
            decoded = response.json()
        except ValueError:
            # Preserve bounded plain-text errors, not an entire decoded JSON response.
            return {}, self._bounded_error_message(response.text) or status_message, ""

        payload = decoded if isinstance(decoded, dict) else {}
        error = payload.get("error")
        details = error if isinstance(error, dict) else {}
        message = details.get("message")
        if not isinstance(message, str):
            message = payload.get("message")
        error_type = next((value.strip() for key in ("type", "code")
                           if isinstance(value := details.get(key), str) and value.strip()), "")
        return (payload, self._bounded_error_message(message) if isinstance(message, str)
                else status_message, error_type)

    def _bounded_error_message(self, message: str) -> str:
        return _truncate_upstream_error_message(message)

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
