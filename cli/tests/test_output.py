from __future__ import annotations

import json

from npcink_cli.output import render

ENVELOPE = {
    "status": "ok",
    "message": "",
    "error_code": "",
    "data": {
        "items": [
            {"account_id": "acc_1", "name": "Alpha", "status": "active"},
            {"account_id": "acc_2", "name": "Beta", "status": "suspended"},
        ]
    },
    "meta": {"trace_id": "", "revision": "m6"},
}


def test_json_format_prints_only_data() -> None:
    payload = json.loads(render(ENVELOPE, "json"))
    assert payload == ENVELOPE["data"]


def test_raw_format_keeps_the_envelope() -> None:
    payload = json.loads(render(ENVELOPE, "raw"))
    assert payload["meta"]["revision"] == "m6"
    assert payload["status"] == "ok"


def test_table_format_renders_list_rows() -> None:
    table = render(ENVELOPE, "table")
    lines = table.splitlines()
    assert "account_id" in lines[0]
    assert "acc_1" in table
    assert "Alpha" in table


def test_contract_format_keeps_scope_and_response_metadata() -> None:
    payload = json.loads(
        render(
            ENVELOPE,
            "contract",
            command="diagnostics runs",
            path="/internal/service/admin/runtime-telemetry/runs",
            params={"site_id": "site_1", "limit": "20"},
        )
    )
    assert payload["contract_version"] == "npcink.cli.response.v1"
    assert payload["command"] == "diagnostics runs"
    assert payload["request"] == {
        "method": "GET",
        "path": "/internal/service/admin/runtime-telemetry/runs",
        "query": {"site_id": "site_1", "limit": "20"},
    }
    assert payload["data"] == ENVELOPE["data"]
    assert payload["meta"]["revision"] == "m6"
    assert payload["received_at"].endswith("Z")


def test_contract_format_rejects_unscoped_request_metadata() -> None:
    import pytest

    with pytest.raises(ValueError, match="restricted service path"):
        render(ENVELOPE, "contract", command="diagnostics runs", path="/admin/runtime", params={})

    with pytest.raises(ValueError, match="must not be empty"):
        render(ENVELOPE, "contract", command="", path="/internal/service/admin/overview", params={})
