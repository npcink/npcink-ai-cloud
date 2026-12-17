from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.adapters.providers.openai import (
    MAX_MODEL_METADATA_OVERRIDES,
    model_metadata_override,
    normalize_model_metadata_overrides,
)
from app.core.db import get_session
from app.core.models import ProviderConnection
from app.domain.catalog.pricing import TEXT_PRICE_CNY
from app.domain.provider_connections.service import (
    ProviderConnectionAdminError,
    ProviderConnectionAdminService,
)
from tests.api.service_routes_test_support import _build_client
from tests.conftest import build_internal_headers

BASE = "/internal/service/admin/provider-connections"
PAYLOAD = {
    "connection_id": "bound_cost",
    "provider_id": "deepseek",
    "provider_type": "openai_compatible",
    "base_url": "https://api.deepseek.com/v1",
    "enabled": True,
    "config": {"model_ids": ["fixture-text"]},
}
QUOTE = {
    "unit": "per_million_tokens_cny",
    "source": "fixture",
    "revision": "v1",
    "price_input": 2.0,
    "price_output": 8.0,
}
USD = {"daily_usd": 2, "monthly_usd": 9}
CNY = {"daily_cny": 1, "monthly_cny": 15}


@pytest.fixture
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, TestClient]:
    def forbidden(*args, **kwargs):
        pytest.fail("cost protection and unchanged connections must not contact a provider")

    monkeypatch.setattr(ProviderConnectionAdminService, "_preview_normalized_catalog", forbidden)
    return _build_client(tmp_path)


def _seed(url: str, *, config: dict, metadata: dict) -> None:
    with get_session(url) as session:
        session.add(
            ProviderConnection(
                connection_id=PAYLOAD["connection_id"],
                provider_type=PAYLOAD["provider_type"],
                base_url=PAYLOAD["base_url"],
                display_name="Before",
                enabled=True,
                source_role="execution_source",
                status="missing_secret",
                config_json={
                    "provider_id": PAYLOAD["provider_id"],
                    "kind": PAYLOAD["provider_type"],
                    **PAYLOAD["config"],
                    **config,
                },
                metadata_json=metadata,
            )
        )
        session.commit()


def _saved(url: str) -> tuple[dict, dict, str, bool, datetime, str | None]:
    with get_session(url) as session:
        row = session.get_one(ProviderConnection, PAYLOAD["connection_id"])
        return (
            row.config_json,
            row.metadata_json,
            row.display_name,
            row.enabled,
            row.updated_at,
            row.secret_ciphertext,
        )


@pytest.mark.parametrize("storage", ["config", "metadata"])
@pytest.mark.parametrize("budget", [USD, CNY, {**USD, **CNY}, [{"daily_cny": None}], None])
def test_generic_create_cannot_write_spend_limit(isolated, storage, budget):
    url, client = isolated
    body = {**PAYLOAD, "config": {}, storage: {"spend_budget": budget}}
    assert client.post(BASE, json=body).status_code == 401
    denied = client.post(
        BASE, json=body, headers=build_internal_headers(idempotency_key="new-budget")
    )
    assert denied.status_code == 409
    assert denied.json()["error_code"] == "provider_connection.spend_budget_managed"
    with get_session(url) as session:
        assert session.get(ProviderConnection, PAYLOAD["connection_id"]) is None


@pytest.mark.parametrize("quote", [QUOTE, None, {"unit": "bad"}])
def test_same_identity_old_form_keeps_old_limits_and_raw_quote(isolated, quote):
    url, client = isolated
    _seed(
        url,
        config={
            "spend_budget": USD,
            "model_metadata_overrides": {
                "fixture-text": {TEXT_PRICE_CNY: quote},
            },
        },
        metadata={"spend_budget": [CNY]},
    )
    path = f"{BASE}/{PAYLOAD['connection_id']}"
    for flag, extra in [
        (True, {}),
        (
            False,
            {
                "spend_budget": USD,
                "model_metadata_overrides": {
                    "fixture-text": {TEXT_PRICE_CNY: quote},
                },
            },
        ),
    ]:
        response = client.patch(
            path,
            headers=build_internal_headers(idempotency_key=f"enabled-{flag}"),
            json={
                **PAYLOAD,
                "config": {**PAYLOAD["config"], **extra},
                "display_name": "Renamed",
                "enabled": flag,
            },
        )
        assert response.status_code == 200, response.text
        config, metadata, label, enabled, *_ = _saved(url)
        assert (config["spend_budget"], metadata["spend_budget"]) == (USD, [CNY])
        assert config["model_metadata_overrides"]["fixture-text"][TEXT_PRICE_CNY] == quote
        assert (label, enabled) == ("Renamed", flag)


