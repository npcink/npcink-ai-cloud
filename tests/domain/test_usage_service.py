from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import delete, select

from app.adapters.providers.openai import OpenAIProviderAdapter
from app.adapters.repositories.stats_repository import StatsRepository
from app.core.db import dispose_engine, get_session, init_schema
from app.core.models import HealthSnapshot, ProviderCallRecord, RunRecord
from app.domain.catalog.service import CatalogService
from app.domain.runtime.models import RuntimeRequest
from app.domain.runtime.service import RuntimeService
from app.domain.usage.service import UsageService
from tests.conftest import bind_priced_text_fixture, seed_openai_model_allowlist, seed_site_auth


def _sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'usage-domain.sqlite3'}"


def _seed_runtime_activity(database_url: str, now: datetime) -> None:
    providers = {"openai": OpenAIProviderAdapter()}
    catalog_service = CatalogService(database_url, providers=providers)
    catalog_service.refresh_catalog()
    seed_openai_model_allowlist(database_url)
    bind_priced_text_fixture(database_url, providers["openai"])
    catalog_service.scan_provider_health()
    seed_site_auth(database_url, site_id="site_alpha")

    runtime_service = RuntimeService(database_url, providers=providers)
    run_a = runtime_service.execute(
        RuntimeRequest(
            site_id="site_alpha",
            ability_name="npcink-abilities-toolkit/build-article-block-plan",
            channel="openapi",
            execution_kind="text",
            profile_id="cloud.text-runtime",
            idempotency_key="usage-domain-run-a",
            trace_id="usage-domain-trace-a",
            input_payload={"messages": [{"role": "user", "content": "direct success"}]},
            policy={"preset_id": "preset.alpha"},
        )
    )
    run_b = runtime_service.execute(
        RuntimeRequest(
            site_id="site_alpha",
            ability_name="npcink-abilities-toolkit/build-article-block-plan",
            channel="openapi",
            execution_kind="text",
            profile_id="cloud.text-runtime",
            idempotency_key="usage-domain-run-b",
            trace_id="usage-domain-trace-b",
            input_payload={
                "messages": [{"role": "user", "content": "fallback success"}],
                "simulate_error_for_instances": [
                    "openai-us-east-text-quality",
                ],
                "router_preset_id": "preset.beta",
            },
            policy={"allow_fallback": True},
        )
    )
    run_c = runtime_service.execute(
        RuntimeRequest(
            site_id="site_alpha",
            ability_name="npcink-abilities-toolkit/build-article-block-plan",
            channel="openapi",
            execution_kind="text",
            profile_id="cloud.text-runtime",
            idempotency_key="usage-domain-run-c",
            trace_id="usage-domain-trace-c",
            input_payload={"messages": [{"role": "user", "content": "rolling only"}]},
        )
    )

    with get_session(database_url) as session:
        run_specs = {
            run_a.run_id: {
                "started_at": now - timedelta(hours=1),
                "finished_at": now - timedelta(hours=1) + timedelta(milliseconds=90),
                "call_times": [
                    now - timedelta(hours=1) + timedelta(seconds=1),
                ],
            },
            run_b.run_id: {
                "started_at": now - timedelta(minutes=40),
                "finished_at": now - timedelta(minutes=40) + timedelta(milliseconds=180),
                "call_times": [
                    now - timedelta(minutes=40) + timedelta(seconds=1),
                    now - timedelta(minutes=40) + timedelta(seconds=2),
                ],
            },
            run_c.run_id: {
                "started_at": datetime(2026, 3, 11, 23, 30, tzinfo=UTC),
                "finished_at": datetime(2026, 3, 11, 23, 30, tzinfo=UTC)
                + timedelta(milliseconds=120),
                "call_times": [
                    datetime(2026, 3, 11, 23, 30, 1, tzinfo=UTC),
                ],
            },
        }

        for run_id, spec in run_specs.items():
            run = session.scalar(select(RunRecord).where(RunRecord.run_id == run_id))
            assert run is not None
            run.started_at = spec["started_at"]
            run.finished_at = spec["finished_at"]
            if run_id == run_a.run_id:
                run.policy_json = {"preset_id": "preset.alpha"}
            if run_id == run_b.run_id:
                run.policy_json = {"router_preset_id": "preset.beta"}

            provider_calls = list(
                session.scalars(
                    select(ProviderCallRecord)
                    .where(ProviderCallRecord.run_id == run_id)
                    .order_by(ProviderCallRecord.id.asc())
                )
            )
            for index, provider_call in enumerate(provider_calls):
                provider_call.created_at = spec["call_times"][index]
                if run_id == run_a.run_id:
                    provider_call.latency_ms = 60
                if run_id == run_b.run_id and index == 0:
                    provider_call.error_code = "quota.rate_limited"
                    provider_call.latency_ms = 100
                elif run_id == run_b.run_id and index == 1:
                    provider_call.latency_ms = 140
                elif run_id == run_c.run_id:
                    provider_call.latency_ms = 150

        health_snapshots = list(
            session.scalars(select(HealthSnapshot).order_by(HealthSnapshot.id.asc()))
        )
        for health_snapshot in health_snapshots:
            health_snapshot.measured_at = now - timedelta(minutes=5)

        session.commit()


