"""Only synthetic account material, SQLite, and MockTransport."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.core.db import get_session
from app.core.models import (
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderConnection,
    ServiceSetting,
)
from app.domain.provider_connections.admission import saved_connection_allowed
from app.domain.provider_connections.service import (
    ProviderConnectionAdminError,
    ProviderConnectionAdminService,
)
from app.domain.provider_connections.zhipu_account import ACCOUNT, KIND, ORIGIN, revision
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET as BUDGET,
)
from app.domain.runtime.provider_budget import ProviderBudgetService
from app.domain.runtime.zhipu_replay_grant import ReplayGrant
from tests.api.test_managed_agent import READ, SEARCH, START, bound_search, configured, send
from tests.api.test_site_knowledge_runtime import _build_client
from tests.api.test_zhipu_managed import ZhipuWire

DRAFT = dict(provider_id=ACCOUNT, provider_type=KIND, base_url=ORIGIN)


@pytest.fixture
def host(tmp_path):
    url, settings, _, client = _build_client(
        tmp_path, settings_overrides={"environment": "development"}
    )
    return setup_replay(url, settings, client, "site_alpha")


def setup_replay(url, settings, client, site, task=START["task"]):
    service = ProviderConnectionAdminService(url, settings)
    result = service.save_connection(
        dict(DRAFT, credential="synthetic-only-key"), operation="create"
    )
    assert "synthetic-only-key" not in str(result)
    wire = ZhipuWire()
    adapter = wire.adapter(task=task)
    with get_session(url) as db:
        row = db.get(ProviderConnection, ACCOUNT)
        assert row.secret_ciphertext and row.secret_ciphertext != "synthetic-only-key"
        assert not saved_connection_allowed("development", row)
        adapter.grant = ReplayGrant(site, revision(row), adapter.session_scope, "fixture", 0.2)
        db.merge(
            ServiceSetting(
                setting_id=BUDGET,
                setting_kind=BUDGET,
                enabled=True,
                config_json={
                    "providers": {
                        ACCOUNT: {"daily_cny": 1, "monthly_cny": 2, "account_class": "paid"}
                    }
                },
            )
        )
        db.commit()
    return service, configured(client, adapter), adapter, wire


@pytest.mark.parametrize(
    "patch",
    [
        dict(base_url=ORIGIN + "fake"),
        dict(provider_type="openai_compatible"),
        dict(secretless=True),
        dict(capability_ids=["text"]),
        dict(connection_id="alias"),
        dict(source_role="diagnostic_source"),
    ],
)
def test_restrict_account(host, patch):
    service, *_ = host
    with pytest.raises(ProviderConnectionAdminError):
        service.save_connection({**DRAFT, **patch})


@pytest.mark.parametrize(
    "patch",
    [
        None,
        dict(site_id="site_beta"),
        dict(quote_revision=""),
        dict(task_cny=None),
        dict(task_cny=True),
        dict(task_cny=float("nan")),
        dict(tested_scope=()),
        dict(task_cny=1.1),
    ],
)
def test_closed(host, patch):
    _, client, adapter, wire = host
    adapter.grant = replace(adapter.grant, **patch) if patch else None
    assert send(client, **START).status_code == 403
    assert not wire.posts and not wire.created


@pytest.mark.parametrize("change", ["rotate", "disable", "month", "withdraw", "price"])
def test_recheck_before_disclosing_pending_tool(host, change):
    service, client, adapter, wire = host
    assert send(client, **START).status_code == 200
    assert send(client, **START).status_code == 200
    (call,) = send(client).json()["data"]["calls"]
    assert wire.created == 1
    posts = list(wire.posts)
    if change in ("rotate", "disable"):
        patch = dict(credential="other-synthetic") if change == "rotate" else dict(enabled=False)
        service.save_connection({**DRAFT, **patch}, operation="update")
    elif change == "month":
        with get_session(service.database_url) as db:
            db.get(ServiceSetting, BUDGET).config_json = {
                "providers": {
                    ACCOUNT: {"daily_cny": 1, "monthly_cny": 0.1, "account_class": "paid"}
                }
            }
            db.commit()
    elif change == "price":
        adapter.grant = replace(adapter.grant, quote_revision="new")
    else:
        adapter.grant = None
    response = send(client)
    assert response.status_code == (409 if change == "price" else 403)
    result = {"id": call["id"], "data": {"matches": [], "degraded": False}}
    assert send(client, action="submit", results=[result]).status_code == response.status_code
    assert "calls" not in response.text and wire.posts == posts
    with get_session(service.database_url) as db:
        assert db.scalar(select(ProviderBudgetClaim)) is None


@pytest.mark.parametrize("period", ["day", "month"])
def test_existing_reservations(host, period):
    service, client, _, wire = host
    with get_session(service.database_url) as db:
        for kind, start, end in ProviderBudgetService._periods(datetime.now(UTC)):
            if period != kind:
                continue
            key = ProviderBudgetService._scope_key(
                provider_id=ACCOUNT, account_class="paid", period_kind=kind, period_start=start
            )
            db.add(
                ProviderBudgetCounter(
                    scope_key=key,
                    provider_id=ACCOUNT,
                    account_class="paid",
                    period_kind=kind,
                    period_start_at=start,
                    period_end_at=end,
                    unit="CNY",
                    reserved_cost=0.9 if kind == "day" else 1.9,
                )
            )
        db.commit()
    assert send(client, **START).status_code == 403
    assert wire.created == 0


def test_explicit_zero_and_terminal_receipt(host):
    service, client, adapter, wire = host
    adapter.grant = replace(adapter.grant, task_cny=0)
    assert send(client, **START).status_code == 200
    for result in (SEARCH, READ):
        (call,) = send(client).json()["data"]["calls"]
        assert call["id"] == result["id"]
        if result is SEARCH:
            result = bound_search(client, call, result)
        for _ in range(2):
            assert send(client, action="submit", results=[result]).status_code == 200
    final = send(client).json()["data"]
    assert final["status"] == "succeeded"
    service.save_connection(dict(DRAFT, enabled=False), operation="update")
    assert send(client).json()["data"] == final
    assert wire.created == 1 and wire.posts == [
        "user.message",
        "user.custom_tool_result",
        "user.custom_tool_result",
    ]


def test_no_production_admission_or_catalog(host):
    service, *_ = host
    with pytest.raises(ProviderConnectionAdminError):
        service.preview_catalog(DRAFT)
    service.settings = service.settings.model_copy(update={"environment": "production"})
    with pytest.raises(ProviderConnectionAdminError):
        service.save_connection(DRAFT, operation="update")


@pytest.fixture
def metered(host):
    service, client, adapter, wire = host
    service.settings.environment = "test"
    adapter.grant = replace(adapter.grant, rehearsal_credits=20, task_cny=1)
    return host


@pytest.mark.parametrize(
    "case",
    ["approved", "no_review", "wrong", "truncated", "timeout", "retry", "lost", "unconfirmed"],
)
def test_settlement(metered, case, monkeypatch):
    from datetime import timedelta
    from hashlib import sha256

    from app.core.models import CreditLedgerEntry, ProviderCallRecord, RunRecord
    from app.domain.runtime.managed_settlement import reconcile

    service, client, adapter, wire = metered
    assert send(client, **START).status_code == 200
    with get_session(service.database_url) as db:
        rid = db.scalars(select(RunRecord)).one().run_id
        assert len(db.scalars(select(ProviderBudgetClaim)).all()) == 2
    if case == "timeout":

        class Future(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.now(tz) + timedelta(seconds=121)

        monkeypatch.setattr("app.domain.runtime.managed_agent.datetime", Future)
    elif case in {"retry", "unconfirmed"}:
        if case == "unconfirmed":

            def lost_interrupt():
                raise TimeoutError

            monkeypatch.setattr(adapter, "interrupt", lost_interrupt)
        wire.events.append(
            dict(id="limited", type="session.error", retry_status={"type": "retrying"})
        )
    else:
        for result in (SEARCH, READ):
            (call,) = send(client).json()["data"]["calls"]
            if result is SEARCH:
                result = bound_search(client, call, result)
            if case == "lost":
                wire.lose_receipt = True
            if case == "truncated" and result is READ:
                result = dict(
                    id="evt_read", data={"articles": [dict(id=12, text="节选", truncated=True)]}
                )
            assert send(client, action="submit", results=[result]).status_code == 200
            if case == "lost":
                break
    final = send(client).json()["data"]
    assert send(client).json()["data"] == final
    failed = case in {"timeout", "retry", "lost", "unconfirmed"}
    assert final["status"] == ("failed" if failed else "succeeded")
    if case == "unconfirmed":
        assert final["code"] == "interrupt_unconfirmed"
    else:
        assert wire.posts.count("user.interrupt") == int(failed)
    digest = sha256(final.get("answer", "").encode()).hexdigest()
    actual = None if failed and case != "retry" else 0.15
    reconcile(service.settings, rid, actual_cny=actual)
    with get_session(service.database_url) as db:
        assert db.scalar(select(CreditLedgerEntry)) is None
    for _ in range(2):
        reconcile(
            service.settings,
            rid,
            actual_cny=actual,
            accepted_answer_sha256=None
            if case == "no_review"
            else "wrong"
            if case == "wrong"
            else digest,
        )
    with get_session(service.database_url) as db:
        assert db.scalars(select(CreditLedgerEntry.ai_credit_delta)).all() == (
            [-20] if case == "approved" else []
        )
        assert db.scalars(select(ProviderBudgetClaim.actual_cost)).all() == [actual, actual]
        assert (
            db.scalars(select(ProviderBudgetCounter.reserved_cost)).all()
            == [1 if actual is None else 0.15] * 2
        )
        assert len(db.scalars(select(ProviderCallRecord)).all()) == 1
    with pytest.raises(ValueError, match="Conflicting"):
        reconcile(service.settings, rid, actual_cny=0.01)


def test_concurrent_admission(metered):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    service, client, adapter, wire = metered
    other = ZhipuWire()
    second = other.adapter()
    second.grant = replace(adapter.grant, tested_scope=second.session_scope)
    barrier = Barrier(2)

    def start(c, letter):
        barrier.wait(timeout=10)
        return send(c, task_id=letter * 32, **START).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(start, client, "a")
        b = pool.submit(start, configured(client, second), "b")
        assert sorted([a.result(), b.result()]) == [200, 403]
    assert wire.created + other.created == 1
    with get_session(service.database_url) as db:
        assert db.scalars(select(ProviderBudgetCounter.reserved_cost)).all() == [1, 1]
        assert len(db.scalars(select(ProviderBudgetClaim)).all()) == 2


def test_rehearsal_denied_in_development(host):
    _, client, adapter, wire = host
    adapter.grant = replace(adapter.grant, rehearsal_credits=20)
    assert send(client, **START).status_code == 403
    assert not wire.created


def test_scope_from_tool_receipts_not_answer(host):
    _, client, _, wire = host
    assert send(client, **START).status_code == 200
    titles = [{"id": i, "title": f"候选{i}"} for i in range(1, 6)]
    excerpts = [{"id": i, "text": f"节选{i}", "truncated": True} for i in (1, 3, 5)]
    for data in ({"matches": titles, "degraded": True}, {"articles": excerpts}):
        if "articles" in data:
            wire.events[-2]["input"]["ids"] = [1, 3, 5]
        (call,) = send(client).json()["data"]["calls"]
        result = {"id": call["id"], "data": data}
        if "matches" in data:
            result = bound_search(client, call, result)
        assert send(client, action="submit", results=[result]).status_code == 200
    wire.events[-2]["content"][0]["text"] = "已读完 #2、#4 正文。"
    final = send(client).json()["data"]
    assert final["answer"].split("\n\n")[0] == (
        "本次范围：检索返回 5 个候选（重排降级）；"
        "#1 正文节选、#3 正文节选、#5 正文节选。不代表全站。"
    )
    assert send(client).json()["data"] == final


def test_replacement_client_cannot_inherit_pending_trial(host, monkeypatch):
    _, client, adapter, wire = host
    assert send(client, **START).status_code == 200
    (call,) = send(client).json()["data"]["calls"]
    result = bound_search(client, call, SEARCH)
    assert send(client, action="submit", results=[result]).status_code == 200
    fresh = wire.adapter()
    fresh.grant = adapter.grant
    replacement = configured(client, fresh)
    assert send(replacement).status_code == 403
    # A separately authorized instance still does not own the original run.
    fresh.grant = replace(adapter.grant, tested_scope=fresh.session_scope)
    assert send(replacement).status_code == 409
    assert send(client).json()["data"]["calls"][0]["id"] == READ["id"]
    assert wire.created == 1
    assert wire.posts == ["user.message", "user.custom_tool_result"]

    from datetime import timedelta

    class Future(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(seconds=121)

    monkeypatch.setattr("app.domain.runtime.managed_agent.datetime", Future)
    valid = fresh.grant
    fresh.grant = replace(valid, quote_revision="other")
    assert send(replacement).status_code == 409
    fresh.grant = valid
    assert send(replacement, actor="c" * 64).status_code == 404
    assert send(replacement, **START).status_code == 409
    assert send(replacement, action="submit", results=[READ]).status_code == 409
    final = send(replacement).json()["data"]
    assert final == {"task_id": "a" * 32, "status": "failed", "code": "interrupt_unconfirmed"}
    assert send(client).json()["data"] == final
    assert wire.created == 1 and wire.posts == ["user.message", "user.custom_tool_result"]


@pytest.mark.parametrize("case", ["ok", "revoked", "cancelled", "truncated", "lost"])
def test_signed_success_fee_does_not_wait_for_supplier_cost(metered, case):
    from hashlib import sha256

    from app.core.models import CreditLedgerEntry, RunRecord
    from app.domain.runtime.managed_settlement import reconcile

    service, client, adapter, wire = metered
    adapter.grant = replace(adapter.grant, signed_delivery=True, rehearsal_credits=3)
    assert send(client, **START).status_code == 200
    bad = dict(action="delivered", answer_sha256="0" * 64)
    assert send(client, **bad).status_code == 409
    for item in (SEARCH, READ):
        (call,) = send(client).json()["data"]["calls"]
        if item is SEARCH:
            item = bound_search(client, call, item)
        elif case == "truncated":
            item = dict(
                id="evt_read", data={"articles": [dict(id=12, text="节选", truncated=True)]}
            )
        elif case == "lost":
            wire.lose_receipt = True
        assert send(client, action="submit", results=[item]).status_code == 200
    final = send(client).json()["data"]
    if case in ("truncated", "lost"):
        assert "receipt_required" not in final
        assert send(client, **bad).status_code == 409
        with get_session(service.database_url) as db:
            assert db.scalar(select(CreditLedgerEntry)) is None
        return
    assert final["receipt_required"] is True
    digest = sha256(final["answer"].encode()).hexdigest()
    ack = dict(action="delivered", answer_sha256=digest)
    assert send(client, **bad).status_code == 409
    assert send(client, **ack, actor="c" * 64).status_code == 404
    assert send(client, **ack, credits=1).status_code == 400
    with get_session(service.database_url) as db:
        assert db.scalar(select(CreditLedgerEntry)) is None
        parent = db.scalars(select(RunRecord).filter_by(execution_kind="managed_agent")).one()
        rid = parent.run_id
    if case in ("revoked", "cancelled"):
        if case == "revoked":
            service.save_connection(dict(DRAFT, enabled=False), operation="update")
        else:
            with get_session(service.database_url) as db:
                db.get(RunRecord, rid).cancel_requested_at = datetime.now(UTC)
                db.commit()
        assert send(client, **ack).status_code == (403 if case == "revoked" else 404)
        reconcile(service.settings, rid, actual_cny=None, accepted_answer_sha256=digest)
        with get_session(service.database_url) as db:
            assert db.scalar(select(CreditLedgerEntry)) is None
        return
    for _ in range(2):
        assert send(client, **ack).json()["data"] == {"task_id": "a" * 32, "status": "succeeded"}
    assert send(client, **bad).status_code == 409
    assert "receipt_required" not in send(client).json()["data"]
    with get_session(service.database_url) as db:
        fee = db.scalars(select(CreditLedgerEntry)).one()
        assert fee.run_id == rid and fee.ai_credit_delta == -3
    reconcile(service.settings, rid, actual_cny=None, accepted_answer_sha256=digest)
    with get_session(service.database_url) as db:
        assert db.scalars(select(CreditLedgerEntry)).one().ai_credit_delta == -3
        assert db.scalars(select(ProviderBudgetClaim.actual_cost)).all() == [None, None]
    assert wire.posts == ["user.message", "user.custom_tool_result", "user.custom_tool_result"]
