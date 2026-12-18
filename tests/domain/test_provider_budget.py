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
from app.adapters.providers.compatibility import NormalizedProviderUsage
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.db import dispose_engine, get_session, init_schema
from app.core.models import (
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderCallRecord,
    ProviderConnection,
    RunRecord,
    ServiceSetting,
    Site,
)
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
    NativeTextBudgetAttempt,
    NativeTextBudgetClaimReceipt,
    ProviderBudgetService,
)
from tests.domain.test_runtime_provider_execution import create_run


def test_budget_scope_only_generates_cny_keys() -> None:
    period = dict(provider_id="example", account_class="paid", period_kind="day",
                  period_start=datetime(2026, 12, 17, tzinfo=UTC))
    key = "example:paid:day:2026-12-17T00:00:00+00:00"
    assert ProviderBudgetService._scope_key(**period) == "cny:" + key


def _budget_run(run_id: str) -> tuple[RunRecord, ProviderExecutionRequest]:
    run = RunRecord(
        run_id=run_id,
        site_id="site-budget-admin",
        account_id="account-budget-admin",
        ability_name="wordpress.title.generate",
        profile_id="profile-budget",
        execution_kind="text",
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
        endpoint_variant="responses",
        trace_id=f"trace-{run_id}",
        input_payload={"prompt": "projection"},
        policy=run.policy_json,
        timeout_ms=1000,
    )
    return run, request


def _cny_run(run_id: str) -> tuple[RunRecord, ProviderExecutionRequest]:
    # Five output tokens reserve exactly 0.05 CNY; two reported tokens cost 0.02.
    from tests.domain.test_native_provider_budget import native_request
    from tests.domain.test_native_text_pricing import QUOTE

    run, request = native_request(run_id, quote={
        **QUOTE, "price_input": 0, "price_cache_read": 0, "price_output": 10_000,
    })
    return run, replace(request, policy={"max_output_tokens": 5})


