"""Portal registration through refund, without contacting providers or gateways."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.adapters.repositories.commercial_repository import CommercialRepository
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.db import get_session
from app.core.models import AccountSubscription, CreditLedgerEntry, FirstConnectionBonus
from app.domain.commercial.credits import AI_CREDIT_RATE_VERSION
from app.domain.commercial.errors import CommercialConflictError, CommercialPermissionError
from app.domain.commercial.service import CommercialService
from app.domain.runtime.errors import RuntimeQuotaExceededError
from tests.api import test_portal_routes as portal
from tests.domain.test_native_call_metering import COMMAND
from tests.domain.test_payment_service import _audit
from tests.domain.test_provider_budget_postgres import disposable_pg_schema as disposable_pg_schema
from tests.domain.test_runtime_provider_execution import create_run


def register(client: TestClient, email: str) -> str:
    request = portal._request_portal_registration_code(
        client,
        email=email,
        headers={"x-npcink-debug-portal-link": "1"},
    )
    portal._verify_portal_registration_code(client, email=email, code=str(request["code"]))
    return str(portal._ACCESS_BY_EMAIL[email]["account_id"])


@pytest.mark.parametrize("backend", ["sqlite", "postgresql"])
@pytest.mark.parametrize("after_payment", ["retry", "refund"])
def test_registered_free_account_credit_lifecycle(
    tmp_path: Path,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    backend: str,
    after_payment: str,
) -> None:
    if backend == "postgresql":
        url = request.getfixturevalue("disposable_pg_schema")
        monkeypatch.setattr(portal, "_sqlite_url", lambda _: url)
    db, client = portal._build_client(
        tmp_path, settings_overrides={"first_connection_bonus_budget": 500}
    )
    service = CommercialService(db, settings=client.app.state.services.settings)
    account = register(client, "lifecycle@example.com")

    def check(package: float, bonus: float, paid: float) -> None:
        credits = service.get_portal_account_quota_summary(account)["ai_credits"]
        assert credits["package_remaining"] == package
        assert credits["bonus_remaining"] == bonus
        assert credits["paid_remaining"] == paid
        assert credits["total_remaining"] == round(package + bonus + paid, 6)

    check(300, 0, 0)
    _, connection = portal._connect_wordpress_addon(
        client,
        account_id=account,
        site_url="https://lifecycle.example.com",
        site_name="Lifecycle",
        state="lifecycle-addon-state",
        idempotency_key="connect-lifecycle",
    )
    assert connection["activation_state"] == "active"
    check(300, 500, 0)

    def meter_text(run_id: str, amount: float) -> None:
        with get_session(db) as session:
            sub = session.scalars(
                select(AccountSubscription).where(
                    AccountSubscription.account_id == account,
                )
            ).one()
            repo = RuntimeRepository(session)
            run = create_run(repo, run_id=run_id, site_id=str(connection["site_id"]))
            run.account_id, run.subscription_id = account, sub.subscription_id
            run.plan_version_id = sub.plan_version_id
            service.record_run_acceptance(session=session, run=run)
            # Synthetic verified cost at the meter boundary; no external dispatch.
            ledger = CommercialRepository(session)
            event, inserted = ledger.record_usage_meter_event(
                account_id=account, site_id=run.site_id, subscription_id=sub.subscription_id,
                plan_version_id=run.plan_version_id, run_id=run_id, provider_call_id=None,
                event_kind="provider_call", meter_key="cost_cny", quantity=amount,
                ability_family=run.ability_family, channel=run.channel, execution_kind="text",
                execution_tier=run.execution_tier, data_classification=run.data_classification,
                currency="CNY", dedupe_key=f"fixture:{run_id}",
                payload_json={"billable_rate_version": AI_CREDIT_RATE_VERSION},
            )
            assert inserted
            service._record_credit_for_usage_meter_event(repository=ledger, event=event)
            repo.mark_run_succeeded(
                run,
                result_json={},
                provider_id=COMMAND.provider_id,
                model_id=COMMAND.model_id,
                instance_id=COMMAND.instance_id,
                fallback_used=False,
            )
            session.commit()

    # Match the purchase dialog example, then cross the package/bonus boundary.
    meter_text("title-example", 0.0024)
    check(299.68, 500, 0)
    meter_text("credit-lifecycle", 2.31)
    check(0, 499.38, 0)

    def authorize_title(attempt: str) -> None:
        with get_session(db) as session:
            service.authorize_runtime_request(
                session=session,
                site_id=connection["site_id"],
                ability_family="text",
                channel="openapi",
                execution_kind="text",
                execution_tier="cloud",
                data_classification="internal",
                idempotency_key=attempt,
                estimated_ai_credits=1.0,
            )

    # The remaining 0.18 credits cannot pass the 1-credit text admission gate.
    meter_text("consume-bonus", 3.84)
    check(0, 0.18, 0)
    with pytest.raises(RuntimeQuotaExceededError) as denied:
        authorize_title("before-purchase")
    assert denied.value.error_code == "commercial.quota_exceeded"
    check(0, 0.18, 0)
    # Addon exchange does not silently select a billing site in the browser session.
    unscoped = client.post(
        "/portal/v1/account/credit-orders",
        json={"ai_credits": 137},
        headers={"Idempotency-Key": "unscoped-purchase"},
    )
    assert unscoped.status_code == 409 and "portal.site_selection_required" in unscoped.text
    selected = client.post("/portal/v1/session/site", json={"site_id": connection["site_id"]})
    assert selected.status_code == 200
    assert "manage_billing" in selected.json()["data"]["selected_context"]["allowed_actions"]
    response = client.post(
        "/portal/v1/account/credit-orders",
        json={"ai_credits": 137},
        headers={"Idempotency-Key": "lifecycle-purchase"},
    )
    assert response.status_code == 200, (
        response.json().get("code"),
        response.json().get("message"),
    )
    order = response.json()["data"]["order"]
    assert order["amount"] == 1.37 and order["currency"] == "CNY"
    check(0, 0.18, 0)
    with pytest.raises(RuntimeQuotaExceededError):
        authorize_title("payment-pending")
    for _ in range(2):
        service.mark_payment_order_paid(
            order_id=order["order_id"],
            provider_event_id="paid-137",
            amount=1.37,
            audit_context=_audit("lifecycle-paid"),
        )
        check(0, 0.18, 137)
    if after_payment == "retry":
        authorize_title("after-purchase")
        meter_text("title-retry", 0.0024)
        check(0, 0, 136.86)
        with pytest.raises(CommercialConflictError) as consumed:
            service.request_payment_refund(
                order_id=order["order_id"], amount=1.37, reason="fixture",
                audit_context=_audit("consumed-refund"),
            )
        assert consumed.value.error_code == "service.credit_refund_credits_consumed"
        check(0, 0, 136.86)
        return

    refund = service.request_payment_refund(
        order_id=order["order_id"],
        amount=1.37,
        reason="fixture",
        audit_context=_audit("refund-137"),
    )
    check(0, 0.18, 0)
    for _ in range(2):
        service.mark_payment_refund_succeeded(
            refund_id=refund["refund_id"],
            provider_event_id="refund-success-137",
            provider_refund_no="refund-fixture-137",
            audit_context=_audit("confirm-137"),
        )
        check(0, 0.18, 0)
    with get_session(db) as session:
        assert sorted(
            session.scalars(
                select(CreditLedgerEntry.ai_credit_delta).where(
                    CreditLedgerEntry.account_id == account,
                    CreditLedgerEntry.source_type.in_(
                        ["first_connection_bonus", "credit_purchase", "credit_refund"]
                    ),
                )
            )
        ) == [-137, 137, 500]


def test_concurrent_exchanges_last_bonus(
    disposable_pg_schema: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(portal, "_sqlite_url", lambda _: disposable_pg_schema)
    db, client = portal._build_client(
        tmp_path, settings_overrides={"first_connection_bonus_budget": 500}
    )
    service = CommercialService(db, settings=client.app.state.services.settings)
    pending = {}
    for index in range(2):
        client.cookies.clear()
        account = register(client, f"race{index}@example.com")
        site = f"https://race{index}.example.com"
        state = f"last-connection-bonus-{index}"
        response = client.post(
            "/portal/v1/addon-connections",
            json={
                "account_id": account,
                "site_url": site,
                "site_name": state,
                "state": state,
                "return_url": (
                    f"{site}/wp-admin/admin-post.php"
                    f"?action=npcink_cloud_addon_complete_auth&state={state}"
                ),
            },
            headers={"Idempotency-Key": state},
        )
        assert response.status_code == 200
        query = urlsplit(response.json()["data"]["redirect_url"]).query
        pending[account] = (parse_qs(query)["code"][0], state)
    # Fail after the reward row is flushed. The code and the last slot must remain usable.
    first = next(iter(pending))
    code, state = pending[first]
    write = CommercialRepository.record_credit_ledger_entry

    def fail_bonus(repo, **kwargs):
        if kwargs["source_type"] == "first_connection_bonus":
            raise RuntimeError("simulated ledger failure")
        return write(repo, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(CommercialRepository, "record_credit_ledger_entry", fail_bonus)
        with pytest.raises(RuntimeError, match="simulated ledger failure"):
            service.consume_wordpress_addon_connection(code=code, addon_state=state)
    with get_session(db) as session:
        assert session.scalar(select(FirstConnectionBonus)) is None
    assert service.get_portal_account_quota_summary(first)["ai_credits"]["total_remaining"] == 300

    barrier = Barrier(2, timeout=10)
    reserve = CommercialRepository.reserve_first_connection_bonus

    def simultaneous(repo, **kwargs):
        barrier.wait()
        return reserve(repo, **kwargs)

    monkeypatch.setattr(CommercialRepository, "reserve_first_connection_bonus", simultaneous)

    start = Barrier(3, timeout=10)

    def exchange(account: str) -> str:
        code, state = pending[account]
        start.wait()
        try:
            result = service.consume_wordpress_addon_connection(code=code, addon_state=state)
        except CommercialPermissionError as error:
            assert account == first
            assert error.error_code == "service.wordpress_addon_connection_code_invalid"
            return "replay"
        return str(result["activation_state"])

    with ThreadPoolExecutor(max_workers=3) as pool:
        outcomes = list(pool.map(exchange, [*pending, first]))
    assert sorted(outcomes) == ["active", "active", "replay"]
    with get_session(db) as session:
        winner = session.scalars(select(FirstConnectionBonus)).one()
        grant = session.scalars(
            select(CreditLedgerEntry).where(
                CreditLedgerEntry.source_type == "first_connection_bonus",
            )
        ).one()
        assert grant.account_id == winner.account_id in pending
        assert grant.ai_credit_delta == winner.remaining == 500
    assert sorted(
        service.get_portal_account_quota_summary(a)["ai_credits"]["total_remaining"]
        for a in pending
    ) == [300, 800]


@pytest.mark.parametrize(
    "mode", ["ready", "absent", "wrong_provider", "disabled", "test", "legacy", "sql"]
)
def test_addon_exchange_creates_only_authorized_empty_index(tmp_path, mode):
    from app.adapters.repositories.commercial_site_queries import CommercialSiteQueries
    from app.core.models import ProviderConnection, ServiceSetting, Site, SiteApiKey
    from app.domain.site_knowledge.article_embedding import (
        NEW_ARTICLE_POLICY,
        _configured_reader,
        account_revision,
        reader_key,
    )
    from app.domain.site_knowledge.native_media import NEW_MEDIA_POLICY, media_index_id
    from app.domain.site_knowledge.vector_profile_contract import VL_PROBE_REVISION

    db, client = portal._build_client(tmp_path)
    account = register(client, "binding@example.com")
    settings = client.app.state.services.settings
    settings.site_knowledge_vector_backend = "postgres_json" if mode == "sql" else "zilliz_cloud"
    if mode != "test":
        settings.environment = "production"
        settings.browser_origin_allowlist = "https://cloud.example.com"
        client.headers.update({"origin": "https://cloud.example.com"})
    with get_session(db) as session:
        provider = ProviderConnection(
            connection_id="siliconflow", provider_type="siliconflow", display_name="shared",
            enabled=True, status="ready", source_role="execution_source",
            base_url="https://api.siliconflow.cn/v1", secret_ciphertext="fixture",
            config_json={"kind": "siliconflow", "provider_id": "siliconflow"},
        )
        session.add(provider)
        session.flush()
        if mode != "absent":
            session.add(ServiceSetting(
                setting_id=NEW_ARTICLE_POLICY, setting_kind=NEW_ARTICLE_POLICY,
                status="ready", enabled=mode != "disabled",
                config_json=dict(
                    deployment="production", incremental=True,
                    retrieval="postgres_json" if mode == "legacy" else "milvus",
                    account_revision=("wrong" if mode == "wrong_provider"
                                      else account_revision(provider)),
                    probe_revision=VL_PROBE_REVISION, price_revision="fixture", price_input=0.7,
                ),
            ))
            session.add(ServiceSetting(
                setting_id=NEW_MEDIA_POLICY, setting_kind=NEW_MEDIA_POLICY,
                status="ready", enabled=mode != "disabled",
                config_json=dict(
                    deployment="production", incremental=True,
                    retrieval="postgres_json" if mode == "legacy" else "milvus",
                    account_revision=("wrong" if mode == "wrong_provider"
                                      else account_revision(provider)),
                    probe="vl8b-pixels-4096.v1", revision="fixture", image_price=1, query_price=1,
                ),
            ))
        session.commit()

    def connect(seq):
        _, connection = portal._connect_wordpress_addon(
            client, account_id=account, site_url="https://binding.example.com",
            site_name="Binding", state=f"binding-addon-state-{seq}",
            idempotency_key=f"connect-binding-{seq}",
        )
        assert connection["activation_state"] == "active"
        return connection["site_id"]

    site_id = connect(1)
    with get_session(db) as session:
        reader = _configured_reader(session, site_id)
        assert CommercialSiteQueries(session).count_sites_by_account(
            account_ids=[account], statuses=["active"]
        ) == {account: 1}
        media = media_index_id(site_id)
        grant = session.get(ServiceSetting, media)
        if mode != "ready":
            assert grant is None and session.get(Site, media) is None
            assert reader is None
            return
        assert grant and grant.config_json["items"] == {} and not grant.config_json["native_search"]
        generation = grant.config_json["generation"]
        assert session.get(Site, media).account_id == account
        assert not session.scalar(select(SiteApiKey).where(SiteApiKey.site_id == media))
        grant.enabled = False
        assert reader and reader.owns_index(session, site_id) and reader.quote(session, site_id)
        assert not reader.native_search and reader.incremental
        index = reader.read_index
        assert not session.scalar(select(SiteApiKey).where(SiteApiKey.site_id == index))
        session.get(ServiceSetting, NEW_ARTICLE_POLICY).enabled = False
        session.commit()
        paused = _configured_reader(session, site_id)
        assert paused.owns_index(session, site_id) and paused.quote(session, site_id) is None
        session.get(ServiceSetting, reader_key(site_id)).enabled = False
        session.get(ServiceSetting, NEW_ARTICLE_POLICY).enabled = True
        session.commit()
    assert connect(2) == site_id
    with get_session(db) as session:
        assert not session.get(ServiceSetting, reader_key(site_id)).enabled
        ids = session.scalars(select(Site.site_id).where(Site.account_id == account))
        assert set(ids) == {index, site_id, media}
        grant = session.get(ServiceSetting, media)
        assert not grant.enabled and grant.config_json["generation"] == generation
