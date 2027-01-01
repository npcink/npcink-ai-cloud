"""Opt-in transaction proofs against a private, socket-only disposable PostgreSQL."""

from __future__ import annotations

import os
import stat
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from time import monotonic, sleep
from uuid import uuid4

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.adapters.providers.base import (
    ProviderExecutionError,
    ProviderExecutionRequest,
    ProviderExecutionResult,
)
from app.core.db import dispose_engine, get_engine, get_session, init_schema
from app.core.models import ProviderBudgetClaim
from app.domain.routing.models import FROZEN_TEXT_ROUTES
from app.domain.runtime.provider_budget import ProviderBudgetService
from app.domain.runtime.provider_execution import RuntimeProviderExecutionService
from tests.domain.test_provider_budget import (
    _cny_run,
    _counter_state,
    _save_budget_limits,
    _settle_cny,
)


@pytest.fixture
def disposable_pg_schema() -> Iterator[str]:
    raw_socket = os.environ.get("NPCINK_TEST_PROVIDER_BUDGET_PG_SOCKET", "")
    if not raw_socket:
        pytest.skip("explicit private budget PostgreSQL socket is not configured")
    socket_dir = Path(raw_socket).resolve(strict=True)
    directory = socket_dir.stat()
    if (
        not socket_dir.is_relative_to(Path("/tmp").resolve())
        or not stat.S_ISDIR(directory.st_mode)
        or stat.S_IMODE(directory.st_mode) != 0o700
        or directory.st_uid != os.geteuid()
        or not stat.S_ISSOCK((socket_dir / ".s.PGSQL.5432").stat().st_mode)
    ):
        pytest.fail("budget PostgreSQL test requires a private temporary Unix socket")

    base = URL.create("postgresql+psycopg", username="budget_fixture", database="postgres",
                      query={"host": str(socket_dir)})
    base_url = base.render_as_string()
    schema = f"budget_{uuid4().hex}"
    test_url = base.update_query_dict({"options": f"-csearch_path={schema}"}).render_as_string()
    with get_session(base_url) as session:
        assert session.scalar(text("SHOW listen_addresses")) == ""
        session.execute(text(f'CREATE SCHEMA "{schema}"'))
        session.commit()
    try:
        yield test_url
    finally:
        dispose_engine(test_url)
        with get_session(base_url) as session:
            session.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            session.commit()
        dispose_engine(base_url)


@pytest.fixture
def disposable_pg(disposable_pg_schema: str) -> str:
    init_schema(disposable_pg_schema)
    return disposable_pg_schema


@pytest.mark.parametrize(("scenario", "limit", "admissions"), [
    ("same_dispatch", 0.05, 3),
    ("same_dispatch_rollover", 0.05, 3),
    ("different_dispatch", 0.12, 2),
    ("all_rejected", 0.04, 0),
])
def test_concurrent_postgres_admission_preserves_identity_and_caps(
    disposable_pg: str, scenario: str, limit: float, admissions: int,
) -> None:
    with get_session(disposable_pg) as session:
        _save_budget_limits(session, day=1 if scenario == "all_rejected" else limit, month=limit)
    start = datetime(2026, 12, 31, 23, 59, tzinfo=UTC)
    barrier = Barrier(3)

    def attempt(index: int) -> tuple[str, ...] | None:
        same = scenario.startswith("same_dispatch")
        run, request = _cny_run(f"postgres-attempt-{0 if same else index}")
        offset = 2 * index if scenario == "same_dispatch_rollover" else 0
        service = ProviderBudgetService(now_factory=lambda: start + timedelta(minutes=offset))
        with get_session(disposable_pg) as session:
            session.execute(text("SET LOCAL lock_timeout = '8s'"))
            barrier.wait(timeout=10)
            try:
                receipt = service.claim_native_text(
                    session=session, run=run, request=request,
                    provider_id="openai",
                )
            except ProviderExecutionError as error:
                assert error.error_code == "provider.budget_exceeded"
                session.commit()  # a failed runtime can still persist its outer receipt
                return None
            assert receipt is not None
            sleep(0.08)  # let peers reach the same advisory and/or period locks before commit
            session.commit()
            return receipt.claim_ids

    with ThreadPoolExecutor(max_workers=3) as threads:
        results = list(threads.map(attempt, range(3)))
    accepted = [item for item in results if item is not None]
    assert len(accepted) == admissions
    distinct = set(accepted)
    assert len(distinct) == (1 if scenario.startswith("same_dispatch") else admissions)
    with get_session(disposable_pg) as session:
        claims = {r.claim_id: r.period_kind for r in session.scalars(select(ProviderBudgetClaim))}
        assert set(claims) == {key for pair in distinct for key in pair}
        assert all([claims[key] for key in pair] == ["day", "month"] for pair in accepted)
        counters = _counter_state(session)
        assert len(counters) == (2 if admissions else 0)
        assert all(row[1] == round(0.05 * len(distinct), 6) for row in counters.values())


