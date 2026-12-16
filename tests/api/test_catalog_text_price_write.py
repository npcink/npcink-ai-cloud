from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event

import pytest
from sqlalchemy import event, select

from app.adapters.providers.base import ProviderExecutionError
from app.adapters.providers.route_identity import provider_connection_route
from app.adapters.repositories.catalog_repository import CatalogRepository
from app.core.db import get_engine, get_session, init_schema
from app.core.models import (
    CatalogCapabilityEvidence,
    CatalogInstance,
    CatalogModel,
    CatalogRevision,
    ProviderConnection,
)
from app.domain.catalog.pricing import (
    CNY_TEXT_PRICE_UNIT,
    TEXT_PRICE_CNY,
    TEXT_PRICE_FIELDS,
    read_text_price_cny,
)
from app.domain.catalog.service import CatalogPublishConflict, CatalogService
from app.domain.model_capabilities.evidence import (
    capability_route_fingerprint,
    text_dispatch_fingerprint,
)
from app.domain.routing.models import FROZEN_TEXT_ROUTES
from app.domain.runtime.provider_budget import NativeTextBudgetAttempt, ProviderBudgetService
from tests.api.test_catalog_publish_cost_evidence import (
    _connection,
    _Provider,
    _publish,
    _state,
)
from tests.api.test_catalog_publish_cost_evidence import catalog_setup as catalog_setup
from tests.conftest import build_internal_headers
from tests.domain.test_provider_budget_postgres import disposable_pg as disposable_pg
from tests.domain.test_provider_budget_postgres import disposable_pg_schema as disposable_pg_schema

PRICE = "/internal/service/admin/provider-connections/fixture_beta/text-price"


def _prepare_quote(url):
    with get_session(url) as session:
        connection = session.get_one(ProviderConnection, "fixture_beta")
        model = session.get_one(CatalogModel, "beta/flash")
        instance = session.get_one(CatalogInstance, "beta_text")
        fingerprint = capability_route_fingerprint(
            capability="text", instance=instance,
            route_identities={"beta": provider_connection_route(connection)},
        )
        assert fingerprint is not None
        CatalogRepository(session).upsert_capability_evidence(
            instance_id=instance.instance_id, capability="text", state="verified",
            route_fingerprint=fingerprint, source="synthetic", revision="test",
            checked_at=datetime.now(UTC),
        )
        session.commit()
        return {
            "model_id": model.model_id, "instance_id": instance.instance_id,
            "endpoint_variant": instance.endpoint_variant,
            "expected_model_revision": model.revision,
            "expected_connection_updated_at": connection.updated_at.isoformat(),
            "unit": CNY_TEXT_PRICE_UNIT, "price_input": 2.0, "price_output": 8.0,
            "price_cache_read": 0.04,
        }


@pytest.fixture
def quote_setup(catalog_setup):
    url, client, adapters = catalog_setup
    _connection(url)
    assert _publish(client, "refresh").status_code == 200
    return url, client, adapters, _prepare_quote(url)


def _put(client, payload, key="price", path=PRICE):
    return client.put(path, json=payload, headers=build_internal_headers(idempotency_key=key))


def _write_direct(service, payload):
    prices = {"unit", *TEXT_PRICE_FIELDS}
    return service.write_text_price_cny(
        connection_id="fixture_beta",
        price={key: value for key, value in payload.items() if key in prices},
        **{key: value for key, value in payload.items() if key not in prices},
    )


def test_verified_text_price_can_only_be_written_by_internal_admin(quote_setup):
    url, client, adapters, payload = quote_setup
    before = _state(url)
    assert client.put(PRICE, json=payload).status_code == 401
    assert client.put(PRICE, json=payload, headers=build_internal_headers()).status_code == 401
    # A price change uses recorded evidence, not an upstream call or a new probe.
    adapters["beta"].failure = AssertionError("price write must not fetch upstream")
    response = _put(client, payload)
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    assert result[TEXT_PRICE_CNY] == {
        "status": "ready", "unit": CNY_TEXT_PRICE_UNIT, "is_free": False,
        "rates": {"price_input": 2, "price_output": 8, "price_cache_read": 0.04, "price_cache_write": None},
    }
    assert _put(client, payload).status_code == 409  # idempotency, not another publish
    assert _put(client, payload, "stale-price").json()["error_code"] == "catalog.text_price_stale"
    after = _state(url)
    assert all(after[key] == before[key] for key in before.keys() - {"CatalogModel", "CatalogRevision"})
    assert len(after["CatalogRevision"]) == len(before["CatalogRevision"]) + 1
    with get_session(url) as session:
        model = session.get_one(CatalogModel, "beta/flash")
        connection = session.get_one(ProviderConnection, "fixture_beta")
        instance = session.get_one(CatalogInstance, "beta_text")
        quote = model.raw_json[TEXT_PRICE_CNY]
        assert quote["route_fingerprint"] == text_dispatch_fingerprint(instance, provider_connection_route(connection))
        assert quote["revision"] == model.revision == result["revision"]
        assert "source" not in result[TEXT_PRICE_CNY] and "route_fingerprint" not in result[TEXT_PRICE_CNY]
        assert model.raw_json["fixture"] == "initial"
        assert model.price_input == 0.3 and model.price_output == 1.2


