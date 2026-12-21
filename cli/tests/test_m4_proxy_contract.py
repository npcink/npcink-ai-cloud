from __future__ import annotations

import re
from pathlib import Path

from npcink_cli.commands import DOMAINS

REPO_ROOT = Path(__file__).resolve().parents[2]
PREFIX = "/internal/admin/v1"


def test_m4_proxy_only_forwards_cli_bearer_gets_for_the_registered_routes() -> None:
    config = (REPO_ROOT / "deploy/nginx.m4-preview.conf").read_text(encoding="utf-8")
    start = config.index('    location ~ "^/internal/(')
    end = config.index("\n    }", start)
    location = config[start:end]
    pattern = re.compile(location.split('"', 2)[1])
    cli_paths = {spec.path for module in DOMAINS for spec in module.SPECS}
    for path in cli_paths:
        assert pattern.fullmatch(path), path
        assert not pattern.fullmatch(f"{path}/"), path
        assert not pattern.fullmatch(f"{path}/more"), path
    for path in (
        "/internal/health",
        "/internal/service/admin/overview",
        "/v1/agent-feedback/events",
        "/v1/agent-feedback/summary",
        f"{PREFIX}/overview-extra",
        f"{PREFIX}/agent-feedback-extra",
        f"{PREFIX}/agent-workflow-metadata",
        f"{PREFIX}/editor-assist-quality",
        f"{PREFIX}/editor-adoption",
        f"{PREFIX}/cli-tokens",
        f"{PREFIX}/accounts",
        f"{PREFIX}/provider-connections",
        f"{PREFIX}/advisor/ops-summary",
    ):
        assert not pattern.fullmatch(path), path
    assert "if ($request_method != GET) {\n            return 405;" in location
    assert (
        'if ($http_authorization !~ "^Bearer npcink_cli_ro_[A-Za-z0-9_-]+$") {'
        "\n            return 401;"
    ) in location
    assert "proxy_pass_request_headers off;" in location
    assert "proxy_pass_request_body off;" in location
    assert re.findall(r"proxy_set_header (\S+)", location) == [
        "Host",
        "Authorization",
        "Content-Length",
    ]
    assert "location /internal/ {\n        return 404;" in config
