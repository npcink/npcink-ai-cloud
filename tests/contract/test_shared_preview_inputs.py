"""119 still tracks the proxy, overlay and frontend startup inputs."""

import os
import re
import subprocess
import textwrap
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ROOT / "docker-compose.m4-preview.yml"
PREVIEW_PROXY = ROOT / "deploy" / "nginx.m4-preview.conf"
PROVIDER_TIMEOUT_SECONDS = 45
DEV_COMPOSE = ROOT / "docker-compose.dev.yml"


@pytest.mark.parametrize(
    ("mode", "build_exit", "expected_exit", "expected_calls"),
    [
        ("production", 0, 0, ["build", "serve"]),
        ("production", 42, 42, ["build"]),
        ("development", 0, 0, ["dev"]),
        ("invalid", 0, 64, []),
    ],
)
def test_m4_frontend_start_builds_before_serving_and_fails_closed(
    tmp_path: Path,
    mode: str,
    build_exit: int,
    expected_exit: int,
    expected_calls: list[str],
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    calls = tmp_path / "calls.txt"
    fake_node = fake_bin / "node"
    fake_node.write_text(
        textwrap.dedent(
            """\
            #!/bin/sh
            set -eu
            case "$*" in
                'node_modules/next/dist/bin/next build --webpack')
                    test "$NODE_ENV" = production
                    test ! -e .next/dev/types/validator.ts
                    echo build >> "$CALLS"
                    test "$BUILD_EXIT" = 0 || exit "$BUILD_EXIT"
                    mkdir -p .next/standalone/frontend .next/static
                    touch .next/standalone/frontend/server.js
                    echo asset > .next/static/client.js
                    ;;
                '.next/standalone/frontend/server.js')
                    test "$NODE_ENV" = production
                    test "$HOSTNAME" = 0.0.0.0
                    test "$PORT" = 3000
                    test -f .next/standalone/frontend/.next/static/client.js
                    test -f .next/standalone/frontend/public/favicon.ico
                    echo serve >> "$CALLS"
                    ;;
                'node_modules/next/dist/bin/next dev --webpack -H 0.0.0.0')
                    test "$NODE_ENV" = development
                    echo dev >> "$CALLS"
                    ;;
                *) exit 99 ;;
            esac
            """
        ),
        encoding="utf-8",
    )
    fake_node.chmod(0o755)
    dev = tmp_path / ".next/dev"
    (dev / "types").mkdir(parents=True)
    validator = dev / "types/validator.ts"
    validator.write_text('import "../../../src/app/removed/page.js";', encoding="utf-8")
    (dev / "keep").touch()
    (tmp_path / "public").mkdir()
    (tmp_path / "public" / "favicon.ico").write_text("icon", encoding="utf-8")
    completed = subprocess.run(
        ["sh", str(ROOT / "frontend/scripts/m4-preview-start.sh"), mode],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{fake_bin}:{os.environ['PATH']}",
            "CALLS": str(calls),
            "BUILD_EXIT": str(build_exit),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == expected_exit, completed.stderr
    assert (calls.read_text().splitlines() if calls.exists() else []) == expected_calls
    assert (dev / "keep").exists()
    assert validator.exists() == (mode != "production")


def test_m4_preview_frontend_responses_cannot_reuse_stale_candidate_assets() -> None:
    proxy = PREVIEW_PROXY.read_text(encoding="utf-8")

    assert "gzip on;" in proxy
    assert "gzip_vary on;" in proxy
    assert "application/javascript" in proxy
    assert "text/css" in proxy

    for location in ("location /_next/ {", "location /api/ {", "location / {"):
        block = proxy.split(location, 1)[1].split("\n    }", 1)[0]
        assert "proxy_hide_header Cache-Control;" in block
        assert "proxy_hide_header Expires;" in block
        assert (
            'add_header Cache-Control "no-store, no-cache, must-revalidate, max-age=0" always;'
            in block
        )
        assert 'add_header Pragma "no-cache" always;' in block
        assert 'add_header Expires "0" always;' in block


def test_m4_proxy_preserves_client_authority_for_both_dev_entry_routes() -> None:
    preview_proxy = PREVIEW_PROXY.read_text(encoding="utf-8")
    entry = preview_proxy.split("location ~ ^/(admin|portal)/dev-entry$ {", 1)[1].split("}", 1)[0]
    assert "proxy_set_header Host $http_host;" in entry
    assert "proxy_set_header X-Forwarded-Host $http_host;" in entry
    assert "proxy_set_header Upgrade" not in entry
    assert "proxy_pass http://$npcink_ai_cloud_frontend;" in entry


def test_m4_overlay_is_loopback_only_and_starts_the_complete_runtime() -> None:
    overlay = OVERLAY.read_text(encoding="utf-8")
    base = (ROOT / "docker-compose.dev.yml").read_text(encoding="utf-8")

    for binding in (
        "127.0.0.1:${NPCINK_CLOUD_M4_PORT:-8010}:8080",
        "127.0.0.1:${NPCINK_CLOUD_M4_POSTGRES_PORT:-15433}:5432",
        "127.0.0.1:${NPCINK_CLOUD_M4_REDIS_PORT:-16380}:6379",
    ):
        assert binding in overlay

    assert "0.0.0.0:" not in overlay
    preview_proxy = PREVIEW_PROXY.read_text(encoding="utf-8")
    open_redirect = preview_proxy.split("location = /open {", 1)[1].split("}", 1)[0]
    assert "absolute_redirect off;" in open_redirect
    assert "return 301 /open/$is_args$args;" in open_redirect
    assert "npcink-ai-cloud-runtime:m4-dev" in overlay
    assert "npcink-ai-cloud-frontend:m4-dev" in overlay
    assert "NEXT_PUBLIC_ENV: development" in overlay
    assert "NPCINK_CLOUD_FRONTEND_REVISION: ${NPCINK_CLOUD_FRONTEND_REVISION:-unknown}" in overlay
    assert (
        "NEXT_PUBLIC_MINI_DEV_HOST_ALLOWLIST: "
        "${NPCINK_CLOUD_M4_MINI_DEV_HOST_ALLOWLIST:-127.0.0.1,localhost}" in overlay
    )
    assert (
        "NPCINK_CLOUD_FRONTEND_DEV_HOST_ALLOWLIST: "
        "${NPCINK_CLOUD_M4_FRONTEND_DEV_HOST_ALLOWLIST:-127.0.0.1,localhost}" in overlay
    )
    assert "NPCINK_CLOUD_SETUP_STATE_OVERRIDE: complete" in overlay
    assert (
        overlay.count(
            "NPCINK_CLOUD_SERVICE_SETTINGS_ENCRYPTION_KEY_ID: "
            "${NPCINK_CLOUD_SERVICE_SETTINGS_ENCRYPTION_KEY_ID:-m4-preview-service-v1}"
        )
        == 4
    )
    assert '"node"' in overlay
    assert '"scripts/m4-preview-start.sh"' in overlay
    assert "${NPCINK_CLOUD_M4_FRONTEND_MODE:-production}" in overlay
    assert "start_period: 5m" in overlay
    for service in (
        "postgres",
        "redis",
        "api",
        "frontend",
        "proxy",
        "worker",
        "callback-worker",
        "ops-worker",
    ):
        assert f"  {service}:" in base
    assert base.count("restart: unless-stopped") == 8


def test_drain_does_not_change_the_inline_admission_lease() -> None:
    models = (ROOT / "app" / "domain" / "runtime" / "models.py").read_text()
    assert "RUNTIME_INLINE_RUN_LEASE_SECONDS = 180" in models


def test_m4_api_graceful_shutdown_outlasts_the_provider_timeout() -> None:
    class _Loader(yaml.SafeLoader):
        pass

    _Loader.add_constructor("!override", lambda loader, node: loader.construct_sequence(node))
    overlay = yaml.load(OVERLAY.read_text(), Loader=_Loader)  # noqa: S506 - SafeLoader subclass
    api = overlay["services"]["api"]
    graceful = int(re.search(r"--timeout-graceful-shutdown (\d+)", api["command"]).group(1))
    grace_period = int(str(api["stop_grace_period"]).rstrip("s"))
    assert graceful > PROVIDER_TIMEOUT_SECONDS
    assert grace_period > graceful, "Docker must not SIGKILL before uvicorn finishes draining"
    # The overlay keeps the dev reload contract; only the shutdown budget differs.
    for flag in ("--reload-dir app", "--reload-dir migrations", "--reload-exclude app/workers/*"):
        assert flag in api["command"]
    assert "--timeout-graceful-shutdown 5" in DEV_COMPOSE.read_text()
