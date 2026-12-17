from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.adapters.repositories.commercial_repository import CommercialRepository
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.db import dispose_engine, get_session, init_schema
from app.core.models import (
    SITE_STATUS_ACTIVE,
    SITE_STATUS_ARCHIVED,
    SITE_STATUS_PROVISIONING,
    AccountEntitlementSnapshot,
    AccountSubscription,
    CreditLedgerEntry,
    PaidCreditGrant,
    ServiceSetting,
    Site,
    UsageMeterEvent,
)
from app.domain.commercial.errors import CommercialPermissionError
from app.domain.commercial.service import CommercialService
from app.domain.runtime.errors import RuntimeQuotaExceededError
from tests.conftest import seed_site_auth


def _sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'commercial-runtime-defaults.sqlite3'}"


def _record_existing_credit_usage(
    database_url: str,
    *,
    site_id: str,
    credits: float,
) -> None:
    with get_session(database_url) as session:
        repository = CommercialRepository(session)
        subscription = session.scalar(select(AccountSubscription))
        assert subscription is not None
        repository.record_credit_ledger_entry(
            account_id=subscription.account_id,
            site_id=site_id,
            subscription_id=subscription.subscription_id,
            plan_version_id=subscription.plan_version_id,
            run_id=f"run_{site_id}_existing_usage",
            provider_call_id=None,
            source_type="runs",
            source_id=f"{site_id}_existing_usage",
            ai_credit_delta=-credits,
            quantity=credits,
            unit="ai_credits",
            rate=1,
            rate_unit="ai_credits",
            rate_version="ai-credit-ledger-v2",
            idempotency_key=f"{site_id}-existing-usage",
        )
        session.commit()


