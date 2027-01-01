from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.adapters.queue.in_memory import InMemoryRuntimeQueue
from app.api.main import create_app
from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import (
    CreditLedgerEntry,
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderCallRecord,
    RunRecord,
    UsageMeterEvent,
)
from app.core.services import CloudServices
from app.domain.runtime.service import RuntimeService
from app.domain.web_search.contracts import (
    WebSearchContractViolation,
    validate_public_source_url,
)
from tests.api.web_search_support import seed_search
from tests.conftest import (
    TEST_ADMIN_SESSION_SECRET,
    TEST_PORTAL_JWT_SECRET,
    build_auth_headers,
    merge_json_headers,
    seed_site_auth,
)


def _sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'web-search.sqlite3'}"


def _build_client(
    tmp_path: Path,
    *,
    settings_overrides: dict[str, object] | None = None,
) -> tuple[str, TestClient]:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    seed_site_auth(
        database_url,
        site_id="site_alpha",
        scopes=["runtime:execute", "runtime:read"],
    )
    settings_kwargs: dict[str, object] = {
        "project_name": "Npcink AI Cloud Web Search Test",
        "environment": "test",
        "database_url": database_url,
        "redis_url": "redis://localhost:6379/0",
        "admin_session_secret": TEST_ADMIN_SESSION_SECRET,
        "portal_jwt_secret": TEST_PORTAL_JWT_SECRET,
    }
    settings_kwargs.update(settings_overrides or {})
    settings = Settings(_env_file=None, **settings_kwargs)
    client = TestClient(
        create_app(
            CloudServices(
                settings=settings,
                providers={},
                runtime_queue=InMemoryRuntimeQueue(),
            )
        )
    )
    return database_url, client


def _payload(
    input_overrides: dict[str, Any] | None = None,
    *,
    ability_name: str = "npcink-cloud/web-search",
) -> dict[str, Any]:
    input_payload: dict[str, Any] = {
        "contract_version": "web_search.v1",
        "query": "latest WordPress AI search trends",
        "intent": "news",
        "max_results": 3,
        "recency_days": 7,
        "language": "en",
        "region": "US",
        "evidence_policy": {
            "min_score": 0,
            "required_sources": 1,
            "no_hit_policy": "abstain",
        },
        "write_posture": "suggestion_only",
    }
    input_payload.update(input_overrides or {})
    return {
        "ability_name": ability_name,
        "contract_version": "web_search.v1",
        "execution_pattern": "inline",
        "storage_mode": "result_only",
        "timeout_seconds": 20,
        "retry_max": 0,
        "input": input_payload,
        "policy": {"allow_fallback": True},
    }


def _execute(
    client: TestClient,
    payload: dict[str, Any],
    *,
    idempotency_key: str = "web-search-idem",
    nonce: str | None = None,
) -> Any:
    body = json.dumps(payload).encode("utf-8")
    headers = merge_json_headers(
        build_auth_headers(
            "POST",
            "/v1/runtime/execute",
            site_id="site_alpha",
            key_id="key_default",
            idempotency_key=idempotency_key,
            nonce=nonce or f"nonce-{idempotency_key}",
            trace_id="websearch0000000000000000000000",
            body=body,
        )
    )
    return client.post("/v1/runtime/execute", content=body, headers=headers)


@pytest.mark.parametrize(
    "source_url",
    [
        "http://127.0.0.1/private",
        "http://127.1/private",
        "http://0x7f.0.0.1/private",
        "http://%31%32%37.0.0.1/",
        "http://example.org:invalid/",
        "https://example.org/\nother",
        "https://[::1]/private",
        "http://169.254.169.254/latest/meta-data",
        "http://localhost/article",
        "https://user:password@example.com/article",
        "file:///etc/passwd",
    ],
)
def test_source_extraction_preview_rejects_non_public_urls(
    tmp_path: Path,
    source_url: str,
) -> None:
    _, client = _build_client(tmp_path)
    response = _execute(
        client,
        _payload(
            {
                "query": source_url,
                "source_url": source_url,
                "intent": "source_extraction_preview",
                "max_results": 1,
            }
        ),
        idempotency_key=f"source-extraction-block-{abs(hash(source_url))}",
    )

    assert response.status_code == 400
    assert response.json()["error_code"] in {
        "runtime.pii_classification_required",
        "web_search.source_url_credentials_forbidden",
        "web_search.source_url_invalid",
        "web_search.source_url_not_public",
    }


