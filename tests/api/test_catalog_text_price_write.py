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
    ProviderBudgetClaim,
    ProviderCallRecord,
    ProviderConnection,
    RoutingBinding,
    RunRecord,
    ServiceSetting,
    Site,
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
    image_dispatch_fingerprint,
    text_dispatch_fingerprint,
)
from app.domain.model_capabilities.probes import text_model_probe_fingerprint
from app.domain.routing.models import FROZEN_TEXT_ROUTES
from app.domain.routing.service import RoutingService
from app.domain.runtime.provider_budget import NativeTextBudgetAttempt, ProviderBudgetService
from tests.api.test_catalog_publish_cost_evidence import (
    _connection,
    _Provider,
    _publish,
    _state,
)
from tests.api.test_catalog_publish_cost_evidence import catalog_setup as catalog_setup
from tests.api.test_wordpress_ai_connector_runtime import CONNECTOR_SITE_URL, _execute, _payload
from tests.conftest import build_internal_headers, seed_site_auth
from tests.domain.test_provider_budget_postgres import disposable_pg as disposable_pg
from tests.domain.test_provider_budget_postgres import disposable_pg_schema as disposable_pg_schema

PRICE = "/internal/admin/v1/provider-connections/fixture_beta/text-price"


def _prepare_quote(url):
    with get_session(url) as session:
        connection = session.get_one(ProviderConnection, "fixture_beta")
        model = session.get_one(CatalogModel, "beta/flash")
        instance = session.get_one(CatalogInstance, "beta_text")
        fingerprint = capability_route_fingerprint(
            capability="text",
            instance=instance,
            route_identities={"beta": provider_connection_route(connection)},
        )
        assert fingerprint is not None
        CatalogRepository(session).upsert_capability_evidence(
            instance_id=instance.instance_id,
            capability="text",
            state="verified",
            route_fingerprint=fingerprint,
            source="synthetic",
            revision="test",
            checked_at=datetime.now(UTC),
        )
        session.commit()
        return {
            "model_id": model.model_id,
            "instance_id": instance.instance_id,
            "endpoint_variant": instance.endpoint_variant,
            "expected_model_revision": model.revision,
            "expected_connection_updated_at": connection.updated_at.isoformat(),
            "unit": CNY_TEXT_PRICE_UNIT,
            "price_input": 2.0,
            "price_output": 8.0,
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
    prices = {"unit", "price_per_image", *TEXT_PRICE_FIELDS}
    return service.write_model_price_cny(
        capability="image_generation" if "price_per_image" in payload else "text",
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
        "status": "ready",
        "unit": CNY_TEXT_PRICE_UNIT,
        "is_free": False,
        "rates": {
            "price_input": 2,
            "price_output": 8,
            "price_cache_read": 0.04,
            "price_cache_write": None,
        },
    }
    assert _put(client, payload).status_code == 409  # idempotency, not another publish
    assert _put(client, payload, "stale-price").json()["error_code"] == "catalog.text_price_stale"
    after = _state(url)
    assert all(
        after[key] == before[key] for key in before.keys() - {"CatalogModel", "CatalogRevision"}
    )
    assert len(after["CatalogRevision"]) == len(before["CatalogRevision"]) + 1
    with get_session(url) as session:
        model = session.get_one(CatalogModel, "beta/flash")
        connection = session.get_one(ProviderConnection, "fixture_beta")
        instance = session.get_one(CatalogInstance, "beta_text")
        quote = model.raw_json[TEXT_PRICE_CNY]
        assert quote["route_fingerprint"] == text_dispatch_fingerprint(
            instance, provider_connection_route(connection)
        )
        assert quote["revision"] == model.revision == result["revision"]
        assert (
            "source" not in result[TEXT_PRICE_CNY]
            and "route_fingerprint" not in result[TEXT_PRICE_CNY]
        )
        assert model.raw_json["fixture"] == "initial"
        assert model.price_input == 0.3 and model.price_output == 1.2


def test_price_write_does_not_expose_exception_details(quote_setup, monkeypatch):
    _, client, _, payload = quote_setup

    def reject(*args, **kwargs):
        raise ValueError("private-fixture")

    monkeypatch.setattr(CatalogService, "write_model_price_cny", reject)
    response = _put(client, payload)
    assert response.status_code == 422
    assert response.json()["error_code"] == "catalog.text_price_invalid"
    assert "private-fixture" not in response.text


@pytest.mark.parametrize(
    "corruption",
    [
        {"unit": "per_million_tokens_usd"},
        {"unit": "per_token_cny"},
        {"price_input": True},
        {"price_output": None},
        {"price_input": "2"},
        {"price_input": -1},
        {"price_output": 0.0001},
        {"price_cache_write": False},
        {"daily_usd": 1},
        {"amount_usd": 1},
        {"source": "client-input"},
    ],
)
def test_price_write_rejects_noncanonical_values_without_mutation(quote_setup, corruption):
    url, client, _, payload = quote_setup
    before = _state(url)
    result = _put(client, {**payload, **corruption})
    assert result.status_code == 422, result.text
    assert _state(url) == before


@pytest.mark.parametrize(
    "case",
    [
        "wrong-model",
        "wrong-instance",
        "wrong-protocol",
        "wrong-connection",
        "multiple-text-variants",
        "duplicate-provider",
        "diagnostic",
        "disabled",
        "not-allowlisted",
        "no-credential",
        "image-model",
        "stale-connection",
        "conflicting-declaration",
        "stale-model",
    ],
)
def test_only_current_unique_text_route_can_be_priced(quote_setup, case):
    url, client, _, payload = quote_setup
    path = PRICE
    with get_session(url) as session:
        connection = session.get_one(ProviderConnection, "fixture_beta")
        model = session.get_one(CatalogModel, "beta/flash")
        if case == "wrong-model":
            payload["model_id"] = "flash"  # no bare-ID inference
        elif case == "wrong-instance":
            payload["instance_id"] = "alpha_text"
        elif case == "wrong-protocol":
            payload["endpoint_variant"] = "chat_completions"
        elif case == "wrong-connection":
            path = PRICE.replace("fixture_beta", "beta")  # actual connection ID is required
        elif case == "multiple-text-variants":
            session.add(
                CatalogInstance(
                    instance_id="beta_second_text",
                    model_id="beta/flash",
                    provider_id="beta",
                    endpoint_variant="responses",
                    region="global",
                    health_status="healthy",
                    capability_tags=["text"],
                    is_default=False,
                    weight=1,
                )
            )
        elif case == "duplicate-provider":
            session.add(
                ProviderConnection(
                    connection_id="another_beta",
                    provider_type=connection.provider_type,
                    display_name="duplicate",
                    enabled=True,
                    base_url=connection.base_url,
                    config_json=connection.config_json,
                    source_role="execution_source",
                )
            )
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
        elif case == "conflicting-declaration":
            connection.config_json = {
                **connection.config_json,
                "model_metadata_overrides": {
                    "beta/flash": {
                        "source": "fixture",
                        "revision": "v2",
                        "endpoint_variant": "chat_completions",
                    },
                },
            }
        elif case == "stale-model":
            payload["expected_model_revision"] = "old-revision"
        session.commit()
        if case not in {"stale-connection", "wrong-connection"}:
            session.refresh(connection)
            payload["expected_connection_updated_at"] = connection.updated_at.isoformat()
    before = _state(url)
    result = _put(client, payload, path=path)
    assert result.status_code == 409, result.text
    assert result.json()["error_code"] == (
        "catalog.text_price_stale"
        if case in {"stale-connection", "wrong-connection", "stale-model"}
        else "catalog.text_price_route_unverified"
    )
    assert _state(url) == before


@pytest.mark.parametrize("case", ["expired", "failed", "different", "current"])
@pytest.mark.parametrize("endpoint", ["chat_completions", "ollama_chat"])
def test_retired_text_protocol_cannot_be_priced_even_with_evidence(quote_setup, case, endpoint):
    url, client, _, payload = quote_setup
    payload["endpoint_variant"] = endpoint
    with get_session(url) as session:
        instance = session.get_one(CatalogInstance, "beta_text")
        instance.endpoint_variant = endpoint
        route = provider_connection_route(session.get_one(ProviderConnection, "fixture_beta"))
        evidence = session.scalars(
            select(CatalogCapabilityEvidence).where(
                CatalogCapabilityEvidence.instance_id == instance.instance_id,
                CatalogCapabilityEvidence.capability == "text",
            )
        ).one()
        # Reproduce a persisted pre-retirement proof without asking routing to admit it.
        if case != "different":
            evidence.route_fingerprint = text_model_probe_fingerprint(
                provider_connection_id=route.text_identity,
                model_id=instance.model_id,
                endpoint_variant=endpoint,
            )
        if case == "expired":
            evidence.checked_at = datetime.now(UTC) - timedelta(days=31)
        elif case == "failed":
            evidence.state = "verification_failed"
        session.commit()
    before = _state(url)
    response = _put(client, payload)
    assert response.status_code == 409, response.text
    assert response.json()["error_code"] == "catalog.text_price_route_unverified"
    assert _state(url) == before


@pytest.mark.parametrize("case", ["missing", "expired", "failed", "different"])
@pytest.mark.parametrize("feature", ["text", "vision", "text_generation"])
def test_responses_quote_does_not_qualify_shared_text_runtime_or_admin_trial(
    quote_setup,
    case,
    feature,
):
    url, client, _, payload = quote_setup
    seed_site_auth(url, site_id="site_alpha", scopes=["runtime:execute", "runtime:read"])
    proof = select(CatalogCapabilityEvidence).where(
        CatalogCapabilityEvidence.instance_id == "beta_text",
        CatalogCapabilityEvidence.capability == "text",
    )
    with get_session(url) as session:
        session.get_one(CatalogModel, "beta/flash").feature = feature
        session.get_one(Site, "site_alpha").site_url = CONNECTOR_SITE_URL
        session.get_one(RoutingBinding, "cloud.text-model-source").candidate_instance_ids = [
            "beta_text"
        ]
        session.add(
            ServiceSetting(
                setting_id="provider_account_spend_budget",
                setting_kind="runtime",
                enabled=True,
                status="ready",
                config_json={"providers": {"beta": {"daily_cny": 1, "monthly_cny": 5}}},
            )
        )
        evidence = session.scalars(proof).one()
        if case == "missing":
            session.delete(evidence)
        elif case == "expired":
            evidence.checked_at = datetime.now(UTC) - timedelta(days=31)
        elif case == "failed":
            evidence.state = "verification_failed"
        else:
            evidence.route_fingerprint = "a" * 64
        session.commit()

    def stored_proofs():
        with get_session(url) as session:
            return [
                (row.id, row.state, row.checked_at, row.route_fingerprint, row.revision)
                for row in session.scalars(proof)
            ]

    before = stored_proofs()
    response = _put(client, payload)
    assert response.status_code == 200, response.text
    assert stored_proofs() == before
    with get_session(url) as session:
        model = session.get_one(CatalogModel, "beta/flash")
        instance = session.get_one(CatalogInstance, "beta_text")
        connection = session.get_one(ProviderConnection, "fixture_beta")
        quote = model.raw_json[TEXT_PRICE_CNY]
        assert quote["source"] == "operator_text_price_cny"
        assert quote["revision"] == model.revision == response.json()["data"]["revision"]
        assert quote["route_fingerprint"] == text_dispatch_fingerprint(
            instance,
            provider_connection_route(connection),
        )
    runtime = _execute(client, _payload())
    assert runtime.status_code == 400, runtime.text
    assert runtime.json()["error_code"] == "routing.no_candidates"
    trial = client.post(
        PRICE.replace("text-price", "model-tests"),
        headers=build_internal_headers(idempotency_key="unverified-trial"),
        json={"model_id": "beta/flash", "prompt": "fixture"},
    )
    assert trial.status_code == 409, trial.text
    assert trial.json()["error_code"] == (
        "model_test.catalog_unconfirmed"
        if feature == "text_generation"
        else "model_test.native_pricing_unavailable"
    )
    with get_session(url) as session:
        for table in (ProviderBudgetClaim, ProviderCallRecord, RunRecord):
            assert session.scalar(select(table)) is None
    assert stored_proofs() == before
    # With real route evidence the same binding and quote become selectable, without repricing.
    _prepare_quote(url)
    selected = RoutingService(url).resolve(
        profile_id="cloud.text-model-source", execution_kind="text"
    )
    (candidate,) = selected.candidates
    assert candidate.instance_id == "beta_text" and candidate.text_price_cny == quote


def test_frozen_quote_survives_refresh_and_repricing_without_lending_to_a_changed_route(
    quote_setup,
):
    url, client, _, payload = quote_setup
    first = _put(client, payload).json()["data"]
    # Tasks copy the price and route proof, not a live catalog pointer.
    with get_session(url) as session:
        saved = read_text_price_cny(session.get_one(CatalogModel, "beta/flash").raw_json)
        assert saved is not None
    old_proof = saved["route_fingerprint"]
    candidate = {
        "model_id": "beta/flash",
        "provider_id": "beta",
        "instance_id": "beta_text",
        "endpoint_variant": "responses",
        "context_window": None,
        TEXT_PRICE_CNY: saved,
    }
    policy = {
        "routing_candidates": [candidate],
        FROZEN_TEXT_ROUTES: {"beta_text": old_proof},
        "routing_explainability": {"candidate_order": ["beta_text"]},
    }
    budget = ProviderBudgetService()
    route = NativeTextBudgetAttempt("beta", "beta/flash", "beta_text", 0)

    assert (
        _publish(
            client, "refresh", providers=("alpha",), idempotency="ordinary-refresh"
        ).status_code
        == 200
    )
    assert (
        _publish(client, "refresh", idempotency="protected-refresh").json()["error_code"]
        == "catalog.cost_evidence_protected"
    )
    zero = _put(
        client,
        {
            **payload,
            "expected_model_revision": first["revision"],
            "price_input": 0,
            "price_output": 0,
            "price_cache_read": 0,
        },
        "price-zero",
    )
    assert zero.status_code == 200, zero.text
    assert zero.json()["data"][TEXT_PRICE_CNY]["is_free"] is True
    budget.validate_native_text_chain(
        execution_kind="text", policy=policy, routes=[(route, "responses", None)]
    )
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
        {
            **policy,
            "routing_candidates": [
                {
                    **candidate,
                    TEXT_PRICE_CNY: {
                        key: value for key, value in saved.items() if key != "route_fingerprint"
                    },
                }
            ],
        },
    ):
        with pytest.raises(ProviderExecutionError, match="invalid frozen CNY text quote"):
            budget.validate_native_text_chain(
                execution_kind="text", policy=altered, routes=[(route, "responses", None)]
            )
    with pytest.raises(ProviderExecutionError, match="complete route and retry"):
        budget.validate_native_text_chain(
            execution_kind="vision", policy=policy, routes=[(route, "responses", None)]
        )