def test_postgres_reservation_and_reversed_duplicate_settlements_share_lock_order(
    disposable_pg: str,
) -> None:
    service = ProviderBudgetService()
    receipts = []
    with get_session(disposable_pg) as session:
        _save_budget_limits(session, day=0.12, month=0.12)
        for index in range(2):
            run, request = _cny_run(f"first-reserve-{index}")
            first = service.claim_native_text(
                session=session, run=run, request=request,
                provider_id="openai",
            )
            assert first is not None
            receipts.append(first)
            session.commit()
    barrier = Barrier(4)
    # The application pool has only three checkout slots. Exercise four real
    # concurrent transactions using a test-local pool, not application config.
    engine = get_engine(disposable_pg, pool_size=4, max_overflow=0)

    def work(index: int) -> bool:
        with Session(engine, autoflush=False, expire_on_commit=False) as session:
            session.execute(text("SET LOCAL lock_timeout = '8s'"))
            barrier.wait(timeout=10)
            if index < 3:
                # Two workers settle the first pair with opposite argument order,
                # while a third settles the second attempt against the same scopes.
                number = int(index == 2)
                run, _ = _cny_run(f"first-reserve-{number}")
                receipt = receipts[number]
                if index:
                    receipt = replace(receipt, claim_ids=receipt.claim_ids[::-1])
                replayed = _settle_cny(session, service, run, receipt)
                sleep(0.04)
                session.commit()
                return not replayed
            run, request = _cny_run("concurrent-reservation-versus-settlement")
            try:
                receipt = service.claim_native_text(
                    session=session, run=run, request=request,
                    provider_id="openai",
                )
            except ProviderExecutionError as error:
                assert error.error_code == "provider.budget_exceeded"
                session.commit()
                return False
            session.commit()
            return receipt is not None

    try:
        with ThreadPoolExecutor(max_workers=4) as threads:
            *settled, reserved = list(threads.map(work, range(4)))
    finally:
        engine.dispose()
    assert sorted(settled[:2]) == [False, True] and settled[2]
    with get_session(disposable_pg) as session:
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == (6 if reserved else 4)
        assert sum(c.status == "reconciled" and c.actual_cost == 0.02 for c in claims) == 4
        counters = _counter_state(session)
        assert len(counters) == 2
        assert {state[1] for state in counters.values()} == {0.09 if reserved else 0.04}


