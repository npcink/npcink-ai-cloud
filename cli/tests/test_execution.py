from __future__ import annotations

import json
from collections.abc import Mapping
from urllib.parse import parse_qsl, urlsplit

import pytest
from npcink_cli.app import run
from npcink_cli.commands import DOMAINS
from npcink_cli.http import ApiResponse

TOKEN = "npcink_cli_ro_execution_test"
BASE_URL = "http://example.test"


class RecordingTransport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, float]] = []

    def get(
        self,
        url: str,
        headers: Mapping[str, str],
        timeout: float,
    ) -> ApiResponse:
        self.calls.append((url, headers["Authorization"], timeout))
        return ApiResponse(
            200,
            {"Content-Type": "application/json"},
            b'{"status":"ok","data":{"ok":true}}',
        )


@pytest.mark.parametrize(
    ("argv", "path"),
    [
        (["overview"], "/internal/admin/v1/overview"),
        (["diagnostics", "runtime"], "/internal/admin/v1/runtime-telemetry"),
        (
            ["diagnostics", "adoption", "--window-hours", "720", "--site-id", "s"],
            "/internal/admin/v1/editor-adoption?site_id=s&window_hours=720",
        ),
        (["diagnostics", "feedback"], "/internal/admin/v1/agent-feedback"),
        (
            ["diagnostics", "feedback", "--window-hours", "168", "--site-id", "site-a+b"],
            "/internal/admin/v1/agent-feedback?site_id=site-a%2Bb&window_hours=168",
        ),
        (
            ["diagnostics", "runs", "--site-id", "site_1", "--limit", "5"],
            "/internal/admin/v1/runtime-telemetry/runs?limit=5&site_id=site_1",
        ),
        (
            ["diagnostics", "runs", "--site-id", "site_1", "--run-id", "run_1", "--limit", "1"],
            "/internal/admin/v1/runtime-telemetry/runs?limit=1&run_id=run_1&site_id=site_1",
        ),
        (
            [
                "diagnostics",
                "runs",
                "--issue-code",
                "hosted_model.provider_call_gap",
                "--evidence-scope",
                "context",
                "--capability",
                "text",
                "--site-id",
                "site_1",
                "--recent-minutes",
                "720",
                "--since",
                "2026-12-13T00:00:00Z",
            ],
            "/internal/admin/v1/runtime-telemetry/runs?capability=text&evidence_scope=context"
            "&issue_code=hosted_model.provider_call_gap&recent_minutes=720"
            "&since=2026-12-13T00%3A00%3A00Z&site_id=site_1",
        ),
        (
            ["audit", "events", "--event-kind", "runtime.called"],
            "/internal/service/audit-events?event_kind=runtime.called",
        ),
        (
            ["audit", "summary", "--window-minutes", "60"],
            "/internal/service/audit-events/summary?window_minutes=60",
        ),
    ],
)
def test_diagnostics_use_only_the_expected_routes(argv: list[str], path: str) -> None:
    transport = RecordingTransport()
    assert (
        run(
            [*argv, "--base-url", BASE_URL],
            environ={"NPCINK_CLOUD_TOKEN": TOKEN},
            transport=transport,
        )
        == 0
    )
    assert transport.calls == [(f"{BASE_URL}{path}", f"Bearer {TOKEN}", 30.0)]


@pytest.mark.parametrize(
    "argv",
    [
        ["accounts", "list"],
        ["usage", "runtime"],
        ["audit", "events", "--include-payload"],
        ["audit", "events", "--param", "include_payload=true"],
        ["audit", "summary", "--event-id", "1"],
        ["diagnostics", "runtime", "--run-id", "run_1"],
        ["diagnostics", "runtime", "--issue-code", "hosted_model.failed_runs"],
        ["diagnostics", "runs", "--issue-code", "unknown"],
        ["diagnostics", "runs", "--evidence-scope", "context"],
        [
            "diagnostics",
            "runs",
            "--issue-code",
            "hosted_model.provider_call_gap",
            "--evidence-scope",
            "unknown",
        ],
        ["diagnostics", "adoption", "--window-hours", "721"],
        ["diagnostics", "feedback", "--include-payload"],
        ["diagnostics", "feedback", "--window-hours", "1.5"],
    ],
)
def test_unavailable_commands_and_filters_are_rejected_before_http(argv: list[str]) -> None:
    transport = RecordingTransport()
    assert run(argv, environ={"NPCINK_CLOUD_TOKEN": TOKEN}, transport=transport) == 2
    assert transport.calls == []


