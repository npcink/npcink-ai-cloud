from datetime import UTC, datetime
from pathlib import Path

from app.core.db import get_session
from app.core.models import ProviderCallRecord, UsageMeterEvent
from app.domain.runtime.telemetry_evidence import provider_evidence_state
from tests.api import test_media_observability_admin as media
from tests.conftest import build_internal_headers


def test_pillow_exempts_only_confirmed_local_calls_not_metering(tmp_path: Path) -> None:
    db, client = media._build_client(tmp_path)
    site = "site-media-001"
    now = datetime.now(UTC)
    variants = {
        "other-ability": {"ability_name": "other"},
        "batch": {"execution_kind": "media_derivative_batch"},
        "other-profile": {"profile_id": "cloud.vision-runtime"},
        "other-model": {"selected_model_id": "hosted"},
        "other-provider": {"selected_provider_id": "hosted"},
        "enqueue-only": {"selected_provider_id": "media_processor"},
        "unknown-model": {"selected_model_id": None},
        "unknown-provider": {"selected_provider_id": None},
        "unknown-worker": {"selected_instance_id": None},
        "fallback": {"fallback_used": True},
        "failed": {"status": "failed"},
        "canceled": {"status": "canceled"},
    }
    expected = dict.fromkeys(variants, "missing")
    expected.update(
        {
            "failed": "failed_without_call",
            "canceled": "canceled_without_call",
            "local": "not_required",
            "unmetered": "not_required",
            "call": "recorded",
            "running": "pending",
        }
    )
    with get_session(db) as session:
        for key, state in expected.items():
            run = media._run_record(key, site, status="succeeded", now=now)
            # Successful single-image finalization replaces the enqueue provider.
            run.selected_provider_id = "media_derivative"
            run.result_json = run.input_json = None
            for field, value in variants.get(key, {}).items():
                setattr(run, field, value)
            if key == "running":
                run.status = "running"
            assert provider_evidence_state(run, int(key == "call")) == state
            session.add(run)
        session.flush()
        session.add(
            ProviderCallRecord(
                run_id="call",
                provider_id="fixture",
                model_id="fixture",
                instance_id="fixture",
                region="fixture",
                latency_ms=10,
                error_code="provider.timeout",
            )
        )
        session.add(
            UsageMeterEvent(
                account_id=f"account-{site}",
                site_id=site,
                subscription_id=f"sub-{site}",
                plan_version_id="plan-media",
                run_id="local",
                event_kind="meter",
                meter_key="runs",
                quantity=1,
                ability_family="vision",
                channel="openapi",
                execution_kind="media_derivative",
                execution_tier="cloud",
                data_classification="internal",
                currency="USD",
                dedupe_key="pillow-meter",
                payload_json={},
                created_at=now,
            )
        )
        session.commit()

    def read(path: str = "", **params: str) -> dict:
        response = client.get(
            f"/internal/admin/v1/runtime-telemetry{path}",
            params={"site_id": site, **params},
            headers=build_internal_headers(),
        )
        assert response.status_code == 200
        return response.json()["data"]

    summary = read()
    issue = "hosted_model.provider_call_gap"
    assert summary["totals"]["provider_evidence_exempt_runs"] == 2
    assert summary["totals"]["ai_evidence_required_runs"] == len(expected)
    assert summary["totals"]["usage_meter_events"] == 1
    assert summary["governance_gaps"]["runs_without_provider_call_count"] == len(variants)
    assert sum(p["count"] for p in summary["issue_daily_counts"][issue]) == len(variants)
    assert {r["run_id"]: r["provider_evidence_state"] for r in read("/runs")["items"]} == expected

    def ids(code: str, **params: str) -> set[str]:
        return {r["run_id"] for r in read("/runs", issue_code=code, **params)["items"]}

    assert ids(issue) == set(variants)
    assert ids(issue, evidence_scope="context") == {"call"}
    assert ids("hosted_model.provider_errors") == {"call"}
    assert ids("hosted_model.unmetered_runs") == set(expected) - {"local"}
