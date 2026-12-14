from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

ArgKind = Literal["str", "int"]


@dataclass(frozen=True, slots=True)
class ArgSpec:
    name: str
    kind: ArgKind = "str"
    help: str = ""
    requires: str = ""
    choices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CommandSpec:
    name: str
    path: str
    summary: str
    args: tuple[ArgSpec, ...] = ()


class CommandModule(Protocol):
    DOMAIN: str
    SUMMARY: str
    SPECS: tuple[CommandSpec, ...]
