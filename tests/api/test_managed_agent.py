"""Signed Cloud requests with the real protocol adapter and an offline event source."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.main import create_app
from app.api.routes.managed_agent import mount_isolated_trial
from app.core.db import get_session
from app.core.models import CreditLedgerEntry, ProviderBudgetClaim, RunRecord, UsageMeterEvent
from tests.api.test_site_knowledge_runtime import _build_client
from tests.conftest import build_auth_headers, merge_json_headers

PATH = "/v1/runtime/managed-agent"
START = {"action": "start", "task": "图片优化建议"}
SEARCH = {
    "id": "evt_search",
    "data": {"matches": [{"id": 12, "title": "图片优化"}], "degraded": False},
}
READ = {
    "id": "evt_read",
    "data": {"articles": [{"id": 12, "text": "正文示例", "truncated": False}]},
}


class Offline:
    def __init__(self):
        self.created = 0
        self.events = []
        self.target = 12
        self.lose_receipt = False

    def events_response(self, request):
        if request.method == "GET":
            return httpx.Response(200, json={"data": self.events})
        (event,) = json.loads(request.content)["events"]
        event["id"] = f"evt_user_{len(self.events)}"
        self.events.append(event)
        previous = event.get("custom_tool_use_id")
        if previous == "evt_read":
            self.events.append(
                dict(
                    id="evt_answer",
                    type="agent.message",
                    content=[dict(type="text", text=f"文章 {self.target} 的建议")],
                )
            )
            reason = dict(type="end_turn")
        else:
            name, args, cid = (
                ("get_article", {"ids": [self.target]}, "evt_read")
                if previous
                else ("search_articles", {"query": "图片优化"}, "evt_search")
            )
            self.events.append(dict(id=cid, type="agent.custom_tool_use", name=name, input=args))
            reason = dict(type="requires_action", event_ids=[cid])
        self.events.append(
            dict(id=f"idle_{len(self.events)}", type="session.status_idle", stop_reason=reason)
        )
        if self.lose_receipt:
            raise httpx.ReadTimeout("private details")
        return httpx.Response(200, json={"data": [event]})


def send(client, site="site_alpha", key="key_default", **kwargs):
    data = dict(task_id="a" * 32, actor="b" * 64, action="poll")
    data.update(kwargs)
    body = json.dumps(data, ensure_ascii=False).encode()
    headers = merge_json_headers(
        build_auth_headers(
            "POST",
            PATH,
            site_id=site,
            key_id=key,
            body=body,
            nonce=uuid4().hex,
            idempotency_key=uuid4().hex,
        )
    )
    return client.post(PATH, content=body, headers=headers)


def configured(client, adapter):
    services = replace(client.app.state.services, managed_agent=adapter)
    return TestClient(create_app(services))


def wire():
    from tests.api.test_zhipu_managed import ZhipuWire

    return ZhipuWire()


def evidence(client, result=SEARCH):
    (call,) = send(client).json()["data"]["calls"]
    return bound_search(client, call, result)


@pytest.fixture
def pilot(tmp_path):
    url, settings, _, client = _build_client(tmp_path)
    offline = wire()
    client = configured(client, offline.adapter())
    yield url, settings, client, offline
    # The pilot has no settlement authority, even after a normal end_turn.
    with get_session(url) as db:
        assert db.scalar(select(CreditLedgerEntry)) is None
        assert db.scalar(select(UsageMeterEvent)) is None


def test_signed_offline_round_trip(pilot):
    url, _, client, offline = pilot
    assert send(client, **START).json()["data"]["status"] == "running"
    assert send(client, **START).json()["data"]["status"] == "running"
    assert offline.created == 1
    assert send(client, action="start", task="another").status_code == 409
    for result in [SEARCH, READ]:
        pending = send(client).json()["data"]
        assert pending["calls"][0]["id"] == result["id"]
        assert send(client).json()["data"] == pending
        if result is SEARCH:
            result = bound_search(client, pending["calls"][0], result)
        for _ in range(2):
            assert (
                send(client, action="submit", results=[result]).json()["data"]["status"]
                == "running"
            )
    assert len(offline.events) == 9
    for _ in range(2):
        assert send(client).json()["data"]["answer"] == "文章 12 的建议"
    with get_session(url) as db:
        run = db.scalars(select(RunRecord).filter_by(execution_kind="managed_agent")).one()
        assert run.status == "succeeded" and not run.result_json and not run.input_json
        assert run.execution_input_ciphertext and "建议" not in run.execution_input_ciphertext
        assert not db.scalar(select(UsageMeterEvent)) and not db.scalar(select(ProviderBudgetClaim))
        run.retention_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    assert send(client).status_code == 410
    assert send(client, **START).status_code == 410
    assert offline.created == 1


def test_denials(pilot):
    _, settings, client, offline = pilot
    assert client.post(PATH, json=START).status_code in (400, 401, 403)
    assert send(client, task="private").status_code == 400
    assert send(client, action="submit", results=[dict(SEARCH, secret="x")]).status_code == 400
    assert send(client, **START).status_code == 200
    assert send(client, actor="c" * 64).status_code == 404
    assert send(client, "site_beta", "key_beta").status_code == 404
    assert send(client, action="submit", results=[SEARCH]).status_code == 409
    assert send(client).status_code == 200
    assert send(client, action="submit", results=[READ]).status_code == 409
    assert len(offline.events) == 3
    settings.commercial_emergency_stop = True
    assert send(client, action="submit", results=[SEARCH]).status_code == 403
    assert len(offline.events) == 3


@pytest.mark.parametrize("size", [0, 3, 4])
def test_single_search_and_bounded_batch(pilot, size):
    _, _, client, offline = pilot
    send(client, **START)
    assert send(client).json()["data"]["status"] == "waiting"
    matches = [{"id": i, "title": str(i)} for i in range(1, 6)]
    result = {"id": "evt_search", "data": {"matches": matches, "degraded": False}}
    assert send(client, action="submit", results=[evidence(client, result)]).status_code == 200
    call = offline.events[-2]
    if size:
        call["input"] = {"ids": list(range(1, size + 1))}
    else:
        call.update(name="search_articles", input={"query": "换一个主题"})
    data = send(client).json()["data"]
    assert offline.created == 1 and len(offline.events) == 6
    if size == 3:
        assert data["status"] == "waiting" and data["calls"][0]["input"]["ids"] == [1, 2, 3]
    else:
        assert data["status"] == "failed" and "calls" not in data


def test_outside_hits(pilot):
    _, _, client, offline = pilot
    offline.target = 99
    send(client, **START)
    assert send(client, action="submit", results=[evidence(client)]).status_code == 200
    assert send(client).json()["data"]["status"] == "failed"
    assert len(offline.events) == 6


@pytest.mark.parametrize("phase", ["start", "submit"])
def test_no_automatic_resend_after_lost_receipt(pilot, phase):
    _, _, client, offline = pilot
    step = START
    if phase == "submit":
        send(client, **START)
        step = dict(action="submit", results=[evidence(client)])
    offline.lose_receipt = True
    first = send(client, **step).json()["data"]
    assert first["code"] == "dispatch_unknown"
    assert send(client, **step).json()["data"] == first
    assert offline.created == 1
    assert offline.posts == [
        "user.message",
        "user.interrupt" if phase == "start" else "user.custom_tool_result",
    ]
    assert len(offline.events) == (4 if phase == "start" else 6)


def test_not_mounted_by_default(tmp_path):
    _, settings, _, client = _build_client(tmp_path)
    assert send(client, **START).status_code == 404
    settings.environment = "production"
    with pytest.raises(ValueError):
        mount_isolated_trial(client.app, wire().adapter())


def test_restart_during_delayed_event_visibility(pilot):
    url, settings, client, offline = pilot
    send(client, **START)
    assert send(client, action="submit", results=[evidence(client)]).status_code == 200
    resumed = configured(client, client.app.state.services.managed_agent)
    complete = offline.events
    offline.events = complete[:3]
    assert send(resumed).json()["data"]["status"] == "running"
    offline.events = complete
    assert send(resumed).json()["data"]["calls"][0]["id"] == "evt_read"
    assert offline.created == 1
    with get_session(url) as db:
        assert (
            db.scalars(select(RunRecord).filter_by(execution_kind="managed_agent")).one().status
            == "running"
        )


def test_concurrent_start_is_fenced(pilot):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    _, _, client, offline = pilot
    waiting, release = Event(), Event()
    handle = offline.handle

    def pause(req):
        waiting.set()
        assert release.wait(5)
        return handle(req)

    offline.handle = pause
    other = configured(client, offline.adapter())
    client = configured(client, other.app.state.services.managed_agent)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(send, other, **START)
        try:
            assert waiting.wait(5)
            assert send(client, **START).json()["data"]["status"] == "running"
            assert not offline.created
        finally:
            release.set()
        assert first.result().json()["data"]["status"] == "running"
    assert offline.created == 1


def test_interrupted_send_expires_without_repeat(pilot):
    from app.core.secrets import decrypt_runtime_execution_input, encrypt_runtime_execution_input

    url, settings, client, offline = pilot
    send(client, **START)
    with get_session(url) as db:
        run = db.scalars(select(RunRecord).filter_by(execution_kind="managed_agent")).one()
        state = decrypt_runtime_execution_input(run.execution_input_ciphertext, settings=settings)
        state["sending"] = datetime.now(UTC).timestamp() - 61
        run.execution_input_ciphertext = encrypt_runtime_execution_input(state, settings=settings)
        db.commit()
    for _ in range(2):
        assert send(client).json()["data"]["code"] == "dispatch_unknown"
    assert offline.created == 1 and len(offline.events) == 3


def test_empty_search_cannot_grant_body_read(pilot):
    _, _, client, offline = pilot
    send(client, **START)
    send(client)
    empty = dict(SEARCH, data=dict(matches=[], degraded=False))
    assert send(client, action="submit", results=[evidence(client, empty)]).status_code == 200
    assert send(client).json()["data"]["status"] == "failed"
    assert len(offline.events) == 6


def test_interrupted_result_cannot_become_success_on_replay(pilot):
    url, _, client, offline = pilot
    send(client, **START)
    for result in [SEARCH, READ]:
        pending = send(client).json()["data"]
        if result is SEARCH:
            result = bound_search(client, pending["calls"][0], result)
        assert send(client, action="submit", results=[result]).status_code == 200
    offline.events.insert(-1, {"id": "cancel", "type": "user.interrupt"})
    for _ in range(2):
        data = send(client).json()["data"]
        assert data["status"] == "failed" and "answer" not in data
    assert offline.created == 1
    with get_session(url) as db:
        assert (
            db.scalars(select(RunRecord).filter_by(execution_kind="managed_agent")).one().status
            == "failed"
        )
        assert not db.scalar(select(UsageMeterEvent))


@pytest.mark.parametrize("case", ["no_hit", "degraded", "truncated", "partial"])
def test_normal_end_without_full_delivery_is_not_a_charge(pilot, case):
    _, _, client, offline = pilot
    assert send(client, **START).status_code == 200
    assert send(client).json()["data"]["status"] == "waiting"
    matches = [] if case == "no_hit" else SEARCH["data"]["matches"]
    result = dict(SEARCH, data=dict(matches=matches, degraded=case == "degraded"))
    assert send(client, action="submit", results=[evidence(client, result)]).status_code == 200
    if case != "no_hit":
        assert send(client).json()["data"]["status"] == "waiting"
        article = dict(READ["data"]["articles"][0], truncated=case == "truncated")
        read = dict(READ, data=dict(articles=[article]))
        assert send(client, action="submit", results=[read]).status_code == 200
    text = "没有找到相关文章" if not matches else "只完成了第一部分"
    offline.events[-2] = dict(
        id="evt_answer", type="agent.message", content=[dict(type="text", text=text)]
    )
    offline.events[-1]["stop_reason"] = dict(type="end_turn")
    for _ in range(2):
        data = send(client).json()["data"]
        assert data["status"] == "succeeded" and data["answer"] == text
    assert offline.created == 1 and len(offline.events) == (9 if matches else 6)


def test_service_withdrawal_and_production_guard(pilot, monkeypatch):
    _, settings, client, offline = pilot
    services = client.app.state.services
    adapter = services.managed_agent
    assert adapter is not None
    assert send(client, **START).status_code == 200
    services.managed_agent = None
    assert send(client).status_code == 403
    services.managed_agent = adapter
    assert send(client).json()["data"]["status"] == "waiting"
    monkeypatch.setenv("NPCINK_CLOUD_ENVIRONMENT", "production")
    assert send(client, action="submit", results=[SEARCH]).status_code == 403
    with pytest.raises(ValueError, match="isolated test host"):
        configured(client, adapter)
    assert offline.created == 1 and len(offline.events) == 3


@pytest.mark.parametrize("change", ["provider", "agent", "environment", "legacy"])
def test_inflight_binding_precedes_pending_call_and_dispatch(pilot, change):
    from app.core.secrets import decrypt_runtime_execution_input, encrypt_runtime_execution_input
    from tests.api.test_zhipu_managed import ZhipuWire

    url, settings, client, offline = pilot
    send(client, **START)
    assert send(client).json()["data"]["status"] == "waiting"
    target = ZhipuWire()
    if change == "legacy":
        with get_session(url) as db:
            run = db.scalars(select(RunRecord).filter_by(execution_kind="managed_agent")).one()
            state = decrypt_runtime_execution_input(
                run.execution_input_ciphertext, settings=settings
            )
            state.pop("binding")
            run.execution_input_ciphertext = encrypt_runtime_execution_input(
                state, settings=settings
            )
            db.commit()
    adapter = target.adapter()
    adapter._trial_id = client.app.state.services.managed_agent._trial_id
    if change == "provider":
        adapter.provider_id = "other"
    elif change == "agent":
        adapter._agent = "agt_other"
    elif change == "environment":
        adapter._environment = "env_other"
    other = configured(client, adapter)
    for step in ({}, START, dict(action="submit", results=[SEARCH])):
        response = send(other, **step)
        assert response.status_code == 409 and "calls" not in response.text
    assert target.created == 0 and not target.events
    assert offline.created == 1 and len(offline.events) == 3
    if change != "legacy":
        assert send(client, action="submit", results=[evidence(client)]).status_code == 200
        assert len(offline.events) == 6


def test_supervised_trial_not_transferred_but_terminal_receipt_survives(pilot):
    from tests.api.test_zhipu_managed import ZhipuWire

    _, _, original, offline = pilot
    wire = ZhipuWire()
    client = configured(original, wire.adapter())
    assert send(client, **START).status_code == 200
    replacement = configured(client, wire.adapter())
    assert send(replacement).status_code == 409
    for result in (SEARCH, READ):
        pending = send(client).json()["data"]
        assert pending["status"] == "waiting"
        if result is SEARCH:
            result = bound_search(client, pending["calls"][0], result)
        assert send(client, action="submit", results=[result]).status_code == 200
    answer = send(client).json()["data"]
    assert answer["status"] == "succeeded"
    assert send(original).json()["data"] == answer
    assert send(replacement, **START).json()["data"] == answer
    assert not offline.created and not offline.events
    assert wire.created == 1 and len(wire.posts) == 3


def test_isolated_host_can_transfer_to_factory_without_leaking_to_other_apps(tmp_path):
    _, _, _, old = _build_client(tmp_path)
    sibling = TestClient(create_app(old.app.state.services))
    provider = wire()
    adapter = provider.adapter()
    mount_isolated_trial(old.app, adapter)
    with pytest.raises(ValueError, match="already mounted"):
        mount_isolated_trial(old.app, adapter)
    assert send(sibling, **START).status_code == 404
    assert send(old, **START).json()["data"]["status"] == "running"
    current = configured(sibling, adapter)
    assert send(current).json()["data"]["status"] == "waiting"
    result = evidence(current)
    assert send(current, action="submit", results=[result]).status_code == 200
    assert send(old, action="submit", results=[result]).status_code == 200
    assert provider.created == 1 and len(provider.events) == 6


@pytest.mark.parametrize("environment", ["test", "development"])
def test_rejects_unknown_adapter(tmp_path, environment):
    _, settings, _, client = _build_client(tmp_path)
    settings.environment = environment
    with pytest.raises(ValueError, match="isolated test host"):
        configured(client, object())


def bound_search(client, call, result):
    """Seed only historical tool evidence for isolated adapter/settlement tests.

    Real signed retrieval and request identity are tested in test_g2_search_binding.
    Do not issue a second billable operation in a single-operation fixture.
    """
    from app.core.models import SiteKnowledgeSearchMetric
    from app.domain.runtime.managed_agent import _search_fingerprint
    from app.domain.site_knowledge.metrics import _query_hash

    assert call["id"] == result["id"] and call["name"] == "search_articles"
    settings = client.app.state.services.settings
    site = "site_alpha"
    query = call["input"]["query"]
    rid = "run_" + uuid4().hex
    now = datetime.now(UTC)
    ids = [m["id"] for m in result["data"]["matches"]]
    with get_session(settings.database_url) as db:
        db.add(
            RunRecord(
                run_id=rid,
                site_id=site,
                ability_name="npcink-cloud/site-knowledge-search",
                ability_family="knowledge",
                skill_id="",
                workflow_id="",
                contract_version="site_knowledge_search.v1",
                channel="openapi",
                execution_kind="knowledge",
                execution_tier="cloud",
                execution_pattern="inline",
                data_classification="public_site_content",
                profile_id="site-knowledge.managed",
                status="succeeded",
                idempotency_key=call["search_key"],
                request_fingerprint=_search_fingerprint(settings, site, query),
                trace_id=uuid4().hex,
                input_json={},
                policy_json={},
                started_at=now,
                finished_at=now,
                retention_expires_at=now + timedelta(days=1),
                result_json={
                    "search_surface": "wordpress_native_articles_v1",
                    "status": "ready",
                    "intent": "site_search",
                    "write_posture": "suggestion_only",
                    "direct_wordpress_write": False,
                    "result_granularity": "document",
                    "rerank": {"status": "failed" if result["data"]["degraded"] else "disabled"},
                    "results": [{"source_type": "post", "source_id": i, "post_id": i} for i in ids],
                },
            )
        )
        db.flush()
        db.add(
            SiteKnowledgeSearchMetric(
                run_id=rid,
                site_id=site,
                status="succeeded",
                intent="site_search",
                query_hash=_query_hash(query),
                result_count=len(ids),
                max_results=5,
                embedding_provider="fixture",
                embedding_model="fixture",
                vector_backend="fixture",
            )
        )
        db.commit()
    return dict(result, search_run_id=rid)
