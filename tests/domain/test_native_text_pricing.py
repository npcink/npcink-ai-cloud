from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from app.adapters.providers.base import ProviderExecutionRequest
from app.adapters.providers.compatibility import NormalizedProviderUsage
from app.adapters.providers.litellm_gateway import LiteLLMGatewayProviderAdapter
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.core.db import get_session
from app.core.models import (
    CreditLedgerEntry,
    ProviderBudgetClaim,
    ProviderCallRecord,
    ProviderConnection,
    RunRecord,
    UsageMeterEvent,
)
from app.domain.catalog.pricing import (
    CNY_TEXT_PRICE_UNIT,
    TEXT_PRICE_CNY,
    CnyTextCostEstimate,
    estimate_cny_text_cost,
    read_text_price_cny,
)
from app.domain.catalog.service import CatalogService
from app.domain.commercial.mixins import _runtime_mixin
from app.domain.provider_connections.service import (
    ProviderConnectionAdminError,
    ProviderConnectionAdminService,
)
from app.domain.runtime.errors import RuntimeErrorBase
from app.domain.runtime.models import RuntimeRequest
from tests.domain.test_runtime_provider_execution_characterization import (
    runtime_harness,
    runtime_request,
)
from tests.domain.test_runtime_provider_transactions import enable_spend_budget, provider

USAGE = NormalizedProviderUsage(
    total_input_tokens=1_000, uncached_input_tokens=500, cache_read_tokens=500,
    cache_write_tokens=0, output_tokens=100,
)
QUOTE = {
    "unit": CNY_TEXT_PRICE_UNIT,
    "source": "fixture-operator-verified",
    "revision": "fixture-cny-peak",
    "price_input": 2.0,
    "price_output": 8.0,
    "price_cache_read": 0.04,
}


def test_cny_quote_amount_and_completeness() -> None:
    assert estimate_cny_text_cost(USAGE, QUOTE) == CnyTextCostEstimate(0.001820, "cache_rates")
    assert estimate_cny_text_cost(USAGE, {**QUOTE, "price_output": None}) == (
        CnyTextCostEstimate(None, "partial_rates")
    )
    assert estimate_cny_text_cost(USAGE, {
        **QUOTE, "price_input": None, "price_output": None, "price_cache_read": None,
    }) == CnyTextCostEstimate(None, "unpriced")
    assert estimate_cny_text_cost(USAGE, {
        **QUOTE, "price_input": 0, "price_output": 0, "price_cache_read": 0,
    }) == CnyTextCostEstimate(0, "cache_rates")
    assert estimate_cny_text_cost(USAGE, {**QUOTE, "price_cache_read": None}) == (
        CnyTextCostEstimate(0.002800, "conservative_input_rate")
    )
    missing_usage = NormalizedProviderUsage(0, 0, 0, 0, 0)
    assert estimate_cny_text_cost(missing_usage, QUOTE) == CnyTextCostEstimate(None, "usage_missing")


@pytest.mark.parametrize("override", [
    {"unit": "per_million_tokens_usd"}, {"unit": "unknown"}, {"unit": "per_token_cny"},
    {"unit": "per_second_cny"}, {"unit": None}, {"source": ""}, {"revision": 1},
    {"price_input": "2"}, {"price_input": True}, {"price_input": -1},
    {"price_input": float("inf")}, {"price_input": 10**400},
])
def test_native_quote_requires_declared_unit_provenance_and_rates(override: dict) -> None:
    assert estimate_cny_text_cost(USAGE, {**QUOTE, **override}) == (
        CnyTextCostEstimate(None, "invalid_quote")
    )


def test_raw_provider_price_fields_cannot_supply_a_native_quote() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/model/info"):
            return httpx.Response(200, json={"data": [
                {"model_name": "per-token", "model_info": {
                    "input_cost_per_token": 0.000002, "output_cost_per_token": 0.000008,
                    TEXT_PRICE_CNY: QUOTE,
                }},
                {"model_name": "per-second", "model_info": {"input_cost_per_second": 3}},
            ]})
        assert request.url.path.endswith("/models")
        return httpx.Response(200, json={"data": [{
            "id": "legacy-model", "price_input": 0.30, "price_output": 1.20,
            TEXT_PRICE_CNY: QUOTE,
        }]})

    transport = httpx.MockTransport(respond)
    models = LiteLLMGatewayProviderAdapter(
        base_url="http://127.0.0.1:1", transport=transport,
    ).fetch_catalog().models
    models += OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1", api_key="fixture", transport=transport,
    ).fetch_catalog().models
    assert len(models) == 3
    for model in models:
        quote = read_text_price_cny(model.raw_json)
        assert quote is None
        assert estimate_cny_text_cost(USAGE, quote) == CnyTextCostEstimate(None, "unpriced")


@pytest.mark.parametrize("override", [
    {TEXT_PRICE_CNY: QUOTE},
    {"price_input": 2, "price_unit": CNY_TEXT_PRICE_UNIT},
    {"price_input": 2, "currency": "CNY"},
    {"price_output": 8, "unit": "per_second"},
])
def test_connection_write_does_not_accept_native_price_or_relabel_legacy_rate(
    tmp_path: Path, override: dict,
) -> None:
    with runtime_harness(tmp_path, [provider()]) as harness:
        service = ProviderConnectionAdminService(harness.database_url, harness.service.settings)
        with pytest.raises(ProviderConnectionAdminError) as error:
            service.save_connection({
                "connection_id": "fixture_quote", "provider_id": "fixture_quote",
                "kind": "openai_compatible", "enabled": False,
                "config": {"model_metadata_overrides": {"model_primary": override}},
            })
        assert error.value.error_code == "provider_connection.price_unit_not_supported"
        with get_session(harness.database_url) as session:
            assert session.get(ProviderConnection, "fixture_quote") is None


