from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.providers.base import ProviderExecutionError, ProviderExecutionResult
from app.adapters.providers.compatibility import NormalizedProviderUsage
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.adapters.repositories.stats_repository import StatsRepository
from app.core.db import dispose_engine, get_session, init_schema
from app.core.models import (
    AccountEntitlementSnapshot,
    AccountSubscription,
    CreditLedgerEntry,
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderCallRecord,
    RunRecord,
    ServiceSetting,
    UsageMeterEvent,
)
from app.domain.catalog.pricing import NATIVE_BUDGET_DAY_CLAIM_ID, estimate_cny_text_cost
from app.domain.commercial.currency import SERVICE_SETTING_ACCOUNTING_FX
from app.domain.commercial.mixins import _runtime_mixin
from app.domain.commercial.service import CommercialService
from app.domain.routing.models import FROZEN_TEXT_ROUTES, RoutingCandidate
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
    NativeTextBudgetAttempt,
    NativeTextBudgetClaimReceipt,
    ProviderBudgetService,
)
from app.domain.runtime.provider_execution import (
    ProviderCallEvidenceCommand,
    RuntimeProviderExecutionService,
)
from tests.conftest import seed_site_auth
from tests.domain.test_native_provider_budget import native_request, reserve, seed_native_budget
from tests.domain.test_native_text_pricing import QUOTE, USAGE
from tests.domain.test_provider_budget import _budget_run, _save_budget_limits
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
        assert (entity, ident) != (ServiceSetting, SERVICE_SETTING_ACCOUNTING_FX), "FX row read"
        return original_get(self, entity, ident, *args, **kwargs)

    monkeypatch.setattr(Session, "get", no_fx_lookup)
    monkeypatch.setattr(_runtime_mixin, "resolve_accounting_fx_rate", lambda *a: pytest.fail("FX"))


