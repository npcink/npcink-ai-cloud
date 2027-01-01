from __future__ import annotations

from collections.abc import Iterator
from copy import copy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.providers.base import ProviderExecutionError, ProviderExecutionResult
from app.adapters.providers.compatibility import NormalizedProviderUsage
from app.adapters.repositories.commercial_repository import CommercialRepository
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.adapters.repositories.stats_repository import StatsRepository
from app.core.db import dispose_engine, get_session, init_schema
from app.core.models import (
    Account,
    AccountEntitlementSnapshot,
    AccountSubscription,
    CreditLedgerEntry,
    FirstConnectionBonus,
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderCallRecord,
    RunRecord,
    ServiceSetting,
    UsageMeterEvent,
)
from app.domain.catalog.pricing import NATIVE_BUDGET_DAY_CLAIM_ID, CnyTextCostEstimate
from app.domain.commercial.service import CommercialService
from app.domain.routing.models import FROZEN_TEXT_ROUTES, RoutingCandidate
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
    NativeTextBudgetAttempt,
    NativeTextBudgetClaimReceipt,
    NativeTextBudgetSettlement,
    ProviderBudgetService,
)
from app.domain.runtime.provider_execution import (
    ProviderCallEvidenceCommand,
    RuntimeProviderExecutionService,
)
from app.domain.runtime.service import RuntimeService
from tests.conftest import seed_site_auth
from tests.domain.test_commercial_credit_repository import _create_payment_order
from tests.domain.test_native_provider_budget import (
    native_request,
    reserve,
    seed_historical_usd_pair,
    seed_native_budget,
)
from tests.domain.test_native_text_pricing import QUOTE, USAGE
from tests.domain.test_runtime_provider_execution import create_run

RUN_ID = "run-native-call-metering"
COMMAND = ProviderCallEvidenceCommand(
    provider_id="fixture-provider", model_id="fixture-model", instance_id="fixture-instance",
    region="fixture-region", latency_ms=27, tokens_in=USAGE.total_input_tokens,
    tokens_out=USAGE.output_tokens, cost=0, retry_count=0, fallback_used=False,
)
USAGE_CONTEXT = {
    "input_tokens_uncached": USAGE.uncached_input_tokens,
    "cache_read_tokens": USAGE.cache_read_tokens,
}


def seed_metering_run(url: str) -> None:
    seed_site_auth(url, site_id="site_alpha")
    with get_session(url) as session:
        subscription = session.scalars(select(AccountSubscription)).one()
        run = create_run(RuntimeRepository(session), run_id=RUN_ID)
        run.account_id = subscription.account_id
        run.subscription_id = subscription.subscription_id
        run.plan_version_id = subscription.plan_version_id
        session.commit()


@pytest.fixture
def database_url(tmp_path: Path) -> Iterator[str]:
    url = f"sqlite+pysqlite:///{tmp_path / 'native-call-metering.sqlite3'}"
    init_schema(url)
    seed_metering_run(url)
    try:
        yield url
    finally:
        dispose_engine(url)


def _deny_fx(monkeypatch: pytest.MonkeyPatch) -> None:
    original_get = Session.get

    def no_fx_lookup(self: Session, entity: Any, ident: Any, *args: Any, **kwargs: Any) -> Any:
        assert (entity, ident) != (ServiceSetting, "commercial_accounting_fx"), "FX row read"
        return original_get(self, entity, ident, *args, **kwargs)

    monkeypatch.setattr(Session, "get", no_fx_lookup)


def _record(
    session: Session, commercial: CommercialService, command: ProviderCallEvidenceCommand,
    context: dict[str, object] | None = None,
) -> ProviderCallRecord:
    run = session.get(RunRecord, RUN_ID)
    assert run is not None
    return RuntimeProviderExecutionService(usage_recorder=commercial).record_provider_call(
        repository=RuntimeRepository(session), run=run, command=command, usage_context=context,
    )


def seed_legacy_amounts(
    session: Session, run: RunRecord, call: ProviderCallRecord, *, usd: float, cny: float | None,
) -> None:
    """Insert fixed historical meters, never reprice them using current settings."""
    call.cost = usd
    payload = {"cost_usd": usd}
    if cny is not None:
        payload["cost_cny"] = cny
    for key, amount, currency in (("cost", usd, "USD"), ("cost_cny", cny, "CNY")):
        if amount is not None:
            session.add(UsageMeterEvent(
                site_id=run.site_id, account_id=run.account_id, subscription_id=run.subscription_id,
                plan_version_id=run.plan_version_id, run_id=run.run_id, provider_call_id=call.id,
                ability_family=run.ability_family, channel=run.channel,
                execution_kind=run.execution_kind,
                event_kind="provider_call", meter_key=key, quantity=amount, currency=currency,
                dedupe_key=f"provider_call:{call.id}:{key}", payload_json=payload,
            ))
    session.flush()


def _events(session: Session, call_id: int) -> dict[str, UsageMeterEvent]:
    events = list(session.scalars(select(UsageMeterEvent).where(
        UsageMeterEvent.provider_call_id == call_id,
    )))
    by_meter = {event.meter_key: event for event in events}
    assert len(by_meter) == len(events), "duplicate provider meter for the same call"
    return by_meter


def _entitlements(session: Session) -> tuple[object, ...]:
    snapshot = session.scalars(select(AccountEntitlementSnapshot)).one()
    return (
        snapshot.id, snapshot.plan_version_id, snapshot.entitlements_json, snapshot.budgets_json,
        snapshot.concurrency_json, snapshot.policy_json, snapshot.site_limit,
    )


