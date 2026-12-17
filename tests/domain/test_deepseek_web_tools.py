import json

import httpx
import pytest

from app.domain.web_search.deepseek import fetch_request, parse_fetch, parse_search, search_request

URL = "https://example.com/article"
ROW = {"url": URL, "title": "标题", "snippet": "摘要"}


def test_send_once_per_tool_and_reject_invalid_inputs_before_dispatch() -> None:
    query = "搜🔍" * 64
    sent: list[tuple[str, str, object]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-test-client"] == "configured"
        sent.append((request.method, str(request.url), json.loads(request.content)))
        if request.url.path == "/v1/tools/search":
            return httpx.Response(200, json={"results": []})
        return httpx.Response(429)

    with httpx.Client(
        base_url="https://api.deepseek.com",
        transport=httpx.MockTransport(handle),
        headers={"x-test-client": "configured"},
        trust_env=False,
    ) as client:
        assert parse_search(client.send(search_request(client, query, 5))) == ([], False)
        with pytest.raises(ValueError, match="rate_limited"):
            parse_fetch(client.send(fetch_request(client, URL)))
        with pytest.raises(ValueError, match="query_too_long"):
            search_request(client, query + "字", 5)
        with pytest.raises(ValueError, match="query_required"):
            search_request(client, " ", 5)
        with pytest.raises(ValueError, match="invalid_count"):
            search_request(client, query, 51)
        with pytest.raises(ValueError):
            fetch_request(client, "http://127.0.0.1/")
    assert sent == [
        ("POST", "https://api.deepseek.com/v1/tools/search", {"query": query, "count": 5}),
        ("POST", "https://api.deepseek.com/v1/tools/fetch", {"url": URL}),
    ]


def test_search_score_and_empty_result() -> None:
    rows = [{**ROW, "rerank_score": score} for score in (0, 1.5, 3)]
    results, billable = parse_search(httpx.Response(200, json={"results": rows}))
    assert billable and results == [{**ROW, "score": score} for score in (0, 0.5, 1)]
    assert parse_search(httpx.Response(200, json={"results": []})) == ([], False)


@pytest.mark.parametrize(
    "rows",
    [None, {}, [ROW]] + [[{**ROW, "rerank_score": score}] for score in (4, True, False, None)],
)
def test_invalid_search_is_not_empty_success(rows: object) -> None:
    with pytest.raises(ValueError, match="output_contract_invalid"):
        parse_search(httpx.Response(200, json={"results": rows}))


def test_fetch_is_preview_only() -> None:
    page = {"title": "", "content": "# Markdown"}
    assert parse_fetch(httpx.Response(200, json={**page, "resolved_url": URL})) == (
        {**page, "url_match": "unverified"},
        True,
    )
    assert not parse_fetch(httpx.Response(200, json={"title": "", "content": ""}))[1]


@pytest.mark.parametrize("field", ["title", "content"])
def test_fetch_requires_strings_even_when_empty(field: str) -> None:
    page = {"title": "", "content": ""}
    del page[field]
    for invalid in (page, {**page, field: None}):
        with pytest.raises(ValueError, match="output_contract_invalid"):
            parse_fetch(httpx.Response(200, json=invalid))


@pytest.mark.parametrize(
    "status, code",
    [
        (200, "output_contract_invalid"),
        (402, "deepseek_http_402"),
        (429, "rate_limited"),
        (503, "unavailable"),
    ],
)
def test_status_before_json(status: int, code: str) -> None:
    with pytest.raises(ValueError, match=code):
        parse_fetch(httpx.Response(status, content=b"not json"))
