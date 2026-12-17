from __future__ import annotations

from typing import Any

from app.adapters.providers.registry import resolve_live_provider_adapters
from app.core.config import Settings, get_settings
from app.core.db import require_database_connection
from app.core.logging import configure_logging, get_logger
from app.domain.catalog.service import CatalogService


def run_once(settings: Settings) -> dict[str, Any]:
    return CatalogService(
        settings.database_url,
        providers=resolve_live_provider_adapters(
            settings,
            include_enabled_connections=True,
        ),
    ).scan_provider_health()


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    require_database_connection(settings.database_url)

    result = run_once(settings)
    get_logger("npcink_ai_cloud.provider_healthcheck").info("provider health scanned: %s", result)


if __name__ == "__main__":
    main()