@pytest.mark.parametrize("backend", ["sqlite", "postgres"])
@pytest.mark.parametrize("contender", ["price", "refresh"])
@pytest.mark.parametrize("kind", ["text", "image"])
def test_price_publication_serializes_a_concurrent_price_or_refresh(
    tmp_path: Path, request, backend, contender, kind
):
    if backend == "postgres":
        url = request.getfixturevalue("disposable_pg")
    else:
        url = f"sqlite+pysqlite:///{tmp_path / 'quote-race.sqlite3'}"
        init_schema(url)
    service = CatalogService(url, providers={"beta": _Provider("beta")})
    _connection(url)
    service.refresh_catalog()
    payload = _prepare_quote(url) if kind == "text" else _image_payload(url)
    field = "price_input" if kind == "text" else "price_per_image"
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
                _write_direct(service, {**payload, field: 99})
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
                f"catalog.{kind}_price_stale"
                if contender == "price"
                else "catalog.cost_evidence_protected"
            )
    finally:
        event.remove(engine, "before_cursor_execute", on_statement)
    with get_session(url) as session:
        model = session.get_one(CatalogModel, "beta/flash")
        assert model.revision == price["revision"]
        assert model.raw_json[f"{kind}_price_cny"][field] == (2 if kind == "text" else 0)
        assert len(session.scalars(select(CatalogRevision)).all()) == 2


