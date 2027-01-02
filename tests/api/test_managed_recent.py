"""One signed task through the real Addon and Toolkit, synthetic WP and Zhipu only."""

import json
import os
import subprocess
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.adapters.providers.zhipu_managed import _RECENT, _TERMS, _TOOLS, ZhipuReplay
from app.core.db import get_session
from app.core.models import CreditLedgerEntry, ProviderBudgetClaim, RunRecord
from tests.api.test_managed_agent import PATH, configured, send
from tests.api.test_site_knowledge_runtime import _build_client
from tests.api.test_zhipu_managed import ZhipuWire
from tests.conftest import seed_site_auth

TASK = "最近三篇文章哪些缺手动摘要、特色图或分类？"


DIRECTORY_TASK = "分类和标签的关联数分别是多少？"


def recent_client(tmp_path, *, terms=False):
    url, _, _, client = _build_client(tmp_path)
    wire = ZhipuWire()
    wire.snapshot["agent"]["tools"] = [*_TOOLS, _TERMS, _RECENT] if terms else [*_TOOLS, _RECENT]
    adapter = ZhipuReplay(
        api_key="offline",
        agent_id="agt_pilot",
        environment_id="env_pilot",
        transport=httpx.MockTransport(wire.handle),
        approved_task=DIRECTORY_TASK if terms else TASK,
        terms=terms,
        recent_posts=True,
    )
    client = configured(client, adapter)
    return url, client, wire


def request_recent(wire):
    wire.events[1].update(name="list_recent_posts", input={"limit": 3}, id="evt_read")
    wire.events[2]["stop_reason"]["event_ids"] = ["evt_read"]


def test_existing_profile_rejects_recent(tmp_path):
    _, _, _, client = _build_client(tmp_path)
    wire = ZhipuWire()
    client = configured(client, wire.adapter(task=TASK))
    assert send(client, action="start", task=TASK).status_code == 200
    request_recent(wire)
    assert send(client).json()["data"]["status"] == "failed"
    assert wire.posts == ["user.message"]


def test_recent_scope(tmp_path):
    _, client, wire = recent_client(tmp_path)
    assert send(client, action="start", task=TASK).status_code == 200
    request_recent(wire)
    assert send(client).json()["data"]["calls"][0]["name"] == "list_recent_posts"
    row = dict(id=1, title="title", manual_excerpt=False, featured_media=True, categories="unknown")

    def submit(posts):
        return send(client, action="submit", results=[dict(id="evt_read", data=dict(posts=posts))])

    assert submit([row, row]).status_code == 409
    assert submit([dict(row, id=i + 1) for i in range(4)]).status_code == 409
    assert submit([dict(row, body="private")]).status_code == 400
    assert wire.posts == ["user.message"]
    assert submit([row]).status_code == submit([row]).status_code == 200
    assert wire.posts == ["user.message", "user.custom_tool_result"]
    assert submit([dict(row, id=2)]).status_code == 409
    assert send(client).json()["data"]["status"] == "succeeded"


