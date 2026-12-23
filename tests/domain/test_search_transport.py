import os

import httpx
import pytest

from app.adapters.providers import siliconflow as sf


def test_direct_requests_borrow_only_connections(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(httpx.HTTPTransport, "handle_request")
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert "cookie" not in request.headers
        calls.append((request.headers["authorization"], request.extensions["timeout"]["read"]))
        return httpx.Response(200, headers={"set-cookie": "site=one; Path=/"}, json={})

    pool = httpx.MockTransport(respond)
    monkeypatch.setattr(sf, "_direct_pool", lambda pid: pool)
    monkeypatch.setattr(sf, "getproxies", lambda: {})
    for key in ("SSL_CERT_FILE", "SSL_CERT_DIR"):
        monkeypatch.delenv(key, raising=False)
    first = sf.SiliconFlowProviderAdapter(api_key="first")
    second = sf.SiliconFlowProviderAdapter(api_key="second")
    with first._build_client(650, "embeddings") as client:
        client.post("/embeddings", json={})
    second.rank_articles("q", ["a", "b"])
    with pytest.raises(sf.ProviderExecutionError):
        second.embed_media("q")  # Invalid mock body must still fail validation.
    assert calls == [("Bearer first", 0.65), ("Bearer second", 0.8), ("Bearer second", 15)]


def test_pool_scope_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = sf.SiliconFlowProviderAdapter(api_key="one")
    assert adapter._request_transport("chat_completions") is None
    injected = httpx.MockTransport(lambda _: httpx.Response(500))
    custom = sf.SiliconFlowProviderAdapter(api_key="two", transport=injected)
    other = sf.SiliconFlowProviderAdapter(api_key="three", base_url="https://example.invalid")
    for kind in ("article_rerank", "media_embedding", "embeddings"):
        assert custom._request_transport(kind) is injected
        assert other._request_transport(kind) is None
    monkeypatch.setattr(sf, "getproxies", lambda: {"https": "http://example.invalid"})
    assert adapter._request_transport("embeddings") is None
    monkeypatch.setattr(sf, "getproxies", lambda: {})
    monkeypatch.setenv("SSL_CERT_FILE", "custom.pem")
    assert adapter._request_transport("embeddings") is None
    assert sf._direct_pool(os.getpid()) is sf._direct_pool(os.getpid())


def test_pool_creation_is_serial_but_requests_overlap(monkeypatch: pytest.MonkeyPatch) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    rendezvous = Barrier(2, timeout=3)

    def respond(request: httpx.Request) -> httpx.Response:
        rendezvous.wait()
        return httpx.Response(200)

    pool = httpx.MockTransport(respond)

    def borrow(pid: int) -> httpx.MockTransport:
        assert sf._pool_lock.locked()
        return pool

    monkeypatch.setattr(sf, "_direct_pool", borrow)
    transport = sf._BorrowedTransport()
    with ThreadPoolExecutor(2) as workers:
        requests = [httpx.Request("POST", "https://example.invalid") for _ in range(2)]
        assert [r.status_code for r in workers.map(transport.handle_request, requests)] == [
            200,
            200,
        ]


def test_inherited_exit_callback_never_closes_parent_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    callbacks = []
    closed = []
    monkeypatch.setattr(sf.atexit, "register", callbacks.append)
    monkeypatch.setattr(httpx.HTTPTransport, "close", lambda pool: closed.append(pool))
    owner = os.getpid()
    pool = sf._direct_pool.__wrapped__(owner)
    with monkeypatch.context() as child:
        child.setattr(sf.os, "getpid", lambda: owner + 1)
        callbacks[-1]()
        assert closed == []
    callbacks[-1]()
    assert closed == [pool]
