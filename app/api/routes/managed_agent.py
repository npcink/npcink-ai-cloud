"""Signed Cloud runtime endpoint, with separate resource-bound and offline transports."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from threading import Lock

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.adapters.providers.base import ProviderExecutionError
from app.adapters.providers.zhipu_managed import ZhipuReplay
from app.api.auth import authorize_public_request, get_cloud_services
from app.api.envelope import build_envelope
from app.core.runtime_config import production_runtime_enabled
from app.core.security import RequestAuthContext
from app.domain.runtime.errors import RuntimeErrorBase
from app.domain.runtime.managed_agent import Step, advance, managed_run_id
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
    # Offline fixtures can mount after construction. Keep their dependency
    # local to this application even if another app shares the original services.
    with _HOST_LOCK:
        services = app.state.services
        if services.managed_agent is not None or services.settings.managed_binding is not None:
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
    return RuntimeErrorBase(403, "managed_agent.disabled", "Managed Agent unavailable")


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