def test_source_extraction_contract_rejects_credential_bearing_url() -> None:
    with pytest.raises(WebSearchContractViolation) as error:
        validate_public_source_url("https://user:password@example.com/article")

    assert error.value.error_code == "web_search.source_url_credentials_forbidden"


def test_source_extraction_contract_rejects_query_url_mismatch(tmp_path: Path) -> None:
    _, client = _build_client(tmp_path)
    response = _execute(
        client,
        _payload(
            {
                "query": "https://example.com/requested",
                "source_url": "https://example.com/different",
                "intent": "source_extraction_preview",
                "max_results": 1,
            }
        ),
        idempotency_key="source-extraction-query-mismatch",
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == "web_search.source_query_mismatch"


def test_web_search_rejects_provider_keys_in_runtime_input(tmp_path: Path) -> None:
    _, client = _build_client(tmp_path)

    response = _execute(
        client,
        _payload({"provider_key": "tvly-user-secret"}),
        idempotency_key="web-search-forbid-provider-key",
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == "runtime.secret_input_detected"


@pytest.mark.parametrize(
    "mode,expected",
    [
        ("ok", 0.003),
        ("free", 0),
        ("filtered", 0.003),
        ("blocked", 0.003),
        ("empty", 0),
        ("timeout", None),
        ("malformed", None),
        ("oversize", None),
        ("429", 0),
        ("503", 0),
        ("zhihu_search", 0.003),
        ("zhihu_hot_list", 0.007),
        ("zhihu_error", None),
    ],
)
def test_signed_search_single_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, expected: float | None
) -> None:
    url, client = _build_client(tmp_path)
    seed_search(client.app.state.services.settings, mode)
    sent = []
    zhihu = mode.startswith("zhihu")
    hot = mode == "zhihu_hot_list"
    provider = "zhihu" if zhihu else "deepseek_search"
    query = "字" * 128
    fields: dict[str, Any] = {
        "query": query,
        "enhance_with_reader": True,
        "allow_fallback": mode != "ok" and not zhihu,
    }
    if zhihu:
        intent = "zhihu_hot_topics" if hot else "zhihu_research"
        fields.update(
            provider=provider,
            intent=intent,
            managed_source=intent,
            source_type="zhihu_hot_list" if hot else "zhihu_search",
        )
    if mode == "filtered":
        fields["evidence_policy"] = {"min_score": 0.8}
    if mode == "blocked":
        fields["allowed_domains"] = ["not-example.org"]

    def send(request: httpx.Request) -> httpx.Response:
        sent.append(request.method)
        with get_session(url) as other:
            pair = list(other.scalars(select(ProviderBudgetClaim)))
            assert len(pair) == 2 and all(c.status == "claimed" and c.unit == "CNY" for c in pair)
        assert request.headers["Authorization"] == "Bearer synthetic-search-only"
        if zhihu:
            assert request.method == "GET" and request.url.host == "developer.zhihu.com"
            assert request.url.path == "/api/v1/content/" + ("hot_list" if hot else "zhihu_search")
            assert dict(request.url.params) == (
                {"Limit": "3"} if hot else {"Query": query, "Count": "3"}
            )
            if mode == "zhihu_error":
                return httpx.Response(200, json={"Code": 401, "Message": "hidden-error"})
            return httpx.Response(
                200,
                json={
                    "Code": 0,
                    "Data": {
                        "Items": [
                            {
                                "Title": "Topic",
                                "Url": "https://example.org/article",
                                "Summary": "Summary",
                            },
                        ]
                    },
                },
            )
        assert (
            str(request.url) == "https://api.deepseek.com/v1/tools/search"
            and request.method == "POST"
        )
        assert json.loads(request.content) == {"query": query, "count": 3}
        if mode == "timeout":
            raise httpx.ReadTimeout("hidden-error")
        if mode.isdigit():
            return httpx.Response(int(mode), json={"message": "hidden-error"})
        if mode == "malformed":
            return httpx.Response(200, json={"results": None})
        if mode == "oversize":
            return httpx.Response(200, headers={"Content-Length": "3000000"}, json={"results": []})
        return httpx.Response(
            200,
            json={
                "results": []
                if mode == "empty"
                else [
                    {
                        "title": "Evidence",
                        "url": "https://example.org/a",
                        "snippet": "test",
                        "rerank_score": 2,
                    },
                ]
            },
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda self, request: send(request))
    payload = _payload(fields)
    payload["policy"]["allow_fallback"] = fields["allow_fallback"]
    response = _execute(client, payload)
    assert response.status_code == 200, response.text
    assert "hidden-error" not in response.text and "synthetic-search-only" not in response.text
    data = response.json()["data"]
    assert data["status"] == ("failed" if expected is None or mode.isdigit() else "succeeded"), data
    if data["status"] == "succeeded":
        result = data["result"]
        assert result["provider"] == provider and "reader_enhancement" not in result
        assert result["result_count"] == int(mode not in {"filtered", "blocked", "empty"})
        assert result["evidence_gate"]["allows_web_grounded_assertion"] == bool(
            result["result_count"]
        )
        assert result["write_posture"] == "suggestion_only" and not result["direct_wordpress_write"]
    item = RuntimeService(url).get_runtime_run_evidence(site_id="site_alpha")["items"][0]
    assert item["search_result_count"] == (
        data["result"]["result_count"] if data["status"] == "succeeded" else None
    )
    replay = _execute(client, payload, nonce="repeat-query").json()["data"]
    assert replay["idempotent_replay"] and replay["run_id"] == data["run_id"]
    assert len(sent) == 1
    with get_session(url) as session:
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2 and {c.period_kind for c in claims} == {"day", "month"}
        assert all(
            c.status == "reconciled" and c.actual_cost == expected and c.provider_id == provider
            for c in claims
        )
        assert all(
            session.get(ProviderBudgetCounter, c.scope_key).reserved_cost
            == (c.reserved_cost if expected is None else expected)
            for c in claims
        )
        (call,) = session.scalars(select(ProviderCallRecord))
        assert call.cost == 0 and call.provider_id == provider
        money = [
            (e.meter_key, e.quantity, e.currency)
            for e in session.scalars(select(UsageMeterEvent))
            if e.meter_key.startswith("cost")
        ]
        assert money == ([] if expected is None else [("cost_cny", expected, "CNY")])
        assert sorted(
            row.ai_credit_delta for row in session.scalars(select(CreditLedgerEntry))
        ) == ([-round(expected * 130, 2)] if expected else [])


@pytest.mark.parametrize("mode", ["missing", "off", "usd", "day", "month", "disabled", "unpriced"])
def test_search_never_borrows_a_price_or_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    url, client = _build_client(tmp_path)
    seed_search(client.app.state.services.settings, mode)
    monkeypatch.setattr(
        httpx.HTTPTransport, "handle_request", lambda *a: pytest.fail("unexpected HTTP")
    )
    data = _execute(client, _payload({"query_price_cny": {"amount": 0}})).json()["data"]
    assert data["status"] == "failed"
    with get_session(url) as session:
        assert not session.scalar(select(ProviderBudgetClaim)) and not session.scalar(
            select(ProviderCallRecord)
        )
        assert [e.meter_key for e in session.scalars(select(UsageMeterEvent))] == ["runs"]


@pytest.mark.parametrize(
    "fields",
    [
        {"provider": "tavily"},
        {"intent": "zhihu_global_search"},
        {"intent": "zhida_simple"},
        {"intent": "zhida_deep"},
        {"intent": "zhida_deepsearch"},
        {"managed_source": "zhihu_research"},
        {"intent": "zhihu_research", "provider": "zhihu", "source_type": "zhihu_research"},
        {"intent": "zhihu_hot_topics", "provider": "zhihu", "source_type": "zhihu_search"},
        {
            "intent": "zhihu_research",
            "provider": "zhihu",
            "source_type": "zhihu_search",
            "managed_source": "zhihu_hot_topics",
        },
        {"provider": "deepseek_search", "source_type": "zhihu_search"},
        {"query": "字" * 129},
        {"source_url": "https://example.org/a"},
        {"intent": "source_extraction_preview", "query": "https://example.org/a"},
    ],
)
def test_reject_unsupported_source_before_acceptance(
    tmp_path: Path, fields: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, client = _build_client(tmp_path)
    seed_search(client.app.state.services.settings)
    monkeypatch.setattr(
        httpx.HTTPTransport, "handle_request", lambda *a: pytest.fail("unexpected HTTP")
    )
    assert _execute(client, _payload(fields)).status_code == 400
    with get_session(url) as session:
        assert not session.scalar(select(RunRecord)) and not session.scalar(
            select(ProviderBudgetClaim)
        )


@pytest.mark.parametrize(
    "mode,amount",
    [
        ("content", 0.006),
        ("free", 0),
        ("empty", 0),
        ("403", 0),
        ("timeout", None),
        ("malformed", None),
        ("oversize", None),
    ],
)
def test_signed_explicit_fetch_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, amount: float | None
) -> None:
    db, client = _build_client(tmp_path)
    seed_search(client.app.state.services.settings, "page_" + mode)
    url = "https://example.org/" + "a" * 138
    sent = []

    def send(self: object, request: httpx.Request) -> httpx.Response:
        sent.append(request.method)
        assert str(request.url) == "https://api.deepseek.com/v1/tools/fetch"
        assert json.loads(request.content) == {"url": url}
        with get_session(db) as other:
            claims = list(other.scalars(select(ProviderBudgetClaim)))
            assert len(claims) == 2 and all(
                c.status == "claimed" and c.reserved_cost == (0 if mode == "free" else 0.006)
                for c in claims
            )
        if mode == "timeout":
            raise httpx.ReadTimeout("sensitive-error")
        if mode == "403":
            return httpx.Response(403, text="sensitive-error")
        if mode == "malformed":
            return httpx.Response(200, json={"content": "sensitive-error"})
        text = (
            ""
            if mode == "empty"
            else "A" * (500001 if mode == "oversize" else 700) + "private-middle" + "Z" * 700
        )
        return httpx.Response(
            200, json={"title": "Title", "content": text, "resolved_url": url, "matched": True}
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    payload = _payload(
        {"query": url, "source_url": url, "intent": "source_extraction_preview", "max_results": 1}
    )
    response = _execute(client, payload)
    assert response.status_code == 200, response.text
    assert "sensitive-error" not in response.text and "private-middle" not in response.text
    data = response.json()["data"]
    assert data["status"] == ("succeeded" if mode in ("content", "free", "empty") else "failed")
    if data["status"] == "succeeded":
        result = data["result"]
        assert result["output_contract"] == "source_extraction_preview.v1"
        assert (
            result["status"] == "blocked"
            and result["url_match"] == "unverified"
            and not result["resolved_url"]
        )
        assert result["result_count"] == 0 and result["sources"] == result["results"] == []
        assert result["preview_start"] == ("" if mode == "empty" else "A" * 600)
        assert not result["direct_wordpress_write"] and result["prompt_injection_review_required"]
    assert _execute(client, payload, nonce="replay-fetch").json()["data"]["idempotent_replay"]
    assert sent == ["POST"]
    with get_session(db) as session:
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert {c.period_kind for c in claims} == {"day", "month"} and all(
            c.actual_cost == amount and c.status == "reconciled" for c in claims
        )
        assert len(claims) == 2 and all(
            session.get(ProviderBudgetCounter, c.scope_key).reserved_cost
            == (c.reserved_cost if amount is None else amount)
            for c in claims
        )
        assert list(session.scalars(select(CreditLedgerEntry.ai_credit_delta))) == (
            [-round(amount * 130, 2)] if amount else []
        )
        (call,) = session.scalars(select(ProviderCallRecord))
        assert call.model_id == "deepseek_fetch" and call.provider_id == "deepseek_search"
        assert [
            (e.meter_key, e.quantity)
            for e in session.scalars(select(UsageMeterEvent))
            if e.meter_key.startswith("cost")
        ] == ([] if amount is None else [("cost_cny", amount)])


@pytest.mark.parametrize(
    "mode,extra",
    [
        ("ok", {}),
        ("page_day", {}),
        ("page_month", {}),
        ("page_missing", {}),
        ("page", {"provider": "zhihu"}),
        ("page", {"source_type": "web_search"}),
        ("page", {"max_results": 2}),
    ],
)
def test_fetch_cannot_borrow_search_quote_or_change_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, extra: dict[str, Any]
) -> None:
    db, client = _build_client(tmp_path)
    seed_search(client.app.state.services.settings, mode)
    monkeypatch.setattr(
        httpx.HTTPTransport, "handle_request", lambda *a: pytest.fail("unexpected HTTP")
    )
    url = "https://example.org/article"
    response = _execute(
        client,
        _payload(
            {
                "query": url,
                "source_url": url,
                "intent": "source_extraction_preview",
                "max_results": 1,
                **extra,
            }
        ),
    )
    if extra:
        assert response.status_code == 400
    else:
        assert response.json()["data"]["status"] == "failed"
    with get_session(db) as session:
        assert not session.scalar(select(ProviderBudgetClaim)) and not session.scalar(
            select(ProviderCallRecord)
        )


@pytest.mark.parametrize(
    "source", ["deepseek_search", "deepseek_fetch", "zhihu_search", "zhihu_hot_list"]
)
def test_no_store_lookup_returns_content_only_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    source: str,
) -> None:
    db, client = _build_client(tmp_path)
    fields = {}
    if source == "deepseek_fetch":
        url = "https://example.org/page"
        fields.update(query=url, source_url=url, intent="source_extraction_preview", max_results=1)
        mode, body = "page_content", {"title": "Title", "content": "unique-preview"}
    elif source.startswith("zhihu"):
        intent = "zhihu_research" if source == "zhihu_search" else "zhihu_hot_topics"
        fields.update(provider="zhihu", intent=intent, managed_source=intent, source_type=source)
        mode = source
        body = {
            "Code": 0,
            "Data": {
                "Items": [
                    {
                        "Title": "unique-preview",
                        "Url": "https://example.org/a",
                        "Summary": "Summary",
                    }
                ]
            },
        }
    else:
        mode = "ok"
        body = {
            "results": [
                {
                    "title": "unique-preview",
                    "url": "https://example.org/a",
                    "snippet": "text",
                    "rerank_score": 2,
                }
            ]
        }
    seed_search(client.app.state.services.settings, mode)
    sent = []

    def send(self: object, request: httpx.Request) -> httpx.Response:
        sent.append(request.method)
        return httpx.Response(200, json=body)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    payload = _payload(fields)
    payload.update(storage_mode="no_store", retention_ttl=0, policy={"allow_fallback": False})
    first = _execute(client, payload).json()["data"]
    assert first["status"] == "succeeded" and "unique-preview" in json.dumps(first["result"])
    replay = _execute(client, payload, nonce="lookup-replay").json()["data"]
    assert replay["idempotent_replay"] and len(sent) == 1
    assert "unique-preview" not in json.dumps(replay)
    with get_session(db) as session:
        run = session.get_one(RunRecord, first["run_id"])
        assert run.result_json == {"stored": False, "status": "omitted"}
        assert run.input_json == {} and run.execution_input_ciphertext is None
        assert len(list(session.scalars(select(ProviderCallRecord)))) == 1
        assert len(list(session.scalars(select(ProviderBudgetClaim)))) == 2


