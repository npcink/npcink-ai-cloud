from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier

import pytest
from sqlalchemy import event, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import ORMExecuteState, Session

from app.adapters.providers.base import ProviderExecutionError, ProviderExecutionRequest
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.db import dispose_engine, get_session, init_schema
from app.core.models import (
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderConnection,
    RunRecord,
    ServiceSetting,
    Site,
)
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
    ProviderBudgetService,
)
from tests.domain.test_runtime_provider_execution import create_run


def test_budget_scope_requires_explicit_unit_and_preserves_existing_keys() -> None:
    period = dict(provider_id="example", account_class="paid", period_kind="day",
                  period_start=datetime(2026, 12, 17, tzinfo=UTC))
    key = "example:paid:day:2026-12-17T00:00:00+00:00"
    with pytest.raises(TypeError, match="unit"):
        ProviderBudgetService._scope_key(**period)
    assert ProviderBudgetService._scope_key(**period, unit="USD") == key
    assert ProviderBudgetService._scope_key(**period, unit="CNY") == "cny:" + key


@pytest.mark.parametrize(
    "payload, policy, daily_limit, allowed",
    [
        ({"max_output_tokens": 2_048}, {"max_output_tokens": 128}, 0.15, False),
        ({"params": {"max_completion_tokens": 2_048}}, {}, 0.15, False),
        ({"max_tokens": 2_048, "params": {"max_tokens": 128}}, {}, 0.15, False),
        ({"max_tokens": 128}, {"max_output_tokens": 2_048}, 0.15, False),
        ({"max_output_tokens": 2_048}, {}, 0.25, True),
        ({}, {}, 0.15, True),
    ],
)
def test_provider_budget_reserves_for_requested_output_bound(
    tmp_path: Path,
    payload: dict[str, object],
    policy: dict[str, object],
    daily_limit: float,
    allowed: bool,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'provider-output-budget.sqlite3'}"
    init_schema(database_url)
    run = RunRecord(run_id="run-output-budget", site_id="site-budget")
    request = ProviderExecutionRequest(
        run_id=run.run_id,
        site_id=run.site_id,
        ability_name="wordpress.title.generate",
        profile_id="profile-budget",
        execution_kind="text",
        model_id="priced-model",
        instance_id="openai-default",
        endpoint_variant="responses",
        trace_id="trace-output-budget",
        input_payload=payload,
        policy=policy,
        timeout_ms=1000,
        price_input=1.0,
        price_output=100.0,
    )
    with get_session(database_url) as session:
        session.add(
            ServiceSetting(
                setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                setting_kind="runtime",
                enabled=True,
                status="ready",
                config_json={
                    "providers": {
                        "openai": {
                            "account_class": "paid",
                            "daily_usd": daily_limit,
                            "monthly_usd": 1.0,
                        }
                    }
                },
            )
        )
        session.flush()
        service = ProviderBudgetService()
        claim_args = dict(
            session=session, run=run, provider_id="openai", model_id=request.model_id,
            request=request,
        )
        if allowed:
            receipt = service.reserve_legacy(**claim_args)
            assert receipt is not None
            reserved_by_period = {
                claim.period_kind: claim.reserved_cost
                for claim in session.scalars(select(ProviderBudgetClaim).where(
                    ProviderBudgetClaim.claim_id.in_(receipt.claim_ids),
                ))
            }
            expected = 0.2048 if payload else 0.1024
            assert reserved_by_period == pytest.approx(
                {"day": expected, "month": expected}, abs=0.00002
            )
        else:
            with pytest.raises(ProviderExecutionError) as error:
                service.reserve_legacy(**claim_args)
            assert error.value.error_code == "provider.budget_exceeded"
    dispose_engine(database_url)


def test_provider_budget_claim_is_idempotent_and_fails_closed(tmp_path: Path) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'provider-budget.sqlite3'}"
    init_schema(database_url)
    with get_session(database_url) as session:
        session.add(
            ServiceSetting(
                setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                setting_kind="runtime",
                enabled=True,
                status="ready",
                config_json={
                    "warning_ratio": 0.8,
                    "conservative_unpriced_cost_usd": 0.05,
                    "providers": {
                        "openai": {
                            "account_class": "paid",
                            "daily_usd": 0.075,
                            "monthly_usd": 0.075,
                        }
                    },
                },
            )
        )
        session.commit()

    run = RunRecord(
        run_id="run-budget-001",
        site_id="site-budget-001",
        account_id="account-budget-001",
        ability_name="wordpress.title.generate",
        profile_id="profile-budget",
        execution_kind="text_generation",
        policy_json={"max_output_tokens": 1024},
    )
    request = ProviderExecutionRequest(
        run_id=run.run_id,
        site_id=run.site_id,
        ability_name=run.ability_name,
        profile_id=run.profile_id,
        execution_kind=run.execution_kind,
        model_id="unpriced-model",
        instance_id="openai-default",
        endpoint_variant="chat",
        trace_id="trace-budget-001",
        input_payload={"prompt": "bounded"},
        policy=run.policy_json,
        timeout_ms=1000,
    )
    service = ProviderBudgetService()
    with get_session(database_url) as session:
        first = service.reserve_legacy(
            session=session,
            run=run,
            provider_id="openai",
            model_id="unpriced-model",
            request=request,
        )
        assert first is not None
        assert len(first.claim_ids) == 2
        session.commit()

    with get_session(database_url) as session:
        replay = service.reserve_legacy(
            session=session,
            run=run,
            provider_id="openai",
            model_id="unpriced-model",
            request=request,
        )
        assert replay is not None
        assert replay.claim_ids == first.claim_ids
        session.commit()

    exhausted_run = RunRecord(
        run_id="run-budget-002",
        site_id=run.site_id,
        account_id=run.account_id,
        ability_name=run.ability_name,
        profile_id=run.profile_id,
        execution_kind=run.execution_kind,
        policy_json=run.policy_json,
    )
    exhausted_request = replace(request, run_id=exhausted_run.run_id)
    with get_session(database_url) as session:
        with pytest.raises(ProviderExecutionError) as error:
            service.reserve_legacy(
                session=session,
                run=exhausted_run,
                provider_id="openai",
                model_id="unpriced-model",
                request=exhausted_request,
            )
        assert error.value.error_code == "provider.budget_exceeded"
        session.rollback()
        assert session.scalar(select(ProviderBudgetClaim)) is not None

    dispose_engine(database_url)


