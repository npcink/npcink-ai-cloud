from uuid import uuid4

import httpx
import pytest

from app.api.admin_cli_auth import ADMIN_CLI_TOKEN_PREFIX
from app.core.db import get_session
from app.core.models import (
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderConnection,
    ReplayReceipt,
    RunRecord,
    ServiceAuditEvent,
    ServiceSetting,
    SiteKnowledgeChunk,
)
from app.core.secrets import encrypt_provider_connection_secret
from app.domain.site_knowledge.delivery_settings import delivery_profile
from app.domain.site_knowledge.native_media import NEW_MEDIA_POLICY, PREFIX
from tests.api.test_native_media_runtime import _customer_media
from tests.api.test_site_knowledge_runtime import _build_client
from tests.conftest import TEST_INTERNAL_AUTH_TOKEN, build_internal_headers
from tests.domain.test_native_media import INDEX, seed_media

PATH = "/internal/admin/v1/site-knowledge-vector-profile/credential-probe"


@pytest.fixture
def rotated(tmp_path, monkeypatch):
    url, settings, _, client = _build_client(
        tmp_path,
        settings_overrides={
            "internal_auth_token": TEST_INTERNAL_AUTH_TOKEN,
        },
    )
    sent, options = seed_media(url, settings, monkeypatch)
    _customer_media((client, url, sent, options), search=False, deployment="development",
                    legacy=True)
    settings.allow_dev_admin_internal_token_fallback = False
    with get_session(url) as db:
        conn = db.get_one(ProviderConnection, "sf")
        conn.secret_ciphertext = encrypt_provider_connection_secret(
            "new-fixture", settings=settings
        )
        db.commit()
    policy = delivery_profile(settings)["media"]
    assert policy["blocked"] == "account_changed"
    payload = dict(revision=policy["revision"], confirmed=True, kind="text", max_cost_cny=0.023)
    return client, settings, payload, sent, options


def post(client, payload, key="one-probe"):
    return client.post(PATH, json=payload, headers=build_internal_headers(idempotency_key=key))


def test_rotation_probe_pair_is_metered_without_binding_or_indexing(rotated):
    client, settings, payload, sent, options = rotated
    with get_session(settings.database_url) as db:
        before = [db.get_one(ServiceSetting, key).config_json for key in (INDEX, NEW_MEDIA_POLICY)]
    for kind, cost, cap in [("text", 0.0000126, 0.023), ("image", 0.0001926, 0.059)]:
        body = dict(payload, kind=kind, max_cost_cny=cap)
        response = post(client, body, kind)
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["ok"] and data["dimensions"] == 4096
        assert data["text_tokens"] == 18 and data["image_tokens"] == (100 if kind == "image" else 0)
        assert data["actual_cny"] == cost and data["reserved_cny"] <= cap
        assert data["reserved_cny"] == (0.0229376 if kind == "text" else 0.0589824)
        assert post(client, body, kind).status_code == 409
        with get_session(settings.database_url) as db:
            claims = db.query(ProviderBudgetClaim).filter_by(run_id=data["run_id"]).all()
            assert {c.period_kind for c in claims} == {"day", "month"}
            assert all(c.actual_cost == cost and c.index_site_id is None for c in claims)
            event = db.get_one(ServiceAuditEvent, data["audit_id"])
            assert event.outcome == "succeeded" and event.payload_json["run_id"] == data["run_id"]
            assert "fixture" not in str(event.payload_json) + response.text
            assert "base64" not in str(event.payload_json) + response.text
    assert len(sent) == 2 and sent[0] == PREFIX + "A blue square."
    assert sent[1]["image"].startswith("data:image/jpeg;base64,")
    assert not options["flat"].calls
    with get_session(settings.database_url) as db:
        assert not db.query(RunRecord).count() and not db.query(SiteKnowledgeChunk).count()
        assert before == [
            db.get_one(ServiceSetting, k).config_json for k in (INDEX, NEW_MEDIA_POLICY)
        ]
    assert delivery_profile(settings)["media"]["blocked"] == "account_changed"


def test_refusal_precedes_reservation_and_dispatch(rotated):
    client, settings, payload, sent, _ = rotated
    assert client.post(PATH, json=payload).status_code in (401, 403)
    assert post(client, payload, "").status_code != 200
    headers = build_internal_headers(idempotency_key="readonly")
    headers["Authorization"] = "Bearer " + ADMIN_CLI_TOKEN_PREFIX + "fixture"
    assert client.post(PATH, json=payload, headers=headers).status_code == 403
    for change in [
        dict(text="private"),
        dict(kind="other"),
        dict(confirmed=1),
        dict(max_cost_cny=0.1),
        dict(image_price=0),
    ]:
        assert post(client, {**payload, **change}, uuid4().hex).status_code == 422
    for change in [
        dict(confirmed=False),
        dict(revision="0" * 64),
        dict(max_cost_cny=0.001),
        dict(kind="image"),
    ]:
        assert post(client, {**payload, **change}, uuid4().hex).status_code == 409
    settings.commercial_emergency_stop = True
    assert post(client, payload).status_code == 409
    assert not sent
    with get_session(settings.database_url) as db:
        assert not db.query(ProviderBudgetClaim).count()
        assert not db.query(ProviderBudgetCounter).count()