@pytest.mark.parametrize("scenario", ["same", "rollover-timeout", "explicit-retry"])
def test_concurrent_dispatch_uses_each_budget_permit_at_most_once(
    disposable_pg: str, scenario: str,
) -> None:
    from app.adapters.repositories.runtime_repository import RuntimeRepository
    from app.core.models import ProviderCallRecord, RunRecord
    from tests.domain.test_provider_dispatch_contract import prompt_result, seed_prompt_dispatch
    from tests.domain.test_runtime_provider_execution import (
        RecordingUsageRecorder,
        SequenceProvider,
    )

    candidate, request = seed_prompt_dispatch(disposable_pg)
    start = datetime(2026, 12, 31, 23, 59, tzinfo=UTC)
    barrier = Barrier(3)
    sent: list[int] = []

    class Provider(SequenceProvider):
        def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
            sent.append(request.retry_count)
            sleep(0.06)  # other attempts race while the winning claim is already committed
            if scenario == "rollover-timeout":
                raise ProviderExecutionError("provider.timeout", "synthetic timeout")
            return prompt_result()

    def dispatch(index: int) -> str:
        attempt = replace(request, retry_count=index if scenario == "explicit-retry" else 0)
        offset = 2 * index if scenario == "rollover-timeout" else 0
        budget = ProviderBudgetService(now_factory=lambda: start + timedelta(minutes=offset))
        execution = RuntimeProviderExecutionService(
            usage_recorder=RecordingUsageRecorder(), budget_guard=budget
        )
        with get_session(disposable_pg) as session:
            session.execute(text("SET LOCAL lock_timeout = '8s'"))
            barrier.wait(timeout=10)
            try:
                execution.execute_image_prompt(
                    repository=RuntimeRepository(session),
                    run=session.get_one(RunRecord, attempt.run_id),
                    candidate=candidate, provider=Provider("openai", []), request=attempt,
                )
                result = "sent"
            except ProviderExecutionError as error:
                result = error.error_code
            session.commit()  # rejection must not change the winner's booked amount
            return result

    with ThreadPoolExecutor(max_workers=3) as threads:
        results = list(threads.map(dispatch, range(3)))
    explicit_retry = scenario == "explicit-retry"
    assert sorted(sent) == ([0, 1, 2] if explicit_retry else [0]), results
    assert sorted(results) == (["sent"] * 3 if explicit_retry else sorted([
        "provider.timeout" if scenario == "rollover-timeout" else "sent",
        "provider.budget_dispatch_replayed", "provider.budget_dispatch_replayed",
    ]))
    with get_session(disposable_pg) as session:
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2 * len(sent)
        assert all(c.unit == "CNY" and c.status == "reconciled" for c in claims)
        timeout = scenario == "rollover-timeout"
        assert {c.actual_cost for c in claims} == ({None} if timeout else {0.00001})
        calls = list(session.scalars(select(ProviderCallRecord)))
        assert sorted(c.retry_count for c in calls) == sorted(sent)
        assert {c.error_code for c in calls} == ({"provider.timeout"} if timeout else {None})
        counters = _counter_state(session)
        assert len(counters) == 2
        occupied = claims[0].reserved_cost if timeout else len(sent) * 0.00001
        assert occupied > 0
        assert [item[1] for item in counters.values()] == pytest.approx([occupied] * 2)


@pytest.mark.parametrize("changed", [None, "endpoint", "proof"])
def test_concurrent_native_cny_replay_across_months_does_not_reserve_again(
    disposable_pg: str, changed: str | None,
) -> None:
    from tests.domain.test_native_provider_budget import native_request, reserve, seed_native_budget

    with get_session(disposable_pg) as session:
        seed_native_budget(session, daily_cny=0.05, monthly_cny=0.05)
    start = datetime(2026, 12, 31, 23, 59, tzinfo=UTC)
    barrier = Barrier(3)

    def attempt(index: int) -> tuple[str, tuple[str, ...]]:
        endpoint = "chat_completions" if changed == "endpoint" and index else "responses"
        run, request = native_request("pg-cny-month-replay", endpoint=endpoint)
        request = replace(request, input_payload={"input": "字"},
                          policy={"max_output_tokens": 50}, context_window=512)
        if changed == "proof" and index:
            run.policy_json[FROZEN_TEXT_ROUTES][request.instance_id] = "b" * 64
            run.policy_json["routing_candidates"][0]["text_price_cny"]["route_fingerprint"] = (
                "b" * 64
            )
        service = ProviderBudgetService(now_factory=lambda: start + timedelta(minutes=2 * index))
        with get_session(disposable_pg) as session:
            session.execute(text("SET LOCAL lock_timeout = '8s'"))
            barrier.wait(timeout=10)
            try:
                receipt = reserve(session, run, request, service)
            except ProviderExecutionError as exc:
                if changed == "endpoint" and index:
                    assert "frozen text protocol" in str(exc)
                else:
                    assert "two frozen claims" in str(exc)
                session.commit()
                return "conflict", ()
            dispatch = receipt.dispatch_request
            if receipt.replayed:
                assert dispatch is None
            else:
                assert dispatch is not None
                assert dispatch.input_payload == {"input": "字", "max_output_tokens": 50}
            assert receipt.estimated_cost_cny == 0.000402
            session.commit()
            return ("replayed" if receipt.replayed else "new"), receipt.claim_ids

    with ThreadPoolExecutor(max_workers=3) as threads:
        results = list(threads.map(attempt, range(3)))
    dispositions = [disposition for disposition, _ in results]
    assert dispositions.count("new") == 1
    winner = dispositions.index("new")
    ids = results[winner][1]
    assert len(ids) == 2
    for index, item in enumerate(results):
        if index == winner:
            continue
        matching = changed is None or bool(index) == bool(winner)
        assert item == (("replayed", ids) if matching else ("conflict", ()))
    with get_session(disposable_pg) as session:
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert {(row.claim_id, row.unit) for row in claims} == {
            (claim_id, "CNY") for claim_id in ids
        }
        counters = _counter_state(session)
        assert len(counters) == 2 and {row[1] for row in counters.values()} == {0.000402}


