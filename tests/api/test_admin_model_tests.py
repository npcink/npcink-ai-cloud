from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.adapters.providers.base import (
    ProviderCatalogSnapshot,
    ProviderExecutionError,
    ProviderExecutionResult,
)
from app.api.routes import admin_model_tests
from app.core.db import get_engine, get_session
from app.core.models import (
    CatalogInstance,
    CatalogModel,
    CatalogProvider,
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderConnection,
    RunRecord,
    ServiceAuditEvent,
    ServiceSetting,
)
from app.domain.provider_connections import model_tests
from app.domain.provider_connections.service import ProviderConnectionAdminService
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
    ProviderBudgetService,
)
from tests.api.service_routes_test_support import _build_client
from tests.conftest import build_internal_headers


def setup_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, ...]:
    database_url, client = _build_client(tmp_path)
    requests: list[Any] = []

    class Adapter:
        def execute(self, request: Any) -> ProviderExecutionResult:
            requests.append(request)
            return ProviderExecutionResult(
                output={"output_text": "private-output"},
                latency_ms=123,
                tokens_in=12,
                tokens_out=8,
                cost=0,
            )

    monkeypatch.setattr(model_tests, "build_provider_adapter_from_connection", lambda *_: Adapter())
    with get_session(database_url) as session:
        session.add(
            CatalogProvider(
                provider_id="local",
                display_name="Local",
                adapter_type="openai_compatible",
                status="active",
            )
        )
        session.add(
            ProviderConnection(
                connection_id="local",
                provider_type="openai_compatible",
                display_name="Local",
                enabled=True,
                source_role="execution_source",
                base_url="http://localhost:11434/v1",
                config_json={
                    "provider_id": "local",
                    "kind": "openai_compatible",
                    "secretless": True,
                    "model_ids": ["model"],
                    "model_namespace_prefix": "local",
                },
            )
        )
        session.add(
            CatalogModel(
                model_id="local/model",
                provider_id="local",
                family="text",
                feature="text",
                status="available",
                revision="test",
                is_deprecated=False,
            )
        )
        session.add(
            CatalogInstance(
                instance_id="local-instance",
                provider_id="local",
                model_id="local/model",
                endpoint_variant="chat_completions",
                region="local",
                health_status="healthy",
            )
        )
        session.commit()
    return database_url, client, requests


def post(client: Any, key: str = "test-model", **overrides: Any) -> Any:
    return client.post(
        "/internal/service/admin/provider-connections/local/model-tests",
        headers=build_internal_headers(idempotency_key=key),
        json={"model_id": "model", "prompt": "private-input", **overrides},
    )


def test_saved_compatible_connection_without_kind_uses_provider_type(
    tmp_path: Path, monkeypatch: Any,
) -> None:
    database_url, client, requests = setup_model(tmp_path, monkeypatch)
    with get_session(database_url) as session:
        connection = session.get(ProviderConnection, "local")
        assert connection is not None
        connection.config_json = {"secretless": True, "model_ids": ["model"]}
        session.commit()
    assert post(client, "wrong-case", model_id="Local/model").status_code == 409
    assert post(client, "wrong-vendor", model_id="other/model").status_code == 409
    assert post(client, "raw").status_code == 200
    assert [item.model_id for item in requests] == ["local/model"]


def test_exact_model_dispatch_audit_and_duplicate_guard(tmp_path: Path, monkeypatch: Any) -> None:
    database_url, client, requests = setup_model(tmp_path, monkeypatch)
    response = post(client)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["model_id"] == "local/model"
    assert data["provider_id"] == "local"
    assert data["output_text"] == "private-output"
    assert data["fallback_count"] == 0
    assert data["test_id"].startswith("model_test_")
    assert not {"cost", "amount_usd", "basis"}.intersection(data)
    assert len(requests) == 1
    assert requests[0].policy["allow_fallback"] is False
    assert requests[0].instance_id == "local-instance"
    assert post(client).status_code == 409
    assert len(requests) == 1
    with get_session(database_url) as session:
        audit = session.scalar(
            select(ServiceAuditEvent).where(
                ServiceAuditEvent.event_kind == "provider_connection.model_test",
            )
        )
        assert audit is not None
        serialized = json.dumps(audit.payload_json)
        assert "private-input" not in serialized and "private-output" not in serialized
        assert data["test_id"] in serialized
        assert not any(field in serialized for field in ("amount_usd", "basis", "models.dev"))
        assert session.scalar(select(RunRecord)) is None