IMAGE_PRICE = PRICE.replace("/text-price", "/image-price")


def _image_payload(url):
    with get_session(url) as session:
        connection = session.get_one(ProviderConnection, "fixture_beta")
        model = session.get_one(CatalogModel, "beta/flash")
        instance = session.get_one(CatalogInstance, "beta_text")
        model.feature = "image_generation"
        instance.endpoint_variant = "image_generations"
        instance.capability_tags = ["image_generation"]
        fingerprint = capability_route_fingerprint(
            capability="image_generation",
            instance=instance,
            route_identities={"beta": provider_connection_route(connection)},
        )
        assert fingerprint
        CatalogRepository(session).upsert_capability_evidence(
            instance_id=instance.instance_id,
            capability="image_generation",
            state="verified",
            route_fingerprint=fingerprint,
            source="synthetic",
            revision="test",
            checked_at=datetime.now(UTC),
        )
        session.commit()
        return {
            "model_id": model.model_id,
            "instance_id": instance.instance_id,
            "endpoint_variant": instance.endpoint_variant,
            "expected_model_revision": model.revision,
            "expected_connection_updated_at": connection.updated_at.isoformat(),
            "unit": "per_image_cny",
            "price_per_image": 0,
        }


def test_image_tariff_requires_authorized_explicit_price_and_survives_refresh(quote_setup):
    url, client, _, text = quote_setup
    payload = _image_payload(url)
    service = CatalogService(url, providers={})
    missing = service.get_model("beta/flash")["image_price_cny"]
    assert missing["status"] == "missing" and missing["is_free"] is None
    assert client.put(IMAGE_PRICE, json=payload).status_code == 401
    assert (
        client.put(IMAGE_PRICE, json=payload, headers=build_internal_headers()).status_code == 401
    )
    assert _put(client, text, "wrong-kind").status_code == 409
    response = _put(client, payload, path=IMAGE_PRICE)
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    assert result["image_price_cny"] == {
        "unit": "per_image_cny",
        "status": "ready",
        "is_free": True,
        "price_per_image": 0,
    }
    with get_session(url) as session:
        quote = session.get_one(CatalogModel, "beta/flash").raw_json["image_price_cny"]
        route = provider_connection_route(session.get_one(ProviderConnection, "fixture_beta"))
        instance = session.get_one(CatalogInstance, "beta_text")
        assert quote["route_fingerprint"] == image_dispatch_fingerprint(instance, route)
        assert (
            quote["revision"] == result["revision"]
            and quote["source"] == "operator_image_price_cny"
        )
        instance.instance_id = "another-instance"
        assert quote["route_fingerprint"] != image_dispatch_fingerprint(instance, route)
        session.rollback()
    assert _put(client, payload, path=IMAGE_PRICE).status_code == 409
    assert _put(client, payload, "stale", IMAGE_PRICE).status_code == 409
    for surface in ("refresh", "test"):
        assert _publish(client, surface, idempotency="repeat-" + surface).status_code == 409
    assert service.get_model("beta/flash")["image_price_cny"] == result["image_price_cny"]
    assert (
        service.list_models(feature="image_generation")["items"][0]["image_price_cny"]
        == result["image_price_cny"]
    )
    updated = _put(
        client,
        {**payload, "expected_model_revision": result["revision"], "price_per_image": 0.000000001},
        "positive",
        IMAGE_PRICE,
    ).json()["data"]["image_price_cny"]
    assert updated["price_per_image"] == 1e-9 and updated["is_free"] is False


