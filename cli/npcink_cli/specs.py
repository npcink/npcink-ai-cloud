from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Protocol

ArgKind = Literal["str", "int", "bool"]
_PLACEHOLDER_PATTERN = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


@dataclass(frozen=True, slots=True)
class ArgSpec:
    name: str
    kind: ArgKind = "str"
    required: bool = False
    help: str = ""
    choices: tuple[str, ...] = ()
    client_only: bool = False


@dataclass(frozen=True, slots=True)
class CommandSpec:
    name: str
    path: str
    summary: str
    args: tuple[ArgSpec, ...] = ()
    binary: bool = False
    alternate_path: str = ""
    alternate_when: str = ""


def path_placeholders(path: str) -> set[str]:
    return set(_PLACEHOLDER_PATTERN.findall(path))


def path_placeholder_order(path: str) -> tuple[str, ...]:
    ordered: list[str] = []
    for name in _PLACEHOLDER_PATTERN.findall(path):
        if name not in ordered:
            ordered.append(name)
    return tuple(ordered)


class CommandModule(Protocol):
    DOMAIN: str
    SUMMARY: str
    SPECS: tuple[CommandSpec, ...]
