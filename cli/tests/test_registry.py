from __future__ import annotations

import ast
from pathlib import Path

import pytest
from npcink_cli.app import run
from npcink_cli.commands import DOMAINS

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_PATHS = {
    **{
        f"resources {name}": "/internal/admin/v1/cli-resources"
        for name in ("providers", "models", "profiles", "bindings")
    },
    "overview": "/internal/admin/v1/overview",
    "diagnostics runtime": "/internal/admin/v1/runtime-telemetry",
    "diagnostics runs": "/internal/admin/v1/runtime-telemetry/runs",
    "diagnostics events": "/internal/admin/v1/diagnostic-events",
    "diagnostics feedback": "/internal/admin/v1/agent-feedback",
    "audit events": "/internal/service/audit-events",
    "audit summary": "/internal/service/audit-events/summary",
}


def test_commands_match_the_server_allowlist_and_actual_filters() -> None:
    specs = {
        f"{module.DOMAIN} {spec.name}".rstrip(): spec for module in DOMAINS for spec in module.SPECS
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
    resource_path = next(
        ast.literal_eval(node.value)
        for node in auth.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == "ADMIN_CLI_RESOURCE_READ_PATH"
    )
    ordinary = ast.literal_eval(allowlist.args[0])
    assert resource_path not in ordinary
    assert set(EXPECTED_PATHS.values()) == ordinary | {resource_path}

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
                    assert isinstance(route.func.value, ast.Name)
                    prefix = {"router": "/internal/service", "admin_router": "/internal/admin/v1"}
                    path = prefix[route.func.value.id] + route.args[0].value
                    get_args[path] = {arg.arg for arg in handler.args.args}
    for name, spec in specs.items():
        filters = {arg.query_key for arg in spec.args} | set(dict(spec.fixed_query))
        filters.update(key for arg in spec.args for key, _ in arg.fixed_query)
        assert filters <= get_args[spec.path], name
        assert "include_payload" not in filters, name


def test_every_command_has_help_without_a_token(capsys: pytest.CaptureFixture[str]) -> None:
    for name in EXPECTED_PATHS:
        assert run([*name.split(), "--help"], environ={}) == 0
        assert f"usage: npcink {name}" in capsys.readouterr().out
