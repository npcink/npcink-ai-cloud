from __future__ import annotations

import json
from collections.abc import Iterator
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.providers import openai as openai_module
from app.adapters.providers.base import ProviderExecutionError, ProviderExecutionRequest
from app.adapters.providers.compatibility import assess_context_budget
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.core.db import dispose_engine, get_session, init_schema
from app.core.models import ProviderBudgetClaim, ProviderBudgetCounter, RunRecord, ServiceSetting
from app.domain.catalog.pricing import TEXT_PRICE_CNY
from app.domain.commercial.currency import cny_amount
from app.domain.routing.models import FROZEN_TEXT_ROUTES
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
    NativeTextBudgetAttempt,
    NativeTextBudgetClaimReceipt,
    ProviderBudgetService,
)
from tests.domain.test_native_text_pricing import QUOTE
from tests.domain.test_provider_budget import _budget_run


@pytest.fixture
def native_budget_url(tmp_path: Path) -> Iterator[str]:
    url = f"sqlite+pysqlite:///{tmp_path / 'cny-native-budget.sqlite3'}"
    init_schema(url)
    try:
        yield url
    finally:
        dispose_engine(url)


def native_request(
    run_id: str, *, quote: dict[str, object] | None = QUOTE,
    endpoint: str = "chat_completions",
) -> tuple[RunRecord, ProviderExecutionRequest]:
    run, request = _budget_run(run_id)
    run.execution_kind = "text"
    candidate: dict[str, object] = {
        "provider_id": "openai", "model_id": request.model_id, "instance_id": request.instance_id,
        "endpoint_variant": endpoint,
    }
    if quote is not None:
        candidate[TEXT_PRICE_CNY] = {"route_fingerprint": "a" * 64, **quote}
    run.policy_json = {
        "routing_candidates": [candidate],
        FROZEN_TEXT_ROUTES: {request.instance_id: "a" * 64},
    }
    return run, replace(
        request, execution_kind="text", endpoint_variant=endpoint, policy={"max_output_tokens": 1},
    )


def schema_bounded_request(run_id: str) -> tuple[RunRecord, ProviderExecutionRequest]:
    run, request = native_request(run_id, quote={
        **QUOTE, "price_input": 2, "price_cache_read": 3, "price_cache_write": 4,
    }, endpoint="responses")
    return run, replace(request, input_payload={
        "input": "字", "response_format": {"type": "json_schema", "json_schema": {
            "name": "answer", "schema": {"type": "object", "description": "字" * 600},
        }},
    }, policy={"max_output_tokens": 50})


def seed_native_budget(session: Session, **policy: float) -> None:
    session.add(ServiceSetting(
        setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET, setting_kind="runtime",
        enabled=True, status="ready", config_json={"providers": {"openai": policy}},
    ))
    session.commit()


def reserve(
    session: Session, run: RunRecord, request: ProviderExecutionRequest,
    service: ProviderBudgetService | None = None,
) -> NativeTextBudgetClaimReceipt:
    return (service or ProviderBudgetService()).claim_native_text(
        session=session, run=run, request=request, provider_id="openai",
    )


def test_native_cap_exactly_filled_and_one_grid_unit_above_is_rejected(
    native_budget_url: str,
) -> None:
    quote = {**QUOTE, "price_input": 0, "price_output": 50_000, "price_cache_read": 0}
    with get_session(native_budget_url) as session:
        seed_native_budget(session, daily_cny=0.15, monthly_cny=0.15)
        for index in range(3):
            run, request = native_request(f"exact-{index}", quote=quote)
            assert reserve(session, run, request).estimated_cost_cny == 0.05
            session.commit()
        run, request = native_request("over-tick", quote={**quote, "price_output": 0.001})
        with pytest.raises(ProviderExecutionError) as error:
            reserve(session, run, request)
        assert error.value.error_code == "provider.budget_exceeded"
        session.commit()
        assert len(list(session.scalars(select(ProviderBudgetClaim)))) == 6
        counters = session.scalars(select(ProviderBudgetCounter))
        assert {(r.unit, r.reserved_cost) for r in counters} == {
            ("CNY", 0.15),
        }