def test_provider_budget_rolls_day_and_month_counters_forward(
    tmp_path: Path,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'provider-budget-boundaries.sqlite3'}"
    init_schema(database_url)
    clock = [datetime(2026, 1, 31, 23, 59, tzinfo=UTC)]
    service = ProviderBudgetService(now_factory=lambda: clock[0])
    with get_session(database_url) as session:
        session.add(
            ServiceSetting(
                setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                setting_kind="runtime",
                enabled=True,
                status="ready",
                config_json={
                    "providers": {
                        "openai": {
                            "account_class": "paid",
                            "daily_usd": 1.0,
                            "monthly_usd": 1.0,
                        }
                    }
                },
            )
        )
        session.flush()

        def build_request(run_id: str) -> tuple[RunRecord, ProviderExecutionRequest]:
            run = RunRecord(
                run_id=run_id,
                site_id="site-budget-boundary",
                account_id="account-budget-boundary",
                ability_name="wordpress.title.generate",
                profile_id="profile-budget",
                execution_kind="text_generation",
                policy_json={"max_output_tokens": 1024},
            )
            request = ProviderExecutionRequest(
                run_id=run_id,
                site_id=run.site_id,
                ability_name=run.ability_name,
                profile_id=run.profile_id,
                execution_kind=run.execution_kind,
                model_id="gpt-test",
                instance_id="openai-default",
                endpoint_variant="chat",
                trace_id=f"trace-{run_id}",
                input_payload={"prompt": "bounded"},
                policy=run.policy_json,
                timeout_ms=1000,
            )
            return run, request

        first_run, first_request = build_request("run-budget-jan")
        first_receipt = service.reserve_legacy(
            session=session,
            run=first_run,
            provider_id="openai",
            model_id="gpt-test",
            request=first_request,
        )
        assert first_receipt is not None and first_receipt.warning is False

        clock[0] = datetime(2026, 2, 1, 0, 1, tzinfo=UTC)
        second_run, second_request = build_request("run-budget-feb")
        second_receipt = service.reserve_legacy(
            session=session,
            run=second_run,
            provider_id="openai",
            model_id="gpt-test",
            request=second_request,
        )
        assert second_receipt is not None
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 4
        assert {claim.period_kind for claim in claims} == {"day", "month"}
        assert len({claim.scope_key for claim in claims}) == 4

        original_scopes = {
            claim.scope_key for claim in claims if claim.claim_id in first_receipt.claim_ids
        }
        next_scopes = {
            claim.scope_key for claim in claims if claim.claim_id in second_receipt.claim_ids
        }
        assert len(original_scopes) == len(next_scopes) == 2
        actual = 0.02
        service.reconcile(
            session=session, claim_ids=first_receipt.claim_ids, actual_cost_usd=actual
        )
        service.reconcile(
            session=session, claim_ids=first_receipt.claim_ids, actual_cost_usd=0.01
        )
        occupied_by_scope = {
            counter.scope_key: counter.reserved_cost
            for counter in session.scalars(select(ProviderBudgetCounter))
        }
        assert occupied_by_scope == pytest.approx({
            **dict.fromkeys(original_scopes, actual),
            **dict.fromkeys(next_scopes, 0.05),
        })
    dispose_engine(database_url)


def test_provider_budget_emits_warning_at_configured_threshold(tmp_path: Path) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'provider-budget-warning.sqlite3'}"
    init_schema(database_url)
    with get_session(database_url) as session:
        session.add(
            ServiceSetting(
                setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                setting_kind="runtime",
                enabled=True,
                status="ready",
                config_json={
                    "warning_ratio": 0.8,
                    "conservative_unpriced_cost_usd": 0.05,
                    "providers": {
                        "openai": {
                            "account_class": "paid",
                            "daily_usd": 0.05,
                            "monthly_usd": 0.05,
                        }
                    },
                },
            )
        )
        session.commit()

    run = RunRecord(
        run_id="run-budget-warning",
        site_id="site-budget-warning",
        account_id="account-budget-warning",
        ability_name="wordpress.title.generate",
        profile_id="profile-budget",
        execution_kind="text_generation",
        policy_json={"max_output_tokens": 1024},
    )
    request = ProviderExecutionRequest(
        run_id=run.run_id,
        site_id=run.site_id,
        ability_name=run.ability_name,
        profile_id=run.profile_id,
        execution_kind=run.execution_kind,
        model_id="unpriced-model",
        instance_id="openai-default",
        endpoint_variant="chat",
        trace_id="trace-budget-warning",
        input_payload={"prompt": "warn"},
        policy=run.policy_json,
        timeout_ms=1000,
    )

    with get_session(database_url) as session:
        receipt = ProviderBudgetService().reserve_legacy(
            session=session,
            run=run,
            provider_id="openai",
            model_id="unpriced-model",
            request=request,
        )
        assert receipt is not None
        assert receipt.warning is True
        counters = list(session.scalars(select(ProviderBudgetCounter)))
        assert len(counters) == 2
        assert all(counter.warning_emitted is True for counter in counters)

    dispose_engine(database_url)


