from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping

from .errors import EXIT_USAGE, CliError

TOKEN_ENV = "NPCINK_CLOUD_TOKEN"
KEYCHAIN_SERVICE = "npcink-cloud-cli"
SECURITY_TOOL = "/usr/bin/security"
TOKEN_PREFIX = "npcink_cli_ro_"


def validate_token(token: str) -> str:
    normalized = token.strip()
    if not re.fullmatch(rf"{TOKEN_PREFIX}[A-Za-z0-9_-]+", normalized):
        raise CliError(
            EXIT_USAGE,
            "cli.token_invalid",
            "请粘贴 Cloud 生成的只读 Token。",
        )
    return normalized


def resolve_token(
    *,
    base_url: str,
    environ: Mapping[str, str] | None = None,
    platform: str | None = None,
    keychain_lookup: Callable[[str], str] | None = None,
) -> str:
    environment = os.environ if environ is None else environ
    env_token = str(environment.get(TOKEN_ENV, "")).strip()
    if env_token:
        return validate_token(env_token)
    current_platform = sys.platform if platform is None else platform
    if current_platform == "darwin":
        lookup = _keychain_lookup if keychain_lookup is None else keychain_lookup
        token = lookup(base_url).strip()
        if token:
            return validate_token(token)
    raise CliError(
        EXIT_USAGE,
        "cli.token_missing",
        (
            "在你的终端运行 npcink login 连接 Cloud。"
            if current_platform == "darwin"
            else f"set {TOKEN_ENV} from your secret store"
        ),
    )


def _keychain_lookup(base_url: str) -> str:
    result = subprocess.run(
        [
            SECURITY_TOOL,
            "find-generic-password",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            base_url,
            "-w",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout if result.returncode == 0 else ""


def save_keychain_token(base_url: str, token: str) -> None:
    """Use security's stdin command channel, not the process argument list."""
    # Interactive security does not persist command history. Even its output
    # stays private: never pass through an error that could echo input.
    token_hex = token.encode().hex()
    account = json.dumps(base_url, ensure_ascii=False)
    command = f"add-generic-password -U -s {KEYCHAIN_SERVICE} -a {account} -X {token_hex}\n"
    try:
        result = subprocess.run(
            [SECURITY_TOOL, "-q", "-i"],
            input=command,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        if result.returncode == 0:
            return
    except (OSError, subprocess.TimeoutExpired):
        pass
    raise CliError(
        EXIT_USAGE, "cli.keychain_write_failed", "无法保存令牌。请解锁 Mac 钥匙串后重试。"
    )
