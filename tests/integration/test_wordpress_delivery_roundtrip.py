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
    SiteKnowledgeChunk,
)
from app.core.secrets import encrypt_provider_connection_secret
from app.domain.runtime.service import RuntimeService
from app.domain.site_knowledge.vector_profile_contract import VL_MODEL
from tests.api import test_portal_routes as portal
from tests.conftest import build_internal_headers
from tests.integration.test_connection_credit_lifecycle import register

PROFILE = "/internal/admin/v1/site-knowledge-vector-profile"


def setup_site(tmp_path, kind):
    db, client = portal._build_client(
        tmp_path, settings_overrides={"artifact_store_root": str(tmp_path / "storage")}
    )
    account = register(client, "delivery@example.com")
    services = client.app.state.services
    services.runtime_queue = InMemoryRuntimeQueue()
    settings = services.settings
    settings.environment = "production"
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
    return client, connection["cloud_api_key"]


@pytest.mark.parametrize("kind", ["article", "media"])
def test_signed_delivery_lost_reply_and_withdraw(tmp_path, monkeypatch, kind):
    addon = os.environ.get("NPCINK_TEST_ADDON_DIR")
    if not addon:
        pytest.skip("set NPCINK_TEST_ADDON_DIR to a trusted Addon checkout with PHP and GD")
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
    client, key = setup_site(tmp_path, kind)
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
        ["php", str(fixture), kind],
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
    assert writes == 2 and uploads == int(kind == "media")
    assert calls == [kind] and services.runtime_queue.consume(0) is None
    with get_session(settings.database_url) as db:
        assert db.query(ProviderCallRecord).count() == 1
