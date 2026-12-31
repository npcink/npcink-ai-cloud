from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, cast

from redis.asyncio import Redis

from app.adapters.callbacks.base import RuntimeCallbackDispatcher
from app.adapters.callbacks.http import HttpRuntimeCallbackDispatcher
from app.adapters.notifications.base import PortalEmailSender
from app.adapters.providers.base import ProviderAdapter
from app.adapters.providers.registry import build_provider_adapters
from app.adapters.queue.base import RuntimeQueue
from app.adapters.queue.redis_runtime_queue import RedisRuntimeQueue
from app.core.config import Settings
from app.core.db import check_database_connection
from app.core.deployment_identity import DeploymentIdentity
from app.domain.provider_connections.runtime_settings import (
    apply_provider_connection_runtime_settings,
)
from app.domain.site_knowledge.article_embedding import ArticleEmbeddingGrant

if TYPE_CHECKING:
    from app.adapters.providers.zhipu_managed import ZhipuReplay


@dataclass(slots=True)
class ReadyReport:
    checks: dict[str, bool]
    details: dict[str, str]

    @property
    def ok(self) -> bool:
        return all(self.checks.values())


@dataclass(slots=True)
class CloudServices:
    settings: Settings
    providers: dict[str, ProviderAdapter] = field(default_factory=dict)
    runtime_queue: RuntimeQueue | None = None
    callback_dispatcher: RuntimeCallbackDispatcher | None = None
    portal_email_sender: PortalEmailSender | None = None
    article_embedding_grant: ArticleEmbeddingGrant | None = None
    managed_agent: ZhipuReplay | None = field(default=None, repr=False)

    async def get_live_payload(self) -> dict[str, object]:
        return {
            "service": self.settings.project_name,
            "environment": self.settings.environment,
            "deployment": DeploymentIdentity.from_settings(self.settings).public_payload(),
        }

    async def get_ready_report(self) -> ReadyReport:
        database_check = asyncio.wait_for(
            asyncio.to_thread(
                check_database_connection,
                self.settings.database_url,
            ),
            timeout=float(self.settings.database_connect_timeout_seconds),
        )
        redis_check = self._check_redis_connection()
        database_result: object
        redis_result: object
        database_result, redis_result = await asyncio.gather(
            database_check,
            redis_check,
            return_exceptions=True,
        )
        if isinstance(database_result, asyncio.TimeoutError):
            database_ok, database_detail = False, "database readiness check timed out"
        elif isinstance(database_result, Exception):
            database_ok, database_detail = False, str(database_result)
        else:
            database_ok, database_detail = cast(
                tuple[bool, str], database_result
            )
        if isinstance(redis_result, Exception):
            redis_ok, redis_detail = False, str(redis_result)
        else:
            redis_ok, redis_detail = cast(tuple[bool, str], redis_result)

        return ReadyReport(
            checks={
                "database": database_ok,
                "redis": redis_ok,
            },
            details={
                "database": database_detail,
                "redis": redis_detail,
            },
        )

    async def _check_redis_connection(self) -> tuple[bool, str]:
        client = Redis.from_url(self.settings.redis_url)

        try:
            await asyncio.wait_for(
                client.ping(),
                timeout=float(self.settings.database_connect_timeout_seconds),
            )
            return True, "redis is reachable"
        except Exception as error:  # pragma: no cover - redis client errors vary by driver/runtime.
            return False, str(error)
        finally:
            await client.aclose()


def create_default_services(settings: Settings) -> CloudServices:
    apply_provider_connection_runtime_settings(settings)
    return CloudServices(
        settings=settings,
        providers=build_provider_adapters(settings),
        runtime_queue=RedisRuntimeQueue(
            settings.redis_url,
            settings.runtime_queue_key,
            blocking_timeout_seconds=settings.runtime_worker_poll_seconds,
        ),
        callback_dispatcher=HttpRuntimeCallbackDispatcher(
            timeout_seconds=settings.runtime_callback_timeout_seconds,
        ),
        portal_email_sender=None,
    )
