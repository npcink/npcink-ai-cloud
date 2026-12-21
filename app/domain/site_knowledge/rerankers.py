from __future__ import annotations

import math
import re
from dataclasses import dataclass

import httpx

from app.core.config import Settings
from app.domain.provider_response import response_too_large
from app.domain.site_knowledge.vector_profile_contract import (
    RERANK_MODEL,
    SITE_KNOWLEDGE_VECTOR_BASE_URL,
)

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


def build_site_knowledge_reranker(
    settings: Settings,
) -> SiliconFlowSiteKnowledgeReranker | None:
    provider = str(settings.site_knowledge_rerank_provider or "disabled").strip().lower()
    if provider == "disabled":
        return None
    if provider == "siliconflow":
        return SiliconFlowSiteKnowledgeReranker()
    raise SiteKnowledgeRerankError(
        "site_knowledge.rerank_provider_unsupported",
        f"site knowledge rerank provider '{provider}' is not supported",
    )


@dataclass(frozen=True, slots=True)
class SiliconFlowSiteKnowledgeReranker:
    """A managed connection alone never authorizes network access."""

    transport: httpx.MockTransport | None = None
    model = RERANK_MODEL

    @staticmethod
    def documents(query: str, results: list[dict[str, object]]) -> list[str]:
        count = len(results)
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
        return documents

    def __post_init__(self) -> None:
        if self.transport is not None and not isinstance(self.transport, httpx.MockTransport):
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

        documents = self.documents(query, results)
        if self.transport is None:
            raise SiteKnowledgeRerankError("site_knowledge.rerank_unavailable", "No transport")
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

        return self.parse_response(response, results)

    def parse_response(
        self, response: httpx.Response, results: list[dict[str, object]]
    ) -> RerankOutcome:
        count = len(results)
        info: dict[str, object] = {
            "provider": "siliconflow", "model": self.model, "candidate_count": count,
        }
        try:
            if response_too_large(response, max_bytes=MAX_RERANK_RESPONSE_BYTES):
                raise ValueError
            payload = response.json()
            if not isinstance(payload, dict) or payload.get("model", self.model) != self.model:
                raise ValueError
            rows = payload.get("results")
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
        except (ValueError, OverflowError, RecursionError) as error:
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
                    if name == "tokens" and any(
                        type(values[k]) is not int or not 0 <= values[k] <= 2147483647
                        for k in keys if k in values
                    ):
                        continue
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


def mask_article_text(text: str) -> str:
    return re.sub(r"https?://\S+|[\w.+-]+@[\w.-]+\.[a-z]{2,}|\d{7,}", "[removed]", text, flags=re.I)


def article_excerpt(row: dict[str, object]) -> str:
    title = str(row.get("title") or "")
    text = str(row.get("match_context") or row.get("chunk") or "")
    return mask_article_text((title + "\n" + text[:320])[:500])


def _document_text(result: dict[str, object]) -> str:
    title = str(result.get("title") or "").strip()
    context = str(result.get("match_context") or result.get("chunk") or "").strip()
    return "\n".join(part for part in (title, context) if part)[:MAX_RERANK_DOCUMENT_CHARS]
