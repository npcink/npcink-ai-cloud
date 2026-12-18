from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.adapters.providers.base import (
    ProviderCatalogSnapshot,
    ProviderExecutionError,
    ProviderExecutionResult,
)
from app.adapters.providers.compatibility import NormalizedProviderUsage
from app.adapters.providers.route_identity import provider_connection_route
from app.adapters.repositories.catalog_repository import CatalogRepository
from app.api.routes import admin_model_tests
from app.core.db import get_engine, get_session
from app.core.models import (
    CatalogInstance,
    CatalogModel,
    CatalogProvider,
    CreditLedgerEntry,
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderConnection,
    RunRecord,
    ServiceAuditEvent,
    ServiceSetting,
    UsageMeterEvent,
)
from app.domain.catalog.pricing import CNY_TEXT_PRICE_UNIT, TEXT_PRICE_CNY
from app.domain.model_capabilities.evidence import (
    capability_route_fingerprint,
    text_dispatch_fingerprint,
)
from app.domain.model_capabilities.probes import probe_text_model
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
        def __init__(self, row: ProviderConnection) -> None:
            self.provider_id = "local"
            self.provider_connection_id = row.connection_id
            self.connection_route = provider_connection_route(row)
            self.base_url = row.base_url

        def execute(self, request: Any) -> ProviderExecutionResult:
            requests.append(request)
            return ProviderExecutionResult(
                output={"output_text": "private-output"},
                latency_ms=123,
                tokens_in=12,
                tokens_out=8,
                cost=0,
            )

    monkeypatch.setattr(
        model_tests, "build_provider_adapter_from_connection", lambda _, row: Adapter(row),
    )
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
                endpoint_variant="responses",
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
    configure_trial(database_url)
    assert post(client, "wrong-case", model_id="Local/model").status_code == 409
    assert post(client, "wrong-vendor", model_id="other/model").status_code == 409
    assert post(client, "raw").status_code == 200
    assert [item.model_id for item in requests] == ["local/model"]


def test_exact_model_dispatch_audit_and_duplicate_guard(tmp_path: Path, monkeypatch: Any) -> None:
    database_url, client, requests = setup_model(tmp_path, monkeypatch)
    configure_trial(database_url)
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


def configure_trial(database_url: str, case: str = "usage") -> None:
    with get_session(database_url) as session:
        connection = session.get_one(ProviderConnection, "local")
        connection.status = "ready"
        route = provider_connection_route(connection)
        instance = session.get_one(CatalogInstance, "local-instance")
        assert instance.endpoint_variant == "responses"
        instance.capability_tags = ["text"]
        model = session.get_one(CatalogModel, instance.model_id)
        fingerprint = capability_route_fingerprint(
            capability="text", instance=instance, route_identities={"local": route},
        )
        binding = text_dispatch_fingerprint(instance, route)
        assert fingerprint and binding
        CatalogRepository(session).upsert_capability_evidence(
            instance_id=instance.instance_id, capability="text", state="verified",
            route_fingerprint=fingerprint, source="test_fixture", revision=model.revision,
            checked_at=datetime.now(UTC) - timedelta(days=31 if case == "stale" else 0),
        )
        model.raw_json = {TEXT_PRICE_CNY: {
            "unit": CNY_TEXT_PRICE_UNIT, "source": "operator_text_price_cny",
            "revision": model.revision, "route_fingerprint": binding,
            "price_input": 2, "price_output": 8,
        }}
        limits = {"daily_cny": 0.001 if case == "limit" else 1, "monthly_cny": 10}
        if case == "mixed":
            limits["daily_usd"] = 1
        session.add(ServiceSetting(
            setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET, setting_kind="runtime",
            enabled=True, status="ready", config_json={"providers": {"local": limits}},
        ))
        if case == "revision":
            model.revision = "new"
        if case == "no_quote":
            model.raw_json = {}
        if case == "wrong_route":
            connection.base_url = "http://localhost:11435/v1"
        if case in {"chat_completions", "ollama_chat"}:
            instance.endpoint_variant = case
        if case == "usd":
            limits.clear()
            limits.update(daily_usd=1, monthly_usd=10)
        if case == "free":
            model.raw_json = {TEXT_PRICE_CNY: {**model.raw_json[TEXT_PRICE_CNY],
                                               "price_input": 0, "price_output": 0}}
        session.commit()



