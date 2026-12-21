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