def test_postgres_cny_schema_preflight_rejects_before_budget_writes(disposable_pg: str) -> None:
    from tests.domain.test_native_provider_budget import (
        reserve,
        schema_bounded_request,
        seed_native_budget,
    )

    run, request = schema_bounded_request("pg-schema-bound")
    with get_session(disposable_pg) as session:
        seed_native_budget(session, daily_cny=0.00284, monthly_cny=0.00284)
        with pytest.raises(ProviderExecutionError) as error:
            reserve(session, run, replace(request, context_window=512))
        assert error.value.error_code == "provider.context_overflow"
        session.commit()
        assert not list(session.scalars(select(ProviderBudgetClaim)))
        assert _counter_state(session) == {}
        receipt = reserve(session, run, replace(request, context_window=676))
        session.commit()
        assert receipt.estimated_cost_cny == 0.00284
        assert len(receipt.claim_ids) == 2
        assert len(counters := _counter_state(session)) == 2
        assert {row[:2] for row in counters.values()} == {(0.00284, 0.00284)}


def test_postgres_concurrent_native_results_share_one_call_cost_and_credit(
    disposable_pg: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.models import ProviderCallRecord
    from app.domain.commercial.service import CommercialService
    from tests.domain.test_native_call_metering import (
        _deny_fx,
        assert_single_native_write,
        finish_bound,
        reserve_bound,
        seed_metering_run,
    )
    from tests.domain.test_native_provider_budget import seed_native_budget

    seed_metering_run(disposable_pg)
    _deny_fx(monkeypatch)
    budget = ProviderBudgetService()
    commercial = CommercialService(disposable_pg)
    with get_session(disposable_pg) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        command, receipt = reserve_bound(session, budget)
        session.commit()
    barrier = Barrier(3)

    def write(index: int) -> int:
        with get_session(disposable_pg) as session:
            session.execute(text("SET LOCAL lock_timeout = '8s'"))
            # Prime pre-winner ORM state to exercise populate_existing under locks.
            held = list(session.scalars(select(ProviderBudgetClaim)))
            assert {row.status for row in held} == {"claimed"}
            barrier.wait(timeout=10)
            returned = replace(receipt, claim_ids=receipt.claim_ids[::-1]) if index else receipt
            call = finish_bound(session, commercial, budget, command, returned)
            sleep(0.08)
            assert {row.status for row in held} == {"reconciled"}
            session.commit()
            return call.id

    with ThreadPoolExecutor(max_workers=3) as threads:
        call_ids = set(threads.map(write, range(3)))
    assert len(call_ids) == 1
    with get_session(disposable_pg) as session:
        assert_single_native_write(session, session.get_one(ProviderCallRecord, call_ids.pop()))
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2 and {r.actual_cost for r in claims} == {0.00182}
        counters = _counter_state(session)
        assert len(counters) == 2 and {row[1] for row in counters.values()} == {0.00182}


@pytest.mark.parametrize(("case", "http_status", "amount", "code"), [
    ("success", 200, 0.00182, None),
    ("rejected-output", 200, 0.00182, "provider.output_contract_invalid"),
    ("incomplete", 200, 0.00182, "provider.output_contract_invalid"),
    ("known-zero-output", 200, 0.00102, None),
    ("explicit-zero-price", 200, 0.0, None),
    ("client-error", 400, 0.00182, "provider.invalid_request"),
    ("rate-limited", 429, 0.00182, "provider.rate_limited"),
    ("unavailable", 503, 0.00182, "provider.upstream_unavailable"),
    ("missing-output", 503, None, "provider.upstream_unavailable"),
    ("bad-cache", 200, None, None),
    ("timeout", None, None, "provider.timeout"),
])
def test_postgres_cny_settlement_uses_only_usage_reported_by_actual_text_adapter(
    disposable_pg: str, monkeypatch: pytest.MonkeyPatch, case: str, http_status: int | None,
    amount: float | None, code: str | None,
) -> None:
    import httpx

    from app.adapters.providers.openai import OpenAIProviderAdapter
    from app.adapters.repositories.runtime_repository import RuntimeRepository
    from app.core.models import CreditLedgerEntry, ProviderCallRecord, RunRecord
    from app.domain.commercial.service import CommercialService
    from app.domain.routing.models import RoutingCandidate
    from app.domain.runtime.provider_budget import NativeTextBudgetAttempt
    from app.domain.runtime.provider_execution import ProviderOutputDecision
    from tests.domain.test_native_call_metering import RUN_ID, _deny_fx, _events, seed_metering_run
    from tests.domain.test_native_provider_budget import native_request, reserve, seed_native_budget
    from tests.domain.test_native_text_pricing import QUOTE

    seed_metering_run(disposable_pg)
    _deny_fx(monkeypatch)
    clock = [datetime(2026, 12, 31, 23, 59, tzinfo=UTC)]
    budget = ProviderBudgetService(now_factory=lambda: clock[0])
    commercial = CommercialService(disposable_pg)
    service = RuntimeProviderExecutionService(usage_recorder=commercial)
    quote = ({**QUOTE, "price_input": 0, "price_output": 0, "price_cache_read": 0}
             if case == "explicit-zero-price" else QUOTE)
    shaped, request = native_request(RUN_ID, quote=quote, endpoint="responses")
    request = replace(request, model_id="deepseek-v4-flash", policy={"max_output_tokens": 100})
    shaped.policy_json["routing_candidates"][0]["model_id"] = request.model_id
    candidate = RoutingCandidate("openai", request.model_id, request.instance_id,
                                 "responses", "fixture", 100, "healthy")

    sent: list[str] = []

    def reply(sent_request: httpx.Request) -> httpx.Response:
        assert sent_request.url.host == "fixture.invalid"
        sent.append(sent_request.url.path)
        if http_status is None:
            raise httpx.ReadTimeout("simulated deadline", request=sent_request)
        usage = {"input_tokens": 1000, "output_tokens": 100,
                 "input_tokens_details": {"cached_tokens": 500},
                 "output_tokens_details": {"reasoning_tokens": 20},
                 "cost": 9876, "raw": "spoofed"}
        if case == "known-zero-output":
            usage.update(output_tokens=0, output_tokens_details={})
        elif case == "missing-output":
            usage.pop("output_tokens")
        elif case == "bad-cache":
            usage["input_tokens_details"] = {"cached_tokens": 1200}
        return httpx.Response(http_status, json={
            "error": {"message": "mock failure"}, "output_text": "mock output",
            "status": "incomplete" if case == "incomplete" else "completed", "usage": usage,
        })

    adapter = OpenAIProviderAdapter(base_url="https://fixture.invalid/v1", api_key="fixture",
                                    transport=httpx.MockTransport(reply))
    with get_session(disposable_pg) as session:
        run = session.get_one(RunRecord, RUN_ID)
        run.policy_json = shaped.policy_json
        request = replace(request, site_id=run.site_id)
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        receipt = reserve(session, run, request, budget)
        assert receipt.dispatch_request is not None
        session.commit()
        outcome: ProviderExecutionResult | ProviderExecutionError
        try:
            outcome = adapter.execute(receipt.dispatch_request)
        except ProviderExecutionError as error:
            outcome = error
        assert outcome.cost == 0  # shared legacy slot: no estimate, not a free USD quote.
        if isinstance(outcome, ProviderExecutionResult):
            assert not outcome.cost_estimate_mode
        decision = (ProviderOutputDecision(False, {}, error_code=code or "",
                                           usage_context={"raw": "spoofed"})
                    if case == "rejected-output" else None)
        clock[0] += timedelta(minutes=2)
        call = service.record_native_text_call(
            repository=RuntimeRepository(session), run=run, budget=budget, candidate=candidate,
            receipt=receipt, outcome=outcome, output_decision=decision,
        )
        session.commit()
        replay = reserve(session, run, request, budget)
        assert replay.replayed and replay.dispatch_request is None
        assert service.record_native_text_call(
            repository=RuntimeRepository(session), run=run, budget=budget,
            candidate=candidate, receipt=replace(replay, claim_ids=replay.claim_ids[::-1]),
            outcome=ProviderExecutionError("provider.timeout", "unrelated replay result"),
        ).id == call.id
        assert sent == ["/v1/responses"]
        assert (call.error_code, call.cost) == (code, 0)
        assert list(session.scalars(select(ProviderCallRecord))) == [call]
        events = _events(session, call.id)
        payload = events["provider_calls"].payload_json
        assert {"cost", "cost_usd", "raw"}.isdisjoint(payload)
        assert payload["provider_id"] == "openai" and payload["error_code"] == code
        assert "cost" not in events
        credits = list(session.scalars(select(CreditLedgerEntry).where(
            CreditLedgerEntry.provider_call_id == call.id,
        )))
        if amount is None:
            assert (call.tokens_in, call.tokens_out) == (0, 0)
            assert set(events) == {"provider_calls"} and not credits
            assert "reasoning_tokens" not in payload
        else:
            expected_output = 0 if case == "known-zero-output" else 100
            assert (call.tokens_in, call.tokens_out) == (1000, expected_output)
            assert events["tokens_total"].quantity == 1000 + expected_output
            assert payload.get("reasoning_tokens", 0) == (20 if expected_output else 0)
            if case in {"rate-limited", "unavailable"}:
                assert events["tokens_total"].payload_json["platform_absorbed_text_fault"] is True
                assert not credits
            else:
                assert len(credits) == 1 and credits[0].source_type == "provider_usage"
                assert credits[0].ai_credit_delta < 0
            assert events["cost_cny"].quantity == amount and events["cost_cny"].currency == "CNY"
        if case == "timeout":
            with pytest.raises(ProviderExecutionError, match="different disposition"):
                budget.release_native_text_before_dispatch(
                    session=session, run=run, claim_ids=receipt.claim_ids,
                    attempt=NativeTextBudgetAttempt(
                        "openai", request.model_id, request.instance_id, 0,
                    ),
                )
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2 and {r.actual_cost for r in claims} == {amount}
        assert {r.status for r in claims} == {"reconciled"}
        counters = _counter_state(session)
        expected_reserved = receipt.estimated_cost_cny if amount is None else amount
        assert len(counters) == 2 and {row[1] for row in counters.values()} == {expected_reserved}
        assert all("2026-12" in scope for scope in counters)
        if case == "unavailable":
            retry = reserve(session, run, replace(request, retry_count=1), budget)
            assert retry.dispatch_request is not None
            assert set(retry.claim_ids).isdisjoint(receipt.claim_ids)
            with pytest.raises(ProviderExecutionError) as retry_error:
                adapter.execute(retry.dispatch_request)
            retry_call = service.record_native_text_call(
                repository=RuntimeRepository(session), run=run, budget=budget,
                candidate=candidate, receipt=retry, outcome=retry_error.value, retry_count=1,
            )
            session.commit()
            assert retry_call.id != call.id and retry_call.retry_count == 1
            retry_events = _events(session, retry_call.id)
            assert retry_events["cost_cny"].quantity == 0.00182
            assert retry_events["tokens_total"].payload_json["platform_absorbed_text_fault"] is True
            assert session.scalar(select(CreditLedgerEntry).where(
                CreditLedgerEntry.provider_call_id == retry_call.id,
            )) is None
            assert sent == ["/v1/responses", "/v1/responses"]


@pytest.mark.parametrize("case", ["aliased", "metadata_only", "missing", "explicit", "mixed"])
def test_native_budget_sources_agree_with_admission_on_postgres(
    disposable_pg: str, case: str,
) -> None:
    from app.core.models import ProviderBudgetCounter, ProviderConnection, ServiceSetting
    from app.domain.runtime.provider_budget import SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET
    from tests.domain.test_native_provider_budget import native_request, reserve, seed_native_budget

    service = ProviderBudgetService()
    run, request = native_request(f"postgres-native-source-{case}")
    limits = {"daily_cny": 1, "monthly_cny": 10}
    with get_session(disposable_pg) as session:
        seed_native_budget(session, **limits)
        setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        setting.config_json = {"providers": {}}
        if case != "missing":
            connection = ProviderConnection(
                connection_id="main", display_name="main", provider_type="openai_compatible",
                config_json={"provider_id": "openai"},
            )
            budget = {"spend_budget": {"daily_cny": 2, "monthly_cny": 20, "account_class": "test"}}
            if case == "metadata_only":
                connection.metadata_json = budget
            else:
                connection.config_json = {**connection.config_json, **budget}
            session.add(connection)
        if case in {"explicit", "mixed"}:
            entry = {**limits, "daily_usd": 2, "monthly_usd": 20} if case == "mixed" else limits
            setting.config_json = {"providers": {"openai": entry}}
        session.commit()
        view = service.admin_projection(session=session)
        statements = []

        def observe(conn, cursor, statement, params, context, executemany):
            statements.append(statement.lower())

        engine = get_engine(disposable_pg)
        event.listen(engine, "before_cursor_execute", observe)
        try:
            if case == "explicit":
                assert [item["limit_cost_cny"] for item in view["items"]] == [1, 10]
                assert len(reserve(session, run, request, service).claim_ids) == 2
            else:
                assert view["items"] == []
                expected = [] if case == "missing" else [{
                    "provider_id": "openai", "unit": None if case == "mixed" else "CNY",
                    "status": "mixed_units" if case == "mixed" else "missing_config",
                }]
                assert view["configuration_issues"] == expected
                with pytest.raises(ProviderExecutionError) as rejected:
                    reserve(session, run, request, service)
                assert rejected.value.error_code == "provider.budget_configuration_missing"
                assert not rejected.value.retryable
            session.commit()
        finally:
            event.remove(engine, "before_cursor_execute", observe)
        assert not any("provider_connections" in sql for sql in statements)
        if case == "explicit":
            assert [item["reserved_cost_cny"] for item in
                    service.admin_projection(session=session)["items"]] == [0.000014, 0.000014]
        else:
            assert not list(session.scalars(select(ProviderBudgetCounter)))
            assert not list(session.scalars(select(ProviderBudgetClaim)))


def test_inline_admission_and_prior_settlement_lock_account_first(disposable_pg: str) -> None:
    from queue import Queue

    from app.core.models import ProviderCallRecord, RunRecord
    from app.domain.commercial.service import CommercialService
    from tests.domain.test_native_call_metering import (
        RUN_ID,
        assert_single_native_write,
        finish_bound,
        reserve_bound,
        seed_metering_run,
    )
    from tests.domain.test_native_provider_budget import seed_native_budget

    seed_metering_run(disposable_pg)
    budget = ProviderBudgetService()
    commercial = CommercialService(disposable_pg)
    with get_session(disposable_pg) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        command, receipt = reserve_bound(session, budget)
        session.commit()
    pid: Queue[int] = Queue()

    def settle() -> int:
        with get_session(disposable_pg) as session:
            session.execute(text("SET LOCAL lock_timeout = '8s'"))
            pid.put(session.scalar(text("SELECT pg_backend_pid()")))
            call = finish_bound(session, commercial, budget, command, receipt)
            session.commit()
            return call.id

    with ThreadPoolExecutor(max_workers=1) as pool:
        with get_session(disposable_pg) as session:
            session.execute(text("SET LOCAL lock_timeout = '8s'"))
            commercial.authorize_runtime_request(
                session=session,
                site_id="site_alpha",
                ability_family="text",
                channel="openapi",
                execution_kind="text",
                execution_tier="cloud",
                data_classification="public",
                request_kind="execute",
                run_id="next-inline",
                estimated_ai_credits=1,
            )
            pending = pool.submit(settle)
            other = pid.get(timeout=5)
            _wait_for_account_contention(session, other, pending)
            run, request = _cny_run("next-inline")
            run.account_id = session.get_one(RunRecord, RUN_ID).account_id
            run.site_id = "site_alpha"
            budget.claim_native_text(
                session=session,
                run=run,
                provider_id="openai",
                request=replace(request, site_id=run.site_id),
            )
            session.commit()
        call_id = pending.result(timeout=10)
    with get_session(disposable_pg) as session:
        assert_single_native_write(session, session.get_one(ProviderCallRecord, call_id))
        statuses = sorted(session.scalars(select(ProviderBudgetClaim.status)))
        assert statuses == ["claimed", "claimed", "reconciled", "reconciled"]
        assert len(_counter_state(session)) == 2


def _wait_for_account_contention(session, other, pending):
    deadline = monotonic() + 5
    while not session.scalar(
        text("SELECT pg_backend_pid() = ANY(pg_blocking_pids(:pid))"), {"pid": other}
    ):
        assert monotonic() < deadline and not pending.done()
        sleep(0.01)


def test_prior_article_segment_waits_before_index_fence(disposable_pg, monkeypatch):
    from queue import Queue

    from app.adapters.repositories.commercial_credit_repository import CommercialCreditRepository
    from app.core.models import Site
    from app.domain.runtime import provider_budget as native
    from app.domain.site_knowledge.article_embedding import ArticleEmbeddingGrant, article_fence
    from tests.conftest import seed_site_auth

    seed_site_auth(disposable_pg, site_id="site_alpha")
    grant = ArticleEmbeddingGrant(
        "site_alpha",
        "a",
        "p",
        "v",
        1,
        100,
        read_index="idx",
        manifest="m",
        managed=True,
        incremental=True,
    )
    quote = dict(
        model_id=native.VL_MODEL,
        route="fixture",
        unit="CNY",
        revision="v",
        source="operator_embedding_price_cny",
        price_input=1,
        max_input_tokens=100,
    )
    monkeypatch.setattr(ArticleEmbeddingGrant, "quote", lambda *a, **kw: quote)
    with get_session(disposable_pg) as session:
        account = session.get_one(Site, grant.site_id).account_id
        session.add(
            Site(
                site_id="idx",
                account_id=account,
                name="index",
                metadata_json={
                    "digest": "m",
                    "article_source_site": grant.site_id,
                    "article_revisions": {"7": 1},
                },
            )
        )
        session.commit()
    pid = Queue()

    def segment():
        run, request = _cny_run("prior-article")
        run.account_id, run.site_id, run.status = account, grant.site_id, "running"
        run.ability_name = native.SITE_KNOWLEDGE_SYNC_ABILITY
        run.policy_json = {
            native.ARTICLE_SPACE: grant.binding,
            "article_revision": [7, 1],
            "embedding_price_cny": quote,
        }
        request = replace(
            request,
            site_id=run.site_id,
            ability_name=run.ability_name,
            execution_kind="embedding",
            endpoint_variant="embeddings",
            model_id=native.VL_MODEL,
            input_payload={"text": "fixture"},
            instance_id=f"{native.SITE_KNOWLEDGE_VECTOR_PROVIDER_ID}-site-knowledge-embedding",
        )
        with get_session(disposable_pg) as session:
            session.execute(text("SET LOCAL lock_timeout = '8s'"))
            pid.put(session.scalar(text("SELECT pg_backend_pid()")))
            with pytest.raises(ProviderExecutionError, match="superseded article segment"):
                ProviderBudgetService(article_grant=grant).claim_embedding_segment(
                    session=session, run=run, request=request, provider=None
                )
            session.commit()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with get_session(disposable_pg) as session:
            CommercialCreditRepository(session).lock_runtime_credit_account(account)
            pending = pool.submit(segment)
            _wait_for_account_contention(session, pid.get(timeout=5), pending)
            assert article_fence(session, grant, 7, 2, admit=True)
            session.commit()
        pending.result(timeout=10)
    with get_session(disposable_pg) as session:
        assert article_fence(session, grant, 7, 2)
        assert not _counter_state(session) and not session.scalar(select(ProviderBudgetClaim))