@pytest.mark.parametrize(
    "bad",
    [{"price_per_image": value} for value in (True, None, -1, "0", 1e-10)]
    + [
        {"unit": "per_image_usd"},
        {"unit": CNY_TEXT_PRICE_UNIT},
        {"source": "client"},
        {"route_fingerprint": "client"},
        {"price_input": 0},
    ],
)
def test_invalid_image_tariff_does_not_mutate_catalog(quote_setup, bad):
    url, client, _, _ = quote_setup
    payload = _image_payload(url)
    before = _state(url)
    assert _put(client, {**payload, **bad}, path=IMAGE_PRICE).status_code == 422
    assert _state(url) == before


@pytest.mark.parametrize(
    "case", ["model_id", "instance_id", "endpoint_variant", "expired", "changed-host", "duplicate"]
)
def test_image_tariff_requires_current_target_but_not_prior_qualification(quote_setup, case):
    url, client, _, _ = quote_setup
    payload = _image_payload(url)
    with get_session(url) as session:
        connection = session.get_one(ProviderConnection, "fixture_beta")
        if case == "expired":
            session.scalars(
                select(CatalogCapabilityEvidence).where(
                    CatalogCapabilityEvidence.instance_id == "beta_text",
                    CatalogCapabilityEvidence.capability == "image_generation",
                    CatalogCapabilityEvidence.source == "synthetic",
                )
            ).one().checked_at = datetime.now(UTC) - timedelta(days=365)
        elif case == "changed-host":
            connection.base_url = "https://changed.invalid/v1"
        elif case == "duplicate":
            session.add(
                CatalogInstance(
                    instance_id="other",
                    provider_id="beta",
                    model_id="beta/flash",
                    endpoint_variant="image_generations",
                    region="global",
                )
            )
        else:
            payload[case] = "image_edits"
        session.commit()
        payload["expected_connection_updated_at"] = connection.updated_at.isoformat()
    before = _state(url)
    if case in {"expired", "changed-host"}:
        assert _put(client, payload, path=IMAGE_PRICE).status_code == 200
        with get_session(url) as session:
            instance = session.get_one(CatalogInstance, "beta_text")
            route = provider_connection_route(session.get_one(ProviderConnection, "fixture_beta"))
            model = session.get_one(CatalogModel, "beta/flash")
            assert model.raw_json["image_price_cny"]["route_fingerprint"] == (
                image_dispatch_fingerprint(instance, route)
            )
        return
    assert _put(client, payload, path=IMAGE_PRICE).status_code == 409
    assert _state(url) == before


@pytest.mark.parametrize("surface", ["refresh", "test"])
def test_upstream_image_quote_is_never_operator_evidence(catalog_setup, surface):
    url, client, adapters = catalog_setup
    _connection(url)
    adapters["beta"].snapshot.models[0].raw_json = {
        "image_price_cny": {
            "unit": "per_image_cny",
            "price_per_image": 0,
            "source": "operator_image_price_cny",
            "revision": "fake",
            "route_fingerprint": "a" * 64,
        }
    }
    before = _state(url)
    assert _publish(client, surface).status_code == 409
    assert _state(url) == before
