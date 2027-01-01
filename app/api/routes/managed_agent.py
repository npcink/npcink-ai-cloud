"""Signed Cloud runtime endpoint, only when the host explicitly supplies a client."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import ExitStack, asynccontextmanager, contextmanager
from dataclasses import dataclass, field, replace
from logging import getLogger
from os import getpid
from threading import Event, Lock
from time import monotonic
from typing import Any

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from app.adapters.providers.base import ProviderExecutionError
from app.adapters.providers.zhipu_managed import ZhipuReplay
from app.api.auth import authorize_public_request, get_cloud_services
from app.api.envelope import build_envelope
from app.core.config import Settings
from app.core.runtime_config import production_runtime_enabled
from app.core.security import RequestAuthContext
from app.domain.runtime.errors import RuntimeErrorBase
from app.domain.runtime.managed_agent import Step, _digest, advance, managed_run_id
from app.domain.runtime.zhipu_dispatch import ZhipuManaged, trusted_step

daily_router = APIRouter()
router = APIRouter()
_HOST_LOCK = Lock()
_PATH = "/v1/runtime/managed-agent"


def _allowed(environment: str, client: ZhipuReplay) -> bool:
    return (
        type(client) is ZhipuReplay
        and environment in {"test", "development"}
        and not production_runtime_enabled()
    )


def mount_isolated_trial(app: FastAPI, client: ZhipuReplay) -> None:
    # Older supervised hosts mount after construction. Keep their dependency
    # local to this application even if another app shares the original services.
    with _HOST_LOCK:
        services = app.state.services
        if services.managed_agent is not None or hasattr(app.state, "managed_dispatch"):
            raise ValueError("Managed agent already mounted")
        validate_client(services.settings.environment, client)
        app.state.services = replace(services, managed_agent=client)
        app.include_router(router)


def validate_client(environment: str, client: ZhipuReplay) -> None:
    if not _allowed(environment, client):
        raise ValueError("Trial requires isolated test host")


@router.post(_PATH, include_in_schema=False)
async def managed_agent(request: Request) -> JSONResponse:
    return await _signed_step(request, _replay)


@daily_router.post(_PATH, include_in_schema=False)
async def daily_agent(request: Request) -> JSONResponse:
    return await _signed_step(request, _daily)


def _daily(request: Request, auth: RequestAuthContext, step: Step) -> dict:
    settings = get_cloud_services(request).settings
    assignment = settings.managed_binding
    if (
        not assignment
        or settings.environment != "development"
        or production_runtime_enabled()
        or (auth.site_id, auth.key_id, step.actor)
        != (assignment.site_id, assignment.key_id, assignment.actor)
    ):
        raise _disabled()
    try:
        adapter = ZhipuManaged(
            settings=settings,
            run_id=managed_run_id(auth.site_id, step.task_id),
            site_id=auth.site_id,
            agent_id=assignment.agent_id,
            environment_id=assignment.environment_id,
            approved_task=step.task,
            account_revision=assignment.account_revision,
            max_cny=1.0,
        )
        try:
            return trusted_step(settings, adapter, auth, step, 5)
        finally:
            adapter.close()
    except (ValueError, ProviderExecutionError):
        raise _disabled() from None


def _replay(request: Request, auth: RequestAuthContext, step: Step) -> dict:
    services = get_cloud_services(request)
    client = services.managed_agent
    settings = services.settings
    if (
        client is None
        or not _allowed(settings.environment, client)
        or (settings.environment == "development" and client.grant is None)
    ):
        raise _disabled()
    return advance(settings, client, auth, step, client.grant)


def _disabled() -> RuntimeErrorBase:
    return RuntimeErrorBase(403, "managed_agent.disabled", "Pilot unavailable")


async def _host_request(request: Request) -> JSONResponse:
    # Capture this grant before authentication. An in-flight request must never
    # move to the next grant when the supervisor closes the previous one.
    handler = request.app.state.managed_dispatch
    if handler is None:
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    return await handler(request)


class BrowserAllowance(BaseModel):
    """Explicit private-host delegation, never parsed from the signed task body."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    browser_tasks: int = Field(ge=1, le=3)
    seconds: int = Field(ge=180, le=3600)


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ManagedApproval:
    """One startup in the issuing process, never inherited by forked workers."""

    site_id: str
    key_id: str
    actor: str
    approved_task: str | BrowserAllowance
    agent_id: str
    environment_id: str
    account_revision: str
    max_cny: float
    delivery_credits: int
    _pid: int = field(default_factory=getpid, init=False)
    _expires: float = field(default_factory=lambda: monotonic() + 120, init=False)
    _used: Lock = field(default_factory=Lock, init=False)

    @asynccontextmanager
    async def lifespan(self, app: FastAPI) -> AsyncIterator[None]:
        if getpid() != self._pid or monotonic() >= self._expires or not self._used.acquire(False):
            raise ValueError("Expired or consumed managed approval")
        revoked = Event()
        stack = ExitStack()
        stack.enter_context(
            approved_host_app(
                app,
                revoked=revoked,
                site_id=self.site_id,
                key_id=self.key_id,
                actor=self.actor,
                approved_task=self.approved_task,
                agent_id=self.agent_id,
                environment_id=self.environment_id,
                account_revision=self.account_revision,
                max_cny=self.max_cny,
                delivery_credits=self.delivery_credits,
                start_deadline=self._expires,
            )
        )
        try:
            yield
        finally:
            # Refuse queued dispatches before waiting for a worker or the in-flight lock.
            revoked.set()
            await run_in_threadpool(stack.close)