def _budget_run(run_id: str) -> tuple[RunRecord, ProviderExecutionRequest]:
    run = RunRecord(
        run_id=run_id,
        site_id="site-budget-admin",
        account_id="account-budget-admin",
        ability_name="wordpress.title.generate",
        profile_id="profile-budget",
        execution_kind="text_generation",
        policy_json={"max_output_tokens": 1024},
    )
    request = ProviderExecutionRequest(
        run_id=run.run_id,
        site_id=run.site_id,
        ability_name=run.ability_name,
        profile_id=run.profile_id,
        execution_kind=run.execution_kind,
        model_id="unpriced-model",
        instance_id="openai-default",
        endpoint_variant="chat",
        trace_id=f"trace-{run_id}",
        input_payload={"prompt": "projection"},
        policy=run.policy_json,
        timeout_ms=1000,
    )
    return run, request


def test_provider_budget_admin_projection_aggregates_status_and_utilization(
    tmp_path: Path,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'provider-budget-projection.sqlite3'}"
    init_schema(database_url)
    clock = [datetime(2026, 3, 15, 12, 0, tzinfo=UTC)]
    service = ProviderBudgetService(now_factory=lambda: clock[0])
    with get_session(database_url) as session:
        session.add(
            ServiceSetting(
                setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                setting_kind="runtime",
                enabled=False,
                status="ready",
                config_json={
                    "warning_ratio": 0.8,
                    "providers": {
                        "openai": {
                            "account_class": "paid",
                            "daily_usd": 10.0,
                            "monthly_usd": 100.0,
                        },
                        "spare": {
                            "account_class": "paid",
                            "daily_usd": 5.0,
                            "monthly_usd": 50.0,
                        },
                    },
                },
            )
        )
        for connection_id, enabled in (("openai", True), ("spare", False), ("mystery", True)):
            session.add(
                ProviderConnection(
                    connection_id=connection_id,
                    provider_type="openai_compatible",
                    display_name=connection_id.title(),
                    enabled=enabled,
                )
            )
        session.commit()

    day_start = datetime(2026, 3, 15, tzinfo=UTC)
    day_end = datetime(2026, 3, 16, tzinfo=UTC)
    month_start = datetime(2026, 3, 1, tzinfo=UTC)
    month_end = datetime(2026, 4, 1, tzinfo=UTC)

    def add_counter(**overrides: object) -> None:
        values: dict[str, object] = {
            "scope_key": overrides["scope_key"],
            "provider_id": overrides.get("provider_id", "openai"),
            "account_class": "paid",
            "period_kind": overrides["period_kind"],
            "period_start_at": day_start if overrides["period_kind"] == "day" else month_start,
            "period_end_at": day_end if overrides["period_kind"] == "day" else month_end,
            "unit": overrides.get("unit", "USD"),
            "limit_cost": overrides["limit_cost_usd"],
            "reserved_cost": overrides["reserved_cost_usd"],
            "warning_emitted": False,
        }
        with get_session(database_url) as session:
            session.add(ProviderBudgetCounter(**values))
            session.commit()

    # New rows in a different unit cannot occupy the existing USD projection.
    add_counter(
        scope_key="cny:openai:paid:day", period_kind="day", unit="CNY",
        limit_cost_usd=1000.0, reserved_cost_usd=500.0,
    )

    with get_session(database_url) as session:
        disabled = service.admin_projection(session=session)
        assert disabled["status"] == "disabled"
        assert disabled["warning_ratio"] == 0.8
        assert disabled["configured_provider_count"] == 2
        assert disabled["missing_provider_ids"] == ["mystery"]
        assert {item["provider_id"] for item in disabled["items"]} == {"openai", "spare"}
        for item in disabled["items"]:
            assert item["reserved_cost_usd"] == 0.0
            assert item["remaining_cost_usd"] == item["limit_cost_usd"]
            assert item["utilization_ratio"] == 0.0
            assert item["warning"] is False
            assert item["exceeded"] is False
            assert item["period_start_at"] == ""
        assert [connection["provider_id"] for connection in disabled["connections"]] == [
            "mystery",
            "openai",
            "spare",
        ]

    add_counter(
        scope_key="openai:paid:day:warning",
        period_kind="day",
        limit_cost_usd=10.0,
        reserved_cost_usd=8.5,
    )
    add_counter(
        scope_key="openai:paid:month:warning",
        period_kind="month",
        limit_cost_usd=100.0,
        reserved_cost_usd=50.0,
    )

    with get_session(database_url) as session:
        setting = session.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        assert setting is not None
        setting.enabled = True
        session.flush()

        missing = service.admin_projection(session=session)
        assert missing["status"] == "missing_config"
        openai_day = next(
            item
            for item in missing["items"]
            if item["provider_id"] == "openai" and item["period_kind"] == "day"
        )
        assert openai_day["reserved_cost_usd"] == 8.5
        assert openai_day["remaining_cost_usd"] == 1.5
        assert openai_day["utilization_ratio"] == 0.85
        assert openai_day["warning"] is True
        assert openai_day["exceeded"] is False

        mystery = session.get(ProviderConnection, "mystery")
        assert mystery is not None
        mystery.enabled = False
        session.flush()

        warning = service.admin_projection(session=session)
        assert warning["status"] == "warning"
        assert warning["missing_provider_ids"] == []

        exceeded_counter = session.get(
            ProviderBudgetCounter,
            "openai:paid:month:warning",
        )
        assert exceeded_counter is not None
        exceeded_counter.reserved_cost = 100.0
        session.flush()

        exceeded = service.admin_projection(session=session)
        assert exceeded["status"] == "exceeded"
        openai_month = next(
            item
            for item in exceeded["items"]
            if item["provider_id"] == "openai" and item["period_kind"] == "month"
        )
        assert openai_month["utilization_ratio"] == 1.0
        assert openai_month["exceeded"] is True
        assert openai_month["remaining_cost_usd"] == 0.0

    dispose_engine(database_url)


