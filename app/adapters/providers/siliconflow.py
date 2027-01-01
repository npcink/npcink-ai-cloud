from __future__ import annotations

import atexit
import math
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from threading import Lock
from typing import Any
from urllib.request import getproxies

import httpx

from app.adapters.providers.base import (
    ProviderExecutionError,
    ProviderExecutionRequest,
    ProviderExecutionResult,
)
from app.adapters.providers.compatibility import NormalizedProviderUsage, read_openai_usage
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.domain.provider_response import response_too_large
from app.domain.site_knowledge.vector_profile_contract import RERANK_MODEL, VL_DIMENSIONS, VL_MODEL


@lru_cache(maxsize=1)
def _direct_pool(pid: int) -> httpx.HTTPTransport:
    # Never borrow sockets opened by a parent worker.
    pool = httpx.HTTPTransport(trust_env=False, retries=0)

    def close_owned_pool() -> None:
        # A forked child inherits callbacks, but not the threads owning parent locks.
        if os.getpid() == pid:
            pool.close()

    atexit.register(close_owned_pool)
    return pool


_pool_lock = Lock()


def _reset_pool_lock() -> None:
    global _pool_lock
    _pool_lock = Lock()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_pool_lock)


class _BorrowedTransport(httpx.BaseTransport):
    # BaseTransport.close is a no-op: clients own headers/cookies, not the pool.
    def handle_request(self, request: httpx.Request) -> httpx.Response:
        # lru_cache alone can construct several pools on simultaneous misses.
        with _pool_lock:
            pool = _direct_pool(os.getpid())
        return pool.handle_request(request)


@dataclass(frozen=True, slots=True)
class MediaEmbeddingUsage(NormalizedProviderUsage):
    image_tokens: int = 0

    @property
    def prompt_tokens(self) -> int:
        return self.total_input_tokens - self.image_tokens