@pytest.mark.parametrize("corruption", [
    {"unit": "per_million_tokens_usd"}, {"unit": "per_token_cny"}, {"price_input": True},
    {"price_output": None}, {"price_input": "2"}, {"price_input": -1}, {"price_output": 0.0001},
    {"price_cache_write": False}, {"daily_usd": 1}, {"amount_usd": 1}, {"source": "client-input"},
])
def test_price_write_rejects_noncanonical_values_without_mutation(quote_setup, corruption):
    url, client, _, payload = quote_setup
    before = _state(url)
    result = _put(client, {**payload, **corruption})
    assert result.status_code == 422, result.text
    assert _state(url) == before


@pytest.mark.parametrize("case", [
    "wrong-model", "wrong-instance", "wrong-protocol", "wrong-connection", "multiple-text-variants",
    "duplicate-provider", "diagnostic", "disabled", "not-allowlisted", "no-credential", "image-model",
    "stale-connection", "expired-evidence", "failed-evidence", "different-evidence",
])
def test_only_current_unique_verified_text_route_can_be_priced(quote_setup, case):
    url, client, _, payload = quote_setup
    path = PRICE
    with get_session(url) as session:
        connection = session.get_one(ProviderConnection, "fixture_beta")
        model = session.get_one(CatalogModel, "beta/flash")
        evidence = session.scalars(select(CatalogCapabilityEvidence).where(
            CatalogCapabilityEvidence.instance_id == "beta_text",
            CatalogCapabilityEvidence.capability == "text",
        )).one()
        if case == "wrong-model":
            payload["model_id"] = "flash"  # no bare-ID inference
        elif case == "wrong-instance":
            payload["instance_id"] = "alpha_text"
        elif case == "wrong-protocol":
            payload["endpoint_variant"] = "chat_completions"
        elif case == "wrong-connection":
            path = PRICE.replace("fixture_beta", "beta")  # actual connection ID is required
        elif case == "multiple-text-variants":
            session.add(CatalogInstance(
                instance_id="beta_chat", model_id="beta/flash", provider_id="beta", endpoint_variant="chat_completions",
                region="global", health_status="healthy", capability_tags=["text"], is_default=False, weight=1,
            ))
        elif case == "duplicate-provider":
            session.add(ProviderConnection(
                connection_id="another_beta", provider_type=connection.provider_type,
                display_name="duplicate", enabled=True, base_url=connection.base_url,
                config_json=connection.config_json, source_role="execution_source",
            ))
        elif case == "diagnostic":
            connection.source_role = "diagnostic_source"
        elif case == "disabled":
            connection.enabled = False
        elif case == "not-allowlisted":
            connection.config_json = {**connection.config_json, "model_ids": []}
        elif case == "no-credential":
            connection.config_json = {**connection.config_json, "secretless": False}
        elif case == "image-model":
            model.feature = "image_generation"
        elif case == "stale-connection":
            connection.updated_at = datetime.now(UTC) - timedelta(days=1)
        elif case == "expired-evidence":
            evidence.checked_at = datetime.now(UTC) - timedelta(days=31)
        elif case == "failed-evidence":
            evidence.state = "verification_failed"
        elif case == "different-evidence":
            evidence.route_fingerprint = "a" * 64
        session.commit()
        if case not in {"stale-connection", "wrong-connection"}:
            session.refresh(connection)
            payload["expected_connection_updated_at"] = connection.updated_at.isoformat()
    before = _state(url)
    result = _put(client, payload, path=path)
    assert result.status_code == 409, result.text
    assert result.json()["error_code"] == (
        "catalog.text_price_stale" if case in {"stale-connection", "wrong-connection"}
        else "catalog.text_price_route_unverified"
    )
    assert _state(url) == before


