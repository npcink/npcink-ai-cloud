from dataclasses import replace

import pytest
from sqlalchemy import select

from app.adapters.providers.base import (
    CatalogInstanceSeed,
    CatalogModelSeed,
    ProviderCatalogRefreshError,
    ProviderCatalogSnapshot,
)
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.core.db import get_session
from app.core.models import (
    CatalogInstance,
    CatalogModel,
    CatalogProvider,
    CatalogRevision,
    ProviderConnection,
    RoutingBinding,
    RoutingProfile,
)
from app.domain.catalog.pricing import CNY_TEXT_PRICE_UNIT, TEXT_PRICE_CNY
from app.domain.catalog.provider_refresh_release import refresh_provider_catalogs
from app.domain.catalog.service import CatalogPublishConflict, CatalogService
from tests.api.service_routes_test_support import _build_client
from tests.conftest import build_internal_headers

REFRESH = "/internal/catalog/refresh"
TEST = "/internal/admin/v1/provider-connections/fixture_beta/test"
QUOTE = {
    "unit": CNY_TEXT_PRICE_UNIT,
    "source": "fixture",
    "revision": "v1",
    "price_input": 2.0,
    "price_output": 8.0,
}
PROTECTED = "catalog.cost_evidence_protected"
UNTRUSTED = "catalog.untrusted_text_price"
WRONG_IDENTITY = "catalog.snapshot_identity_conflict"


def _snapshot(provider_id):
    return ProviderCatalogSnapshot(
        provider_id,
        "Fixture",
        "openai",
        [
            CatalogModelSeed(
                f"{provider_id}/flash",
                "flash",
                "text",
                "available",
                price_input=0.3,
                price_output=1.2,
                raw_json={"fixture": "initial"},
                instances=[CatalogInstanceSeed(f"{provider_id}_text", "responses", "global")],
            )
        ],
    )


class _Provider:
    def __init__(self, provider_id):
        self.snapshot = _snapshot(provider_id)
        self.failure = None

    def fetch_catalog(self):
        if self.failure is not None:
            raise self.failure
        return self.snapshot


@pytest.fixture
def catalog_setup(tmp_path, monkeypatch):
    from app.domain.provider_connections.admission import _DIRECT

    monkeypatch.setitem(_DIRECT, "beta", ("openai_compatible", ("http://localhost:9001/v1",)))
    adapters = {key: _Provider(key) for key in ("alpha", "beta")}
    url, client = _build_client(tmp_path, providers=adapters)
    monkeypatch.setattr(
        OpenAIProviderAdapter, "fetch_catalog", lambda _: adapters["beta"].fetch_catalog()
    )
    return url, client, adapters


def _connection(url, *, config=None, metadata=None, enabled=True):
    with get_session(url) as session:
        session.add(
            ProviderConnection(
                connection_id="fixture_beta",
                provider_type="openai_compatible",
                enabled=enabled,
                display_name="Fixture Beta",
                source_role="execution_source",
                status="ready",
                base_url="http://localhost:9001/v1",
                config_json={
                    "provider_id": "beta",
                    "kind": "openai_compatible",
                    "secretless": True,
                    "model_ids": ["flash"],
                    **(config or {}),
                },
                metadata_json=metadata or {},
            )
        )
        session.commit()


def _mark(url, value, *, no_instance=False):
    with get_session(url) as session:
        model = session.get_one(CatalogModel, "beta/flash")
        model.raw_json = {**model.raw_json, TEXT_PRICE_CNY: value}
        if no_instance:
            session.delete(session.get_one(CatalogInstance, "beta_text"))
        session.commit()


def _state(url):
    with get_session(url) as session:
        return {
            model.__name__: [
                tuple(getattr(row, col.key) for col in model.__table__.columns)
                for row in session.scalars(select(model).order_by(*model.__table__.primary_key))
            ]
            for model in (
                CatalogProvider,
                CatalogModel,
                CatalogInstance,
                CatalogRevision,
                RoutingBinding,
                RoutingProfile,
                ProviderConnection,
            )
        }