def test_exact_run_requires_a_site_before_http(capsys: pytest.CaptureFixture[str]) -> None:
    transport = RecordingTransport()
    assert run(["diagnostics", "runs", "--run-id", "run_1"], environ={}, transport=transport) == 2
    assert "--run-id requires --site-id" in capsys.readouterr().err
    assert transport.calls == []


def test_global_options_are_preserved_before_the_command(
    capsys: pytest.CaptureFixture[str],
) -> None:
    transport = RecordingTransport()
    assert (
        run(
            ["--base-url", BASE_URL, "--format", "raw", "--timeout", "7", "audit", "summary"],
            environ={"NPCINK_CLOUD_TOKEN": TOKEN},
            transport=transport,
        )
        == 0
    )
    assert '"status": "ok"' in capsys.readouterr().out
    assert transport.calls == [
        (f"{BASE_URL}/internal/service/audit-events/summary", f"Bearer {TOKEN}", 7),
    ]


def test_contract_format_emits_command_and_query_scope(capsys: pytest.CaptureFixture[str]) -> None:
    transport = RecordingTransport()
    assert (
        run(
            [
                "--base-url",
                BASE_URL,
                "--format",
                "contract",
                "diagnostics",
                "runs",
                "--site-id",
                "site_1",
                "--limit",
                "5",
            ],
            environ={"NPCINK_CLOUD_TOKEN": TOKEN},
            transport=transport,
        )
        == 0
    )

    payload = json.loads(capsys.readouterr().out)
    assert payload["contract_version"] == "npcink.cli.response.v1"
    assert payload["command"] == "diagnostics runs"
    assert payload["request"]["query"] == {"limit": "5", "site_id": "site_1"}


def test_version_is_available_without_credentials(capsys: pytest.CaptureFixture[str]) -> None:
    assert run(["--version"], environ={}) == 0
    assert capsys.readouterr().out.strip() == "npcink 0.1.6"


START = "2024-01-01T08:00:00+08:00"
END = "2024-03-31T00:00:00Z"
PAIR = ["--from", START, "--to", END]


class WindowTransport(RecordingTransport):
    def __init__(self, window: object) -> None:
        super().__init__()
        self.window = window

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> ApiResponse:
        super().get(url, headers, timeout)
        body = {"status": "ok", "data": {"window": self.window, "items": ["not-for-errors"]}}
        return ApiResponse(200, {}, json.dumps(body).encode())


@pytest.mark.parametrize("command", ["runtime", "runs"])
def test_exact_window_equivalent_offsets(command: str, capsys: pytest.CaptureFixture[str]) -> None:
    transport = WindowTransport(
        {"since": "2024-01-01T00:00:00.000000Z", "until": "2024-03-30T20:00:00-04:00"}
    )
    argv = [
        "diagnostics",
        command,
        *PAIR,
        "--limit",
        "100",
        "--format",
        "contract",
        "--base-url",
        BASE_URL,
    ]
    assert run(argv, environ={"NPCINK_CLOUD_TOKEN": TOKEN}, transport=transport) == 0
    query = {"since": START, "until": END, "limit": "100"}
    assert json.loads(capsys.readouterr().out)["request"]["query"] == query
    assert dict(parse_qsl(urlsplit(transport.calls[0][0]).query)) == query