def test_usage_service_aggregates_instance_profile_and_summary_windows(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    fixed_now = datetime(2026, 3, 12, 8, 0, tzinfo=UTC)
    _seed_runtime_activity(database_url, fixed_now)

    service = UsageService(database_url, now_factory=lambda: fixed_now)
    instance_stats = service.get_instance_stats("openai-us-east-text-quality")
    profile_stats = service.get_profile_stats("cloud.text-runtime")
    usage_summary = service.get_usage_summary()

    assert instance_stats["today_calls"] == 2
    assert instance_stats["success_rate"] == 0.5
    assert instance_stats["latency_ms_p50"] == 60
    assert instance_stats["latency_ms_p95"] == 100
    assert instance_stats["windows"]["today"]["latency_ms_p50"] == 60
    assert instance_stats["windows"]["today"]["latency_ms_p95"] == 100
    assert instance_stats["windows"]["rolling_24h"]["calls_total"] == 3
    assert instance_stats["windows"]["rolling_24h"]["success_total"] == 2
    assert instance_stats["windows"]["rolling_24h"]["latency_ms_p50"] == 100
    assert instance_stats["windows"]["rolling_24h"]["latency_ms_p95"] == 150
    assert instance_stats["health_status"] == "healthy"
    assert instance_stats["health_score"] == 0.6667
    assert instance_stats["health_window_calls"] == 3

    assert profile_stats["today_calls"] == 2
    assert profile_stats["success_rate"] == 1.0
    assert profile_stats["fallback_rate"] == 0.5
    assert profile_stats["windows"]["rolling_24h"]["calls_total"] == 3
    assert profile_stats["windows"]["rolling_24h"]["fallback_rate"] == 0.3333
    assert profile_stats["health"]["healthy_total"] == 2
    assert profile_stats["health"]["avg_score"] == round((0.6667 + 1.0) / 2, 4)
    assert profile_stats["health"]["scored_instances_total"] == 2

    assert usage_summary["windows"]["today"]["runs_total"] == 2
    assert usage_summary["windows"]["today"]["provider_calls_total"] == 3
    assert usage_summary["windows"]["rolling_24h"]["runs_total"] == 3
    assert usage_summary["windows"]["rolling_24h"]["provider_calls_total"] == 4
    assert usage_summary["health"]["instances_total"] == 6
    assert usage_summary["health"]["healthy_total"] == 6
    assert usage_summary["health"]["avg_score"] == 0.9444

    dispose_engine(database_url)


def test_usage_summary_reads_latest_health_without_history_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    fixed_now = datetime(2026, 3, 12, 8, 0, tzinfo=UTC)
    _seed_runtime_activity(database_url, fixed_now)
    with get_session(database_url) as session:
        session.add_all(
            HealthSnapshot(
                provider_id="openai",
                instance_id="openai-us-east-text-quality",
                status="healthy",
                reason="historical fixture",
                measured_at=fixed_now - timedelta(days=1, seconds=index),
            )
            for index in range(500)
        )
        session.add(
            HealthSnapshot(
                provider_id="openai",
                instance_id="openai-us-east-text-quality",
                status="degraded",
                reason="latest fixture",
                measured_at=fixed_now,
            )
        )
        session.commit()

    def forbidden_history(*args: object, **kwargs: object) -> None:
        raise AssertionError("summary must not load health history")

    monkeypatch.setattr(StatsRepository, "list_health_snapshots", forbidden_history)
    result = UsageService(database_url, now_factory=lambda: fixed_now).get_usage_summary()
    assert result["health"]["degraded_total"] == 1
    assert result["health"]["instances_total"] == 6
    assert (
        datetime.fromisoformat(result["health"]["last_measured_at"]).replace(tzinfo=UTC)
        == fixed_now
    )
    dispose_engine(database_url)


@pytest.mark.parametrize("consumer", ["instance", "profile"])
def test_usage_health_consumers_preserve_history_results_with_bounded_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, consumer: str
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    fixed_now = datetime(2026, 3, 12, 8, 0, tzinfo=UTC)
    _seed_runtime_activity(database_url, fixed_now)
    instance_id = "openai-us-east-text-quality"
    with get_session(database_url) as session:
        repository = StatsRepository(session)
        binding = repository.get_routing_binding("cloud.text-runtime")
        assert binding is not None
        missing_id = next(value for value in binding.candidate_instance_ids if value != instance_id)
        session.execute(delete(HealthSnapshot).where(HealthSnapshot.instance_id == missing_id))
        session.add_all(
            HealthSnapshot(
                provider_id="openai",
                instance_id=instance_id,
                status="unhealthy",
                reason="old history",
                measured_at=fixed_now - timedelta(days=2, seconds=index),
            )
            for index in range(500)
        )
        first = HealthSnapshot(
            provider_id="openai",
            instance_id=instance_id,
            status="degraded",
            reason="first row at latest timestamp",
            measured_at=fixed_now,
        )
        session.add(first)
        session.flush()
        first_id = first.id
        last = HealthSnapshot(
            provider_id="openai",
            instance_id=instance_id,
            status="unhealthy",
            reason="last row at latest timestamp",
            measured_at=fixed_now,
        )
        session.add(last)
        session.add_all(
            [
                HealthSnapshot(
                    provider_id="openai",
                    instance_id="retired-instance",
                    status="unhealthy",
                    reason="orphan",
                    measured_at=fixed_now,
                ),
                HealthSnapshot(
                    provider_id="openai",
                    instance_id=None,
                    status="unhealthy",
                    reason="provider-only",
                    measured_at=fixed_now,
                ),
            ]
        )
        session.commit()
        last_id = last.id
        # Existing summary consumers keep the repository's last-row tie behavior.
        assert repository.list_latest_health_snapshots([instance_id])[0].id == last_id

    service = UsageService(database_url, now_factory=lambda: fixed_now)

    def invoke():
        if consumer == "instance":
            return service.get_instance_stats(instance_id, site_id="site_alpha")
        return service.get_profile_stats("cloud.text-runtime", site_id="site_alpha")

    history = StatsRepository.list_health_snapshots
    latest = StatsRepository.list_latest_health_snapshots

    def legacy_health_rows(self, instance_ids=None, **_options):
        return history(self, instance_ids)

    with monkeypatch.context() as reference:
        reference.setattr(StatsRepository, "list_latest_health_snapshots", legacy_health_rows)
        expected = invoke()

    def forbidden_history(*_args, **_options):
        raise AssertionError("cadence projections must not materialize health history")

    def bounded_health_rows(self, instance_ids=None, **options):
        assert instance_ids is not None
        assert options["earliest_on_tie"] is True
        rows = latest(self, instance_ids, **options)
        assert len(rows) <= len(set(instance_ids))
        assert len({row.instance_id for row in rows}) == len(rows)
        target = next(row for row in rows if row.instance_id == instance_id)
        assert target.id == first_id
        return rows

    monkeypatch.setattr(StatsRepository, "list_health_snapshots", forbidden_history)
    monkeypatch.setattr(StatsRepository, "list_latest_health_snapshots", bounded_health_rows)
    actual = invoke()
    assert actual == expected
    if consumer == "instance":
        assert actual["health_status"] == "degraded"
        assert actual["health_reason"] == "first row at latest timestamp"
    elif consumer == "profile":
        assert actual["health"]["degraded_total"] == 1
        assert actual["health"]["unknown_total"] == 1
    dispose_engine(database_url)


def test_usage_service_window_aggregations_avoid_full_history_list_scans(
    tmp_path: Path,
    monkeypatch,
) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    fixed_now = datetime(2026, 3, 12, 8, 0, tzinfo=UTC)
    _seed_runtime_activity(database_url, fixed_now)

    def fail_if_called(*args: object, **kwargs: object) -> None:
        raise AssertionError("full-history list scan should not be used for window aggregation")

    original_list_provider_calls = StatsRepository.list_provider_calls
    original_list_provider_calls_for_instance = StatsRepository.list_provider_calls_for_instance
    original_list_provider_calls_for_instances = StatsRepository.list_provider_calls_for_instances

    def guarded_list_provider_calls(
        self,
        site_id=None,
        *,
        site_ids=None,
        start_at=None,
        end_at=None,
    ):
        assert start_at is not None
        assert end_at is not None
        return original_list_provider_calls(
            self,
            site_id,
            site_ids=site_ids,
            start_at=start_at,
            end_at=end_at,
        )

    def guarded_list_provider_calls_for_instance(
        self,
        instance_id,
        site_id=None,
        *,
        start_at=None,
        end_at=None,
    ):
        assert start_at is not None
        assert end_at is not None
        return original_list_provider_calls_for_instance(
            self,
            instance_id,
            site_id,
            start_at=start_at,
            end_at=end_at,
        )

    def guarded_list_provider_calls_for_instances(
        self,
        instance_ids,
        site_id=None,
        *,
        start_at=None,
        end_at=None,
    ):
        assert start_at is not None
        assert end_at is not None
        return original_list_provider_calls_for_instances(
            self,
            instance_ids,
            site_id,
            start_at=start_at,
            end_at=end_at,
        )

    monkeypatch.setattr(StatsRepository, "list_runs", fail_if_called)
    monkeypatch.setattr(StatsRepository, "list_runs_for_profile", fail_if_called)
    monkeypatch.setattr(StatsRepository, "list_provider_calls", guarded_list_provider_calls)
    monkeypatch.setattr(
        StatsRepository,
        "list_provider_calls_for_instance",
        guarded_list_provider_calls_for_instance,
    )
    monkeypatch.setattr(
        StatsRepository,
        "list_provider_calls_for_instances",
        guarded_list_provider_calls_for_instances,
    )

    service = UsageService(database_url, now_factory=lambda: fixed_now)
    instance_stats = service.get_instance_stats("openai-us-east-text-quality")
    profile_stats = service.get_profile_stats("cloud.text-runtime")
    usage_summary = service.get_usage_summary()

    assert instance_stats["windows"]["today"]["calls_total"] == 2
    assert profile_stats["windows"]["today"]["calls_total"] == 2
    assert usage_summary["windows"]["rolling_24h"]["provider_calls_total"] == 4

    dispose_engine(database_url)
