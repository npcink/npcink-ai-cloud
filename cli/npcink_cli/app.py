from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial

from .commands import DOMAINS
from .config import resolve_base_url
from .credentials import resolve_token
from .errors import EXIT_OK, EXIT_USAGE, CliError
from .http import ApiClient, Transport, UrllibTransport
from .login import login
from .output import Format, render
from .specs import CommandSpec

KeychainLookup = Callable[[str], str] | None
SERVICE_PATH_PREFIX = "/internal/service"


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
        choices=("json", "table", "raw"),
        help="output format (default: json)",
    )
    common.add_argument("--timeout", type=float, help="request timeout seconds")

    parser = argparse.ArgumentParser(
        prog="npcink",
        description="Read-only CLI for the Npcink AI Cloud admin API.",
        parents=[common],
    )
    domains = parser.add_subparsers(dest="domain", required=True)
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


def _login(context: RuntimeContext, args: argparse.Namespace) -> int:
    return login(
        base_url=resolve_base_url(getattr(args, "base_url", ""), environ=context.environ),
        transport=context.transport,
        environ=context.environ,
    )


def _add_spec_arguments(parser: argparse.ArgumentParser, spec: CommandSpec) -> None:
    for arg in spec.args:
        parser.add_argument(
            f"--{arg.name.replace('_', '-')}",
            type=int if arg.kind == "int" else str,
            help=arg.help,
            choices=arg.choices or None,
        )


def _execute(spec: CommandSpec, context: RuntimeContext, args: argparse.Namespace) -> int:
    for arg in spec.args:
        if arg.requires and getattr(args, arg.name, None) is not None:
            if not getattr(args, arg.requires, ""):
                raise CliError(
                    EXIT_USAGE,
                    "cli.argument_required",
                    f"--{arg.name.replace('_', '-')} requires --{arg.requires.replace('_', '-')}",
                )
    base_url = resolve_base_url(getattr(args, "base_url", ""), environ=context.environ)
    token = resolve_token(
        base_url=base_url,
        environ=context.environ,
        keychain_lookup=context.keychain_lookup,
    )
    client = ApiClient(base_url, token, context.transport, timeout=getattr(args, "timeout", 30.0))
    params = {
        arg.name: str(value)
        for arg in spec.args
        if (value := getattr(args, arg.name, None)) is not None
    }
    envelope = client.get(f"{SERVICE_PATH_PREFIX}{spec.path}", params)
    print(render(envelope, _format(args)))
    return EXIT_OK


def _format(args: argparse.Namespace) -> Format:
    value = str(getattr(args, "format", "json"))
    if value == "table":
        return "table"
    if value == "raw":
        return "raw"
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
                {"error_code": error.error_code, "message": error.message},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return error.exit_code


def main() -> int:
    return run(sys.argv[1:])
