"""Exercise the credential hook with a synthetic connection; no socket transport."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.api.routes.managed_agent import validate_client
from app.core.db import get_session
from app.core.models import ProviderBudgetClaim, RunRecord, Site
from app.domain.runtime.managed_agent import ABILITY, _digest
from app.domain.runtime.zhipu_dispatch import ZhipuManaged
from tests.api.test_managed_agent import START
from tests.api.test_managed_agent_account import DRAFT, setup_replay
from tests.api.test_site_knowledge_runtime import _build_client


def configure_dispatch_account(client, url, daily=1):
    """Use the same account and budget endpoints as the development Admin."""
    from app.core.models import ProviderConnection
    from app.domain.provider_connections.zhipu_account import ACCOUNT, KIND, revision
    from app.domain.service_settings_projection import provider_budget_revision
    from tests.conftest import build_internal_headers

    path = "/internal/admin/v1/provider-connections"
    account = dict(
        **DRAFT,
        connection_id=ACCOUNT,
        display_name="Zhipu",
        kind=KIND,
        source_role="execution_source",
        capability_ids=[],
        runtime_profile_ids=[],
        config={},
        metadata={},
    )
    for index, (method, endpoint, payload) in enumerate(
        [
            ("POST", path, dict(account, enabled=False, credential="synthetic-only-key")),
            (
                "PATCH",
                "/internal/admin/v1/service-settings/provider-account-spend-budget",
                {
                    "expected_revision": provider_budget_revision(None),
                    "providers": [{"provider_id": ACCOUNT, "daily_cny": daily, "monthly_cny": 2}],
                },
            ),
            ("PATCH", f"{path}/{ACCOUNT}", dict(account, enabled=True)),
        ]
    ):
        response = client.request(
            method,
            endpoint,
            json=payload,
            headers=build_internal_headers(idempotency_key=f"managed-dispatch-{index}"),
        )
        assert response.status_code == 200 and "synthetic-only-key" not in response.text
    with get_session(url) as db:
        row = db.get(ProviderConnection, ACCOUNT)
        assert row.enabled and row.status == "ready"
        assert row.secret_ciphertext and row.secret_ciphertext != "synthetic-only-key"
        assert not db.scalar(select(ProviderBudgetClaim)) and not db.scalar(select(RunRecord))
        return revision(row)


def test_bound_native_dispatch(tmp_path, monkeypatch):
    url, settings, _, client = _build_client(
        tmp_path, settings_overrides={"environment": "development"}
    )
    service, _, replay, wire = setup_replay(url, settings, client, "site_alpha")
    sent = []

    def transport(request):
        sent.append(request.method)
        assert request.headers["authorization"] == "Bearer synthetic-only-key"
        request.headers["authorization"] = "Bearer offline"
        return wire.handle(request)

    monkeypatch.setattr(httpx, "HTTPTransport", lambda **kw: httpx.MockTransport(transport))
    rid = "run_" + uuid4().hex
    task = START["task"]
    adapter = ZhipuManaged(
        settings=settings,
        run_id=rid,
        site_id="site_alpha",
        agent_id="agt_pilot",
        environment_id="env_pilot",
        approved_task=task,
        account_revision=replay.grant.account_revision,
        max_cny=0.2,
    )
    with pytest.raises(ValueError):
        validate_client("development", adapter)
    with get_session(url) as db:
        now = datetime.now(UTC)
        run = RunRecord(
            run_id=rid,
            site_id="site_alpha",
            account_id=db.get(Site, "site_alpha").account_id,
            ability_name=ABILITY,
            execution_kind="managed_agent",
            profile_id="managed-agent-pilot",
            channel="wordpress",
            status="running",
            trace_id=uuid4().hex,
            started_at=now,
            retention_expires_at=now + timedelta(minutes=15),
            request_fingerprint=_digest(task),
            policy_json={},
        )
        db.add(run)
        db.commit()
        with pytest.raises(ValueError):
            adapter._request("sessions", {})
        assert not sent
        adapter.reserve(db, run)
        db.commit()
        assert len(db.scalars(select(ProviderBudgetClaim)).all()) == 2
    with pytest.raises(ValueError):
        adapter.poll("sess_unrelated")
    with get_session(url) as db:
        month = db.scalars(select(ProviderBudgetClaim).filter_by(period_kind="month")).one()
        month.status = "released"
        month.actual_cost = 0
        db.commit()
    assert adapter._poll("sess_test")["status"] == "failed"
    assert not sent
    with get_session(url) as db:
        month = db.scalars(select(ProviderBudgetClaim).filter_by(period_kind="month")).one()
        month.status = "claimed"
        month.actual_cost = None
        db.commit()
    sid = adapter.start(task)
    assert adapter.poll(sid)["status"] == "waiting"
    assert sent == ["POST", "GET", "GET", "POST", "GET"]
    with pytest.raises(ValueError):
        adapter.start(task)
    service.save_connection(dict(DRAFT, enabled=False), operation="update")
    assert adapter.poll(sid)["status"] == "failed"
    assert len(sent) == 5
    adapter.close()


@pytest.mark.parametrize(
    "case",
    [
        "answer",
        "budget",
        "revoke",
        "pending_revoke",
        "expired",
        "no_balance",
        "spent",
        "ack_revoke",
        "truncated",
    ],
)
def test_signed_daily_host(tmp_path, monkeypatch, case):
    from hashlib import sha256

    from fastapi.testclient import TestClient

    from app.api.main import create_app
    from app.core.config import ManagedBinding
    from app.core.models import CreditLedgerEntry
    from tests.api.test_managed_agent import PATH, READ, SEARCH, bound_search, send
    from tests.domain.test_commercial_runtime_defaults import _record_existing_credit_usage

    url, settings, _, client = _build_client(
        tmp_path, settings_overrides={"environment": "development"}
    )
    service, _, replay, wire = setup_replay(url, settings, client, "site_alpha")
    # Exercise the previous reservation against a one-yuan daily limit.
    settings.managed_task_reserve_cny = 1.0
    assert send(client, **START).status_code == 404
    sent = []

    def transport(request):
        with get_session(url) as db:
            assert (
                len(db.scalars(select(ProviderBudgetClaim).filter_by(status="claimed")).all()) == 2
            )
        assert request.headers["authorization"] == "Bearer synthetic-only-key"
        request.headers["authorization"] = "Bearer offline"
        sent.append(request.method)
        return wire.handle(request)

    monkeypatch.setattr(httpx, "HTTPTransport", lambda **kw: httpx.MockTransport(transport))
    settings.managed_binding = ManagedBinding(
        site_id="site_alpha",
        key_id="key_default",
        agent_id="agt_pilot",
        environment_id="env_pilot",
        account_revision=replay.grant.account_revision,
    )
    from dataclasses import replace

    services = client.app.state.services
    with pytest.raises(ValueError, match="Invalid managed binding"):
        create_app(replace(services, managed_agent=replay))
    with pytest.raises(ValueError, match="Invalid managed binding"):
        create_app(
            replace(services, settings=settings.model_copy(update={"environment": "production"}))
        )
    with TestClient(create_app(client.app.state.services)) as active:
        original = client
        client = active
        assert client.post(PATH, json=START).status_code in (401, 403)
        binding = settings.managed_binding
        for field in ("site_id", "key_id"):
            settings.managed_binding = binding.model_copy(update={field: "other"})
            assert send(client, **START).status_code == 403
        settings.managed_binding = binding
        assert send(client).status_code == 404
        settings.commercial_emergency_stop = True
        assert send(client, **START).status_code == 403
        settings.commercial_emergency_stop = False
        assert not sent
        if case == "no_balance":
            _record_existing_credit_usage(url, site_id="site_alpha", credits=1000000)
            rejected = send(client, **START)
            assert rejected.json()["error_code"] == "commercial.quota_exceeded", rejected.text
            with get_session(url) as db:
                assert not db.scalar(select(ProviderBudgetClaim)) and not db.scalar(
                    select(RunRecord)
                )
            assert not sent
            return
        first = send(client, **START)
        assert first.status_code == 200, first.text
        assert first.json()["data"]["status"] == "running"
        assert send(client, **START).json()["data"]["status"] == "running"
        denied = send(client, task_id="d" * 32, **START)
        assert denied.status_code == 403
        assert denied.json()["error_code"] == "managed_agent.budget_exceeded"
        assert wire.created == 1
        if case == "budget":
            with get_session(url) as db:
                assert len(db.scalars(select(ProviderBudgetClaim)).all()) == 2
                assert len(db.scalars(select(RunRecord)).all()) == 1
            return
        if case == "expired":
            assert send(client).json()["data"]["status"] == "waiting"
            count = len(sent)

            class Future(datetime):
                @classmethod
                def now(cls, tz=None):
                    return datetime.now(tz) + timedelta(seconds=121)

            monkeypatch.setattr("app.domain.runtime.managed_agent.datetime", Future)
            monkeypatch.setattr("app.domain.runtime.zhipu_dispatch.datetime", Future)
            final = send(client).json()["data"]
            assert final["status"] == "failed" and final["code"] == "interrupt_unconfirmed"
            assert send(client).json()["data"] == final and len(sent) == count
            return
        if case == "pending_revoke":
            assert send(client).json()["data"]["status"] == "waiting"
            service.save_connection(dict(DRAFT, enabled=False), operation="update")
            count = len(sent)
            for params in ({}, START):
                response = send(client, **params)
                assert response.status_code == 403 and "calls" not in response.text
            assert len(sent) == count
            return
        if case == "revoke":
            service.save_connection(dict(DRAFT, enabled=False), operation="update")
            count = len(sent)
            assert send(client).json()["data"]["status"] == "failed"
            assert len(sent) == count
            return
        for result in (SEARCH, READ):
            pending = send(client).json()["data"]
            assert pending["status"] == "waiting", pending
            if result is SEARCH:
                result = bound_search(client, pending["calls"][0], result)
            elif case == "truncated":
                result = dict(
                    id="evt_read", data={"articles": [dict(id=12, text="节选", truncated=True)]}
                )
            assert (
                send(client, action="submit", results=[result]).json()["data"]["status"]
                == "running"
            )
        final = send(client).json()["data"]
        assert final["status"] == "succeeded" and final["answer"].count("本次范围") == 1
        assert wire.posts == ["user.message", "user.custom_tool_result", "user.custom_tool_result"]
        with get_session(url) as db:
            assert not db.scalar(select(CreditLedgerEntry))
            assert (
                len(db.scalars(select(ProviderBudgetClaim).filter_by(status="claimed")).all()) == 2
            )
        ack = dict(action="delivered", answer_sha256=sha256(final["answer"].encode()).hexdigest())
        if case == "truncated":
            assert "receipt_required" not in final and send(client, **ack).status_code == 409
            return
        assert final["receipt_required"] is True
        count = len(sent)
        assert send(client, action="delivered", answer_sha256="0" * 64).status_code == 409
        assert send(client, **ack, credits=1).status_code == 400
        if case == "ack_revoke":
            service.save_connection(dict(DRAFT, enabled=False), operation="update")
        if case == "spent":
            _record_existing_credit_usage(url, site_id="site_alpha", credits=1000000)
        if case in ("spent", "ack_revoke"):
            assert send(client, **ack).status_code == 403
        else:
            for _ in range(2):
                assert send(client, **ack).json()["data"]["status"] == "succeeded"
            assert "receipt_required" not in send(client).json()["data"]
        assert len(sent) == count
        with get_session(url) as db:
            fees = db.scalars(
                select(CreditLedgerEntry).filter_by(source_type="managed_agent_delivery")
            ).all()
            assert [e.ai_credit_delta for e in fees] == ([-5] if case == "answer" else [])
            assert (
                len(db.scalars(select(ProviderBudgetClaim).filter_by(status="claimed")).all()) == 2
            )
    assert send(original).status_code == 404


@pytest.mark.parametrize("case", ["answer", "pending_revoke", "ack_revoke", "unknown"])
def test_daily_rebuilds_transport(tmp_path, monkeypatch, case):
    from hashlib import sha256

    from fastapi.testclient import TestClient

    from app.api.main import create_app
    from app.core.config import ManagedBinding
    from app.core.models import CreditLedgerEntry
    from tests.api.test_managed_agent import READ, SEARCH, bound_search, send

    url, settings, _, original = _build_client(
        tmp_path, settings_overrides={"environment": "development"}
    )
    service, _, replay, wire = setup_replay(url, settings, original, "site_alpha")
    settings.managed_binding = ManagedBinding(
        site_id="site_alpha",
        key_id="key_default",
        agent_id="agt_pilot",
        environment_id="env_pilot",
        account_revision=replay.grant.account_revision,
    )

    def restart():
        return TestClient(create_app(original.app.state.services))

    def transport(request):
        assert request.headers["authorization"] == "Bearer synthetic-only-key"
        request.headers["authorization"] = "Bearer offline"
        response = wire.handle(request)
        if case == "unknown" and wire.posts:
            raise httpx.ReadTimeout("unknown")
        return response

    monkeypatch.setattr(httpx, "HTTPTransport", lambda **kw: httpx.MockTransport(transport))
    client = restart()
    assert send(client, **START, agent_id="other").status_code == 400
    first = send(client, **START)
    assert first.status_code == 200, first.text
    assert send(restart(), actor="c" * 64).status_code == 404
    assert send(restart(), actor="c" * 64, **START).status_code == 404
    assert send(restart(), **START).json()["data"] == first.json()["data"]
    assert wire.created == 1
    if case == "unknown":
        assert first.json()["data"]["status"] == "failed"
        assert wire.posts.count("user.message") == 1
        return
    for result in (SEARCH, READ):
        pending = send(restart()).json()["data"]
        assert pending["status"] == "waiting", pending
        if case == "pending_revoke":
            service.save_connection(dict(DRAFT, enabled=False), operation="update")
            assert send(restart()).status_code == 403
            assert wire.posts == ["user.message"]
            return
        if result is SEARCH:
            result = bound_search(client, pending["calls"][0], result)
        for _ in range(2):
            assert (
                send(restart(), action="submit", results=[result]).json()["data"]["status"]
                == "running"
            )
    final = send(restart()).json()["data"]
    assert final["receipt_required"]
    ack = dict(action="delivered", answer_sha256=sha256(final["answer"].encode()).hexdigest())
    if case == "ack_revoke":
        service.save_connection(dict(DRAFT, enabled=False), operation="update")
    for _ in range(2):
        assert send(restart(), **ack).status_code == (403 if case == "ack_revoke" else 200)
    assert wire.posts == ["user.message", "user.custom_tool_result", "user.custom_tool_result"]
    with get_session(url) as db:
        fees = db.scalars(
            select(CreditLedgerEntry).filter_by(source_type="managed_agent_delivery")
        ).all()
        assert [e.ai_credit_delta for e in fees] == ([-5] if case == "answer" else [])
        assert len(db.scalars(select(ProviderBudgetClaim)).all()) == 2


def test_site_assignment_separates_two_administrators(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.api.main import create_app
    from app.core.config import ManagedBinding
    from tests.api.test_managed_agent import send
    from tests.api.test_zhipu_managed import ZhipuWire

    url, settings, _, original = _build_client(
        tmp_path, settings_overrides={"environment": "development"}
    )
    settings.managed_binding = ManagedBinding(
        site_id="site_alpha",
        key_id="key_default",
        agent_id="agt_pilot",
        environment_id="env_pilot",
        account_revision=configure_dispatch_account(original, url, daily=0.10),
    )
    wires = []

    def transport(request):
        if request.url.path.endswith("/sessions"):
            wire = ZhipuWire()
            wire.sid = wire.snapshot["id"] = f"sess_test{len(wires)}"
            wires.append(wire)
        request.headers["authorization"] = "Bearer offline"
        return wires[-1].handle(request)

    monkeypatch.setattr(httpx, "HTTPTransport", lambda **kw: httpx.MockTransport(transport))
    with TestClient(create_app(original.app.state.services)) as client:
        for actor, other in [("b", "c"), ("c", "b")]:
            task = dict(task_id=actor * 32, actor=actor * 64)
            assert send(client, **task, **START).json()["data"]["status"] == "running"
            assert send(client, **task, **START).status_code == 200
            assert send(client, task_id=actor * 32, actor=other * 64).status_code == 404
        blocked = send(client, task_id="d" * 32, actor="d" * 64, **START)
        assert blocked.json()["error_code"] == "commercial.concurrency_exceeded"
        assert [w.created for w in wires] == [1, 1]
        with get_session(url) as db:
            claims = db.scalars(select(ProviderBudgetClaim)).all()
            assert sorted(c.period_kind for c in claims) == ["day", "day", "month", "month"]
            assert all(c.reserved_cost == 0.05 and c.actual_cost is None for c in claims)