@pytest.mark.parametrize("case", [
    "usage", "missing", "timeout", "limit", "stale", "vision", "mixed", "revision",
    "no_quote", "wrong_route", "chat_completions", "ollama_chat", "usd", "adapter",
    "free", "length",
    "mismatch", "incomplete",
])
def test_verified_responses_model_test_cny(tmp_path: Path, monkeypatch: Any, case: str) -> None:
    database_url, client, requests = setup_model(tmp_path, monkeypatch)
    configure_trial(database_url, case)

    class Adapter:
        def __init__(self, row: ProviderConnection) -> None:
            self.provider_id = "local"
            self.provider_connection_id = "other" if case == "adapter" else row.connection_id
            self.connection_route = provider_connection_route(row)
            self.base_url = row.base_url

        def execute(self, request: Any) -> ProviderExecutionResult:
            assert get_engine(database_url).pool.checkedout() == 0
            with get_session(database_url) as reader:
                assert [c.status for c in reader.scalars(select(ProviderBudgetClaim))] == [
                    "claimed", "claimed",
                ]
            requests.append(request)
            if case == "timeout":
                raise ProviderExecutionError("provider.timeout", "offline timeout")
            usage = None
            if case in {"usage", "free", "mismatch"}:
                usage = NormalizedProviderUsage(12, 8, 12, 0, 0)
            if case == "incomplete":
                usage = NormalizedProviderUsage(12, 8, 1, 0, 0)
            return ProviderExecutionResult(
                output={"output_text": "" if case == "length" else "ok",
                        "reported_model_id": "other" if case == "mismatch" else "model"},
                latency_ms=1, finish_reason="length" if case == "length" else "stop",
                tokens_in=12, tokens_out=8, cost=0,
                reported_usage=usage,
            )

    monkeypatch.setattr(
        model_tests, "build_provider_adapter_from_connection", lambda _, c: Adapter(c),
    )
    response = post(client, capability="vision" if case == "vision" else "text")
    with get_session(database_url) as session:
        for table in (RunRecord, UsageMeterEvent, CreditLedgerEntry):
            assert session.scalar(select(table)) is None
        claims = session.scalars(select(ProviderBudgetClaim)).all()
        counters = session.scalars(select(ProviderBudgetCounter)).all()
        if case not in {"usage", "missing", "timeout", "free", "length", "mismatch", "incomplete"}:
            assert not requests and not claims and not counters
            if case == "limit":
                assert response.json()["error_code"] == "provider.budget_exceeded"
                assert response.status_code == 502
            else:
                assert response.status_code == 409, response.text
            return

        failed = case in {"timeout", "mismatch"}
        assert response.status_code == (502 if failed else 200), response.text
        if case == "mismatch":
            assert response.json()["error_code"] == "model_test.model_mismatch"
        if case == "timeout":
            assert response.json()["error_code"] == "provider.timeout"
        if case == "length":
            assert response.json()["data"]["finish_reason"] == "length"
        (request,) = requests
        assert request.endpoint_variant == "responses" and request.skip_legacy_text_cost
        assert request.input_payload["max_output_tokens"] == 2048
        assert request.policy["allow_fallback"] is False
        assert (request.price_input, request.price_output, request.price_cache_read,
                request.price_cache_write) == (None,) * 4
        assert sorted(row.period_kind for row in claims) == ["day", "month"]
        assert sorted(row.period_kind for row in counters) == ["day", "month"]
        expected = 0.000088 if case == "usage" else None  # (12 * 2 + 8 * 8) / 1M
        if case == "free":
            expected = 0.0
        for claim in claims:
            counter = next(row for row in counters if row.scope_key == claim.scope_key)
            assert claim.unit == counter.unit == "CNY" and claim.status == "reconciled"
            if case == "free":
                assert claim.reserved_cost == 0
            else:
                assert claim.reserved_cost >= 0.016384  # 2048 output tokens alone
            assert claim.actual_cost == expected
            assert counter.reserved_cost == (claim.reserved_cost if expected is None else expected)


