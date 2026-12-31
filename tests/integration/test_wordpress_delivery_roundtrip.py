"""Optional checkout-to-checkout test: real signed bytes, no edge or live services."""

import base64
import json
import os
import subprocess
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from app.adapters.providers.registry import resolve_execution_provider_adapters
from app.adapters.providers.siliconflow import SiliconFlowProviderAdapter
from app.adapters.queue.in_memory import InMemoryRuntimeQueue
from app.core.db import get_session
from app.core.models import (
    ProviderCallRecord,
    ProviderConnection,
    ServiceSetting,
    Site,
    SiteKnowledgeChunk,
)
from app.core.secrets import encrypt_provider_connection_secret
from app.domain.runtime.service import RuntimeService
from app.domain.site_knowledge import article_projection, media_projection
from app.domain.site_knowledge.article_embedding import reader_key
from app.domain.site_knowledge.native_media import media_index_id
from app.domain.site_knowledge.vector_profile_contract import VL_MODEL
from app.ops import native_zilliz as ops
from tests.api import test_portal_routes as portal
from tests.conftest import build_internal_headers
from tests.domain.media_projection_fake import Flat
from tests.domain.test_native_zilliz import TARGET, TOKENS, install_sdk
from tests.integration.test_connection_credit_lifecycle import register

PROFILE = "/internal/admin/v1/site-knowledge-vector-profile"


def setup_site(tmp_path, kind, environment, *, search=False):
    db, client = portal._build_client(
        tmp_path, settings_overrides={"artifact_store_root": str(tmp_path / "storage")}
    )
    account = register(client, "delivery@example.com")
    services = client.app.state.services
    services.runtime_queue = InMemoryRuntimeQueue()
    settings = services.settings
    settings.environment = environment
    settings.site_knowledge_vector_backend = "zilliz_cloud"
    if environment == "production":
        ops.stage(settings, **TARGET, **TOKENS)
        ops.activate(settings, **TARGET)
    settings.browser_origin_allowlist = "https://cloud.example.com"
    client.headers.update({"origin": "https://cloud.example.com"})
    with get_session(db) as session:
        session.add(
            ProviderConnection(
                connection_id="siliconflow",
                provider_type="siliconflow",
                display_name="fixture",
                enabled=True,
                status="ready",
                base_url="https://api.siliconflow.cn/v1",
                secret_ciphertext=encrypt_provider_connection_secret("fixture", settings=settings),
                config_json={
                    "kind": "siliconflow",
                    "provider_id": "siliconflow",
                    "capability_ids": ["embedding"],
                },
            )
        )
        session.add(
            ServiceSetting(
                setting_id="provider_account_spend_budget",
                setting_kind="runtime",
                enabled=True,
                status="ready",
                config_json={
                    "providers": {
                        "siliconflow": {"unit": "CNY", "daily_cny": 10, "monthly_cny": 50}
                    }
                },
            )
        )
        session.commit()
    view = client.get(PROFILE, headers=build_internal_headers()).json()["data"]["delivery"]
    saved = client.put(
        PROFILE + "/delivery",
        headers=build_internal_headers(idempotency_key=uuid4().hex),
        json=dict(
            kind=kind,
            enabled=True,
            confirmed=True,
            revision=view[kind]["revision"],
            text_price=1,
            evidence="1234",
            image_price=1 if kind == "media" else None,
        ),
    )
    assert saved.status_code == 200
    if search:
        policy = saved.json()["data"][kind]
        assert policy["search_managed"] and not policy["native_search"]
        grant = client.put(
            PROFILE + "/delivery", headers=build_internal_headers(idempotency_key=uuid4().hex),
            json=dict(kind=kind, operation="search", enabled=True, confirmed=True,
                      revision=policy["revision"]),
        )
        assert grant.status_code == 200 and grant.json()["data"][kind]["native_search"]
    _, connection = portal._connect_wordpress_addon(
        client,
        account_id=account,
        site_url="https://wordpress.example.test",
        site_name="Fixture",
        state="signed-test-state-0001",
        idempotency_key="signed-test-connect",
    )
    client.headers.clear()
    client.cookies.clear()
    site = connection["site_id"]
    index = media_index_id(site)
    if kind == "article":
        with get_session(db) as session:
            index = session.get(ServiceSetting, reader_key(site)).config_json["index"]
    return client, connection, index


