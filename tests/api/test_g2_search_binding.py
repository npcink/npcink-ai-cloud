"""Synthetic signed search + managed calls only. No provider network."""

import json
import socket
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from sqlalchemy import select

from app.core.db import get_session
from app.core.models import RunRecord, SiteKnowledgeSearchMetric
from app.domain.site_knowledge.service import SiteKnowledgeService
from tests.api.test_managed_agent import START, configured, send
from tests.api.test_site_knowledge_runtime import (
    _build_client,
    _execute,
    _history,
    _native_articles,
    _search_payload,
    _sync_payload,
)
from tests.api.test_zhipu_managed import ZhipuWire
from tests.conftest import seed_site_auth
from tests.knowledge_fixtures import seed_historical


@pytest.fixture
def pending(tmp_path, monkeypatch, request, historical_vector_hits):
    identical = getattr(request, "param", False)

    def offline(*args, **kwargs):
        raise AssertionError("network forbidden")

    monkeypatch.setattr(socket.socket, "connect", offline)
    monkeypatch.setattr(socket, "getaddrinfo", offline)
    url, settings, _, base = _build_client(tmp_path)
    # Two live parents plus two concurrent searches; default fixture permits only two.
    seed_site_auth(
        url,
        site_id="site_alpha",
        scopes=["runtime:execute", "runtime:read"],
        concurrency={"max_active_runs": 4},
    )
    titles = ["Alpine snowfield", "Tropical pineapple"]
    docs = []
    for i, title in enumerate(titles):
        doc = _sync_payload()["input"]["documents"][0]
        doc.update(
            post_id=123 + i,
            title=title,
            excerpt=title,
            content_excerpt=title,
            url=f"https://example.test/{i}",
            content_hash=f"hash-{i}",
        )
        docs.append(doc)
    _history(url, settings, docs)
    with get_session(url) as db:
        seed_historical(SiteKnowledgeService(db, settings=settings), "site_beta", docs)
        db.commit()
    wires = [ZhipuWire(), ZhipuWire()]
    clients = []
    tasks = ["a" * 32, "b" * 32]
    for i, wire in enumerate(wires):
        wire.sid = wire.snapshot["id"] = f"sess_test_{i}"
        clients.append(configured(base, wire.adapter()))
        assert send(clients[i], task_id=tasks[i], **START).json()["data"]["status"] == "running"
        # Give each offline Zhipu session a distinct tool event before Cloud polls it.
        event = wire.events[-2]
        assert event["name"] == "search_articles"
        n = 0 if identical else i
        event.update(id=f"evt_search_{n}", input={"query": titles[n]})
        wire.events[-1]["stop_reason"]["event_ids"] = [event["id"]]
    calls = [
        send(c, task_id=t).json()["data"]["calls"][0] for c, t in zip(clients, tasks, strict=True)
    ]
    assert (calls[0]["id"] == calls[1]["id"]) is identical
    keys = [call["search_key"] for call in calls]
    assert len(set(keys)) == 2
    for i in range(2):
        assert send(clients[i], task_id=tasks[i]).json()["data"]["calls"] == [calls[i]]
    return url, clients, wires, tasks, calls, titles


def native(client, call, **kwargs):
    payload = _native_articles()
    payload["policy"] = {"allow_fallback": False}
    payload["input"]["query"] = call["input"]["query"]
    return _execute(client, payload, idempotency_key=call["search_key"], **kwargs)["json"]["data"]


def receipt(call, data, titles):
    assert data["status"] == "succeeded", data
    result = data["result"]
    matches = [{"id": r["post_id"], "title": titles[r["post_id"] - 123]} for r in result["results"]]
    return {
        "id": call["id"],
        "search_run_id": data["run_id"],
        "data": {"matches": matches, "degraded": False},
    }