def test_authorize_runtime_request_uses_free_ai_credit_package_defaults(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    seed_site_auth(
        database_url,
        site_id="site_alpha",
        scopes=["runtime:execute", "runtime:read", "runtime:resolve"],
    )

    service = CommercialService(database_url)
    with get_session(database_url) as session:
        decision = service.authorize_runtime_request(
            session=session,
            site_id="site_alpha",
            ability_family="workflow",
            channel="openapi",
            execution_kind="text",
            execution_tier="cloud",
            data_classification="internal",
            trace_id="trace-commercial-defaults-001",
            idempotency_key="idem-commercial-defaults-001",
            request_kind="resolve",
        )
        session.commit()

    assert decision["budgets"] == {
        "max_ai_credits_per_period": 300.0,
        "max_runs_per_period": 0.0,
        "max_tokens_per_period": 0.0,
        "max_cost_cny_per_period": 0.0,
    }
    assert decision["concurrency"] == {
        "max_active_runs": 1,
    }

    dispose_engine(database_url)


def test_authorize_runtime_request_allows_cloud_managed_knowledge_family(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    seed_site_auth(
        database_url,
        site_id="site_alpha",
        scopes=["runtime:execute", "runtime:read", "runtime:resolve"],
    )

    service = CommercialService(database_url)
    with get_session(database_url) as session:
        decision = service.authorize_runtime_request(
            session=session,
            site_id="site_alpha",
            ability_family="knowledge",
            channel="openapi",
            execution_kind="embedding",
            execution_tier="cloud",
            data_classification="public_site_content",
            trace_id="trace-commercial-knowledge-001",
            idempotency_key="idem-commercial-knowledge-001",
            request_kind="resolve",
        )
        session.commit()

    assert decision["decision_code"] == "commercial.allowed"
    assert decision["entitlements"]["ability_families"] == ["*"]

    dispose_engine(database_url)


def test_provider_call_usage_records_cache_token_breakdown(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    seed_site_auth(
        database_url,
        site_id="site_cache_metering",
        scopes=["runtime:execute", "runtime:read", "runtime:resolve"],
    )
    service = CommercialService(database_url)

    with get_session(database_url) as session:
        session.add(
            ServiceSetting(
                setting_id="commercial_accounting_fx",
                setting_kind="commercial",
                enabled=True,
                config_json={
                    "usd_cny_rate": "7.100000",
                    "effective_at": "2026-07-01T00:00:00+00:00",
                    "source": "test-approved",
                    "note": "",
                    "rate_version": "usd-cny-20260701T000000Z-7_100000",
                },
                secret_ciphertext_json={},
                status="ready",
                last_tested_at=None,
                last_error_code="",
                last_error_message="",
                metadata_json={},
            )
        )
        session.flush()
        subscription = session.scalar(select(AccountSubscription))
        assert subscription is not None
        runtime_repository = RuntimeRepository(session)
        run = runtime_repository.create_run(
            run_id="run_cache_metering",
            site_id="site_cache_metering",
            account_id=subscription.account_id,
            subscription_id=subscription.subscription_id,
            plan_version_id=subscription.plan_version_id,
            ability_name="test/cache-metering",
            ability_family="text",
            skill_id="",
            workflow_id="",
            contract_version="v1",
            channel="openapi",
            execution_kind="text",
            execution_tier="cloud",
            execution_pattern="inline",
            data_classification="internal",
            profile_id="text.balanced",
            canonical_run_id=None,
            status="running",
            idempotency_key="run-cache-metering",
            request_fingerprint="fingerprint-cache-metering",
            trace_id="trace-cache-metering",
            input_json={},
            execution_input_ciphertext=None,
            policy_json={},
        )
        provider_call = runtime_repository.record_provider_call(
            run_id=run.run_id,
            provider_id="openai",
            model_id="gpt-4.1-mini",
            instance_id="openai-global",
            region="global",
            latency_ms=25,
            tokens_in=1000,
            tokens_out=50,
            cost=0.004,
            retry_count=0,
            fallback_used=False,
        )
        service.record_provider_call_usage(
            session=session,
            run=run,
            provider_call=provider_call,
            usage_context={
                "input_tokens_uncached": 100,
                "cache_read_tokens": 800,
                "cache_write_tokens": 100,
                "cache_hit_ratio": 0.8,
                "cost_estimate_mode": "cache_rates",
            },
        )
        events = list(
            session.scalars(
                select(UsageMeterEvent).where(
                    UsageMeterEvent.run_id == run.run_id
                )
            )
        )
        quantities = {event.meter_key: event.quantity for event in events}
        provider_event = next(
            event for event in events if event.meter_key == "provider_calls"
        )
        provider_payload = dict(provider_event.payload_json or {})
        cost_usd_event = next(event for event in events if event.meter_key == "cost")
        cost_cny_event = next(event for event in events if event.meter_key == "cost_cny")
        accounting_costs = service._aggregate_accounting_costs(events)
        credit_source_types = set(
            session.scalars(
                select(CreditLedgerEntry.source_type).where(
                    CreditLedgerEntry.run_id == run.run_id
                )
            )
        )
        session.commit()

    assert quantities == {
        "provider_calls": 1.0,
        "tokens_in": 1000.0,
        "tokens_out": 50.0,
        "tokens_total": 1050.0,
        "cost": 0.004,
        "cost_cny": 0.0284,
        "input_tokens_uncached": 100.0,
        "cache_read_tokens": 800.0,
        "cache_write_tokens": 100.0,
    }
    assert provider_payload["cache_hit_ratio"] == 0.8
    assert provider_payload["cost_estimate_mode"] == "cache_rates"
    assert cost_usd_event.currency == "USD"
    assert cost_cny_event.currency == "CNY"
    assert cost_usd_event.payload_json["accounting_fx"]["rate_version"] == (
        "usd-cny-20260701T000000Z-7_100000"
    )
    assert cost_cny_event.payload_json["cost_usd"] == 0.004
    assert cost_cny_event.payload_json["cost_cny"] == 0.0284
    assert accounting_costs == {
        "cost_usd": 0.004,
        "cost_cny": 0.0284,
        "cost_cny_snapshot_missing_count": 0.0,
        "cost_cny_known_count": 1,
        "cost_cny_unknown_count": 0,
    }
    assert credit_source_types == {"tokens_total"}
    dispose_engine(database_url)


def test_accounting_cost_aggregation_does_not_reprice_missing_cny_snapshots(
    tmp_path: Path,
) -> None:
    service = CommercialService(_sqlite_url(tmp_path))

    totals = service._aggregate_accounting_costs(
        [
            UsageMeterEvent(
                meter_key="cost",
                provider_call_id=101,
                quantity=1.25,
            ),
            UsageMeterEvent(
                meter_key="cost_cny",
                provider_call_id=101,
                quantity=8.75,
            ),
            UsageMeterEvent(
                meter_key="cost",
                provider_call_id=102,
                quantity=2.0,
            ),
            UsageMeterEvent(
                meter_key="cost",
                provider_call_id=None,
                quantity=0.5,
            ),
        ]
    )

    assert totals == {
        "cost_usd": 3.75,
        "cost_cny": 8.75,
        "cost_cny_snapshot_missing_count": 2.0,
        "cost_cny_known_count": 1,
        "cost_cny_unknown_count": 2,
    }
    assert "legacy_cost_usd_converted" not in totals


def test_authorize_runtime_request_adds_active_paid_grants_to_package_headroom(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    seed_site_auth(
        database_url,
        site_id="site_paid_credits",
        scopes=["runtime:execute", "runtime:read", "runtime:resolve"],
    )
    now = datetime(2026, 7, 11, tzinfo=UTC)
    with get_session(database_url) as session:
        repository = CommercialRepository(session)
        subscription = session.scalar(select(AccountSubscription))
        assert subscription is not None
        period_start = subscription.current_period_start_at or now
        if period_start.tzinfo is None:
            period_start = period_start.replace(tzinfo=UTC)
        now = service_now = period_start + timedelta(hours=1)
        repository.create_payment_order(
            order_id="pay_runtime_paid_grant",
            account_id=subscription.account_id,
            site_id="site_paid_credits",
            subscription_id=subscription.subscription_id,
            plan_id=subscription.plan_id,
            plan_version_id=subscription.plan_version_id,
            provider="manual",
            external_order_no="pay_runtime_paid_grant",
            status="paid",
            amount=99.0,
            currency="CNY",
            subject="Paid-credit runtime fixture",
            checkout_url=None,
            refund_window_end_at=None,
            idempotency_key="pay-runtime-paid-grant",
            metadata_json={"purchase_kind": "credit_pack"},
        )
        repository.upsert_paid_credit_grant(
            account_id=subscription.account_id,
            payment_order_id="pay_runtime_paid_grant",
            original_ai_credits=10_000,
            expires_at=now + timedelta(days=365),
        )
        repository.record_credit_ledger_entry(
            account_id=subscription.account_id,
            site_id="site_paid_credits",
            subscription_id=subscription.subscription_id,
            plan_version_id=subscription.plan_version_id,
            run_id="run_base_allowance",
            provider_call_id=None,
            source_type="runs",
            source_id="base_allowance_consumed",
            ai_credit_delta=-300,
            quantity=300,
            unit="ai_credits",
            rate=1,
            rate_unit="ai_credits",
            rate_version="ai-credit-ledger-v2",
            idempotency_key="base-allowance-consumed",
            created_at=now,
        )
        session.commit()

    service = CommercialService(database_url, now_factory=lambda: service_now)
    with get_session(database_url) as session:
        decision = service.authorize_runtime_request(
            session=session,
            site_id="site_paid_credits",
            ability_family="workflow",
            channel="openapi",
            execution_kind="text",
            execution_tier="cloud",
            data_classification="internal",
            trace_id="trace-commercial-paid-credit-001",
            idempotency_key="idem-commercial-paid-credit-001",
            request_kind="execute",
            estimated_ai_credits=100,
        )
        session.commit()

    assert decision["ai_credit_budget"] == {
        "used": 300.0,
        "estimated_request": 100.0,
        "limit": 10300.0,
        "package_limit": 300.0,
        "package_remaining": 0.0,
        "paid_remaining": 10000.0,
        "paid_grant_count": 1,
        "remaining_before_request": 10000.0,
    }

    with get_session(database_url) as session:
        subscription = session.scalar(select(AccountSubscription))
        assert subscription is not None
        run = RuntimeRepository(session).create_run(
            run_id="run_paid_credit_allocation",
            site_id="site_paid_credits",
            account_id=subscription.account_id,
            subscription_id=subscription.subscription_id,
            plan_version_id=subscription.plan_version_id,
            ability_name="test/paid-credit",
            ability_family="workflow",
            skill_id="",
            workflow_id="",
            contract_version="v1",
            channel="openapi",
            execution_kind="text",
            execution_tier="cloud",
            execution_pattern="inline",
            data_classification="internal",
            profile_id="text.balanced",
            canonical_run_id=None,
            status="running",
            idempotency_key="run-paid-credit-allocation",
            request_fingerprint="fingerprint-paid-credit-allocation",
            trace_id="trace-paid-credit-allocation",
            input_json={},
            execution_input_ciphertext=None,
            policy_json={},
        )
        service.record_run_acceptance(session=session, run=run)
        grant = session.scalar(select(PaidCreditGrant))
        paid_consume = session.scalar(
            select(CreditLedgerEntry).where(
                CreditLedgerEntry.run_id == "run_paid_credit_allocation"
            )
        )
        session.commit()
    assert grant is not None
    assert grant.remaining_ai_credits == 9999.0
    assert paid_consume is not None
    assert paid_consume.metadata_json["paid_credit_consumed"] == 1.0
    dispose_engine(database_url)


def test_authorize_runtime_request_adds_operator_grants_to_package_headroom(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    seed_site_auth(
        database_url,
        site_id="site_operator_credit_grant",
        scopes=["runtime:execute", "runtime:read", "runtime:resolve"],
        budgets={"max_ai_credits_per_period": 300},
    )
    with get_session(database_url) as session:
        repository = CommercialRepository(session)
        subscription = session.scalar(select(AccountSubscription))
        assert subscription is not None
        period_start = subscription.current_period_start_at or datetime.now(UTC)
        if period_start.tzinfo is None:
            period_start = period_start.replace(tzinfo=UTC)
        service_now = period_start + timedelta(hours=1)
        repository.record_credit_ledger_entry(
            account_id=subscription.account_id,
            site_id=None,
            subscription_id=subscription.subscription_id,
            plan_version_id=subscription.plan_version_id,
            run_id=None,
            provider_call_id=None,
            event_type="grant",
            source_type="operator_credit_adjustment",
            source_id="operator-credit-grant-headroom",
            ai_credit_delta=1000,
            quantity=1000,
            unit="ai_credits",
            rate=1,
            rate_unit=None,
            rate_version="ai-credit-ledger-v2",
            idempotency_key="operator-credit-grant-headroom",
            created_at=service_now,
        )
        session.commit()

    service = CommercialService(database_url, now_factory=lambda: service_now)
    with get_session(database_url) as session:
        decision = service.authorize_runtime_request(
            session=session,
            site_id="site_operator_credit_grant",
            ability_family="workflow",
            channel="openapi",
            execution_kind="text",
            execution_tier="cloud",
            data_classification="internal",
            trace_id="trace-commercial-operator-credit-grant-001",
            idempotency_key="idem-commercial-operator-credit-grant-001",
            request_kind="execute",
            estimated_ai_credits=500,
        )
        session.commit()

    assert decision["decision_code"] == "commercial.allowed"
    assert decision["ai_credit_budget"] == {
        "used": 0.0,
        "estimated_request": 500.0,
        "limit": 1300.0,
        "package_limit": 300.0,
        "package_remaining": 1300.0,
        "paid_remaining": 0.0,
        "paid_grant_count": 0,
        "remaining_before_request": 1300.0,
    }
    dispose_engine(database_url)


def test_authorize_runtime_request_keeps_zero_credit_limit_unlimited_after_usage(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    seed_site_auth(
        database_url,
        site_id="site_unlimited_credits",
        scopes=["runtime:execute", "runtime:read", "runtime:resolve"],
        budgets={"max_ai_credits_per_period": 0},
    )
    _record_existing_credit_usage(
        database_url,
        site_id="site_unlimited_credits",
        credits=5,
    )

    service = CommercialService(database_url)
    with get_session(database_url) as session:
        decision = service.authorize_runtime_request(
            session=session,
            site_id="site_unlimited_credits",
            ability_family="text",
            channel="openapi",
            execution_kind="text",
            execution_tier="cloud",
            data_classification="internal",
            trace_id="trace-unlimited-credits-001",
            idempotency_key="idem-unlimited-credits-001",
            request_kind="execute",
            estimated_ai_credits=1,
        )
        session.commit()

    assert decision["decision_code"] == "commercial.allowed"
    assert decision["ai_credit_budget"] == {
        "used": 5.0,
        "estimated_request": 1.0,
        "limit": 0.0,
        "package_limit": 0.0,
        "package_remaining": 0.0,
        "paid_remaining": 0.0,
        "paid_grant_count": 0,
        "remaining_before_request": 0.0,
    }
    dispose_engine(database_url)


def test_zero_credit_limit_does_not_consume_paid_grants_after_acceptance(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    seed_site_auth(
        database_url,
        site_id="site_unlimited_with_paid_grant",
        scopes=["runtime:execute", "runtime:read", "runtime:resolve"],
        budgets={"max_ai_credits_per_period": 0},
    )
    with get_session(database_url) as session:
        repository = CommercialRepository(session)
        subscription = session.scalar(select(AccountSubscription))
        assert subscription is not None
        period_start = subscription.current_period_start_at or datetime.now(UTC)
        if period_start.tzinfo is None:
            period_start = period_start.replace(tzinfo=UTC)
        now = period_start + timedelta(hours=1)
        repository.create_payment_order(
            order_id="pay_unlimited_runtime_grant",
            account_id=subscription.account_id,
            site_id="site_unlimited_with_paid_grant",
            subscription_id=subscription.subscription_id,
            plan_id=subscription.plan_id,
            plan_version_id=subscription.plan_version_id,
            provider="manual",
            external_order_no="pay_unlimited_runtime_grant",
            status="paid",
            amount=10.0,
            currency="CNY",
            subject="Unlimited runtime paid-credit fixture",
            checkout_url=None,
            refund_window_end_at=None,
            idempotency_key="pay-unlimited-runtime-grant",
            metadata_json={"purchase_kind": "credit_pack"},
        )
        repository.upsert_paid_credit_grant(
            account_id=subscription.account_id,
            payment_order_id="pay_unlimited_runtime_grant",
            original_ai_credits=10,
            expires_at=now + timedelta(days=365),
        )
        run = RuntimeRepository(session).create_run(
            run_id="run_unlimited_paid_credit_allocation",
            site_id="site_unlimited_with_paid_grant",
            account_id=subscription.account_id,
            subscription_id=subscription.subscription_id,
            plan_version_id=subscription.plan_version_id,
            ability_name="test/unlimited-paid-credit",
            ability_family="workflow",
            skill_id="",
            workflow_id="",
            contract_version="v1",
            channel="openapi",
            execution_kind="text",
            execution_tier="cloud",
            execution_pattern="inline",
            data_classification="internal",
            profile_id="text.balanced",
            canonical_run_id=None,
            status="running",
            idempotency_key="run-unlimited-paid-credit-allocation",
            request_fingerprint="fingerprint-unlimited-paid-credit-allocation",
            trace_id="trace-unlimited-paid-credit-allocation",
            input_json={},
            execution_input_ciphertext=None,
            policy_json={},
        )
        service = CommercialService(database_url, now_factory=lambda: now)
        service.record_run_acceptance(session=session, run=run)
        grant = session.scalar(select(PaidCreditGrant))
        consume = session.scalar(
            select(CreditLedgerEntry).where(
                CreditLedgerEntry.run_id == "run_unlimited_paid_credit_allocation"
            )
        )
        session.commit()

    assert grant is not None
    assert grant.remaining_ai_credits == 10.0
    assert consume is not None
    assert consume.metadata_json["paid_credit_consumed"] == 0.0
    assert consume.metadata_json["package_credit_consumed"] == 1.0
    dispose_engine(database_url)


def test_authorize_runtime_request_still_rejects_exhausted_finite_credit_limit(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    seed_site_auth(
        database_url,
        site_id="site_finite_credits",
        scopes=["runtime:execute", "runtime:read", "runtime:resolve"],
        budgets={"max_ai_credits_per_period": 5},
    )
    _record_existing_credit_usage(
        database_url,
        site_id="site_finite_credits",
        credits=5,
    )

    service = CommercialService(database_url)
    with get_session(database_url) as session:
        with pytest.raises(RuntimeQuotaExceededError) as exc_info:
            service.authorize_runtime_request(
                session=session,
                site_id="site_finite_credits",
                ability_family="text",
                channel="openapi",
                execution_kind="text",
                execution_tier="cloud",
                data_classification="internal",
                trace_id="trace-finite-credits-001",
                idempotency_key="idem-finite-credits-001",
                request_kind="execute",
                estimated_ai_credits=1,
            )

    assert exc_info.value.error_code == "commercial.quota_exceeded"
    dispose_engine(database_url)


def test_site_capacity_uses_current_plan_version_site_limit(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    service = CommercialService(database_url)
    service.upsert_account(
        account_id="acct_capacity",
        name="Capacity Account",
        bind_default_free=True,
    )
    service.provision_site(
        site_id="site_first",
        account_id="acct_capacity",
        name="First Site",
    )

    with get_session(database_url) as session:
        snapshot = session.scalar(select(AccountEntitlementSnapshot))
        assert snapshot is not None
        assert snapshot.plan_version_id == "free_v1"
        assert snapshot.site_limit == 1

    service.publish_plan_version(
        plan_id="free",
        plan_version_id="free_v1",
        version_label="v1",
        metadata_json={
            "tier_id": "free",
            "package_alias": "Free",
            "plan_kind": "default_free",
            "site_limit": 3,
            "monthly_included_points": 300,
            "max_batch_items": 5,
        },
    )

    with get_session(database_url) as session:
        capacity = service._site_capacity_projection_in_session(
            repository=CommercialRepository(session),
            account_id="acct_capacity",
        )
        assert capacity["active_limit"] == 3
        assert capacity["bound_limit"] == 9

    second_site = service.provision_site(
        site_id="site_second",
        account_id="acct_capacity",
        name="Second Site",
    )

    assert second_site["site_id"] == "site_second"

    dispose_engine(database_url)


def test_site_bind_soft_limit_blocks_extra_provisioning(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    service = CommercialService(database_url)
    service.upsert_account(
        account_id="acct_bind_limit",
        name="Bind Limit Account",
        bind_default_free=True,
    )
    # Free activation site_limit is 1, so the bind soft limit is max(3, 1*3) = 3.
    for index in range(3):
        service.provision_site(
            site_id=f"site_bind_{index}",
            account_id="acct_bind_limit",
            name=f"Bound Site {index}",
        )

    with pytest.raises(CommercialPermissionError) as exc_info:
        service.provision_site(
            site_id="site_bind_3",
            account_id="acct_bind_limit",
            name="Bound Site 3",
        )
    assert exc_info.value.error_code == "service.site_bind_limit_exceeded"

    with get_session(database_url) as session:
        site = session.get(Site, "site_bind_3")
        assert site is None

    dispose_engine(database_url)


def test_activate_site_rejects_at_active_site_limit(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    service = CommercialService(database_url)
    service.upsert_account(
        account_id="acct_activate_limit",
        name="Activate Limit Account",
        bind_default_free=True,
    )
    service.provision_site(
        site_id="site_act_a",
        account_id="acct_activate_limit",
        name="Active A",
    )
    service.activate_site("site_act_a")

    service.provision_site(
        site_id="site_act_b",
        account_id="acct_activate_limit",
        name="Provisioned B",
    )
    with pytest.raises(CommercialPermissionError) as exc_info:
        service.activate_site("site_act_b")
    assert exc_info.value.error_code == "service.site_limit_exceeded"

    with get_session(database_url) as session:
        site = session.get(Site, "site_act_b")
        assert site is not None
        assert site.status == SITE_STATUS_PROVISIONING

    dispose_engine(database_url)


def test_provision_active_site_rejects_at_active_site_limit(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    service = CommercialService(database_url)
    service.upsert_account(
        account_id="acct_provision_active_limit",
        name="Provision Active Limit Account",
        bind_default_free=True,
    )
    service.provision_site(
        site_id="site_prov_active_a",
        account_id="acct_provision_active_limit",
        name="Active A",
        status="active",
    )
    with pytest.raises(CommercialPermissionError) as exc_info:
        service.provision_site(
            site_id="site_prov_active_b",
            account_id="acct_provision_active_limit",
            name="Active B",
            status="active",
        )
    assert exc_info.value.error_code == "service.site_limit_exceeded"

    dispose_engine(database_url)


def test_provision_active_site_upsert_preserved_at_active_site_limit(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    service = CommercialService(database_url)
    service.upsert_account(
        account_id="acct_provision_active_upsert",
        name="Provision Active Upsert Account",
        bind_default_free=True,
    )
    service.provision_site(
        site_id="site_prov_active_upsert",
        account_id="acct_provision_active_upsert",
        name="Active A",
        status="active",
    )
    # Re-upserting the already-active site at the Free activation cap must
    # update the site, not reject it for exceeding the activation limit.
    result = service.provision_site(
        site_id="site_prov_active_upsert",
        account_id="acct_provision_active_upsert",
        name="Active A Renamed",
        status="active",
    )
    assert result["status"] == SITE_STATUS_ACTIVE
    assert result["name"] == "Active A Renamed"

    # A brand-new active site is still rejected at the cap.
    with pytest.raises(CommercialPermissionError) as exc_info:
        service.provision_site(
            site_id="site_prov_active_new",
            account_id="acct_provision_active_upsert",
            name="Active New",
            status="active",
        )
    assert exc_info.value.error_code == "service.site_limit_exceeded"

    dispose_engine(database_url)


def test_reconnect_rejected_when_bind_ceiling_reached(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)

    service = CommercialService(database_url)
    service.upsert_account(
        account_id="acct_reconnect_limit",
        name="Reconnect Limit Account",
        bind_default_free=True,
    )
    for index in range(3):
        service.provision_site(
            site_id=f"site_re_{index}",
            account_id="acct_reconnect_limit",
            name=f"Reconnect Site {index}",
        )

    # Release site_re_0's binding and archive it, as remove_portal_site does,
    # then fill the freed slot with a new site.
    with get_session(database_url) as session:
        repository = CommercialRepository(session)
        binding = repository.get_current_site_account_binding("site_re_0")
        assert binding is not None
        binding.released_at = datetime.now(UTC)
        site = session.get(Site, "site_re_0")
        assert site is not None
        site.status = SITE_STATUS_ARCHIVED
        session.commit()
    service.provision_site(
        site_id="site_re_3",
        account_id="acct_reconnect_limit",
        name="Reconnect Site 3",
    )

    # Reconnecting the released same-account site would create a new binding
    # and exceed the bound-site ceiling; it must be rejected.
    with pytest.raises(CommercialPermissionError) as exc_info:
        service.provision_site(
            site_id="site_re_0",
            account_id="acct_reconnect_limit",
            name="Reconnect Site 0 Again",
        )
    assert exc_info.value.error_code == "service.site_bind_limit_exceeded"

    dispose_engine(database_url)


def test_authorize_runtime_request_lazily_renews_expired_active_period(
    tmp_path: Path,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    seed_site_auth(
        database_url,
        site_id="site_alpha",
        scopes=["runtime:execute", "runtime:read", "runtime:resolve"],
    )
    expired_start = datetime(2026, 4, 1, tzinfo=UTC)
    expired_end = datetime(2026, 5, 1, tzinfo=UTC)
    now = datetime(2026, 5, 2, tzinfo=UTC)

    with get_session(database_url) as session:
        subscription = session.scalar(select(AccountSubscription))
        assert subscription is not None
        subscription.current_period_start_at = expired_start
        subscription.current_period_end_at = expired_end
        subscription.metadata_json = {
            **(subscription.metadata_json or {}),
            "current_period_topup_totals": {
                "ai_credits": 10_000.0,
                "runs": 0.0,
                "tokens": 0.0,
                "cost": 0.0,
            },
            "operator_managed_topups": [
                {
                    "target_period_start_at": expired_start.isoformat(),
                    "target_period_end_at": expired_end.isoformat(),
                    "increments": {"ai_credits": 10_000.0},
                }
            ],
        }
        session.commit()

    service = CommercialService(database_url, now_factory=lambda: now)
    with get_session(database_url) as session:
        decision = service.authorize_runtime_request(
            session=session,
            site_id="site_alpha",
            ability_family="workflow",
            channel="openapi",
            execution_kind="text",
            execution_tier="cloud",
            data_classification="internal",
            trace_id="trace-commercial-renew-001",
            idempotency_key="idem-commercial-renew-001",
            request_kind="execute",
            estimated_ai_credits=1,
        )
        renewed_subscription = session.scalar(select(AccountSubscription))
        session.commit()

    assert decision["period_renewed"] is True
    assert decision["period_start_at"] == expired_end
    assert decision["period_end_at"] == expired_end + timedelta(days=30)
    assert decision["budgets"]["max_ai_credits_per_period"] == 300.0
    assert renewed_subscription is not None
    assert (
        service._normalize_datetime(renewed_subscription.current_period_start_at)
        == expired_end
    )
    assert (
        service._normalize_datetime(renewed_subscription.current_period_end_at)
        == expired_end + timedelta(days=30)
    )
    assert renewed_subscription.metadata_json["current_period_topup_totals"]["ai_credits"] == 0.0

    dispose_engine(database_url)