def enable_test_budget(database_url: str) -> None:
    with get_session(database_url) as session:
        session.add(
            ServiceSetting(
                setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                setting_kind="runtime",
                enabled=True,
                status="ready",
                config_json={
                    "conservative_unpriced_cost_usd": 0.05,
                    "providers": {
                        "local": {"account_class": "paid", "daily_usd": 0.05, "monthly_usd": 0.05},
                    },
                },
            )
        )
        session.commit()


@pytest.mark.parametrize(
    "mode,expected",
    [("unpriced", 0.05), ("partial_rates", 0.05), ("", 0.05), ("standard_rates", 0)],
)
def test_model_test_checkpoints_claim_and_preserves_unknown_cost(
    tmp_path: Path,
    monkeypatch: Any,
    mode: str,
    expected: float,
) -> None:
    database_url, client, requests = setup_model(tmp_path, monkeypatch)
    enable_test_budget(database_url)

    class InspectingAdapter:
        def execute(self, request: Any) -> ProviderExecutionResult:
            assert get_engine(database_url).pool.checkedout() == 0
            with get_session(database_url) as session:
                claims = list(session.scalars(select(ProviderBudgetClaim)))
                assert len(claims) == 2
                assert all(claim.status == "claimed" for claim in claims)
            requests.append(request)
            assert (
                request.policy["max_output_tokens"]
                == request.input_payload["params"]["max_tokens"]
                == 2048
            )
            return ProviderExecutionResult(
                output={"reported_model_id": "different-upstream"},
                latency_ms=12,
                tokens_in=10,
                tokens_out=2048,
                reasoning_tokens=2048,
                cost=0,
                cost_estimate_mode=mode,
                finish_reason="length",
            )

    monkeypatch.setattr(
        model_tests, "build_provider_adapter_from_connection", lambda *_: InspectingAdapter()
    )
    response = post(client)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["requested_model_id"] == "local/model"
    assert data["reported_model_id"] == "different-upstream"
    assert data["output_text"] == "" and data["reasoning_tokens"] == 2048
    with get_session(database_url) as session:
        assert all(
            row.reserved_cost == pytest.approx(expected)
            for row in session.scalars(select(ProviderBudgetCounter))
        )
    if expected:
        assert post(client, "another-call").json()["error_code"] == "provider.budget_exceeded"
        assert len(requests) == 1


def test_model_test_rejects_high_catalog_price_before_dispatch(
    tmp_path: Path, monkeypatch: Any,
) -> None:
    database_url, client, requests = setup_model(tmp_path, monkeypatch)
    enable_test_budget(database_url)
    with get_session(database_url) as session:
        model = session.get(CatalogModel, "local/model")
        assert model is not None
        # 2048 output tokens alone exceed $0.05; the unpriced fallback would fit.
        model.price_input = 1.0
        model.price_output = 30.0
        session.commit()

    response = post(client)
    assert response.status_code == 502
    assert response.json()["error_code"] == "provider.budget_exceeded"
    assert not requests
    with get_session(database_url) as session:
        assert session.scalar(select(ProviderBudgetClaim)) is None
        assert session.scalar(select(ProviderBudgetCounter)) is None


@pytest.mark.parametrize("endpoint", ["chat_completions", "responses"])
def test_model_test_never_guesses_between_protocols(
    tmp_path: Path, monkeypatch: Any, endpoint: str,
) -> None:
    database_url, client, requests = setup_model(tmp_path, monkeypatch)
    enable_test_budget(database_url)
    with get_session(database_url) as session:
        session.add(CatalogInstance(
            instance_id="other", provider_id="local", model_id="local/model",
            endpoint_variant=endpoint, region="local", is_default=True,
        ))
        session.commit()
    response = post(client)
    if endpoint == "chat_completions":
        assert response.status_code == 200
        assert [request.instance_id for request in requests] == ["other"]
        with get_session(database_url) as session:
            assert len(session.scalars(select(ProviderBudgetClaim)).all()) == 2
    else:
        assert response.status_code == 409
        assert response.json()["error_code"] == "model_test.catalog_unconfirmed"
        assert not requests
        with get_session(database_url) as session:
            assert session.scalar(select(ProviderBudgetClaim)) is None


@pytest.mark.parametrize("endpoint", ["chat_completions", "ollama_chat", "responses"])
def test_vision_default_image_and_no_remote_fetch(
    tmp_path: Path,
    monkeypatch: Any,
    endpoint: str,
) -> None:
    database_url, client, requests = setup_model(tmp_path, monkeypatch)
    with get_session(database_url) as session:
        session.get(CatalogInstance, "local-instance").endpoint_variant = endpoint
        session.commit()
    assert post(client, capability="vision").status_code == 200
    assert requests[0].endpoint_variant == endpoint
    payload = requests[0].input_payload
    if endpoint == "responses":
        assert "messages" not in payload
        content = payload["input"][0]["content"]
        assert [part["type"] for part in content] == ["input_text", "input_image"]
        assert content[1]["image_url"].startswith("data:image/png;base64,")
    else:
        assert "input" not in payload
        content = payload["messages"][0]["content"]
        assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    response = post(client, "invalid-image", capability="vision", image_data_url="http://internal/")
    assert response.status_code == 422
    assert len(requests) == 1


