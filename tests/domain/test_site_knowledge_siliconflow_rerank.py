import json

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.domain.site_knowledge.rerankers import (
    SiliconFlowSiteKnowledgeReranker,
    SiteKnowledgeRerankError,
)


def test_siliconflow_rerank_not_registered():
    with pytest.raises(ValidationError, match="site_knowledge_rerank_provider"):
        Settings(_env_file=None, site_knowledge_rerank_provider="siliconflow")


@pytest.mark.parametrize("reported", [False, True])
def test_text_rerank_only_remaps_original_documents(reported):
    originals = [{"post_id": 1, "title": "甲", "chunk": "文"}, {"post_id": 2, "chunk": "乙"}]

    def respond(request):
        assert json.loads(request.content) == {
            "model": "Qwen/Qwen3-Reranker-0.6B",
            "query": "问",
            "documents": ["甲\n文", "乙"],
            "top_n": 2,
            "return_documents": False,
        }
        payload = {
            "results": [
                {"index": 1, "relevance_score": 0.75, "document": {"text": "untrusted"}},
                {"index": 0, "relevance_score": 0},
            ]
        }
        if reported:
            payload["meta"] = {
                "tokens": {"input_tokens": 30, "output_tokens": 0, "extra": "untrusted"},
                "billed_units": {"input_tokens": 42, "search_units": 1, "output_tokens": False},
            }
        return httpx.Response(200, json=payload)

    outcome = SiliconFlowSiteKnowledgeReranker(httpx.MockTransport(respond)).rerank(
        query="问", results=originals
    )
    assert [row["post_id"] for row in outcome.results] == [2, 1]
    assert [row["chunk"] for row in outcome.results] == ["乙", "文"]
    assert all("reranked" not in row for row in originals)
    assert "untrusted" not in repr(outcome)
    if reported:
        assert outcome.metadata["tokens"] == {"input_tokens": 30, "output_tokens": 0}
        assert outcome.metadata["billed_units"] == {"input_tokens": 42, "search_units": 1}
    else:
        assert "tokens" not in outcome.metadata and "billed_units" not in outcome.metadata


@pytest.mark.parametrize(
    "patch",
    [{"index": i} for i in (0, 2, -1, True, 1.0, "1", None)]
    + [{"relevance_score": s} for s in (None, "0", True, float("nan"), float("inf"))],
)
def test_malformed_rank_discards_whole_group(patch):
    def respond(request):
        rows = [{"index": 0, "relevance_score": 0.1}, {"index": 1, "relevance_score": 0.9, **patch}]
        return httpx.Response(200, content=json.dumps({"results": rows}))

    with pytest.raises(SiteKnowledgeRerankError) as error:
        SiliconFlowSiteKnowledgeReranker(httpx.MockTransport(respond)).rerank(
            query="q", results=[{"title": "A"}, {"title": "B"}]
        )
    assert error.value.public_reason == "invalid_response"


def test_rerank_rejects_nontext_before_dispatch():
    def respond(request):
        pytest.fail("unexpected request")

    with pytest.raises(SiteKnowledgeRerankError):
        SiliconFlowSiteKnowledgeReranker(httpx.MockTransport(respond)).rerank(
            query="q", results=[{"chunk": {"image": "x"}}, {"title": "B"}]
        )


@pytest.mark.parametrize(
    ("query", "rows"),
    [
        ("x" * 501, [{"title": "x"}] * 2),
        ("q", [{"title": "x"}] * 31),
        ("q", [None, {"title": "x"}]),
    ],
)
def test_invalid_group_never_sent(query, rows):
    transport = httpx.MockTransport(lambda _: pytest.fail("unexpected request"))
    with pytest.raises(SiteKnowledgeRerankError, match="Invalid rerank group"):
        SiliconFlowSiteKnowledgeReranker(transport).rerank(query=query, results=rows)


def test_protocol_rejects_network_transport():
    with httpx.HTTPTransport() as transport, pytest.raises(TypeError, match="MockTransport"):
        SiliconFlowSiteKnowledgeReranker(transport)


def test_boundary_group_never_follows_redirect():
    calls = []

    def respond(request):
        calls.append(str(request.url))
        return httpx.Response(307, headers={"Location": "https://other.invalid/"})

    with pytest.raises(SiteKnowledgeRerankError, match="request failed"):
        SiliconFlowSiteKnowledgeReranker(httpx.MockTransport(respond)).rerank(
            query="问" * 500, results=[{"chunk": "x"}] * 30
        )
    assert calls == ["https://api.siliconflow.cn/v1/rerank"]