def test_provider_budget_policy_edit_updates_limit_without_resetting_usage(
    tmp_path: Path,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'provider-budget-policy-edit.sqlite3'}"
    init_schema(database_url)
    clock = [datetime(2026, 3, 15, 12, 0, tzinfo=UTC)]
    service = ProviderBudgetService(now_factory=lambda: clock[0])
    config: dict[str, object] = {
        "warning_ratio": 0.8,
        "conservative_unpriced_cost_usd": 0.05,
        "providers": {
            "openai": {
                "account_class": "paid",
                "daily_usd": 0.06,
                "monthly_usd": 10.0,
            }
        },
    }
    with get_session(database_url) as session:
        session.add(
            ServiceSetting(
                setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                setting_kind="runtime",
                enabled=True,
                status="ready",
                config_json=config,
            )
        )
        session.commit()

    first_run, first_request = _budget_run("run-budget-policy-a")
    with get_session(database_url) as session:
        receipt = service.reserve_legacy(
            session=session,
            run=first_run,
            provider_id="openai",
            model_id="unpriced-model",
            request=first_request,
        )
        assert receipt is not None
        session.commit()

    second_run, second_request = _budget_run("run-budget-policy-b")
    with get_session(database_url) as session:
        with pytest.raises(ProviderExecutionError) as error:
            service.reserve_legacy(
                session=session,
                run=second_run,
                provider_id="openai",
                model_id="unpriced-model",
                request=second_request,
            )
        assert error.value.error_code == "provider.budget_exceeded"
        session.rollback()

    edited_config = {
        **config,
        "providers": {
            "openai": {
                "account_class": "paid",
                "daily_usd": 0.2,
                "monthly_usd": 10.0,
            }
        },
    }
    with get_session(database_url) as session:
        setting = session.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        assert setting is not None
        setting.config_json = edited_config
        session.commit()

    with get_session(database_url) as session:
        receipt = service.reserve_legacy(
            session=session,
            run=second_run,
            provider_id="openai",
            model_id="unpriced-model",
            request=second_request,
        )
        assert receipt is not None
        session.commit()

        day_counter = session.scalar(
            select(ProviderBudgetCounter).where(ProviderBudgetCounter.period_kind == "day")
        )
        assert day_counter is not None
        assert day_counter.limit_cost == 0.2
        assert day_counter.reserved_cost == 0.1
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 4
        assert len({claim.run_id for claim in claims}) == 2

    dispose_engine(database_url)


def test_budget_projection_uses_runtime_provider_id_for_connection_aliases(tmp_path: Path) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'aliases.sqlite3'}"
    init_schema(database_url)
    with get_session(database_url) as session:
        session.add(
            ServiceSetting(
                setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                setting_kind="runtime",
                enabled=True,
                status="ready",
                config_json={
                    "providers": {
                        "openai": {"account_class": "paid", "daily_usd": 0.1, "monthly_usd": 0.1}
                    }
                },
            )
        )
        for connection_id in ("mqzj", "second-gateway"):
            session.add(
                ProviderConnection(
                    connection_id=connection_id,
                    provider_type="openai_compatible",
                    display_name=connection_id,
                    enabled=True,
                    config_json={"provider_id": "openai"},
                )
            )
        session.commit()
        projection = ProviderBudgetService().admin_projection(session=session)
        assert projection["status"] == "ok"
        assert projection["missing_provider_ids"] == []
        assert len(projection["items"]) == 2  # one shared day/month pair
        assert {row["provider_id"] for row in projection["connections"]} == {"openai"}
        assert {row["connection_id"] for row in projection["connections"]} == {
            "mqzj",
            "second-gateway",
        }
    dispose_engine(database_url)


_LEGACY_LIMITS = {"daily_usd": 1, "monthly_usd": 1}
_NATIVE_LIMITS = {"daily_cny": 1, "monthly_cny": 1}
_TEST_ACCOUNT = {"account_class": "test"}


@pytest.mark.parametrize("config", [
    {"providers": {"elsewhere": _NATIVE_LIMITS}},
    {"providers": {"elsewhere": _NATIVE_LIMITS}, "require_provider_configuration": None},
    {"providers": {"elsewhere": _NATIVE_LIMITS}, "require_provider_configuration": 0},
    {"providers": {"elsewhere": _NATIVE_LIMITS, "openai": _LEGACY_LIMITS}},
    {"providers": {"elsewhere": _NATIVE_LIMITS, "openai": _TEST_ACCOUNT}},
    {"providers": [{"openai": _NATIVE_LIMITS}]},
    {"providers": {"openai": _LEGACY_LIMITS}, "daily_cny": None},
])
def test_strict_cny_blocks_legacy_probe_before_dispatch(
    tmp_path: Path, config: dict[str, object],
) -> None:
    from unittest.mock import Mock

    from app.domain.model_capabilities.probes import execute_probe

    url = f"sqlite+pysqlite:///{tmp_path / 'strict-cny.sqlite3'}"
    init_schema(url)
    adapter = Mock(provider_id="openai")
    adapter.execute.side_effect = AssertionError("unexpected legacy dispatch")
    _, request = _budget_run("strict-cny")
    try:
        with get_session(url) as session:
            session.add(ServiceSetting(
                setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                setting_kind="runtime", enabled=True, status="ready", config_json=config,
            ))
            session.add(ProviderConnection(
                connection_id="openai", provider_type="openai_compatible",
                display_name="Fixture", enabled=False, config_json={"spend_budget": _LEGACY_LIMITS},
            ))
            session.commit()
        with pytest.raises(ProviderExecutionError) as blocked:
            execute_probe(
                adapter, replace(request, profile_id="vision.probe", execution_kind="vision",
                                 endpoint_variant="responses"),
                budget_guard=ProviderBudgetService(), budget_database_url=url,
            )
        assert blocked.value.error_code == "provider.budget_configuration_missing"
        assert not blocked.value.retryable
        adapter.execute.assert_not_called()
        with get_session(url) as session:
            assert session.scalar(select(ProviderBudgetClaim)) is None
            assert session.scalar(select(ProviderBudgetCounter)) is None
    finally:
        dispose_engine(url)


