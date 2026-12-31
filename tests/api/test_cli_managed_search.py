"""Signed managed dispatch and native retrieval, with all network access blocked."""

import json
import socket
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from app.api.main import create_app
from app.api.routes.managed_agent import approved_host_app
from app.core.db import get_session
from app.core.models import (
    CreditLedgerEntry,
    ProviderBudgetClaim,
    ProviderCallRecord,
    RunRecord,
    Site,
    SiteKnowledgeSearchMetric,
    UsageMeterEvent,
)
from app.domain.runtime.managed_agent import managed_run_id
from app.domain.runtime.managed_search_evidence import visible_search
from app.setup.security import sha256_text
from cli.npcink_cli.app import run
from tests.api.test_admin_cli_tokens import (
    ADMIN_PRINCIPAL,
    LOGIN_HEADERS,
    TEST_ADMIN_KEY,
    _cli_headers,
    _issue_token,
)
from tests.api.test_cli_runtime_pages import PATH, LocalTransport
from tests.api.test_g2_search_binding import native, receipt
from tests.api.test_managed_agent import START, send
from tests.api.test_site_knowledge_runtime import _build_client, _history
from tests.api.test_zhipu_dispatch import configure_dispatch_account
from tests.api.test_zhipu_managed import ZhipuWire
from tests.conftest import build_internal_headers, seed_site_auth


@pytest.fixture
def bound_tasks(tmp_path, monkeypatch, historical_vector_hits):
    def offline(*args, **kwargs):
        raise AssertionError("network forbidden")

    monkeypatch.setattr(socket.socket, "connect", offline)
    monkeypatch.setattr(socket, "getaddrinfo", offline)
    url, settings, _, client = _build_client(
        tmp_path,
        settings_overrides={
            "admin_key_sha256": sha256_text(TEST_ADMIN_KEY),
            "admin_principal_id": ADMIN_PRINCIPAL,
        },
    )
    site = "site_alpha"
    seed_site_auth(
        url,
        site_id=site,
        scopes=["runtime:execute", "runtime:read"],
        concurrency={"max_active_runs": 4},
    )
    # The approved host requires development; historical vectors stay on the test-only client.
    services = replace(
        client.app.state.services,
        settings=settings.model_copy(update={"environment": "development"}),
    )
    host = TestClient(create_app(services))
    revision = configure_dispatch_account(host, url)
    sent = []

    def transport(request):
        sent.append(request.method)
        request.headers["authorization"] = "Bearer offline"
        return wire.handle(request)

    monkeypatch.setattr(httpx, "HTTPTransport", lambda **kw: httpx.MockTransport(transport))
    children = []
    calls = []
    tasks = ["a" * 32, "b" * 32]
    titles = ["Cloud vector launch notes"]
    for task in tasks:
        if task == tasks[1]:
            _history(url, settings)
        wire = ZhipuWire()
        with approved_host_app(
            host.app,
            site_id=site,
            key_id="key_default",
            actor="b" * 64,
            approved_task=START["task"],
            agent_id="agt_pilot",
            environment_id="env_pilot",
            account_revision=revision,
            delivery_credits=5,
            max_cny=0.2,
        ):
            assert send(host, task_id=task, **START).json()["data"]["status"] == "running"
            (call,) = send(host, task_id=task).json()["data"]["calls"]
            calls.append(call)
            item = receipt(call, native(client, call), titles)
            children.append(item["search_run_id"])
            assert send(host, task_id=task, action="submit", results=[item]).status_code == 200
    assert children[0] != children[1] and calls[0]["id"] == calls[1]["id"]
    pid, other_pid = [managed_run_id(site, task) for task in tasks]
    return url, client, sent, calls, children, pid, other_pid, titles


