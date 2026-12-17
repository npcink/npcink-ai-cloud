from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from app.adapters.providers.base import ProviderExecutionRequest
from app.adapters.providers.compatibility import NormalizedProviderUsage
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.adapters.repositories.catalog_repository import (
    CatalogRepository,
    provider_route_identities,
)
from app.core.db import get_session
from app.core.models import (
    CatalogInstance,
    CatalogModel,
    CreditLedgerEntry,
    ProviderBudgetClaim,
    ProviderCallRecord,
    ProviderConnection,
    RoutingBinding,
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
from app.domain.catalog.service import CatalogPublishConflict, CatalogService
from app.domain.model_capabilities.evidence import capability_route_fingerprint
from app.domain.provider_connections.service import (
    ProviderConnectionAdminError,
    ProviderConnectionAdminService,
)
from app.domain.routing.errors import RoutingNoCandidatesError
from app.domain.runtime.errors import RuntimeErrorBase
from app.domain.runtime.models import RuntimeRequest
from tests.conftest import bind_fixture_provider_route, seed_verified_text_model_evidence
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
    assert estimate_cny_text_cost(missing_usage, QUOTE) == CnyTextCostEstimate(
        None, "usage_missing",
    )



def test_one_cny_cache_hit_keeps_positive_cost() -> None:
    usage = NormalizedProviderUsage(1, 0, 0, 1, 0)
    assert estimate_cny_text_cost(usage, QUOTE) == CnyTextCostEstimate(0.00000004, "cache_rates")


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
        assert request.url.path.endswith("/models")
        return httpx.Response(200, json={"data": [
            {"id": "legacy-model", "price_input": 0.30, "price_output": 1.20,
             TEXT_PRICE_CNY: QUOTE},
            {"id": "per-token", "input_cost_per_token": 0.000002,
             "output_cost_per_token": 0.000008, TEXT_PRICE_CNY: QUOTE},
            {"id": "per-second", "input_cost_per_second": 3},
        ]})

    models = OpenAIProviderAdapter(
        base_url="https://fixture.invalid/v1", api_key="fixture",
        transport=httpx.MockTransport(respond),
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


@pytest.mark.parametrize(("feature", "damaged_snapshot"), [
    ("text", False), ("text", True), ("vision", False), ("text_generation", False),
])
def test_catalog_to_saved_text_quote_isolated_from_legacy_dispatch_and_fx(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, feature: str, damaged_snapshot: bool,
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

        def seed_catalog_pricing(price_input: float, quote: dict | None = None) -> None:
            # This fixture represents stored operator evidence, not an accepted upstream price.
            raw = {"runtime_pricing": {"cache_read": 0.006}}
            if quote is not None:
                raw[TEXT_PRICE_CNY] = quote
            with get_session(harness.database_url) as session:
                model = session.get_one(CatalogModel, adapter.model_id)
                model.feature = feature
                model.price_input = price_input
                model.price_output = 1.20
                model.raw_json = raw
                session.commit()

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

        seed_catalog_pricing(0.30)
        legacy_request = queued_request("legacy-quote")
        legacy = service.execute(legacy_request)
        assert legacy.status == "queued"
        # Seed new operator evidence after admission; the old run keeps its old snapshot.
        seed_catalog_pricing(99.0, QUOTE)
        with pytest.raises(CatalogPublishConflict) as blocked_publish:
            catalog.refresh_catalog()
        assert blocked_publish.value.error_code == "catalog.cost_evidence_protected"
        processed = service.process_next_queued_run(timeout_seconds=0)
        assert processed and processed["status"] == "succeeded"
        sent, = requests
        assert (sent.price_input, sent.price_cache_read, sent.price_output) == (0.30, 0.006, 1.20)
        assert TEXT_PRICE_CNY not in sent.policy["routing_candidates"][0]
        old_amounts = amounts()
        assert old_amounts == []  # Legacy amounts cannot create monetary events.

        def admission_counts() -> tuple[int, int]:
            with get_session(harness.database_url) as session:
                return (
                    session.scalar(select(func.count()).select_from(RunRecord)),
                    session.scalar(select(func.count()).select_from(CreditLedgerEntry)),
                )

        marked_request = queued_request("cny-quote")
        assert TEXT_PRICE_CNY not in service.resolve(marked_request)["selected_candidate"]
        route = service.routing_service.resolve(
            profile_id=marked_request.profile_id, execution_kind="text"
        )
        snapshot_candidates = service._apply_routing_snapshot({}, route)["routing_candidates"]
        saved = snapshot_candidates[0]
        assert saved[TEXT_PRICE_CNY] == QUOTE
        legacy_price_keys = ("price_input", "price_output", "price_cache_read", "price_cache_write")
        assert all(saved[key] is None for key in legacy_price_keys)
        with get_session(harness.database_url) as session:
            model = session.get_one(CatalogModel, adapter.model_id)
            assert model.price_input == 99.0 and model.raw_json[TEXT_PRICE_CNY] == QUOTE
        # A previously stored mixed snapshot is read without mutating its JSON.
        damaged = {**saved, **dict.fromkeys(legacy_price_keys, 99.0), TEXT_PRICE_CNY: None}
        (restored_damaged,) = service._deserialize_routing_candidates(
            {"routing_candidates": [damaged]}
        )
        assert restored_damaged.text_price_cny == {}
        assert all(getattr(restored_damaged, key) is None for key in legacy_price_keys)
        assert all(damaged[key] == 99.0 for key in legacy_price_keys)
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
        seed_catalog_pricing(123.0)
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
            assert all(getattr(typed_candidate, key) is None for key in legacy_price_keys)
            assert estimate_cny_text_cost(USAGE, typed_candidate.text_price_cny) == (
                CnyTextCostEstimate(0.001820, "cache_rates")
            )
            if damaged_snapshot:
                row.policy_json = {
                    **row.policy_json, "routing_candidates": [{TEXT_PRICE_CNY: None}],
                }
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
            assert (
                replay.idempotent_replay and replay.run_id == original_id
                and replay.status == status
            )
        assert len(requests) == 1 and amounts() == old_amounts
        with get_session(harness.database_url) as session:
            assert session.scalars(select(ProviderCallRecord.run_id)).all() == [legacy.run_id]
            assert session.scalars(select(ProviderBudgetClaim.run_id)).all() == [legacy.run_id] * 2


def test_vision_class_flash_quote_follows_only_shared_text_qualification(tmp_path: Path) -> None:
    adapter = provider()
    adapter.model_id = "deepseek-flash"
    adapter.before_execute = lambda request: pytest.fail("unexpected Provider dispatch")
    shared = {
        "wp-ai.short-text": "text",
        "wp-ai.editorial": "text",
        "wp-ai.classification": "text",
        "text.ai": "text",
    }
    independent = {
        "vision.default": ("vision", adapter.instance_id),
        "grok-imagine-image-quality": ("image_generation", "fixture-image"),
        "embed.default": ("embedding", "fixture-embed"),
    }
    with runtime_harness(tmp_path, [adapter]) as harness:
        service = harness.service
        enable_spend_budget(harness.database_url)
        snapshot = adapter.fetch_catalog()
        base = snapshot.models[0]
        instance = base.instances[0]
        models = [
            replace(
                base, model_id=model_id, feature=feature,
                instances=[replace(
                    instance, instance_id=instance_id, endpoint_variant=endpoint,
                    capability_tags=[feature, "balanced"],
                )],
            )
            for model_id, feature, instance_id, endpoint in (
                (adapter.model_id, "vision", adapter.instance_id, "responses"),
                ("fixture-image", "image_generation", "fixture-image", "image_generations"),
                ("fixture-embed", "embedding", "fixture-embed", "embeddings"),
            )
        ]
        catalog = CatalogService(harness.database_url, providers={adapter.provider_id: adapter})
        catalog.store_provider_snapshot(replace(snapshot, models=models))
        with get_session(harness.database_url) as session:
            for model in models:
                session.get_one(CatalogModel, model.model_id).raw_json = {TEXT_PRICE_CNY: QUOTE}
            session.add(ProviderConnection(
                connection_id=adapter.provider_id, provider_type="openai_compatible",
                display_name="Synthetic provider", base_url="https://fixture.invalid/v1",
                enabled=True, secret_ciphertext="fixture", source_role="execution_source",
                config_json={
                    "model_namespace_prefix": "", "model_ids": [model.model_id for model in models],
                },
            ))
            bindings = {
                "wp-ai.short-text": adapter.instance_id,
                **{profile: instance_id for profile, (_, instance_id) in independent.items()},
            }
            for profile, instance_id in bindings.items():
                session.merge(RoutingBinding(
                    profile_id=profile, candidate_instance_ids=[instance_id], revision="fixture",
                ))
            session.commit()

        for profile_id, execution_kind in shared.items():
            with pytest.raises(RoutingNoCandidatesError):
                service.routing_service.resolve(
                    profile_id=profile_id, execution_kind=execution_kind,
                )
        bind_fixture_provider_route(
            harness.database_url, adapter, connection_id=adapter.provider_id
        )
        seed_verified_text_model_evidence(harness.database_url)
        for profile_id, execution_kind in shared.items():
            request = replace(runtime_request(
                idempotency_key=f"pricing-{profile_id}", allow_fallback=False, retry_max=0,
            ), profile_id=profile_id, execution_kind=execution_kind)
            result = service.resolve(request)
            saved = result["candidates"]
            assert len(saved) == 1 and saved[0]["model_id"] == "deepseek-flash"
            assert saved[0]["endpoint_variant"] == "responses"
            assert TEXT_PRICE_CNY not in saved[0], profile_id
            route = service.routing_service.resolve(
                profile_id=profile_id, execution_kind=execution_kind
            )
            assert route.candidates[0].text_price_cny == QUOTE, profile_id
            expected = (
                "A verified CNY text quote" if execution_kind == "text" else "native CNY pricing"
            )
            with pytest.raises(RuntimeErrorBase, match=expected) as blocked:
                service.execute(request)
            assert blocked.value.status_code == 503

        # Neither shared nor independent vision is authorized by text evidence.
        with pytest.raises(RoutingNoCandidatesError):
            service.routing_service.resolve(profile_id="vision.ai", execution_kind="vision")
        with pytest.raises(RoutingNoCandidatesError):
            service.routing_service.resolve(profile_id="vision.default", execution_kind="vision")
        with get_session(harness.database_url) as session:
            repository = CatalogRepository(session)
            identities = provider_route_identities(repository.list_enabled_provider_connections())
            for capability, instance_id in independent.values():
                if capability == "embedding":
                    continue  # This legacy profile has no route proof requirement.
                current = session.get(CatalogInstance, instance_id)
                assert current is not None
                fingerprint = capability_route_fingerprint(
                    capability=capability, instance=current, route_identities=identities,
                )
                assert fingerprint
                repository.upsert_capability_evidence(
                    instance_id=instance_id, capability=capability, state="verified",
                    route_fingerprint=fingerprint, source="test_fixture", revision="test-fixture",
                    checked_at=datetime.now(UTC), error_code=None,
                )
            session.commit()
        # Both proofs now exist. A text quote still cannot authorize visual input.
        vision = service.routing_service.resolve(profile_id="vision.ai", execution_kind="vision")
        assert vision.selected_candidate.text_price_cny == QUOTE
        with pytest.raises(RuntimeErrorBase, match="native CNY pricing") as blocked:
            service.execute(replace(runtime_request(
                idempotency_key="pricing-vision.ai", allow_fallback=False, retry_max=0,
            ), profile_id="vision.ai", execution_kind="vision"))
        assert blocked.value.status_code == 503
        for profile_id, (execution_kind, instance_id) in independent.items():
            selected = service.routing_service.resolve(
                profile_id=profile_id, execution_kind=execution_kind,
            ).selected_candidate
            assert selected.instance_id == instance_id and selected.text_price_cny is None

        with get_session(harness.database_url) as session:
            for model in (RunRecord, CreditLedgerEntry, ProviderBudgetClaim, ProviderCallRecord):
                assert session.scalar(select(func.count()).select_from(model)) == 0
            assert session.scalar(select(func.count()).select_from(UsageMeterEvent)) == 0


@pytest.mark.parametrize(
    "payload",
    [
        {"input": [{"role": "user", "content": [{"type": "input_image", "file_id": "test"}]}]},
        {
            "messages": [
                {"role": "user", "content": [{"image_url": {"url": "data:image/png;base64,AA"}}]}
            ]
        },
        {"params": {"input": [{"type": "input_image", "file_id": "test"}]}},
        {"params": {"extra": {"messages": [{"images": ["test"]}]}}},
        {"input": [{"type": "function_call_output", "output": [{"type": "input_file"}]}]},
    ],
)
def test_generic_text_cannot_send_media(tmp_path: Path, payload):
    adapter = provider(outcomes=[])
    adapter.before_execute = lambda request: pytest.fail("unexpected media dispatch")
    with runtime_harness(tmp_path, [adapter]) as harness:
        request = replace(
            runtime_request(
                idempotency_key="no-media",
                allow_fallback=False,
                retry_max=0,
            ),
            input_payload=payload,
        )
        for action in (harness.service.resolve, harness.service.execute):
            with pytest.raises(RuntimeErrorBase) as error:
                action(request)
            assert error.value.error_code == "runtime.text_media_not_allowed"
        with get_session(harness.database_url) as session:
            for model in (RunRecord, ProviderBudgetClaim, ProviderCallRecord):
                assert session.scalar(select(model)) is None
