from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, cast

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.providers.base import (
    ProviderExecutionError,
    ProviderExecutionRequest,
    ProviderExecutionResult,
)
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.adapters.providers.route_identity import provider_connection_route
from app.adapters.repositories.catalog_repository import CatalogRepository
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.db import get_session
from app.core.models import (
    CatalogCapabilityEvidence,
    CatalogInstance,
    CatalogModel,
    CatalogProvider,
    CreditLedgerEntry,
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderCallRecord,
    ProviderConnection,
    RunRecord,
)
from app.domain.catalog.pricing import IMAGE_PRICE_CNY, IMAGE_PRICE_SOURCE
from app.domain.commercial.service import CommercialService
from app.domain.model_capabilities.evidence import (
    capability_route_fingerprint,
    image_dispatch_fingerprint,
)
from app.domain.routing.models import RoutingCandidate
from app.domain.runtime.provider_budget import NativeTextBudgetAttempt, ProviderBudgetService
from app.domain.runtime.provider_execution import RuntimeProviderExecutionService
from tests.conftest import seed_provider_model_allowlist
from tests.domain import test_native_call_metering as meter
from tests.domain.test_native_provider_budget import seed_native_budget

database_url = meter.database_url
URL = "https://fixture.invalid/v1"
MODEL = "fixture-image"
ATTEMPT = NativeTextBudgetAttempt("openai", MODEL, "i", 0)