def test_native_and_legacy_costs_stay_separate_on_replay_and_readback(
    database_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    commercial = CommercialService(database_url)
    with get_session(database_url) as session:
        entitlements_before = _entitlements(session)
        old = _record(session, commercial, COMMAND, {
            **USAGE_CONTEXT, "native_text_cost": "spoofed-legacy-context",
            "cost_estimate_mode": "cache_rates",
        })
        seed_legacy_amounts(
            session, session.get_one(RunRecord, RUN_ID), old, usd=0.000273, cny=0.001966,
        )
        old_id = old.id
        prior = _events(session, old_id)
        assert "native_text_cost" not in prior["provider_calls"].payload_json
        old_costs = [
            (prior[key].id, prior[key].quantity, prior[key].currency, prior[key].payload_json)
            for key in ("cost", "cost_cny")
        ]
        assert [(amount, currency) for _, amount, currency, _ in old_costs] == [
            (0.000273, "USD"), (0.001966, "CNY"),
        ]
        session.commit()

    _deny_fx(monkeypatch)
    budget = ProviderBudgetService()
    with get_session(database_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        command, receipt = reserve_bound(session, budget)
        new = finish_bound(session, commercial, budget, command, receipt)
        new_id = new.id
        assert new.cost == 0
        session.commit()

    with get_session(database_url) as session:
        run = session.get(RunRecord, RUN_ID)
        old = session.get(ProviderCallRecord, old_id)
        new = session.get(ProviderCallRecord, new_id)
        assert run is not None and old is not None and new is not None
        # Same persisted IDs, including an untyped replay by the current legacy caller.
        for call in (new, old):
            commercial.record_provider_call_usage(session=session, run=run, provider_call=call)
        assert finish_bound(session, commercial, budget, command, receipt, usage=None).id == new_id
        session.commit()

        prior = _events(session, old_id)
        assert old.cost == 0.000273
        assert [
            (prior[key].id, prior[key].quantity, prior[key].currency, prior[key].payload_json)
            for key in ("cost", "cost_cny")
        ] == old_costs
        native = _events(session, new_id)
        assert native["provider_calls"].payload_json["native_text_cost"] == {
            "estimate_mode": "cache_rates", NATIVE_BUDGET_DAY_CLAIM_ID: receipt.claim_ids[0],
        }
        assert native["cost_cny"].quantity == 0.001820 and native["cost_cny"].currency == "CNY"
        assert "cost" not in native
        for key in ("provider_calls", "cost_cny"):
            payload = native[key].payload_json
            assert not {"cost_usd", "accounting_fx", "cost_estimate_mode"} & payload.keys()
        assert {k: v.quantity for k, v in native.items() if k != "cost_cny"} == {
            "provider_calls": 1, "tokens_in": 1000, "tokens_out": 100, "tokens_total": 1100,
            "input_tokens_uncached": 500, "cache_read_tokens": 500,
        }
        credits = list(session.scalars(select(CreditLedgerEntry).where(
            CreditLedgerEntry.provider_call_id.in_([new_id, old_id]),
        ).order_by(CreditLedgerEntry.provider_call_id)))
        assert [credit.provider_call_id for credit in credits] == [new_id]
        assert credits[0].source_type == "provider_usage"
        assert credits[0].ai_credit_delta == -0.24
        assert _entitlements(session) == entitlements_before
        claims = session.scalars(select(ProviderBudgetClaim))
        assert {claim.status for claim in claims} == {"reconciled"}
        assert commercial._aggregate_accounting_costs([*prior.values(), *native.values()]) == {
            "cost_cny": 0.003786, "cost_cny_snapshot_missing_count": 0,
            "cost_cny_known_count": 2, "cost_cny_unknown_count": 0,
        }
        now = datetime.now(UTC)
        metrics = StatsRepository(session).aggregate_provider_calls_window(
            start_at=now - timedelta(minutes=5), end_at=now + timedelta(minutes=5),
        )
        assert (metrics["calls_total"], metrics["tokens_in_total"]) == (2, 2000)
        assert "cost_total" not in metrics


@pytest.mark.parametrize("cost", [0, 0.000273])
def test_unsettled_call_keeps_usage_without_reading_fx(
    database_url: str, monkeypatch: pytest.MonkeyPatch, cost: float,
) -> None:
    _deny_fx(monkeypatch)
    commercial = CommercialService(database_url)
    with get_session(database_url) as session:
        call = _record(session, commercial, replace(COMMAND, cost=cost), USAGE_CONTEXT)
        call_id = call.id
        session.commit()

    with get_session(database_url) as session:
        assert session.get_one(ProviderCallRecord, call_id).cost == 0
        events = _events(session, call_id)
        assert {key: event.quantity for key, event in events.items()} == {
            "provider_calls": 1, "tokens_in": 1000, "tokens_out": 100, "tokens_total": 1100,
            "input_tokens_uncached": 500, "cache_read_tokens": 500,
        }
        assert commercial._aggregate_accounting_costs(list(events.values())) == {
            "cost_cny": 0, "cost_cny_snapshot_missing_count": 0,
            "cost_cny_known_count": 0, "cost_cny_unknown_count": 1,
        }
        credits = session.scalars(select(CreditLedgerEntry).where(
            CreditLedgerEntry.provider_call_id == call_id,
        ))
        assert not list(credits)


def test_legacy_replay_does_not_backfill_absent_cny_snapshot(
    database_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    commercial = CommercialService(database_url)
    with get_session(database_url) as session:
        call = _record(session, commercial, COMMAND)
        call_id = call.id
        # Reproduce historical evidence with only a USD event, not an FX conversion today.
        seed_legacy_amounts(
            session, session.get_one(RunRecord, RUN_ID), call, usd=0.000273, cny=None,
        )
        session.commit()

    _deny_fx(monkeypatch)
    with get_session(database_url) as session:
        run = session.get(RunRecord, RUN_ID)
        call = session.get(ProviderCallRecord, call_id)
        assert run is not None and call is not None
        commercial.record_provider_call_usage(session=session, run=run, provider_call=call)
        events = _events(session, call_id)
        assert commercial._aggregate_accounting_costs(list(events.values())) == {
            "cost_cny": 0, "cost_cny_snapshot_missing_count": 1,
            "cost_cny_known_count": 0, "cost_cny_unknown_count": 1,
        }


@pytest.mark.parametrize("evidence", [
    "ordinary-command", "amount-only", "empty", "unrelated", "unsettled", "other-period",
    "new-row-after-settlement", "same-row-after-settlement",
])
def test_legacy_recorders_cannot_inject_native_cost(
    database_url: str, monkeypatch: pytest.MonkeyPatch, evidence: str,
) -> None:
    _deny_fx(monkeypatch)
    commercial = CommercialService(database_url)
    budget = ProviderBudgetService()
    amount = CnyTextCostEstimate(0.4444, "cache_rates")
    with get_session(database_url) as session:
        run = session.get_one(RunRecord, RUN_ID)
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        command, receipt = reserve_bound(session, budget)
        settled = evidence.endswith("after-settlement")
        original = finish_bound(session, commercial, budget, command, receipt) if settled else None
        session.commit()
        original_budget = _budget_evidence(session)
        if evidence == "ordinary-command":
            with pytest.raises(TypeError, match="native_text_cost"):
                _record(session, commercial, replace(COMMAND, native_text_cost=amount))
        else:
            obsolete = {"native_text_cost": amount}
            if evidence != "amount-only":
                obsolete["native_budget_claim_id"] = {
                    "empty": "", "unrelated": "not-a-claim", "other-period": receipt.claim_ids[1],
                }.get(evidence, receipt.claim_ids[0])
            # Even a plausible day ID cannot authorize a different call.
            with pytest.raises(TypeError, match="native_text_cost"), session.begin_nested():
                row = original if evidence == "same-row-after-settlement" else RuntimeRepository(
                    session,
                ).record_provider_call(
                    run_id=run.run_id, provider_id=command.provider_id, model_id=command.model_id,
                    instance_id=command.instance_id, region=command.region, latency_ms=1,
                    tokens_in=1000, tokens_out=100, cost=0, retry_count=0, fallback_used=False,
                )
                assert row is not None
                commercial.record_provider_call_usage(
                    session=session, run=run, provider_call=row, **obsolete,
                )
        session.commit()
        assert _budget_evidence(session) == original_budget
        if original is not None:
            assert_single_native_write(session, original)
        else:
            assert not list(session.scalars(select(ProviderCallRecord)))
            assert not list(session.scalars(select(UsageMeterEvent)))
            assert not list(session.scalars(select(CreditLedgerEntry)))


@pytest.mark.parametrize("estimate,replayed,cost", [
    (None, False, 0), (None, True, 0), (CnyTextCostEstimate(0.00182, "cache_rates"), False, 0.1),
    *((CnyTextCostEstimate(amount, "cache_rates"), False, 0)
      for amount in (float("nan"), float("inf"), -1, 1e-10, 4_000_001)),
])
def test_commercial_rejects_non_billable_settlement_before_metering(
    database_url: str, estimate: CnyTextCostEstimate | None, replayed: bool, cost: float,
) -> None:
    commercial = CommercialService(database_url)
    with get_session(database_url) as session:
        run = session.get_one(RunRecord, RUN_ID)
        with pytest.raises(ValueError), session.begin_nested():
            row = RuntimeRepository(session).record_provider_call(
                run_id=run.run_id, provider_id=COMMAND.provider_id, model_id=COMMAND.model_id,
                instance_id=COMMAND.instance_id, region=COMMAND.region, latency_ms=1,
                tokens_in=1000, tokens_out=100, cost=cost, retry_count=0, fallback_used=False,
            )
            commercial.record_provider_call_usage(
                session=session, run=run, provider_call=row,
                native_settlement=NativeTextBudgetSettlement("day-fixture", estimate, replayed),
            )
        session.commit()
        assert not list(session.scalars(select(ProviderCallRecord)))
        assert not list(session.scalars(select(UsageMeterEvent)))
        assert not list(session.scalars(select(CreditLedgerEntry)))


def test_native_meter_consumes_only_original_live_settlement(
    database_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _deny_fx(monkeypatch)
    commercial = CommercialService(database_url)
    budget = ProviderBudgetService()
    record_usage = commercial.record_provider_call_usage
    captured = []

    def intercept(*, session, provider_call, native_settlement, **kwargs):
        captured.append(native_settlement)
        with (
            get_session(database_url) as other_session,
            pytest.raises(ValueError, match="original unused settlement"),
        ):
            record_usage(session=other_session, provider_call=provider_call,
                         native_settlement=native_settlement, **kwargs)
        with pytest.raises(ValueError, match="original unused settlement"):
            record_usage(session=session, provider_call=provider_call,
                         native_settlement=copy(native_settlement), **kwargs)
        instance = provider_call.instance_id
        provider_call.instance_id = "other-instance"
        with pytest.raises(ValueError, match="original unused settlement"):
            record_usage(session=session, provider_call=provider_call,
                         native_settlement=native_settlement, **kwargs)
        provider_call.instance_id = instance
        record_usage(session=session, provider_call=provider_call,
                     native_settlement=native_settlement, **kwargs)
        with pytest.raises(ValueError, match="original unused settlement"):
            record_usage(session=session, provider_call=provider_call,
                         native_settlement=native_settlement, **kwargs)

    monkeypatch.setattr(commercial, "record_provider_call_usage", intercept)
    with get_session(database_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        command, receipt = reserve_bound(session, budget)
        call = finish_bound(session, commercial, budget, command, receipt)
        run = session.get_one(RunRecord, RUN_ID)
        with pytest.raises(ValueError, match="live dispatched settlement"):
            record_usage(
                session=session, run=run, provider_call=call, native_settlement=captured[0],
            )
        assert finish_bound(session, commercial, budget, command, receipt).id == call.id
        assert len(captured) == 1
        session.commit()
        assert_single_native_write(session, call)


@pytest.mark.parametrize("corruption", ["wrong-parent", "wrong-tokens", "unused", "skipped"])
def test_native_bad_or_unused_metering_leaves_original_claims(
    database_url: str, monkeypatch: pytest.MonkeyPatch, corruption: str,
) -> None:
    _deny_fx(monkeypatch)
    commercial = CommercialService(database_url)
    budget = ProviderBudgetService()
    record_usage = commercial.record_provider_call_usage
    with get_session(database_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        command, receipt = reserve_bound(session, budget)
        run = session.get_one(RunRecord, RUN_ID)
        other = create_run(RuntimeRepository(session), run_id="wrong-meter-parent")
        session.commit()
        before = _budget_evidence(session)

        def intercept(**kwargs: Any) -> None:
            if corruption == "skipped":
                return
            if corruption == "wrong-parent":
                kwargs["run"] = other
            if corruption == "wrong-tokens":
                kwargs["provider_call"].tokens_in = 88888
            record_usage(**kwargs)

        with monkeypatch.context() as patched:
            patched.setattr(commercial, "record_provider_call_usage", intercept)
            with pytest.raises(ValueError, match="native CNY"):
                if corruption == "unused":
                    with budget.native_text_settlement(
                        session=session,
                        run=run,
                        claim_ids=receipt.claim_ids,
                        usage=USAGE,
                        attempt=NativeTextBudgetAttempt(
                            command.provider_id,
                            command.model_id,
                            command.instance_id,
                            0,
                        ),
                        dispatch_request=receipt.dispatch_request,
                        endpoint_variant="responses",
                    ):
                        pass
                else:
                    finish_bound(session, commercial, budget, command, receipt)
        session.commit()
        assert _budget_evidence(session) == before
        assert not list(session.scalars(select(ProviderCallRecord)))
        assert not list(session.scalars(select(UsageMeterEvent)))
        assert not list(session.scalars(select(CreditLedgerEntry)))
        call = finish_bound(session, commercial, budget, command, receipt)
        assert_single_native_write(session, call)


def reserve_bound(
    session: Session, budget: ProviderBudgetService, *, quote: dict[str, object] = QUOTE,
    retry: int = 0,
) -> tuple[ProviderCallEvidenceCommand, NativeTextBudgetClaimReceipt]:
    run = session.get_one(RunRecord, RUN_ID)
    shaped, request = native_request(RUN_ID, quote=quote)
    run.policy_json = shaped.policy_json
    request = replace(request, site_id=run.site_id, retry_count=retry)
    command = replace(
        COMMAND, provider_id="openai", model_id=request.model_id, instance_id=request.instance_id,
        retry_count=retry,
    )
    result = reserve(session, run, request, budget)
    assert not result.replayed and result.dispatch_request is not None
    return command, result


def finish_bound(
    session: Session, commercial: CommercialService, budget: ProviderBudgetService,
    command: ProviderCallEvidenceCommand, receipt: NativeTextBudgetClaimReceipt,
    usage: NormalizedProviderUsage | None = USAGE,
) -> ProviderCallRecord:
    candidate = RoutingCandidate(command.provider_id, command.model_id, command.instance_id,
                                 "responses", command.region, 100, "healthy")
    bogus = {"provider_id": "spoofed", "reasoning_tokens": 999, "cache_read_tokens": 99,
             "cost": 99, "raw": "spoofed", "platform_absorbed_text_fault": True}
    outcome: ProviderExecutionResult | ProviderExecutionError
    if command.error_code:
        outcome = ProviderExecutionError(
            command.error_code, "synthetic failure", reported_usage=usage, usage_context=bogus,
            tokens_in=command.tokens_in, tokens_out=command.tokens_out, cost=99,
        )
    else:
        outcome = ProviderExecutionResult(
            output=bogus, latency_ms=command.latency_ms, tokens_in=command.tokens_in,
            tokens_out=command.tokens_out, cost=99, reported_usage=usage,
            cache_read_tokens=99, reasoning_tokens=999,
        )
    return RuntimeProviderExecutionService(usage_recorder=commercial).record_native_text_call(
        repository=RuntimeRepository(session), run=session.get_one(RunRecord, RUN_ID),
        budget=budget, candidate=candidate, receipt=receipt, outcome=outcome,
        retry_count=command.retry_count, fallback_used=command.fallback_used,
    )


def assert_single_native_write(session: Session, call: ProviderCallRecord) -> None:
    assert list(session.scalars(select(ProviderCallRecord))) == [call]
    events = _events(session, call.id)
    assert "cost" not in events
    assert events["cost_cny"].quantity == 0.00182
    assert events["cost_cny"].currency == "CNY"
    assert events["cache_read_tokens"].quantity == 500
    payload = events["provider_calls"].payload_json
    assert payload["provider_id"] == call.provider_id
    assert payload["error_code"] == call.error_code
    assert {"raw", "cost", "cost_usd", "reasoning_tokens"}.isdisjoint(payload)
    credits = list(session.scalars(select(CreditLedgerEntry).where(
        CreditLedgerEntry.provider_call_id == call.id,
    )))
    if call.error_code == "provider.timeout":
        assert not credits
        return
    assert len(credits) == 1 and credits[0].source_type == "provider_usage"
    assert credits[0].ai_credit_delta == -0.24


@pytest.mark.parametrize("error", [None, "provider.timeout"])
def test_native_bound_cost_settles_original_period_and_never_charges_twice(
    database_url: str, monkeypatch: pytest.MonkeyPatch, error: str | None,
) -> None:
    _deny_fx(monkeypatch)
    clock = [datetime(2026, 12, 31, 23, 59, tzinfo=UTC)]
    budget = ProviderBudgetService(now_factory=lambda: clock[0])
    commercial = CommercialService(database_url)
    with get_session(database_url) as session:
        before = _entitlements(session)
        old_run, _ = native_request("unchanged-usd-inflight")
        seed_historical_usd_pair(session, old_run, now=clock[0])
        seed_native_budget(session, daily_cny=0.0001, monthly_cny=0.0001)
        command, receipt = reserve_bound(session, budget)
        ids, reserved = receipt.claim_ids, receipt.estimated_cost_cny
        assert reserved < 0.0001
        session.commit()
        clock[0] += timedelta(minutes=2)
        # Original receipts settle without a current policy or route lookup.
        setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        session.delete(setting)
        session.commit()
        command = replace(command, error_code=error)
        call = finish_bound(session, commercial, budget, command, receipt)
        # Same pair, different evidence and reversed IDs: keep the first result.
        duplicate = finish_bound(
            session, commercial, budget, replace(command, latency_ms=300),
            replace(receipt, claim_ids=ids[::-1]),
        )
        assert duplicate.id == call.id
        assert receipt.dispatch_request is not None
        expected_latency = receipt.dispatch_request.timeout_ms if error else command.latency_ms
        assert duplicate.latency_ms == call.latency_ms == expected_latency
        assert call.cost == 0 and call.error_code == error
        call_id = call.id
        session.commit()
    with get_session(database_url) as session:
        call = finish_bound(session, commercial, budget, command, receipt)
        assert call.id == call_id
        assert_single_native_write(session, call)
        event = _events(session, call.id)["provider_calls"]
        assert event.payload_json["native_text_cost"][NATIVE_BUDGET_DAY_CLAIM_ID] == ids[0]
        for counter in session.scalars(select(ProviderBudgetCounter)):
            assert counter.period_start_at.year == 2026 and counter.period_start_at.month == 12
            if counter.unit == "CNY":
                assert counter.limit_cost == 0.0001 and counter.reserved_cost == 0.00182
            else:
                assert counter.limit_cost == 1 and counter.reserved_cost == 0.05
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 4
        assert {(r.unit, r.status, r.actual_cost) for r in claims} == {
            ("CNY", "reconciled", 0.00182), ("USD", "claimed", None),
        }
        assert _entitlements(session) == before


@pytest.mark.parametrize(("kind", "usage", "amount"), [
    ("missing", None, None),
    ("empty", NormalizedProviderUsage(0, 0, 0, 0, 0), None),
    ("bad-split", replace(USAGE, uncached_input_tokens=400), None),
    ("bad-reasoning", replace(USAGE, reasoning_tokens=101), None),
    ("bool-reasoning", replace(USAGE, reasoning_tokens=True), None),
    ("too-large", replace(USAGE, output_tokens=2**31 - 1), None),
    ("free", USAGE, 0.0),
    ("micro", NormalizedProviderUsage(1, 0, 0, 1, 0), 0.00000004),
])
def test_bound_native_missing_usage_and_exact_zero_are_not_equivalent(
    database_url: str, monkeypatch: pytest.MonkeyPatch, kind: str,
    usage: NormalizedProviderUsage | None, amount: float | None,
) -> None:
    _deny_fx(monkeypatch)
    budget = ProviderBudgetService()
    commercial = CommercialService(database_url)
    quote = {**QUOTE, "price_input": 0, "price_output": 0, "price_cache_read": 0}
    if kind != "free":
        quote = QUOTE
    with get_session(database_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        # Conflicting legacy token fields cannot price an unreported attempt.
        command, receipt = reserve_bound(session, budget, quote=quote)
        reserved = receipt.estimated_cost_cny
        if kind == "missing":
            session.get_one(RunRecord, RUN_ID).ability_family = "vision"
        call = finish_bound(session, commercial, budget, command, receipt, usage)
        events = _events(session, call.id)
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2
        assert all(r.actual_cost == amount and r.status == "reconciled" for r in claims)
        assert "cost" not in events
        if amount is None:
            assert (call.tokens_in, call.tokens_out, call.cost) == (0, 0, 0)
            assert set(events) == {"provider_calls"}
            assert not list(session.scalars(select(CreditLedgerEntry).where(
                CreditLedgerEntry.provider_call_id == call.id,
            )))
            evidence = events["provider_calls"].payload_json["native_text_cost"]
            assert evidence["estimate_mode"] == "usage_missing"
        else:
            assert events["cost_cny"].quantity == amount
        counters = list(session.scalars(select(ProviderBudgetCounter)))
        assert len(counters) == 2
        assert all(r.reserved_cost == (reserved if amount is None else amount) for r in counters)


def test_native_release_requires_no_dispatch_and_does_not_create_call_or_credits(
    database_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _deny_fx(monkeypatch)
    budget = ProviderBudgetService()
    commercial = CommercialService(database_url)
    with get_session(database_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        command, receipt = reserve_bound(session, budget)
        ids, reserved = receipt.claim_ids, receipt.estimated_cost_cny
        assert reserved > 0
        attempt = NativeTextBudgetAttempt(
            command.provider_id, command.model_id, command.instance_id, command.retry_count,
        )
        run = session.get_one(RunRecord, RUN_ID)
        for pair in (ids, ids[::-1]):
            budget.release_native_text_before_dispatch(
                session=session, run=run, attempt=attempt, claim_ids=pair,
            )
        with pytest.raises(ProviderExecutionError, match="different disposition"):
            finish_bound(session, commercial, budget, command, receipt)
        session.commit()
        assert not list(session.scalars(select(ProviderCallRecord)))
        assert not list(session.scalars(select(UsageMeterEvent)))
        assert not list(session.scalars(select(CreditLedgerEntry).where(
            CreditLedgerEntry.provider_call_id.is_not(None),
        )))
        assert {r.reserved_cost for r in session.scalars(select(ProviderBudgetCounter))} == {0.0}
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2
        assert {(r.status, r.actual_cost) for r in claims} == {("released", 0.0)}


def test_native_distinct_retry_settles_each_attempt_once(
    database_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _deny_fx(monkeypatch)
    budget = ProviderBudgetService()
    commercial = CommercialService(database_url)
    with get_session(database_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        run = session.get_one(RunRecord, RUN_ID)
        commercial.record_run_acceptance(session=session, run=run)
        first, receipt = reserve_bound(session, budget)
        retry, retry_receipt = reserve_bound(session, budget, retry=1)
        assert set(receipt.claim_ids).isdisjoint(retry_receipt.claim_ids)
        earlier = finish_bound(
            session, commercial, budget, replace(first, error_code="provider.timeout"), receipt,
        )
        later = finish_bound(session, commercial, budget, retry, retry_receipt)
        assert earlier.id != later.id and later.retry_count == 1
        reversed_retry = replace(retry_receipt, claim_ids=retry_receipt.claim_ids[::-1])
        assert finish_bound(session, commercial, budget, retry, reversed_retry).id == later.id
        assert len(list(session.scalars(select(ProviderCallRecord)))) == 2
        counters = session.scalars(select(ProviderBudgetCounter))
        assert {r.reserved_cost for r in counters} == {0.00364}
        costs = list(session.scalars(
            select(UsageMeterEvent).where(UsageMeterEvent.meter_key == "cost_cny"),
        ))
        assert [r.quantity for r in costs] == [0.00182, 0.00182]
        # Both supplier costs survive; only the successful attempt debits credits.
        rows = list(session.scalars(select(CreditLedgerEntry).where(
            CreditLedgerEntry.run_id == RUN_ID,
        )))
        assert [(r.provider_call_id, r.ai_credit_delta) for r in rows] == [(later.id, -0.24)]


def _budget_evidence(session: Session) -> tuple[list[object], list[object]]:
    counters = list(session.execute(select(
        ProviderBudgetCounter.scope_key, ProviderBudgetCounter.unit,
        ProviderBudgetCounter.reserved_cost, ProviderBudgetCounter.limit_cost,
        ProviderBudgetCounter.warning_emitted,
    ).order_by(ProviderBudgetCounter.scope_key)))
    claims = list(session.execute(select(
        ProviderBudgetClaim.claim_id, ProviderBudgetClaim.unit, ProviderBudgetClaim.status,
        ProviderBudgetClaim.actual_cost, ProviderBudgetClaim.scope_key,
        ProviderBudgetClaim.reserved_cost, ProviderBudgetClaim.reconciled_at,
    ).order_by(ProviderBudgetClaim.claim_id)))
    return list(counters), list(claims)


@pytest.mark.parametrize("corruption", [
    "missing-counter", "missing-claim", "duplicate", "one-id", "spliced", "usd-pair",
    "counter-unit", "claim-unit", "split-status", "wrong-period", "wrong-account", "wrong-run",
    "wrong-provider", "wrong-model", "wrong-instance", "wrong-retry", "changed-quote",
    "changed-endpoint", "changed-route",
])
def test_invalid_cny_pairs_do_not_leave_partial_accounting_on_caught_error(
    database_url: str, monkeypatch: pytest.MonkeyPatch, corruption: str,
) -> None:
    _deny_fx(monkeypatch)
    budget = ProviderBudgetService()
    commercial = CommercialService(database_url)
    with get_session(database_url) as session:
        if corruption == "usd-pair":
            usd_ids = seed_historical_usd_pair(session, session.get_one(RunRecord, RUN_ID))
        else:
            usd_ids = None
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        command, receipt = reserve_bound(session, budget)
        ids = receipt.claim_ids
        run = session.get_one(RunRecord, RUN_ID)
        day = session.get_one(ProviderBudgetClaim, ids[0])
        month = session.get_one(ProviderBudgetClaim, ids[1])
        if corruption == "missing-counter":
            session.delete(session.get_one(ProviderBudgetCounter, month.scope_key))
        elif corruption == "missing-claim":
            session.delete(month)
        elif corruption == "duplicate":
            ids = (ids[0], ids[0])
        elif corruption == "one-id":
            ids = ids[:1]
        elif corruption == "spliced":
            _, retry_receipt = reserve_bound(session, budget, retry=1)
            ids = (ids[0], retry_receipt.claim_ids[1])
        elif corruption == "usd-pair":
            assert usd_ids is not None
            ids = usd_ids
        elif corruption == "counter-unit":
            session.get_one(ProviderBudgetCounter, month.scope_key).unit = "USD"
        elif corruption == "claim-unit":
            month.unit = "USD"
        elif corruption == "split-status":
            month.status = "reconciled"
        elif corruption == "wrong-period":
            month.scope_key = day.scope_key
        elif corruption == "wrong-account":
            month.account_id = "other"
        elif corruption == "wrong-run":
            month.run_id = "other"
        elif corruption == "changed-quote":
            drift, _ = native_request(RUN_ID, quote={**QUOTE, "revision": "different"})
            run.policy_json = drift.policy_json
        elif corruption == "changed-endpoint":
            drift, _ = native_request(RUN_ID, endpoint="ollama_chat")
            run.policy_json = drift.policy_json
        elif corruption == "changed-route":
            run.policy_json = {
                **run.policy_json, FROZEN_TEXT_ROUTES: {command.instance_id: "b" * 64},
            }
        else:
            if corruption == "wrong-retry":
                command = replace(command, retry_count=1)
            else:
                field = f"{corruption.removeprefix('wrong-')}_id"
                command = replace(command, **{field: "other"})
                candidate = {**run.policy_json["routing_candidates"][0], field: "other"}
                run.policy_json = {
                    **run.policy_json, "routing_candidates": [candidate],
                    FROZEN_TEXT_ROUTES: {command.instance_id: "a" * 64},
                }
        session.commit()
        before = _budget_evidence(session)
        # Persist an independent outer runtime failure receipt even after the caught error.
        run.status = "failed"
        with pytest.raises(ProviderExecutionError, match="CNY"):
            finish_bound(session, commercial, budget, command, replace(receipt, claim_ids=ids))
        session.commit()
        assert run.status == "failed"
        assert _budget_evidence(session) == before
        assert not list(session.scalars(select(ProviderCallRecord)))
        assert not list(session.scalars(select(UsageMeterEvent)))
        assert not list(session.scalars(select(CreditLedgerEntry).where(
            CreditLedgerEntry.provider_call_id.is_not(None),
        )))


@pytest.mark.parametrize("change", ["endpoint", "proof"])
@pytest.mark.parametrize("action", ["reserve", "release", "release-replay", "result-replay"])
def test_cny_route_evidence_cannot_reuse_or_release_an_existing_pair(
    database_url: str, monkeypatch: pytest.MonkeyPatch, change: str, action: str,
) -> None:
    _deny_fx(monkeypatch)
    clock = [datetime(2026, 12, 31, 23, 59, tzinfo=UTC)]
    budget = ProviderBudgetService(now_factory=lambda: clock[0])
    commercial = CommercialService(database_url)
    with get_session(database_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        command, receipt = reserve_bound(session, budget)
        ids, reserved = receipt.claim_ids, receipt.estimated_cost_cny
        run = session.get_one(RunRecord, RUN_ID)
        attempt = NativeTextBudgetAttempt(
            command.provider_id, command.model_id, command.instance_id, command.retry_count,
        )

        def release() -> None:
            budget.release_native_text_before_dispatch(
                session=session, run=run, attempt=attempt, claim_ids=ids[::-1],
            )

        call = None
        if action == "result-replay":
            call = finish_bound(session, commercial, budget, command, receipt)
        if action == "release-replay":
            release()
        session.commit()
        before = _budget_evidence(session)
        clock[0] += timedelta(minutes=2)
        original, request = native_request(RUN_ID)
        route = {**original.policy_json["routing_candidates"][0], "display_name": "renamed"}
        run.policy_json = {**original.policy_json, "routing_candidates": [route]}
        request = replace(request, site_id=run.site_id)
        replay = reserve(session, run, request, budget)
        assert replay.replayed and replay.claim_ids == ids
        assert replay.estimated_cost_cny == reserved
        if change == "endpoint":
            route["endpoint_variant"] = "chat_completions"
            request = replace(request, endpoint_variant=route["endpoint_variant"])
            run.policy_json = {**original.policy_json, "routing_candidates": [route]}
        else:
            run.policy_json = {
                **run.policy_json, FROZEN_TEXT_ROUTES: {command.instance_id: "b" * 64},
            }
        session.commit()
        with pytest.raises(ProviderExecutionError, match="CNY"):
            if action == "reserve":
                reserve(session, run, request, budget)
            elif action.startswith("release"):
                release()
            else:
                finish_bound(session, commercial, budget, command,
                             replace(receipt, claim_ids=ids[::-1]))
        session.commit()
        assert _budget_evidence(session) == before
        if call is not None:
            assert_single_native_write(session, call)
        else:
            assert not list(session.scalars(select(ProviderCallRecord)))
            assert not list(session.scalars(select(UsageMeterEvent)))
            assert not list(session.scalars(select(CreditLedgerEntry)))


@pytest.mark.parametrize("settlement_failure", ["caller-rollback", "meter-after-insert"])
def test_bound_call_budget_and_meter_commit_or_rollback_together(
    database_url: str, monkeypatch: pytest.MonkeyPatch, settlement_failure: str,
) -> None:
    _deny_fx(monkeypatch)
    budget = ProviderBudgetService()

    class MeterFailure(CommercialService):
        def record_provider_call_usage(self, **kwargs: Any) -> None:
            super().record_provider_call_usage(**kwargs)
            raise RuntimeError("after real meter and credit insert")

    failed_commercial = MeterFailure(database_url)
    commercial = CommercialService(database_url)
    with get_session(database_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        command, receipt = reserve_bound(session, budget)
        ids = receipt.claim_ids
        session.commit()
        before = _budget_evidence(session)
        if settlement_failure == "meter-after-insert":
            run = session.get_one(RunRecord, RUN_ID)
            run.status = "failed"
            with pytest.raises(RuntimeError, match="after real meter"):
                finish_bound(session, failed_commercial, budget, command, receipt)
            session.commit()
            assert run.status == "failed"
        else:
            finish_bound(session, commercial, budget, command, receipt)
            session.rollback()
    with get_session(database_url) as session:
        assert _budget_evidence(session) == before
        assert not list(session.scalars(select(ProviderCallRecord)))
        assert not list(session.scalars(select(UsageMeterEvent)))
        assert not list(session.scalars(select(CreditLedgerEntry).where(
            CreditLedgerEntry.provider_call_id.is_not(None),
        )))
        call = finish_bound(session, commercial, budget, command,
                            replace(receipt, claim_ids=ids[::-1]))
        assert_single_native_write(session, call)
        session.commit()


@pytest.mark.parametrize("retry", [True, False, 1.0, -1, 2_147_483_648])
def test_native_reservation_rejects_invalid_retry_without_occupancy(
    database_url: str, retry: Any,
) -> None:
    with get_session(database_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        with pytest.raises(ProviderExecutionError, match="complete route and retry"):
            reserve_bound(session, ProviderBudgetService(), retry=retry)
        session.commit()
        assert _budget_evidence(session) == ([], [])


@pytest.mark.parametrize(("field", "value"), [
    ("replayed", None), ("dispatch_request", None), ("run_id", "different-run"),
    ("site_id", "different-site"), ("model_id", "different-model"),
    ("instance_id", "different-instance"), ("endpoint_variant", "ollama_chat"),
    ("execution_kind", "vision"), ("retry_count", 1), ("skip_legacy_text_cost", False),
])
def test_first_native_result_requires_matching_fresh_dispatch_receipt(
    database_url: str, monkeypatch: pytest.MonkeyPatch, field: str, value: object,
) -> None:
    _deny_fx(monkeypatch)
    budget = ProviderBudgetService()
    commercial = CommercialService(database_url)
    with get_session(database_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        command, receipt = reserve_bound(session, budget)
        dispatched = receipt.dispatch_request
        assert dispatched is not None
        run = session.get_one(RunRecord, RUN_ID)
        session.commit()
        if field == "replayed":
            bad = reserve(session, run, dispatched, budget)
            assert bad.replayed and bad.dispatch_request is None
        elif field == "dispatch_request":
            bad = replace(receipt, dispatch_request=None)
        else:
            bad = replace(receipt, dispatch_request=replace(dispatched, **{field: value}))
        assert bad.claim_ids == receipt.claim_ids
        before = _budget_evidence(session)
        run.status = "failed"
        with pytest.raises(ProviderExecutionError, match="fresh matching dispatch request"):
            finish_bound(session, commercial, budget, command, bad)
        session.commit()
        assert run.status == "failed" and _budget_evidence(session) == before
        assert {r.status for r in session.scalars(select(ProviderBudgetClaim))} == {"claimed"}
        assert not list(session.scalars(select(ProviderCallRecord)))
        assert not list(session.scalars(select(UsageMeterEvent)))
        assert not list(session.scalars(select(CreditLedgerEntry)))
        call = finish_bound(session, commercial, budget, command, receipt)
        replay = reserve(session, run, dispatched, budget)
        assert replay.replayed and replay.dispatch_request is None
        assert finish_bound(session, commercial, budget, command, replay).id == call.id
        assert_single_native_write(session, call)


def seed_old_acceptance(session: Session, commercial: CommercialService, run: RunRecord) -> None:
    commercial.record_run_acceptance(session=session, run=run)
    repo = CommercialRepository(session)
    meter = session.scalars(
        select(UsageMeterEvent).filter_by(run_id=RUN_ID, meter_key="runs")
    ).one()
    entry = repo.record_credit_ledger_entry(
        account_id=run.account_id,
        site_id=run.site_id,
        subscription_id=run.subscription_id,
        plan_version_id=run.plan_version_id,
        run_id=run.run_id,
        provider_call_id=None,
        source_type="runs",
        source_id=str(meter.id),
        ai_credit_delta=-1,
        quantity=1,
        unit="run",
        rate=1,
        rate_unit=None,
        rate_version="ai-credit-ledger-v3",
        idempotency_key=f"usage_meter_event:{meter.id}",
        metadata_json={"execution_kind": "text"},
    )
    commercial.allocate_runtime_credit(repo, entry)


@pytest.mark.parametrize("source", ["package", "paid", "bonus"])
def test_text_supplier_failure_returns_acceptance_once(
    database_url: str, monkeypatch: pytest.MonkeyPatch, source: str,
) -> None:
    runtime = RuntimeService(database_url, providers={})
    commercial = runtime.commercial_service
    with get_session(database_url) as session:
        run = session.get_one(RunRecord, RUN_ID)
        assert run.account_id
        repo = CommercialRepository(session)
        if source != "package":
            _create_payment_order(repo, order_id="purchase", account_id=run.account_id)
            grant = repo.upsert_paid_credit_grant(
                account_id=run.account_id, payment_order_id="purchase", original_ai_credits=1,
                expires_at=datetime.now(UTC) + timedelta(days=30),
            )
            monkeypatch.setattr(commercial, "_resolve_effective_subscription_budgets",
                                lambda **kw: {"max_ai_credits_per_period": 1})
            repo.record_credit_ledger_entry(
                account_id=run.account_id, site_id=run.site_id, subscription_id=run.subscription_id,
                plan_version_id=run.plan_version_id, run_id=None, provider_call_id=None,
                source_type="runs", source_id="previous", ai_credit_delta=-1, quantity=1,
                unit="run", rate=1, rate_unit=None, rate_version="test", idempotency_key="previous",
            )
            if source == "bonus":
                bonus = FirstConnectionBonus(
                    account_id=run.account_id, site_id=run.site_id, remaining=1,
                    expires_at=datetime.now(UTC) + timedelta(days=90),
                )
                session.add(bonus)
                session.flush()
        seed_old_acceptance(session, commercial, run)
        if source == "bonus":
            assert bonus.remaining == 0 and grant.remaining_ai_credits == 1
        elif source == "paid":
            assert grant.remaining_ai_credits == 0
        fault = "provider.upstream_unavailable"
        call = _record(session, commercial, replace(COMMAND, error_code=fault), {"error_code": ""})
        assert _events(session, call.id)["tokens_total"].quantity == 1100
        session.commit()
        # Failure and reversal are one transaction, including restoration of paid grants.
        runtime.run_lifecycle_service.fail_run(
            RuntimeRepository(session), run, error_code=fault, error_message="unavailable",
        )
        session.rollback()
        assert run.status == "running"
        if source == "bonus":
            assert bonus.remaining == 0 and grant.remaining_ai_credits == 1
        elif source == "paid":
            assert grant.remaining_ai_credits == 0
        for _ in range(2):
            runtime.run_lifecycle_service.fail_run(
                RuntimeRepository(session), run, error_code=fault, error_message="unavailable",
            )
            session.commit()
        rows = list(session.scalars(select(CreditLedgerEntry).where(
            CreditLedgerEntry.run_id == RUN_ID,
        )))
        assert sorted((x.event_type, x.ai_credit_delta) for x in rows) == [
            ("consume", -1), ("refund", 1),
        ]
        assert rows[0].created_at == rows[1].created_at
        start = rows[0].created_at
        end = start + timedelta(seconds=1)
        assert not repo.summarize_credit_consumption_buckets(
            account_id=run.account_id, buckets=[(start, end)], site_ids=[run.site_id],
        )
        groups, count, consumed = repo.list_portal_credit_event_groups(
            account_id=run.account_id, subscription_id=run.subscription_id,
            event_types=["consume"], since=start, until=end, site_id=run.site_id,
            feature=None, limit=10, offset=0,
        )
        assert (groups, count, consumed) == ([], 0, 0)
        if source == "bonus":
            session.refresh(bonus)
            assert bonus.remaining == 1 and grant.remaining_ai_credits == 1
        elif source == "paid":
            session.refresh(grant)
            assert grant.remaining_ai_credits == 1 and not grant.refunded_ai_credits
        else:
            summary = commercial.get_portal_account_quota_summary(run.account_id)
            credit = summary["ai_credits"]
            assert isinstance(credit, dict) and credit["used"] == 0
            assert not summary["breakdown"]


@pytest.mark.parametrize("error", [None, "provider.invalid_request", "provider.output_incomplete"])
def test_context_cannot_waive_text_credit(database_url: str, error: str | None) -> None:
    with get_session(database_url) as session:
        runtime = RuntimeService(database_url, providers={})
        run = session.get_one(RunRecord, RUN_ID)
        runtime.commercial_service.record_run_acceptance(session=session, run=run)
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        budget = ProviderBudgetService()
        command, receipt = reserve_bound(session, budget)
        finish_bound(
            session, runtime.commercial_service, budget, replace(command, error_code=error), receipt
        )
        if error:
            runtime.run_lifecycle_service.fail_run(
                RuntimeRepository(session), run, error_code=error, error_message="rejected",
            )
        assert sorted(session.scalars(select(CreditLedgerEntry.ai_credit_delta))) == [-0.24]


def test_legacy_unpriced_flash_stays_unknown_on_replay(database_url: str) -> None:
    service = CommercialService(database_url)
    with get_session(database_url) as session:
        call = _record(session, service, COMMAND, {"cost_estimate_mode": "unpriced"})
        service.record_provider_call_usage(
            session=session, run=session.get_one(RunRecord, RUN_ID), provider_call=call,
            usage_context={"cost_cny": 1, "cost_estimate_mode": "standard_rates"},
        )
        events = _events(session, call.id)
        assert events["provider_calls"].payload_json["cost_estimate_mode"] == "unpriced"
        assert "cost_cny" not in events
        summary = service._aggregate_accounting_costs(list(events.values()))
        assert summary["cost_cny_unknown_count"] == 1


def test_bonus_expires_without_reopening_budget(database_url: str) -> None:
    with get_session(database_url) as session:
        run = session.get_one(RunRecord, RUN_ID)
        repo = CommercialRepository(session)
        expiry = datetime.now(UTC) + timedelta(days=90)
        session.add(Account(account_id="another", name="Another"))
        session.flush()
        assert repo.reserve_first_connection_bonus(
            account_id=run.account_id, site_id=run.site_id, budget=500, expires_at=expiry,
        )
        session.commit()
        CommercialService(database_url).record_run_acceptance(session=session, run=run)
        before = repo.available_connection_bonus(run.account_id, expiry - timedelta(seconds=1))
        assert before is not None and before.remaining == 500
        assert repo.available_connection_bonus(run.account_id, expiry) is None
        before.remaining = 0
        session.flush()
        assert not repo.reserve_first_connection_bonus(
            account_id="another", site_id="other", budget=500, expires_at=expiry,
        )
        assert not repo.reserve_first_connection_bonus(
            account_id="another", site_id=run.site_id, budget=1000, expires_at=expiry,
        )
        assert repo.reserve_first_connection_bonus(
            account_id="another", site_id="other", budget=1000, expires_at=expiry,
        )
        session.rollback()
        assert session.get(FirstConnectionBonus, "another") is None


def test_text_charge_splits_bonus_before_purchase(
    database_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    commercial = CommercialService(database_url)
    monkeypatch.setattr(commercial, "_resolve_effective_subscription_budgets",
                        lambda **kw: {"max_ai_credits_per_period": 1})
    with get_session(database_url) as session:
        run = session.get_one(RunRecord, RUN_ID)
        repo = CommercialRepository(session)
        expiry = datetime.now(UTC) + timedelta(days=30)
        bonus = FirstConnectionBonus(
            account_id=run.account_id, site_id=run.site_id, remaining=0.14, expires_at=expiry,
        )
        session.add(bonus)
        _create_payment_order(repo, order_id="purchase", account_id=run.account_id)
        grant = repo.upsert_paid_credit_grant(
            account_id=run.account_id, payment_order_id="purchase", original_ai_credits=3,
            expires_at=expiry,
        )
        seed_old_acceptance(session, commercial, run)
        assert bonus.remaining == 0.14 and grant.remaining_ai_credits == 3
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        budget = ProviderBudgetService()
        command, receipt = reserve_bound(session, budget)
        call = finish_bound(session, commercial, budget, command, receipt)
        session.flush()
        entry = session.scalars(select(CreditLedgerEntry).where(
            CreditLedgerEntry.provider_call_id == call.id,
            CreditLedgerEntry.ai_credit_delta == -0.24,
        )).one()
        assert entry.metadata_json["connection_bonus_consumed"] == 0.14
        assert entry.metadata_json["paid_credit_consumed"] == 0.1
        assert bonus.remaining == 0 and grant.remaining_ai_credits == 2.9
        # Replay both package-only and split allocations after the bonus is exhausted.
        for debit in session.scalars(select(CreditLedgerEntry).where(
            CreditLedgerEntry.run_id == RUN_ID,
        )):
            commercial.allocate_runtime_credit(repo, debit)
        assert bonus.remaining == 0 and grant.remaining_ai_credits == 2.9
        # A v2 package-only receipt may predate allocation metadata entirely.
        accepted = session.scalars(select(CreditLedgerEntry).where(
            CreditLedgerEntry.run_id == RUN_ID, CreditLedgerEntry.source_type == "runs",
        )).one()
        accepted.rate_version = "ai-credit-ledger-v2"
        accepted.metadata_json = {}
        session.flush()
        commercial._record_credit_for_usage_meter_event(
            repository=repo, event=session.get_one(UsageMeterEvent, int(accepted.source_id)),
        )
        assert accepted.metadata_json == {} and grant.remaining_ai_credits == 2.9


def test_three_receipts_round_once_per_run(database_url: str) -> None:
    with get_session(database_url) as session:
        commercial = CommercialService(database_url)
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        budget = ProviderBudgetService()
        for retry in range(3):
            command, receipt = reserve_bound(session, budget, retry=retry)
            finish_bound(session, commercial, budget, command, receipt)
        assert sorted(session.scalars(select(CreditLedgerEntry.ai_credit_delta))) == [
            -0.24, -0.24, -0.23,
        ]

def test_receipt_without_debit_still_counts_towards_next_cent(database_url: str) -> None:
    # ¥0.00003 each: .0039, .0078, .0117 cumulative credits.
    quote = {**QUOTE, "price_input": 0.06, "price_cache_read": 0, "price_output": 0}
    with get_session(database_url) as session:
        commercial = CommercialService(database_url)
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        budget = ProviderBudgetService()
        for retry, expected in enumerate(([-0.01], [-0.01], [-0.01, -0.01])):
            command, receipt = reserve_bound(session, budget, quote=quote, retry=retry)
            finish_bound(session, commercial, budget, command, receipt)
            assert list(session.scalars(select(CreditLedgerEntry.ai_credit_delta))) == expected
