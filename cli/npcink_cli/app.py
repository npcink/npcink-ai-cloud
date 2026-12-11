from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from .commands import DOMAINS
from .config import resolve_base_url
from .credentials import resolve_token
from .errors import EXIT_OK, EXIT_USAGE, CliError
from .http import ApiClient, Transport, UrllibTransport
from .output import Format, render
from .specs import CommandSpec, path_placeholder_order, path_placeholders

KeychainLookup = Callable[[str], str] | None
SERVICE_PATH_PREFIX = "/internal/service"


@dataclass(slots=True)
class RuntimeContext:
    environ: Mapping[str, str]
    transport: Transport
    keychain_lookup: KeychainLookup


def build_parser(context: RuntimeContext) -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--base-url", default="", help="Cloud API base URL")
    common.add_argument(
        "--format",
        choices=("json", "table", "raw"),
        default="json",
        help="output format (default: json)",
    )
    common.add_argument("--timeout", type=float, default=30.0, help="request timeout seconds")
    common.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="extra query parameter; repeatable",
    )

    parser = argparse.ArgumentParser(
        prog="npcink",
        description="Read-only CLI for the Npcink AI Cloud admin API.",
        parents=[common],
    )
    domains = parser.add_subparsers(dest="domain", required=True)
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


def _add_spec_arguments(parser: argparse.ArgumentParser, spec: CommandSpec) -> None:
    placeholders = path_placeholders(spec.path)
    declared = {arg.name: arg for arg in spec.args}
    for name in path_placeholder_order(spec.path):
        arg = declared.get(name)
        parser.add_argument(name, help=arg.help if arg else "")
    for arg in spec.args:
        if arg.name in placeholders:
            continue
        option = f"--{arg.name.replace('_', '-')}"
        if arg.kind == "bool":
            parser.add_argument(
                option,
                dest=arg.name,
                action="store_true",
                default=None,
                help=arg.help,
            )
            continue
        parser.add_argument(
            option,
            dest=arg.name,
            required=arg.required,
            choices=arg.choices or None,
            type=int if arg.kind == "int" else str,
            help=arg.help,
        )


def _execute(spec: CommandSpec, context: RuntimeContext, args: argparse.Namespace) -> int:
    base_url = resolve_base_url(args.base_url, environ=context.environ)
    token = resolve_token(
        base_url=base_url,
        environ=context.environ,
        keychain_lookup=context.keychain_lookup,
    )
    client = ApiClient(base_url, token, context.transport, timeout=float(args.timeout))
    path = _resolve_path(spec, args)
    placeholders = path_placeholders(path)
    for name in placeholders:
        path = path.replace(f"{{{name}}}", str(getattr(args, name)))
    path = f"{SERVICE_PATH_PREFIX}{path}"
    params = _query_params(spec, args, placeholders)
    if spec.binary:
        return _download(client, path, params, args)
    envelope = client.get(path, params)
    print(render(envelope, _format(args)))
    return EXIT_OK


def _resolve_path(spec: CommandSpec, args: argparse.Namespace) -> str:
    if spec.alternate_path and getattr(args, spec.alternate_when, None):
        return spec.alternate_path
    return spec.path


def _query_params(
    spec: CommandSpec,
    args: argparse.Namespace,
    placeholders: set[str],
) -> dict[str, str]:
    params: dict[str, str] = {}
    for arg in spec.args:
        if arg.name in placeholders or arg.client_only:
            continue
        value = getattr(args, arg.name, None)
        if value is None:
            continue
        if arg.kind == "bool":
            if value:
                params[arg.name] = "true"
            continue
        params[arg.name] = str(value)
    for item in getattr(args, "param", []) or []:
        key, separator, value = str(item).partition("=")
        if not separator or not key.strip():
            raise CliError(EXIT_USAGE, "cli.param_invalid", "--param must be KEY=VALUE")
        params[key.strip()] = value
    return params


def _download(
    client: ApiClient,
    path: str,
    params: Mapping[str, str],
    args: argparse.Namespace,
) -> int:
    output_file = str(getattr(args, "output_file", "") or "").strip()
    if not output_file:
        raise CliError(EXIT_USAGE, "cli.output_file_missing", "--output-file is required")
    body, headers = client.get_raw(path, params)
    target = Path(output_file).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(body)
    print(
        json.dumps(
            {
                "saved": str(target),
                "bytes": len(body),
                "content_type": headers.get("Content-Type", ""),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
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
        return int(error.code or EXIT_USAGE)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return EXIT_USAGE
    try:
        return int(handler(args))
    except CliError as error:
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