def _settle_cny(
    session: Session, service: ProviderBudgetService, run: RunRecord,
    receipt: NativeTextBudgetClaimReceipt, *, output: int | None = 2,
) -> bool:
    request = receipt.require_dispatch()
    attempt = NativeTextBudgetAttempt(
        "openai", request.model_id, request.instance_id, request.retry_count,
    )
    usage = None if output is None else NormalizedProviderUsage(1, output, 1, 0, 0)
    with service.native_text_settlement(
        session=session, run=run, attempt=attempt, claim_ids=receipt.claim_ids,
        usage=usage, endpoint_variant=request.endpoint_variant, dispatch_request=request,
    ) as settlement:
        if not settlement.replayed:
            settlement.consume(session, ProviderCallRecord(
                run_id=run.run_id, provider_id="openai", model_id=request.model_id,
                instance_id=request.instance_id, retry_count=request.retry_count,
                tokens_in=1 if usage else 0, tokens_out=output or 0,
            ))
        return settlement.replayed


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
                            "daily_cny": 10.0,
                            "monthly_cny": 100.0,
                        },
                        "spare": {
                            "account_class": "paid",
                            "daily_cny": 5.0,
                            "monthly_cny": 50.0,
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
            "unit": overrides.get("unit", "CNY"),
            "limit_cost": overrides["limit_cost"],
            "reserved_cost": overrides["reserved_cost"],
            "warning_emitted": False,
        }
        with get_session(database_url) as session:
            session.add(ProviderBudgetCounter(**values))
            session.commit()

    # Historical USD occupancy must not count against new CNY limits.
    add_counter(
        scope_key=f"openai:paid:day:{day_start.isoformat()}", period_kind="day", unit="USD",
        limit_cost=1000.0, reserved_cost=500.0,
    )

    with get_session(database_url) as session:
        disabled = service.admin_projection(session=session)
        assert disabled["status"] == "disabled"
        assert disabled["warning_ratio"] == 0.8
        assert disabled["configured_provider_count"] == 2
        assert disabled["missing_provider_ids"] == ["mystery"]
        assert disabled["items"] == []
        setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        setting.enabled = True
        session.flush()
        empty = service.admin_projection(session=session)
        assert len(empty["items"]) == 4
        for item in empty["items"]:
            assert item["unit"] == "CNY"
            assert item["reserved_cost_cny"] == 0.0
            assert item["remaining_cost_cny"] == item["limit_cost_cny"]
            assert item["utilization_ratio"] == 0.0
            assert not item["warning"] and not item["exceeded"]
            start = day_start if item["period_kind"] == "day" else month_start
            assert item["period_start_at"] == start.isoformat()
        assert [connection["provider_id"] for connection in disabled["connections"]] == [
            "mystery",
            "openai",
            "spare",
        ]

    add_counter(
        scope_key=f"cny:openai:paid:day:{day_start.isoformat()}",
        period_kind="day",
        limit_cost=10.0,
        reserved_cost=8.5,
    )
    add_counter(
        scope_key=f"cny:openai:paid:month:{month_start.isoformat()}",
        period_kind="month",
        limit_cost=100.0,
        reserved_cost=50.0,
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
        assert openai_day["reserved_cost_cny"] == 8.5
        assert openai_day["remaining_cost_cny"] == 1.5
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
            f"cny:openai:paid:month:{month_start.isoformat()}",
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
        assert openai_month["remaining_cost_cny"] == 0.0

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
        "providers": {
            "openai": {
                "account_class": "paid",
                "daily_cny": 0.06,
                "monthly_cny": 10.0,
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

    first_run, first_request = _cny_run("run-budget-policy-a")
    with get_session(database_url) as session:
        receipt = service.claim_native_text(
            session=session, run=first_run, provider_id="openai", request=first_request,
        )
        assert receipt is not None
        session.commit()

    second_run, second_request = _cny_run("run-budget-policy-b")
    with get_session(database_url) as session:
        with pytest.raises(ProviderExecutionError) as error:
            service.claim_native_text(
                session=session, run=second_run, provider_id="openai", request=second_request,
            )
        assert error.value.error_code == "provider.budget_exceeded"
        session.rollback()

    edited_config = {
        **config,
        "providers": {
            "openai": {
                "account_class": "paid",
                "daily_cny": 0.2,
                "monthly_cny": 10.0,
            }
        },
    }
    with get_session(database_url) as session:
        setting = session.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        assert setting is not None
        setting.config_json = edited_config
        session.commit()

    with get_session(database_url) as session:
        receipt = service.claim_native_text(
            session=session, run=second_run, provider_id="openai", request=second_request,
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
                        "openai": {"account_class": "paid", "daily_cny": 0.1, "monthly_cny": 0.1}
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


def test_unsupported_probe_cannot_use_usd_budget(tmp_path: Path) -> None:
    from unittest.mock import Mock

    from app.domain.model_capabilities.probes import execute_probe

    url = f"sqlite+pysqlite:///{tmp_path / 'unsupported-probe.sqlite3'}"
    init_schema(url)
    adapter = Mock(provider_id="openai")
    _, request = _budget_run("unsupported-probe")
    try:
        with get_session(url) as session:
            session.add(ServiceSetting(
                setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                setting_kind="runtime", enabled=True, status="ready",
                config_json={"providers": {"openai": {"daily_usd": 1, "monthly_usd": 1}}},
            ))
            session.commit()
        with pytest.raises(ProviderExecutionError) as blocked:
            execute_probe(
                adapter, replace(request, profile_id="vision.probe", execution_kind="vision",
                                 endpoint_variant="responses"),
                budget_database_url=url,
            )
        assert blocked.value.error_code == "provider.budget_configuration_missing"
        assert not blocked.value.retryable
        adapter.execute.assert_not_called()
        with get_session(url) as session:
            assert session.scalar(select(ProviderBudgetClaim)) is None
            assert not _counter_state(session)
    finally:
        dispose_engine(url)


@pytest.mark.parametrize("policy", [
    {"daily_usd": 1, "monthly_usd": 1},
    {"daily_usd": 1, "monthly_usd": 1, "account_class": "test"},
    {"daily_usd": 1, "monthly_usd": 1, "unit": "CNY"},
    {"daily_usd": 1, "daily_cny": 1, "monthly_cny": 1},
    [{"daily_cny": 1, "monthly_cny": 1}],
    {},
])
def test_invalid_policy_never_falls_back_to_connection_budget(
    tmp_path: Path, policy: object,
) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'reject-policy.sqlite3'}"
    init_schema(url)
    run, request = _cny_run("reject-policy")
    try:
        with get_session(url) as session:
            session.add(ServiceSetting(
                setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                setting_kind="runtime", enabled=True, status="ready",
                config_json={"providers": {"openai": policy},
                             "require_provider_configuration": False},
            ))
            session.add(ProviderConnection(
                connection_id="openai", provider_type="openai_compatible", display_name="Fixture",
                metadata_json={"spend_budget": {"daily_usd": 1, "monthly_usd": 1}},
                config_json={"spend_budget": {"daily_cny": 1, "monthly_cny": 1}},
            ))
            session.commit()
            with pytest.raises(ProviderExecutionError) as blocked:
                ProviderBudgetService().claim_native_text(
                    session=session, run=run, request=request, provider_id="openai",
                )
            assert blocked.value.error_code == "provider.budget_configuration_missing"
            assert not blocked.value.retryable
            session.commit()
            assert session.scalar(select(ProviderBudgetClaim)) is None
            assert not _counter_state(session)
    finally:
        dispose_engine(url)


def test_cny_missing_usage_keeps_reservation_and_zero_settlement_can_roll_back(
    tmp_path: Path,
) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'settle-rollback.sqlite3'}"
    init_schema(url)
    service = ProviderBudgetService()
    run, request = _cny_run("settle-rollback")
    try:
        with get_session(url) as session:
            _save_budget_limits(session)
            initial, retry = [service.claim_native_text(
                session=session, run=run, request=replace(request, retry_count=index),
                provider_id="openai",
            ) for index in range(2)]
            assert set(initial.claim_ids).isdisjoint(retry.claim_ids)
            session.commit()
            assert not _settle_cny(session, service, run, initial, output=None)
            session.commit()
            assert not _settle_cny(session, service, run, retry, output=0)
            assert {row[1] for row in _counter_state(session).values()} == {0.05}
            session.rollback()
        with get_session(url) as session:
            assert {row[1] for row in _counter_state(session).values()} == {0.1}
            assert not _settle_cny(session, service, run, retry, output=0)
            assert _settle_cny(session, service, run, retry)
            session.commit()
            assert {row[1] for row in _counter_state(session).values()} == {0.05}
            claims = list(session.scalars(select(ProviderBudgetClaim)))
            assert len(claims) == 4
            assert all(row.status == "reconciled" and row.actual_cost == (
                None if row.claim_id in initial.claim_ids else 0.0
            ) for row in claims)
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
    setting.config_json = {"providers": {"openai": {"daily_cny": day, "monthly_cny": month}}}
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
    run, request = _cny_run("prior-reservation")
    try:
        with get_session(url) as session:
            session.add(Site(site_id="site_alpha", name="Fixture", status="active"))
            _save_budget_limits(session)
            if existing_counter:
                service.claim_native_text(
                    session=session, run=run, request=request,
                    provider_id="openai",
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
            failed_run.policy_json = run.policy_json
            failed_run.execution_kind = run.execution_kind
            reject_request = replace(request, run_id=failed_run.run_id, site_id=failed_run.site_id)
            with pytest.raises(ProviderExecutionError) as error:
                service.claim_native_text(
                    session=session, run=failed_run, request=reject_request,
                    provider_id="openai",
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
    run, request = _cny_run("fixture-denied")  # hashed claim IDs used to sort month first
    try:
        with get_session(url) as session:
            _save_budget_limits(session, day=0.05, month=0.05)
            first = service.claim_native_text(
                session=session, run=run, request=request,
                provider_id="openai",
            )
            assert first is not None
            session.commit()
            before = _counter_state(session)
        for instant in (clock[0], datetime(2027, 1, 1, 0, 1, tzinfo=UTC)):
            clock[0] = instant
            with get_session(url) as session:
                replay = service.claim_native_text(
                    session=session, run=run, request=request,
                    provider_id="openai",
                )
                assert replay.replayed and replay.dispatch_request is None
                assert replay.claim_ids == first.claim_ids
                claims = {r.claim_id: r.period_kind for r in session.scalars(
                    select(ProviderBudgetClaim),
                )}
                assert [claims[key] for key in replay.claim_ids] == ["day", "month"]
                session.commit()
                assert _counter_state(session) == before
        with get_session(url) as session:
            next_run, next_request = _cny_run("new-period")
            fresh = service.claim_native_text(
                session=session, run=next_run, request=next_request, provider_id="openai",
            )
            assert set(fresh.claim_ids).isdisjoint(first.claim_ids)
            assert not _settle_cny(session, service, run, first)
            session.commit()
            after = _counter_state(session)
            assert len(after) == 4
            assert {after[key][1] for key in before} == {0.02}
            assert {after[key][1] for key in after.keys() - before.keys()} == {0.05}
    finally:
        dispose_engine(url)


def test_reconcile_locks_counters_before_claims_and_ignores_stale_claims(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'settle-stale.sqlite3'}"
    init_schema(url)
    service = ProviderBudgetService()
    run, request = _cny_run("run-reconcile-stale")
    try:
        with get_session(url) as session:
            _save_budget_limits(session)
            first = service.claim_native_text(
                session=session, run=run, request=request,
                provider_id="openai",
            )
            assert first is not None
            session.commit()
        with get_session(url) as stale, get_session(url) as current:
            # Keep both row types in the stale identity map, with no pending writes.
            stale_claims = list(stale.scalars(select(ProviderBudgetClaim)))
            stale_counters = list(stale.scalars(select(ProviderBudgetCounter)))
            assert not _settle_cny(current, service, run, first)
            current.commit()

            lock_reads: list[str] = []

            def capture_lock(state: ORMExecuteState) -> None:
                sql = str(state.statement.compile(dialect=postgresql.dialect()))
                if "FOR UPDATE" in sql:
                    lock_reads.append(sql)

            event.listen(stale, "do_orm_execute", capture_lock)
            reversed_pair = replace(first, claim_ids=first.claim_ids[::-1])
            assert _settle_cny(stale, service, run, reversed_pair, output=0)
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
    run, request = _cny_run("uncommitted-first-reservation")
    try:
        with get_session(url) as session:
            _save_budget_limits(session)
        with get_session(url) as session:
            receipt = service.claim_native_text(
                session=session, run=run, request=request,
                provider_id="openai",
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
            run, request = _cny_run("stale-first")
            assert service.claim_native_text(
                session=session, run=run, request=request,
                provider_id="openai",
            ) is not None
            session.commit()
        with get_session(url) as stale, get_session(url) as current:
            stale_counters = list(stale.scalars(select(ProviderBudgetCounter)))
            assert [r.reserved_cost for r in stale_counters] == [0.05, 0.05]
            run, request = _cny_run("stale-second")
            assert service.claim_native_text(
                session=current, run=run, request=request,
                provider_id="openai",
            ) is not None
            current.commit()
            run, request = _cny_run("stale-third")
            with pytest.raises(ProviderExecutionError) as error:
                service.claim_native_text(
                    session=stale, run=run, request=request,
                    provider_id="openai",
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
        run, request = _cny_run(f"concurrent-{0 if same_dispatch else index}")
        with get_session(url) as session:
            barrier.wait(timeout=10)
            try:
                receipt = service.claim_native_text(
                    session=session, run=run, request=request,
                    provider_id="openai",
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
    run, request = _cny_run("daily-warning-only")
    try:
        with get_session(url) as session:
            _save_budget_limits(session, day=0.06, month=10)
            receipt = service.claim_native_text(
                session=session, run=run, request=request,
                provider_id="openai",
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
def test_cny_budget_rejects_foreign_units_before_replay_or_settlement(
    tmp_path: Path, foreign_row: str,
) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'budget-units.sqlite3'}"
    init_schema(url)
    service = ProviderBudgetService()
    run, request = _cny_run("unit-mismatch")
    try:
        with get_session(url) as session:
            _save_budget_limits(session)
            receipt = service.claim_native_text(
                session=session, run=run, request=request,
                provider_id="openai",
            )
            assert receipt is not None
            claims = {r.period_kind: r for r in session.scalars(select(ProviderBudgetClaim))}
            assert {r.unit for r in claims.values()} == {"CNY"}
            counter = session.get(ProviderBudgetCounter, claims["month"].scope_key)
            assert counter is not None and counter.unit == "CNY"
            # A damaged CNY key must never authorize a write to a USD row.
            if foreign_row == "claim":
                claims["month"].unit = "USD"
            else:
                counter.unit = "USD"
            session.commit()
            before = _counter_state(session)
        with get_session(url) as session:
            with pytest.raises(ProviderExecutionError, match="non-CNY record"):
                service.claim_native_text(
                    session=session, run=run, request=request,
                    provider_id="openai",
                )
            with pytest.raises(ProviderExecutionError, match="inconsistent CNY budget evidence"):
                _settle_cny(session, service, run, receipt)
            if foreign_row == "counter":
                new_run, new_request = _cny_run("new-cny-reservation")
                with pytest.raises(ProviderExecutionError, match="non-CNY record"):
                    service.claim_native_text(
                        session=session, run=new_run, request=new_request,
                        provider_id="openai",
                    )
            session.commit()
        with get_session(url) as session:
            assert _counter_state(session) == before
            claims = list(session.scalars(select(ProviderBudgetClaim)))
            assert {r.claim_id for r in claims} == set(receipt.claim_ids)
            assert all(r.status == "claimed" and r.actual_cost is None for r in claims)
    finally:
        dispose_engine(url)
