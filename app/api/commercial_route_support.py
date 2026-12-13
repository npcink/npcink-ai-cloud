from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse

from app.api.auth import get_cloud_services
from app.api.envelope import build_envelope
from app.core.security import extract_trace_id
from app.domain.commercial.audit_context import ServiceAuditContext
from app.domain.commercial.errors import CommercialServiceError
from app.domain.commercial.service import CommercialService


def get_commercial_service(request: Request) -> CommercialService:
    services = get_cloud_services(request)
    return CommercialService(services.settings.database_url, settings=services.settings)


def service_error_response(
    error: CommercialServiceError,
    *,
    request: Request | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=error.status_code,
        content=build_envelope(
            status="error",
            error_code=error.error_code,
            message=error.message,
            data=error.data,
            trace_id=(
                extract_trace_id(request.headers.get("traceparent", ""))
                if request is not None
                else ""
            ),
            revision="m6",
        ),
    )


def build_audit_context(request: Request) -> ServiceAuditContext:
    return ServiceAuditContext(
        trace_id=extract_trace_id(request.headers.get("traceparent", "")),
        idempotency_key=request.headers.get("Idempotency-Key", "").strip(),
        method=request.method,
        path=request.url.path,
        actor_kind=str(getattr(request.state, "internal_actor_kind", "internal_token")),
        actor_ref=str(getattr(request.state, "internal_actor_ref", "internal")),
    )
