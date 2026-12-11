from __future__ import annotations

import pytest
from npcink_cli.credentials import resolve_token, validate_token
from npcink_cli.errors import CliError

TOKEN = "npcink_cli_ro_demo_token"


def test_environment_token_takes_precedence_over_keychain() -> None:
    calls: list[str] = []

    def lookup(base_url: str) -> str:
        calls.append(base_url)
        return "npcink_cli_ro_keychain"

    token = resolve_token(
        base_url="http://example.test",
        environ={"NPCINK_CLOUD_TOKEN": TOKEN},
        platform="darwin",
        keychain_lookup=lookup,
    )
    assert token == TOKEN
    assert calls == []


def test_keychain_is_used_on_macos_when_environment_is_empty() -> None:
    token = resolve_token(
        base_url="http://example.test",
        environ={},
        platform="darwin",
        keychain_lookup=lambda _base_url: TOKEN,
    )
    assert token == TOKEN


def test_missing_or_invalid_tokens_fail_with_usage_error() -> None:
    with pytest.raises(CliError) as missing:
        resolve_token(
            base_url="http://example.test",
            environ={},
            platform="linux",
        )
    assert missing.value.error_code == "cli.token_missing"

    with pytest.raises(CliError) as invalid:
        validate_token("bearer-not-a-cli-token")
    assert invalid.value.error_code == "cli.token_invalid"
