from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Literal

Format = Literal["json", "table", "raw"]

MAX_CELL_WIDTH = 48


def render(envelope: Mapping[str, object], format_name: Format) -> str:
    if format_name == "raw":
        return json.dumps(envelope, ensure_ascii=False, indent=2)
    data = envelope.get("data")
    if format_name == "table":
        return render_table(data)
    return json.dumps(data, ensure_ascii=False, indent=2)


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
