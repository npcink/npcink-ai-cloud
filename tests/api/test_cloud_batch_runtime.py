from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.adapters.queue.in_memory import InMemoryRuntimeQueue
from app.api.main import create_app
from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import (
    ProviderCallRecord,
    RunRecord,
    UsageMeterEvent,
)
from app.core.services import CloudServices
from tests.conftest import (
    TEST_ADMIN_SESSION_SECRET,
    TEST_PORTAL_JWT_SECRET,
    build_auth_headers,
    merge_json_headers,
    seed_site_auth,
)


def _sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'cloud-batch-runtime.sqlite3'}"


def _build_client(tmp_path: Path) -> tuple[str, Settings, InMemoryRuntimeQueue, TestClient]:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    seed_site_auth(
        database_url,
        site_id="site_alpha",
        scopes=["runtime:execute", "runtime:read"],
    )
    settings = Settings(
        _env_file=None,
        project_name="Npcink AI Cloud Batch Runtime Test",
        environment="test",
        database_url=database_url,
        redis_url="redis://localhost:6379/0",
        admin_session_secret=TEST_ADMIN_SESSION_SECRET,
        portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
        deployment_region="test-region",
    )
    runtime_queue = InMemoryRuntimeQueue()
    client = TestClient(
        create_app(
            CloudServices(
                settings=settings,
                providers={},
                runtime_queue=runtime_queue,
            )
        )
    )
    return database_url, settings, runtime_queue, client


def _post_execute(
    client: TestClient,
    payload: dict[str, Any],
    *,
    idempotency_key: str = "cloud-batch-idem",
) -> Any:
    body = json.dumps(payload).encode("utf-8")
    headers = merge_json_headers(
        build_auth_headers(
            "POST",
            "/v1/runtime/execute",
            site_id="site_alpha",
            key_id="key_default",
            idempotency_key=idempotency_key,
            nonce=f"nonce-{idempotency_key}",
            trace_id="cloudbatch00000000000000000000",
            body=body,
        )
    )
    return client.post("/v1/runtime/execute", content=body, headers=headers)


def _get_result(client: TestClient, run_id: str) -> Any:
    headers = build_auth_headers(
        "GET",
        f"/v1/runs/{run_id}/result",
        site_id="site_alpha",
        key_id="key_default",
        trace_id="cloudbatchresult0000000000000",
    )
    return client.get(f"/v1/runs/{run_id}/result", headers=headers)


@pytest.mark.parametrize(
    "ability,contract",
    [
        ("analyze-nightly-content-batch", "cloud_batch_runtime_request.v1"),
        ("audit-media-governance", "media_governance_audit_request.v1"),
        ("plan-media-derivative-batch", "media_derivative_batch_plan_request.v1"),
        ("generate-audio", "audio_generation_request.v1"),
        ("analyze-site-ops", "site_ops_cloud_analysis_request.v1"),
    ],
)
@pytest.mark.parametrize("owner", ["npcink-cloud", "npcink-toolbox"])
def test_retired_tasks_cannot_dispatch(tmp_path, ability, contract, owner, monkeypatch):
    from app.domain.runtime import availability

    monkeypatch.setattr(availability, "PAUSED_RUNTIME_FEATURES", frozenset())
    database_url, _, queue, client = _build_client(tmp_path)
    with client:
        response = _post_execute(
            client,
            {
                "ability_name": f"{owner}/{ability}",
                "contract_version": contract,
                "input": {"contract_version": contract},
                "execution_pattern": "whole_run_offload",
            },
        )
        assert response.status_code == 409, response.text
        assert response.json()["error_code"] == "runtime.feature_paused"
        assert client.post("/v1/runs/run_retired/retry", json={}).status_code == 404
        assert queue.consume(0) is None
        with get_session(database_url) as session:
            for model in (RunRecord, ProviderCallRecord, UsageMeterEvent):
                assert session.scalar(select(model)) is None