def test_concurrent_same_site(pending):
    url, clients, wires, tasks, calls, titles = pending
    barrier = Barrier(2)

    def search(i):
        barrier.wait(timeout=5)
        return receipt(calls[i], native(clients[i], calls[i]), titles)

    with ThreadPoolExecutor(2) as pool:
        a, b = results = list(pool.map(search, range(2)))
    assert a["search_run_id"] != b["search_run_id"]
    assert [r["data"]["matches"][0]["id"] for r in results] == [123, 124]

    def submit(i, item):
        return send(clients[i], task_id=tasks[i], action="submit", results=[item])

    for i, good in enumerate(results):
        other = results[1 - i]
        for wrong in (
            other,
            dict(other, id=good["id"]),
            dict(good, search_run_id=other["search_run_id"]),
            dict(good, data=other["data"]),
            dict(good, data=dict(good["data"], degraded=True)),
            dict(good, data={"matches": [], "degraded": False}),
            dict(id=good["id"], data=good["data"]),
        ):
            assert submit(i, wrong).status_code == 409
        assert wires[i].posts == ["user.message"]
        assert send(clients[i], task_id=tasks[i]).json()["data"]["calls"] == [calls[i]]
    print("swaps, missing ID, modified results: 14 rejected, zero tool forwards")
    for i, good in enumerate(results):
        wires[i].target = 123 + i
        for _ in range(2):
            resp = submit(i, good)
            assert resp.status_code == 200 and resp.json()["data"]["status"] == "running", resp.text
        assert len(wires[i].posts) == 2
        outbound = wires[i].events[-3]
        assert outbound["custom_tool_use_id"] == calls[i]["id"]
        assert json.loads(outbound["content"][0]["text"])["matches"] == good["data"]["matches"]
        assert good["search_run_id"] not in json.dumps(outbound)
        assert calls[i]["search_key"] not in json.dumps(outbound)
        (read,) = send(clients[i], task_id=tasks[i]).json()["data"]["calls"]
        assert read["input"]["ids"] == [123 + i]
        item = {
            "id": read["id"],
            "data": {"articles": [{"id": 123 + i, "text": "sample", "truncated": False}]},
        }
        assert submit(i, item).status_code == 200
        assert send(clients[i], task_id=tasks[i]).json()["data"]["status"] == "succeeded"
    with get_session(url) as db:
        rows = db.scalars(select(RunRecord)).all()
        assert len(rows) == 4
        for i, task in enumerate(tasks):
            parent = next(r for r in rows if r.idempotency_key == "managed:" + task)
            assert parent.policy_json["managed_search"]["run_id"] == results[i]["search_run_id"]
            assert not parent.canonical_run_id
    print("2 correct searches, 2 correct tool forwards, zero replay additions, 2 terminal links")


@pytest.mark.parametrize(
    "case",
    [
        "absent",
        "wrong_query",
        "wrong_purpose",
        "cross_site",
        "purged",
        "expired",
        "no_metric",
        "failed",
    ],
)
def test_fail_closed(pending, case):
    url, clients, wires, tasks, calls, titles = pending
    c = clients[0]
    call = calls[0]
    item = {
        "id": call["id"],
        "search_run_id": "run_unknown",
        "data": {"matches": [], "degraded": False},
    }
    if case == "wrong_purpose":
        payload = _search_payload(titles[0], intent="site_search")
        data = _execute(c, payload, idempotency_key=call["search_key"])["json"]["data"]
        item = receipt(call, data, titles)
    elif case == "cross_site":
        data = native(c, call, site_id="site_beta", key_id="key_beta")
        item = receipt(call, data, titles)
    elif case != "absent":
        query = titles[1] if case == "wrong_query" else titles[0]
        data = native(c, dict(call, input={"query": query}))
        item = receipt(call, data, titles)
        with get_session(url) as db:
            row = db.get(RunRecord, data["run_id"])
            if case == "failed":
                row.status = "failed"
            if case == "no_metric":
                db.delete(db.scalar(select(SiteKnowledgeSearchMetric).filter_by(run_id=row.run_id)))
            if case == "purged":
                row.result_purged_at = datetime.now(UTC)
            if case == "expired":
                row.retention_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            db.commit()
    assert send(c, task_id=tasks[0], action="submit", results=[item]).status_code == 409
    assert wires[0].posts == ["user.message"]
    with get_session(url) as db:
        parent = db.scalar(
            select(RunRecord).where(RunRecord.idempotency_key == "managed:" + tasks[0])
        )
        assert "managed_search" not in parent.policy_json


@pytest.mark.parametrize("pending", [True], indirect=True)
def test_identical_call_ids_query_and_hits_do_not_identify_a_run(pending):
    _, clients, wires, tasks, calls, titles = pending
    receipts = [
        receipt(call, native(c, call), titles) for call, c in zip(calls, clients, strict=True)
    ]
    assert receipts[0]["data"] == receipts[1]["data"]
    assert receipts[0]["search_run_id"] != receipts[1]["search_run_id"]
    for i, c in enumerate(clients):
        assert (
            send(c, task_id=tasks[i], action="submit", results=[receipts[1 - i]]).status_code == 409
        )
        assert wires[i].posts == ["user.message"]
        replay = native(c, calls[i], nonce=f"new-search-nonce-{i}")
        assert replay["idempotent_replay"] and replay["run_id"] == receipts[i]["search_run_id"]
        assert send(c, task_id=tasks[i], action="submit", results=[receipts[i]]).status_code == 200
        assert len(wires[i].posts) == 2


@pytest.mark.parametrize(
    "extra", [{"current_post_id": 123}, {"evidence_policy": {"min_score": 1.0}}]
)
def test_changed_search_input(pending, extra):
    _, clients, wires, tasks, calls, titles = pending
    c, call = clients[0], calls[0]
    payload = _native_articles()
    payload["policy"] = {"allow_fallback": False}
    payload["input"].update(query=call["input"]["query"], **extra)
    data = _execute(c, payload, idempotency_key=call["search_key"])["json"]["data"]
    item = receipt(call, data, titles)
    response = send(c, task_id=tasks[0], action="submit", results=[item])
    print(extra, "hits", len(item["data"]["matches"]), "HTTP", response.status_code, wires[0].posts)
    assert response.status_code == 409
    assert wires[0].posts == ["user.message"]
