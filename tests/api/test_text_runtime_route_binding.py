from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.adapters.providers.openai import OpenAIProviderAdapter
from app.core.db import get_session
from app.core.models import (
    CatalogModel,
    CreditLedgerEntry,
    ProviderBudgetClaim,
    ProviderCallRecord,
    ProviderConnection,
    RoutingBinding,
    RoutingProfile,
    RunRecord,
    ServiceSetting,
    UsageMeterEvent,
)
from app.core.secrets import encrypt_provider_connection_secret
from app.domain.catalog.pricing import TEXT_PRICE_CNY
from app.domain.routing.models import FROZEN_TEXT_ROUTES
from app.domain.routing.service import RoutingService
from app.domain.runtime import service as outer_runtime
from app.domain.runtime.provider_budget import SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET
from app.workers.runtime_queue import _build_runtime_service
from tests.api.test_wordpress_ai_connector_runtime import (
    WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID,
    _build_client,
    _execute,
    _payload,
    _resolve,
)
from tests.conftest import seed_verified_text_model_evidence
from tests.domain.test_native_text_pricing import QUOTE

PRIMARY = "openai-wp-ai-connector-test"
MODEL = "gpt-wp-ai-connector-test"
BACKUP_MODEL = "gpt-wp-ai-connector-fallback-test"
BACKUP = "zz-openai-wp-ai-connector-fallback-test"