@pytest.mark.parametrize(
    ("error", "phase"),
    [
        (httpx.ConnectError, "connect"),
        (httpx.ReadError, "read"),
        (httpx.RemoteProtocolError, "remote_protocol"),
        (httpx.WriteError, "transport"),
    ],
)
def test_hot_list_transport_failure_is_sanitized_and_not_retried(
    tmp_path, monkeypatch, error, phase
):
    db, client = _build_client(tmp_path)
    seed_search(client.app.state.services.settings, "zhihu_hot_list")
    sent = []

    def send(self, request):
        sent.append((request.method, request.url.path))
        raise error("private-upstream-error")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    payload = _payload(
        dict(
            provider="zhihu",
            intent="zhihu_hot_topics",
            managed_source="zhihu_hot_topics",
            source_type="zhihu_hot_list",
        )
    )
    reply = _execute(client, payload)
    assert "private-upstream-error" not in reply.text
    assert _execute(client, payload, nonce="hot-replay").json()["data"]["idempotent_replay"]
    assert sent == [("GET", "/api/v1/content/hot_list")]
    with get_session(db) as session:
        run = session.get_one(RunRecord, reply.json()["data"]["run_id"])
        assert run.error_code == "provider.network_error"
        assert run.error_message == f"Cloud-managed search failed ({phase})"
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2 and all(c.actual_cost is None for c in claims)