def test_native_reservation_uses_chinese_input_highest_cache_rate_and_one_upper_bound(
    native_budget_url: str,
) -> None:
    run, request = native_request("bounds", quote={
        **QUOTE, "price_input": 2, "price_cache_read": 3, "price_cache_write": 4,
    }, endpoint="responses")
    request = replace(
        request, input_payload={
            "input": "汉" * 50, "max_tokens": 100, "params": {"max_output_tokens": 100},
        },
        policy={"max_output_tokens": 100, "max_completion_tokens": 100, TEXT_PRICE_CNY: {}},
    )
    with get_session(native_budget_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        assert reserve(session, run, request).estimated_cost_cny == 0.001


@pytest.mark.parametrize("quote", [
    None, {**QUOTE, "price_input": None}, {**QUOTE, "price_output": None},
    {**QUOTE, "unit": "per_token_cny"}, {**QUOTE, "price_cache_read": 0.0001},
])
def test_native_preflight_rejects_missing_partial_or_damaged_quotes(
    native_budget_url: str, quote: dict[str, object] | None,
) -> None:
    run, request = native_request("no-price", quote=quote)
    with get_session(native_budget_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        with pytest.raises(ProviderExecutionError, match="frozen CNY text quote"):
            reserve(session, run, request)
        session.commit()
        assert not list(session.scalars(select(ProviderBudgetCounter)))


def test_native_limits_zero_and_attempt_identity_are_not_inherited_from_usd(
    native_budget_url: str,
) -> None:
    free = {**QUOTE, "price_input": 0, "price_cache_read": 0, "price_output": 0}
    run, request = native_request("zero", quote=free)
    service = ProviderBudgetService()
    with get_session(native_budget_url) as session:
        seed_native_budget(session, daily_usd=1, monthly_usd=1, daily_cny=1)
        with pytest.raises(ProviderExecutionError, match="CNY day and month limits"):
            reserve(session, run, request)
        setting = session.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        assert setting is not None
        setting.config_json = {"providers": {"openai": {
            "daily_usd": 1, "monthly_usd": 1, "daily_cny": 1, "monthly_cny": 1,
        }}}
        with pytest.raises(ProviderExecutionError, match="CNY day and month limits"):
            reserve(session, run, request)
        # Exercise the supported USD path before the explicit CNY transition.
        # Change only the policy fixture, never the existing counter.
        setting.config_json = {"providers": {"openai": {"daily_usd": 1, "monthly_usd": 1}}}
        old = service.reserve_legacy(
            session=session, run=run, request=request, provider_id="openai",
            model_id=request.model_id,
        )
        assert old is not None and len(old.claim_ids) == 2
        legacy_claims = session.scalars(select(ProviderBudgetClaim).where(
            ProviderBudgetClaim.claim_id.in_(old.claim_ids),
        ))
        assert {
            (claim.period_kind, claim.unit, claim.reserved_cost) for claim in legacy_claims
        } == {
            ("day", "USD", 0.05),
            ("month", "USD", 0.05),
        }
        setting.config_json = {"providers": {"openai": {"daily_cny": 1, "monthly_cny": 1}}}
        first = reserve(session, run, request)
        assert first.estimated_cost_cny == 0.0
        replay = reserve(session, run, request)
        assert replay == replace(first, replayed=True, dispatch_request=None)
        retry = reserve(session, run, replace(request, retry_count=1))
        assert not set(retry.claim_ids) & set(first.claim_ids)
        copy = dict(run.policy_json["routing_candidates"][0], instance_id="other-slot")
        copy[TEXT_PRICE_CNY] = {**copy[TEXT_PRICE_CNY], "route_fingerprint": "b" * 64}
        run.policy_json["routing_candidates"].append(copy)
        run.policy_json[FROZEN_TEXT_ROUTES]["other-slot"] = "b" * 64
        switch = reserve(session, run, replace(request, instance_id="other-slot"))
        assert not set(switch.claim_ids) & set(first.claim_ids + retry.claim_ids)
        counters = session.scalars(select(ProviderBudgetCounter))
        assert {(r.unit, r.reserved_cost) for r in counters} == {
            ("USD", 0.05), ("CNY", 0.0),
        }
        run.policy_json["routing_candidates"][0][TEXT_PRICE_CNY]["revision"] = "changed"
        with pytest.raises(ProviderExecutionError, match="frozen claims"):
            reserve(session, run, request)
        assert len(list(session.scalars(select(ProviderBudgetClaim)))) == 8


def test_native_grid_can_carry_a_tick_after_a_large_balance() -> None:
    assert cny_amount(cny_amount(10_000) + Decimal("0.000000001")) == Decimal("10000.000000001")
    assert cny_amount(Decimal("3999999.999999999")) == Decimal("3999999.999999999")


@pytest.mark.parametrize(("endpoint", "payload", "wire_key", "value"), [
    ("responses", {"input": "字", "extra": {"max_output_tokens": 4096}},
     "max_output_tokens", 4096),
    ("responses", {"input": "字", "params": {"extra": {"max_output_tokens": 4096}}},
     "max_output_tokens", 4096),
    ("chat_completions", {"input": "字", "max_tokens": 10, "n": 4}, "n", 4),
    ("chat_completions", {"input": "字", "max_tokens": 10, "params": {"n": 4}}, "n", 4),
])
def test_native_reservation_rejects_unbounded_wire_options(
    native_budget_url: str, endpoint: str, payload: dict[str, object], wire_key: str, value: int,
) -> None:
    run, request = native_request("unsafe-wire", endpoint=endpoint)
    request = replace(request, input_payload=payload)
    adapter = OpenAIProviderAdapter(base_url="https://fixture.invalid/v1", api_key="fixture")
    _, body = adapter._build_http_request(request)  # construct only, never send
    assert body[wire_key] == value
    with get_session(native_budget_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        with pytest.raises(ProviderExecutionError, match="unbounded CNY text options"):
            reserve(session, run, request)
        session.commit()
        assert not list(session.scalars(select(ProviderBudgetCounter)))
        assert not list(session.scalars(select(ProviderBudgetClaim)))


def test_native_reservation_accepts_single_completion_and_normal_wp_options(
    native_budget_url: str,
) -> None:
    run, request = native_request("bounded-wire", endpoint="responses")
    request = replace(
        request, policy={},
        input_payload={"input": "字", "params": {"max_output_tokens": 10, "temperature": 0},
                       "n": 1, "extra": {}},
    )
    adapter = OpenAIProviderAdapter(base_url="https://fixture.invalid/v1", api_key="fixture")
    path, body = adapter._build_http_request(request)
    assert path == "/responses" and body["max_output_tokens"] == 10
    with get_session(native_budget_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        assert reserve(session, run, request).estimated_cost_cny == 0.000082


@pytest.mark.parametrize(("endpoint", "proof", "request_endpoint"), [
    (None, "valid", "responses"), ("responses", "valid", ""),
    ("chat", "valid", "chat"), ("image_generations", "valid", "image_generations"),
    ("embeddings", "valid", "embeddings"), ("responses", "valid", "chat_completions"),
    ("responses", "missing", "responses"), ("responses", "list", "responses"),
    ("responses", "wrong-instance", "responses"), ("responses", "invalid", "responses"),
    ("responses", "short", "responses"),
])
def test_native_reservation_rejects_unproven_protocol_before_creating_a_pair(
    native_budget_url: str, endpoint: str | None, proof: str, request_endpoint: str,
) -> None:
    run, request = native_request("unproven-route", endpoint="responses")
    candidate = run.policy_json["routing_candidates"][0]
    if endpoint is None:
        candidate.pop("endpoint_variant")
    else:
        candidate["endpoint_variant"] = endpoint
    if proof == "missing":
        run.policy_json.pop(FROZEN_TEXT_ROUTES)
    elif proof != "valid":
        run.policy_json[FROZEN_TEXT_ROUTES] = {
            "list": ["a" * 64], "wrong-instance": {"wrong": "a" * 64},
            "invalid": {request.instance_id: "g" * 64}, "short": {request.instance_id: "a"},
        }[proof]
    with get_session(native_budget_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        with pytest.raises(ProviderExecutionError, match="CNY"):
            reserve(session, run, replace(request, endpoint_variant=request_endpoint))
        session.commit()
        assert not list(session.scalars(select(ProviderBudgetCounter)))
        assert not list(session.scalars(select(ProviderBudgetClaim)))


@pytest.mark.parametrize(("endpoint", "path"), [
    ("responses", "/v1/responses"), ("chat_completions", "/v1/chat/completions"),
    ("ollama_chat", "/api/chat"),
])
@pytest.mark.parametrize(("input_options", "policy", "cap"), [
    ({}, {}, 1024),
    ({}, {"max_output_tokens": 10}, 10),
    ({"max_tokens": 50, "max_output_tokens": 50}, {}, 50),
    ({"max_tokens": 45, "params": {"max_completion_tokens": 45}}, {"max_output_tokens": 45}, 45),
])
def test_native_output_cap_is_one_value_on_the_wire_in_context_and_in_both_periods(
    native_budget_url: str, endpoint: str, path: str,
    input_options: dict[str, object], policy: dict[str, object], cap: int,
) -> None:
    clock = [datetime(2026, 12, 31, 23, 59, tzinfo=UTC)]
    service = ProviderBudgetService(now_factory=lambda: clock[0])
    run, request = native_request("bounded-request", endpoint=endpoint)
    request = replace(request, input_payload={"input": "字", **input_options},
                      policy=policy, context_window=2048)
    original = deepcopy(request)
    sent: list[dict[str, object]] = []

    def respond(outbound: httpx.Request) -> httpx.Response:
        assert outbound.url.host == "fixture.invalid" and outbound.url.path == path
        sent.append(json.loads(outbound.content))
        return httpx.Response(200, json={
            "status": "completed", "output_text": "OK", "done": True, "done_reason": "stop",
            "choices": [{"finish_reason": "stop", "message": {"content": "OK"}}],
            "message": {"role": "assistant", "content": "OK"},
            "usage": {"input_tokens": 1, "output_tokens": 1,
                      "prompt_tokens": 1, "completion_tokens": 1},
        })

    adapter = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1", api_key="fixture",
        transport=httpx.MockTransport(respond), model_metadata_overrides={request.model_id: {
            "endpoint_variant": endpoint, "source": "fixture", "revision": "v1",
        }},
    )
    with get_session(native_budget_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        receipt = reserve(session, run, request, service)
        dispatch = receipt.dispatch_request
        assert not receipt.replayed and dispatch is not None and dispatch is not request
        context = assess_context_budget(
            dispatch.input_payload, context_window=dispatch.context_window,
            execution_kind=dispatch.execution_kind, endpoint_variant=dispatch.endpoint_variant,
        )
        assert context is not None and context.requested_output_tokens == cap
        adapter.execute(dispatch)
        assert len(sent) == 1 and request == original
        body = sent[0]
        caps = {k: v for k, v in body.items()
                if k in {"max_tokens", "max_output_tokens", "max_completion_tokens"}}
        if endpoint == "responses":
            assert caps == {"max_output_tokens": cap}
        elif endpoint == "chat_completions":
            assert caps == {"max_completion_tokens" if cap == 45 else "max_tokens": cap}
        else:
            assert caps == {} and body["options"] == {"num_predict": cap}
        expected = float(Decimal(2 + cap * 8) / 1_000_000)
        assert receipt.estimated_cost_cny == expected
        session.commit()
        clock[0] += timedelta(minutes=2)
        replay = reserve(session, run, request, service)
        assert replay.replayed and replay.claim_ids == receipt.claim_ids
        assert replay.dispatch_request is None
        session.commit()
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2 and {row.reserved_cost for row in claims} == {expected}
        counters = list(session.scalars(select(ProviderBudgetCounter)))
        assert len(counters) == 2 and all(
            row.period_start_at.year == 2026 and row.reserved_cost == expected for row in counters
        )


@pytest.mark.parametrize(("input_options", "policy"), [
    ({"max_tokens": 20, "max_output_tokens": 30}, {}),
    ({"max_tokens": 20, "params": {"max_tokens": 30}}, {}),
    ({"max_tokens": 20}, {"max_completion_tokens": 30}),
    ({"max_tokens": False}, {"max_output_tokens": 16}),
    ({"params": {"max_tokens": 0}}, {}),
    ({}, {"max_output_tokens": None}),
    ({}, {"max_completion_tokens": "12"}),
    ({"max_output_tokens": 2**31}, {}),
    ({"params": {"max_output_tokens": 1.5}}, {}),
])
def test_native_rejects_conflicting_or_invalid_explicit_caps_without_claims(
    native_budget_url: str, input_options: dict[str, object], policy: dict[str, object],
) -> None:
    run, request = native_request("invalid-cap")
    with get_session(native_budget_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        with pytest.raises(ProviderExecutionError, match="CNY text options"):
            reserve(session, run, replace(request, input_payload=input_options, policy=policy))
        session.commit()
        assert not list(session.scalars(select(ProviderBudgetClaim)))
        assert not list(session.scalars(select(ProviderBudgetCounter)))


def test_native_context_rejection_uses_normalized_cap_and_leaves_no_claims(
    native_budget_url: str,
) -> None:
    run, request = native_request("context-reject", endpoint="responses")
    request = replace(request, input_payload={"input": "字"},
                      policy={"max_tokens": 50}, context_window=66)
    with get_session(native_budget_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        with pytest.raises(ProviderExecutionError) as error:
            reserve(session, run, request)
        assert error.value.error_code == "provider.context_overflow"
        assert error.value.usage_context["requested_output_tokens"] == 50
        session.commit()
        assert not list(session.scalars(select(ProviderBudgetClaim)))
        assert not list(session.scalars(select(ProviderBudgetCounter)))


@pytest.mark.parametrize("context_window", [None, 676])
def test_native_reservation_counts_schema_at_highest_input_rate_with_or_without_context_window(
    native_budget_url: str, context_window: int | None,
) -> None:
    run, request = schema_bounded_request("schema-bound")
    with get_session(native_budget_url) as session:
        seed_native_budget(session, daily_cny=0.00284, monthly_cny=0.00284)
        if context_window is not None:
            with pytest.raises(ProviderExecutionError) as error:
                reserve(session, run, replace(request, context_window=context_window - 1))
            assert error.value.error_code == "provider.context_overflow"
            assert error.value.usage_context["estimated_total_tokens"] == 676  # 610 + 50 + 16
            session.commit()
            assert not list(session.scalars(select(ProviderBudgetClaim)))
            assert not list(session.scalars(select(ProviderBudgetCounter)))
        receipt = reserve(session, run, replace(request, context_window=context_window))
        assert receipt.dispatch_request is not None
        assert receipt.estimated_cost_cny == 0.00284  # (610 × 4 + 50 × 8) / 1M
        counters = list(session.scalars(select(ProviderBudgetCounter)))
        assert {counter.period_kind for counter in counters} == {"day", "month"}
        assert all(counter.reserved_cost == 0.00284 for counter in counters)


def test_request_cannot_supply_a_legacy_budget_floor() -> None:
    _, request = native_request("legacy-floor")
    with pytest.raises(TypeError, match="budget_minimum_cost_usd"):
        replace(request, budget_minimum_cost_usd=0.015)


@pytest.mark.parametrize(("field", "value"), [
    ("price_input", 2.0), ("price_output", 0.0), ("price_cache_read", 0.04),
    ("price_cache_write", 2.0),
])
def test_native_reservation_rejects_legacy_rates_without_occupancy(
    native_budget_url: str, field: str, value: float,
) -> None:
    run, request = native_request("mixed-request")
    with get_session(native_budget_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        with pytest.raises(ProviderExecutionError, match="cannot include legacy USD prices"):
            reserve(session, run, replace(request, **{field: value}))
        session.commit()
        assert not list(session.scalars(select(ProviderBudgetCounter)))
        assert not list(session.scalars(select(ProviderBudgetClaim)))
        assert reserve(session, run, request).dispatch_request is not None


@pytest.mark.parametrize("endpoint", ["responses", "chat_completions", "ollama_chat"])
@pytest.mark.parametrize("model", ["deepseek-v4-flash", "plain-model"])
def test_native_dispatch_keeps_usage_without_legacy_estimation(
    native_budget_url: str, monkeypatch: pytest.MonkeyPatch, endpoint: str, model: str,
) -> None:
    run, request = native_request("usage-only", endpoint=endpoint)
    request = replace(request, model_id=model, input_payload={"input": "short"})
    run.policy_json["routing_candidates"][0]["model_id"] = model
    delivered = []
    replies = {
        "responses": {"output_text": "ok", "status": "completed",
                      "usage": {"input_tokens": 1000, "output_tokens": 100}},
        "chat_completions": {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                             "usage": {"prompt_tokens": 1000, "completion_tokens": 100}},
        "ollama_chat": {"message": {"content": "ok"}, "done": True,
                        "prompt_eval_count": 1000, "eval_count": 100},
    }

    def reply(sent: httpx.Request) -> httpx.Response:
        delivered.append(json.loads(sent.content))
        return httpx.Response(200, json=replies[endpoint])

    real_estimate = openai_module.estimate_token_cost
    calls = []

    def track_legacy_estimate(*args, **kwargs):
        calls.append(kwargs)
        return real_estimate(*args, **kwargs)

    monkeypatch.setattr(openai_module, "estimate_token_cost", track_legacy_estimate)
    adapter = OpenAIProviderAdapter(
        api_key="fixture", base_url="https://fixture.invalid", transport=httpx.MockTransport(reply),
        model_metadata_overrides={model: {
            "endpoint_variant": endpoint, "source": "operator", "revision": "v1",
        }},
    )
    with get_session(native_budget_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        receipt = reserve(session, run, request)
        dispatch = receipt.dispatch_request
        assert dispatch is not None and dispatch.skip_legacy_text_cost
        assert not request.skip_legacy_text_cost
        session.commit()
        native = adapter.execute(dispatch)
        assert not calls and native.reported_usage is not None
        assert native.budget_cost_usd() is None and not native.cost_estimate_mode
        assert (
            delivered[0].keys().isdisjoint({"skip_legacy_text_cost", "price_input", "price_output"})
        )
        old = adapter.execute(replace(dispatch, skip_legacy_text_cost=False))
        assert native.reported_usage == old.reported_usage and delivered[0] == delivered[1]
        assert len(calls) == 1
        assert (old.cost > 0) == (model == "deepseek-v4-flash")
        assert (old.budget_cost_usd() is not None) == (model == "deepseek-v4-flash")
        replay = reserve(session, run, request)
        assert replay.replayed and replay.dispatch_request is None


def test_native_chain_validation_requires_snapshot_order_and_protocol(
    native_budget_url: str,
) -> None:
    run, request = native_request("chain-proof", endpoint="responses")
    service = ProviderBudgetService()
    attempt = NativeTextBudgetAttempt("openai", request.model_id, request.instance_id, 0)
    with get_session(native_budget_url) as session:
        run.policy_json["routing_explainability"] = {"candidate_order": [request.instance_id]}
        service.validate_native_text_chain(
            execution_kind=run.execution_kind, policy=run.policy_json,
            routes=[(attempt, "responses", None)],
        )
        run.policy_json["routing_explainability"] = {"candidate_order": ["other"]}
        with pytest.raises(ProviderExecutionError, match="frozen text candidate order"):
            service.validate_native_text_chain(
                execution_kind=run.execution_kind, policy=run.policy_json,
                routes=[(attempt, "responses", None)],
            )
        run.policy_json["routing_explainability"] = {"candidate_order": [request.instance_id]}
        run.policy_json[FROZEN_TEXT_ROUTES]["extra"] = "b" * 64
        with pytest.raises(ProviderExecutionError, match="frozen text candidate order"):
            service.validate_native_text_chain(
                execution_kind=run.execution_kind, policy=run.policy_json,
                routes=[(attempt, "responses", None)],
            )
        session.rollback()


@pytest.mark.parametrize("misuse", ["customer", "wrong_ability", "wrong_site", "no_flag"])
def test_admin_trial_marker_cannot_replace_customer_metering(
    native_budget_url: str, misuse: str,
) -> None:
    budget = ProviderBudgetService()
    run, request = native_request("model_test_guard", endpoint="responses")
    run.profile_id = "admin.model-test"
    run.ability_name = "other" if misuse == "wrong_ability" else run.profile_id
    run.site_id = "other" if misuse == "wrong_site" else "admin-model-test"
    run.account_id = "customer" if misuse == "customer" else None
    run.policy_json = {**(run.policy_json or {}), "admin_model_test": misuse != "no_flag"}
    request = replace(request, site_id=run.site_id, profile_id=run.profile_id,
                      ability_name=run.ability_name)
    with get_session(native_budget_url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        receipt = reserve(session, run, request, budget)
        session.commit()
        with pytest.raises(ValueError, match="call metering"), budget.native_text_settlement(
            session=session, run=run, claim_ids=receipt.claim_ids, usage=None,
            endpoint_variant="responses", dispatch_request=receipt.require_dispatch(),
            attempt=NativeTextBudgetAttempt("openai", request.model_id, request.instance_id, 0),
        ):
            pass
        assert [c.status for c in session.scalars(select(ProviderBudgetClaim))] == [
            "claimed", "claimed",
        ]