@pytest.mark.parametrize(
    "providers,metadata,config,strict,enabled,rejected,claimed",
    [
        pytest.param({"openai": {**_TEST_ACCOUNT, **_NATIVE_LIMITS}}, None, None,
                     True, True, True, False, id="native-test-account"),
        pytest.param({"openai": {**_LEGACY_LIMITS, **_NATIVE_LIMITS}}, None, None,
                     True, True, True, False, id="mixed-setting"),
        pytest.param({"openai": {**_LEGACY_LIMITS, "unit": "CNY"}}, None, None,
                     True, True, True, False, id="explicit-unit"),
        pytest.param({"openai": [{"daily_cny": None}]}, None, None,
                     False, True, True, False, id="damaged-setting-loose"),
        pytest.param({"openai": [_NATIVE_LIMITS]}, _LEGACY_LIMITS, None,
                     False, True, True, False, id="damaged-setting-shadows-usd"),
        pytest.param({}, {**_LEGACY_LIMITS, **_NATIVE_LIMITS}, None,
                     True, True, True, False, id="mixed-metadata"),
        pytest.param({}, [{"unit": "CNY"}], _LEGACY_LIMITS,
                     False, True, True, False, id="damaged-metadata-shadows-usd"),
        pytest.param({}, None, {**_TEST_ACCOUNT, **_NATIVE_LIMITS},
                     True, True, True, False, id="native-config"),
        pytest.param({"openai": _LEGACY_LIMITS}, _NATIVE_LIMITS, _NATIVE_LIMITS,
                     True, True, False, True, id="explicit-usd-shadows-connection"),
        pytest.param({}, _LEGACY_LIMITS, _NATIVE_LIMITS,
                     True, True, False, True, id="usd-metadata-shadows-config"),
        pytest.param({"openai": ["old-shape"]}, None, _LEGACY_LIMITS,
                     True, True, False, True, id="unmarked-shape-keeps-fallback"),
        pytest.param({"elsewhere": _NATIVE_LIMITS}, None, _LEGACY_LIMITS,
                     True, True, True, False, id="unrelated-provider-strict"),
        pytest.param({"elsewhere": _NATIVE_LIMITS}, None, _LEGACY_LIMITS,
                     False, True, False, True, id="unrelated-provider-permissive"),
        pytest.param({"openai": _TEST_ACCOUNT}, None, None,
                     True, True, False, False, id="unpriced-legacy-test-account"),
        pytest.param({"openai": _NATIVE_LIMITS}, _NATIVE_LIMITS, _NATIVE_LIMITS,
                     True, False, False, False, id="disabled"),
    ],
)
def test_legacy_dispatch_checks_currency_only_in_budget_precedence(
    tmp_path: Path, providers: dict[str, object], metadata: object, config: object,
    strict: bool, enabled: bool, rejected: bool, claimed: bool,
) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'legacy-budget-unit.sqlite3'}"
    init_schema(url)
    budget = ProviderBudgetService()
    run, request = _budget_run("legacy-budget-unit")
    try:
        with get_session(url) as session:
            session.add_all(
                (
                    ServiceSetting(
                        setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                        setting_kind="runtime",
                        enabled=enabled,
                        status="ready",
                        config_json={
                            "providers": providers,
                            "require_provider_configuration": strict,
                        },
                    ),
                    ProviderConnection(
                        connection_id="openai",
                        provider_type="openai_compatible",
                        display_name="Fixture",
                        enabled=False,  # Legacy fallback reads the exact ID, even if inactive.
                        metadata_json={"spend_budget": metadata},
                        config_json={"provider_id": "elsewhere", "spend_budget": config},
                    ),
                )
            )
            session.commit()
            args = dict(
                session=session, run=run, request=request,
                provider_id="openai", model_id=request.model_id,
            )
            if rejected:
                with pytest.raises(ProviderExecutionError) as caught:
                    budget.claim_for_dispatch(**args)
                assert caught.value.error_code == "provider.budget_configuration_missing"
                assert caught.value.retryable is False
            else:
                assert (budget.claim_for_dispatch(**args) is not None) == claimed
            session.commit()  # A caller may still commit its receipt for a blocked run.
            claims = list(session.scalars(select(ProviderBudgetClaim)))
            counters = list(session.scalars(select(ProviderBudgetCounter)))
            assert len(claims) == len(counters) == (2 if claimed else 0)
            assert all(claim.unit == counter.unit == "USD"
                       for claim, counter in zip(claims, counters, strict=True))
    finally:
        dispose_engine(url)