def _record(
    session: Session, commercial: CommercialService, command: ProviderCallEvidenceCommand,
    context: dict[str, object] | None = None,
) -> ProviderCallRecord:
    run = session.get(RunRecord, RUN_ID)
    assert run is not None
    return RuntimeProviderExecutionService(usage_recorder=commercial).record_provider_call(
        repository=RuntimeRepository(session), run=run, command=command, usage_context=context,
    )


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
        old = _record(session, commercial, replace(COMMAND, cost=0.000273), {
            **USAGE_CONTEXT, "native_text_cost": "spoofed-legacy-context",
            "cost_estimate_mode": "cache_rates",
        })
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
    estimate = estimate_cny_text_cost(USAGE, QUOTE)
    with get_session(database_url) as session:
        new = _record(session, commercial, replace(COMMAND, native_text_cost=estimate), {
            **USAGE_CONTEXT, "cost_estimate_mode": "provider_reported", "cost_usd": 99,
            "accounting_fx": "spoofed", "native_text_cost": "spoofed",
        })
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
        commercial.record_provider_call_usage(
            session=session, run=run, provider_call=new,
            native_text_cost=estimate_cny_text_cost(USAGE, {**QUOTE, "price_output": 80}),
        )
        session.commit()

        prior = _events(session, old_id)
        assert old.cost == 0.000273
        assert [
            (prior[key].id, prior[key].quantity, prior[key].currency, prior[key].payload_json)
            for key in ("cost", "cost_cny")
        ] == old_costs
        native = _events(session, new_id)
        assert native["provider_calls"].payload_json["native_text_cost"] == {
            "estimate_mode": "cache_rates",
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
        assert [credit.provider_call_id for credit in credits] == [old_id, new_id]
        assert credits[0].source_type == credits[1].source_type == "tokens_total"
        assert credits[0].ai_credit_delta == credits[1].ai_credit_delta < 0
        assert _entitlements(session) == entitlements_before
        assert not list(session.scalars(select(ProviderBudgetClaim)))
        assert commercial._aggregate_accounting_costs([*prior.values(), *native.values()]) == {
            "cost_usd": 0.000273, "cost_cny": 0.003786, "cost_cny_snapshot_missing_count": 0,
            "cost_cny_known_count": 2, "cost_cny_unknown_count": 0,
        }
        now = datetime.now(UTC)
        metrics = StatsRepository(session).aggregate_provider_calls_window(
            start_at=now - timedelta(minutes=5), end_at=now + timedelta(minutes=5),
        )
        assert (metrics["calls_total"], metrics["tokens_in_total"], metrics["cost_total"]) == (
            2, 2000, 0.000273,
        )  # Putting CNY in the old SUM(cost) would instead report 0.002093 as USD.


@pytest.mark.parametrize(("kind", "mode", "amount"), [
    ("no_quote", "unpriced", None),
    ("partial", "partial_rates", None),
    ("no_usage", "usage_missing", None),
    ("free", "cache_rates", 0.0),
])
def test_native_meter_keeps_unknown_and_free_distinct(
    database_url: str, monkeypatch: pytest.MonkeyPatch, kind: str, mode: str, amount: float | None,
) -> None:
    _deny_fx(monkeypatch)
    quote = {
        "no_quote": None,
        "partial": {**QUOTE, "price_output": None},
        "no_usage": QUOTE,
        "free": {**QUOTE, "price_input": 0, "price_output": 0, "price_cache_read": 0},
    }[kind]
    usage = NormalizedProviderUsage(0, 0, 0, 0, 0) if kind == "no_usage" else USAGE
    commercial = CommercialService(database_url)
    with get_session(database_url) as session:
        call = _record(session, commercial, replace(
            COMMAND, tokens_in=usage.total_input_tokens, tokens_out=usage.output_tokens,
            native_text_cost=estimate_cny_text_cost(usage, quote),
        ))
        events = _events(session, call.id)
        assert events["provider_calls"].payload_json["native_text_cost"] == {"estimate_mode": mode}
        run = session.get(RunRecord, RUN_ID)
        assert run is not None
        commercial.record_provider_call_usage(
            session=session, run=run, provider_call=call,
            native_text_cost=estimate_cny_text_cost(USAGE, QUOTE),
        )
        events = _events(session, call.id)
        assert events["provider_calls"].payload_json["native_text_cost"] == {"estimate_mode": mode}
        assert "cost" not in events
        if amount is None:
            assert "cost_cny" not in events
        else:
            assert events["cost_cny"].quantity == amount and events["cost_cny"].currency == "CNY"
        if kind == "no_usage":
            assert set(events) == {"provider_calls"}
        else:
            assert events["tokens_total"].quantity == 1100


def test_failed_attempt_with_usage_and_its_retry_have_distinct_cny_costs(
    database_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _deny_fx(monkeypatch)
    commercial = CommercialService(database_url)
    command = replace(COMMAND, native_text_cost=estimate_cny_text_cost(USAGE, QUOTE))
    with get_session(database_url) as session:
        failure = replace(command, error_code="provider.upstream_error")
        failed = _record(session, commercial, failure)
        retry = _record(session, commercial, replace(command, retry_count=1))
        assert failed.id != retry.id and failed.error_code == "provider.upstream_error"
        assert retry.retry_count == 1 and retry.error_code is None
        rows = [event for call in (failed, retry) for event in _events(session, call.id).values()]
        assert [event.quantity for event in rows if event.meter_key == "cost_cny"] == [0.001820] * 2
        assert commercial._aggregate_accounting_costs(rows)["cost_cny"] == 0.003640
        assert not any(event.meter_key == "cost" for event in rows)


def test_legacy_replay_does_not_backfill_absent_cny_snapshot(
    database_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    commercial = CommercialService(database_url)
    with get_session(database_url) as session:
        call = _record(session, commercial, replace(COMMAND, cost=0.000273))
        call_id = call.id
        # Reproduce historical evidence with only a USD event, not an FX conversion today.
        session.delete(_events(session, call_id)["cost_cny"])
        session.commit()

    _deny_fx(monkeypatch)
    with get_session(database_url) as session:
        run = session.get(RunRecord, RUN_ID)
        call = session.get(ProviderCallRecord, call_id)
        assert run is not None and call is not None
        commercial.record_provider_call_usage(session=session, run=run, provider_call=call)
        events = _events(session, call_id)
        assert commercial._aggregate_accounting_costs(list(events.values())) == {
            "cost_usd": 0.000273, "cost_cny": 0, "cost_cny_snapshot_missing_count": 1,
            "cost_cny_known_count": 0, "cost_cny_unknown_count": 1,
        }


@pytest.mark.parametrize("legacy_fields", [
    {"cost": 0.000273}, {"budget_claim_ids": ("usd-claim",)},
])
def test_native_command_rejects_usd_fields_before_writing(
    database_url: str, monkeypatch: pytest.MonkeyPatch, legacy_fields: dict[str, Any],
) -> None:
    _deny_fx(monkeypatch)
    with get_session(database_url) as session:
        with pytest.raises(ValueError, match="USD cost or budget claim"):
            _record(session, CommercialService(database_url), replace(
                COMMAND, native_text_cost=estimate_cny_text_cost(USAGE, QUOTE), **legacy_fields,
            ))
        assert not list(session.scalars(select(ProviderCallRecord)))
        assert not list(session.scalars(select(UsageMeterEvent)))


def test_native_call_and_meter_do_not_survive_caller_rollback(
    database_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _deny_fx(monkeypatch)
    with get_session(database_url) as session:
        call = _record(session, CommercialService(database_url), replace(
            COMMAND, native_text_cost=estimate_cny_text_cost(USAGE, QUOTE),
        ))
        assert _events(session, call.id)["cost_cny"].quantity == 0.001820
        session.rollback()
    with get_session(database_url) as session:
        assert not list(session.scalars(select(ProviderCallRecord)))
        assert not list(session.scalars(select(UsageMeterEvent)))
        assert not list(session.scalars(select(CreditLedgerEntry).where(
            CreditLedgerEntry.provider_call_id.is_not(None),
        )))


def test_native_meter_cannot_settle_legacy_claims_across_utc_boundary(
    database_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [datetime(2026, 12, 31, 23, 59, tzinfo=UTC)]
    budget = ProviderBudgetService(now_factory=lambda: clock[0])
    commercial = CommercialService(database_url)
    legacy_run, legacy_request = _budget_run("legacy-attempt-awaiting-settlement")
    with get_session(database_url) as session:
        session.add(ServiceSetting(
            setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
            setting_kind="runtime", enabled=True, status="ready",
            config_json={"providers": {"openai": {"daily_usd": 1, "monthly_usd": 1}}},
        ))
        session.flush()
        receipt = budget.reserve_legacy(
            session=session, run=legacy_run, request=legacy_request, provider_id="openai",
            model_id=legacy_request.model_id,
        )
        assert receipt is not None
        session.commit()

    clock[0] += timedelta(minutes=2)
    _deny_fx(monkeypatch)
    command = replace(COMMAND, native_text_cost=estimate_cny_text_cost(USAGE, QUOTE))
    with get_session(database_url) as session:
        with pytest.raises(ValueError, match="USD cost or budget claim"):
            _record(session, commercial, replace(command, budget_claim_ids=receipt.claim_ids))
        assert not list(session.scalars(select(ProviderCallRecord)))
        assert not list(session.scalars(select(UsageMeterEvent)))
        old_scopes = {
            r.scope_key: r.reserved_cost for r in session.scalars(select(ProviderBudgetCounter))
        }
        assert len(old_scopes) == 2 and set(old_scopes.values()) == {0.05}
        call = _record(session, commercial, command)
        assert _events(session, call.id)["cost_cny"].quantity == 0.001820
        assert {r.status for r in session.scalars(select(ProviderBudgetClaim))} == {"claimed"}
        assert {r.scope_key: r.reserved_cost for r in session.scalars(
            select(ProviderBudgetCounter),
        )} == old_scopes
        call_id = call.id
        session.commit()
    with get_session(database_url) as session:
        budget.reconcile(session=session, claim_ids=receipt.claim_ids, actual_cost_usd=0.02)
        session.commit()
        assert {r.scope_key: r.reserved_cost for r in session.scalars(
            select(ProviderBudgetCounter),
        )} == dict.fromkeys(old_scopes, 0.02)
        assert _events(session, call_id)["cost_cny"].quantity == 0.001820


def reserve_usd_then_set_cny(
    session: Session, budget: ProviderBudgetService, run_id: str, *, cny_limit: float,
) -> tuple[str, ...]:
    _save_budget_limits(session)
    old_run, old_request = _budget_run(run_id)
    old = budget.reserve_legacy(
        session=session, run=old_run, provider_id="openai", model_id=old_request.model_id,
        request=old_request,
    )
    assert old is not None
    # Replace the policy, not the existing USD claims or their counters.
    setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
    setting.config_json = {"providers": {"openai": {
        "daily_cny": cny_limit, "monthly_cny": cny_limit,
    }}}
    return old.claim_ids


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
                                 "chat_completions", command.region, 100, "healthy")
    bogus = {"provider_id": "spoofed", "reasoning_tokens": 999, "cache_read_tokens": 99,
             "cost": 99, "raw": "spoofed"}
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
    assert len(credits) == 1 and credits[0].source_type == "tokens_total"
    assert credits[0].ai_credit_delta < 0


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
        reserve_usd_then_set_cny(session, budget, "unchanged-usd-inflight", cny_limit=0.0001)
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
            usd_ids = reserve_usd_then_set_cny(session, budget, RUN_ID, cny_limit=1)
        else:
            seed_native_budget(session, daily_cny=1, monthly_cny=1)
            usd_ids = None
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
            drift, _ = native_request(RUN_ID, endpoint="responses")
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
            route["endpoint_variant"] = "responses"
            request = replace(request, endpoint_variant="responses")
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
    ("instance_id", "different-instance"), ("endpoint_variant", "responses"),
    ("execution_kind", "vision"), ("retry_count", 1),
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
