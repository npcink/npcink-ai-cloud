"""One signed task through the real Addon and Toolkit, synthetic WP and Zhipu only."""

import json
import os
import subprocess
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.adapters.providers.zhipu_managed import _POSTS, _RECENT, _TERMS, _TOOLS, ZhipuReplay
from app.core.db import get_session
from app.core.models import CreditLedgerEntry, ProviderBudgetClaim, RunRecord
from tests.api.test_managed_agent import PATH, configured, send
from tests.api.test_site_knowledge_runtime import _build_client
from tests.api.test_zhipu_managed import ZhipuWire
from tests.conftest import seed_site_auth

TASK = "最近三篇文章哪些缺手动摘要、特色图或分类？"


DIRECTORY_TASK = "分类和标签的关联数分别是多少？"


WINDOW_TASK = "比较 2027 年 1 月 1 到 3 日最早和最新三篇文章的字段，查看最早三篇的分类标签。"
WINDOW = dict(
    limit=3, order="ASC", membership=True, date_after="2027-01-01", date_before="2027-01-03"
)


def recent_client(tmp_path, *, terms=False, task=None):
    url, _, _, client = _build_client(tmp_path)
    wire = ZhipuWire()
    if terms:
        from app.adapters.providers.zhipu_managed import _READER, _READER_SYSTEM

        wire.reader = True
        wire.snapshot["agent"].update(
            tools=[_TOOLS[0], _READER, _TERMS, _POSTS], system=_READER_SYSTEM
        )
    else:
        wire.snapshot["agent"]["tools"] = [*_TOOLS, _RECENT]
    adapter = ZhipuReplay(
        api_key="offline",
        agent_id="agt_pilot",
        environment_id="env_pilot",
        transport=httpx.MockTransport(wire.handle),
        approved_task=task or (DIRECTORY_TASK if terms else TASK),
        terms=terms,
        recent_posts=not terms,
        reader=terms,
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
        "recent-window",
        "recent-window-error",
        "recent-window-revoke",
        "recent-terms",
        "recent-terms-empty",
        "recent-terms-error",
        "recent-terms-revoke",
        "recent-empty",
        "recent-revoke",
        "recent-error",
        "recent-daily-window",
        "recent-daily-window-unknown",
        "recent-daily-window-revoke",
        "recent-daily-terms",
        "recent-daily-terms-batch",
        "recent-daily-terms-empty-batch",
        "recent-daily-terms-empty",
        "recent-daily-terms-error",
        "recent-daily-terms-mismatch",
        "recent-daily",
        "recent-daily-empty",
        "recent-daily-error",
        "recent-daily-unknown",
        "recent-daily-revoke",
        "recent-daily-mismatch",
    ],
)
def test_recent_cross_repo(tmp_path, case, monkeypatch, request):
    batch = case.endswith("-batch")
    case = case.removesuffix("-batch")
    roots = [os.getenv("PILOT_" + name) for name in ("ADDON", "TOOLBOX", "TOOLKIT")]
    if not any(roots):
        pytest.skip("Requires local plugin checkouts")
    assert all(roots)
    window = "-window" in case
    catalog = window or "-terms" in case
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
        wire.snapshot["agent"].update(
            tools=[_TOOLS[0], _READER, _TERMS, _POSTS]
            if catalog
            else [_TOOLS[0], _READER, _RECENT],
            system=_READER_SYSTEM,
        )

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
        url, client, wire = recent_client(
            tmp_path,
            terms=catalog,
            task=WINDOW_TASK if window else None,
        )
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
                    assert json.loads(req["body"])["reader"] == (
                        "markdown.v3" if catalog else "markdown.v2"
                    )
                assert req["path"] == PATH and "PRIVATE" not in req["body"]
                reply = client.post(PATH, headers=req["headers"], content=req["body"].encode())
                assert reply.status_code == 200, reply.text
                packet = reply.json()
            pytest.fail("excess calls")

        directories = "-terms" in case
        start = step(
            action="start", task=WINDOW_TASK if window else DIRECTORY_TASK if directories else TASK
        )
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
        if window:
            wire.events[1].update(name="list_posts", input=WINDOW)
        elif directories:
            wire.events[1].update(name="list_taxonomy_terms", input={"taxonomy": "category"})
        else:
            request_recent(wire)
        if batch:
            same_turn(wire)
        result = step()
        if case.endswith(("-revoke", "-error")):
            assert result["error"] == "managed_agent_tool_unavailable", result
            again = step()
            expected = (
                "managed_agent_denied"
                if case == "recent-daily-window-revoke"
                else "managed_agent_call_rejected"
            )
            assert again == dict(error=expected, reads=result["reads"])
            assert wire.posts == ["user.message"]
        elif window:
            wire.events[4].update(
                name="list_posts", input=dict(WINDOW, order="DESC", membership=False)
            )
            result = step()
            first, last = [json.loads(wire.events[i]["content"][0]["text"]) for i in (3, 6)]
            assert first["total"] == last["total"] == 8
            assert [r["id"] for r in first["window"]] == [1, 2, 3]
            assert [r["id"] for r in last["window"]] == [3, 2, 1]
            assert first["window"][0]["tags"] == []
            assert first["window"][2]["tags"] == ["Pine"] and first["window"][2][
                "category_names"
            ] == ["Garden"]
            assert all("tags" not in r and "category_names" not in r for r in last["window"])
            final = step()
            assert final["result"]["answer"].count("3/8") == 2 and step() == final
            assert wire.posts == [
                "user.message",
                "user.custom_tool_result",
                "user.custom_tool_result",
            ]
        elif directories:
            if batch:
                assert wire.posts == ["user.message"] and result["reads"] == ["category"]
            else:
                wire.events[4].update(name="list_taxonomy_terms", input={"taxonomy": "post_tag"})
            result = step()
            for index, taxonomy, count in [
                (4 if batch else 3, "category", 3),
                (5 if batch else 6, "post_tag", 0),
            ]:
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
        if window:
            assert (
                result["reads"]
                == {
                    "recent-window": ["list", "batch"] * 2,
                    "recent-daily-window": ["list", "batch"] * 2,
                    "recent-daily-window-unknown": ["list", "batch"] * 2,
                    "recent-daily-window-revoke": ["list", "batch"],
                    "recent-window-error": ["list"],
                    "recent-window-revoke": ["list", "batch"],
                }[case]
            )
        elif directories:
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
            [("managed_agent_delivery", -5)]
            if case in ("recent-daily", "recent-daily-window", "recent-daily-terms")
            else []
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