@pytest.mark.parametrize(
    "case",
    [
        "recent",
        "recent-terms",
        "recent-terms-empty",
        "recent-terms-error",
        "recent-terms-revoke",
        "recent-empty",
        "recent-revoke",
        "recent-error",
        "recent-daily",
        "recent-daily-empty",
        "recent-daily-error",
        "recent-daily-unknown",
        "recent-daily-revoke",
        "recent-daily-mismatch",
    ],
)
def test_recent_cross_repo(tmp_path, case, monkeypatch, request):
    roots = [os.getenv("PILOT_" + name) for name in ("ADDON", "TOOLBOX", "TOOLKIT")]
    if not any(roots):
        pytest.skip("Requires local plugin checkouts")
    assert all(roots)
    daily = case.startswith("recent-daily")
    if daily:
        if not os.getenv("WP_REPLAY_ROOT"):
            pytest.skip("Requires trusted WordPress and AI sources")
        from contextlib import ExitStack

        from fastapi.testclient import TestClient

        from app.adapters.providers.zhipu_managed import _READER, _READER_SYSTEM
        from app.api.main import create_app
        from app.core.config import ManagedBinding
        from tests.api.test_zhipu_dispatch import configure_dispatch_account

        url, settings, _, client = _build_client(
            tmp_path, settings_overrides={"environment": "development"}
        )
        wire = ZhipuWire()
        wire.reader = True
        wire.snapshot["agent"].update(tools=[_TOOLS[0], _READER, _RECENT], system=_READER_SYSTEM)

        def transport(req):
            assert req.headers["authorization"] == "Bearer synthetic-only-key"
            req.headers["authorization"] = "Bearer offline"
            if (
                case.endswith("-mismatch")
                and req.method == "GET"
                and req.url.path.endswith(wire.sid)
            ):
                wire.snapshot["agent"]["tools"] = [_TOOLS[0], _READER]
            return wire.handle(req)

        monkeypatch.setattr(httpx, "HTTPTransport", lambda **kw: httpx.MockTransport(transport))
        settings.managed_binding = ManagedBinding(
            site_id="site_test",
            key_id="key_test",
            agent_id="agt_pilot",
            environment_id="env_pilot",
            account_revision=configure_dispatch_account(client, url),
        )
        host = ExitStack()
        request.addfinalizer(host.close)
        client = host.enter_context(TestClient(create_app(client.app.state.services)))
    else:
        url, client, wire = recent_client(tmp_path, terms=case.startswith("recent-terms"))
    seed_site_auth(
        url,
        site_id="site_test",
        key_id="key_test",
        secret="T" * 32,
        scopes=["runtime:execute", "runtime:read"],
    )
    articles = {i: {"title": str(i), "text": "PRIVATE"} for i in range(1, 4)}
    with subprocess.Popen(
        [
            "php",
            str(Path(roots[0]) / "tests/managed-agent-harness.php"),
            "--shared",
            *roots[1:],
            case,
            json.dumps(articles),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as php:

        def step(**kwargs):
            packet = {"task_id": "a" * 32, "action": "poll", **kwargs}
            for _ in range(4):
                print(json.dumps(packet), file=php.stdin, flush=True)
                msg = json.loads(php.stdout.readline())
                if "http" not in msg:
                    return msg
                req = msg["http"]
                if daily and req["path"] == "/v1/runtime/execute":
                    assert json.loads(req["body"])["contract_version"] == "site_knowledge_status.v1"
                    packet = dict(
                        status="ok",
                        data=dict(
                            status="succeeded",
                            run_id="run_" + "a" * 32,
                            result=dict(
                                contract_version="site_knowledge_status.v1",
                                coverage=dict(quota=dict(max_indexed_documents_per_site=50)),
                                article_delivery=dict(
                                    site_id="site_test",
                                    environment="development",
                                    enabled=True,
                                    native_search=True,
                                ),
                                delivery_state=dict(article="ready"),
                            ),
                        ),
                    )
                    continue
                if daily and json.loads(req["body"])["action"] == "start":
                    assert json.loads(req["body"])["reader"] == "markdown.v2"
                assert req["path"] == PATH and "PRIVATE" not in req["body"]
                reply = client.post(PATH, headers=req["headers"], content=req["body"].encode())
                assert reply.status_code == 200, reply.text
                packet = reply.json()
            pytest.fail("excess calls")

        directories = case.startswith("recent-terms")
        start = step(action="start", task=DIRECTORY_TASK if directories else TASK)
        if case.endswith("-mismatch"):
            assert start["result"]["status"] == "failed" and not start["reads"]
            assert wire.created == 1 and not wire.posts
            with get_session(url) as db:
                assert db.scalar(select(CreditLedgerEntry)) is None
            php.stdin.close()
            assert php.wait(timeout=5) == 0
            return
        assert start.get("result", {}).get("status") == "running", start
        assert wire.created == 1
        if directories:
            wire.events[1].update(name="list_taxonomy_terms", input={"taxonomy": "category"})
        else:
            request_recent(wire)
        result = step()
        if case.endswith(("-revoke", "-error")):
            assert result["error"] == "managed_agent_tool_unavailable", result
            again = step()
            assert again == dict(error="managed_agent_call_rejected", reads=result["reads"])
            assert wire.posts == ["user.message"]
        elif directories:
            wire.events[4].update(name="list_taxonomy_terms", input={"taxonomy": "post_tag"})
            result = step()
            for index, taxonomy, count in [(3, "category", 3), (6, "post_tag", 0)]:
                data = json.loads(wire.events[index]["content"][0]["text"])
                assert "使用历史" in data.pop("evidence_scope")
                items = [] if case.endswith("-empty") else [dict(name="Garden", count=count)]
                assert data == dict(taxonomy=taxonomy, terms=items, total=len(items))
            final = step()
            assert "未读取正文" in final["result"]["answer"] and step() == final
            assert wire.posts == [
                "user.message",
                "user.custom_tool_result",
                "user.custom_tool_result",
            ]
        else:
            assert wire.posts == ["user.message", "user.custom_tool_result"], result
            posts = json.loads(wire.events[3]["content"][0]["text"])["posts"]
            if case.endswith("-empty"):
                assert posts == []
            else:
                assert [p["id"] for p in posts] == [3, 1, 2]
                assert [p["featured_media"] for p in posts] == [True, False, True]
                assert [p["categories"] for p in posts] == [
                    True,
                    False,
                    True if case == "recent-daily" else "unknown",
                ]
                assert [p["manual_excerpt"] for p in posts] == [True, False, False]
            final = step()
            assert "未读取正文" in final["result"]["answer"]
            assert step() == final
            assert len(wire.posts) == 2
        if directories:
            assert result["reads"] == (
                ["category"] if case.endswith(("-error", "-revoke")) else ["category", "post_tag"]
            )
        else:
            assert result["reads"] == (
                ["list"] if case.endswith(("-empty", "-error")) else ["list", "batch"]
            )
        php.stdin.close()
        assert php.wait(timeout=5) == 0
    with get_session(url) as db:
        assert len(db.scalars(select(RunRecord)).all()) == 1
        fees = db.scalars(select(CreditLedgerEntry)).all()
        assert [(row.source_type, row.ai_credit_delta) for row in fees] == (
            [("managed_agent_delivery", -5)] if case == "recent-daily" else []
        )
        assert (db.scalar(select(ProviderBudgetClaim)) is not None) == daily


def test_recent_and_topic_are_exclusive():
    from app.domain.runtime.managed_agent import _pending

    recent = dict(id="latest", name="list_recent_posts", input={"limit": 3})
    search = dict(id="topic", name="search_articles", input={"query": "topic"})
    for first, second in ((recent, search), (search, recent)):
        state = dict(seen=[], queries=[], hits=[])
        assert _pending(state, [first], recent=True, reader=True)
        state["seen"].append(first["id"])
        if first is recent:
            state["recent_count"] = 0
        with pytest.raises(ValueError):
            _pending(state, [second], recent=True, reader=True)


def test_directory_receipts(tmp_path):
    _, client, wire = recent_client(tmp_path, terms=True)
    assert send(client, action="start", task=DIRECTORY_TASK).status_code == 200
    wire.events[1].update(name="list_taxonomy_terms", input={"taxonomy": "category"}, id="evt_read")
    wire.events[2]["stop_reason"]["event_ids"] = ["evt_read"]
    assert send(client).json()["data"]["calls"][0]["name"] == "list_taxonomy_terms"
    rows = [dict(name=str(i), count=i) for i in range(10, 0, -1)]

    def submit(**changes):
        data = dict(taxonomy="category", terms=rows, total=12) | changes
        return send(client, action="submit", results=[dict(id="evt_read", data=data)])

    assert submit(taxonomy="post_tag").status_code == 409
    assert submit(terms=rows[:2]).status_code == 409
    assert submit(terms=rows[::-1]).status_code == 409
    assert submit(terms=[dict(rows[0], id=1), *rows[1:]]).status_code == 400
    assert wire.posts == ["user.message"]
    assert submit().status_code == submit().status_code == 200
    assert "分类 10/12 项" in send(client).json()["data"]["answer"]
    assert wire.posts == ["user.message", "user.custom_tool_result"]


def test_directory_profile_and_repeated_call():
    from app.domain.runtime.managed_agent import _pending

    state = dict(seen=[], queries=[], hits=[])
    call = dict(id="category1", name="list_taxonomy_terms", input={"taxonomy": "category"})
    with pytest.raises(ValueError):
        _pending(state, [call], recent=True, reader=True)
    assert _pending(state, [call], terms=True)
    state.update(seen=["category1"], directories={"category": 0})
    with pytest.raises(ValueError):
        _pending(state, [dict(call, id="category2")], terms=True)
