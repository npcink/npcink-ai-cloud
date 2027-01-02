from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from pytest import MonkeyPatch
from sqlalchemy import select

from app.api.main import create_app
from app.api.routes import stats as stats_routes
from app.core.config import Settings
from app.core.db import dispose_engine, get_session, init_schema
from app.core.models import HealthSnapshot, ProviderCallRecord, RunRecord, RuntimeGuardEvent
from app.core.services import CloudServices
from app.domain.catalog.service import CatalogService
from app.domain.runtime.models import RuntimeRequest
from app.domain.runtime.service import RuntimeService
from app.domain.usage.service import UsageService
from tests.conftest import build_auth_headers, priced_sample_provider, seed_site_auth

MALICIOUS_EXCEPTION_DETAIL = (
    "Traceback (most recent call last): /srv/private/worker.py database_password=super-secret-token"
)


def _sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'stats-api.sqlite3'}"


def _build_client(
    tmp_path: Path,
    *,
    seeded_now: datetime | None = None,
) -> tuple[str, TestClient, datetime]:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    CatalogService(database_url).refresh_catalog()
    CatalogService(database_url).scan_provider_health()
    seed_site_auth(database_url, site_id="site_alpha", scopes=["stats:read"])

    runtime_service = RuntimeService(database_url, providers=priced_sample_provider(database_url))
    run_a = runtime_service.execute(
        RuntimeRequest(
            site_id="site_alpha",
            ability_name="npcink-abilities-toolkit/build-article-block-plan",
            channel="openapi",
            execution_kind="text",
            profile_id="cloud.text-runtime",
            idempotency_key="stats-api-run-a",
            trace_id="stats-api-trace-a",
            input_payload={"messages": [{"role": "user", "content": "direct success"}]},
        )
    )
    run_b = runtime_service.execute(
        RuntimeRequest(
            site_id="site_alpha",
            ability_name="npcink-abilities-toolkit/build-article-block-plan",
            channel="openapi",
            execution_kind="text",
            profile_id="cloud.text-runtime",
            idempotency_key="stats-api-run-b",
            trace_id="stats-api-trace-b",
            input_payload={
                "messages": [{"role": "user", "content": "fallback success"}],
                "simulate_error_for_instances": [
                    "openai-us-east-text-quality",
                ],
            },
            policy={"allow_fallback": True},
        )
    )

    now = seeded_now or datetime.now(UTC)
    with get_session(database_url) as session:
        run_specs = {
            run_a.run_id: {
                "started_at": now - timedelta(minutes=25),
                "finished_at": now - timedelta(minutes=25) + timedelta(milliseconds=95),
            },
            run_b.run_id: {
                "started_at": now - timedelta(minutes=15),
                "finished_at": now - timedelta(minutes=15) + timedelta(milliseconds=180),
            },
        }

        for run_id, spec in run_specs.items():
            run = session.scalar(select(RunRecord).where(RunRecord.run_id == run_id))
            assert run is not None
            run.started_at = spec["started_at"]
            run.finished_at = spec["finished_at"]
            run.policy_json = {
                "callback_url": "https://callbacks.example.test/runtime",
                "preset_id": "preset.alpha" if run_id == run_a.run_id else "preset.beta",
            }

            provider_calls = list(
                session.scalars(
                    select(ProviderCallRecord)
                    .where(ProviderCallRecord.run_id == run_id)
                    .order_by(ProviderCallRecord.id.asc())
                )
            )
            for index, provider_call in enumerate(provider_calls):
                provider_call.created_at = spec["started_at"] + timedelta(seconds=index + 1)
                if run_id == run_a.run_id:
                    provider_call.latency_ms = 95
                if run_id == run_b.run_id and index == 0:
                    provider_call.error_code = "quota.rate_limited"
                    provider_call.latency_ms = 120
                elif run_id == run_b.run_id:
                    provider_call.latency_ms = 180

        health_snapshots = list(
            session.scalars(select(HealthSnapshot).order_by(HealthSnapshot.id.asc()))
        )
        for health_snapshot in health_snapshots:
            health_snapshot.measured_at = now - timedelta(minutes=5)

        failed_run = session.scalar(select(RunRecord).where(RunRecord.run_id == run_a.run_id))
        assert failed_run is not None
        failed_run.callback_status = "failed"
        failed_run.callback_last_attempt_at = now - timedelta(minutes=4)
        failed_run.error_code = "callback.failed"

        due_run = session.scalar(select(RunRecord).where(RunRecord.run_id == run_b.run_id))
        assert due_run is not None
        due_run.callback_status = "pending"
        due_run.callback_next_attempt_at = now - timedelta(minutes=3)

        session.add(
            RuntimeGuardEvent(
                auth_surface="openapi",
                scope_kind="site",
                scope_id="site_alpha",
                site_id="site_alpha",
                key_id="key_alpha",
                client_ref="client_alpha",
                event_code="auth.rate_limit_exceeded",
                status_code=429,
                method="GET",
                path="/v1/runtime/execute",
                trace_id="trace-guard-1",
                payload_json={"reason": "synthetic"},
                created_at=now - timedelta(minutes=2),
            )
        )

        session.commit()

    settings = Settings(
        project_name="Npcink AI Cloud Test",
        environment="test",
        database_url=database_url,
        redis_url="redis://localhost:6379/0",
    )
    return database_url, TestClient(create_app(CloudServices(settings=settings))), now


