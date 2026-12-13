from __future__ import annotations

import io
import json
import threading
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from npcink_cli.app import run

TOKEN = "npcink_cli_ro_fake_server"


class _Handler(BaseHTTPRequestHandler):
    seen: dict[str, Any] = {}

    def do_GET(self) -> None:  # noqa: N802 - http.server requires this name
        type(self).seen = {
            "method": "GET",
            "path": self.path,
            "authorization": self.headers.get("Authorization", ""),
        }
        if self.path.startswith("/redirect/"):
            self.send_response(302)
            self.send_header("Location", "/unconfigured")
            self.end_headers()
            return
        body = json.dumps(
            {
                "status": "ok",
                "message": "",
                "error_code": "",
                "data": {"ready": True, "source": "fake-server"},
                "meta": {"trace_id": "", "revision": "m6"},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


def test_cli_talks_only_get_to_a_local_fake_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Loopback requests carry the token directly, even with a proxy configured.
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    monkeypatch.setenv("no_proxy", "")
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        output = io.StringIO()
        with redirect_stdout(output):
            exit_code = run(
                ["overview", "--base-url", base_url],
                environ={"NPCINK_CLOUD_TOKEN": TOKEN},
            )
        assert exit_code == 0
        assert json.loads(output.getvalue())["source"] == "fake-server"
        assert _Handler.seen["method"] == "GET"
        assert _Handler.seen["path"] == "/internal/service/admin/overview"
        assert _Handler.seen["authorization"] == f"Bearer {TOKEN}"
    finally:
        server.shutdown()
        server.server_close()


def test_cli_requires_the_final_api_url(capsys: pytest.CaptureFixture[str]) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}/redirect"
        assert run(["overview", "--base-url", base_url], environ={"NPCINK_CLOUD_TOKEN": TOKEN}) == 5
        assert json.loads(capsys.readouterr().err)["error_code"] == "cli.redirect_refused"
        assert _Handler.seen["path"] == "/redirect/internal/service/admin/overview"
    finally:
        server.shutdown()
        server.server_close()
