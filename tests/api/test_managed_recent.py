"""One signed task through the real Addon and Toolkit, synthetic WP and Zhipu only."""

import json
import os
import subprocess
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.adapters.providers.zhipu_managed import _RECENT, _TOOLS, ZhipuReplay
from app.core.db import get_session
from app.core.models import CreditLedgerEntry, ProviderBudgetClaim, RunRecord
from tests.api.test_managed_agent import PATH, configured, send
from tests.api.test_site_knowledge_runtime import _build_client
from tests.api.test_zhipu_managed import ZhipuWire
from tests.conftest import seed_site_auth

TASK = "最近三篇文章哪些缺手动摘要、特色图或分类？"


def recent_client(tmp_path):
    url, _, _, client = _build_client(tmp_path)
    wire = ZhipuWire()
    wire.snapshot["agent"]["tools"] = [*_TOOLS, _RECENT]
    adapter = ZhipuReplay(
        api_key="offline",
        agent_id="agt_pilot",
        environment_id="env_pilot",
        transport=httpx.MockTransport(wire.handle),
        approved_task=TASK,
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


@pytest.mark.parametrize("case", ["recent", "recent-empty", "recent-revoke", "recent-error"])
def test_recent_cross_repo(tmp_path, case):
    roots = [os.getenv("PILOT_" + name) for name in ("ADDON", "TOOLBOX", "TOOLKIT")]
    if not any(roots):
        pytest.skip("Requires local plugin checkouts")
    assert all(roots)
    url, client, wire = recent_client(tmp_path)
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
                assert req["path"] == PATH and "PRIVATE" not in req["body"]
                reply = client.post(PATH, headers=req["headers"], content=req["body"].encode())
                assert reply.status_code == 200, reply.text
                packet = reply.json()
            pytest.fail("excess calls")

        start = step(action="start", task=TASK)
        assert start.get("result", {}).get("status") == "running", start
        request_recent(wire)
        result = step()
        if case in ("recent-revoke", "recent-error"):
            assert result["error"] == "managed_agent_tool_unavailable", result
            again = step()
            assert again == dict(error="managed_agent_call_rejected", reads=result["reads"])
            assert wire.posts == ["user.message"]
        else:
            assert wire.posts == ["user.message", "user.custom_tool_result"], result
            posts = json.loads(wire.events[3]["content"][0]["text"])["posts"]
            if case == "recent-empty":
                assert posts == []
            else:
                assert [p["id"] for p in posts] == [3, 1, 2]
                assert [p["featured_media"] for p in posts] == [True, False, True]
                assert [p["categories"] for p in posts] == [True, False, "unknown"]
                assert [p["manual_excerpt"] for p in posts] == [True, False, False]
            assert "未读取正文" in step()["result"]["answer"]
        assert result["reads"] == (
            ["list"] if case in ("recent-empty", "recent-error") else ["list", "batch"]
        )
        php.stdin.close()
        assert php.wait(timeout=5) == 0
    with get_session(url) as db:
        assert len(db.scalars(select(RunRecord)).all()) == 1
        for model in (CreditLedgerEntry, ProviderBudgetClaim):
            assert db.scalar(select(model)) is None