def test_bound_cli_search(bound_tasks, capsys, monkeypatch):
    url, client, sent, calls, children, pid, other_pid, titles = bound_tasks
    site = "site_alpha"
    assert (
        client.post(
            "/admin/auth/login", json={"admin_key": TEST_ADMIN_KEY}, headers=LOGIN_HEADERS
        ).status_code
        == 200
    )
    issued = _issue_token(client)
    token = issued["token"]
    admin_cookies = dict(client.cookies)
    client.cookies.clear()
    with get_session(url) as db:
        link = db.get(RunRecord, pid).policy_json["managed_search"]
        second = db.get(RunRecord, other_pid).policy_json["managed_search"]

    def counts():
        with get_session(url) as db:
            return (
                len(sent),
                *(
                    db.scalar(select(func.count()).select_from(model))
                    for model in (
                        RunRecord,
                        SiteKnowledgeSearchMetric,
                        ProviderCallRecord,
                        UsageMeterEvent,
                        ProviderBudgetClaim,
                        CreditLedgerEntry,
                    )
                ),
            )

    before = counts()
    assert before[1:5] == (4, 2, 0, 2)  # Deterministic embedding, no external call rows.

    def read(*args, scope=site, command="runs"):
        assert (
            run(
                ["--format", "contract", "diagnostics", command, "--site-id", scope, *args],
                environ={"NPCINK_CLOUD_TOKEN": token},
                transport=LocalTransport(client),
            )
            == 0
        )
        out = capsys.readouterr().out
        for hidden in (
            "policy_json",
            "binding_digest",
            "call_digest",
            "execution_input_ciphertext",
            link["binding_digest"],
            link["call_digest"],
            calls[0]["search_key"],
            titles[0],
            "synthetic-only-key",
            START["task"],
            token,
        ):
            assert hidden not in out
        return json.loads(out)["data"]["items"]

    exact = ("--run-id", pid)
    field = "managed_search_run_id"
    assert read(*exact)[0][field] == children[0]
    assert read("--run-id", other_pid)[0][field] == children[1]
    assert read(*exact, scope="site_beta") == []
    assert field not in read(*exact, "--capability", "managed-agent-pilot")[0]
    assert all(field not in row for row in read())
    assert field not in read("--run-id", children[0])[0]
    params = {"site_id": site, "run_id": pid}
    assert client.get(PATH, params=params).status_code in (401, 403)
    other = client.get(PATH, params=params, headers=build_internal_headers())
    assert other.status_code == 200 and field not in other.text and children[0] not in other.text

    now = datetime.now(UTC)

    def events(child, dataset):
        return read(
            "--dataset",
            dataset,
            "--from",
            (now - timedelta(minutes=2)).isoformat(),
            "--to",
            now.isoformat(),
            "--run-id",
            child,
            command="events",
        )

    for i, child in enumerate(children):
        (row,) = events(child, "knowledge-search")
        assert row["run_id"] == child and row["result_count"] == i and row["no_hit"] == (i == 0)
        assert read("--run-id", child)[0]["search_result_count"] == i
        assert events(child, "provider-calls") == []
        (meter,) = events(child, "meters")
        assert meter["run_id"] == child
    assert counts() == before
    # A query error is not an authoritative empty lookup.
    with get_session(url) as db, monkeypatch.context() as patch:
        parent = db.get(RunRecord, pid)

        def fail(*args, **kwargs):
            raise OperationalError("offline", {}, RuntimeError())

        patch.setattr(db, "scalar", fail)
        with pytest.raises(OperationalError):
            visible_search(db, parent, since=now - timedelta(minutes=2), until=now)

    expired = now - timedelta(minutes=1)
    with get_session(url) as db:
        parent = db.get(RunRecord, pid)
        child = db.get(RunRecord, children[0])
        metric = db.scalar(select(SiteKnowledgeSearchMetric).filter_by(run_id=child.run_id))
        owner = db.get(Site, site)
        for status in ("succeeded", "failed"):
            parent.status = status
            db.commit()
            assert read(*exact)[0][field] == child.run_id
        for row, attr, bad in [
            (parent, "policy_json", {}),
            (parent, "policy_json", {"managed_search": "invalid"}),
            (parent, "ability_name", "other"),
            (parent, "policy_json", {"managed_search": second}),
            (parent, "policy_json", {"managed_search": dict(link, run_id=children[1])}),
            (parent, "policy_json", {"managed_search": dict(link, call_digest="0" * 64)}),
            (parent, "policy_json", {"managed_search": dict(link, binding_digest=None)}),
            (parent, "account_id", None),
            (parent, "account_id", "acct_site_beta"),
            (owner, "status", "suspended"),
            (owner, "account_id", "acct_site_beta"),
            (child, "status", "failed"),
            (child, "ability_name", "other"),
            (child, "result_json", {}),
            (child, "account_id", None),
            (child, "account_id", "acct_site_beta"),
            (child, "site_id", "site_beta"),
            (child, "idempotency_key", "managed-search-" + "1" * 32),
            (child, "request_fingerprint", "0" * 64),
            (child, "started_at", now + timedelta(hours=1)),
            (child, "result_json", dict(child.result_json, intent="internal_links")),
            (metric, "site_id", "site_beta"),
            (metric, "account_id", "acct_site_beta"),
            (metric, "intent", "internal_links"),
            (metric, "status", "failed"),
            *(
                (r, a, expired)
                for r in (parent, child)
                for a in (
                    "retention_expires_at",
                    "result_purged_at",
                    "cancel_requested_at",
                    "canceled_at",
                )
            ),
        ]:
            previous = getattr(row, attr)
            setattr(row, attr, bad)
            db.commit()
            result = read(*exact)
            assert result[0][field] is None and not any(
                cid in json.dumps(result) for cid in children
            ), attr
            if row is metric and attr == "status":
                (failed,) = events(child.run_id, "knowledge-search")
                assert failed["no_hit"] is None and failed["result_count"] is None
            setattr(row, attr, previous)
            db.commit()
        assert read(*exact)[0][field] == child.run_id
        db.delete(metric)
        db.commit()
        assert read(*exact)[0][field] is None
    client.cookies.update(admin_cookies)
    assert (
        client.post(
            f"/internal/admin/v1/cli-tokens/{issued['token_id']}/revoke",
            json={},
            headers=build_internal_headers(idempotency_key="cli-revoke-managed"),
        ).status_code
        == 200
    )
    client.cookies.clear()
    denied = client.get(PATH, params=dict(params, run_id=other_pid), headers=_cli_headers(token))
    assert denied.status_code == 401 and children[1] not in denied.text
