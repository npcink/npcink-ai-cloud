from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial

from . import __version__
from .commands import DOMAINS
from .config import resolve_base_url
from .credentials import resolve_token
from .errors import EXIT_OK, EXIT_UPSTREAM, EXIT_USAGE, CliError
from .http import ApiClient, Transport, UrllibTransport
from .login import login
from .output import CONTRACT_METHOD, CONTRACT_VERSION, Format, render
from .query import query_params, verify_overview, verify_telemetry, verify_window
from .specs import CommandSpec

KeychainLookup = Callable[[str], str] | None


@dataclass(slots=True)
class RuntimeContext:
    environ: Mapping[str, str]
    transport: Transport
    keychain_lookup: KeychainLookup


def build_parser(context: RuntimeContext) -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)
    common.add_argument("--base-url", help="Cloud API base URL")
    common.add_argument(
        "--format",
        choices=("json", "table", "raw", "contract"),
        help="output format (default: json)",
    )
    common.add_argument("--timeout", type=float, help="request timeout seconds")

    parser = argparse.ArgumentParser(
        prog="npcink",
        description="Read-only CLI for the Npcink AI Cloud admin API.",
        parents=[common],
    )
    parser.add_argument("--version", action="version", version=f"npcink {__version__}")
    domains = parser.add_subparsers(dest="domain", required=True)
    discovery = domains.add_parser(
        "capabilities", help="List local read-only command definitions as JSON"
    )
    discovery.add_argument("--format", choices=("json",), default=argparse.SUPPRESS)
    discovery.set_defaults(handler=_capabilities)
    login_parser = domains.add_parser(
        "login", help="Connect this Mac to Cloud", description="Connect this Mac to Cloud."
    )
    login_parser.add_argument(
        "--base-url", default=argparse.SUPPRESS, help="override Cloud API URL"
    )
    login_parser.set_defaults(handler=partial(_login, context))
    for module in DOMAINS:
        specs = module.SPECS
        single_root = len(specs) == 1 and specs[0].name == ""
        domain_parser = domains.add_parser(
            module.DOMAIN,
            help=module.SUMMARY,
            parents=[common] if single_root else [],
        )
        if single_root:
            spec = specs[0]
            _add_spec_arguments(domain_parser, spec)
            domain_parser.set_defaults(handler=partial(_execute, spec, context))
            continue
        commands = domain_parser.add_subparsers(dest="command", required=True)
        for spec in specs:
            command_parser = commands.add_parser(
                spec.name,
                help=spec.summary,
                description=spec.summary,
                parents=[common],
            )
            _add_spec_arguments(command_parser, spec)
            command_parser.set_defaults(handler=partial(_execute, spec, context))
    return parser


def _capabilities(args: argparse.Namespace) -> int:
    if _format(args) != "json":
        raise CliError(
            EXIT_USAGE, "cli.invalid_argument", "capabilities supports --format json only"
        )
    commands = []
    for module in DOMAINS:
        for spec in module.SPECS:
            commands.append(
                {
                    "command": f"{module.DOMAIN} {spec.name}".rstrip(),
                    "summary": spec.summary,
                    "path": spec.path,
                    "method": CONTRACT_METHOD,
                    "fixed_query": dict(spec.fixed_query),
                    "arguments": [
                        {
                            "name": arg.name,
                            "flag": arg.flag,
                            "type": arg.kind,
                            "help": arg.help,
                            "query": arg.query_key,
                            "fixed_query": dict(arg.fixed_query),
                            "minimum": arg.minimum,
                            "maximum": arg.maximum,
                            "choices": arg.choices,
                            "required": arg.mandatory,
                            "requires": arg.requires or None,
                            "conflicts": arg.conflicts,
                        }
                        for arg in spec.args
                    ],
                }
            )
    print(
        json.dumps(
            {
                "cli_version": __version__,
                "contract_version": CONTRACT_VERSION,
                "read_only": True,
                "commands": commands,
            }
        )
    )
    return EXIT_OK


def _login(context: RuntimeContext, args: argparse.Namespace) -> int:
    return login(
        base_url=resolve_base_url(getattr(args, "base_url", ""), environ=context.environ),
        transport=context.transport,
        environ=context.environ,
    )


def _add_spec_arguments(parser: argparse.ArgumentParser, spec: CommandSpec) -> None:
    for arg in spec.args:
        parser.add_argument(
            arg.flag,
            help=arg.help,
            choices=arg.choices or None,
            required=arg.mandatory,
        )


def _execute(spec: CommandSpec, context: RuntimeContext, args: argparse.Namespace) -> int:
    params = query_params(spec, args)
    base_url = resolve_base_url(getattr(args, "base_url", ""), environ=context.environ)
    token = resolve_token(
        base_url=base_url,
        environ=context.environ,
        keychain_lookup=context.keychain_lookup,
    )
    client = ApiClient(base_url, token, context.transport, timeout=getattr(args, "timeout", 30.0))
    request_path = spec.path
    envelope = client.get(request_path, params)
    verify_window(envelope, params)
    if spec.path.endswith("/cli-resources"):
        data = envelope.get("data")
        if (
            not isinstance(data, Mapping)
            or data.get("dataset") != params["dataset"]
            or data.get("scope") != "admin_configuration"
            or data.get("dispatch_guaranteed") is not False
            or not isinstance(data.get("items"), list)
            or not all(isinstance(row, Mapping) for row in data["items"])
        ):
            raise CliError(
                EXIT_UPSTREAM, "cli.scope_mismatch", "Unverified resource view; withheld"
            )
    if spec.name in ("runtime", "runs") and "history_days" not in params:
        verify_telemetry(spec.name, envelope, params)
    if spec.path.endswith("/overview"):
        verify_overview(envelope, params)
    command = str(getattr(args, "domain", ""))
    if getattr(args, "command", None):
        command = f"{command} {args.command}"
    print(
        render(
            envelope,
            _format(args),
            command=command,
            path=request_path,
            params=params,
        )
    )
    return EXIT_OK


def _format(args: argparse.Namespace) -> Format:
    value = str(getattr(args, "format", "json"))
    if value == "table":
        return "table"
    if value == "raw":
        return "raw"
    if value == "contract":
        return "contract"
    return "json"


def run(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    transport: Transport | None = None,
    keychain_lookup: KeychainLookup = None,
) -> int:
    context = RuntimeContext(
        environ=os.environ if environ is None else environ,
        transport=UrllibTransport() if transport is None else transport,
        keychain_lookup=keychain_lookup,
    )
    parser = build_parser(context)
    try:
        args = parser.parse_args(argv)
    except SystemExit as error:
        return EXIT_OK if error.code == 0 else EXIT_USAGE
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return EXIT_USAGE
    try:
        return int(handler(args))
    except CliError as error:
        if args.domain == "login":
            print(error.message, file=sys.stderr)
            return error.exit_code
        print(
            json.dumps(
                {"error_code": error.error_code, "message": error.message, **error.details},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return error.exit_code


def main() -> int:
    return run(sys.argv[1:])
