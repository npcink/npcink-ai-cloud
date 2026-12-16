from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.adapters.providers.openai import OpenAIProviderAdapter
from app.adapters.providers.route_identity import provider_connection_route
from app.core.db import get_session
from app.core.models import (
    CatalogInstance,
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
from app.domain.catalog.pricing import CNY_TEXT_PRICE_UNIT, TEXT_PRICE_CNY
from app.domain.commercial.mixins import _runtime_mixin
from app.domain.hosted_model_defaults import TEXT_AI_PROFILE_ID
from app.domain.model_capabilities.evidence import text_dispatch_fingerprint
from app.domain.routing.models import FROZEN_TEXT_ROUTES
from app.domain.routing.service import RoutingService
from app.domain.runtime.provider_budget import SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET
from app.workers.runtime_queue import _build_runtime_service
from tests.api.test_article_review_runtime import review_payload
from tests.api.test_wordpress_ai_connector_runtime import (
    WP_AI_CONNECTOR_CLASSIFICATION_PROFILE_ID,
    WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID,
    _build_client,
    _editorial_notes_payload,
    _execute,
    _get_result,
    _payload,
    _resolve,
)
from tests.conftest import (
    TEST_INTERNAL_AUTH_TOKEN,
    build_internal_headers,
    seed_text_pricing,
    seed_verified_text_model_evidence,
)
from tests.domain.test_article_review_contract import finding
from tests.domain.test_native_text_pricing import QUOTE
from tests.domain.test_provider_budget_postgres import disposable_pg as disposable_pg
from tests.domain.test_provider_budget_postgres import disposable_pg_schema as disposable_pg_schema

PRIMARY = "openai-wp-ai-connector-test"
MODEL = "gpt-wp-ai-connector-test"
BACKUP_MODEL = "gpt-wp-ai-connector-fallback-test"
BACKUP = "zz-openai-wp-ai-connector-fallback-test"


@pytest.mark.parametrize("scenario", [
    "stable", "label-price-rotation", "host-reverified", "model-removed", "warm-stale",
    "warm-disabled", "credential-removed", "protocol-changed", "duplicate-late",
    "bad-endpoint", "bad-model", "bad-instance", "empty-model", "duplicate-inline",
    "stable-inline", "drift-inline", "withdrawn-inline",
    "ordered", "reversed", "no-order", "no-quote", "no-snapshot", "no-cny-limits",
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
        if scenario != "warm-stale":
            seed_text_pricing(session, (PRIMARY, BACKUP))
        if scenario == "duplicate-inline":
            duplicate(session, row)
        session.commit()
    worker = _build_runtime_service(services.settings, services.runtime_queue) if scenario in {
        "warm-stale", "warm-disabled", "credential-removed",
    } else None
    if scenario == "warm-stale":
        with get_session(database_url) as session:
            session.get_one(ProviderConnection, "openai").base_url = "https://a.invalid/v1"
            seed_text_pricing(session, (PRIMARY, BACKUP))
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
    if scenario in {"duplicate-inline", "withdrawn-inline", "drift-inline"}:
        drift = scenario == "drift-inline"
        assert response.status_code == (503 if drift else 400)
        assert response.json()["error_code"] == ("routing.text_route_changed" if drift else "routing.no_candidates")
        assert not sent
        with get_session(database_url) as session:
            assert not list(session.scalars(select(ProviderBudgetClaim)))
            assert not list(session.scalars(select(ProviderCallRecord)))
            assert not list(session.scalars(select(RunRecord)))
            assert not list(session.scalars(select(CreditLedgerEntry)))
        return
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert FROZEN_TEXT_ROUTES not in response.text
    if not scenario.endswith("-inline"):
        assert data["status"] == "queued" and not sent
    with get_session(database_url) as session:
        saved = session.get_one(RunRecord, data["run_id"]).policy_json
        credits_before_worker = set(session.scalars(select(CreditLedgerEntry.ledger_entry_id)))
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
        elif scenario == "no-cny-limits":
            setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
            setting.config_json = {"providers": {"openai": {"daily_usd": 1, "monthly_usd": 1}}}
        elif scenario in {"no-quote", "no-snapshot"}:
            run = session.get_one(RunRecord, data["run_id"])
            if scenario == "no-quote":
                run.policy_json = {**saved, "routing_candidates": [
                    {k: v for k, v in candidate.items() if k != TEXT_PRICE_CNY}
                    for candidate in saved["routing_candidates"]
                ]}
            else:
                run.policy_json = {k: v for k, v in saved.items() if k not in {
                    "routing_candidates", FROZEN_TEXT_ROUTES,
                }}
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
        if accepted:
            assert run.error_code is None
        elif scenario in {"no-quote", "no-snapshot", "no-cny-limits"}:
            assert run.error_code == "runtime.execute_failed"
            assert all(event.meter_key == "runs" for event in session.scalars(select(UsageMeterEvent)))
            assert set(session.scalars(select(CreditLedgerEntry.ledger_entry_id))) == credits_before_worker
        else:
            assert run.error_code == "routing.text_route_changed"
        assert len(list(session.scalars(select(ProviderBudgetClaim)))) == (2 if accepted else 0)
        assert len(list(session.scalars(select(ProviderCallRecord)))) == (1 if accepted else 0)


def _shared_text_request(use: str) -> tuple[dict, str, str]:
    if use == "short":
        return _payload(), WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID, "Fixture answer"
    if use == "classification":
        return _editorial_notes_payload(), WP_AI_CONNECTOR_CLASSIFICATION_PROFILE_ID, '{"suggestions":[]}'
    if use == "review":
        payload = review_payload()
        return payload, payload["profile_id"], json.dumps({"findings": [finding()]})
    payload = {
        "site_id": "site_alpha", "ability_family": "text", "profile_id": TEXT_AI_PROFILE_ID,
        "execution_kind": "text", "retry_max": 0, "policy": {"allow_fallback": False},
    }
    if use == "smart-ask":
        payload.update(
            ability_name="npcink-toolbox/ai-content-support",
            contract_version="hosted_ai_content_support.v1", data_classification="pii",
            storage_mode="no_store", retention_ttl=0, timeout_seconds=15,
            input={"messages": [
                {"role": "system", "content": "Give a short answer."},
                {"role": "user", "content": "What can WordPress draft?"},
            ], "params": {"temperature": 0, "max_tokens": 600}},
        )
    else:
        payload.update(
            ability_name="npcink-abilities-toolkit/content-support", contract_version="v1",
            channel="openapi", storage_mode="result_only", retention_ttl=86400,
            input={"messages": [{"role": "user", "content": "Summarize this draft."}]},
        )
    return payload, TEXT_AI_PROFILE_ID, "Fixture answer"


@pytest.mark.parametrize("use,mode,case", [
    pytest.param("short", mode, case, id=f"short-{mode}-{case}")
    for mode in ("inline", "queue")
    for case in ("valid", "valid-postgres", "unpriced", "unpriced-backup", "bad-backup", "usd-limits", "connection-limits")
] + [
    pytest.param(use, mode, case, id=f"{use}-{mode}-{case}")
    for use in ("ordinary", "smart-ask", "classification", "review")
    for mode in (("inline",) if use == "review" else ("inline", "queue"))
    for case in ("valid", "unpriced", "usd-limits")
] + [
    pytest.param(use, "queue", "quote-lost", id=f"{use}-queue-quote-lost")
    for use in ("ordinary", "smart-ask", "classification")
] + [
    pytest.param("smart-ask", "queue", "valid-postgres", id="smart-ask-queue-valid-postgres"),
    pytest.param("ordinary", "inline", "unpriced-legacy", id="ordinary-unpriced-with-legacy-limits"),
])
def test_native_text_static_preflight_before_commercial_acceptance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest, use: str, mode: str, case: str,
) -> None:
    pg_url = request.getfixturevalue("disposable_pg") if case == "valid-postgres" else None
    url, client, _ = _build_client(tmp_path, qualify_text=False, database_url=pg_url)
    services = client.app.state.services
    services.providers.clear()
    controlled_write = case in {"valid", "valid-postgres", "quote-lost"}
    payload, profile_id, output = _shared_text_request(use)
    sent: list[str] = []
    monkeypatch.setattr(_runtime_mixin, "resolve_accounting_fx_rate", lambda *a, **k: pytest.fail("entered legacy FX"))

    def reply(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "fixture.invalid" and request.method == "POST"
        if use in {"smart-ask", "review"}:
            wire = json.loads(request.content)
            assert wire["max_output_tokens"] == (600 if use == "smart-ask" else 2400)
            assert "max_tokens" not in wire
        sent.append(request.url.path)
        with get_session(url) as check:
            pairs = list(check.scalars(select(ProviderBudgetClaim)))
            assert len(pairs) == 2 and {(c.unit, c.status) for c in pairs} == {("CNY", "claimed")}
        return httpx.Response(200, json={
            "status": "completed", "output_text": output,
            "usage": {"input_tokens": 1000, "output_tokens": 100, "input_tokens_details": {"cached_tokens": 500}},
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
        has_backup = case in {"unpriced-backup", "bad-backup"}
        binding.candidate_instance_ids = [PRIMARY, BACKUP] if has_backup else [PRIMARY]
        if has_backup:
            profile = session.get_one(RoutingProfile, binding.profile_id)
            profile.default_policy_json = {**profile.default_policy_json, "allow_fallback": True}
        limits = {"daily_cny": 1, "monthly_cny": 1}
        if not controlled_write:
            route = provider_connection_route(connection)
            for model_id, instance_id in ((MODEL, PRIMARY), (BACKUP_MODEL, BACKUP)):
                model = session.get_one(CatalogModel, model_id)
                instance = session.get_one(CatalogInstance, instance_id)
                quote = {**QUOTE, "route_fingerprint": text_dispatch_fingerprint(instance, route)}
                if case not in {"unpriced", "unpriced-legacy"} and not (model_id == BACKUP_MODEL and case == "unpriced-backup"):
                    model.raw_json = {**model.raw_json, TEXT_PRICE_CNY: None if (
                        model_id == BACKUP_MODEL and case == "bad-backup"
                    ) else quote}
            providers = {"openai": limits}
            if case in {"unpriced-legacy", "usd-limits"}:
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

    def publish_price(*, name: str, price_input: float) -> str:
        with get_session(url) as session:
            connection = session.get_one(ProviderConnection, "openai")
            model = session.get_one(CatalogModel, MODEL)
            current = {"expected_connection_updated_at": connection.updated_at.isoformat(),
                       "expected_model_revision": model.revision}
        result = client.put(
            "/internal/service/admin/provider-connections/openai/text-price",
            headers=build_internal_headers(idempotency_key=name), json={
                **current, "model_id": MODEL, "instance_id": PRIMARY, "endpoint_variant": "responses",
                "unit": CNY_TEXT_PRICE_UNIT, "price_input": price_input, "price_output": 8, "price_cache_read": 0.04,
            },
        )
        assert result.status_code == 200, result.text
        return result.json()["data"]["revision"]

    price_revision = None
    if controlled_write:
        monkeypatch.setattr(services.settings, "internal_auth_token", TEST_INTERNAL_AUTH_TOKEN)
        saved = client.patch(
            "/internal/service/admin/service-settings/provider-account-spend-budget",
            headers=build_internal_headers(idempotency_key="published-budget"),
            json={"expected_revision": None, "providers": [{"provider_id": "openai", **limits}]},
        )
        assert saved.status_code == 200, saved.text
        price_revision = publish_price(name="published-price", price_input=2)
        assert not sent
    if mode == "queue":
        payload.update(execution_pattern="whole_run_offload", task_backend={
            "enabled": True, "mode": "queue", "callback_mode": "polling_preferred",
            "polling_interval_sec": 1,
        })
    response = _execute(client, payload, idempotency_key="cny-preflight")
    if not controlled_write:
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
    assert response.json()["data"]["profile_id"] == profile_id
    if mode == "queue":
        assert response.json()["data"]["status"] == "queued" and not sent
        assert publish_price(name="changed-after-queue", price_input=99) != price_revision
        if case == "quote-lost":
            with get_session(url) as session:
                run = session.get_one(RunRecord, run_id)
                candidate, = run.policy_json["routing_candidates"]
                run.policy_json = {**run.policy_json, "routing_candidates": [
                    {k: v for k, v in candidate.items() if k != TEXT_PRICE_CNY},
                ]}
                session.commit()
        worker = _build_runtime_service(services.settings, services.runtime_queue)
        worker.process_queued_runs(max_runs=1, timeout_seconds=0)
    repeat = _execute(client, payload, idempotency_key="cny-preflight", trace_id="tracewpainative-replay0000000001")
    assert repeat.status_code == 200 and repeat.json()["data"]["run_id"] == run_id
    assert repeat.json()["data"]["idempotent_replay"] is True
    if case == "quote-lost":
        with get_session(url) as session:
            run = session.get_one(RunRecord, run_id)
            assert (run.status, run.error_code) == ("failed", "runtime.execute_failed")
            assert not list(session.scalars(select(ProviderBudgetClaim)))
            assert not list(session.scalars(select(ProviderCallRecord)))
            assert all(event.meter_key == "runs" for event in session.scalars(select(UsageMeterEvent)))
        assert not sent
        return
    retained = _get_result(client, run_id)
    assert retained.status_code == 200, retained.text
    call, = retained.json()["data"]["provider_calls"]
    assert "cost" not in call and call["provider_cost_cny"] == {
        "amount": 0.00182, "status": "complete", "known_count": 1, "unknown_count": 0,
        "legacy_missing_snapshot_count": 0,
    }
    with get_session(url) as session:
        run = session.get_one(RunRecord, run_id)
        assert run.status == "succeeded"
        assert run.policy_json["routing_candidates"][0][TEXT_PRICE_CNY]["revision"] == price_revision
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2 and {(c.unit, c.status, c.actual_cost) for c in claims} == {("CNY", "reconciled", 0.00182)}
        assert len(list(session.scalars(select(ProviderCallRecord)))) == 1
        payments = list(session.scalars(select(UsageMeterEvent).where(
            UsageMeterEvent.meter_key.in_(["cost", "cost_cny"]),
        )))
        assert [(row.meter_key, row.quantity, row.currency) for row in payments] == [
            ("cost_cny", 0.00182, "CNY"),
        ]
        assert sent == ["/v1/responses"]