@pytest.mark.parametrize(
    "change,code",
    [
        ({"provider_id": "another"}, "cost_identity_conflict"),
        (
            {
                "metadata": {
                    "model_metadata_overrides": {
                        "fixture-text": {"image_price_cny": {"price_per_image": 0}}
                    }
                }
            },
            "price_unit_not_supported",
        ),
        ({"config": {**PAYLOAD["config"], "group_id": "other"}}, "cost_identity_conflict"),
        ({"config": {**PAYLOAD["config"], "organization": "other"}}, "cost_identity_conflict"),
        (
            {
                "config": {
                    **PAYLOAD["config"],
                    "model_metadata_overrides": {
                        "fixture-text": {TEXT_PRICE_CNY: {**QUOTE, "price_input": 88}},
                    },
                }
            },
            "price_unit_not_supported",
        ),
        ({"base_url": "https://other.example.invalid"}, "cost_identity_conflict"),
        ({"credential": "replacement-fixture"}, "cost_identity_conflict"),
        ({"source_role": "diagnostic_source"}, "cost_identity_conflict"),
        ({"config": {"model_ids": []}}, "cost_identity_conflict"),
        (
            {"config": {**PAYLOAD["config"], "model_namespace_prefix": "elsewhere"}},
            "cost_identity_conflict",
        ),
        (
            {"config": {**PAYLOAD["config"], "spend_budget": {**USD, "daily_usd": 4}}},
            "spend_budget_managed",
        ),
        ({"metadata": {"spend_budget": USD}}, "spend_budget_managed"),
        (
            {"metadata": {"model_metadata_overrides": {"fixture-text": {TEXT_PRICE_CNY: None}}}},
            "price_unit_not_supported",
        ),
    ],
)
def test_generic_edits_cannot_transfer_or_overwrite_cost_evidence(isolated, change, code):
    url, client = isolated
    _seed(
        url,
        config={
            "spend_budget": USD,
            "model_metadata_overrides": {
                "fixture-text": {TEXT_PRICE_CNY: QUOTE},
            },
        },
        metadata={},
    )
    old = _saved(url)
    path = f"{BASE}/{PAYLOAD['connection_id']}"
    response = client.patch(
        path,
        headers=build_internal_headers(idempotency_key="change-cost"),
        json={**PAYLOAD, "display_name": "Must not save", **change},
    )
    assert response.status_code == (400 if code == "price_unit_not_supported" else 409)
    assert response.json()["error_code"] == f"provider_connection.{code}"
    assert _saved(url) == old


@pytest.mark.parametrize(
    "config,metadata",
    [
        ({"spend_budget": USD}, {}),
        ({}, {"spend_budget": None}),
        ({"model_metadata_overrides": {"fixture-text": {TEXT_PRICE_CNY: None}}}, {}),
        ({}, {"model_metadata_overrides": {"fixture-text": {TEXT_PRICE_CNY: QUOTE}}}),
    ],
)
def test_delete_preflight_survives_but_protected_row_does_not_disappear(isolated, config, metadata):
    url, client = isolated
    _seed(url, config=config, metadata=metadata)
    before = _saved(url)
    path = f"{BASE}/{PAYLOAD['connection_id']}"
    preflight = client.get(f"{path}/delete-preflight", headers=build_internal_headers())
    assert preflight.status_code == 200
    response = client.request(
        "DELETE",
        path,
        headers=build_internal_headers(idempotency_key="delete-cost"),
        json={"expected_updated_at": preflight.json()["data"]["expected_updated_at"]},
    )
    assert response.status_code == 409
    assert response.json()["error_code"] == "provider_connection.cost_evidence_protected"
    assert _saved(url) == before


def test_bootstrap_upsert_is_not_a_cost_writer(isolated):
    url, client = isolated
    service = ProviderConnectionAdminService(url, client.app.state.services.settings)
    with pytest.raises(ProviderConnectionAdminError) as error:
        service.save_connection({**PAYLOAD, "metadata": {"spend_budget": CNY}})
    assert error.value.error_code == "provider_connection.spend_budget_managed"
    clean = service.save_connection(PAYLOAD)
    assert clean["provider_id"] == PAYLOAD["provider_id"]