@pytest.mark.parametrize("damaged_snapshot", [False, True])
def test_catalog_to_saved_text_quote_isolated_from_legacy_dispatch_and_fx(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, damaged_snapshot: bool,
) -> None:
    adapter = provider(outcomes=[{
        "output": {"output_text": "fixture draft"}, "tokens_in": 1_000,
        "tokens_out": 100, "cost": 0.000273,
    }])
    requests: list[ProviderExecutionRequest] = []
    adapter.before_execute = requests.append
    with runtime_harness(tmp_path, [adapter]) as harness:
        service = harness.service
        enable_spend_budget(harness.database_url)
        catalog = CatalogService(harness.database_url, providers={adapter.provider_id: adapter})
        snapshot = adapter.fetch_catalog()

        def publish(price_input: float, quote: dict | None = None) -> None:
            raw = {"runtime_pricing": {"cache_read": 0.006}}
            if quote is not None:
                raw[TEXT_PRICE_CNY] = quote
            catalog.store_provider_snapshot(replace(snapshot, models=[replace(
                snapshot.models[0], price_input=price_input, price_output=1.20, raw_json=raw,
            )]))

        def queued_request(key: str) -> RuntimeRequest:
            request = runtime_request(idempotency_key=key, allow_fallback=False, retry_max=0)
            request.execution_pattern = "whole_run_offload"
            request.task_backend = {"enabled": True, "mode": "polling"}
            return request

        def amounts() -> list[tuple[int, str, str | None, float, dict | None]]:
            with get_session(harness.database_url) as session:
                return [(row.id, row.meter_key, row.currency, row.quantity, row.payload_json)
                        for row in session.scalars(select(UsageMeterEvent).where(
                            UsageMeterEvent.meter_key.in_(["cost", "cost_cny"]),
                        ).order_by(UsageMeterEvent.id))]

        publish(0.30)
        legacy_request = queued_request("legacy-quote")
        legacy = service.execute(legacy_request)
        assert legacy.status == "queued"
        # Publish a new quote after admission. The old run executes using its old snapshot.
        publish(99.0, QUOTE)
        processed = service.process_next_queued_run(timeout_seconds=0)
        assert processed and processed["status"] == "succeeded"
        sent, = requests
        assert (sent.price_input, sent.price_cache_read, sent.price_output) == (0.30, 0.006, 1.20)
        assert TEXT_PRICE_CNY not in sent.policy["routing_candidates"][0]
        old_amounts = amounts()
        assert [(key, unit, value) for _, key, unit, value, _ in old_amounts] == [
            ("cost", "USD", 0.000273), ("cost_cny", "CNY", 0.001966),
        ]
        monkeypatch.setattr(
            _runtime_mixin, "resolve_accounting_fx_rate", lambda *a, **k: pytest.fail("entered FX"),
        )

        def admission_counts() -> tuple[int, int]:
            with get_session(harness.database_url) as session:
                return (
                    session.scalar(select(func.count()).select_from(RunRecord)),
                    session.scalar(select(func.count()).select_from(CreditLedgerEntry)),
                )

        marked_request = queued_request("cny-quote")
        snapshot_candidates = service.resolve(marked_request)["candidates"]
        saved = snapshot_candidates[0]
        assert saved[TEXT_PRICE_CNY] == QUOTE
        assert saved["price_input"] == 99.0  # The old field is never populated by the CNY quote.
        before_admission = admission_counts()
        for refused in (marked_request, runtime_request(
            idempotency_key="cny-inline", allow_fallback=False, retry_max=0,
        )):
            with pytest.raises(RuntimeErrorBase, match="native CNY pricing") as blocked:
                service.execute(refused)
            assert blocked.value.status_code == 503
        assert admission_counts() == before_admission

        # No public writer accepts this quote. Inject the real serialized candidate into
        # a legacy-admitted SQLite fixture to check the worker fence independently.
        publish(123.0)
        marked = service.execute(marked_request)
        assert marked.status == "queued"
        with get_session(harness.database_url) as session:
            row = session.get(RunRecord, marked.run_id)
            assert row is not None and row.policy_json is not None
            row.policy_json = {**row.policy_json, "routing_candidates": snapshot_candidates}
            session.commit()
        with get_session(harness.database_url) as session:
            row = session.get(RunRecord, marked.run_id)
            assert row is not None and row.policy_json is not None
            typed_candidate = service._deserialize_routing_candidates(row.policy_json)[0]
            assert typed_candidate.text_price_cny == QUOTE
            assert estimate_cny_text_cost(USAGE, typed_candidate.text_price_cny) == (
                CnyTextCostEstimate(0.001820, "cache_rates")
            )
            if damaged_snapshot:
                row.policy_json = {**row.policy_json, "routing_candidates": [{TEXT_PRICE_CNY: None}]}
                session.commit()

        monkeypatch.setattr(
            service, "_get_execution_input_payload",
            lambda *a, **k: pytest.fail("entered worker execution preparation"),
        )
        result = service.process_next_queued_run(timeout_seconds=0)
        assert result and result["status"] == "failed" and result["run_id"] == marked.run_id
        for original_request, original_id, status in (
            (legacy_request, legacy.run_id, "succeeded"),
            (marked_request, marked.run_id, "failed"),
        ):
            replay = service.execute(original_request)
            assert replay.idempotent_replay and replay.run_id == original_id and replay.status == status
        assert len(requests) == 1 and amounts() == old_amounts
        with get_session(harness.database_url) as session:
            assert session.scalars(select(ProviderCallRecord.run_id)).all() == [legacy.run_id]
            assert session.scalars(select(ProviderBudgetClaim.run_id)).all() == [legacy.run_id] * 2
