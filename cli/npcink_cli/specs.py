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
    minimum: int | None = None
    maximum: int | None = None
    conflicts: tuple[str, ...] = ()
    query_name: str = ""
    mandatory: bool = False
    fixed_query: tuple[tuple[str, str], ...] = ()

    @property
    def flag(self) -> str:
        return "--" + self.name.replace("_", "-")

    @property
    def query_key(self) -> str:
        return self.query_name or self.name


@dataclass(frozen=True, slots=True)
class CommandSpec:
    name: str
    path: str
    summary: str
    args: tuple[ArgSpec, ...] = ()
    fixed_query: tuple[tuple[str, str], ...] = ()


class CommandModule(Protocol):
    DOMAIN: str
    SUMMARY: str
    SPECS: tuple[CommandSpec, ...]
