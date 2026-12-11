from __future__ import annotations

import io
import json
from collections.abc import Mapping
from contextlib import redirect_stdout
from pathlib import Path

from npcink_cli.app import run
from npcink_cli.http import ApiResponse

TOKEN = "npcink_cli_ro_execution_test"


class RecordingTransport:
    def __init__(self, body: bytes = b"") -> None:
        self.body = body
        self.calls: list[tuple[str, str]] = []

    def get(
        self,
        url: str,
        headers: Mapping[str, str],
        timeout: float,
    ) -> ApiResponse:
        self.calls.append((url, headers["Authorization"]))
        if self.body:
            return ApiResponse(200, {"Content-Type": "application/octet-stream"}, self.body)
        envelope = json.dumps(
            {
                "status": "ok",
                "message": "",
                "error_code": "",
                "data": {"ok": True},
                "meta": {"trace_id": "", "revision": "m6"},
            }
        ).encode()
        return ApiResponse(200, {"Content-Type": "application/json"}, envelope)


def _run(transport: RecordingTransport, argv: list[str]) -> int:
    with redirect_stdout(io.StringIO()):
        return run(
            [*argv, "--base-url", "http://example.test"],
            environ={"NPCINK_CLOUD_TOKEN": TOKEN},
            transport=transport,
        )


def test_path_placeholders_and_alternate_paths_are_resolved() -> None:
    cases = (
        (
            ["accounts", "get", "acc_1"],
            "http://example.test/internal/service/admin/accounts/acc_1",
        ),
        (
            ["advisor", "ops-summary", "--view", "history"],
            "http://example.test/internal/service/advisor/ops-summary-history",
        ),
        (
            ["media", "audio-jobs", "--run-id", "run_1"],
            "http://example.test/internal/service/admin/audio-jobs/run_1",
        ),
        (
            ["accounts", "list", "--param", "custom=1"],
            "http://example.test/internal/service/admin/accounts?custom=1",
        ),
    )
    for argv, expected_url in cases:
        transport = RecordingTransport()
        assert _run(transport, argv) == 0, argv
        assert transport.calls[0][0] == expected_url, argv


def test_attachment_is_written_to_disk_and_not_printed(tmp_path: Path) -> None:
    transport = RecordingTransport(body=b"binary-payload")
    target = tmp_path / "attachment.bin"
    output = io.StringIO()
    with redirect_stdout(output):
        exit_code = run(
            [
                "support",
                "attachment",
                "req_1",
                "att_1",
                "--output-file",
                str(target),
                "--base-url",
                "http://example.test",
            ],
            environ={"NPCINK_CLOUD_TOKEN": TOKEN},
            transport=transport,
        )
    assert exit_code == 0
    assert target.read_bytes() == b"binary-payload"
    assert "binary-payload" not in output.getvalue()
    assert transport.calls[0][0] == (
        "http://example.test/internal/service/admin/support-requests/req_1/attachments/att_1"
    )
