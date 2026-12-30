"""Admin CLI 只读令牌：签发、吊销与请求侧校验。

边界（P1a）：
- 令牌只保存 SHA-256 哈希，明文仅在签发响应中出现一次。
- 首期 scope 固定为 ``read_only``；任何写方法或未显式登记的白名单路径一律 403。
- 白名单显式登记、禁止通配；确认类 GET 端点不在白名单内。
- 每次通过校验的调用写入审计；审计失败只记录告警，不阻断主流程。
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Final

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy import case, func, select
from sqlalchemy.exc import SQLAlchemyError

from app.api.auth import get_cloud_services
from app.api.envelope import build_envelope
from app.core.db import get_session
from app.core.logging import get_logger
from app.core.models import (
    ADMIN_API_TOKEN_SCOPE_READ_ONLY,
    ADMIN_API_TOKEN_STATUS_ACTIVE,
    ADMIN_API_TOKEN_STATUS_REVOKED,
    AdminApiToken,
    ServiceAuditEvent,
)
from app.core.security import (
    RequestAuthError,
    _enforce_short_window_rate_limit,
    _reserve_replay_receipt,
    extract_trace_id,
    resolve_client_scope_id,
)

logger = get_logger(__name__)

ADMIN_CLI_TOKEN_HEADER: Final = "Authorization"
ADMIN_CLI_BEARER_PREFIX: Final = "bearer "
ADMIN_CLI_TOKEN_PREFIX: Final = "npcink_cli_ro_"
ADMIN_CLI_TOKEN_ID_PREFIX: Final = "admintok_"
ADMIN_CLI_RATE_SCOPE_KIND: Final = "admin_cli_token"
ADMIN_CLI_RATE_WINDOW_SECONDS: Final = 60
ADMIN_CLI_AUDIT_SCOPE_KIND: Final = "admin_cli_token"
ADMIN_CLI_LABEL_MAX_LENGTH: Final = 64
ADMIN_CLI_RESOURCE_READ_PATH: Final = "/internal/admin/v1/cli-resources"

# Read existing diagnostic evidence and audit metadata only.
_ADMIN_CLI_READONLY_PATHS: Final[frozenset[str]] = frozenset(
    {
        "/internal/admin/v1/overview",
        "/internal/admin/v1/runtime-telemetry",
        "/internal/admin/v1/runtime-telemetry/runs",
        "/internal/admin/v1/agent-feedback",
        "/internal/admin/v1/diagnostic-events",
        "/internal/service/audit-events",
        "/internal/service/audit-events/summary",
    }
)


class AdminCliCredentialAbsent:
    """标记请求未携带 CLI 令牌，交由既有内部 token 校验继续处理。"""


CLI_CREDENTIAL_ABSENT: Final = AdminCliCredentialAbsent()


class AdminCliTokenError(ValueError):
    def __init__(self, status_code: int, error_code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.message = message


def hash_admin_cli_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _isoformat(value: datetime | None) -> str | None:
    if value is None:
        return None
    return _as_utc(value).isoformat().replace("+00:00", "Z")


def is_admin_cli_readonly_path(path: str) -> bool:
    return path in _ADMIN_CLI_READONLY_PATHS


def _error_response(
    request: Request,
    *,
    status_code: int,
    error_code: str,
    message: str,
    retry_after_seconds: int = 0,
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
    if retry_after_seconds > 0:
        response.headers["Retry-After"] = str(retry_after_seconds)
    return response


def _normalize_label(value: object) -> str:
    if not isinstance(value, str):
        return ""
    printable = "".join(char for char in value if char.isprintable())
    return printable.strip()[:ADMIN_CLI_LABEL_MAX_LENGTH]


def _new_token_material() -> tuple[str, str, str]:
    token = f"{ADMIN_CLI_TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
    token_id = f"{ADMIN_CLI_TOKEN_ID_PREFIX}{secrets.token_hex(8)}"
    return token, token_id, hash_admin_cli_token(token)


def _record_audit_event(
    *,
    database_url: str,
    event_kind: str,
    outcome: str,
    token_id: str,
    actor_ref: str,
    method: str = "",
    path: str = "",
    trace_id: str = "",
    payload: dict[str, object] | None = None,
) -> None:
    """审计写入失败不得阻断主流程。"""
    try:
        with get_session(database_url) as session:
            session.add(
                ServiceAuditEvent(
                    scope_kind=ADMIN_CLI_AUDIT_SCOPE_KIND,
                    scope_id=token_id,
                    event_kind=event_kind,
                    outcome=outcome,
                    method=method or None,
                    path=path[:255] if path else None,
                    trace_id=trace_id[:64] if trace_id else None,
                    actor_kind=ADMIN_CLI_AUDIT_SCOPE_KIND,
                    actor_ref=actor_ref,
                    payload_json=dict(payload or {}),
                )
            )
            session.commit()
    except SQLAlchemyError:
        logger.warning("admin_cli_token_audit_write_failed", extra={"event_kind": event_kind})
    except Exception:  # 审计是旁路，任何异常都不得阻断主流程
        logger.warning("admin_cli_token_audit_write_error", extra={"event_kind": event_kind})


def issue_admin_cli_token(
    *,
    database_url: str,
    created_by: str,
    label: object = "",
    resource_read: bool = False,
    ttl_seconds: int,
    max_active: int,
) -> dict[str, object]:
    now = datetime.now(UTC)
    if not isinstance(resource_read, bool):
        raise AdminCliTokenError(
            422, "admin.cli_token_request_invalid", "resource_read must be a boolean"
        )
    normalized_label = _normalize_label(label)
    with get_session(database_url) as session:
        active_count = int(
            session.scalar(
                select(func.count())
                .select_from(AdminApiToken)
                .where(
                    AdminApiToken.status == ADMIN_API_TOKEN_STATUS_ACTIVE,
                    AdminApiToken.expires_at > now,
                )
            )
            or 0
        )
        if active_count >= max_active:
            raise AdminCliTokenError(
                409,
                "admin.cli_token_limit_reached",
                "active CLI token limit reached",
            )
        token, token_id, token_hash = _new_token_material()
        expires_at = now + timedelta(seconds=max(300, int(ttl_seconds)))
        session.add(
            AdminApiToken(
                token_id=token_id,
                token_hash=token_hash,
                label=normalized_label,
                scope=ADMIN_API_TOKEN_SCOPE_READ_ONLY,
                resource_read=resource_read,
                status=ADMIN_API_TOKEN_STATUS_ACTIVE,
                created_by=created_by,
                created_at=now,
                expires_at=expires_at,
            )
        )
        session.commit()
    _record_audit_event(
        database_url=database_url,
        event_kind="admin_cli_token.issue",
        outcome="success",
        token_id=token_id,
        actor_ref=created_by,
        method="POST",
        path="/internal/admin/v1/cli-tokens",
        payload={
            "label": normalized_label,
            "expires_at": _isoformat(expires_at),
            "resource_read": resource_read,
        },
    )
    return {
        "token": token,
        "token_id": token_id,
        "label": normalized_label,
        "scope": ADMIN_API_TOKEN_SCOPE_READ_ONLY,
        "resource_read": resource_read,
        "status": ADMIN_API_TOKEN_STATUS_ACTIVE,
        "created_at": _isoformat(now),
        "expires_at": _isoformat(expires_at),
    }


def revoke_admin_cli_token(
    *,
    database_url: str,
    token_id: str,
    revoked_by: str,
) -> dict[str, object]:
    now = datetime.now(UTC)
    with get_session(database_url) as session:
        record = session.get(AdminApiToken, token_id)
        if record is None:
            raise AdminCliTokenError(
                404,
                "admin.cli_token_not_found",
                "CLI token not found",
            )
        if record.status != ADMIN_API_TOKEN_STATUS_REVOKED:
            record.status = ADMIN_API_TOKEN_STATUS_REVOKED
            record.revoked_at = now
            record.revoked_by = revoked_by
            session.commit()
    _record_audit_event(
        database_url=database_url,
        event_kind="admin_cli_token.revoke",
        outcome="success",
        token_id=token_id,
        actor_ref=revoked_by,
        method="POST",
        path=f"/internal/admin/v1/cli-tokens/{token_id}/revoke",
    )
    return {"token_id": token_id, "status": ADMIN_API_TOKEN_STATUS_REVOKED}


def list_admin_cli_tokens(*, database_url: str) -> list[dict[str, object]]:
    now = datetime.now(UTC)
    # Management must see active credentials even after history reaches the list limit.
    active = (AdminApiToken.status == ADMIN_API_TOKEN_STATUS_ACTIVE) & (
        AdminApiToken.expires_at > now
    )
    with get_session(database_url) as session:
        records = list(
            session.scalars(
                select(AdminApiToken)
                .order_by(
                    case((active, 0), else_=1),
                    AdminApiToken.created_at.desc(),
                    AdminApiToken.token_id,
                )
                .limit(200)
            )
        )
        return [
            {
                "token_id": record.token_id,
                "label": record.label,
                "scope": record.scope,
                "resource_read": record.resource_read,
                "status": (
                    record.status
                    if record.status == ADMIN_API_TOKEN_STATUS_REVOKED
                    else (
                        ADMIN_API_TOKEN_STATUS_ACTIVE
                        if _as_utc(record.expires_at) > now
                        else "expired"
                    )
                ),
                "created_by": record.created_by,
                "created_at": _isoformat(record.created_at),
                "expires_at": _isoformat(record.expires_at),
                "revoked_at": _isoformat(record.revoked_at),
                "revoked_by": record.revoked_by,
                "last_used_at": _isoformat(record.last_used_at),
                "last_used_ip": record.last_used_ip,
            }
            for record in records
        ]


def authorize_admin_cli_readonly_request(
    request: Request,
) -> JSONResponse | None | AdminCliCredentialAbsent:
    """校验只读 CLI 令牌。

    - 未携带本体系令牌时返回 CLI_CREDENTIAL_ABSENT，既有内部 token 流程不变。
    - 校验通过返回 None（与 authorize_internal_request 的约定一致）。
    - 任何失败返回 JSONResponse。
    """
    authorization = request.headers.get(ADMIN_CLI_TOKEN_HEADER, "").strip()
    if not authorization.lower().startswith(ADMIN_CLI_BEARER_PREFIX):
        return CLI_CREDENTIAL_ABSENT
    token = authorization[len(ADMIN_CLI_BEARER_PREFIX) :].strip()
    if not token.startswith(ADMIN_CLI_TOKEN_PREFIX):
        return CLI_CREDENTIAL_ABSENT

    if request.method.upper() != "GET":
        return _error_response(
            request,
            status_code=403,
            error_code="auth.admin_cli_token_read_only",
            message="read-only CLI token cannot call write endpoints",
        )
    resource_request = request.url.path == ADMIN_CLI_RESOURCE_READ_PATH
    if not resource_request and not is_admin_cli_readonly_path(request.url.path):
        return _error_response(
            request,
            status_code=403,
            error_code="auth.admin_cli_token_route_forbidden",
            message="route is not exposed to read-only CLI tokens",
        )

    service_path = request.url.path
    if (
        service_path == "/internal/service/audit-events"
        and "include_payload" in request.query_params
    ):
        return _error_response(
            request,
            status_code=403,
            error_code="auth.admin_cli_token_audit_payload_forbidden",
            message="CLI tokens can read audit metadata only; omit include_payload",
        )
    if service_path == "/internal/admin/v1/agent-feedback" and (
        set(request.query_params) - {"window_hours", "site_id"}
    ):
        return _error_response(
            request,
            status_code=403,
            error_code="auth.admin_cli_token_feedback_query_forbidden",
            message="CLI tokens can read feedback summaries with window_hours and site_id only",
        )

    services = get_cloud_services(request)
    database_url = services.settings.database_url
    trace_id = extract_trace_id(request.headers.get("traceparent", ""))
    now = datetime.now(UTC)
    client_scope_id = resolve_client_scope_id(request)
    token_hash = hash_admin_cli_token(token)

    def audit(outcome: str, token_id: str) -> None:
        # Record only the bounded resource kind, never arbitrary query values.
        dataset = request.query_params.get("dataset") if resource_request else None
        _record_audit_event(
            database_url=database_url,
            event_kind="admin_cli_token.access",
            outcome=outcome,
            token_id=token_id,
            actor_ref=token_id,
            method=request.method,
            path=request.url.path,
            trace_id=trace_id,
            payload=(
                {"dataset": dataset}
                if dataset in {"models", "providers", "profiles", "bindings"}
                else None
            ),
        )

    validated_token_id = ""
    denial: tuple[str, JSONResponse] | None = None
    rate_limit_error: RequestAuthError | None = None

    try:
        with get_session(database_url) as session:
            record = session.scalar(
                select(AdminApiToken).where(AdminApiToken.token_hash == token_hash)
            )
            if record is None:
                return _error_response(
                    request,
                    status_code=401,
                    error_code="auth.admin_cli_token_invalid",
                    message="invalid CLI token",
                )
            validated_token_id = record.token_id
            if record.status != ADMIN_API_TOKEN_STATUS_ACTIVE:
                denial = (
                    "revoked",
                    _error_response(
                        request,
                        status_code=401,
                        error_code="auth.admin_cli_token_revoked",
                        message="CLI token has been revoked",
                    ),
                )
            elif _as_utc(record.expires_at) <= now:
                denial = (
                    "expired",
                    _error_response(
                        request,
                        status_code=401,
                        error_code="auth.admin_cli_token_expired",
                        message="CLI token has expired",
                    ),
                )
            elif resource_request and not record.resource_read:
                denial = (
                    "forbidden",
                    _error_response(
                        request,
                        status_code=403,
                        error_code="auth.admin_cli_token_route_forbidden",
                        message="CLI token lacks resource_read permission",
                    ),
                )
            else:
                try:
                    _enforce_short_window_rate_limit(
                        session=session,
                        scope_kind=ADMIN_CLI_RATE_SCOPE_KIND,
                        scope_id=record.token_id,
                        now=now,
                        window_seconds=ADMIN_CLI_RATE_WINDOW_SECONDS,
                        max_requests=services.settings.admin_cli_token_rate_limit_per_minute,
                    )
                except RequestAuthError as error:
                    rate_limit_error = error
                else:
                    _reserve_replay_receipt(
                        session=session,
                        scope_kind=ADMIN_CLI_RATE_SCOPE_KIND,
                        scope_id=record.token_id,
                        replay_key=f"cli_{secrets.token_hex(16)}",
                        method=request.method,
                        path=request.url.path,
                        trace_id=trace_id,
                        now=now,
                        ttl_seconds=ADMIN_CLI_RATE_WINDOW_SECONDS,
                    )
                    record.last_used_at = now
                    record.last_used_ip = client_scope_id
                    session.commit()
    except SQLAlchemyError:
        return _error_response(
            request,
            status_code=503,
            error_code="auth.admin_cli_token_unavailable",
            message="CLI token verification unavailable",
        )

    if denial is not None:
        outcome, response = denial
        audit(outcome, validated_token_id)
        return response
    if rate_limit_error is not None:
        audit("rate_limited", validated_token_id)
        return _error_response(
            request,
            status_code=429,
            error_code="auth.admin_cli_token_rate_limited",
            message=rate_limit_error.message,
            retry_after_seconds=rate_limit_error.retry_after_seconds,
        )

    request.state.internal_actor_kind = "admin_cli_token"
    request.state.internal_actor_ref = validated_token_id
    audit("success", validated_token_id)
    return None