def test_window_limits_and_no_implicit_read():
    from app.domain.runtime.managed_agent import _pending

    state = dict(seen=[], hits=[], queries=[], read=False)
    call = dict(id="w", name="list_posts", input=WINDOW)
    for changes in (
        dict(date_after="2027-02-29"),
        dict(date_after="2027-01-04"),
        dict(limit=6),
        dict(membership=1),
        dict(fields="body"),
    ):
        with pytest.raises(ValueError):
            _pending(state, [dict(call, input=WINDOW | changes)], terms=True)
    with pytest.raises(ValueError):
        _pending(state, [call], recent=True, reader=True)
    with pytest.raises(ValueError):
        _pending(dict(state, seen=["a", "b", "c", "d"]), [call], terms=True)
    state.update(seen=["first"], windows=[dict(args=WINDOW)])
    with pytest.raises(ValueError):
        _pending(state, [call], terms=True)
    with pytest.raises(ValueError):
        _pending(state, [dict(id="r", name="get_article", input={"ids": [12]})], terms=True)
    second = dict(limit=1, order="DESC", membership=False)
    assert _pending(state, [dict(call, input=second)], terms=True)[0]["input"] == second
    state["windows"].append(dict(args=second))
    with pytest.raises(ValueError):
        _pending(state, [dict(call, input=dict(second, limit=2))], terms=True)


