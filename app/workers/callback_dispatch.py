from __future__ import annotations

import time

from app.adapters.callbacks.http import HttpRuntimeCallbackDispatcher
from app.core.config import get_settings
from app.core.db import require_database_connection, worker_database_connection_retries
from app.core.logging import configure_logging, get_logger
from app.core.worker_shutdown import idle_wait, stop_requested, worker_signals
from app.domain.runtime.service import RuntimeService
from app.workers.heartbeat import WorkerHeartbeat
from app.workers.support import close_if_supported, coerce_int, dict_items


class _CallbackPollSchedule:
    """Poll briefly after work, then return to the configured idle cadence."""

    def __init__(self, *, poll_seconds: float) -> None:
        self.poll_seconds = poll_seconds
        self._next_empty_delay = poll_seconds
        self._next_maintenance_at = 0.0

    def after_dispatch(self, *, processed: bool) -> float:
        if processed:
            self._next_empty_delay = min(0.25, self.poll_seconds)
            return 0.0
        delay = self._next_empty_delay
        self._next_empty_delay = min(self.poll_seconds, delay * 2)
        return delay

    def maintenance_due(self, *, now: float) -> bool:
        if now < self._next_maintenance_at:
            return False
        self._next_maintenance_at = now + self.poll_seconds
        return True


@worker_database_connection_retries("callback_dispatch")
def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    require_database_connection(settings.database_url)

    logger = get_logger("npcink_ai_cloud.callback_dispatch")
    callback_dispatcher = HttpRuntimeCallbackDispatcher(
        timeout_seconds=settings.runtime_callback_timeout_seconds,
    )
    service = RuntimeService(
        settings.database_url,
        settings=settings,
        callback_dispatcher=callback_dispatcher,
        callback_max_attempts=settings.runtime_callback_max_attempts,
        callback_retry_backoff_seconds=settings.runtime_callback_retry_backoff_seconds,
    )
    heartbeat = WorkerHeartbeat(
        settings=settings,
        worker_id="callback_dispatch",
        interval_seconds=settings.worker_heartbeat_interval_seconds,
    )
    schedule = _CallbackPollSchedule(poll_seconds=settings.runtime_callback_worker_poll_seconds)

    logger.info(
        "callback dispatch worker started (poll=%ss, batch=%s)",
        settings.runtime_callback_worker_poll_seconds,
        settings.runtime_callback_batch_size,
    )
    heartbeat.maybe_record(
        status="started",
        payload={"batch_size": settings.runtime_callback_batch_size},
        force=True,
    )

    try:
        while not stop_requested():
            auto_repair: dict[str, object] = {}
            # Fast queue probes must not multiply the maintenance DB workload.
            if schedule.maintenance_due(now=time.monotonic()):
                auto_repair = service.run_bounded_auto_repairs(
                    worker_id="callback_dispatch",
                    max_stale_queued=0,
                    max_callback_overdue=settings.runtime_callback_batch_size,
                    max_running_stale_suggestions=0,
                    max_stale_running_auto_fail=0,
                )
            if stop_requested():
                break
            callbacks = service.dispatch_pending_callbacks(
                max_callbacks=settings.runtime_callback_batch_size,
            )
            heartbeat_status = (
                "processed"
                if callbacks
                else "repairing"
                if coerce_int(auto_repair.get("redelivered_callback_overdue_total")) > 0
                else "idle"
            )
            heartbeat.maybe_record(
                status=heartbeat_status,
                payload={
                    "processed_callbacks": len(callbacks),
                    "redelivered_callback_overdue_total": coerce_int(
                        auto_repair.get("redelivered_callback_overdue_total")
                    ),
                },
            )
            delay = schedule.after_dispatch(processed=bool(callbacks))
            if not callbacks:
                redelivered_total = coerce_int(
                    auto_repair.get("redelivered_callback_overdue_total")
                )
                if redelivered_total > 0:
                    logger.info(
                        "callback worker auto-redelivered overdue callbacks: count=%s run_ids=%s",
                        redelivered_total,
                        [
                            item.get("run_id")
                            for item in dict_items(auto_repair.get("redelivered_callback_overdue"))
                        ],
                    )
                idle_wait(delay)
                continue
            logger.info(
                "runtime callback batch processed: count=%s run_ids=%s",
                len(callbacks),
                [result["run_id"] for result in callbacks],
            )
    finally:
        close_if_supported(callback_dispatcher)


if __name__ == "__main__":
    with worker_signals():
        main()
