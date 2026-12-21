from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.auth import authorize_public_request, get_cloud_services
from app.api.envelope import build_envelope
from app.domain.usage.service import (
    UsageProfileNotFoundError,
    UsageService,
)

router = APIRouter(tags=["stats"])


def _get_usage_service(request: Request) -> UsageService:
    services = get_cloud_services(request)
    return UsageService(services.settings.database_url)


@router.get("/v1/stats/profiles/{profile_id}")
async def get_profile_stats(
    request: Request,
    profile_id: str,
) -> Any:
    auth = await authorize_public_request(
        request,
        require_idempotency=False,
        required_scope="stats:read",
    )
    if isinstance(auth, JSONResponse):
        return auth

    service = _get_usage_service(request)

    try:
        result = service.get_profile_stats(profile_id, site_id=auth.site_id)
    except UsageProfileNotFoundError as error:
        return JSONResponse(
            status_code=404,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                data={"profile_id": profile_id},
                revision="m3",
            ),
        )

    return build_envelope(
        status="ok",
        message="profile stats loaded",
        data=result,
        revision="m3",
    )


@router.get("/v1/usage/summary")
async def get_usage_summary(request: Request) -> Any:
    auth = await authorize_public_request(
        request,
        require_idempotency=False,
        required_scope="stats:read",
    )
    if isinstance(auth, JSONResponse):
        return auth

    service = _get_usage_service(request)
    result = service.get_usage_summary(site_id=auth.site_id)

    return build_envelope(
        status="ok",
        message="usage summary loaded",
        data=result,
        revision="m3",
    )
