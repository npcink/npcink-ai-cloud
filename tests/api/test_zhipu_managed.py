"""Synthetic events only. No live credentials, provider sessions or site content."""

import json

import httpx
import pytest

from app.adapters.providers.zhipu_managed import _SYSTEM, _TOOLS, ZhipuReplay
from tests.api.test_managed_agent import SEARCH, START, Offline


class ZhipuWire(Offline):
    def __init__(self):
        super().__init__()
        self.sid = "sess_test"
        self.snapshot = dict(
            id=self.sid,
            status="idle",
            environment_id="env_pilot",
            resources=[],
            vault_ids=[],
            agent=dict(
                id="agt_pilot",
                version=1,
                system=_SYSTEM,
                tools=_TOOLS,
                skills=[],
                mcp_servers=[],
                multiagent=None,
                model=dict(id="glm-5.3-flash", effort=dict(type="high"), speed="standard"),
            ),
        )
        self.paged = False
        self.posts = []

    def adapter(self, key="offline", *, task=START["task"]):
        return ZhipuReplay(
            api_key=key,
            agent_id="agt_pilot",
            environment_id="env_pilot",
            approved_task=task,
            transport=httpx.MockTransport(self.handle),
        )

    def handle(self, request):
        assert request.url.host == "agent-api.bigmodel.cn" and request.url.scheme == "https"
        assert (
            request.headers["authorization"] == "Bearer offline"
            and "x-api-key" not in request.headers
        )
        assert request.headers["zai-version"] == "2026-05-26"
        assert request.headers["zai-beta"] == "managed-agents-2026-09-22"
        path = request.url.path.removeprefix("/api/agent/managed/v1/")
        if path == "sessions":
            ref = {"type": "agent", "id": "agt_pilot", "version": 1}
            if getattr(self, "reader", False):
                ref.update(
                    type="agent_with_overrides",
                    tools=self.snapshot["agent"]["tools"],
                    system=self.snapshot["agent"]["system"],
                )
            assert json.loads(request.content) == {
                "agent": ref,
                "environment_id": "env_pilot",
            }
            self.created += 1
            return httpx.Response(200, json={"id": self.sid})
        if path == f"sessions/{self.sid}":
            return httpx.Response(200, json=self.snapshot)
        assert path == f"sessions/{self.sid}/events"
        if request.method == "GET":
            return httpx.Response(
                200, json={"data": self.events, "next_page": "more" if self.paged else None}
            )
        events = json.loads(request.content)["events"]
        if len(events) > 1:
            expected = self.events[-1]["stop_reason"]["event_ids"]
            assert [e["custom_tool_use_id"] for e in events] == expected
            assert all(e["type"] == "user.custom_tool_result" for e in events)
            self.posts.extend(e["type"] for e in events)
            receipts = [dict(e, id=f"result_{i}") for i, e in enumerate(events)]
            self.events.extend(receipts)
            self.events.extend(
                [
                    dict(
                        id="answer",
                        type="agent.message",
                        content=[dict(type="text", text="目录对照")],
                    ),
                    dict(
                        id="idle_final",
                        type="session.status_idle",
                        stop_reason=dict(type="end_turn"),
                    ),
                ]
            )
            return httpx.Response(200, json={"data": receipts})
        (event,) = events
        self.posts.append(event["type"])
        if event["type"] == "user.interrupt":
            self.events.append(dict(id="cancel", type="user.interrupt"))
            return httpx.Response(200, json={"data": [{"id": "cancel"}]})
        return self.events_response(request)


@pytest.mark.parametrize(
    "fault", ["prefix", "resources", "vault_ids", "tools", "history", "paged", "version", "model"]
)
def test_reject_before_message(fault):
    w = ZhipuWire()
    if fault == "prefix":
        w.sid = w.snapshot["id"] = "ses_test"
    elif fault in ("resources", "vault_ids"):
        w.snapshot[fault] = ["extra"]
    elif fault == "history":
        w.events.append({"type": "user.message"})
    elif fault == "paged":
        w.paged = True
    else:
        w.snapshot["agent"][fault] = {
            "tools": _TOOLS + [{"type": "builtin"}],
            "version": 2,
            "model": {"id": "other"},
        }[fault]
    adapter = w.adapter()
    with pytest.raises(RuntimeError, match="managed_start_failed"):
        adapter.start(START["task"])
    with pytest.raises(ValueError):
        adapter.start(START["task"])
    assert not w.posts and w.created == 1