def track_projection(monkeypatch, sdk, kind, index, environment):
    source, item = ("post", 42) if kind == "article" else ("media", 7)
    events = []
    media = Flat(index) if kind == "media" else None
    scope = f'site_id == "{index}"'
    target = f'{scope} and source_type == "{source}" and source_id == {item}'

    def check(client, collection):
        expected = (
            TOKENS[kind + "_token"] if environment == "production"
            else kind + "_runtime:" + "b" * 32
        )
        assert client.token == expected
        assert collection == ops.COLLECTIONS[kind]

    def query(self, *, collection_name, filter, output_fields, limit, consistency_level):
        check(self, collection_name)
        if media:
            return media.query(
                collection_name=collection_name,
                filter=filter,
                output_fields=output_fields,
                limit=limit,
                consistency_level=consistency_level,
            )
        assert filter == scope and output_fields == ["site_id"]
        assert limit == 1 and consistency_level == "Strong" and not events
        return []

    def upsert(self, *, collection_name, data):
        check(self, collection_name)
        (row,) = data
        assert (row["site_id"], row["source_type"], row["source_id"]) == (index, source, item)
        assert len(row["vector"]) == 4096
        if media:
            media.upsert(collection_name=collection_name, data=data)
        events.append("upsert")

    def delete(self, *, collection_name, filter):
        check(self, collection_name)
        if filter == target + " and chunk_index >= 1":
            assert events == ["upsert"]
            return
        assert filter == target
        if media:
            media.delete(collection_name=collection_name, filter=filter)
        events.append("withdraw")

    for method in (query, upsert, delete):
        monkeypatch.setattr(sdk, method.__name__, method, raising=False)
    return events


@pytest.mark.parametrize(
    ("kind", "environment"),
    [("article", "production"), ("media", "production"),
     ("media", "development"), ("article", "development")],
)
def test_signed_delivery_lost_reply_and_withdraw(tmp_path, monkeypatch, kind, environment):
    variable = (
        "NPCINK_TEST_DEV_ADDON_DIR" if environment == "development" else "NPCINK_TEST_ADDON_DIR"
    )
    addon = os.environ.get(variable)
    if not addon:
        pytest.skip(f"set {variable} to a trusted Addon checkout with PHP and GD")
    fixture = Path(addon).resolve() / "tests/fixtures/cloud-delivery.php"
    assert fixture.is_file()
    calls = []

    def respond(request):
        assert str(request.url) == "https://api.siliconflow.cn/v1/embeddings"
        payload = json.loads(request.content)
        assert payload["model"] == VL_MODEL
        assert isinstance(payload["input"], dict) == (kind == "media")
        calls.append(kind)
        usage = dict(prompt_tokens=18, completion_tokens=0, total_tokens=18)
        if kind == "media":
            usage.update(image_tokens=100, total_tokens=118)
        return httpx.Response(
            200,
            json={
                "model": VL_MODEL,
                "usage": usage,
                "data": [{"index": 0, "embedding": [1] * 4096}],
            },
        )

    original = SiliconFlowProviderAdapter.__init__

    def init(self, **kwargs):
        kwargs["transport"] = httpx.MockTransport(respond)
        original(self, **kwargs)

    monkeypatch.setattr(SiliconFlowProviderAdapter, "__init__", init)
    sdk, sdk_calls = install_sdk(monkeypatch)
    if environment == "development":
        mount = tmp_path / "mount"
        mount.write_text("b" * 32)
        projection = article_projection if kind == "article" else media_projection
        monkeypatch.setattr(projection, "SECRET", mount)
        monkeypatch.setattr(
            sdk, "describe_index",
            lambda self, **kwargs: dict(metric_type="COSINE", index_type="FLAT"),
        )
    client, connection, index = setup_site(tmp_path, kind, environment)
    key = connection["cloud_api_key"]
    events = track_projection(monkeypatch, sdk, kind, index, environment)
    services = client.app.state.services
    settings = services.settings
    worker = RuntimeService(
        settings.database_url,
        settings=settings,
        runtime_queue=services.runtime_queue,
        providers=resolve_execution_provider_adapters(settings),
    )
    writes = uploads = 0
    awaiting_worker = False
    recovered_by_key = False
    # PHP receives only the synthetic key and the real Cloud responses on stdin.
    with subprocess.Popen(
        ["php", str(fixture), kind, environment],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env={"PATH": os.environ["PATH"]},
    ) as peer:
        assert peer.stdin and peer.stdout
        peer.stdin.write(key + "\n")
        peer.stdin.flush()
        for line in peer.stdout:
            request = json.loads(line)
            path = request["path"]
            assert path in {"/v1/runtime/execute", "/v1/runtime/media/uploads"} or path.startswith(
                "/v1/runs/"
            )
            body = base64.b64decode(request["body"], validate=True)
            response = client.request(
                request["method"], path, headers=request["headers"], content=body
            )
            assert response.status_code == 200
            uploads += int(path.endswith("/uploads"))
            if awaiting_worker:
                # The first wake-up sees the original queued run, not a second POST.
                assert path.startswith("/v1/runs/by-idempotency/")
                assert response.json()["data"]["status"] == "queued" and not calls
                assert worker.process_next_queued_run(timeout_seconds=0)["status"] == "succeeded"
                awaiting_worker = False
                recovered_by_key = True
                with get_session(settings.database_url) as db:
                    assert db.query(SiteKnowledgeChunk).count() == 1

            if (
                path == "/v1/runtime/execute"
                and json.loads(body)["ability_name"] == "npcink-cloud/site-knowledge-sync"
            ):
                writes += 1
                if kind == "article" and writes == 1:
                    assert response.json()["data"]["status"] == "queued" and not calls
                    awaiting_worker = True
                    print("null", file=peer.stdin, flush=True)
                    continue
                if response.json()["data"]["status"] == "queued":
                    result = worker.process_next_queued_run(timeout_seconds=0)
                    assert result["status"] == "succeeded"
                with get_session(settings.database_url) as db:
                    assert db.query(SiteKnowledgeChunk).count() == (1 if writes == 1 else 0)
                assert calls == [kind]
                if writes == 1:
                    print("null", file=peer.stdin, flush=True)  # Lost after Cloud succeeded.
                    continue
            print(
                json.dumps({"response": {"code": response.status_code}, "body": response.text}),
                file=peer.stdin,
                flush=True,
            )
        assert peer.wait(timeout=10) == 0
    assert recovered_by_key == (kind == "article")
    if environment == "development":
        assert {c["uri"] for c in sdk_calls if isinstance(c, dict)} == {"http://milvus:19530"}
    assert events == ["upsert", "withdraw"]
    assert writes == 2 and uploads == int(kind == "media")
    assert calls == [kind] and services.runtime_queue.consume(0) is None
    with get_session(settings.database_url) as db:
        assert db.query(ProviderCallRecord).count() == 1
        if kind == "media":
            meta = db.get(ServiceSetting, index).metadata_json
            assert meta[media_projection.STATE] == "ready" and not meta.get("media_pending_ids")
        else:
            assert not db.get(Site, index).metadata_json.get(article_projection.PENDING)


