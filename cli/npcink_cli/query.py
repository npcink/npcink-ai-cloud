"""Translate read-only CLI filters and verify exact Cloud time windows."""

from __future__ import annotations

import argparse
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

from .commands.diagnostics import MAX_WINDOW_DAYS
from .errors import EXIT_UPSTREAM, EXIT_USAGE, CliError
from .specs import ArgSpec, CommandSpec


def _timestamp(value: object) -> datetime:
    # fromisoformat alone accepts naive dates and normalizes invalid offset minutes.
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]{1,6}0*)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
        value,
    ):
        raise ValueError
    return datetime.fromisoformat(value.upper()).astimezone(UTC)


def _invalid(arg: ArgSpec, message: str, **details: object) -> CliError:
    return CliError(
        EXIT_USAGE, "cli.invalid_argument", f"{arg.flag} {message}", parameter=arg.name, **details
    )


def query_params(spec: CommandSpec, args: argparse.Namespace) -> dict[str, str]:
    params: dict[str, str] = {}
    for arg in spec.args:
        value = getattr(args, arg.name, None)
        if value is None:
            continue
        if not value.strip():
            raise _invalid(arg, "must not be empty")
        if arg.requires and not getattr(args, arg.requires, None):
            raise CliError(
                EXIT_USAGE,
                "cli.argument_required",
                f"{arg.flag} requires --{arg.requires.replace('_', '-')}",
                parameter=arg.name,
                requires=arg.requires,
            )
        for conflict in arg.conflicts:
            if getattr(args, conflict, None) is not None:
                raise _invalid(
                    arg,
                    f"cannot be combined with --{conflict.replace('_', '-')}",
                    conflicts_with=conflict,
                )
        if arg.kind == "int":
            try:
                number = int(value)
            except ValueError:
                raise _invalid(
                    arg, "must be an integer", minimum=arg.minimum, maximum=arg.maximum
                ) from None
            if (arg.minimum is not None and number < arg.minimum) or (
                arg.maximum is not None and number > arg.maximum
            ):
                bounds = (
                    f"{arg.minimum}..{arg.maximum}"
                    if arg.maximum is not None
                    else f">= {arg.minimum}"
                )
                raise _invalid(
                    arg,
                    f"must be an integer in range {bounds}",
                    provided=number,
                    minimum=arg.minimum,
                    maximum=arg.maximum,
                )
            value = str(number)
        params[arg.query_key] = value
        params.update(arg.fixed_query)
    if params.get("dataset") == "health" and "site_id" in params:
        raise CliError(EXIT_USAGE, "cli.invalid_argument", "health is global; omit --site-id")
    if "until" in params:
        for key, flag in (("since", "from"), ("until", "to")):
            try:
                _timestamp(params[key])
            except (ValueError, OverflowError):
                raise CliError(
                    EXIT_USAGE,
                    "cli.invalid_argument",
                    f"--{flag} requires RFC3339 with timezone "
                    "(e.g. 2025-01-01T00:00:00Z; microsecond precision)",
                    parameter=flag,
                ) from None
        start, end = _timestamp(params["since"]), _timestamp(params["until"])
        if not timedelta(0) < end - start <= timedelta(days=MAX_WINDOW_DAYS) or end > datetime.now(
            UTC
        ):
            raise CliError(
                EXIT_USAGE,
                "cli.invalid_argument",
                f"Require --from < --to <= now, at most {MAX_WINDOW_DAYS} days",
                parameter="to",
                maximum_days=MAX_WINDOW_DAYS,
            )
    return params


def verify_window(envelope: Mapping[str, object], params: Mapping[str, str]) -> None:
    if "history_days" in params:
        history = envelope.get("data")
        if (
            not isinstance(history, Mapping)
            or history.get("scope") != "global"
            or history.get("timezone") != "UTC"
            or history.get("history_days") != int(params["history_days"])
            or not isinstance(history.get("days"), list)
            or not isinstance(history.get("missing_days"), list)
        ):
            raise CliError(EXIT_UPSTREAM, "cli.window_mismatch", "Missing UTC daily history")
    if "until" not in params:
        return
    data = envelope.get("data")
    if "dataset" in params:
        if not isinstance(data, Mapping) or not _matches_event_page(data, params):
            raise CliError(EXIT_UPSTREAM, "cli.page_mismatch", "Unverified event page; withheld")
    window = data.get("window") if isinstance(data, Mapping) else None
    for key in ("since", "until"):
        try:
            if isinstance(window, Mapping) and _timestamp(window.get(key)) == _timestamp(
                params[key]
            ):
                continue
        except (ValueError, OverflowError):
            pass
        raise CliError(
            EXIT_UPSTREAM,
            "cli.window_mismatch",
            f"Cloud data.window.{key} missing, invalid or different from --from/--to. "
            "Check Cloud exact-window support; results withheld.",
            field=f"data.window.{key}",
        )


def _matches_event_page(data: Mapping[str, object], params: Mapping[str, str]) -> bool:
    after = int(params.get("after_id", "0"))
    limit = int(params.get("limit", "100"))
    rows = data.get("items")
    if (
        data.get("dataset") != params["dataset"]
        or "site_id" not in data
        or data.get("snapshot") is not False
        or data.get("retained_only") is not True
        or data.get("site_id") != params.get("site_id")
        or data.get("after_id") != after
        or data.get("limit") != limit
        or data.get("order") != "id_desc"
        or not isinstance(rows, list)
        or len(rows) > limit
        or not isinstance(data.get("has_more"), bool)
        or "next_after_id" not in data
    ):
        return False
    clock = {"plugins": "received_at", "health": "measured_at"}.get(params["dataset"], "created_at")
    start, end = _timestamp(params["since"]), _timestamp(params["until"])
    previous = after or 2147483648
    for row in rows:
        if not isinstance(row, Mapping):
            return False
        key = row.get("id")
        if type(key) is not int or not 0 < key < previous:
            return False
        if "site_id" in params and row.get("site_id") != params["site_id"]:
            return False
        try:
            if not start <= _timestamp(row.get(clock)) <= end:
                return False
        except (ValueError, OverflowError):
            return False
        previous = key
    if data["has_more"]:
        return len(rows) == limit and data["next_after_id"] == previous
    return data["next_after_id"] is None