@pytest.mark.parametrize("command", ["runtime", "runs"])
@pytest.mark.parametrize(
    "window",
    [
        None,
        {},
        {"since": START},
        {"until": END},
        {"since": START, "until": "2024-03-30T23:59:59Z"},
        {"since": "2024-01-01T00:00:00.000001Z", "until": END},
        {"since": START, "until": "2024-03-31T00:00:00"},
        {"since": START, "until": 42},
    ],
)
def test_unverified_window_withholds_results(
    command: str, window: object, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["diagnostics", command, *PAIR, "--base-url", BASE_URL, "--format", "raw"]
    assert run(argv, environ={"NPCINK_CLOUD_TOKEN": TOKEN}, transport=WindowTransport(window)) == 5
    result = capsys.readouterr()
    assert not result.out and "not-for-errors" not in result.err
    assert json.loads(result.err)["error_code"] == "cli.window_mismatch"


@pytest.mark.parametrize(
    "options",
    [
        ["--from", START],
        ["--to", END],
        [*PAIR, "--since", START],
        [*PAIR, "--recent-minutes", "60"],
        ["--from", END, "--to", END],
        ["--from", END, "--to", START],
        ["--from", START, "--to", "2024-03-31T00:00:00.000001Z"],
        ["--from", "2099-01-01T00:00:00Z", "--to", "2099-01-02T00:00:00Z"],
        ["--from", "2024-01-01T00:00:00", "--to", END],
        ["--from", START, "--to", "2024-03-31T00:00:00+01:60"],
        ["--from", "2024-02-31T00:00:00Z", "--to", END],
    ],
)
def test_bad_window_before_auth(options: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    transport = RecordingTransport()
    assert run(["diagnostics", "runs", *options], environ={}, transport=transport) == 2
    assert not transport.calls
    assert json.loads(capsys.readouterr().err)["parameter"] in ("from", "to")


@pytest.mark.parametrize("command", ["runtime", "runs"])
@pytest.mark.parametrize("value", ["0", "500", "1.2"])
def test_limit_error_is_actionable(
    command: str, value: str, capsys: pytest.CaptureFixture[str]
) -> None:
    transport = RecordingTransport()
    assert run(["diagnostics", command, "--limit", value], environ={}, transport=transport) == 2
    assert not transport.calls
    error = json.loads(capsys.readouterr().err)
    assert error["error_code"] == "cli.invalid_argument"
    assert error["parameter"] == "limit" and error["minimum"] == 1 and error["maximum"] == 100
    if value.isdigit():
        assert error["provided"] == int(value)


def test_audit_alias_and_conflicts(capsys: pytest.CaptureFixture[str]) -> None:
    transport = RecordingTransport()
    argv = [
        "audit",
        "events",
        "--run-id",
        "run+A",
        "--limit",
        "200",
        "--format",
        "contract",
        "--base-url",
        BASE_URL,
    ]
    for flag in ("--scope-id", "--scope-kind"):
        assert run([*argv, flag, "other"], environ={}, transport=transport) == 2
    assert not transport.calls
    assert run(argv, environ={"NPCINK_CLOUD_TOKEN": TOKEN}, transport=transport) == 0
    query = {"scope_id": "run+A", "scope_kind": "runtime_run", "limit": "200"}
    assert json.loads(capsys.readouterr().out)["request"]["query"] == query
    assert dict(parse_qsl(urlsplit(transport.calls[0][0]).query)) == query


def test_capabilities_local(capsys: pytest.CaptureFixture[str]) -> None:
    transport = RecordingTransport()
    assert run(["capabilities", "--format", "json"], environ={}, transport=transport) == 0
    assert not transport.calls
    payload = json.loads(capsys.readouterr().out)
    assert payload["read_only"] and payload["contract_version"] == "npcink.cli.response.v1"
    commands = {
        item["command"]: {a["flag"]: a for a in item["arguments"]} for item in payload["commands"]
    }
    assert set(commands) == {
        f"{module.DOMAIN} {spec.name}".rstrip() for module in DOMAINS for spec in module.SPECS
    }
    events = commands["diagnostics events"]
    assert {key for key, arg in events.items() if arg["required"]} == {
        "--dataset",
        "--from",
        "--to",
    }
    assert len(events["--dataset"]["choices"]) == 7
    assert commands["diagnostics runs"]["--limit"]["maximum"] == 100
    assert commands["diagnostics runtime"]["--to"]["query"] == "until"
    assert commands["audit events"]["--run-id"]["fixed_query"] == {"scope_kind": "runtime_run"}


def test_daily_history_rejects_mixed_scope_and_unsupported_server(
    capsys: pytest.CaptureFixture[str],
) -> None:
    args = ["diagnostics", "runtime", "--history-days", "270", "--base-url", BASE_URL]
    transport = RecordingTransport()
    env = {"NPCINK_CLOUD_TOKEN": TOKEN}
    for extra in (["--site-id", "s"], ["--recent-minutes", "1"], ["--limit", "1"]):
        assert run(args + extra, environ=env, transport=transport) == 2
    assert not transport.calls
    assert run(args, environ=env, transport=transport) != 0
    assert transport.calls[0][0].endswith("runtime-telemetry?history_days=270")
    assert "window_mismatch" in capsys.readouterr().err


def test_daily_history_contract(capsys: pytest.CaptureFixture[str]) -> None:
    class Daily(RecordingTransport):
        def get(self, url: str, headers: Mapping[str, str], timeout: float) -> ApiResponse:
            return ApiResponse(
                200,
                {"Content-Type": "application/json"},
                json.dumps(
                    {
                        "status": "ok",
                        "data": {
                            "scope": "global",
                            "timezone": "UTC",
                            "history_days": 1,
                            "days": [],
                            "missing_days": ["2026-01-01"],
                            "limited": True,
                        },
                    }
                ).encode(),
            )

    args = [
        "diagnostics",
        "runtime",
        "--history-days",
        "1",
        "--base-url",
        BASE_URL,
        "--format",
        "contract",
    ]
    assert run(args, environ={"NPCINK_CLOUD_TOKEN": TOKEN}, transport=Daily()) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["request"]["query"] == {"history_days": "1"}
    assert result["data"]["missing_days"] == ["2026-01-01"]


def test_event_pages_require_verified_scope_and_cursor(capsys: pytest.CaptureFixture[str]) -> None:
    row = {"id": 7, "site_id": "a", "created_at": START, "meter_key": "tokens_in"}
    page = {
        "dataset": "meters",
        "site_id": "a",
        "after_id": 10,
        "limit": 1,
        "order": "id_desc",
        "retained_only": True,
        "snapshot": False,
        "items": [row],
        "has_more": True,
        "next_after_id": 7,
        "window": {"since": START, "until": END},
    }

    class Events(RecordingTransport):
        def get(self, url: str, headers: Mapping[str, str], timeout: float) -> ApiResponse:
            super().get(url, headers, timeout)
            return ApiResponse(200, {}, json.dumps({"status": "ok", "data": page}).encode())

    transport = Events()
    env = {"NPCINK_CLOUD_TOKEN": TOKEN}
    args = [
        "diagnostics",
        "events",
        *PAIR,
        "--site-id",
        "a",
        "--limit",
        "1",
        "--after-id",
        "10",
        "--base-url",
        BASE_URL,
        "--format",
        "contract",
    ]
    for suffix in ([], ["--dataset", "health"], ["--dataset", "accounts"]):
        assert run(args + suffix, environ=env, transport=transport) == 2
    assert not transport.calls
    capsys.readouterr()
    args += ["--dataset", "meters"]
    assert run(args, environ=env, transport=transport) == 0
    assert json.loads(capsys.readouterr().out)["data"] == page
    url = urlsplit(transport.calls[0][0])
    assert url.path == "/internal/admin/v1/diagnostic-events"
    assert dict(parse_qsl(url.query)) == dict(
        dataset="meters", since=START, until=END, site_id="a", limit="1", after_id="10"
    )
    for changes in (
        {"next_after_id": 10},
        {"items": [{**row, "site_id": "b"}]},
        {"items": [{**row, "created_at": "2023-12-01T00:00:00Z"}]},
        {"items": [{**row, "id": 10}]},
    ):
        original = page.copy()
        page.update(changes)
        assert run(args, environ=env, transport=transport) != 0
        output = capsys.readouterr()
        assert "tokens_in" not in output.out + output.err
        page.update(original)
