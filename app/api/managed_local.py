"""One supervised development grant on the existing 119 API. No HTTP control plane."""

import asyncio
import os
import secrets
import socket
import struct
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from tempfile import TemporaryDirectory
from typing import Annotated

from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, Field

from app.api.routes.managed_agent import BrowserAllowance, ManagedApproval
from app.core.deployment_identity import DeploymentIdentity
from app.core.runtime_config import production_runtime_enabled

_WINDOW_SECONDS = 120


class _Grant(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    challenge: str
    site_id: str = Field(pattern=r"^site_127-0-0-1_p18020$")
    key_id: str = Field(min_length=1, max_length=191)
    actor: str = Field(pattern=r"^[0-9a-f]{64}$")
    approved_task: Annotated[str, Field(min_length=1, max_length=1000)] | BrowserAllowance
    agent_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    environment_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    account_revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    max_cny: float = Field(gt=0, le=1)
    delivery_credits: int = Field(ge=5, le=5)


def _eligible(app: FastAPI) -> bool:
    identity = DeploymentIdentity.from_settings(app.state.services.settings)
    return (
        sys.platform == "linux"
        and os.getpid() == 1
        and os.geteuid() != 0
        and not production_runtime_enabled()
        and identity.environment == "development"
        and identity.release == "119-candidate"
        and identity.source_revision != "unknown"
        and not identity.source_dirty
        and app.state.services.managed_agent is None
    )


def _same_user(writer: asyncio.StreamWriter) -> bool:
    sock = writer.get_extra_info("socket")
    peercred = getattr(socket, "SO_PEERCRED", None)
    if peercred is None:
        return False
    pid, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, peercred, 12))
    return pid > 1 and uid == os.geteuid()


@asynccontextmanager
async def supervised(app: FastAPI) -> AsyncIterator[None]:
    if not _eligible(app):
        yield
        return
    closing = False
    active: set[asyncio.Task[None]] = set()

    async def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        try:
            if closing or active or task is None or not _same_user(writer):
                return
            active.add(task)
            challenge = secrets.token_hex(32)
            writer.write(challenge.encode() + b"\n")
            async with asyncio.timeout(5):
                line = await reader.readuntil(b"\n")
            grant = _Grant.model_validate_json(line)
            if (
                grant.challenge != challenge
                or not _eligible(app)
                or app.state.services.settings.commercial_emergency_stop
            ):
                return
            approval = ManagedApproval(
                **grant.model_dump(exclude={"challenge", "approved_task"}),
                approved_task=grant.approved_task,
            )
            ttl = (
                grant.approved_task.seconds
                if isinstance(grant.approved_task, BrowserAllowance)
                else _WINDOW_SECONDS
            )
            async with approval.lifespan(app), asyncio.timeout(ttl):
                writer.write(b"ready\n")
                await writer.drain()
                await reader.read(1)  # EOF or any byte revokes. Never renew on traffic.
        except (
            OSError,
            ValueError,
            TimeoutError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
        ):
            return  # Do not log grant contents, including validation errors.
        finally:
            if task is not None:
                active.discard(task)
            writer.close()

    with TemporaryDirectory(prefix="npcink-approval-", dir="/tmp") as directory:
        async with await asyncio.start_unix_server(accept, f"{directory}/control", limit=8192):
            try:
                yield
            finally:
                closing = True
                for pending in active:
                    pending.cancel()
                await asyncio.gather(*active, return_exceptions=True)