@pytest.fixture
def db(database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    meter._deny_fx(monkeypatch)
    seed_provider_model_allowlist(
        database_url, provider_id="openai", kind="openai_compatible", model_ids=[MODEL],
        base_url=URL, capability_ids=["image_generation"],
    )
    with get_session(database_url) as session:
        source = session.get_one(ProviderConnection, "openai")
        source.config_json = {**(source.config_json or {}), "image_output_hosts": ["image.invalid"]}
        session.add(CatalogProvider(
            provider_id="openai", display_name="Test", adapter_type="openai",
        ))
        session.flush()
        session.add(CatalogModel(model_id=MODEL, provider_id="openai", family="image",
                                 feature="image_generation", status="available", revision="r1"))
        session.flush()
        session.add(CatalogInstance(instance_id="i", model_id=MODEL, provider_id="openai",
                                    endpoint_variant="image_generations", region="test"))
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        yield session


def target(db: Session, price: object, transport: httpx.MockTransport) -> tuple[
    RunRecord, OpenAIProviderAdapter, ProviderExecutionRequest,
]:
    run = db.get_one(RunRecord, meter.RUN_ID)
    route = provider_connection_route(db.get_one(ProviderConnection, "openai"))
    instance = db.get_one(CatalogInstance, "i")
    probe = capability_route_fingerprint(
        capability="image_generation", instance=instance, route_identities={"openai": route},
    )
    assert probe
    CatalogRepository(db).upsert_capability_evidence(
        instance_id="i", capability="image_generation", state="verified", route_fingerprint=probe,
        source="fixture", revision="r1", checked_at=datetime.now(UTC),
    )
    quote = {
        "unit": "per_image_cny", "source": IMAGE_PRICE_SOURCE, "revision": "r1",
        "route_fingerprint": image_dispatch_fingerprint(instance, route), "price_per_image": price,
    }
    db.get_one(CatalogModel, MODEL).raw_json = {IMAGE_PRICE_CNY: quote}
    run.execution_kind = "image_generation"
    run.profile_id = "wp-ai.image-generation"
    run.policy_json = {"routing_candidates": [{
        "provider_id": "openai", "model_id": MODEL, "instance_id": "i",
        "endpoint_variant": "image_generations", IMAGE_PRICE_CNY: quote,
    }]}
    db.commit()
    adapter = OpenAIProviderAdapter(
        base_url=URL, api_key="fixture", transport=transport, image_output_hosts=["image.invalid"],
    )
    cast(Any, adapter).provider_connection_id = "openai"
    cast(Any, adapter).connection_route = route
    request = ProviderExecutionRequest(
        run_id=run.run_id, site_id=run.site_id, ability_name=run.ability_name,
        profile_id=run.profile_id, execution_kind=run.execution_kind, model_id=MODEL,
        instance_id="i", endpoint_variant="image_generations", trace_id="test",
        input_payload={"prompt": "test", "n": 1}, policy={}, timeout_ms=500,
    )
    return run, adapter, request


@pytest.mark.parametrize(("price", "failure"), [(0, False), (0.125, False), (0.125, True)])
def test_image_claim_and_meter(db: Session, database_url: str, price: float, failure: bool) -> None:
    sent = []

    def send(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        assert str(request.url) == URL + "/images/generations"
        body = json.loads(request.content)
        assert body["model"] == MODEL and body["n"] == 1
        with get_session(database_url) as observer:
            assert {(c.period_kind, c.reserved_cost, c.unit, c.status)
                    for c in observer.scalars(select(ProviderBudgetClaim))} == {
                (period, price, "CNY", "claimed") for period in ("day", "month")
            }
        if failure:
            raise httpx.ReadTimeout("offline")
        return httpx.Response(200, json={"model": MODEL, "data": [{"url": "https://image.invalid/1.png"}]})

    run, adapter, request = target(db, price, httpx.MockTransport(send))
    budget = ProviderBudgetService()
    receipt = budget.claim_native_image(session=db, run=run, adapter=adapter, request=request)
    db.commit()
    replay = budget.claim_native_image(session=db, run=run, adapter=adapter, request=request)
    assert replay.replayed and replay.dispatch_request is None
    assert receipt.dispatch_request is not None
    outcome: ProviderExecutionResult | ProviderExecutionError
    try:
        outcome = adapter.execute(receipt.dispatch_request)
    except ProviderExecutionError as exc:
        assert failure
        outcome = exc
    assert len(sent) == 1
    service = RuntimeProviderExecutionService(usage_recorder=CommercialService(database_url))
    error = outcome.error_code if isinstance(outcome, ProviderExecutionError) else None
    assert bool(error) == failure
    candidate = RoutingCandidate("openai", MODEL, "i", "image_generations", "test", 1, "healthy")
    repository = RuntimeRepository(db)
    call = service.record_native_text_call(
        repository=repository,
        run=run,
        budget=budget,
        candidate=candidate,
        receipt=receipt,
        outcome=outcome,
    )
    db.commit()
    assert (
        service.record_native_text_call(
            repository=repository,
            run=run,
            budget=budget,
            candidate=candidate,
            receipt=replay,
            outcome=outcome,
        )
        is call
    )
    assert db.scalars(select(ProviderCallRecord)).one() is call
    credits = db.scalars(select(CreditLedgerEntry).where(
        CreditLedgerEntry.provider_call_id == call.id,
    )).all()
    assert [c.ai_credit_delta for c in credits] == ([] if failure or not price else [-16.25])
    events = meter._events(db, call.id)
    assert "cost" not in events and "provider_calls" in events
    if failure:
        assert "cost_cny" not in events
    else:
        assert events["cost_cny"].quantity == price and events["cost_cny"].currency == "CNY"
    assert [(c.status, c.actual_cost) for c in db.scalars(select(ProviderBudgetClaim))] == [
        ("reconciled", None if failure else price),
    ] * 2
    assert [c.reserved_cost for c in db.scalars(select(ProviderBudgetCounter))] == [price] * 2


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "proof",
        "url",
        "rotation",
        "price",
        "edit",
        "many",
        "instance",
        "usd",
        "host",
        "over",
        "boolean",
        "negative",
        "unverified",
    ],
)
def test_invalid_image_never_reserved(db: Session, case: str) -> None:
    price = {"over": 2, "boolean": False, "negative": -1}.get(case, 0)
    run, adapter, request = target(db, price, httpx.MockTransport(lambda _: pytest.fail("sent")))
    assert run.policy_json is not None
    row = run.policy_json["routing_candidates"][0]
    if case == "missing":
        del row[IMAGE_PRICE_CNY]
    elif case == "proof":
        row[IMAGE_PRICE_CNY]["route_fingerprint"] = "a" * 64
        db.get_one(CatalogModel, MODEL).raw_json = {IMAGE_PRICE_CNY: row[IMAGE_PRICE_CNY]}
    elif case == "unverified":
        db.delete(db.scalars(select(CatalogCapabilityEvidence)).one())
    elif case == "host":
        adapter.image_output_hosts = ("removed.invalid",)
    elif case == "url":
        adapter.base_url += "/other"
    elif case == "rotation":
        source = db.get_one(ProviderConnection, "openai")
        source.base_url = adapter.base_url = URL + "/other"
        cast(Any, adapter).connection_route = provider_connection_route(source)
    elif case == "price":
        row[IMAGE_PRICE_CNY]["price_per_image"] = 0.1
    elif case == "edit":
        request = replace(request, endpoint_variant="image_edits")
    elif case == "many":
        request = replace(request, input_payload={"n": 2})
    elif case == "instance":
        request = replace(request, instance_id="another")
    elif case == "usd":
        request = replace(request, price_input=1)
    db.flush()  # Production sessions disable autoflush; exercise the changed database route.
    with pytest.raises(ProviderExecutionError):
        ProviderBudgetService().claim_native_image(
            session=db, run=run, adapter=adapter, request=request,
        )
    assert not db.scalar(select(ProviderBudgetClaim))