def test_directory_window_then_bound_search_and_read(tmp_path):
    from tests.api.test_managed_agent import SEARCH, bound_search

    task = "查看分类及最新文章，再检索图片优化并阅读命中的文章。"
    url, client, wire = recent_client(tmp_path, terms=True, task=task)
    assert send(client, action="start", task=task).status_code == 200

    def next_call(name, args, cid):
        wire.events[-2].update(name=name, input=args, id=cid)
        wire.events[-1]["stop_reason"]["event_ids"] = [cid]
        response = send(client).json()["data"]
        assert send(client).json()["data"] == response
        return response["calls"][0]

    def submit(cid, data):
        return send(client, action="submit", results=[dict(id=cid, data=data)])

    next_call("list_taxonomy_terms", dict(taxonomy="category"), "cats")
    assert (
        submit(
            "cats", dict(taxonomy="category", total=1, terms=[dict(name="Garden", count=3)])
        ).status_code
        == 200
    )
    next_call("list_posts", dict(WINDOW, order="DESC", membership=False), "latest")
    row = dict(
        id=7,
        title="Garden",
        published="2027-01-03 00:00:00",
        manual_excerpt=True,
        featured_media=False,
        categories=True,
    )

    def listing(**changes):
        return submit("latest", dict(total=1, window=[row | changes]))

    assert listing(tags=["not requested"]).status_code == 409
    assert listing(published="2027-01-04 00:00:00").status_code == 409
    assert listing().status_code == listing().status_code == 200
    call = next_call("search_articles", dict(query="图片优化"), "evt_search")
    assert send(client, action="submit", results=[SEARCH]).status_code == 409
    assert (
        send(client, action="submit", results=[bound_search(client, call, SEARCH)]).status_code
        == 200
    )
    next_call("get_article", dict(ids=[12], offset=0), "evt_read")
    page = dict(
        id=12, text="## 正文示例", truncated=False, offset=0, next_offset=0, links=0, images=0
    )
    assert submit("evt_read", dict(articles=[dict(page, id=7)])).status_code == 409
    assert submit("evt_read", dict(articles=[page])).status_code == 200
    final = send(client).json()["data"]
    assert final["status"] == "succeeded" and send(client).json()["data"] == final
    assert all(part in final["answer"] for part in ["分类 1/1", "最新 1/1", "#12 正文"])
    assert wire.posts == ["user.message"] + ["user.custom_tool_result"] * 4
    with get_session(url) as db:
        assert db.scalar(select(CreditLedgerEntry)) is None
        assert db.scalar(select(ProviderBudgetClaim)) is None


def same_turn(wire):
    wire.events[1].update(name="list_taxonomy_terms", input={"taxonomy": "category"})
    wire.events.insert(2, dict(wire.events[1], id="evt_read", input={"taxonomy": "post_tag"}))
    wire.events[3]["stop_reason"]["event_ids"] = ["evt_search", "evt_read"]


def test_catalog_batch_preflight():
    from app.domain.runtime.managed_agent import _pending

    state = dict(seen=[], hits=[], queries=[], read=False)
    category, tag = [
        dict(id=t, name="list_taxonomy_terms", input={"taxonomy": t})
        for t in ("category", "post_tag")
    ]
    window = dict(id="window", name="list_posts", input=WINDOW)
    batch = [tag, category, window, dict(window, id="second", input=dict(WINDOW, order="DESC"))]
    assert _pending(state, batch, terms=True) == batch
    for invalid in (
        [category, dict(category, id="new")],
        [window, dict(window, id="new")],
        [category, dict(tag, id="category")],
        [tag, dict(id="read", name="get_article", input={"ids": [1], "offset": 0})],
        [tag, dict(id="search", name="search_articles", input={"query": "x"})],
    ):
        with pytest.raises(ValueError):
            _pending(state, invalid, terms=True)
    with pytest.raises(ValueError):
        _pending(dict(state, seen=["used"]), batch, terms=True)
    with pytest.raises(ValueError):
        _pending(state, batch[:2], reader=True, recent=True)


def test_same_turn_receipts(tmp_path):
    _, client, wire = recent_client(tmp_path, terms=True)
    assert send(client, action="start", task=DIRECTORY_TASK).status_code == 200
    same_turn(wire)

    def submit(cid, taxonomy):
        return send(
            client,
            action="submit",
            results=[dict(id=cid, data=dict(taxonomy=taxonomy, terms=[], total=0))],
        )

    assert send(client).json()["data"]["calls"][0]["id"] == "evt_search"
    assert submit("evt_read", "post_tag").status_code == 409
    for _ in range(2):
        assert submit("evt_search", "category").json()["data"]["status"] == "running"
        assert send(client).json()["data"]["calls"][0]["id"] == "evt_read"
    assert submit("evt_read", "category").status_code == 409
    assert wire.posts == ["user.message"]
    assert (
        submit("evt_read", "post_tag").status_code
        == submit("evt_read", "post_tag").status_code
        == 200
    )
    assert send(client).json()["data"]["status"] == "succeeded"
    assert wire.posts == ["user.message"] + ["user.custom_tool_result"] * 2


def test_invalid_batch_logs_no_payload(tmp_path, caplog):
    _, client, wire = recent_client(tmp_path, terms=True)
    send(client, action="start", task=DIRECTORY_TASK)
    same_turn(wire)
    wire.events[2].update(name="search_articles", input={"query": "PRIVATEQUERY"})
    with caplog.at_level("INFO"):
        assert send(client).json()["data"]["status"] == "failed"
    assert "dependent_batch" in caplog.text and "count=2" in caplog.text
    assert "PRIVATEQUERY" not in caplog.text and "evt_search" not in caplog.text