def _publish(client, surface, *, providers=("beta",), idempotency="publish"):
    body = {"providers": list(providers)} if surface == "refresh" else {"sync_catalog": True}
    return client.post(
        REFRESH if surface == "refresh" else TEST,
        headers=build_internal_headers(idempotency_key=idempotency),
        json=body,
    )


def test_connection_check_never_publishes_or_claims_sync(catalog_setup):
    url, client, adapters = catalog_setup
    _connection(url)
    _mark(url, QUOTE)
    before = _state(url)
    before.pop("ProviderConnection")
    for index, body in enumerate((None, {"sync_catalog": False})):
        response = client.post(
            TEST, json=body, headers=build_internal_headers(idempotency_key=f"check-{index}")
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["ok"] and data["catalog"]["sync"] == {"status": "not_requested"}
        assert data["connection"]["last_tested_at"] and not data["connection"]["last_sync_at"]
    for index, body in enumerate(({"sync_catalog": "true"}, {"publish": True})):
        response = client.post(
            TEST, json=body, headers=build_internal_headers(idempotency_key=f"bad-{index}")
        )
        assert response.status_code == 422
    adapters["beta"].snapshot.provider_id = "alpha"
    rejected = client.post(TEST, headers=build_internal_headers(idempotency_key="wrong-provider"))
    assert rejected.status_code == 409 and rejected.json()["error_code"] == WRONG_IDENTITY
    after = _state(url)
    after.pop("ProviderConnection")
    assert after == before


@pytest.mark.parametrize("surface", ["refresh", "test"])
@pytest.mark.parametrize(
    "case", ["catalog", "damaged", "no-instance", "partial", "config", "metadata"]
)
def test_publish_preserves_local_cost_evidence(catalog_setup, surface, case):
    url, client, adapters = catalog_setup
    fields = {"model_metadata_overrides": {" beta/flash ": {TEXT_PRICE_CNY: None}}}
    if case in ("config", "metadata"):
        _connection(url, **{case: fields})
    else:
        _connection(url)
        _mark(url, None if case == "damaged" else QUOTE, no_instance=case == "no-instance")
    if case == "partial":
        seed = adapters["beta"].snapshot.models[0]
        adapters["beta"].snapshot.models = [replace(seed, model_id="beta/other", instances=[])]
    before = _state(url)
    result = _publish(client, surface)
    assert result.status_code == 409, result.text
    assert result.json()["error_code"] == PROTECTED
    assert _state(url) == before


@pytest.mark.parametrize("surface", ["refresh", "test"])
@pytest.mark.parametrize("kind", ["new-upstream-quote", "wrong-provider"])
def test_publish_never_accepts_upstream_quote_or_different_provider(catalog_setup, surface, kind):
    url, client, adapters = catalog_setup
    _connection(url)
    snapshot = adapters["beta"].snapshot
    if kind == "new-upstream-quote":
        snapshot.models[0].raw_json = {TEXT_PRICE_CNY: QUOTE}
    else:
        snapshot.provider_id = "alpha"
    before = _state(url)
    result = _publish(client, surface)
    assert result.status_code == 409, result.text
    assert result.json()["error_code"] == (
        UNTRUSTED if kind == "new-upstream-quote" else WRONG_IDENTITY
    )
    assert _state(url) == before


@pytest.mark.parametrize("collision", ["model", "instance", "batch", "empty"])
def test_refresh_does_not_replace_cost_evidence_via_global_ids_or_batch(catalog_setup, collision):
    url, client, adapters = catalog_setup
    _mark(url, QUOTE)
    if collision == "model":
        adapters["alpha"].snapshot.models[0].model_id = "beta/flash"
    if collision == "instance":
        adapters["alpha"].snapshot.models[0].instances[0].instance_id = "beta_text"
    if collision == "empty":
        adapters["beta"].snapshot.models = []
    before = _state(url)
    result = _publish(
        client,
        "refresh",
        providers=("alpha",) if collision in ("model", "instance") else ("alpha", "beta"),
    )
    assert result.status_code == 409, result.text
    assert result.json()["error_code"] == PROTECTED
    assert _state(url) == before


def test_other_provider_can_publish_and_remove_unmarked_model(catalog_setup):
    url, client, adapters = catalog_setup
    _mark(url, QUOTE)
    adapters["alpha"].snapshot.models = []
    result = _publish(client, "refresh", providers=("alpha",))
    assert result.status_code == 200, result.text
    with get_session(url) as session:
        assert session.get(CatalogModel, "alpha/flash") is None
        assert session.get(CatalogInstance, "alpha_text") is None
        assert session.get_one(CatalogModel, "beta/flash").raw_json[TEXT_PRICE_CNY] == QUOTE
        assert session.get_one(CatalogInstance, "beta_text").model_id == "beta/flash"


def test_refresh_conflict_does_not_expose_exception_details(catalog_setup, monkeypatch):
    _, client, _ = catalog_setup

    def reject(*args, **kwargs):
        raise CatalogPublishConflict(PROTECTED, "private-fixture")

    monkeypatch.setattr(CatalogService, "refresh_catalog", reject)
    response = _publish(client, "refresh")
    assert response.status_code == 409
    assert response.json()["error_code"] == PROTECTED
    assert "private-fixture" not in response.text


def test_refresh_distinguishes_upstream_failure_without_partial_revision(catalog_setup):
    url, client, adapters = catalog_setup
    adapters["beta"].failure = ProviderCatalogRefreshError("beta", "bad_payload", "private-fixture")
    before = _state(url)
    result = _publish(client, "refresh", providers=("alpha", "beta"))
    assert result.status_code == 502, result.text
    assert result.json()["error_code"] == "catalog.provider_fetch_failed"
    assert "private-fixture" not in result.text
    assert _state(url) == before


@pytest.mark.parametrize("enabled", [False, True])
def test_unrelated_damaged_connection_does_not_block_refresh(catalog_setup, enabled):
    url, client, _ = catalog_setup
    _connection(url, enabled=enabled)
    with get_session(url) as session:
        row = session.get_one(ProviderConnection, "fixture_beta")
        row.config_json = ["not-a-map"]
        row.metadata_json = {"model_metadata_overrides": {"flash": {TEXT_PRICE_CNY: None}}}
        session.commit()
    result = _publish(client, "refresh")
    assert result.status_code == 200, result.text  # actual source falls back to fixture_beta


@pytest.mark.parametrize("collision", ["model", "instance"])
def test_cross_provider_collision_respects_saved_connection_without_catalog_quote(
    catalog_setup,
    collision,
):
    url, client, adapters = catalog_setup
    _connection(
        url,
        enabled=False,
        config={
            "model_metadata_overrides": {"flash": {TEXT_PRICE_CNY: None}},
        },
    )
    seed = adapters["alpha"].snapshot.models[0]
    if collision == "model":
        seed.model_id = "beta/flash"
    else:
        seed.instances[0].instance_id = "beta_text"
    before = _state(url)
    result = _publish(client, "refresh", providers=("alpha",))
    assert result.status_code == 409, result.text
    assert result.json()["error_code"] == PROTECTED
    assert _state(url) == before


def test_best_effort_only_suppresses_typed_catalog_fetch_errors(catalog_setup):
    url, _, adapters = catalog_setup
    adapters["beta"].failure = RuntimeError("fixture invariant failure")
    service = CatalogService(url, providers=adapters)
    with pytest.raises(RuntimeError, match="fixture invariant failure"):
        refresh_provider_catalogs(
            mode="best-effort",
            service=service,
            providers={"beta": adapters["beta"]},
            historical_catalog_available=True,
            historical_revision="prior",
        )
