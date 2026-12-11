from __future__ import annotations

from collections.abc import Mapping

from npcink_cli.app import RuntimeContext, build_parser
from npcink_cli.commands import DOMAINS
from npcink_cli.http import ApiResponse
from npcink_cli.specs import CommandSpec

EXPECTED_COMMANDS = {
    "overview",
    "diagnostics runtime",
    "diagnostics runs",
    "usage runtime",
    "usage quality",
    "observability plugin",
    "observability plugin-history",
    "observability media",
    "observability vector",
    "feedback agent",
    "feedback workflow-metadata",
    "audit events",
    "audit summary",
    "accounts list",
    "accounts get",
    "accounts quota",
    "accounts credit-ledger",
    "accounts subscription",
    "accounts payment-orders",
    "access list",
    "access audit",
    "sites list",
    "sites get",
    "support list",
    "support get",
    "support attachment",
    "subscriptions list",
    "subscriptions get",
    "coverage queue",
    "plans list",
    "plans get",
    "credit-packs list",
    "economics usage",
    "economics revenue",
    "ai-resources status",
    "providers list",
    "providers preflight",
    "models references",
    "runtime-profiles list",
    "runtime-profiles probes",
    "vector profile",
    "settings get",
    "compliance get",
    "advisor runtime",
    "advisor commercial",
    "advisor routing",
    "advisor site-diagnostics",
    "advisor operations",
    "advisor ops-summary",
    "media audio-jobs",
    "media image-source-metrics",
}


class _Transport:
    def get(
        self,
        url: str,
        headers: Mapping[str, str],
        timeout: float,
    ) -> ApiResponse:
        raise AssertionError("registry tests must not issue requests")


def _specs() -> list[tuple[str, CommandSpec]]:
    entries: list[tuple[str, CommandSpec]] = []
    for module in DOMAINS:
        for spec in module.SPECS:
            name = module.DOMAIN if not spec.name else f"{module.DOMAIN} {spec.name}"
            entries.append((name, spec))
    return entries


def test_commands_match_the_inventory_mapping() -> None:
    names = {name for name, _spec in _specs()}
    assert names == EXPECTED_COMMANDS
    assert len(names) == 51


def test_every_command_is_reachable_from_the_parser() -> None:
    context = RuntimeContext(
        environ={},
        transport=_Transport(),
        keychain_lookup=None,
    )
    parser = build_parser(context)
    for name, _spec in _specs():
        parts = name.split()
        with_help = [*parts, "--help"]
        try:
            parser.parse_args(with_help)
        except SystemExit as error:  # argparse help exits cleanly
            assert error.code == 0, name


def test_every_path_is_read_only_and_inside_the_admin_surface() -> None:
    allowed_prefixes = ("/admin/", "/advisor/", "/audit-events")
    for name, spec in _specs():
        assert spec.path.startswith(allowed_prefixes), name
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            assert method not in spec.path, name
        assert "operations/" not in spec.path, name
        assert "/adjustments/" not in spec.path, name
