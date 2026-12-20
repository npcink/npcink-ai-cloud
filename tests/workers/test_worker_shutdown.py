import signal
from unittest.mock import Mock

import pytest

from app.core.config import Settings
from app.core.worker_shutdown import idle_wait, stop_requested, worker_signals
from app.domain.runtime.callback_delivery import RuntimeCallbackDeliveryService
from app.domain.runtime.run_lifecycle import RuntimeRunLifecycleService
from app.workers import ops_cadence


def stop_mid_work() -> dict[str, object]:
    signal.raise_signal(signal.SIGTERM)
    assert stop_requested()
    return {"run_id": "finished"}


def test_stop_returns_current_run_but_never_claims_another() -> None:
    previous = signal.getsignal(signal.SIGTERM)
    executor = Mock(side_effect=stop_mid_work)
    service = RuntimeRunLifecycleService(
        database_url="unused",
        runtime_queue=Mock(),
        run_projector=Mock(),
        claimed_run_executor=Mock(),
        media_derivative_site_running_limit=1,
        batch_item_executor=executor,
    )
    with worker_signals():
        assert service.process_queued_runs(max_runs=8) == [{"run_id": "finished"}]
        idle_wait(10)
    executor.assert_called_once()
    assert signal.getsignal(signal.SIGTERM) == previous and not stop_requested()


def test_stop_during_redis_wait_skips_db_claim_and_media_fallback() -> None:
    queue, batch = Mock(), Mock(return_value=None)

    def consume(_: int) -> str:
        stop_mid_work()
        return "still-durable"

    queue.consume.side_effect = consume
    service = RuntimeRunLifecycleService(
        database_url="unused",
        runtime_queue=queue,
        run_projector=Mock(),
        claimed_run_executor=Mock(),
        media_derivative_site_running_limit=1,
        batch_item_executor=batch,
    )
    with worker_signals():
        assert service.process_queued_runs(max_runs=8) == []
    batch.assert_called_once()
    queue.consume.assert_called_once()


def test_stop_mid_callback_finishes_one_delivery(monkeypatch: pytest.MonkeyPatch) -> None:
    service = RuntimeCallbackDeliveryService(
        database_url="unused", settings=Settings(), dispatcher=object()
    )
    dispatch = Mock(side_effect=stop_mid_work)
    monkeypatch.setattr(service, "_recover_stale_callback_dispatches", Mock())
    monkeypatch.setattr(service, "_dispatch_single_pending_callback", dispatch)
    with worker_signals():
        assert service.dispatch_pending_callbacks(max_callbacks=8) == [{"run_id": "finished"}]
    dispatch.assert_called_once()


def test_stop_mid_cadence_records_result_and_skips_next_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, runner = Mock(), Mock(side_effect=lambda _: stop_mid_work())
    monkeypatch.setattr(ops_cadence, "CommercialService", Mock(return_value=service))
    monkeypatch.setattr(ops_cadence, "_latest_event", Mock(return_value=None))
    specs = [ops_cadence.CadenceTaskSpec(key, key, lambda _: 60, runner) for key in ("a", "b")]
    monkeypatch.setattr(ops_cadence, "cadence_task_specs", lambda: specs)
    with worker_signals():
        results = ops_cadence.run_due_tasks(Settings())
    assert [item["task_id"] for item in results] == ["a"]
    runner.assert_called_once()
    service.record_service_audit_event.assert_called_once()