def _pin_stats_route_clock(
    monkeypatch: MonkeyPatch,
    *,
    database_url: str,
    now: datetime,
) -> None:
    monkeypatch.setattr(
        stats_routes,
        "_get_usage_service",
        lambda _request: UsageService(database_url, now_factory=lambda: now),
    )


def test_stats_routes_return_windowed_metrics_and_health(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    fixed_now = datetime(2026, 3, 24, 9, 20, tzinfo=UTC)
    database_url, client, _ = _build_client(tmp_path, seeded_now=fixed_now)
    _pin_stats_route_clock(monkeypatch, database_url=database_url, now=fixed_now)

    profile_response = client.get(
        "/v1/stats/profiles/cloud.text-runtime",
        headers=build_auth_headers(
            "GET",
            "/v1/stats/profiles/cloud.text-runtime",
            site_id="site_alpha",
            trace_id="tracestatsapi0020000000000000000",
        ),
    )
    usage_response = client.get(
        "/v1/usage/summary",
        headers=build_auth_headers(
            "GET",
            "/v1/usage/summary",
            site_id="site_alpha",
            trace_id="tracestatsapi0030000000000000000",
        ),
    )
    assert profile_response.status_code == 200
    assert usage_response.status_code == 200
    profile_payload = profile_response.json()["data"]
    usage_payload = usage_response.json()["data"]
    assert profile_payload["today_calls"] == 2
    assert profile_payload["fallback_rate"] == 0.5
    assert profile_payload["health"]["instances_total"] == 2
    assert profile_payload["health"]["healthy_total"] == 2
    assert profile_payload["health"]["avg_score"] == 0.75

    assert usage_payload["windows"]["today"]["runs_total"] == 2
    assert usage_payload["windows"]["today"]["provider_calls_total"] == 3
    usage_health = usage_payload["health"]
    assert usage_health["instances_total"] >= profile_payload["health"]["instances_total"]
    assert usage_health["healthy_total"] >= 1
    assert (
        usage_health["healthy_total"]
        + usage_health["degraded_total"]
        + usage_health["unhealthy_total"]
        + usage_health["unknown_total"]
        == usage_health["instances_total"]
    )
    assert usage_health["avg_score"] > 0
    dispose_engine(database_url)


def test_stats_usage_today_window_excludes_prior_utc_day_calls(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    fixed_now = datetime(2026, 3, 24, 0, 10, tzinfo=UTC)
    database_url, client, _ = _build_client(tmp_path, seeded_now=fixed_now)
    _pin_stats_route_clock(monkeypatch, database_url=database_url, now=fixed_now)

    response = client.get(
        "/v1/usage/summary",
        headers=build_auth_headers(
            "GET",
            "/v1/usage/summary",
            site_id="site_alpha",
            trace_id="tracestatsapi0015500000000000000",
        ),
    )

    assert response.status_code == 200
    payload = response.json()["data"]
    assert payload["windows"]["today"]["runs_total"] == 0
    assert payload["windows"]["today"]["provider_calls_total"] == 0
    assert payload["windows"]["rolling_24h"]["runs_total"] == 2
    assert payload["windows"]["rolling_24h"]["provider_calls_total"] == 3

    dispose_engine(database_url)


def test_stats_routes_reject_stale_timestamp(tmp_path: Path) -> None:
    database_url, client, _ = _build_client(tmp_path)
    response = client.get(
        "/v1/usage/summary",
        headers=build_auth_headers(
            "GET",
            "/v1/usage/summary",
            site_id="site_alpha",
            trace_id="tracestatsapi0040000000000000000",
            timestamp="1",
        ),
    )

    assert response.status_code == 401
    assert response.json()["error_code"] == "auth.stale_timestamp"

    dispose_engine(database_url)


def test_stats_routes_reject_expired_key(tmp_path: Path) -> None:
    database_url, client, _ = _build_client(tmp_path)
    seed_site_auth(
        database_url,
        site_id="site_alpha",
        scopes=["stats:read"],
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )

    response = client.get(
        "/v1/usage/summary",
        headers=build_auth_headers(
            "GET",
            "/v1/usage/summary",
            site_id="site_alpha",
            trace_id="tracestatsapi0050000000000000000",
        ),
    )

    assert response.status_code == 401
    assert response.json()["error_code"] == "auth.invalid_key"

    dispose_engine(database_url)


def test_stats_routes_reject_legacy_read_scope_alias(tmp_path: Path) -> None:
    database_url, client, _ = _build_client(tmp_path)
    seed_site_auth(
        database_url,
        site_id="site_alpha",
        scopes=["read"],
    )

    response = client.get(
        "/v1/usage/summary",
        headers=build_auth_headers(
            "GET",
            "/v1/usage/summary",
            site_id="site_alpha",
            trace_id="tracestatsapi0051000000000000000",
        ),
    )

    assert response.status_code == 403
    assert response.json()["error_code"] == "auth.scope_denied"

    dispose_engine(database_url)