def test_image_conflicts_and_missing_meter_leave_both_claims_intact(db: Session) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={
        "model": MODEL, "data": [{"url": "https://image.invalid/1.png"}],
    }))
    run, adapter, request = target(db, 0.25, transport)
    budget = ProviderBudgetService()
    receipt = budget.claim_native_image(session=db, run=run, adapter=adapter, request=request)
    db.commit()
    assert receipt.dispatch_request is not None
    result = adapter.execute(receipt.dispatch_request)
    for bad in (replace(result, cost=0.1), replace(result, media_candidates=()),
                replace(result, image_model_evidence=None)):
        with pytest.raises(ProviderExecutionError), budget.native_image_settlement(
            session=db, run=run, attempt=ATTEMPT, receipt=receipt, outcome=bad,
        ):
            pytest.fail("accepted conflicting result")
    with pytest.raises(ValueError, match="without call metering"), budget.native_image_settlement(
        session=db, run=run, attempt=ATTEMPT, receipt=receipt, outcome=result,
    ):
        pass
    db.commit()
    assert [(c.status, c.actual_cost) for c in db.scalars(select(ProviderBudgetClaim))] == [
        ("claimed", None),
    ] * 2
    assert [c.reserved_cost for c in db.scalars(select(ProviderBudgetCounter))] == [0.25] * 2
    assert not db.scalar(select(ProviderCallRecord))


def test_repricing_cannot_issue_another_permit(db: Session) -> None:
    transport = httpx.MockTransport(lambda _: pytest.fail("unexpected dispatch"))
    budget = ProviderBudgetService()
    run, adapter, request = target(db, 0, transport)
    first = budget.claim_native_image(session=db, run=run, adapter=adapter, request=request)
    db.commit()
    run, adapter, request = target(db, 0.2, transport)
    with pytest.raises(ProviderExecutionError):
        budget.claim_native_image(session=db, run=run, adapter=adapter, request=request)
    assert set(db.scalars(select(ProviderBudgetClaim.claim_id))) == set(first.claim_ids)


def test_cancelled_before_dispatch_releases_once_without_authorizing_replay(db: Session) -> None:
    run, adapter, request = target(db, 0.25, httpx.MockTransport(lambda _: pytest.fail('sent')))
    budget = ProviderBudgetService()
    receipt = budget.claim_native_image(session=db, run=run, adapter=adapter, request=request)
    db.commit()
    for _ in range(2):
        budget.release_native_text_before_dispatch(
            session=db, run=run, attempt=ATTEMPT, claim_ids=receipt.claim_ids
        )
        db.commit()
    replay = budget.claim_native_image(session=db, run=run, adapter=adapter, request=request)
    assert replay.replayed and replay.dispatch_request is None
    assert [c.status for c in db.scalars(select(ProviderBudgetClaim))] == ['released'] * 2
    assert [c.reserved_cost for c in db.scalars(select(ProviderBudgetCounter))] == [0, 0]


@pytest.mark.parametrize("case", ["ok", "unconfirmed", "missing", "wrong-prompt", "no-db"])
def test_first_image_probe_has_one_fixed_permit(db: Session, database_url: str, case: str) -> None:
    from app.domain.model_capabilities.probes import execute_probe
    from app.domain.runtime.provider_budget import IMAGE_PROBE_PROMPT

    sent = []

    def send(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        with get_session(database_url) as observer:
            claims = list(observer.scalars(select(ProviderBudgetClaim)))
            assert len(claims) == 2
            assert all(c.unit == "CNY" and c.reserved_cost == 0.125 for c in claims)
        body = {"data": [{"url": "https://image.invalid/1.png"}]}
        return httpx.Response(200, json=body if case == "unconfirmed" else {**body, "model": MODEL})

    _, adapter, base = target(db, 0.125, httpx.MockTransport(send))
    db.delete(db.scalars(select(CatalogCapabilityEvidence)).one())
    if case == "missing":
        db.get_one(CatalogModel, MODEL).raw_json = {}
    db.commit()
    request = replace(
        base, run_id="capability_probe_single", site_id="admin-capability-probe",
        ability_name="npcink-cloud/capability-probe", profile_id="image-generation.probe",
        input_payload={"prompt": "other" if case == "wrong-prompt" else IMAGE_PROBE_PROMPT, "n": 1},
        policy={"capability_probe": True, "paid_probe_confirmation": True},
    )

    def probe() -> ProviderExecutionResult:
        return execute_probe(
            adapter, request, budget_database_url=None if case == "no-db" else database_url,
        )

    if case == "ok":
        assert probe().confirms_single_image(0.125)
        with pytest.raises(ProviderExecutionError) as replay:
            probe()
        assert replay.value.error_code == "provider.budget_dispatch_replayed"
    else:
        with pytest.raises(ProviderExecutionError) as failure:
            probe()
        assert failure.value.error_code == (
            "capability_probe.image_invalid" if case == "unconfirmed"
            else "provider.budget_configuration_missing"
        )
    assert len(sent) == int(case in {"ok", "unconfirmed"})
    claims = list(db.scalars(select(ProviderBudgetClaim)))
    assert len(claims) == 2 * len(sent)
    assert all(c.actual_cost == (0.125 if case == "ok" else None) for c in claims)
    assert db.scalar(select(ProviderCallRecord)) is None
    assert db.scalar(select(CreditLedgerEntry)) is None
