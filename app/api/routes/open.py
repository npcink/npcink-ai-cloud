from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse

from app.api.auth import get_cloud_services
from app.api.commercial_route_support import get_commercial_service
from app.api.envelope import build_envelope
from app.api.routes.portal import finish_qq_login_callback
from app.core.logging import get_logger
from app.core.redaction import safe_exception_type
from app.domain.commercial.errors import CommercialServiceError
from app.domain.service_settings import resolve_alipay_payment_runtime_config
from app.domain.site_compliance import SiteComplianceAdminService

router = APIRouter(prefix="/open", tags=["open"])
logger = get_logger(__name__)


_ALIPAY_TRADE_STATUSES = frozenset(
    {"WAIT_BUYER_PAY", "TRADE_CLOSED", "TRADE_SUCCESS", "TRADE_FINISHED"}
)


def _is_alipay_refund_notify(raw_event: dict[str, object]) -> bool:
    def supplied(key: str) -> bool:
        return bool(str(raw_event.get(key) or "").strip())

    if any(supplied(key) for key in ("refund_status", "refund_state", "out_refund_no")):
        return True
    if not supplied("out_biz_no"):
        return False
    # Alipay's shared notify format also carries out_biz_no on refund notices.
    # Keep the existing refund path when there is refund evidence or no known
    # trade status; a merchant business number alone must not swallow a payment.
    if any(supplied(key) for key in ("refund_fee", "gmt_refund", "gmt_refund_pay")):
        return True
    return str(raw_event.get("trade_status") or "").strip().upper() not in _ALIPAY_TRADE_STATUSES


def _public_dependency_error(*, surface: str, error: Exception) -> JSONResponse:
    logger.error(
        "public dependency unavailable surface=%s error_type=%s",
        surface,
        safe_exception_type(error),
    )
    return JSONResponse(
        status_code=503,
        content=build_envelope(
            status="error",
            error_code="public.dependency_unavailable",
            message=f"public {surface} is temporarily unavailable",
            data={"surface": surface, "retryable": True},
            revision="public-availability-v1",
        ),
    )


def _not_enabled(
    *,
    error_code: str,
    message: str,
    data: dict[str, Any],
) -> JSONResponse:
    return JSONResponse(
        status_code=501,
        content=build_envelope(
            status="error",
            error_code=error_code,
            message=message,
            data={
                **data,
                "mutation_applied": False,
                "credential_value_exposure": "none",
            },
            revision="m7",
        ),
    )


@router.get("/auth/qq/callback")
async def finish_open_qq_login(
    request: Request,
    code: str = Query(default=""),
    state: str = Query(default=""),
) -> Any:
    return await finish_qq_login_callback(request, code=code, state=state)


@router.get("/plan-catalog")
async def list_open_plan_catalog(request: Request) -> Any:
    try:
        catalog = get_commercial_service(request).list_public_plan_catalog()
    except Exception as error:
        return _public_dependency_error(surface="plan_catalog", error=error)
    return build_envelope(
        status="ok",
        message="public plan catalog loaded",
        data=catalog,
        revision="public-plan-catalog-v2",
    )


@router.get("/compliance")
async def get_open_site_compliance(request: Request) -> Any:
    try:
        services = get_cloud_services(request)
        result = SiteComplianceAdminService(
            services.settings.database_url,
            services.settings,
        ).get_public_projection()
    except Exception as error:
        return _public_dependency_error(surface="compliance", error=error)
    return build_envelope(
        status="ok",
        message="public site compliance loaded",
        data=result,
        revision="public-site-compliance-v1",
    )


@router.get("/auth/wechat/callback")
async def finish_open_wechat_login(
    code: str = Query(default=""),
    state: str = Query(default=""),
) -> Any:
    return _not_enabled(
        error_code="open.wechat_login_not_enabled",
        message="WeChat login callback is reserved but not enabled",
        data={
            "surface": "open_auth_callback",
            "provider": "wechat",
            "callback_kind": "oauth_login",
            "code_received": bool(str(code or "").strip()),
            "state_received": bool(str(state or "").strip()),
        },
    )


@router.post("/payments/alipay/notify")
async def receive_open_alipay_payment_notify(request: Request) -> Any:
    services = get_cloud_services(request)
    alipay_config = resolve_alipay_payment_runtime_config(
        services.settings.database_url,
        services.settings,
    )
    if not alipay_config.get("configured"):
        return _not_enabled(
            error_code="open.alipay_payment_notify_not_enabled",
            message="Alipay payment notify callback is reserved but not enabled",
            data={
                "surface": "open_payment_notify",
                "provider": "alipay",
                "callback_kind": "payment_notify",
            },
        )
    form = await request.form()
    raw_event: dict[str, object] = {str(key): str(value) for key, value in form.multi_items()}
    if not raw_event:
        raw_event = {str(key): str(value) for key, value in request.query_params.items()}
    try:
        service = get_commercial_service(request)
        if _is_alipay_refund_notify(raw_event):
            result = service.process_payment_gateway_refund_callback(
                provider="alipay",
                raw_event=raw_event,
            )
        else:
            result = service.process_payment_gateway_callback(
                provider="alipay",
                raw_event=raw_event,
            )
    except CommercialServiceError:
        return PlainTextResponse("fail", status_code=400)
    if result.get("status") != "succeeded":
        return PlainTextResponse("success")
    return PlainTextResponse("success")


@router.get("/payments/alipay/return")
async def receive_open_alipay_payment_return(request: Request) -> Any:
    services = get_cloud_services(request)
    alipay_config = resolve_alipay_payment_runtime_config(
        services.settings.database_url,
        services.settings,
    )
    if not alipay_config.get("configured"):
        return _not_enabled(
            error_code="open.alipay_payment_return_not_enabled",
            message="Alipay payment return callback is reserved but not enabled",
            data={
                "surface": "open_payment_return",
                "provider": "alipay",
                "callback_kind": "payment_return",
            },
        )
    query = {
        "payment_return": "alipay",
        "out_trade_no": str(request.query_params.get("out_trade_no") or ""),
        "trade_status": str(request.query_params.get("trade_status") or ""),
    }
    target = (
        f"/portal/account?{urlencode({key: value for key, value in query.items() if value})}"
        "#payment-orders"
    )
    return RedirectResponse(target, status_code=303)


@router.post("/payments/wechat/notify")
async def receive_open_wechat_payment_notify() -> Any:
    return _not_enabled(
        error_code="open.wechat_payment_notify_not_enabled",
        message="WeChat Pay notify callback is reserved but not enabled",
        data={
            "surface": "open_payment_notify",
            "provider": "wechat_pay",
            "callback_kind": "payment_notify",
        },
    )