class SiliconFlowProviderAdapter(OpenAIProviderAdapter):
    direct_image_origin = "https://api.siliconflow.cn/v1"
    provider_id = "siliconflow"
    display_name = "SiliconFlow"
    adapter_type = "siliconflow"

    @staticmethod
    def _vl_vector(response_json: dict[str, Any]) -> tuple[list[float], float]:
        # One segment per call. Never take row zero from a malformed batch.
        rows = response_json.get("data")
        row = rows[0] if isinstance(rows, list) and len(rows) == 1 else None
        raw = row.get("embedding") if isinstance(row, dict) else None
        invalid = ProviderExecutionError(
            "provider.output_contract_invalid", "Invalid VL embedding response", retryable=False,
        )
        if (
            response_json.get("model") != VL_MODEL or not isinstance(row, dict)
            or type(row.get("index")) is not int or row["index"] != 0
            or not isinstance(raw, list) or len(raw) != VL_DIMENSIONS
            or any(type(x) not in (int, float) for x in raw)
        ):
            raise invalid
        try:
            norm = math.hypot(*raw)
        except OverflowError:
            raise invalid from None
        if not math.isfinite(norm) or not norm:
            raise invalid

        return raw, norm

    def _request_transport(self, endpoint_variant: str) -> httpx.BaseTransport | None:
        if self.transport is not None or self.base_url != self.direct_image_origin:
            return self.transport
        if endpoint_variant == "embeddings":
            # Explicit transports disable HTTPX environment discovery. Preserve
            # its original behavior for proxies and custom certificate stores.
            if getproxies().keys() - {"no"} or any(
                os.getenv(key) for key in ("SSL_CERT_FILE", "SSL_CERT_DIR")
            ):
                return None
        elif endpoint_variant not in ("media_embedding", "article_rerank"):
            return self.transport
        return _BorrowedTransport()

    def embed_media(
        self, source: str | dict[str, str]
    ) -> tuple[list[float], NormalizedProviderUsage]:
        """Only for the independently metered media path. Never expose upstream bodies."""
        invalid = ProviderExecutionError(
            "provider.output_contract_invalid", "Invalid media embedding", retryable=False
        )
        if self.base_url != self.direct_image_origin or not self.api_key or self.extra_headers:
            raise invalid
        try:
            with httpx.Client(
                transport=self._request_transport("media_embedding"), trust_env=False,
                timeout=15, follow_redirects=False,
            ) as client:
                response = client.post(
                    self.direct_image_origin + "/embeddings",
                    headers=self._build_http_headers(),
                    json={"model": VL_MODEL, "input": source},
                ).raise_for_status()
            if response_too_large(response, max_bytes=2_000_000):
                raise invalid
            body = response.json()
        except httpx.HTTPStatusError as exc:
            raise ProviderExecutionError(
                self._map_http_status_error(exc.response.status_code),
                "Media embedding request failed",
                retryable=False,
            ) from None
        except httpx.TimeoutException:
            raise ProviderExecutionError(
                "provider.timeout", "Media embedding request timed out", retryable=False
            ) from None
        except (httpx.DecodingError, ValueError, RecursionError):
            raise invalid from None
        except httpx.HTTPError:
            raise ProviderExecutionError(
                "provider.network_error", "Media embedding request failed", retryable=False
            ) from None
        if not isinstance(body, dict) or body.get("model") != VL_MODEL:
            raise invalid
        u = body.get("usage")
        if not isinstance(u, dict) or any(type(v) is not int or v < 0 for v in u.values()):
            raise invalid
        image = isinstance(source, dict)
        if (
            set(u) - {"prompt_tokens", "total_tokens", "completion_tokens", "image_tokens"}
            or "prompt_tokens" not in u
            or u.get("completion_tokens", 0) != 0
            or (u.get("image_tokens", 0) > 0) != image
            or (image and "completion_tokens" not in u)
            or u.get("total_tokens") != u["prompt_tokens"] + u.get("image_tokens", 0)
            or not 0 < u["total_tokens"] <= 32768
        ):
            raise invalid
        tokens = u["total_tokens"]
        usage = MediaEmbeddingUsage(tokens, 0, tokens, 0, 0, image_tokens=u.get("image_tokens", 0))
        try:
            raw, norm = self._vl_vector(body)
        except ProviderExecutionError as exc:
            exc.reported_usage = usage
            raise
        return [x / norm for x in raw], usage

    def rank_articles(self, query: str, documents: list[str]) -> httpx.Response:
        """Only called after the managed reader's independent rerank budget claim."""
        with httpx.Client(
            transport=self._request_transport("article_rerank"), trust_env=False, timeout=0.8
        ) as client:
            return client.post(
                f"{self.direct_image_origin}/rerank", headers=self._build_http_headers(),
                follow_redirects=False, json={"model": RERANK_MODEL, "query": query,
                    "documents": documents, "top_n": len(documents), "return_documents": False},
            ).raise_for_status()

    def __init__(
        self,
        *,
        base_url: str = direct_image_origin,
        api_key: str,
        timeout_seconds: float = 30.0,
        app_name: str = "npcink-ai-cloud",
        image_output_hosts: Iterable[str] = (),
        image_response_format: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            base_url=base_url,
            api_key=api_key,
            organization=None,
            timeout_seconds=timeout_seconds,
            app_name=app_name,
            allow_sample_catalog=False,
            allow_sample_execution=False,
            provider_label=self.display_name,
            model_namespace_prefix=self.provider_id,
            image_output_hosts=image_output_hosts,
            image_response_format=image_response_format,
            transport=transport,
        )

    def _build_http_request(self, request: ProviderExecutionRequest) -> tuple[str, dict[str, Any]]:
        path, payload = super()._build_http_request(request)
        if request.endpoint_variant == "embeddings" and payload.get("model") == VL_MODEL:
            source = payload["input"]
            if (
                not isinstance(source, str) or not source.strip()
                or set(request.input_payload) not in ({"text"}, {"input"})
                or any(rate is not None for rate in (
                    request.price_input, request.price_output,
                    request.price_cache_read, request.price_cache_write,
                ))
            ):
                raise ProviderExecutionError(
                    "provider.invalid_request",
                    "VL embedding requires one text input",
                    retryable=False,
                )
        if request.endpoint_variant != "image_generations" or (
            payload.get("model") not in {"Tongyi-MAI/Z-Image-Turbo", "Kwai-Kolors/Kolors"}
        ):
            return path, payload
        options = self._resolve_request_options(request.input_payload)
        count = options.get("n", 1)
        if isinstance(count, bool) or not isinstance(count, int) or count != 1:
            raise ProviderExecutionError(
                "provider.unsupported_operation",
                "Native image generation supports one image per request",
            )
        # Native single-image requests use image_size, not the platform's ratio/resolution
        # hints. Its documented response is images[].url; do not force an OpenAI
        # response_format or forward generic parameters it does not advertise.
        image_payload: dict[str, Any] = {
            "model": payload["model"],
            "prompt": payload["prompt"],
            "image_size": self._image_size(options, payload),
        }
        for key in ("seed", "negative_prompt"):
            if key in payload:
                image_payload[key] = payload[key]
            elif key in options:
                image_payload[key] = options[key]
        return path, image_payload

    def _build_http_result(
        self, request: ProviderExecutionRequest, response_json: dict[str, Any], latency_ms: int,
        *, sent_payload: dict[str, Any],
    ) -> ProviderExecutionResult:
        # Keep native images[].url only for a provably identical single-image alias.
        # Any mismatch must still hit the shared ambiguous_lists gate before delivery.
        if (
            request.endpoint_variant == "image_generations"
            and self.base_url == self.direct_image_origin
            and sent_payload.get("model") == "Kwai-Kolors/Kolors"
            and isinstance(images := response_json.get("images"), list)
            and len(images) == 1 and isinstance(images[0], dict)
            and images[0].keys() == {"url"} and isinstance(images[0]["url"], str)
            and response_json.get("data") == images
        ):
            response_json = response_json.copy()
            del response_json["data"]
        if request.endpoint_variant != "embeddings" or sent_payload.get("model") != VL_MODEL:
            return super()._build_http_result(
                request, response_json, latency_ms, sent_payload=sent_payload,
            )
        raw, norm = self._vl_vector(response_json)
        usage = response_json.get("usage")
        # Embeddings have no generated tokens; an explicit contradiction is not evidence.
        _, reported = read_openai_usage(
            {"completion_tokens": 0, **usage} if isinstance(usage, dict) else {},
            input_field="prompt_tokens", output_field="completion_tokens", verify_reported=True,
        )
        if reported and reported.output_tokens:
            reported = None
        return ProviderExecutionResult(
            output={"embedding": [x / norm for x in raw], "dimensions": VL_DIMENSIONS,
                    "model_id": VL_MODEL, "reported_model_id": response_json["model"],
                    "requested_model_id": request.model_id},
            latency_ms=latency_ms, tokens_in=reported.total_input_tokens if reported else 0,
            tokens_out=0, cost=0, reported_usage=reported,
        )

    @staticmethod
    def _image_size(options: dict[str, Any], payload: dict[str, Any]) -> str:
        size = payload.get("image_size") or options.get("size")
        if size is not None:
            match = re.fullmatch(r"([0-9]+)x([0-9]+)", str(size))
            if match and all(
                256 <= int(value) <= 2048 and int(value) % 8 == 0 for value in match.groups()
            ):
                return str(size)
            raise ProviderExecutionError(
                "provider.unsupported_operation", "Native image size is not supported"
            )
        ratio = str(options.get("aspect_ratio") or "1:1")
        match = re.fullmatch(r"([1-9][0-9]?):([1-9][0-9]?)", ratio)
        default = "medium" if payload.get("model") == "Kwai-Kolors/Kolors" else "low"
        resolution = str(options.get("resolution") or default)
        edge = {"low": 512, "medium": 1024, "high": 1536}.get(resolution)
        if match is None or edge is None:
            raise ProviderExecutionError(
                "provider.unsupported_operation", "Native image dimensions are not supported"
            )
        width_ratio, height_ratio = (int(value) for value in match.groups())
        longest = max(width_ratio, height_ratio)
        width = max(64, round(edge * width_ratio / longest / 8) * 8)
        height = max(64, round(edge * height_ratio / longest / 8) * 8)
        return f"{width}x{height}"
