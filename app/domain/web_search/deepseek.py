"""DeepSeek web tool wire format only. Pass a client based at the API origin, without /v1."""

import httpx

from app.domain.web_search.contracts import validate_public_source_url

PRODUCT_QUERY_LIMIT = 128  # Cloud product policy, not the provider's query limit.


def search_request(client: httpx.Client, query: str, count: int) -> httpx.Request:
    if not isinstance(query, str) or not query.strip():
        raise ValueError("web_search.query_required")
    if len(query) > PRODUCT_QUERY_LIMIT:
        raise ValueError("web_search.query_too_long")
    if type(count) is not int or not 1 <= count <= 50:
        raise ValueError("web_search.invalid_count")
    return client.build_request("POST", "/v1/tools/search", json={"query": query, "count": count})


def fetch_request(client: httpx.Client, url: str) -> httpx.Request:
    return client.build_request(
        "POST", "/v1/tools/fetch", json={"url": validate_public_source_url(url)}
    )


def _payload(response: httpx.Response) -> dict[str, object]:
    status = response.status_code
    if status != 200:
        if status in (401, 403):
            raise ValueError("provider.auth_invalid")
        if status == 429:
            raise ValueError("provider.rate_limited")
        if status >= 500:
            raise ValueError("provider.unavailable")
        raise ValueError(f"web_search.deepseek_http_{status}")
    try:
        data = response.json()
    except ValueError:
        raise ValueError("provider.output_contract_invalid") from None
    if not isinstance(data, dict) or "error" in data:
        raise ValueError("provider.output_contract_invalid")
    return data


def parse_search(response: httpx.Response) -> tuple[list[dict[str, object]], bool]:
    """Return normalized rows and billability before downstream evidence filtering."""
    rows = _payload(response).get("results")
    if not isinstance(rows, list):
        raise ValueError("provider.output_contract_invalid")
    results: list[dict[str, object]] = []
    for row in rows:
        if not isinstance(row, dict) or not all(
            isinstance(row.get(key), str) for key in ("url", "title", "snippet")
        ):
            raise ValueError("provider.output_contract_invalid")
        score = row.get("rerank_score")
        if isinstance(score, bool) or not isinstance(score, (float, int)) or not 0 <= score <= 3:
            raise ValueError("provider.output_contract_invalid")
        results.append(
            {
                "url": row["url"],
                "title": row["title"],
                "snippet": row["snippet"],
                "score": score / 3,
            }
        )
    return results, bool(rows)


def parse_fetch(response: httpx.Response) -> tuple[dict[str, str], bool]:
    """A billable preview is not evidence of the final URL."""
    data = _payload(response)
    title, content = data.get("title"), data.get("content")
    if not isinstance(title, str) or not isinstance(content, str):
        raise ValueError("provider.output_contract_invalid")
    return {"title": title, "content": content, "url_match": "unverified"}, bool(content.strip())
