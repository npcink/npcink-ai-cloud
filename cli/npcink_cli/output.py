from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Literal

Format = Literal["json", "table", "raw", "contract"]

MAX_CELL_WIDTH = 48
CONTRACT_VERSION = "npcink.cli.response.v1"
CONTRACT_METHOD = "GET"
CONTRACT_PATH_PREFIX = ("/internal/admin/v1/", "/internal/service/")


def render(
    envelope: Mapping[str, object],
    format_name: Format,
    *,
    command: str = "",
    path: str = "",
    params: Mapping[str, str] | None = None,
) -> str:
    if format_name == "contract":
        return json.dumps(
            build_contract_payload(
                envelope,
                command=command,
                path=path,
                params=params or {},
            ),
            ensure_ascii=False,
            indent=2,
        )
    if format_name == "raw":
        return json.dumps(envelope, ensure_ascii=False, indent=2)
    data = envelope.get("data")
    if format_name == "table":
        return render_table(data)
    return json.dumps(data, ensure_ascii=False, indent=2)


def build_contract_payload(
    envelope: Mapping[str, object],
    *,
    command: str,
    path: str,
    params: Mapping[str, str],
) -> dict[str, object]:
    """Build the additive, machine-oriented CLI response contract.

    ``json`` remains the historical data-only output. This contract keeps the
    response envelope together with the exact request scope so a local AI can
    cite what was actually queried without parsing shell arguments.
    """
    if not command.strip():
        raise ValueError("contract command must not be empty")
    if not path.startswith(CONTRACT_PATH_PREFIX) or "?" in path:
        raise ValueError("contract path must be a restricted service path without a query")
    if any(not str(key).strip() or not isinstance(value, str) for key, value in params.items()):
        raise ValueError("contract query keys and values must be non-empty strings")
    meta = envelope.get("meta")
    data = envelope.get("data")
    return {
        "contract_version": CONTRACT_VERSION,
        "received_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "command": command,
        "request": {"method": CONTRACT_METHOD, "path": path, "query": dict(params)},
        "status": str(envelope.get("status") or ""),
        "error_code": str(envelope.get("error_code") or ""),
        "message": str(envelope.get("message") or ""),
        "data": data if isinstance(data, Mapping) else {},
        "meta": meta if isinstance(meta, Mapping) else {},
    }


def render_table(data: object) -> str:
    rows = _extract_rows(data)
    if rows is not None:
        return _render_rows(rows)
    if isinstance(data, Mapping):
        pairs = [(str(key), _scalar(value)) for key, value in data.items()]
        width = max((len(key) for key, _ in pairs), default=0)
        return "\n".join(f"{key.ljust(width)}  {value}" for key, value in pairs)
    return json.dumps(data, ensure_ascii=False, indent=2)


def _extract_rows(data: object) -> list[Mapping[str, object]] | None:
    if isinstance(data, list) and all(isinstance(item, Mapping) for item in data):
        return list(data)
    if isinstance(data, Mapping):
        list_values = [value for value in data.values() if isinstance(value, list)]
        if len(list_values) == 1 and all(isinstance(item, Mapping) for item in list_values[0]):
            return list(list_values[0])
    return None


def _render_rows(rows: Sequence[Mapping[str, object]]) -> str:
    if not rows:
        return "(empty)"
    columns: list[str] = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(str(key))
    table = [[_scalar(row.get(column)) for column in columns] for row in rows]
    widths = [
        min(
            MAX_CELL_WIDTH,
            max(len(column), *(len(row[index]) for row in table)),
        )
        for index, column in enumerate(columns)
    ]
    lines = [
        "  ".join(column.ljust(widths[index]) for index, column in enumerate(columns)),
        "  ".join("-" * width for width in widths),
    ]
    for cells in table:
        lines.append(
            "  ".join(
                _truncate(cell, widths[index]).ljust(widths[index])
                for index, cell in enumerate(cells)
            )
        )
    return "\n".join(lines)


def _scalar(value: object) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (str, int, float)):
        return str(value)
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _truncate(value: str, width: int) -> str:
    if len(value) <= width:
        return value
    if width <= 3:
        return value[:width]
    return value[: width - 3] + "..."