def test_scope_and_interrupt():
    w = ZhipuWire()
    with pytest.raises(ValueError):
        w.adapter("not-offline")
    a = w.adapter()
    sid = a.start(START["task"])
    a.submit(sid, [SEARCH])
    assert "仅有候选标题" in json.loads(w.events[3]["content"][0]["text"])["evidence_scope"]
    assert "evidence_scope" not in SEARCH["data"]
    article = {"id": 12, "text": "节选", "truncated": True}
    a.submit(sid, [{"id": "evt_read", "data": {"articles": [article]}}])
    payload = json.loads(w.events[6]["content"][0]["text"])
    assert payload["articles"] == [article] and "truncated=true" in payload["evidence_scope"]
    w.events.insert(-1, dict(id="thinking", type="agent.thinking"))
    w.events.insert(-1, dict(id="error", type="session.error"))
    assert a.poll(sid)["status"] == "failed"
    a.poll(sid)
    assert w.posts == [
        "user.message",
        "user.custom_tool_result",
        "user.custom_tool_result",
        "user.interrupt",
    ]


@pytest.mark.parametrize("paged", [False, True])
def test_five_titles_three_excerpts(tmp_path, paged):
    from tests.api.test_managed_agent import bound_search, configured, send
    from tests.api.test_site_knowledge_runtime import _build_client

    _, _, _, client = _build_client(tmp_path)
    wire = ZhipuWire()
    client = configured(client, wire.adapter())
    assert send(client, **START).json()["data"]["status"] == "running"
    titles = [{"id": i, "title": f"候选{i}"} for i in range(1, 6)]
    excerpts = [{"id": i, "text": f"节选{i}", "truncated": True} for i in (1, 3, 5)]
    for data in ({"matches": titles, "degraded": False}, {"articles": excerpts}):
        if "articles" in data:
            wire.events[-2]["input"]["ids"] = [1, 3, 5]
        (call,) = send(client).json()["data"]["calls"]
        result = {"id": call["id"], "data": data}
        if "matches" in data:
            result = bound_search(client, call, result)
        assert send(client, action="submit", results=[result]).json()["data"]["status"] == "running"
        payload = json.loads(wire.events[-3]["content"][0]["text"])
        assert "核对" in payload.pop("evidence_scope") and payload == data
    wire.events.insert(-2, dict(type="agent.thinking", id="thinking"))
    for kind in ("span.model_request_end", "session.thread_status_idle", "session.usage"):
        wire.events.insert(-1, dict(type=kind, id=kind.replace(".", "_")))
    wire.paged = paged
    final = send(client).json()["data"]
    assert final["status"] == ("failed" if paged else "succeeded")
    assert ("answer" in final) is not paged
    assert send(client).json()["data"] == final
    assert wire.created == 1 and wire.posts == ["user.message"] + ["user.custom_tool_result"] * 2


def test_non_mock_transport_rejected():
    with pytest.raises(ValueError, match="invalid_managed_protocol"):
        ZhipuReplay(
            api_key="offline",
            agent_id="agt_pilot",
            environment_id="env_pilot",
            approved_task=START["task"],
            transport=httpx.BaseTransport(),
        )


def test_development_without_grant_is_closed(tmp_path):
    from tests.api.test_managed_agent import configured, send
    from tests.api.test_site_knowledge_runtime import _build_client

    _, _, _, client = _build_client(tmp_path, settings_overrides={"environment": "development"})
    wire = ZhipuWire()
    assert send(configured(client, wire.adapter()), **START).status_code == 403
    assert wire.created == 0 and not wire.posts


def test_reader_fences_and_byte_offsets():
    from app.domain.runtime.managed_agent import Result, _pending, _validate_results

    state = dict(hits=[1, 2], seen=["search"], queries=["example"], read=False)

    def read(ids, offset, reader=True):
        call = dict(name="get_article", id="page", input=dict(ids=ids, offset=offset))
        return _pending(state, [call], reader=reader)

    with pytest.raises(ValueError):
        read([1], 0, False)
    with pytest.raises(ValueError):
        read([1], 1)
    state["calls"] = read([1], 0)
    text = " " + "中" * 1998 + "\n"
    end = len(text.encode())

    def submit(next_offset):
        page = dict(
            id=1, text=text, truncated=True, offset=0, next_offset=next_offset, links=1, images=0
        )
        result = Result.model_validate(dict(id="page", data=dict(articles=[page])))
        _validate_results(state, [result], parent=None, repo=None)

    from app.domain.runtime.managed_agent import RuntimeErrorBase

    with pytest.raises(RuntimeErrorBase):
        submit(len(text))
    submit(end)
    for ids, offset in [([1], 0), ([1], end - 1), ([2], end), ([1, 2], end), ([3], end)]:
        with pytest.raises(ValueError):
            read(ids, offset)
    assert read([1], end)
    state["continuations"] = 2
    with pytest.raises(ValueError):
        read([1], end)