@pytest.mark.parametrize("scenario", [
    "stable", "label-price-rotation", "host-reverified", "model-removed", "warm-stale",
    "warm-disabled", "credential-removed", "protocol-changed", "duplicate-late",
    "bad-endpoint", "bad-model", "bad-instance", "empty-model", "duplicate-inline",
    "stable-inline", "drift-inline", "withdrawn-inline",
    "ordered", "reversed", "no-order",
])
def test_text_dispatch_requires_the_frozen_configured_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str,
) -> None:
    database_url, client, _ = _build_client(tmp_path, qualify_text=False)
    services = client.app.state.services
    services.providers.clear()  # Exercise the real connection registry, never fall back to a fake.
    sent: list[tuple[str, str, str]] = []
    two_slots = scenario in {"ordered", "reversed", "no-order"}
    candidate_order = [PRIMARY, BACKUP] if two_slots else [PRIMARY]

    def post(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        body = json.loads(request.content)
        sent.append((request.url.host, request.url.path, body["model"]))
        return httpx.Response(200, json={
            "status": "completed", "output_text": "Fixture answer", "usage": {
                "input_tokens": 11, "output_tokens": 7,
            },
        })

    real_init = OpenAIProviderAdapter.__init__

    def init(self, *args, **kwargs):
        real_init(self, *args, **{**kwargs, "transport": httpx.MockTransport(post)})

    monkeypatch.setattr(OpenAIProviderAdapter, "__init__", init)

    def duplicate(session, row):
        session.add(ProviderConnection(
            connection_id="zz-shadow", provider_type=row.provider_type, display_name="Shadow",
            base_url="https://b.invalid/v1", enabled=True, source_role="execution_source",
            config_json={**row.config_json, "model_ids": []},
            secret_ciphertext=row.secret_ciphertext,
        ))

    with get_session(database_url) as session:
        row = session.get_one(ProviderConnection, "openai")
        row.base_url = "https://b.invalid/v1" if scenario == "warm-stale" else "https://a.invalid/v1"
        row.secret_ciphertext = encrypt_provider_connection_secret(
            "mock-old", settings=services.settings,
        )
        binding = session.get_one(RoutingBinding, WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID)
        binding.candidate_instance_ids = candidate_order
        profile = session.get_one(RoutingProfile, binding.profile_id)
        profile.default_policy_json = {
            **profile.default_policy_json, "allow_fallback": True, "max_retries": 1,
        }
        session.add(ServiceSetting(
            setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET, setting_kind="runtime",
            enabled=True, status="ready", config_json={
                "providers": {"openai": {"daily_usd": 1, "monthly_usd": 1}},
            },
        ))
        if scenario == "duplicate-inline":
            duplicate(session, row)
        session.commit()
    worker = _build_runtime_service(services.settings, services.runtime_queue) if scenario in {
        "warm-stale", "warm-disabled", "credential-removed",
    } else None
    if scenario == "warm-stale":
        with get_session(database_url) as session:
            session.get_one(ProviderConnection, "openai").base_url = "https://a.invalid/v1"
            session.commit()
    seed_verified_text_model_evidence(database_url)
    payload = _payload()
    if not scenario.endswith("-inline"):
        payload.update(execution_pattern="whole_run_offload", task_backend={
            "enabled": True, "mode": "queue", "callback_mode": "polling_preferred",
            "polling_interval_sec": 1,
        })
    if scenario == "stable-inline":
        resolved = _resolve(client, payload, idempotency_key="resolve-private-route")
        assert resolved.status_code == 200, resolved.text
        assert FROZEN_TEXT_ROUTES not in resolved.text
    if scenario in {"drift-inline", "withdrawn-inline"}:
        resolve = RoutingService.resolve

        def resolve_across_config_change(self, **kwargs):
            if scenario == "withdrawn-inline":
                with get_session(database_url) as session:
                    session.get_one(ProviderConnection, "openai").enabled = False
                    session.commit()
                seed_verified_text_model_evidence(database_url)
                return resolve(self, **kwargs)
            resolution = resolve(self, **kwargs)
            with get_session(database_url) as session:
                session.get_one(ProviderConnection, "openai").base_url = "https://b.invalid/v1"
                session.commit()
            return resolution

        monkeypatch.setattr(RoutingService, "resolve", resolve_across_config_change)
    response = _execute(client, payload, idempotency_key="frozen-configured-text")
    if scenario in {"duplicate-inline", "withdrawn-inline"}:
        assert response.status_code == 400
        assert response.json()["error_code"] == "routing.no_candidates"
        assert not sent
        with get_session(database_url) as session:
            assert not list(session.scalars(select(ProviderBudgetClaim)))
            assert not list(session.scalars(select(ProviderCallRecord)))
        return
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert FROZEN_TEXT_ROUTES not in response.text
    if not scenario.endswith("-inline"):
        assert data["status"] == "queued" and not sent
    with get_session(database_url) as session:
        saved = session.get_one(RunRecord, data["run_id"]).policy_json
        assert set(saved[FROZEN_TEXT_ROUTES]) == set(candidate_order)
        row = session.get_one(ProviderConnection, "openai")
        if scenario == "label-price-rotation":
            row.display_name = "Renamed"
            row.config_json = {**row.config_json, "model_ids": [MODEL],
                               "model_metadata_overrides": {MODEL: {"price_input": 7}}}
            row.secret_ciphertext = encrypt_provider_connection_secret(
                "mock-new", settings=services.settings,
            )
        elif scenario == "host-reverified":
            row.base_url = "https://b.invalid/v1"
        elif scenario == "model-removed":
            row.config_json = {**row.config_json, "model_ids": []}
        elif scenario == "warm-disabled":
            row.enabled = False
        elif scenario == "credential-removed":
            row.secret_ciphertext = None
        elif scenario == "protocol-changed":
            row.config_json = {**row.config_json, "model_metadata_overrides": {MODEL: {
                "endpoint_variant": "chat_completions", "source": "fixture", "revision": "1",
            }}}
        elif scenario == "duplicate-late":
            duplicate(session, row)
        elif scenario in {"reversed", "no-order"}:
            run = session.get_one(RunRecord, data["run_id"])
            if scenario == "reversed":
                run.policy_json = {
                    **saved, "routing_candidates": list(reversed(saved["routing_candidates"])),
                }
            else:
                run.policy_json = {key: value for key, value in saved.items()
                                   if key != "routing_explainability"}
        elif scenario in {"bad-endpoint", "bad-model", "bad-instance", "empty-model"}:
            run = session.get_one(RunRecord, data["run_id"])
            field, value = {
                "bad-endpoint": ("endpoint_variant", ""), "bad-model": ("model_id", BACKUP_MODEL),
                "bad-instance": ("instance_id", "missing"), "empty-model": ("model_id", ""),
            }[scenario]
            candidate, = run.policy_json["routing_candidates"]
            run.policy_json = {
                **run.policy_json, "routing_candidates": [{**candidate, field: value}],
            }
        session.commit()
    if scenario == "host-reverified":
        seed_verified_text_model_evidence(database_url)
    if not scenario.endswith("-inline"):
        worker = worker or _build_runtime_service(services.settings, services.runtime_queue)
        worker.process_queued_runs(max_runs=1, timeout_seconds=0)
    accepted = scenario in {"stable", "stable-inline", "label-price-rotation", "ordered"}
    assert sent == ([("a.invalid", "/v1/responses", MODEL)] if accepted else [])
    with get_session(database_url) as session:
        run = session.get_one(RunRecord, data["run_id"])
        assert run.status == ("succeeded" if accepted else "failed")
        assert run.error_code == (None if accepted else "routing.text_route_changed")
        assert len(list(session.scalars(select(ProviderBudgetClaim)))) == (2 if accepted else 0)
        assert len(list(session.scalars(select(ProviderCallRecord)))) == (1 if accepted else 0)


@pytest.mark.parametrize("mode", ["inline", "queue"])
@pytest.mark.parametrize("case", ["closed", "valid", "bad-backup", "usd-limits", "connection-limits"])
def test_native_text_static_preflight_before_commercial_acceptance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, case: str,
) -> None:
    url, client, _ = _build_client(tmp_path, qualify_text=False)
    services = client.app.state.services
    services.providers.clear()
    if case != "closed":
        # Only the unconditional release boundary is replaced inside this test.
        monkeypatch.setattr(outer_runtime, "_require_native_text_released", lambda: None)
    sent: list[str] = []

    def reply(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "fixture.invalid" and request.method == "POST"
        sent.append(request.url.path)
        with get_session(url) as check:
            pairs = list(check.scalars(select(ProviderBudgetClaim)))
            assert len(pairs) == 2 and {(c.unit, c.status) for c in pairs} == {("CNY", "claimed")}
        return httpx.Response(200, json={
            "status": "completed", "output_text": "Fixture answer",
            "usage": {"input_tokens": 1000, "output_tokens": 100},
        })

    real_init = OpenAIProviderAdapter.__init__

    def init(self, *args, **kwargs):
        real_init(self, *args, **{**kwargs, "transport": httpx.MockTransport(reply)})

    monkeypatch.setattr(OpenAIProviderAdapter, "__init__", init)
    with get_session(url) as session:
        connection = session.get_one(ProviderConnection, "openai")
        connection.base_url = "https://fixture.invalid/v1"
        connection.secret_ciphertext = encrypt_provider_connection_secret(
            "fixture", settings=services.settings,
        )
        binding = session.get_one(RoutingBinding, WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID)
        binding.candidate_instance_ids = [PRIMARY, BACKUP] if case == "bad-backup" else [PRIMARY]
        if case == "bad-backup":
            profile = session.get_one(RoutingProfile, binding.profile_id)
            profile.default_policy_json = {**profile.default_policy_json, "allow_fallback": True}
        for model_id in (MODEL, BACKUP_MODEL):
            model = session.get_one(CatalogModel, model_id)
            quote = None if model_id == BACKUP_MODEL and case == "bad-backup" else QUOTE
            model.raw_json = {**model.raw_json, TEXT_PRICE_CNY: quote}
        limits = {"daily_cny": 1, "monthly_cny": 1}
        providers = {"openai": limits}
        if case == "usd-limits":
            providers = {"openai": {"daily_usd": 1, "monthly_usd": 1}}
        elif case == "connection-limits":
            connection.metadata_json = {**(connection.metadata_json or {}), "spend_budget": limits}
            providers = {}
        session.add(ServiceSetting(
            setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET, setting_kind="runtime",
            enabled=True, status="ready", config_json={"providers": providers},
        ))
        session.commit()
    seed_verified_text_model_evidence(url)
    payload = _payload()
    if mode == "queue":
        payload.update(execution_pattern="whole_run_offload", task_backend={
            "enabled": True, "mode": "queue", "callback_mode": "polling_preferred",
            "polling_interval_sec": 1,
        })
    response = _execute(client, payload, idempotency_key="cny-preflight")
    if case not in {"valid", "connection-limits"}:
        assert response.status_code == 503
        assert response.json()["error_code"] == "runtime.execute_failed"
        assert not sent
        with get_session(url) as session:
            for table in (RunRecord, ProviderBudgetClaim, ProviderCallRecord, UsageMeterEvent,
                          CreditLedgerEntry):
                assert not list(session.scalars(select(table)))
        return
    assert response.status_code == 200
    run_id = response.json()["data"]["run_id"]
    if mode == "queue":
        assert response.json()["data"]["status"] == "queued" and not sent
        worker = _build_runtime_service(services.settings, services.runtime_queue)
        worker.process_queued_runs(max_runs=1, timeout_seconds=0)
    with get_session(url) as session:
        assert session.get_one(RunRecord, run_id).status == "succeeded"
        payments = list(session.scalars(select(UsageMeterEvent).where(
            UsageMeterEvent.meter_key.in_(["cost", "cost_cny"]),
        )))
        assert [(row.meter_key, row.quantity, row.currency) for row in payments] == [
            ("cost_cny", 0.0028, "CNY"),
        ]
        assert sent == ["/v1/responses"]
