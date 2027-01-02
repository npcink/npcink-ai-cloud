import json
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.adapters.providers.base import ProviderCatalogSnapshot
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.adapters.providers.registry import build_enabled_connection_provider_adapters
from app.adapters.providers.route_identity import provider_connection_route
from app.core.db import get_session
from app.core.models import (
    CatalogInstance,
    CatalogModel,
    CatalogRevision,
    ProviderBudgetClaim,
    ProviderCallRecord,
    ProviderConnection,
    RoutingBinding,
    ServiceSetting,
    Site,
)
from app.domain.catalog.pricing import CNY_TEXT_PRICE_UNIT, TEXT_PRICE_CNY
from app.domain.catalog.service import CatalogService
from app.domain.hosted_model_defaults import TEXT_RUNTIME_PROFILE_ID
from app.domain.model_capabilities.evidence import text_dispatch_fingerprint
from app.domain.runtime.provider_budget import SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET
from app.domain.wordpress_ai_connector.routing_profiles import (
    TEXT_MODEL_SOURCE_PROFILE_ID,
)
from tests.api.service_routes_test_support import _build_client, _runtime_service_settings
from tests.api.test_wordpress_ai_connector_runtime import CONNECTOR_SITE_URL, _execute, _payload
from tests.conftest import (
    build_internal_headers,
    seed_site_auth,
    seed_verified_text_model_evidence,
)

CONNECTIONS = "/internal/admin/v1/provider-connections"
RUNTIME_PROFILES = "/internal/admin/v1/runtime-profiles"
SHORT_TEXT = TEXT_MODEL_SOURCE_PROFILE_ID