@pytest.mark.parametrize("fault", ["401", "unexpected", "bad_vector", "stale"])
def test_failed_probe_never_replays_or_certifies(rotated, fault):
    client, settings, payload, sent, options = rotated
    if fault == "401":
        options["response"] = lambda: httpx.Response(401, text="never-return-this")
    elif fault == "unexpected":

        def fail():
            raise RuntimeError("never-return-this")

        options["response"] = fail
    elif fault == "bad_vector":
        options["dim"] = 16
    else:

        def rotate():
            with get_session(settings.database_url) as db:
                db.get_one(ProviderConnection, "sf").secret_ciphertext = "rotated-again"
                db.commit()
            from app.domain.site_knowledge.vector_profile_contract import VL_MODEL

            return httpx.Response(
                200,
                json={
                    "model": VL_MODEL,
                    "usage": {"prompt_tokens": 18, "total_tokens": 18},
                    "data": [{"index": 0, "embedding": [1] * 4096}],
                },
            )

        options["response"] = rotate
    response = post(client, payload)
    data = response.json()["data"]
    assert not data["ok"] and "never-return-this" not in response.text
    assert (
        data["error_code"]
        == {
            "401": "provider.auth_invalid",
            "unexpected": "delivery.probe_failed",
            "bad_vector": "provider.output_contract_invalid",
            "stale": "delivery.probe_stale",
        }[fault]
    )
    assert post(client, payload).status_code == 409 and len(sent) == 1
    with get_session(settings.database_url) as db:
        assert db.get_one(ServiceAuditEvent, data["audit_id"]).outcome == "error"
        claims = db.query(ProviderBudgetClaim).filter_by(run_id=data["run_id"]).all()
        assert len(claims) == 2 and all(c.status == "reconciled" for c in claims)
        unknown = fault in {"401", "unexpected"}
        assert all(c.actual_cost == (None if unknown else 0.0000126) for c in claims)
        expected = 0.0229376 if unknown else 0.0000126
        assert all(c.reserved_cost == expected for c in db.query(ProviderBudgetCounter))


def test_budget_replay_outlives_http_receipt(rotated):
    client, settings, payload, sent, _ = rotated
    assert post(client, payload).json()["data"]["ok"]
    with get_session(settings.database_url) as db:
        db.query(ReplayReceipt).filter_by(replay_key="one-probe").delete()
        db.commit()
    replay = post(client, dict(payload, kind="image", max_cost_cny=0.06))
    assert replay.status_code == 409
    assert replay.json()["error_code"] == "provider.budget_dispatch_replayed"
    assert len(sent) == 1


@pytest.mark.parametrize("fault", [
    "budget", "disabled", "no_rotation", "repriced", "fallback", "other_source",
])
def test_probe_requires_current_rotation_and_budget(rotated, fault):
    client, settings, payload, sent, _ = rotated
    with get_session(settings.database_url) as db:
        policy = db.get_one(ServiceSetting, NEW_MEDIA_POLICY)
        if fault == "budget":
            budget = db.get_one(ServiceSetting, "provider_account_spend_budget")
            budget.config_json = {
                "providers": {"siliconflow": {"daily_cny": 0.01, "monthly_cny": 5}}
            }
        if fault == "disabled":
            policy.enabled = False
        if fault == "no_rotation":
            from app.domain.site_knowledge.article_embedding import account_revision

            current = account_revision(db.get_one(ProviderConnection, "sf"))
            policy.config_json = dict(policy.config_json, account_revision=current)
        if fault == "other_source":
            policy.config_json = dict(policy.config_json, account_revision="source:v1:" + "0" * 64)
        if fault == "repriced":
            policy.config_json = dict(policy.config_json, query_price=0.5)
        if fault == "fallback":
            settings.allow_dev_admin_internal_token_fallback = True
        db.commit()
    if fault != "repriced":
        payload["revision"] = delivery_profile(settings)["media"]["revision"]
    result = post(client, payload)
    assert result.status_code == 409 and not sent
    if fault == "budget":
        assert result.json()["error_code"] == "provider.budget_exceeded"
    with get_session(settings.database_url) as db:
        assert not db.query(ProviderBudgetClaim).count()