@pytest.mark.parametrize(
    "cost,mode,expected",
    [
        (0, "unpriced", None),
        (0.01, "partial_rates", None),
        (0, "", None),
        (0, "standard_rates", 0),
        (0, "provider_reported", 0),
        (0.00001, "", 0.00001),
        (float("nan"), "provider_reported", None),
        (-1, "standard_rates", None),
    ],
)
def test_cost_evidence_controls_budget_reconciliation(
    cost: float, mode: str, expected: float | None
) -> None:
    from app.adapters.providers.base import known_provider_cost_usd

    assert known_provider_cost_usd(cost, mode) == expected


@pytest.mark.parametrize("limit_period", ["day", "month"])
def test_legacy_rejected_claim_does_not_spend_or_survive_caller_rollback(
    tmp_path: Path, limit_period: str,
) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'rejected-budget.sqlite3'}"
    init_schema(url)
    service = ProviderBudgetService()
    run, request = _budget_run("run-rejected-claim")
    with get_session(url) as session:
        session.add(ServiceSetting(
            setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
            setting_kind="runtime", enabled=True, status="ready",
            config_json={"providers": {"openai": {
                "daily_usd": 0.04 if limit_period == "day" else 1.0,
                "monthly_usd": 0.04 if limit_period == "month" else 1.0,
            }}},
        ))
        session.commit()
    try:
        with get_session(url) as session:
            with pytest.raises(ProviderExecutionError) as error:
                service.reserve_legacy(
                    session=session, run=run, request=request,
                    provider_id="openai", model_id=request.model_id,
                )
            assert error.value.error_code == "provider.budget_exceeded"
            assert not list(session.scalars(select(ProviderBudgetClaim)))
            session.rollback()
        with get_session(url) as session:
            assert not list(session.scalars(select(ProviderBudgetCounter)))
            assert not list(session.scalars(select(ProviderBudgetClaim)))
    finally:
        dispose_engine(url)


def test_legacy_budget_releases_only_known_zero_and_rolls_back_reconciliation(
    tmp_path: Path,
) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'budget-release.sqlite3'}"
    init_schema(url)
    service = ProviderBudgetService()
    run, request = _budget_run("run-budget-uncertain-and-retry")
    with get_session(url) as session:
        session.add(ServiceSetting(
            setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
            setting_kind="runtime", enabled=True, status="ready",
            config_json={"providers": {"openai": {"daily_usd": 1, "monthly_usd": 1}}},
        ))
        session.flush()
        initial = service.reserve_legacy(
            session=session, run=run, request=request,
            provider_id="openai", model_id=request.model_id,
        )
        retry_request = replace(request, retry_count=1)
        retry = service.reserve_legacy(
            session=session, run=run, request=retry_request,
            provider_id="openai", model_id=request.model_id,
        )
        assert initial is not None and retry is not None
        assert not set(initial.claim_ids) & set(retry.claim_ids)
        session.commit()
    occupied = select(ProviderBudgetCounter.reserved_cost)
    try:
        with get_session(url) as session:
            service.reconcile(session=session, claim_ids=initial.claim_ids, actual_cost_usd=None)
            session.commit()
            assert list(session.scalars(occupied)) == [0.10, 0.10]
            service.reconcile(session=session, claim_ids=retry.claim_ids, actual_cost_usd=0.0)
            session.rollback()
        with get_session(url) as session:
            assert list(session.scalars(occupied)) == [0.10, 0.10]
            service.reconcile(session=session, claim_ids=retry.claim_ids, actual_cost_usd=0.0)
            service.reconcile(session=session, claim_ids=retry.claim_ids, actual_cost_usd=0.02)
            session.commit()
        with get_session(url) as session:
            assert list(session.scalars(occupied)) == [0.05, 0.05]
            attempts = {r.claim_id: r for r in session.scalars(select(ProviderBudgetClaim))}
            assert all(attempts[key].actual_cost == 0.0 for key in retry.claim_ids)
    finally:
        dispose_engine(url)


def _save_budget_limits(session: Session, *, day: float = 1, month: float = 1) -> None:
    setting = session.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
    if setting is None:
        setting = ServiceSetting(
            setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
            setting_kind="runtime", enabled=True, status="ready",
        )
        session.add(setting)
    setting.config_json = {"providers": {"openai": {"daily_usd": day, "monthly_usd": month}}}
    session.commit()


def _counter_state(session: Session) -> dict[str, tuple[float, float, bool]]:
    return {
        row.scope_key: (row.limit_cost, row.reserved_cost, row.warning_emitted)
        for row in session.scalars(select(ProviderBudgetCounter))
    }


@pytest.mark.parametrize("existing_counter", [False, True])
@pytest.mark.parametrize("limit_period", ["day", "month"])
def test_rejected_claim_leaves_budget_unchanged_when_failed_run_is_committed(
    tmp_path: Path, existing_counter: bool, limit_period: str,
) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'reject-and-commit.sqlite3'}"
    init_schema(url)
    service = ProviderBudgetService()
    run, request = _budget_run("prior-reservation")
    try:
        with get_session(url) as session:
            session.add(Site(site_id="site_alpha", name="Fixture", status="active"))
            _save_budget_limits(session)
            if existing_counter:
                service.reserve_legacy(
                    session=session, run=run, request=request,
                    provider_id="openai", model_id=request.model_id,
                )
                session.commit()
            before = _counter_state(session)
            claims_before = set(session.scalars(select(ProviderBudgetClaim.claim_id)))
            _save_budget_limits(
                session, day=0.04 if limit_period == "day" else 0.8,
                month=0.04 if limit_period == "month" else 0.8,
            )
        with get_session(url) as session:
            repository = RuntimeRepository(session)
            failed_run = create_run(repository, run_id="run-denied-then-committed")
            reject_request = replace(request, run_id=failed_run.run_id, site_id=failed_run.site_id)
            with pytest.raises(ProviderExecutionError) as error:
                service.reserve_legacy(
                    session=session, run=failed_run, request=reject_request,
                    provider_id="openai", model_id=request.model_id,
                )
            assert error.value.error_code == "provider.budget_exceeded"
            repository.mark_run_failed(
                failed_run, error_code=error.value.error_code, error_message="fixture rejection",
            )
            session.commit()
        with get_session(url) as session:
            failed = session.get(RunRecord, "run-denied-then-committed")
            assert failed is not None and failed.status == "failed"
            assert failed.error_code == "provider.budget_exceeded"
            assert set(session.scalars(select(ProviderBudgetClaim.claim_id))) == claims_before
            assert _counter_state(session) == before
    finally:
        dispose_engine(url)


