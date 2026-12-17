from __future__ import annotations

import math
from dataclasses import dataclass
from threading import BoundedSemaphore
from typing import Any, Protocol

import httpx

from app.core.config import Settings
from app.domain.provider_response import response_too_large
from app.domain.site_knowledge.vector_profile_contract import SITE_KNOWLEDGE_VECTOR_BASE_URL

MAX_SEARCH_QUERY_CHARS = 500
MAX_SILICONFLOW_RERANK_CANDIDATES = 30
MAX_RERANK_DOCUMENT_CHARS = 1600
MAX_RERANK_RESPONSE_BYTES = 2_000_000


class SiteKnowledgeRerankError(RuntimeError):
    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message

    @property
    def public_reason(self) -> str:
        if isinstance(self.__cause__, httpx.TimeoutException):
            return "timeout"
        if self.error_code.endswith("overloaded"):
            return "busy"
        if self.error_code.endswith("invalid_response"):
            return "invalid_response"
        return "provider_error"


@dataclass(slots=True)
class RerankOutcome:
    results: list[dict[str, object]]
    metadata: dict[str, object]


class SiteKnowledgeReranker(Protocol):
    def rerank(self, *, query: str, results: list[dict[str, object]]) -> RerankOutcome: ...


def build_site_knowledge_reranker(settings: Settings) -> SiteKnowledgeReranker | None:
    provider = str(settings.site_knowledge_rerank_provider or "disabled").strip().lower()
    if provider == "disabled":
        return None
    if provider == "jina":
        return JinaSiteKnowledgeReranker(settings)
    raise SiteKnowledgeRerankError(
        "site_knowledge.rerank_provider_unsupported",
        f"site knowledge rerank provider '{provider}' is not supported",
    )


@dataclass(frozen=True, slots=True)
class SiliconFlowSiteKnowledgeReranker:
    """Protocol only: no settings registration or default transport."""

    transport: httpx.MockTransport
    model = "Qwen/Qwen3-Reranker-0.6B"

    def __post_init__(self) -> None:
        if not isinstance(self.transport, httpx.MockTransport):
            raise TypeError("Offline rerank requires MockTransport")

    def rerank(self, *, query: str, results: list[dict[str, object]]) -> RerankOutcome:
        count = len(results)
        info: dict[str, object] = {
            "provider": "siliconflow",
            "model": self.model,
            "candidate_count": count,
        }
        if count < 2:
            return RerankOutcome(
                results, {**info, "status": "skipped", "reason": "not_enough_candidates"}
            )

        if (
            not isinstance(query, str)
            or not query.strip()
            or len(query) > MAX_SEARCH_QUERY_CHARS
            or count > MAX_SILICONFLOW_RERANK_CANDIDATES
            or any(not isinstance(row, dict) for row in results)
            or any(
                row.get(key) is not None and not isinstance(row[key], str)
                for row in results
                for key in ("title", "match_context", "chunk")
            )
        ):
            raise SiteKnowledgeRerankError(
                "site_knowledge.rerank_invalid_input", "Invalid rerank group"
            )
        documents = [_document_text(row) for row in results]
        if not all(documents):
            raise SiteKnowledgeRerankError("site_knowledge.rerank_invalid_input", "Missing text")
        try:
            with httpx.Client(transport=self.transport, trust_env=False) as client:
                response = client.post(
                    f"{SITE_KNOWLEDGE_VECTOR_BASE_URL}/rerank",
                    follow_redirects=False,
                    json={
                        "model": self.model,
                        "query": query,
                        "documents": documents,
                        "top_n": count,
                        "return_documents": False,
                    },
                )
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise SiteKnowledgeRerankError(
                "site_knowledge.siliconflow_rerank_failed", "Rerank request failed"
            ) from error

        try:
            if response_too_large(response, max_bytes=MAX_RERANK_RESPONSE_BYTES):
                raise ValueError
            payload = response.json()
            rows = payload.get("results") if isinstance(payload, dict) else None
            if not isinstance(rows, list) or len(rows) != count:
                raise ValueError
            scores: dict[int, float] = {}
            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError
                index, score = row.get("index"), row.get("relevance_score")
                if (
                    type(index) is not int
                    or not 0 <= index < count
                    or index in scores
                    or isinstance(score, bool)
                    or not isinstance(score, (int, float))
                    or not math.isfinite(score)
                ):
                    raise ValueError
                scores[index] = score
        except (ValueError, OverflowError) as error:
            raise SiteKnowledgeRerankError(
                "site_knowledge.siliconflow_rerank_invalid_response", "Invalid ranking"
            ) from error

        meta = payload.get("meta")
        if isinstance(meta, dict):
            tokens = ("input_tokens", "output_tokens", "image_tokens")
            for name, keys in (
                ("tokens", tokens),
                ("billed_units", (*tokens, "search_units", "classifications")),
            ):
                values = meta.get(name)
                if isinstance(values, dict):
                    counts = {
                        k: values[k] for k in keys if type(values.get(k)) is int and values[k] >= 0
                    }
                    if counts:
                        info[name] = counts
        return RerankOutcome(
            [
                {
                    **results[i],
                    "reranked": True,
                    "rerank_provider": "siliconflow",
                    "rerank_model": self.model,
                    "rerank_score": scores[i],
                }
                for i in sorted(range(count), key=lambda i: -scores[i])
            ],
            {**info, "status": "succeeded", "reranked_count": count},
        )


