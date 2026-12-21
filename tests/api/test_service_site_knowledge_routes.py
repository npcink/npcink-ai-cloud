from pathlib import Path

import pytest

from tests.api.service_routes_test_support import _build_client
from tests.conftest import build_internal_headers


@pytest.mark.parametrize(
    ("method", "suffix", "payload", "status"),
    [
        ("PUT", "", {"credential": "mock"}, 405),
        ("PUT", "/vector-store", {"mode": "verify"}, 422),
        ("PUT", "/vector-store", {}, 422),
        ("POST", "/index-rebuilds", {"confirmation": "rebuild_site_knowledge_index"}, 404),
    ],
)
def test_retired_vector_writes(tmp_path: Path, method, suffix, payload, status):
    _, client = _build_client(tmp_path)
    response = client.request(
        method,
        "/internal/admin/v1/site-knowledge-vector-profile" + suffix,
        headers=build_internal_headers(idempotency_key="retired-write"),
        json=payload,
    )
    assert response.status_code == status


@pytest.mark.parametrize("mode,size", [(None, 12), ("verify", 12), ("article_draft", 1001)])
def test_invalid_vector_draft_never_echoes_token(tmp_path, mode, size):
    from sqlalchemy import select

    from app.core.db import get_session
    from app.core.models import ServiceAuditEvent

    db, client = _build_client(tmp_path)
    token = "mock-secret-" + "X" * size
    body = {"endpoint": "https://test.zillizcloud.com", "token": token}
    if mode is not None:
        body["mode"] = mode
    response = client.put(
        "/internal/admin/v1/site-knowledge-vector-profile/vector-store",
        headers=build_internal_headers(idempotency_key="reject-draft"),
        json=body,
    )
    assert response.status_code == 422
    assert "mock-secret-" not in response.text
    with get_session(db) as session:
        assert not any(
            "mock-secret-" in str(row)
            for row in session.scalars(select(ServiceAuditEvent.payload_json))
        )