def test_fully_reserved_dispatch_replays_in_day_month_order_across_rollover(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'replay-order.sqlite3'}"
    init_schema(url)
    clock = [datetime(2026, 12, 31, 23, 59, tzinfo=UTC)]
    service = ProviderBudgetService(now_factory=lambda: clock[0])
    run, request = _budget_run("fixture-denied")  # hashed claim IDs used to sort month first
    try:
        with get_session(url) as session:
            _save_budget_limits(session, day=0.05, month=0.05)
            first = service.reserve_legacy(
                session=session, run=run, request=request,
                provider_id="openai", model_id=request.model_id,
            )
            assert first is not None
            session.commit()
            before = _counter_state(session)
        for instant in (clock[0], datetime(2027, 1, 1, 0, 1, tzinfo=UTC)):
            clock[0] = instant
            with get_session(url) as session:
                replay = service.reserve_legacy(
                    session=session, run=run, request=request,
                    provider_id="openai", model_id=request.model_id,
                )
                assert replay is not None
                assert replay.claim_ids == first.claim_ids
                claims = {r.claim_id: r.period_kind for r in session.scalars(
                    select(ProviderBudgetClaim),
                )}
                assert [claims[key] for key in replay.claim_ids] == ["day", "month"]
                session.commit()
                assert _counter_state(session) == before
    finally:
        dispose_engine(url)


def test_reconcile_locks_counters_before_claims_and_ignores_stale_claims(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'settle-stale.sqlite3'}"
    init_schema(url)
    service = ProviderBudgetService()
    run, request = _budget_run("run-reconcile-stale")
    try:
        with get_session(url) as session:
            _save_budget_limits(session)
            first = service.reserve_legacy(
                session=session, run=run, request=request,
                provider_id="openai", model_id=request.model_id,
            )
            assert first is not None
            session.commit()
        with get_session(url) as stale, get_session(url) as current:
            # Keep both row types in the stale identity map, with no pending writes.
            stale_claims = list(stale.scalars(select(ProviderBudgetClaim)))
            stale_counters = list(stale.scalars(select(ProviderBudgetCounter)))
            service.reconcile(session=current, claim_ids=first.claim_ids, actual_cost_usd=0.02)
            current.commit()

            lock_reads: list[str] = []

            def capture_lock(state: ORMExecuteState) -> None:
                sql = str(state.statement.compile(dialect=postgresql.dialect()))
                if "FOR UPDATE" in sql:
                    lock_reads.append(sql)

            event.listen(stale, "do_orm_execute", capture_lock)
            service.reconcile(session=stale, claim_ids=first.claim_ids[::-1], actual_cost_usd=0.0)
            stale.commit()
            assert len(lock_reads) == 2
            assert "FROM provider_budget_counters" in lock_reads[0]
            assert "FROM provider_budget_claims" in lock_reads[1]
            for table, sql in zip(("provider_budget_counters", "provider_budget_claims"),
                                  lock_reads, strict=True):
                assert f"ORDER BY {table}.period_kind, {table}.scope_key" in sql
            assert [claim.actual_cost for claim in stale_claims] == [0.02, 0.02]
            assert [row.reserved_cost for row in stale_counters] == [0.02, 0.02]
        with get_session(url) as session:
            assert {row.reserved_cost for row in session.scalars(
                select(ProviderBudgetCounter),
            )} == {0.02}
    finally:
        dispose_engine(url)


def test_successful_reservation_stays_in_caller_transaction(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'reservation-rollback.sqlite3'}"
    init_schema(url)
    service = ProviderBudgetService()
    run, request = _budget_run("uncommitted-first-reservation")
    try:
        with get_session(url) as session:
            _save_budget_limits(session)
        with get_session(url) as session:
            receipt = service.reserve_legacy(
                session=session, run=run, request=request,
                provider_id="openai", model_id=request.model_id,
            )
            assert receipt is not None
            assert len(_counter_state(session)) == 2
            session.rollback()
        with get_session(url) as session:
            assert _counter_state(session) == {}
            assert not list(session.scalars(select(ProviderBudgetClaim.claim_id)))
    finally:
        dispose_engine(url)


