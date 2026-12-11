from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable, Mapping

from .errors import EXIT_USAGE, CliError

TOKEN_ENV = "NPCINK_CLOUD_TOKEN"
KEYCHAIN_SERVICE = "npcink-cloud-cli"
TOKEN_PREFIX = "npcink_cli_ro_"


def validate_token(token: str) -> str:
    normalized = token.strip()
    if not normalized.startswith(TOKEN_PREFIX):
        raise CliError(
            EXIT_USAGE,
            "cli.token_invalid",
            f"token must start with {TOKEN_PREFIX!r}",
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
        f"set {TOKEN_ENV} or store the token in the macOS keychain service {KEYCHAIN_SERVICE!r}",
    )


def _keychain_lookup(base_url: str) -> str:
    result = subprocess.run(
        [
            "security",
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


def keychain_import_hint(*, base_url: str) -> str:
    return (
        f"security add-generic-password -U -s {KEYCHAIN_SERVICE} "
        f"-a {base_url} -w <token>"
    )
