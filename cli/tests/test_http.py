from __future__ import annotations

import json
from collections.abc import Mapping

import pytest
from npcink_cli.errors import EXIT_AUTH, EXIT_RATE_LIMIT, EXIT_UPSTREAM, CliError
from npcink_cli.http import ApiClient, ApiResponse


class FakeTransport:
    def __init__(self, response: ApiResponse) -> None:
        self.response = response
        self.calls: list[tuple[str, dict[str, str], float]] = []

    def get(
        self,
        url: str,
        headers: Mapping[str, str],
        timeout: float,
    ) -> ApiResponse:
        self.calls.append((url, dict(headers), timeout))
        return self.response


def _ok(data: object) -> ApiResponse:
    body = json.dumps(
        {
            "status": "ok",
            "message": "",
            "error_code": "",
            "data": data,
            "meta": {"trace_id": "", "revision": "m6"},
        }
    ).encode()
    return ApiResponse(200, {"Content-Type": "application/json"}, body)


def _error(status: int, code: str) -> ApiResponse:
    body = json.dumps(
        {"status": "error", "message": "failed", "error_code": code, "data": {}}
    ).encode()
    return ApiResponse(status, {"Content-Type": "application/json"}, body)


def test_get_uses_only_get_and_sorted_query_params() -> None:
    transport = FakeTransport(_ok({"items": []}))
    client = ApiClient("http://example.test", "npcink_cli_ro_demo", transport)

    envelope = client.get("/admin/accounts", {"limit": "5", "offset": "0"})

    assert envelope["data"] == {"items": []}
    url, headers, _timeout = transport.calls[0]
    assert url == "http://example.test/admin/accounts?limit=5&offset=0"
    assert headers["Authorization"] == "Bearer npcink_cli_ro_demo"
    assert headers["Accept"] == "application/json"
    for method in ("post", "put", "patch", "delete", "request"):
        assert not hasattr(client, method)


def test_auth_rate_limit_and_upstream_errors_map_to_exit_codes() -> None:
    cases = (
        (_error(401, "auth.admin_cli_token_invalid"), EXIT_AUTH),
        (_error(403, "auth.admin_cli_token_read_only"), EXIT_AUTH),
        (_error(429, "auth.admin_cli_token_rate_limited"), EXIT_RATE_LIMIT),
        (_error(500, "internal.error"), EXIT_UPSTREAM),
    )
    for response, expected in cases:
        client = ApiClient("http://example.test", "npcink_cli_ro_demo", FakeTransport(response))
        with pytest.raises(CliError) as raised:
            client.get("/admin/overview", {})
        assert raised.value.exit_code == expected


def test_invalid_json_and_error_envelopes_are_rejected() -> None:
    invalid_json = ApiResponse(200, {}, b"not-json")
    client = ApiClient("http://example.test", "npcink_cli_ro_demo", FakeTransport(invalid_json))
    with pytest.raises(CliError) as invalid:
        client.get("/admin/overview", {})
    assert invalid.value.error_code == "cli.response_invalid"

    error_envelope = ApiResponse(
        200,
        {},
        b'{"status":"error","message":"nope","error_code":"admin.demo","data":{}}',
    )
    client = ApiClient(
        "http://example.test",
        "npcink_cli_ro_demo",
        FakeTransport(error_envelope),
    )
    with pytest.raises(CliError) as upstream:
        client.get("/admin/overview", {})
    assert upstream.value.error_code == "admin.demo"
    assert upstream.value.exit_code == EXIT_UPSTREAM
