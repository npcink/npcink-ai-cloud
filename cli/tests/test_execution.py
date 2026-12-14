from __future__ import annotations

from collections.abc import Mapping

import pytest
from npcink_cli.app import run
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
        (["overview"], "/admin/overview"),
        (["diagnostics", "runtime"], "/admin/runtime-telemetry"),
        (["diagnostics", "feedback"], "/admin/agent-feedback"),
        (
            ["diagnostics", "feedback", "--window-hours", "168", "--site-id", "site-a+b"],
            "/admin/agent-feedback?site_id=site-a%2Bb&window_hours=168",
        ),
        (
            ["diagnostics", "runs", "--site-id", "site_1", "--limit", "5"],
            "/admin/runtime-telemetry/runs?limit=5&site_id=site_1",
        ),
        (
            ["diagnostics", "runs", "--site-id", "site_1", "--run-id", "run_1", "--limit", "1"],
            "/admin/runtime-telemetry/runs?limit=1&run_id=run_1&site_id=site_1",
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
            "/admin/runtime-telemetry/runs?capability=text&evidence_scope=context"
            "&issue_code=hosted_model.provider_call_gap&recent_minutes=720"
            "&since=2026-12-13T00%3A00%3A00Z&site_id=site_1",
        ),
        (
            ["audit", "events", "--event-kind", "runtime.called"],
            "/audit-events?event_kind=runtime.called",
        ),
        (["audit", "summary", "--window-minutes", "60"], "/audit-events/summary?window_minutes=60"),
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
    assert transport.calls == [(f"{BASE_URL}/internal/service{path}", f"Bearer {TOKEN}", 30.0)]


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