class JinaSiteKnowledgeReranker:
    def __init__(self, settings: Settings) -> None:
        api_key = str(settings.site_knowledge_jina_api_key or "").strip()
        base_url = str(settings.site_knowledge_jina_base_url or "").strip().rstrip("/")
        model = str(settings.site_knowledge_jina_rerank_model or "").strip()
        if not api_key or not base_url or not model:
            raise SiteKnowledgeRerankError(
                "site_knowledge.jina_rerank_config_missing",
                "Jina API key, base URL, and rerank model are required",
            )
        self.api_key = api_key
        self.base_url = base_url
        self.model = model
        self.timeout_seconds = float(settings.site_knowledge_rerank_timeout_seconds)
        self.top_k = max(1, int(settings.site_knowledge_rerank_top_k))
        self.request_semaphore = BoundedSemaphore(
            max(1, int(settings.site_knowledge_rerank_max_concurrency))
        )

    def rerank(self, *, query: str, results: list[dict[str, object]]) -> RerankOutcome:
        candidates = results[: self.top_k]
        if len(candidates) <= 1:
            return RerankOutcome(
                results=results,
                metadata={
                    "status": "skipped",
                    "provider": "jina",
                    "model": self.model,
                    "candidate_count": len(candidates),
                    "reason": "not_enough_candidates",
                },
            )

        documents = [_document_text(candidate) for candidate in candidates]
        acquired = self.request_semaphore.acquire(timeout=self.timeout_seconds)
        if not acquired:
            raise SiteKnowledgeRerankError(
                "site_knowledge.jina_rerank_overloaded",
                "Jina rerank concurrency limit reached",
            )
        try:
            response = httpx.post(
                f"{self.base_url}/v1/rerank",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.model,
                    "query": query,
                    "documents": documents,
                    "return_documents": False,
                    "top_n": len(documents),
                },
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
            if response_too_large(response, max_bytes=MAX_RERANK_RESPONSE_BYTES):
                raise ValueError("rerank response exceeded the accepted size limit")
            payload = response.json()
        except Exception as error:
            raise SiteKnowledgeRerankError(
                "site_knowledge.jina_rerank_failed",
                "Jina rerank request failed",
            ) from error
        finally:
            self.request_semaphore.release()

        ranked_items = _parse_jina_results(
            payload.get("results") if isinstance(payload, dict) else None,
            candidate_count=len(candidates),
        )
        reranked_candidates: list[dict[str, object]] = []
        seen: set[int] = set()
        for index, score in ranked_items:
            seen.add(index)
            candidate = dict(candidates[index])
            candidate["reranked"] = True
            candidate["rerank_provider"] = "jina"
            candidate["rerank_model"] = self.model
            candidate["rerank_score"] = round(score, 4)
            reranked_candidates.append(candidate)

        for index, candidate in enumerate(candidates):
            if index in seen:
                continue
            fallback_candidate = dict(candidate)
            fallback_candidate["reranked"] = False
            reranked_candidates.append(fallback_candidate)

        return RerankOutcome(
            results=[*reranked_candidates, *results[len(candidates) :]],
            metadata={
                "status": "succeeded",
                "provider": "jina",
                "model": self.model,
                "candidate_count": len(candidates),
                "reranked_count": len(reranked_candidates),
            },
        )


def _document_text(result: dict[str, object]) -> str:
    title = str(result.get("title") or "").strip()
    context = str(result.get("match_context") or result.get("chunk") or "").strip()
    return "\n".join(part for part in (title, context) if part)[:MAX_RERANK_DOCUMENT_CHARS]


def _parse_jina_results(value: Any, *, candidate_count: int) -> list[tuple[int, float]]:
    if not isinstance(value, list):
        raise SiteKnowledgeRerankError(
            "site_knowledge.jina_rerank_invalid_response",
            "Jina rerank response did not include results",
        )
    ranked: list[tuple[int, float]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        index = _coerce_int(item.get("index"), default=-1)
        if index < 0 or index >= candidate_count:
            continue
        ranked.append(
            (
                index,
                _coerce_float(item.get("relevance_score"), default=0.0),
            )
        )
    if not ranked:
        raise SiteKnowledgeRerankError(
            "site_knowledge.jina_rerank_invalid_response",
            "Jina rerank response did not include valid result indexes",
        )
    ranked.sort(key=lambda item: -item[1])
    return ranked


def _coerce_float(value: Any, *, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _coerce_int(value: Any, *, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