@pytest.mark.parametrize(
    "field,value", [("enabled", False), ("model_ids", []), ("model_ids", ["different-model"])]
)
def test_unsaved_or_disabled_models_never_dispatch(
    tmp_path: Path,
    monkeypatch: Any,
    field: str,
    value: Any,
) -> None:
    database_url, client, requests = setup_model(tmp_path, monkeypatch)
    with get_session(database_url) as session:
        row = session.get(ProviderConnection, "local")
        if field == "enabled":
            row.enabled = value
        else:
            row.config_json = {**row.config_json, field: value}
        session.commit()
    assert post(client).status_code == 409
    assert requests == []


def test_auth_validation_budget_and_safe_failure(tmp_path: Path, monkeypatch: Any) -> None:
    _, client, requests = setup_model(tmp_path, monkeypatch)
    url = "/internal/service/admin/provider-connections/local/model-tests"
    assert client.post(url, json={"model_id": "model", "prompt": "hello"}).status_code == 401
    assert post(client, prompt="  ").status_code == 422
    assert post(client, capability="embedding").status_code == 422

    def denied(*_: Any, **__: Any) -> None:
        raise ProviderExecutionError("provider.budget_exceeded", "secret upstream request")

    monkeypatch.setattr(ProviderBudgetService, "reserve_legacy", denied)
    response = post(client, "budget-denied")
    assert response.status_code == 502
    assert response.json()["error_code"] == "provider.budget_exceeded"
    assert "secret upstream" not in response.text
    assert requests == []

    def broken(*_: Any) -> None:
        raise RuntimeError("secret key and private prompt")

    monkeypatch.setattr(admin_model_tests, "execute_model_test", broken)
    response = post(client, "broken-provider")
    assert response.status_code == 502
    assert "secret key" not in response.text