def test_disabling_cost_owner_does_not_allow_a_different_connection_to_take_its_identity(isolated):
    url, client = isolated
    _seed(url, config={"spend_budget": CNY, "group_id": "same-fixture-group"}, metadata={})
    path = f"{BASE}/{PAYLOAD['connection_id']}"
    disabled = client.patch(
        path,
        headers=build_internal_headers(idempotency_key="disable-cost"),
        json={**PAYLOAD, "enabled": False},
    )
    assert disabled.status_code == 200
    before = _saved(url)
    assert before[0]["group_id"] == "same-fixture-group" and not before[3]
    alternate = client.post(
        BASE,
        headers=build_internal_headers(idempotency_key="new-owner"),
        json={**PAYLOAD, "connection_id": "alternate", "config": {}},
    )
    assert alternate.status_code == 409
    assert alternate.json()["error_code"] == "provider_connection.cost_identity_conflict"
    assert _saved(url) == before
    with get_session(url) as session:
        assert session.get(ProviderConnection, "alternate") is None


@pytest.mark.parametrize(
    "saved_key,incoming_key",
    [
        ("fixture-text", "deepseek/fixture-text"),
        ("deepseek/fixture-text", "fixture-text"),
        ("fixture-text", " fixture-text "),
    ],
)
def test_legacy_price_alias_cannot_shadow_protected_quote(isolated, saved_key, incoming_key):
    url, client = isolated
    _seed(
        url, config={"model_metadata_overrides": {saved_key: {TEXT_PRICE_CNY: QUOTE}}}, metadata={}
    )
    before = _saved(url)
    response = client.patch(
        f"{BASE}/{PAYLOAD['connection_id']}",
        headers=build_internal_headers(idempotency_key="shadow-cost"),
        json={
            **PAYLOAD,
            "config": {
                **PAYLOAD["config"],
                "model_metadata_overrides": {
                    incoming_key: {"price_input": 88, "price_output": 99},
                },
            },
        },
    )
    assert response.status_code == 409
    assert response.json()["error_code"] == "provider_connection.cost_identity_conflict"
    assert _saved(url) == before
    overrides = normalize_model_metadata_overrides(_saved(url)[0]["model_metadata_overrides"])
    assert "price_input" not in model_metadata_override(
        overrides,
        "fixture-text",
        "deepseek/fixture-text",
    )


def test_quoted_override_table_cannot_be_truncated_or_cleared(isolated):
    url, client = isolated
    saved = {
        f"unrelated-{index}": {"context_window": 1024}
        for index in range(MAX_MODEL_METADATA_OVERRIDES - 1)
    }
    saved["fixture-text"] = {TEXT_PRICE_CNY: QUOTE, "price_input": 0.3}
    _seed(url, config={"model_metadata_overrides": saved}, metadata={})
    before = _saved(url)
    path = f"{BASE}/{PAYLOAD['connection_id']}"
    for key, altered in (
        ("clear", {}),
        ("displace", {"unrelated-extra": {"price_input": 88}, **saved}),
    ):
        response = client.patch(
            path,
            headers=build_internal_headers(idempotency_key=key),
            json={**PAYLOAD, "config": {**PAYLOAD["config"], "model_metadata_overrides": altered}},
        )
        assert response.status_code == 409
        assert _saved(url) == before
    response = client.patch(
        path,
        headers=build_internal_headers(idempotency_key="echo"),
        json={
            **PAYLOAD,
            "config": {**PAYLOAD["config"], "model_metadata_overrides": saved},
            "enabled": False,
        },
    )
    assert response.status_code == 200
    assert _saved(url)[0]["model_metadata_overrides"] == saved
    assert not _saved(url)[3]


def test_ordinary_legacy_override_is_still_editable(isolated):
    url, client = isolated
    _seed(url, config={}, metadata={})
    overrides = {"fixture-text": {"price_input": 0.3}}
    response = client.patch(
        f"{BASE}/{PAYLOAD['connection_id']}",
        headers=build_internal_headers(idempotency_key="legacy-price"),
        json={**PAYLOAD, "config": {**PAYLOAD["config"], "model_metadata_overrides": overrides}},
    )
    assert response.status_code == 200
    assert _saved(url)[0]["model_metadata_overrides"] == overrides
