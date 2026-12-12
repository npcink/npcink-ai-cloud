from __future__ import annotations

import ast
from pathlib import Path

import pytest
from npcink_cli.app import run
from npcink_cli.commands import DOMAINS

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_PATHS = {
    "overview": "/admin/overview",
    "diagnostics runtime": "/admin/runtime-telemetry",
    "diagnostics runs": "/admin/runtime-telemetry/runs",
    "audit events": "/audit-events",
    "audit summary": "/audit-events/summary",
    "advisor runtime": "/advisor/runtime",
    "advisor commercial": "/advisor/commercial",
    "advisor routing": "/advisor/routing",
    "advisor site-diagnostics": "/advisor/site-diagnostics",
    "advisor operations": "/advisor/operations",
    "advisor ops-summary": "/advisor/ops-summary",
    "advisor ops-summary-preview": "/advisor/ops-summary-preview",
    "advisor ops-summary-history": "/advisor/ops-summary-history",
    "advisor ops-summary-value": "/advisor/ops-summary-value",
}


def test_commands_match_the_server_allowlist_and_actual_filters() -> None:
    specs = {
        f"{module.DOMAIN} {spec.name}".rstrip(): spec
        for module in DOMAINS
        for spec in module.SPECS
    }
    assert {name: spec.path for name, spec in specs.items()} == EXPECTED_PATHS

    auth = ast.parse((REPO_ROOT / "app/api/admin_cli_auth.py").read_text(encoding="utf-8"))
    allowlist = next(
        node.value
        for node in auth.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == "_ADMIN_CLI_READONLY_PATHS"
    )
    assert isinstance(allowlist, ast.Call)
    assert set(EXPECTED_PATHS.values()) == ast.literal_eval(allowlist.args[0])

    service = ast.parse((REPO_ROOT / "app/api/routes/service.py").read_text(encoding="utf-8"))
    get_args: dict[str, set[str]] = {}
    for handler in service.body:
        if isinstance(handler, ast.AsyncFunctionDef):
            for route in handler.decorator_list:
                if (
                    isinstance(route, ast.Call)
                    and isinstance(route.func, ast.Attribute)
                    and route.func.attr == "get"
                    and isinstance(route.args[0], ast.Constant)
                    and isinstance(route.args[0].value, str)
                ):
                    get_args[route.args[0].value] = {arg.arg for arg in handler.args.args}
    for name, spec in specs.items():
        filters = {arg.name for arg in spec.args}
        assert filters <= get_args[spec.path], name
        assert "include_payload" not in filters, name


def test_every_command_has_help_without_a_token(capsys: pytest.CaptureFixture[str]) -> None:
    for name in EXPECTED_PATHS:
        assert run([*name.split(), "--help"], environ={}) == 0
        assert f"usage: npcink {name}" in capsys.readouterr().out
