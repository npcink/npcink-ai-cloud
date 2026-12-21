from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.adapters.queue.in_memory import InMemoryRuntimeQueue
from app.api.main import create_app
from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import RunRecord
from app.core.services import CloudServices
from tests.conftest import (
    TEST_ADMIN_SESSION_SECRET,
    TEST_INTERNAL_AUTH_TOKEN,
    TEST_PORTAL_JWT_SECRET,
    build_auth_headers,
    merge_json_headers,
    seed_site_auth,
)


def _sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'content-format.sqlite3'}"


def _build_client(tmp_path: Path) -> tuple[str, TestClient]:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    seed_site_auth(
        database_url,
        site_id="site_alpha",
        scopes=["runtime:execute", "runtime:read"],
    )
    settings = Settings(
        _env_file=None,
        project_name="Npcink AI Cloud Content Format Test",
        environment="test",
        database_url=database_url,
        redis_url="redis://localhost:6379/0",
        internal_auth_token=TEST_INTERNAL_AUTH_TOKEN,
        admin_session_secret=TEST_ADMIN_SESSION_SECRET,
        portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
    )
    client = TestClient(
        create_app(
            CloudServices(
                settings=settings,
                providers={},
                runtime_queue=InMemoryRuntimeQueue(),
            )
        )
    )
    return database_url, client


def _execute(
    client: TestClient,
    payload: dict[str, Any],
    *,
    idempotency_key: str = "content-format-idem",
    nonce: str | None = None,
) -> Any:
    body = json.dumps(payload).encode("utf-8")
    headers = merge_json_headers(
        build_auth_headers(
            "POST",
            "/v1/runtime/execute",
            site_id="site_alpha",
            key_id="key_default",
            idempotency_key=idempotency_key,
            nonce=nonce or f"nonce-{idempotency_key}",
            trace_id="contentformat0000000000000000",
            body=body,
        )
    )
    return client.post("/v1/runtime/execute", content=body, headers=headers)


def _payload() -> dict[str, Any]:
    source = "<p>中文AI工具。</p>"
    return {
        "ability_name": "npcink-toolbox/format-content",
        "contract_version": "content_format_request.v1",
        "execution_kind": "content_format",
        "profile_id": "content-format.managed",
        "execution_pattern": "inline",
        "storage_mode": "no_store",
        "data_classification": "pii",
        "input": {
            "content": source,
            "format": "html",
            "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
        },
    }


def test_signed_formatting_is_transient_and_provider_free(tmp_path: Path) -> None:
    database_url, client = _build_client(tmp_path)
    response = _execute(client, _payload(), nonce="format-first")
    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["status"] == "succeeded"
    assert data["provider_call_count"] == 0
    assert data["result"]["candidate"] == "<p>中文 AI 工具。</p>"
    with get_session(database_url) as session:
        run = session.get(RunRecord, data["run_id"])
        assert run is not None
        assert run.input_json == {}
        assert run.result_json == {}
        assert run.execution_input_ciphertext is None
    replay = _execute(client, _payload(), nonce="format-second")
    assert replay.status_code == 200
    assert replay.json()["data"]["run_id"] == data["run_id"]
    assert "candidate" not in replay.json()["data"]["result"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("storage_mode", "result_only"),
        ("execution_pattern", "whole_run_offload"),
        ("contract_version", "v1"),
        ("profile_id", "some-model"),
        ("retry_max", 1),
        ("site_id", "another_site"),
    ],
)
def test_formatting_rejects_invalid_runtime_contract(
    tmp_path: Path, field: str, value: Any
) -> None:
    _, client = _build_client(tmp_path)
    payload = _payload()
    payload[field] = value
    response = _execute(client, payload)
    assert response.status_code in {400, 403}, response.json()


def test_formatting_rejects_write_fields_and_wrong_digest(tmp_path: Path) -> None:
    _, client = _build_client(tmp_path)
    payload = _payload()
    payload["input"]["update_post"] = True
    response = _execute(client, payload)
    assert response.status_code == 400
    payload = _payload()
    payload["input"]["source_sha256"] = "0" * 64
    response = _execute(client, payload, nonce="digest-wrong")
    assert response.status_code == 400


def test_v2_structure_runtime_is_explicit(tmp_path: Path) -> None:
    _, client = _build_client(tmp_path)
    payload = _payload()
    source = (
        "<!-- wp:paragraph -->\n<p>功能<br>* 第一项<br>* 第二项* 第三项</p>\n<!-- /wp:paragraph -->"
    )
    payload["contract_version"] = "content_format_request.v2"
    payload["input"]["content"] = source
    payload["input"]["source_sha256"] = hashlib.sha256(source.encode()).hexdigest()
    response = _execute(client, payload)
    assert response.status_code == 200
    assert response.json()["data"]["result"]["structural_changes"] == 1
    assert response.json()["data"]["provider_call_count"] == 0


def test_v2_malformed_declaration_returns_unchanged_review(tmp_path: Path) -> None:
    _, client = _build_client(tmp_path)
    payload = _payload()
    source = "<!-- wp:paragraph --><p><![foo]>原文AI。</p><!-- /wp:paragraph -->"
    payload["contract_version"] = "content_format_request.v2"
    payload["input"]["content"] = source
    payload["input"]["source_sha256"] = hashlib.sha256(source.encode()).hexdigest()
    response = _execute(client, payload)
    assert response.status_code == 200
    result = response.json()["data"]["result"]
    assert result["candidate"] == source
    assert result["status"] == "REVIEW"
    assert result["structural_changes"] == 0


@pytest.mark.parametrize("version", ["v1", "v2"])
@pytest.mark.parametrize("char", ["中", "😀", "a"])
def test_signed_formatting_long_unicode_boundary(tmp_path: Path, version: str, char: str) -> None:
    _, client = _build_client(tmp_path)
    payload = _payload()
    payload["contract_version"] = f"content_format_request.{version}"
    source = "<p>" + char * 49993 + "</p>"
    payload["input"].update(
        content=source, source_sha256=hashlib.sha256(source.encode()).hexdigest()
    )
    response = _execute(client, payload, nonce="format-long")
    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["provider_call_count"] == 0 and data["result"]["candidate"] == source
    source += char
    payload["input"].update(
        content=source, source_sha256=hashlib.sha256(source.encode()).hexdigest()
    )
    response = _execute(client, payload, nonce="format-over")
    assert response.status_code == 400, response.json()