def test_frozen_quote_survives_refresh_and_repricing_without_lending_to_a_changed_route(quote_setup):
    url, client, _, payload = quote_setup
    first = _put(client, payload).json()["data"]
    # Persisted task payloads copy the price and the existing route proof, not a live catalog pointer.
    with get_session(url) as session:
        saved = read_text_price_cny(session.get_one(CatalogModel, "beta/flash").raw_json)
        assert saved is not None
    old_proof = saved["route_fingerprint"]
    candidate = {
        "model_id": "beta/flash", "provider_id": "beta", "instance_id": "beta_text", "endpoint_variant": "responses",
        "context_window": None, TEXT_PRICE_CNY: saved,
    }
    policy = {
        "routing_candidates": [candidate], FROZEN_TEXT_ROUTES: {"beta_text": old_proof},
        "routing_explainability": {"candidate_order": ["beta_text"]},
    }
    budget = ProviderBudgetService()
    route = NativeTextBudgetAttempt("beta", "beta/flash", "beta_text", 0)

    assert _publish(client, "refresh", providers=("alpha",), idempotency="ordinary-refresh").status_code == 200
    assert _publish(client, "refresh", idempotency="protected-refresh").json()["error_code"] == "catalog.cost_evidence_protected"
    zero = _put(client, {**payload, "expected_model_revision": first["revision"], "price_input": 0,
                         "price_output": 0, "price_cache_read": 0}, "price-zero")
    assert zero.status_code == 200, zero.text
    assert zero.json()["data"][TEXT_PRICE_CNY]["is_free"] is True
    budget.validate_native_text_chain(execution_kind="text", policy=policy, routes=[(route, "responses", None)])
    assert saved["price_input"] == 2 and saved["revision"] == first["revision"]
    with get_session(url) as session:
        connection = session.get_one(ProviderConnection, "fixture_beta")
        connection.base_url = "http://localhost:9002/v1"
        target = session.get_one(CatalogInstance, "beta_text")
        new_proof = text_dispatch_fingerprint(target, provider_connection_route(connection))
        assert new_proof and new_proof != old_proof
        session.commit()
    for altered in (
        {**policy, FROZEN_TEXT_ROUTES: {"beta_text": new_proof}},
        {**policy, "routing_candidates": [{**candidate, TEXT_PRICE_CNY: {
            key: value for key, value in saved.items() if key != "route_fingerprint"
        }}]},
    ):
        with pytest.raises(ProviderExecutionError, match="invalid frozen CNY text quote"):
            budget.validate_native_text_chain(execution_kind="text", policy=altered, routes=[(route, "responses", None)])
    with pytest.raises(ProviderExecutionError, match="complete route and retry"):
        budget.validate_native_text_chain(execution_kind="vision", policy=policy, routes=[(route, "responses", None)])


@pytest.mark.parametrize("backend", ["sqlite", "postgres"])
@pytest.mark.parametrize("contender", ["price", "refresh"])
def test_price_publication_serializes_a_concurrent_price_or_refresh(tmp_path: Path, request, backend, contender):
    if backend == "postgres":
        url = request.getfixturevalue("disposable_pg")
    else:
        url = f"sqlite+pysqlite:///{tmp_path / 'quote-race.sqlite3'}"
        init_schema(url)
    service = CatalogService(url, providers={"beta": _Provider("beta")})
    _connection(url)
    service.refresh_catalog()
    payload = _prepare_quote(url)
    at_update, starting_second, second_read, release = (Event() for _ in range(4))
    engine = get_engine(url)

    def on_statement(_conn, _cursor, statement, _params, _context, _executemany):
        if not at_update.is_set() and statement.startswith("UPDATE catalog_models SET"):
            at_update.set()
            assert release.wait(5), "timed out holding the catalog write"
        if starting_second.is_set() and (
            (backend == "sqlite" and "BEGIN IMMEDIATE" in statement)
            or (backend == "postgres" and "FOR UPDATE" in statement)
        ):
            second_read.set()

    def second():
        starting_second.set()
        with pytest.raises(CatalogPublishConflict) as rejected:
            if contender == "price":
                _write_direct(service, {**payload, "price_input": 99})
            else:
                service.refresh_catalog()
        return rejected.value.error_code

    event.listen(engine, "before_cursor_execute", on_statement)
    try:
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(_write_direct, service, payload)
            try:
                assert at_update.wait(5), "price write did not lock catalog before saving"
                parallel = pool.submit(second)
                assert second_read.wait(5), "concurrent operation did not reach the lock"
            finally:
                release.set()
            price = first.result(timeout=5)
            assert parallel.result(timeout=5) == (
                "catalog.text_price_stale" if contender == "price" else "catalog.cost_evidence_protected"
            )
    finally:
        event.remove(engine, "before_cursor_execute", on_statement)
    with get_session(url) as session:
        model = session.get_one(CatalogModel, "beta/flash")
        assert model.revision == price["revision"] and model.raw_json[TEXT_PRICE_CNY]["price_input"] == 2
        assert len(session.scalars(select(CatalogRevision)).all()) == 2