@contextmanager
def approved_host_app(app: FastAPI, **approval: Any) -> Iterator[FastAPI]:
    """Install once on the existing development app, before serving requests."""
    services = app.state.services
    installed = False
    try:
        with approved_host_step(services.settings, **approval) as handler:
            with _HOST_LOCK:
                if services.managed_agent is not None or getattr(
                    app.state, "managed_dispatch", None
                ):
                    raise ValueError("Managed agent already mounted")
                if not hasattr(app.state, "managed_dispatch"):
                    if any(getattr(route, "path", None) == _PATH for route in app.routes):
                        raise ValueError("Managed agent route conflict")
                    app.state.managed_dispatch = None
                    try:
                        app.add_api_route(
                            _PATH, _host_request, methods=["POST"], include_in_schema=False
                        )
                    except Exception:
                        del app.state.managed_dispatch
                        raise
                app.state.managed_dispatch = handler
                installed = True
            yield app
    finally:
        # Do not admit the next grant until the previous transport is closed.
        if installed:
            with _HOST_LOCK:
                app.state.managed_dispatch = None


@contextmanager
def approved_host_step(
    settings: Settings,
    *,
    site_id: str,
    key_id: str,
    actor: str,
    approved_task: str | BrowserAllowance,
    agent_id: str,
    environment_id: str,
    account_revision: str,
    max_cny: float,
    delivery_credits: int,
    start_deadline: float | None = None,
    revoked: Event | None = None,
) -> Iterator[Callable[[Request], Awaitable[JSONResponse]]]:
    """Private host only. No public registration, request-selected provider or replay fallback."""
    if settings.environment != "development" or production_runtime_enabled():
        raise ValueError("Isolated development host required")
    allowance = approved_task if isinstance(approved_task, BrowserAllowance) else None
    if allowance and (max_cny != 1 or delivery_credits != 5):
        raise ValueError("Invalid browser allowance")
    adapters: dict[str, ZhipuManaged] = {}
    questions: set[str] = set()
    closed = False
    lock = Lock()
    issued = monotonic()
    if start_deadline is not None:
        issued = min(issued, start_deadline - 120)
    # Leave a full execution deadline after the last browser start.
    expires = issued + (allowance.seconds - 120 if allowance else 120)

    def dispatch(request: Request, auth: RequestAuthContext, step: Step) -> dict:
        services = get_cloud_services(request)
        with lock:
            adapter = adapters.get(step.task_id)
            if (
                closed
                or (revoked is not None and revoked.is_set())
                or services.settings is not settings
                or services.managed_agent is not None
                or settings.environment != "development"
                or production_runtime_enabled()
                or settings.commercial_emergency_stop
                # Cached adapters can predate fee admission; they do not prove a run exists.
                or (
                    monotonic() >= expires
                    and (adapter is None or (allowance and step.action == "start"))
                )
                or (auth.site_id, auth.key_id, step.actor) != (site_id, key_id, actor)
                or (not allowance and step.action == "start" and step.task != approved_task)
                or (allowance and monotonic() >= expires + 120)
            ):
                raise _disabled()
            try:
                if adapter is None:
                    if (
                        step.action != "start"
                        or not step.task
                        or len(adapters) >= (allowance.browser_tasks if allowance else 1)
                    ):
                        raise _disabled()
                    if allowance and _digest(step.task) in questions:
                        raise _disabled()
                    adapter = ZhipuManaged(
                        settings=settings,
                        run_id=managed_run_id(site_id, step.task_id),
                        site_id=site_id,
                        agent_id=agent_id,
                        environment_id=environment_id,
                        approved_task=step.task,
                        account_revision=account_revision,
                        max_cny=max_cny,
                    )
                    adapters[step.task_id] = adapter
                    questions.add(_digest(step.task))
                return trusted_step(settings, adapter, auth, step, delivery_credits)
            except (ValueError, ProviderExecutionError):
                raise _disabled() from None

    async def handle(request: Request) -> JSONResponse:
        return await _signed_step(request, dispatch)

    try:
        yield handle
    finally:
        with lock:
            closed = True
            for adapter in adapters.values():
                adapter.close()
                try:
                    adapter.finish_waiting()
                except Exception:
                    # No SQL parameters or grant data in logs. The stale-run worker is the backstop.
                    getLogger(__name__).error("Managed wait cleanup failed; check stale runs")


async def _signed_step(
    request: Request, dispatch: Callable[[Request, RequestAuthContext, Step], dict]
) -> JSONResponse:
    auth = await authorize_public_request(
        request,
        require_idempotency=True,
        required_scope="runtime:execute",
        max_body_bytes=96 * 1024,
    )
    if isinstance(auth, JSONResponse):
        return auth
    try:
        if get_cloud_services(request).settings.commercial_emergency_stop:
            raise _disabled()
        step = Step.model_validate_json(await request.body())
        data = await run_in_threadpool(dispatch, request, auth, step)
    except (ValidationError, RuntimeErrorBase) as error:
        status, code = (400, "managed_agent.invalid_request")
        if isinstance(error, RuntimeErrorBase):
            status, code = error.status_code, error.error_code
        return JSONResponse(
            build_envelope(status="error", error_code=code, trace_id=auth.trace_id),
            status_code=status,
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse(
        build_envelope(status="ok", data=data, trace_id=auth.trace_id),
        headers={"Cache-Control": "no-store"},
    )