@pytest.fixture
def upstream(monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, list[str]], list[tuple[str, str]]]:
    accounts = {"fixture-key-a": ["alpha", "beta", "zeta"], "fixture-key-b": ["beta"]}
    calls: list[tuple[str, str]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        key = request.headers["authorization"].removeprefix("Bearer ")
        available = accounts[key]
        if request.url.path.endswith("/models"):
            calls.append((key, "catalog"))
            return httpx.Response(200, json={"data": [
                {"id": model_id, "tier": "balanced"} for model_id in available
            ]})
        payload = json.loads(request.content)
        model = payload["model"]
        calls.append((key, model))
        assert model in available
        assert request.url.path.endswith("/responses")
        assert request.method == "POST" and "input" in payload and "messages" not in payload
        return httpx.Response(200, json={
            "model": model, "status": "completed",
            "output_text": ('{"title":"Reviewable WordPress AI"}'
                            if "text" in payload else "fixture response"),
            "usage": {"input_tokens": 12, "output_tokens": 8, "total_tokens": 20},
        })

    def client(adapter: OpenAIProviderAdapter) -> httpx.Client:
        return httpx.Client(
            base_url=adapter.base_url, headers=adapter._build_http_headers(),
            transport=httpx.MockTransport(handle),
        )

    monkeypatch.setattr(OpenAIProviderAdapter, "_build_catalog_client", client)
    monkeypatch.setattr(OpenAIProviderAdapter, "_build_client", lambda self, *_: client(self))
    return accounts, calls


def supplier(connection_id: str = "first-gateway", **overrides: object) -> dict:
    return {
        "connection_id": connection_id, "provider_id": "deepseek",
        "provider_type": "openai_compatible", "kind": "openai_compatible",
        "base_url": (
            "https://dashscope.aliyuncs.com/compatible-mode/v1"
            if overrides.get("provider_id") == "qwen" else "https://api.deepseek.com/v1"
        ), "enabled": True,
        "capability_ids": ["text_generation"], "credential": "fixture-key-a",
        "config": {"model_ids": ["zeta"]}, **overrides,
    }


def mutate(
    client: TestClient, method: str, suffix: str, token: str, body: dict | None = None,
) -> httpx.Response:
    return client.request(
        method, CONNECTIONS + suffix, headers=build_internal_headers(idempotency_key=token),
        json=body,
    )


def test_provider_id_collision_does_not_overwrite_existing_connection(
    tmp_path: Path, upstream: tuple[dict[str, list[str]], list[tuple[str, str]]],
) -> None:
    _, client = _build_client(tmp_path, providers={})
    assert mutate(client, "POST", "", "first", supplier()).is_success
    second = supplier("second-gateway", credential="fixture-key-b", config={"model_ids": ["beta"]})
    for mode in ({}, {"source_role": "diagnostic_source"}):
        conflict = mutate(client, "POST", "", f"second-{len(mode)}", {**second, **mode})
        assert conflict.status_code == 409
        assert conflict.json()["error_code"] == "provider_connection.provider_id_conflict"
        assert conflict.json()["data"] == {"conflicting_connection_id": "first-gateway"}
    assert upstream[1] == [("fixture-key-a", "catalog")]
    assert mutate(client, "POST", "", "disabled", {**second, "enabled": False}).is_success
    assert mutate(client, "PATCH", "/second-gateway", "enable-duplicate", second).status_code == 409
    assert mutate(client, "POST", "", "another-provider", {
        **second, "connection_id": "other-gateway", "provider_id": "qwen",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    }).is_success


def seed_responses_trial(db: str, catalog_id: str, *, missing: str = "") -> None:
    """Bind synthetic evidence and pricing to the actual saved account and catalog instance."""
    with get_session(db) as session:
        connection = session.get_one(ProviderConnection, "first-gateway")
        model = session.get_one(CatalogModel, catalog_id)
        instance = session.scalars(select(CatalogInstance).where(
            CatalogInstance.model_id == catalog_id,
            CatalogInstance.provider_id == model.provider_id,
        )).one()
        assert instance.endpoint_variant == "responses"
        instance.capability_tags = ["text"]
        binding = text_dispatch_fingerprint(instance, provider_connection_route(connection))
        assert binding and model.revision
        if missing != "quote":
            model.raw_json = {**(model.raw_json or {}), TEXT_PRICE_CNY: {
                "unit": CNY_TEXT_PRICE_UNIT, "source": "operator_text_price_cny",
                "revision": model.revision, "route_fingerprint": binding,
                "price_input": 2, "price_output": 8,
            }}
        if missing != "budget":
            session.add(ServiceSetting(
                setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET, setting_kind="runtime",
                enabled=True, status="ready", config_json={"providers": {
                    model.provider_id: {"daily_cny": 1, "monthly_cny": 10},
                }},
            ))
        session.commit()
    if missing != "evidence":
        seed_verified_text_model_evidence(db)
    if missing in {"chat_completions", "ollama_chat"}:
        with get_session(db) as session:
            row = session.scalars(select(CatalogInstance).where(
                CatalogInstance.model_id == catalog_id,
            )).one()
            row.endpoint_variant = missing
            session.commit()


@pytest.mark.parametrize(
    "missing", ["chat_completions", "ollama_chat", "evidence", "quote", "budget"],
)
def test_model_trial_requires_verified_priced_responses_and_budget(
    tmp_path: Path, upstream: tuple[dict[str, list[str]], list[tuple[str, str]]], missing: str,
) -> None:
    db, client = _build_client(tmp_path, providers={})
    assert mutate(client, "POST", "", "create", supplier()).is_success
    assert mutate(client, "POST", "/first-gateway/test", "sync", {"sync_catalog": True}).is_success
    seed_responses_trial(db, "deepseek/zeta", missing=missing)
    upstream[1].clear()
    rejected = mutate(client, "POST", "/first-gateway/model-tests", f"missing-{missing}", {
        "model_id": "zeta", "prompt": "fixture title",
    })
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["error_code"] == "model_test.native_pricing_unavailable"
    assert upstream[1] == []
    with get_session(db) as session:
        assert session.scalar(select(ProviderBudgetClaim)) is None


@pytest.mark.parametrize(("provider_id", "prefix", "upstream_id", "catalog_id"), [
    ("qwen", None, "Qwen/Max", "qwen/Qwen/Max"),
    ("deepseek", " /local/ ", "Vendor/Max", "local/Vendor/Max"),
    ("deepseek", "", "Vendor/Max", "Vendor/Max"),
    ("qwen", "", "Vendor/Max", "Vendor/Max"),
    ("qwen", "local", "qwen/max", "local/qwen/max"),
])
def test_saved_model_id_round_trips_from_account_to_request(
    tmp_path: Path, upstream: tuple[dict[str, list[str]], list[tuple[str, str]]],
    provider_id: str, prefix: str | None, upstream_id: str, catalog_id: str,
) -> None:
    accounts, calls = upstream
    accounts["fixture-key-a"] = [upstream_id]
    db, client = _build_client(tmp_path, providers={})
    config: dict = {"model_ids": [upstream_id]}
    if prefix is not None:
        config["model_namespace_prefix"] = prefix
    body = supplier(provider_id=provider_id, config=config)
    preview = mutate(client, "POST", "/preview-catalog", "preview", body)
    assert preview.json()["data"]["model_ids"] == [catalog_id]
    assert mutate(client, "POST", "", "save", body).is_success
    assert mutate(client, "POST", "/first-gateway/test", "sync", {"sync_catalog": True}).is_success
    with get_session(db) as session:
        assert list(session.scalars(select(CatalogModel.model_id).where(
            CatalogModel.provider_id == provider_id,
        ))) == [catalog_id]
    seed_responses_trial(db, catalog_id)
    calls.clear()
    for key, model_id in [("raw", upstream_id), ("catalog", catalog_id)]:
        result = mutate(client, "POST", "/first-gateway/model-tests", key, {
            "model_id": model_id, "prompt": "fixture title",
        })
        assert result.is_success, result.text
        data = result.json()["data"]
        assert data["model_id"] == data["requested_model_id"] == catalog_id
        assert data["reported_model_id"] == upstream_id
        assert data["output_text"] == "fixture response"
    assert calls == [("fixture-key-a", upstream_id)] * 2


def test_repeated_namespace_cannot_alias_a_different_account_model(
    tmp_path: Path, upstream: tuple[dict[str, list[str]], list[tuple[str, str]]],
) -> None:
    _, client = _build_client(tmp_path, providers={})
    body = supplier(config={"model_ids": ["deepseek/deepseek/zeta"]})
    result = mutate(client, "POST", "", "bad-id", body)
    assert result.status_code == 400
    assert result.json()["error_code"] == "provider_connection.account_model_required"


def test_replacement_key_proves_retained_models_before_switching_accounts(
    tmp_path: Path, upstream: tuple[dict[str, list[str]], list[tuple[str, str]]],
) -> None:
    accounts, calls = upstream
    db, client = _build_client(tmp_path, providers={})
    assert mutate(client, "POST", "", "create", supplier()).is_success
    assert mutate(client, "POST", "/first-gateway/test", "sync", {"sync_catalog": True}).is_success
    with get_session(db) as session:
        original = session.get(ProviderConnection, "first-gateway")
        assert original is not None
        original_ciphertext = original.secret_ciphertext
    replacement = supplier(credential="fixture-key-b")
    rejected = mutate(client, "PATCH", "/first-gateway", "replace-bad", replacement)
    assert rejected.status_code == 400
    assert rejected.json()["error_code"] == "provider_connection.rotation_models_unavailable"
    assert rejected.json()["data"] == {"missing_model_ids": ["zeta"], "missing_model_count": 1}
    assert "fixture-key-b" not in rejected.text
    with get_session(db) as session:
        unchanged = session.get(ProviderConnection, "first-gateway")
        assert unchanged is not None and unchanged.secret_ciphertext == original_ciphertext
    seed_responses_trial(db, "deepseek/zeta")
    calls.clear()
    exact_test = mutate(client, "POST", "/first-gateway/model-tests", "still-old", {
        "model_id": "zeta", "prompt": "fixture title",
    })
    assert exact_test.is_success, exact_test.text
    assert exact_test.json()["data"]["output_text"] == "fixture response"
    assert calls == [("fixture-key-a", "zeta")]
    accounts["fixture-key-b"] = ["zeta"]
    assert mutate(client, "PATCH", "/first-gateway", "replace-good", replacement).is_success
    assert calls[-1] == ("fixture-key-b", "catalog")
    calls.clear()
    seed_verified_text_model_evidence(db)
    clear = supplier(credential="")
    unverified_addition = {**clear, "config": {"model_ids": ["zeta", "alpha"]}}
    rejected = mutate(client, "PATCH", "/first-gateway", "clear-add", unverified_addition)
    assert rejected.json()["error_code"] == "provider_connection.preview_credential_required"

    rejected = mutate(client, "PATCH", "/first-gateway", "clear-key", clear)
    assert rejected.status_code == 409
    assert rejected.json()["error_code"] == "provider_connection.last_runtime_candidate"
    interrupted = [SHORT_TEXT]
    assert rejected.json()["data"] == {"interrupted_profile_ids": interrupted}
    with get_session(db) as session:
        connection = session.get(ProviderConnection, "first-gateway")
        assert connection is not None and connection.secret_ciphertext

    confirmed = {**clear, "confirm_interrupted_profile_ids": interrupted}
    cleared = mutate(client, "PATCH", "/first-gateway", "clear-confirmed", confirmed)
    assert cleared.is_success, cleared.text
    with get_session(db) as session:
        connection = session.get(ProviderConnection, "first-gateway")
        assert connection is not None and not connection.secret_ciphertext
    assert calls == []


def test_title_dispatch_matches_enabled_model_after_catalog_sync(
    tmp_path: Path, upstream: tuple[dict[str, list[str]], list[tuple[str, str]]],
) -> None:
    db, client = _build_client(tmp_path, providers={})
    seed_site_auth(db, site_id="site_alpha", scopes=["runtime:execute", "runtime:read"])
    with get_session(db) as session:
        site = session.get(Site, "site_alpha")
        assert site is not None
        site.site_url = CONNECTOR_SITE_URL
        session.commit()
    preview = mutate(client, "POST", "/preview-catalog", "preview", supplier())
    assert {row["model_id"] for row in preview.json()["data"]["models"]} == {
        "deepseek/alpha", "deepseek/beta", "deepseek/zeta",
    }
    assert mutate(client, "POST", "", "enable-zeta", supplier()).is_success
    sync = mutate(client, "POST", "/first-gateway/test", "sync", {"sync_catalog": True})
    assert sync.json()["data"]["status"] == "ready"
    projection = client.get(RUNTIME_PROFILES, headers=build_internal_headers()).json()["data"]
    instances = projection["available_instances"]["text"]
    assert [row["model_id"] for row in instances] == ["deepseek/zeta"]
    profile = next(row for row in projection["profiles"] if row["profile_id"] == SHORT_TEXT)
    assert profile["candidate_instance_ids"] == []
    assert profile["configured_candidate_instance_ids"] == [instances[0]["instance_id"]]
    seed_verified_text_model_evidence(db)
    projection = client.get(RUNTIME_PROFILES, headers=build_internal_headers()).json()["data"]
    profile = next(row for row in projection["profiles"] if row["profile_id"] == SHORT_TEXT)
    assert profile["candidate_instance_ids"] == [instances[0]["instance_id"]]

    configured = client.patch(
        "/internal/admin/v1/service-settings/provider-account-spend-budget",
        headers=build_internal_headers(idempotency_key="title-cny-budget"),
        json={"expected_revision": None, "providers": [{
            "provider_id": "deepseek", "daily_cny": 1, "monthly_cny": 10,
        }]},
    )
    assert configured.is_success, configured.text
    with get_session(db) as session:
        connection = session.get_one(ProviderConnection, "first-gateway")
        instance = session.get_one(CatalogInstance, instances[0]["instance_id"])
        model = session.get_one(CatalogModel, instance.model_id)
        quote = {
            "model_id": instance.model_id, "instance_id": instance.instance_id,
            "endpoint_variant": instance.endpoint_variant, "unit": CNY_TEXT_PRICE_UNIT,
            "price_input": 2, "price_output": 8,
            "expected_connection_updated_at": connection.updated_at.isoformat(),
            "expected_model_revision": model.revision,
        }
    priced = mutate(client, "PUT", "/first-gateway/text-price", "title-cny-price", quote)
    assert priced.is_success, priced.text

    def assert_title_run(idempotency_key: str) -> str:
        response = _execute(
            client, _payload(), idempotency_key=idempotency_key, trace_id=uuid4().hex,
        )
        assert response.is_success, response.text
        run = response.json()["data"]
        assert run["status"] == "succeeded"
        assert run["profile_id"] == TEXT_RUNTIME_PROFILE_ID
        assert run["model_id"] == "deepseek/zeta"
        assert run["fallback_used"] is False
        assert upstream[1][-1] == ("fixture-key-a", "zeta")
        with get_session(db) as session:
            calls = list(session.scalars(
                select(ProviderCallRecord).where(ProviderCallRecord.run_id == run["run_id"])
            ))
            assert [(call.provider_id, call.model_id, call.instance_id) for call in calls] == [(
                "deepseek", "deepseek/zeta", instances[0]["instance_id"],
            )]
        return run["run_id"]

    first_run_id = assert_title_run("title-before-key-replacement")
    rejected = mutate(client, "PATCH", "/first-gateway", "replace-incompatible-key", supplier(
        credential="fixture-key-b",
    ))
    assert rejected.status_code == 400
    assert rejected.json()["error_code"] == "provider_connection.rotation_models_unavailable"
    assert upstream[1][-1] == ("fixture-key-b", "catalog")
    assert assert_title_run("title-after-key-replacement") != first_run_id

    with get_session(db) as session:
        # A catalog refresh must not replace even an explicitly empty Admin chain.
        binding = session.get(RoutingBinding, SHORT_TEXT)
        assert binding is not None
        binding.candidate_instance_ids = []
        binding.revision = "runtime-profiles-admin-test-preserve"
        session.commit()
    refreshed = mutate(client, "POST", "/first-gateway/test", "resync", {"sync_catalog": True})
    assert (
        refreshed.status_code == 409
        and refreshed.json()["error_code"] == "catalog.cost_evidence_protected"
    )
    with get_session(db) as session:
        binding = session.get(RoutingBinding, SHORT_TEXT)
        assert binding is not None and binding.candidate_instance_ids == []
        assert binding.revision == "runtime-profiles-admin-test-preserve"


@pytest.mark.parametrize("declaration", [
    {"endpoint_variant": "responses"},
    {"endpoint_variant": "chat_completions", "source": "ops", "revision": "v1"},
    {"endpoint_variant": "ollama_chat", "source": "ops", "revision": "v1"},
    {"endpoint_variant": "unsupported", "source": "ops", "revision": "v1"},
])
def test_invalid_endpoint_rejected_before_fetch(
    tmp_path: Path, upstream: tuple[dict[str, list[str]], list[tuple[str, str]]], declaration: dict,
) -> None:
    _, client = _build_client(tmp_path, providers={})
    response = mutate(client, "POST", "", "invalid-protocol", supplier(config={
        "model_ids": ["zeta"], "model_metadata_overrides": {"zeta": declaration},
    }))
    assert response.status_code == 400
    assert response.json()["error_code"] == "provider_connection.endpoint_variant_invalid"
    assert not upstream[1]


def test_empty_connection_catalog_cannot_be_filled_from_saved_selection(
    tmp_path: Path, upstream: tuple[dict[str, list[str]], list[tuple[str, str]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db, client = _build_client(tmp_path, providers={})
    assert mutate(client, "POST", "", "new", supplier()).is_success
    service = CatalogService(db, providers={})
    before = service.get_revision()
    empty = ProviderCatalogSnapshot("deepseek", "Fixture", "openai", [])
    monkeypatch.setattr(OpenAIProviderAdapter, "fetch_catalog", lambda self: empty)
    result = mutate(client, "POST", "/first-gateway/test", "empty", {"sync_catalog": True}).json()
    assert result["error_code"] == "provider_connection.catalog_empty"
    assert result["data"]["stage"] == "catalog_fetch"
    assert service.get_revision() == before


@pytest.mark.parametrize("source", ["provider_connection_test", "provider_refresh"])
def test_partial_catalog_preserves_exact_route_without_promoting_missing_model(
    tmp_path: Path, source: str, upstream: tuple[dict[str, list[str]], list[tuple[str, str]]],
) -> None:
    db, client = _build_client(tmp_path, providers={})
    assert mutate(client, "POST", "", "new", supplier()).is_success
    settings = _runtime_service_settings(db)
    service = CatalogService(db, build_enabled_connection_provider_adapters(settings), settings)
    for n, models in enumerate((["alpha", "zeta"], ["alpha"], ["alpha"], ["alpha", "zeta"])):
        upstream[0]["fixture-key-a"] = models
        upstream[1].clear()
        if source == "provider_refresh":
            revision = service.refresh_catalog(["deepseek"])["revision"]
        else:
            result = mutate(
                client, "POST", "/first-gateway/test", f"sync-{n}", {"sync_catalog": True},
            )
            catalog = result.json()["data"]["catalog"]
            assert catalog["upstream_model_count"] == len(models)
            assert catalog["model_count"] == catalog["sync"]["model_count"] == 2
            revision = catalog["sync"]["revision"]
        assert upstream[1] == [("fixture-key-a", "catalog")]
        with get_session(db) as session:
            record = session.scalar(select(CatalogRevision).filter_by(revision=revision))
            assert record is not None and record.source == source
            if source == "provider_refresh":
                assert record.provider_id is None and record.notes == "providers=deepseek"
            else:
                assert record.provider_id == "deepseek"
                assert record.notes == "connection=first-gateway"
            model = session.get(CatalogModel, "deepseek/zeta")
            assert model is not None and model.status == "available"
            instance = session.get(CatalogInstance, "deepseek-global-deepseek-zeta")
            assert instance is not None and instance.endpoint_variant == "responses"
            if "zeta" not in models:
                assert instance.health_status == "unknown" and not instance.is_default
                assert not model.fallback_candidate
                assert "balanced" not in instance.capability_tags
                assert model.raw_json["text_endpoint_source"] == "stored"
            else:
                assert instance.is_default and "balanced" in instance.capability_tags



def test_partial_catalog_does_not_turn_a_declared_embedding_into_text(
    tmp_path: Path, upstream: tuple[dict[str, list[str]], list[tuple[str, str]]],
) -> None:
    db, client = _build_client(tmp_path, providers={})
    body = supplier(config={
        "model_ids": ["zeta", "deepseek/zeta"],
        "model_metadata_overrides": {"zeta": {
            "feature": "embedding", "source": "operator", "revision": "v1",
        }},
    })
    assert mutate(client, "POST", "", "save-vector", body).is_success
    for n, listed in enumerate((["alpha", "zeta"], ["alpha"], ["alpha", "zeta"])):
        upstream[0]["fixture-key-a"] = listed
        result = mutate(
            client, "POST", "/first-gateway/test", f"sync-vector-{n}", {"sync_catalog": True},
        )
        assert result.json()["data"]["catalog"]["model_count"] == 2
        with get_session(db) as session:
            model = session.get(CatalogModel, "deepseek/zeta")
            assert model is not None and model.feature == "embedding"
            instance = session.scalar(select(CatalogInstance).where(
                CatalogInstance.model_id == model.model_id,
            ))
            assert instance is not None and instance.endpoint_variant == "embeddings"
            assert session.get(RoutingBinding, "text.balanced") is None
            for profile in ["embed.default", SHORT_TEXT]:
                binding = session.get(RoutingBinding, profile)
                assert binding is not None
                assert (instance.instance_id in binding.candidate_instance_ids) == (
                    profile == "embed.default" and "zeta" in listed
                )