def test_secretless_saved_connection_survives_redacted_preview_and_edit(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    database_url, client, _ = setup_model(tmp_path, monkeypatch)
    settings = client.app.state.services.settings
    with get_session(database_url) as session:
        row = session.get_one(ProviderConnection, "local")
        row.config_json = {**row.config_json, "provider_id": "ollama"}
        session.commit()
    service = ProviderConnectionAdminService(database_url, settings=settings)
    saved = next(
        row for row in service.list_connections()["connections"] if row["connection_id"] == "local"
    )
    assert "secretless" not in saved["config"]

    class PreviewAdapter:
        def fetch_catalog(self) -> ProviderCatalogSnapshot:
            return ProviderCatalogSnapshot(
                provider_id="ollama",
                display_name="Local",
                adapter_type="openai_compatible",
                models=[],
            )

    monkeypatch.setattr(
        "app.domain.provider_connections.service.build_provider_adapter_from_connection",
        lambda *_: PreviewAdapter(),
    )
    payload = {
        key: saved[key]
        for key in (
            "connection_id",
            "provider_id",
            "display_name",
            "kind",
            "enabled",
            "base_url",
            "capability_ids",
            "runtime_profile_ids",
            "config",
            "metadata",
            "source_role",
        )
    }
    payload.update(provider_type="openai_compatible", credential="")
    response = client.post(
        "/internal/service/admin/provider-connections/preview-catalog",
        headers=build_internal_headers(idempotency_key="secretless-preview"),
        json=payload,
    )
    assert response.status_code == 200, response.text
    service.save_connection(payload, connection_id="local", operation="update")
    with get_session(database_url) as session:
        assert session.get(ProviderConnection, "local").config_json["secretless"] is True
    disabled = service.save_connection(
        {**payload, "secretless": False},
        connection_id="local",
        operation="update",
    )
    assert disabled["configured"] is False

@pytest.mark.parametrize(
    "evidence",
    [
        {"model": {"raw_json": {"image_price_cny": None}}},
        {"model": {"raw_json": {"text_price_cny": {"unit": "per_million_tokens_cny"}}}},
        {"connection": {"config": {"model_metadata_overrides": {
            " local/model ": {"text_price_cny": None},
        }}}},
        {"connection": {"metadata": {"model_metadata_overrides": {
            "local/model": {"text_price_cny": {"unit": "bad"}},
        }}}},
        {"connection": {"config": {"daily_cny": 1}}},
        {"connection": {"config": {"spend_budget": {"daily_usd": 1, "daily_cny": None}}}},
        {"connection": {"metadata": {"spend_budget": {"unit": "CNY", "daily_cny": "bad"}}}},
        {"setting": {"providers": {"local": {"daily_cny": 1, "monthly_cny": 2}}}},
        {"other_connection": {"provider_id": "local", "config": {
            "spend_budget": {"daily_cny": 1, "monthly_cny": 2},
        }}},
    ],
)
def test_native_or_mixed_pricing_never_enters_usd_model_test(
    tmp_path: Path, monkeypatch: Any, evidence: dict[str, Any],
) -> None:
    database_url, client, requests = setup_model(tmp_path, monkeypatch)
    with get_session(database_url) as session:
        model = session.get(CatalogModel, "local/model")
        connection = session.get(ProviderConnection, "local")
        if "model" in evidence:
            model.raw_json = evidence["model"]["raw_json"]
        if "connection" in evidence:
            connection.config_json = {
                **connection.config_json,
                **evidence["connection"].get("config", {}),
            }
            connection.metadata_json = evidence["connection"].get("metadata", {})
        if "setting" in evidence:
            session.add(ServiceSetting(
                setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                setting_kind="runtime", enabled=True, status="ready",
                config_json=evidence["setting"],
            ))
        if "other_connection" in evidence:
            other = evidence["other_connection"]
            session.add(ProviderConnection(
                connection_id="local-secondary", provider_type="openai_compatible",
                display_name="Local secondary", enabled=True, source_role="execution_source",
                config_json={"provider_id": other["provider_id"], "kind": "openai_compatible",
                             "secretless": True, **other["config"]},
                metadata_json={},
            ))
        session.commit()
    response = post(client)
    assert response.status_code == 409, response.text
    assert response.json()["error_code"] == "model_test.native_pricing_unavailable"
    assert requests == []
    with get_session(database_url) as session:
        assert list(session.scalars(select(ProviderBudgetClaim))) == []
        assert list(session.scalars(select(ProviderBudgetCounter))) == []


def test_unrelated_native_budget_does_not_block_legacy_model_test(
    tmp_path: Path, monkeypatch: Any,
) -> None:
    database_url, client, requests = setup_model(tmp_path, monkeypatch)
    with get_session(database_url) as session:
        session.add(ServiceSetting(
            setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
            setting_kind="runtime", enabled=True, status="ready",
            config_json={"providers": {"other": {"daily_cny": 1, "monthly_cny": 2},
                                       "local": {"daily_usd": 1, "monthly_usd": 2}}},
        ))
        session.commit()
    response = post(client)
    assert response.status_code == 200, response.text
    assert len(requests) == 1


@pytest.mark.parametrize(
    "budget_config",
    [
        {"require_provider_configuration": False, "providers": None},
        {
            "require_provider_configuration": False,
            "providers": {"local": {"daily_usd": 1, "monthly_usd": 9}},
            "daily_cny": None,
        },
        {"providers": [{"local": {"daily_cny": 1}}]},
        {"providers": {"local": "bad-budget"}},
        {"daily_cny": 1},
    ],
)
def test_malformed_current_native_budget_never_falls_back_to_usd(
    tmp_path: Path, monkeypatch: Any, budget_config: dict[str, Any],
) -> None:
    database_url, client, requests = setup_model(tmp_path, monkeypatch)
    with get_session(database_url) as session:
        session.add(ServiceSetting(
            setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
            setting_kind="runtime", enabled=True, status="ready",
            config_json=budget_config,
        ))
        session.commit()
    response = post(client)
    assert response.status_code == 409, response.text
    assert response.json()["error_code"] == "model_test.native_pricing_unavailable"
    assert requests == []


def test_malformed_connection_budget_never_falls_back_to_usd_model_test(
    tmp_path: Path, monkeypatch: Any,
) -> None:
    database_url, client, requests = setup_model(tmp_path, monkeypatch)
    with get_session(database_url) as session:
        connection = session.get(ProviderConnection, "local")
        assert connection is not None
        connection.config_json = {
            **connection.config_json,
            "spend_budget": ["oops"],
        }
        session.add(ServiceSetting(
            setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
            setting_kind="runtime", enabled=True, status="ready",
            config_json={"require_provider_configuration": False, "providers": {}},
        ))
        session.commit()
    response = post(client)
    assert response.status_code == 409, response.text
    assert response.json()["error_code"] == "model_test.native_pricing_unavailable"
    assert requests == []
