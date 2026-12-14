from __future__ import annotations

import importlib
import json
import subprocess
import sys
import warnings
from collections.abc import Mapping

import pytest
from npcink_cli import credentials
from npcink_cli.app import run
from npcink_cli.config import DEFAULT_BASE_URL
from npcink_cli.errors import CliError
from npcink_cli.http import ApiResponse

login_module = importlib.import_module("npcink_cli.login")
TOKEN = "npcink_cli_ro_example"


class Transport:
    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.urls: list[str] = []

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> ApiResponse:
        assert headers["Authorization"] == f"Bearer {TOKEN}"
        self.urls.append(url)
        body = (
            {"status": "ok", "data": {"read": True}}
            if self.status == 200
            else {"status": "error", "message": TOKEN, "error_code": TOKEN}
        )
        return ApiResponse(self.status, {}, json.dumps(body).encode())


def test_login_verifies_before_store_and_next_command_needs_no_options(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    t = Transport()
    saved: dict[str, str] = {}
    target = f"{DEFAULT_BASE_URL}/internal/service/admin/overview"

    def save(base: str, value: str) -> None:
        assert t.urls == [target]
        saved[base] = value

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(login_module, "_read_token", lambda: f"  {TOKEN}  ")
    monkeypatch.setattr(login_module, "save_keychain_token", save)
    assert run(["login"], environ={}, transport=t) == 0
    assert saved == {DEFAULT_BASE_URL: TOKEN}
    captured = capsys.readouterr()
    assert "M4 开发环境" in captured.err
    assert "已连接" in captured.out
    assert TOKEN not in captured.err + captured.out
    assert run(["overview"], environ={}, transport=t, keychain_lookup=saved.__getitem__) == 0
    assert t.urls == [target, target]
    assert json.loads(capsys.readouterr().out) == {"read": True}


@pytest.mark.parametrize(("status", "exit_code"), [(302, 5), (401, 3), (429, 4), (502, 5)])
def test_unsuccessful_login_does_not_replace_credentials_or_echo_upstream(
    status: int,
    exit_code: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(login_module, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(
        login_module, "save_keychain_token", lambda *_: pytest.fail("must not save")
    )
    assert run(["login"], environ={}, transport=Transport(status)) == exit_code
    captured = capsys.readouterr()
    assert "已连接" not in captured.out
    assert TOKEN not in captured.err + captured.out


@pytest.mark.parametrize("url", ["http://cloud.example", "https://user:pass@cloud.example", "https://[::1"])
def test_unsafe_login_target_is_rejected_before_prompt(
    url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(login_module, "_read_token", lambda: pytest.fail("must not prompt"))
    t = Transport()
    assert run(["login", "--base-url", url], environ={}, transport=t) == 2
    assert t.urls == []
    assert "user:pass" not in capsys.readouterr().err


def test_getpass_cannot_fall_back_to_echoing_input(monkeypatch: pytest.MonkeyPatch) -> None:
    def fallback(prompt: str) -> str:
        warnings.warn("could not hide input", login_module.getpass.GetPassWarning, stacklevel=2)
        pytest.fail("fall-through to echoed input")

    monkeypatch.setattr(login_module.getpass, "getpass", fallback)
    with pytest.raises(CliError) as error:
        login_module._read_token()
    assert error.value.error_code == "cli.terminal_required"


def test_keychain_writer_uses_stdin_and_reports_only_sanitized_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def write(
        argv: list[str], *, input: str, **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        assert argv == ["/usr/bin/security", "-q", "-i"]
        assert input == (
            f'add-generic-password -U -s npcink-cloud-cli -a "{DEFAULT_BASE_URL}" '
            f'-X {TOKEN.encode().hex()}\n'
        )
        return subprocess.CompletedProcess(argv, 1, TOKEN, TOKEN)

    monkeypatch.setattr(credentials.subprocess, "run", write)
    with pytest.raises(CliError) as error:
        credentials.save_keychain_token(DEFAULT_BASE_URL, TOKEN)
    assert error.value.error_code == "cli.keychain_write_failed"
    assert TOKEN not in str(error.value)
