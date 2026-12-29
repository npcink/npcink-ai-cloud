"""Admin CLI 只读令牌的签发、列表与吊销端点。

全部端点要求平台管理员 cookie 会话（内部 token 由代理注入），
令牌本身不能用于签发或吊销令牌。
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.admin_cli_auth import (
    AdminCliTokenError,
    issue_admin_cli_token,
    list_admin_cli_tokens,
    revoke_admin_cli_token,
)
from app.api.auth import authorize_internal_request, get_cloud_services
from app.api.envelope import build_envelope
from app.core.security import extract_trace_id

router = APIRouter(prefix="/internal/admin/v1/cli-tokens", include_in_schema=False)


def _error_response(
    request: Request,
    *,
    status_code: int,
    error_code: str,
    message: str,
) -> JSONResponse:
    response = JSONResponse(
        status_code=status_code,
        content=build_envelope(
            status="error",
            error_code=error_code,
            message=message,
            data={},
            trace_id=extract_trace_id(request.headers.get("traceparent", "")),
            revision="m6",
        ),
    )
    response.headers["Cache-Control"] = "no-store"
    return response


def _require_platform_admin(request: Request) -> str | JSONResponse:
    actor_kind = str(getattr(request.state, "internal_actor_kind", "") or "")
    actor_ref = str(getattr(request.state, "internal_actor_ref", "") or "")
    if actor_kind != "platform_admin" or not actor_ref:
        return _error_response(
            request,
            status_code=403,
            error_code="admin.cli_token_session_required",
            message="platform admin cookie session is required",
        )
    return actor_ref


async def _read_json_payload(request: Request) -> dict[str, Any] | JSONResponse:
    body = await request.body()
    if not body:
        return {}
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _error_response(
            request,
            status_code=400,
            error_code="admin.cli_token_request_invalid",
            message="request body must be a JSON object",
        )
    if not isinstance(payload, dict):
        return _error_response(
            request,
            status_code=400,
            error_code="admin.cli_token_request_invalid",
            message="request body must be a JSON object",
        )
    return payload


@router.get("")
async def list_admin_cli_tokens_route(request: Request) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    actor = _require_platform_admin(request)
    if isinstance(actor, JSONResponse):
        return actor
    tokens = list_admin_cli_tokens(
        database_url=get_cloud_services(request).settings.database_url,
    )
    response = JSONResponse(
        status_code=200,
        content=build_envelope(
            status="ok",
            message="CLI tokens loaded",
            data={"tokens": tokens},
            trace_id=extract_trace_id(request.headers.get("traceparent", "")),
            revision="m6",
        ),
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("")
async def issue_admin_cli_token_route(request: Request) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    actor = _require_platform_admin(request)
    if isinstance(actor, JSONResponse):
        return actor
    payload = await _read_json_payload(request)
    if isinstance(payload, JSONResponse):
        return payload
    unsupported_fields = sorted(set(payload) - {"label", "resource_read"})
    if unsupported_fields:
        return _error_response(
            request,
            status_code=422,
            error_code="admin.cli_token_request_invalid",
            message="unsupported request fields",
        )
    settings = get_cloud_services(request).settings
    try:
        issued = issue_admin_cli_token(
            database_url=settings.database_url,
            created_by=actor,
            label=payload.get("label", ""),
            resource_read=payload.get("resource_read", False),
            ttl_seconds=settings.admin_cli_token_ttl_seconds,
            max_active=settings.admin_cli_token_max_active,
        )
    except AdminCliTokenError as error:
        return _error_response(
            request,
            status_code=error.status_code,
            error_code=error.error_code,
            message=error.message,
        )
    response = JSONResponse(
        status_code=201,
        content=build_envelope(
            status="ok",
            message="CLI token issued; the plaintext is shown only once",
            data=issued,
            trace_id=extract_trace_id(request.headers.get("traceparent", "")),
            revision="m6",
        ),
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/{token_id}/revoke")
async def revoke_admin_cli_token_route(request: Request, token_id: str) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    actor = _require_platform_admin(request)
    if isinstance(actor, JSONResponse):
        return actor
    try:
        revoked = revoke_admin_cli_token(
            database_url=get_cloud_services(request).settings.database_url,
            token_id=token_id,
            revoked_by=actor,
        )
    except AdminCliTokenError as error:
        return _error_response(
            request,
            status_code=error.status_code,
            error_code=error.error_code,
            message=error.message,
        )
    response = JSONResponse(
        status_code=200,
        content=build_envelope(
            status="ok",
            message="CLI token revoked",
            data=revoked,
            trace_id=extract_trace_id(request.headers.get("traceparent", "")),
            revision="m6",
        ),
    )
    response.headers["Cache-Control"] = "no-store"
    return response
