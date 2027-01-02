from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.main import create_app
from app.core.config import Settings
from app.core.db import dispose_engine, get_session, init_schema
from app.core.models import (
    HealthSnapshot,
    ProviderCallRecord,
    RunRecord,
)
from app.core.services import CloudServices
from app.domain.catalog.service import CatalogService
from app.domain.runtime.models import RuntimeRequest
from app.domain.runtime.service import RuntimeService
from tests.conftest import (
    bound_openai_fixture,
    build_auth_headers,
    seed_openai_model_allowlist,
    seed_site_auth,
)


def _sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'stats-contract.sqlite3'}"


def _contract_runtime(database_url: str) -> RuntimeService:
    return RuntimeService(database_url, providers={"openai": bound_openai_fixture(database_url)})


def test_stats_response_shapes_are_stable(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    CatalogService(database_url).refresh_catalog()
    seed_openai_model_allowlist(database_url)
    CatalogService(database_url).scan_provider_health()
    seed_site_auth(database_url, site_id="site_contract", scopes=["stats:read"])

    runtime_result = _contract_runtime(database_url).execute(
        RuntimeRequest(
            site_id="site_contract",
            ability_name="npcink-abilities-toolkit/build-article-block-plan",
            channel="openapi",
            execution_kind="text",
            profile_id="cloud.text-runtime",
            idempotency_key="stats-contract-run-a",
            trace_id="stats-contract-trace-a",
            input_payload={"messages": [{"role": "user", "content": "contract shape"}]},
        )
    )

    now = datetime.now(UTC)
    with get_session(database_url) as session:
        run = session.scalar(select(RunRecord).where(RunRecord.run_id == runtime_result.run_id))
        assert run is not None
        run.started_at = now - timedelta(minutes=10)
        run.finished_at = now - timedelta(minutes=10) + timedelta(milliseconds=90)

        provider_calls = list(
            session.scalars(
                select(ProviderCallRecord)
                .where(ProviderCallRecord.run_id == runtime_result.run_id)
                .order_by(ProviderCallRecord.id.asc())
            )
        )
        for index, provider_call in enumerate(provider_calls):
            provider_call.created_at = run.started_at + timedelta(seconds=index + 1)
            provider_call.latency_ms = 90

        health_snapshots = list(
            session.scalars(select(HealthSnapshot).order_by(HealthSnapshot.id.asc()))
        )
        for health_snapshot in health_snapshots:
            health_snapshot.measured_at = now - timedelta(minutes=5)

        session.commit()

    settings = Settings(
        project_name="Npcink AI Cloud Test",
        environment="test",
        database_url=database_url,
        redis_url="redis://localhost:6379/0",
    )
    client = TestClient(create_app(CloudServices(settings=settings)))

    profile_response = client.get(
        "/v1/stats/profiles/cloud.text-runtime",
        headers=build_auth_headers(
            "GET",
            "/v1/stats/profiles/cloud.text-runtime",
            site_id="site_contract",
            trace_id="tracecontractstats0020000000000000",
        ),
    )
    usage_response = client.get(
        "/v1/usage/summary",
        headers=build_auth_headers(
            "GET",
            "/v1/usage/summary",
            site_id="site_contract",
            trace_id="tracecontractstats0030000000000000",
        ),
    )
    assert profile_response.status_code == 200
    assert usage_response.status_code == 200
    profile_payload = profile_response.json()
    assert set(profile_payload["data"].keys()) == {
        "status",
        "error",
        "source",
        "timezone",
        "generated_at",
        "profile_id",
        "execution_kind",
        "candidate_instance_ids",
        "today_calls",
        "success_rate",
        "avg_latency_ms",
        "fallback_rate",
        "health",
        "windows",
    }
    assert set(profile_payload["data"]["health"].keys()) == {
        "providers_total",
        "instances_total",
        "healthy_total",
        "degraded_total",
        "unhealthy_total",
        "unknown_total",
        "avg_score",
        "min_score",
        "scored_instances_total",
        "last_measured_at",
    }

    usage_payload = usage_response.json()
    assert set(usage_payload["data"].keys()) == {
        "timezone",
        "generated_at",
        "totals",
        "windows",
        "health",
    }
    assert set(usage_payload["data"]["health"].keys()) == {
        "providers_total",
        "instances_total",
        "healthy_total",
        "degraded_total",
        "unhealthy_total",
        "unknown_total",
        "avg_score",
        "min_score",
        "scored_instances_total",
        "last_measured_at",
    }
    assert set(usage_payload["data"]["windows"]["today"].keys()) == {
        "start_at",
        "end_at",
        "runs_total",
        "provider_calls_total",
        "success_total",
        "error_total",
        "success_rate",
        "avg_latency_ms",
        "latency_ms_p50",
        "latency_ms_p95",
        "fallback_total",
        "fallback_rate",
        "tokens_in_total",
        "tokens_out_total",
        "provider_cost_cny",
        "active_sites_total",
        "last_seen_at",
    }

    dispose_engine(database_url)