@pytest.mark.parametrize("kind", ["article", "media"])
@pytest.mark.parametrize("environment", ["development", "production"])
def test_new_site_search_authorization(tmp_path, monkeypatch, kind, environment):
    from app.core.models import ProviderBudgetClaim, RunRecord, ServiceAuditEvent
    from app.domain.site_knowledge.delivery_settings import POLICIES
    from app.domain.site_knowledge.service import SiteKnowledgeService

    install_sdk(monkeypatch)
    mount = tmp_path / "mount"
    mount.write_text("b" * 32)
    if environment == "development":
        projection = article_projection if kind == "article" else media_projection
        monkeypatch.setattr(projection, "SECRET", mount)
    client, connection, _ = setup_site(tmp_path, kind, environment, search=True)
    site = connection["site_id"]
    settings = client.app.state.services.settings
    client.headers.update({"origin": "https://cloud.example.com"})

    def authorized():
        with get_session(settings.database_url) as db:
            result = SiteKnowledgeService(db, settings=settings).status(
                site_id=site, input_payload={"include_coverage": True}
            )
            return result[kind + "_delivery"]["native_search"]

    def change(enabled, code):
        view = client.get(PROFILE, headers=build_internal_headers()).json()["data"]["delivery"]
        response = client.put(
            PROFILE + "/delivery", headers=build_internal_headers(idempotency_key=uuid4().hex),
            json=dict(kind=kind, operation="search", enabled=enabled, confirmed=True,
                      revision=view[kind]["revision"]),
        )
        assert response.status_code == code
        if code == 200:
            saved = response.json()["data"][kind]
            assert saved["enabled"] and saved["native_search"] is enabled
            assert saved["text_price"] == view[kind]["text_price"]
            assert saved["image_price"] == view[kind]["image_price"]

    assert authorized()
    settings.commercial_emergency_stop = True
    change(False, 200)
    change(True, 409)
    settings.commercial_emergency_stop = False
    assert not authorized()
    change(True, 200)
    assert authorized()
    with get_session(settings.database_url) as db:
        assert not db.query(RunRecord).count()
        assert not db.query(ProviderCallRecord).count()
        assert not db.query(ProviderBudgetClaim).count()
        events = db.query(ServiceAuditEvent).filter_by(
            event_kind="site_knowledge.delivery.save", scope_id=POLICIES[kind]
        ).all()
        assert len(events) == 4
        assert len({e.payload_json["price_revision"] for e in events}) == 1
        assert sorted(e.payload_json["native_search"] for e in events
                      if e.payload_json["operation"] == "search") == [False, True, True]
