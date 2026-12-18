from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from app.adapters.providers.base import (
    ProviderExecutionResult,
)
from app.adapters.providers.siliconflow import SiliconFlowProviderAdapter
from app.core.db import get_session
from app.core.models import (
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderConnection,
    ServiceAuditEvent,
    ServiceSetting,
)
from app.domain.catalog.pricing import TEXT_PRICE_CNY
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
)
from app.domain.site_knowledge import vector_profile as vector_profile_module
from app.domain.site_knowledge.vector_profile import SiteKnowledgeVectorProfileAdminService
from app.domain.site_knowledge.vector_profile_contract import (
    SITE_KNOWLEDGE_VECTOR_CONNECTION_ID,
    SITE_KNOWLEDGE_VECTOR_DIMENSIONS,
    SITE_KNOWLEDGE_VECTOR_MODEL_ID,
    SITE_KNOWLEDGE_VECTOR_PROVIDER_ID,
    SITE_KNOWLEDGE_VECTOR_STORE_COLLECTION,
    SITE_KNOWLEDGE_VECTOR_STORE_CONNECTION_ID,
)
from tests.api.service_routes_test_support import (
    _build_client,
)
from tests.conftest import (
    build_internal_headers,
)


def test_admin_site_knowledge_vector_profile_verifies_before_saving(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url, client = _build_client(tmp_path)
    monkeypatch.setattr(
        vector_profile_module,
        "execute_probe",
        lambda _adapter, _request, *, budget_database_url: ProviderExecutionResult(
            output={
                "embedding": [0.01] * SITE_KNOWLEDGE_VECTOR_DIMENSIONS,
                "model_id": SITE_KNOWLEDGE_VECTOR_MODEL_ID,
                "reported_model_id": SITE_KNOWLEDGE_VECTOR_MODEL_ID,
            },
            latency_ms=19,
            tokens_in=8,
            tokens_out=0,
            cost=0.0,
        ),
    )

    initial = client.get(
        "/internal/service/admin/site-knowledge-vector-profile",
        headers=build_internal_headers(),
    )
    assert initial.status_code == 200, initial.text
    assert initial.json()["data"]["status"] == "not_configured"

    forged = client.put(
        "/internal/service/admin/site-knowledge-vector-profile",
        headers=build_internal_headers(idempotency_key="site-knowledge-vector-profile-forged"),
        json={
            "credential": "siliconflow-secret",
            "model_id": "text-embedding-3-small",
            "dimensions": 1536,
        },
    )
    assert forged.status_code == 422, forged.text
    with get_session(database_url) as session:
        assert session.get(ProviderConnection, SITE_KNOWLEDGE_VECTOR_CONNECTION_ID) is None

    response = client.put(
        "/internal/service/admin/site-knowledge-vector-profile",
        headers=build_internal_headers(idempotency_key="site-knowledge-vector-profile-save"),
        json={"credential": "siliconflow-secret"},
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "ready"
    assert data["model_id"] == SITE_KNOWLEDGE_VECTOR_MODEL_ID
    assert data["dimensions"] == SITE_KNOWLEDGE_VECTOR_DIMENSIONS
    assert data["provider"]["verified"] is True
    assert data["receipt"]["event_kind"] == ("site_knowledge_vector_profile.save_and_verify")
    assert "siliconflow-secret" not in json.dumps(data)

    with get_session(database_url) as session:
        connection = session.get(ProviderConnection, SITE_KNOWLEDGE_VECTOR_CONNECTION_ID)
        assert connection is not None
        assert connection.status == "ready"
        assert connection.secret_ciphertext != "siliconflow-secret"
        audit = session.scalar(
            select(ServiceAuditEvent).where(
                ServiceAuditEvent.event_kind == "site_knowledge_vector_profile.save_and_verify"
            )
        )
        assert audit is not None
        assert "siliconflow-secret" not in json.dumps(audit.payload_json)


def test_admin_site_knowledge_vector_store_verifies_before_saving(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url, client = _build_client(tmp_path)
    monkeypatch.setattr(
        vector_profile_module,
        "ZillizCloudSiteKnowledgeBackend",
        lambda _settings: object(),
    )

    forged = client.put(
        "/internal/service/admin/site-knowledge-vector-profile/vector-store",
        headers=build_internal_headers(idempotency_key="site-knowledge-vector-store-forged"),
        json={
            "endpoint": "https://cluster.example.zillizcloud.com",
            "token": "zilliz-secret",
            "collection": "caller_owned_collection",
        },
    )
    assert forged.status_code == 422, forged.text
    with get_session(database_url) as session:
        assert session.get(ProviderConnection, SITE_KNOWLEDGE_VECTOR_STORE_CONNECTION_ID) is None

    response = client.put(
        "/internal/service/admin/site-knowledge-vector-profile/vector-store",
        headers=build_internal_headers(idempotency_key="site-knowledge-vector-store-save"),
        json={
            "endpoint": "https://cluster.example.zillizcloud.com/",
            "token": "zilliz-secret",
        },
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["vector_store"]["verified"] is True
    assert data["vector_store"]["collection"] == SITE_KNOWLEDGE_VECTOR_STORE_COLLECTION
    assert data["vector_store"]["endpoint"] == ("https://cluster.example.zillizcloud.com")
    assert data["receipt"]["event_kind"] == (
        "site_knowledge_vector_profile.vector_store.save_and_verify"
    )
    assert "zilliz-secret" not in json.dumps(data)

    with get_session(database_url) as session:
        connection = session.get(
            ProviderConnection,
            SITE_KNOWLEDGE_VECTOR_STORE_CONNECTION_ID,
        )
        assert connection is not None
        assert connection.status == "ready"
        assert connection.secret_ciphertext != "zilliz-secret"
        audit = session.scalar(
            select(ServiceAuditEvent).where(
                ServiceAuditEvent.event_kind
                == "site_knowledge_vector_profile.vector_store.save_and_verify"
            )
        )
        assert audit is not None
        assert "zilliz-secret" not in json.dumps(audit.payload_json)


_VECTOR_SLOT_CASES = [
    pytest.param(SITE_KNOWLEDGE_VECTOR_CONNECTION_ID, "", "_probe_embedding", id="embedding"),
    pytest.param(
        SITE_KNOWLEDGE_VECTOR_STORE_CONNECTION_ID,
        "/vector-store",
        "_probe_vector_store",
        id="vector-store",
    ),
]
_VECTOR_PROFILE_ROUTE = "/internal/service/admin/site-knowledge-vector-profile"


def _seed_vector_slot(database_url, connection_id, *, config=None, metadata=None):
    with get_session(database_url) as session:
        session.add(
            ProviderConnection(
                connection_id=connection_id,
                provider_type="openai_compatible",
                display_name="Prior occupant",
                enabled=True,
                base_url="https://prior.example.zillizcloud.com",
                config_json={"provider_id": "previous", **(config or {})},
                metadata_json={"prior_note": "retain", **(metadata or {})},
                secret_ciphertext="fixture-ciphertext-not-a-real-secret",
                status="ready",
                source_role="execution_source",
            )
        )
        session.commit()


def _vector_slot_snapshot(database_url, connection_id):
    with get_session(database_url) as session:
        row = session.get_one(ProviderConnection, connection_id)
        return {key: getattr(row, key) for key in ProviderConnection.__table__.columns.keys()}


@pytest.mark.parametrize(("connection_id", "suffix", "probe_name"), _VECTOR_SLOT_CASES)
@pytest.mark.parametrize(
    ("column", "fields"),
    [
        ("config", {"spend_budget": {"daily_usd": 1, "monthly_usd": 7}}),
        ("metadata", {"spend_budget": {"daily_cny": 1, "monthly_cny": 7}}),
        ("config", {"spend_budget": None}),
        ("metadata", {"spend_budget": ["malformed"]}),
        ("config", {"model_metadata_overrides": {"model": {TEXT_PRICE_CNY: None}}}),
        ("metadata", {"model_metadata_overrides": {"model": {TEXT_PRICE_CNY: {"unit": "bad"}}}}),
    ],
)
def test_vector_put_refuses_cost_evidence_before_decryption_or_probe(
    tmp_path,
    monkeypatch,
    connection_id,
    suffix,
    probe_name,
    column,
    fields,
):
    database_url, client = _build_client(tmp_path)
    _seed_vector_slot(database_url, connection_id, **{column: fields})
    before = _vector_slot_snapshot(database_url, connection_id)

    def forbidden(*args):
        pytest.fail("protected fixed slot must not decrypt or probe")

    monkeypatch.setattr(SiteKnowledgeVectorProfileAdminService, "_decrypt_credential", forbidden)
    monkeypatch.setattr(SiteKnowledgeVectorProfileAdminService, probe_name, forbidden)
    path = _VECTOR_PROFILE_ROUTE + suffix
    assert client.put(path, json={}).status_code == 401
    response = client.put(
        path,
        headers=build_internal_headers(idempotency_key="protect-cost"),
        json={},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error_code"] == "site_knowledge_vector_profile.cost_evidence_protected"
    assert before["secret_ciphertext"] not in response.text
    assert _vector_slot_snapshot(database_url, connection_id) == before
    with get_session(database_url) as session:
        assert session.scalar(select(ProviderBudgetClaim.claim_id).limit(1)) is None
        assert session.scalar(select(ProviderBudgetCounter.scope_key).limit(1)) is None


@pytest.mark.parametrize(("connection_id", "suffix", "probe_name"), _VECTOR_SLOT_CASES)
@pytest.mark.parametrize("existing_row", [False, True])
def test_vector_put_rechecks_evidence_added_while_probe_was_running(
    tmp_path,
    monkeypatch,
    connection_id,
    suffix,
    probe_name,
    existing_row,
):
    database_url, client = _build_client(tmp_path)
    if existing_row:
        _seed_vector_slot(database_url, connection_id)
    competing_snapshot = []

    def probe(_service, *_credentials):
        evidence = {"spend_budget": {"daily_usd": 1, "monthly_usd": 7}}
        if existing_row:
            with get_session(database_url) as session:
                row = session.get_one(ProviderConnection, connection_id)
                row.metadata_json = {**row.metadata_json, **evidence}
                session.commit()
        else:
            _seed_vector_slot(database_url, connection_id, metadata=evidence)
        competing_snapshot.append(_vector_slot_snapshot(database_url, connection_id))
        return {"status": "ready"}

    monkeypatch.setattr(SiteKnowledgeVectorProfileAdminService, probe_name, probe)
    payload = (
        {"endpoint": "https://cluster.example.zillizcloud.com", "token": "new-fixture"}
        if suffix
        else {"credential": "new-fixture"}
    )
    response = client.put(
        _VECTOR_PROFILE_ROUTE + suffix,
        headers=build_internal_headers(idempotency_key="cost-during-probe"),
        json=payload,
    )
    assert response.status_code == 409, response.text
    assert response.json()["error_code"] == "site_knowledge_vector_profile.cost_evidence_protected"
    assert "new-fixture" not in response.text
    assert competing_snapshot == [_vector_slot_snapshot(database_url, connection_id)]


@pytest.mark.parametrize("limits", [
    None,
    {"daily_usd": 1, "monthly_usd": 7},
    {"daily_cny": 1, "monthly_cny": 7},
])
def test_embedding_verification_rejects_non_native_probe_before_dispatch_or_save(
    tmp_path, monkeypatch, limits,
):
    database_url, client = _build_client(tmp_path)

    def unexpected_dispatch(*_args, **_kwargs):
        pytest.fail("unpriced embedding probe reached the adapter")

    monkeypatch.setattr(SiliconFlowProviderAdapter, "execute", unexpected_dispatch)
    if limits is not None:
        with get_session(database_url) as session:
            session.add(ServiceSetting(
                setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                setting_kind="runtime", enabled=True, status="ready",
                config_json={"providers": {SITE_KNOWLEDGE_VECTOR_PROVIDER_ID: limits}},
            ))
            session.commit()

    def verify(key):
        return client.put(
            _VECTOR_PROFILE_ROUTE,
            headers=build_internal_headers(idempotency_key=f"vector-probe-{key}"),
            json={"credential": "probe-fixture-no-real-secret"},
        )

    for key in ("first", "second"):
        response = verify(key)
        assert response.status_code == 502, response.text
        assert response.json()["error_code"] == "provider.budget_configuration_missing"
        assert "probe-fixture-no-real-secret" not in response.text
    replay = verify("first")
    assert replay.status_code == 409, replay.text
    assert replay.json()["error_code"] == "auth.replay_blocked"
    with get_session(database_url) as session:
        assert session.get(ProviderConnection, SITE_KNOWLEDGE_VECTOR_CONNECTION_ID) is None
        assert session.scalar(select(ProviderBudgetClaim)) is None
        assert session.scalar(select(ProviderBudgetCounter)) is None


def test_admin_site_knowledge_vector_rebuild_uses_fixed_server_contract(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url, client = _build_client(tmp_path)
    result = {
        "status": "ready",
        "profile_id": "site-knowledge.zh.v1",
        "model_id": SITE_KNOWLEDGE_VECTOR_MODEL_ID,
        "dimensions": SITE_KNOWLEDGE_VECTOR_DIMENSIONS,
        "vector_store": {"provider_id": "zilliz"},
        "validation": {
            "index": {"status": "ready", "indexed_chunk_count": 1},
            "retrieval": {"status": "pending"},
        },
    }
    monkeypatch.setattr(
        SiteKnowledgeVectorProfileAdminService,
        "rebuild_index",
        lambda _service: result,
    )

    forged = client.post(
        "/internal/service/admin/site-knowledge-vector-profile/index-rebuilds",
        headers=build_internal_headers(idempotency_key="site-knowledge-index-forged"),
        json={
            "confirmation": "rebuild_site_knowledge_index",
            "dimensions": 1536,
            "collection": "caller_owned_collection",
        },
    )
    assert forged.status_code == 422, forged.text

    response = client.post(
        "/internal/service/admin/site-knowledge-vector-profile/index-rebuilds",
        headers=build_internal_headers(idempotency_key="site-knowledge-index-rebuild"),
        json={"confirmation": "rebuild_site_knowledge_index"},
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["validation"]["index"]["status"] == "ready"
    assert data["receipt"]["event_kind"] == ("site_knowledge_vector_profile.index.rebuild")
    with get_session(database_url) as session:
        audit = session.scalar(
            select(ServiceAuditEvent).where(
                ServiceAuditEvent.event_kind == "site_knowledge_vector_profile.index.rebuild"
            )
        )
        assert audit is not None
        assert audit.payload_json["direct_wordpress_write"] is False