@pytest.mark.parametrize("case", ["usage", "usd", "no_quote"])
def test_text_probe_requires_native_pricing_even_without_guard(
    tmp_path: Path, monkeypatch: Any, case: str,
) -> None:
    database_url, client, requests = setup_model(tmp_path, monkeypatch)
    configure_trial(database_url, case)
    with get_session(database_url) as session:
        connection = session.get_one(ProviderConnection, "local")
        adapter = model_tests.build_provider_adapter_from_connection(
            client.app.state.services.settings, connection,
        )
        assert adapter is not None

    def execute(request: Any) -> ProviderExecutionResult:
        requests.append(request)
        return ProviderExecutionResult(
            output={"reported_model_id": "model", "output_text": (
                '{"status":"ready"}' if "response_format" in request.input_payload else "READY"
            )},
            latency_ms=1, tokens_in=12, tokens_out=8, cost=0, finish_reason="stop",
            reported_usage=NormalizedProviderUsage(12, 8, 12, 0, 0),
        )

    monkeypatch.setattr(adapter, "execute", execute)
    result = probe_text_model(
        provider=adapter, run_id="capability_probe_local", site_id="admin-capability-probe",
        model_id="local/model", instance_id="local-instance", endpoint_variant="responses",
        trace_id="trace-probe", budget_database_url=database_url,
    )
    with get_session(database_url) as session:
        claims = session.scalars(select(ProviderBudgetClaim)).all()
        counters = session.scalars(select(ProviderBudgetCounter)).all()
        if case != "usage":
            assert result.error_code == "provider.budget_configuration_missing"
            assert not requests and not claims and not counters
            return
        assert result.state == "verified", result
        assert len(requests) == 2 and all(r.skip_legacy_text_cost for r in requests)
        assert sorted(c.period_kind for c in claims) == ["day", "day", "month", "month"]
        assert all(c.unit == "CNY" and c.status == "reconciled" and c.actual_cost == 0.000088
                   for c in claims)
        assert len(counters) == 2 and all(c.unit == "CNY" for c in counters)


@pytest.mark.parametrize("endpoint", ["chat_completions", "ollama_chat", "responses"])
def test_model_test_never_guesses_between_instances(
    tmp_path: Path, monkeypatch: Any, endpoint: str,
) -> None:
    database_url, client, requests = setup_model(tmp_path, monkeypatch)
    configure_trial(database_url)
    with get_session(database_url) as session:
        session.add(CatalogInstance(
            instance_id="other", provider_id="local", model_id="local/model",
            endpoint_variant=endpoint, region="local", is_default=True,
        ))
        session.commit()
    response = post(client)
    assert response.status_code == 409
    assert response.json()["error_code"] == "model_test.catalog_unconfirmed"
    assert not requests
    with get_session(database_url) as session:
        assert session.scalar(select(ProviderBudgetClaim)) is None


def test_vision_never_fetches_remote_images(tmp_path: Path, monkeypatch: Any) -> None:
    _, client, requests = setup_model(tmp_path, monkeypatch)
    response = post(client, "invalid-image", capability="vision", image_data_url="http://internal/")
    assert response.status_code == 422
    assert not requests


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
    database_url, client, requests = setup_model(tmp_path, monkeypatch)
    configure_trial(database_url)
    url = "/internal/service/admin/provider-connections/local/model-tests"
    assert client.post(url, json={"model_id": "model", "prompt": "hello"}).status_code == 401
    assert post(client, prompt="  ").status_code == 422
    assert post(client, capability="embedding").status_code == 422

    def denied(*_: Any, **__: Any) -> None:
        raise ProviderExecutionError("provider.budget_exceeded", "secret upstream request")

    monkeypatch.setattr(ProviderBudgetService, "claim_native_text", denied)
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


def test_unrelated_native_budget_cannot_authorize_legacy_model_test(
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
    assert response.status_code == 409, response.text
    assert not requests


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