def test_claim_admission_refreshes_counter_after_lock(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'reserve-stale.sqlite3'}"
    init_schema(url)
    service = ProviderBudgetService()
    try:
        with get_session(url) as session:
            _save_budget_limits(session, day=0.1, month=0.1)
            run, request = _budget_run("stale-first")
            assert service.reserve_legacy(
                session=session, run=run, request=request,
                provider_id="openai", model_id=request.model_id,
            ) is not None
            session.commit()
        with get_session(url) as stale, get_session(url) as current:
            stale_counters = list(stale.scalars(select(ProviderBudgetCounter)))
            assert [r.reserved_cost for r in stale_counters] == [0.05, 0.05]
            run, request = _budget_run("stale-second")
            assert service.reserve_legacy(
                session=current, run=run, request=request,
                provider_id="openai", model_id=request.model_id,
            ) is not None
            current.commit()
            run, request = _budget_run("stale-third")
            with pytest.raises(ProviderExecutionError) as error:
                service.reserve_legacy(
                    session=stale, run=run, request=request,
                    provider_id="openai", model_id=request.model_id,
                )
            assert error.value.error_code == "provider.budget_exceeded"
            stale.commit()
        with get_session(url) as session:
            assert len(list(session.scalars(select(ProviderBudgetClaim.claim_id)))) == 4
            assert {state[1] for state in _counter_state(session).values()} == {0.1}
    finally:
        dispose_engine(url)


@pytest.mark.parametrize("same_dispatch", [True, False])
def test_local_sqlite_writers_serialize_dispatch_and_capacity(
    tmp_path: Path, same_dispatch: bool,
) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'concurrent-reservations.sqlite3'}"
    init_schema(url)
    start = datetime(2026, 12, 31, 23, 59, tzinfo=UTC)
    barrier = Barrier(2)

    def attempt(index: int) -> tuple[str, ...] | str:
        # Same identity can race across disjoint UTC scopes. Different identities
        # both target today's last available reservation.
        now = start + timedelta(minutes=2 * index) if same_dispatch else start
        service = ProviderBudgetService(now_factory=lambda: now)
        run, request = _budget_run(f"concurrent-{0 if same_dispatch else index}")
        with get_session(url) as session:
            barrier.wait(timeout=10)
            try:
                receipt = service.reserve_legacy(
                    session=session, run=run, request=request,
                    provider_id="openai", model_id=request.model_id,
                )
            except ProviderExecutionError as error:
                session.commit()
                return error.error_code
            session.commit()
            assert receipt is not None
            return receipt.claim_ids

    try:
        with get_session(url) as session:
            _save_budget_limits(session, day=0.05, month=0.05)
        with ThreadPoolExecutor(max_workers=2) as threads:
            receipts = list(threads.map(attempt, range(2)))
        with get_session(url) as session:
            claims = {
                r.period_kind: r.claim_id for r in session.scalars(select(ProviderBudgetClaim))
            }
            assert set(claims) == {"day", "month"}
            claim_ids = (claims["day"], claims["month"])
            if same_dispatch:
                assert receipts == [claim_ids, claim_ids]
            else:
                assert receipts.count(claim_ids) == receipts.count("provider.budget_exceeded") == 1
            states = _counter_state(session)
            assert len(states) == 2 and {state[1] for state in states.values()} == {0.05}
    finally:
        dispose_engine(url)


def test_budget_warning_flag_only_marks_the_period_above_threshold(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'per-period-warning.sqlite3'}"
    init_schema(url)
    service = ProviderBudgetService()
    run, request = _budget_run("daily-warning-only")
    try:
        with get_session(url) as session:
            _save_budget_limits(session, day=0.06, month=10)
            receipt = service.reserve_legacy(
                session=session, run=run, request=request,
                provider_id="openai", model_id=request.model_id,
            )
            assert receipt is not None and receipt.warning
            session.commit()
            flags = {r.period_kind: r.warning_emitted for r in session.scalars(
                select(ProviderBudgetCounter),
            )}
            assert flags == {"day": True, "month": False}
    finally:
        dispose_engine(url)


@pytest.mark.parametrize("foreign_row", ["claim", "counter"])
def test_legacy_budget_rejects_foreign_units_before_replay_or_settlement(
    tmp_path: Path, foreign_row: str,
) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'budget-units.sqlite3'}"
    init_schema(url)
    service = ProviderBudgetService()
    run, request = _budget_run("unit-mismatch")
    try:
        with get_session(url) as session:
            _save_budget_limits(session)
            receipt = service.reserve_legacy(
                session=session, run=run, request=request,
                provider_id="openai", model_id=request.model_id,
            )
            assert receipt is not None
            claims = {r.period_kind: r for r in session.scalars(select(ProviderBudgetClaim))}
            assert {r.unit for r in claims.values()} == {"USD"}
            counter = session.get(ProviderBudgetCounter, claims["month"].scope_key)
            assert counter is not None and counter.unit == "USD"
            # Simulate a foreign record in a legacy key, not an enabled CNY writer.
            if foreign_row == "claim":
                claims["month"].unit = "CNY"
            else:
                counter.unit = "CNY"
            session.commit()
            before = _counter_state(session)
        with get_session(url) as session:
            with pytest.raises(ProviderExecutionError, match="non-USD record"):
                service.reserve_legacy(
                    session=session, run=run, request=request,
                    provider_id="openai", model_id=request.model_id,
                )
            with pytest.raises(ProviderExecutionError, match="non-USD record"):
                service.reconcile(session=session, claim_ids=receipt.claim_ids, actual_cost_usd=0.0)
            if foreign_row == "counter":
                new_run, new_request = _budget_run("new-legacy-reservation")
                with pytest.raises(ProviderExecutionError, match="non-USD record"):
                    service.reserve_legacy(
                        session=session, run=new_run, request=new_request,
                        provider_id="openai", model_id=new_request.model_id,
                    )
            session.commit()
        with get_session(url) as session:
            assert _counter_state(session) == before
            claims = list(session.scalars(select(ProviderBudgetClaim)))
            assert {r.claim_id for r in claims} == set(receipt.claim_ids)
            assert all(r.status == "claimed" and r.actual_cost is None for r in claims)
    finally:
        dispose_engine(url)
