from __future__ import annotations

from fastapi import Request

from app.adapters.providers.registry import resolve_execution_provider_adapters
from app.api.auth import get_cloud_services
from app.domain.runtime.service import RuntimeService
from app.domain.site_knowledge.article_embedding import configured_reader


def runtime_service_for_request(
    request: Request, *, resolve_providers: bool, article_site: str = ""
) -> RuntimeService:
    services = get_cloud_services(request)
    grant = services.article_embedding_grant
    if not grant and article_site and services.settings.environment in {"development", "test"}:
        grant = configured_reader(services.settings.database_url, article_site)
    return RuntimeService(
        services.settings.database_url,
        settings=services.settings,
        article_embedding_grant=grant,
        providers=resolve_execution_provider_adapters(
            services.settings,
            base_providers=services.providers,
        )
        if resolve_providers
        else None,
        runtime_queue=services.runtime_queue,
        callback_dispatcher=services.callback_dispatcher,
        callback_max_attempts=services.settings.runtime_callback_max_attempts,
        callback_retry_backoff_seconds=services.settings.runtime_callback_retry_backoff_seconds,
    )
