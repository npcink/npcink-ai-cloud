from __future__ import annotations

from pathlib import Path

import pytest
from starlette.requests import Request

from app.api.routes.portal import _portal_oauth_return_response
from app.core.db import dispose_engine
from tests.api.test_portal_routes import _build_client, _configure_portal_qq_settings


@pytest.mark.parametrize(
    ("return_to", "expected"),
    [
        ("/portal/../admin", "/portal"),
        ("/portal/%2e%2e/admin", "/portal"),
        ("/portal/account?tab=orders#items", "/portal/account?tab=orders#items"),
    ],
)
def test_qq_oauth_start_uses_validated_return_target(
    tmp_path: Path, return_to: str, expected: str
) -> None:
    database_url, client = _build_client(tmp_path)
    try:
        _configure_portal_qq_settings(client, idempotency_prefix="return-target")
        response = client.get("/portal/v1/auth/qq/start", params={"return_to": return_to})

        assert response.status_code == 200, response.text
        assert response.json()["data"]["return_to"] == expected
    finally:
        dispose_engine(database_url)


@pytest.mark.parametrize(
    ("return_to", "expected"),
    [
        ("/portal/%2e%2e/admin", "/portal?qq=bound"),
        ("/portal/account?tab=orders#items", "/portal/account?tab=orders&qq=bound#items"),
        ("/portal/account#items", "/portal/account?qq=bound#items"),
        ("/portal/account?qq=previous#items", "/portal/account?qq=bound#items"),
    ],
)
def test_qq_html_bind_status_is_in_query_not_fragment(return_to: str, expected: str) -> None:
    request = Request({"type": "http", "headers": [(b"accept", b"text/html")]})
    response = _portal_oauth_return_response(request, return_to=return_to, status="bound")

    assert response is not None
    assert response.status_code == 303
    assert response.headers["location"] == expected
