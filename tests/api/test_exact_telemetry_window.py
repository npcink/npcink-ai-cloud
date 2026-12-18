from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from app.core.db import get_session
from app.core.models import ProviderCallRecord, UsageMeterEvent
from tests.api import test_media_observability_admin as media
from tests.conftest import build_internal_headers

BASE = "/internal/service/admin/runtime-telemetry"


def test_exact_window_replays_the_same_run_and_event_range(tmp_path: Path) -> None:
    db, client = media._build_client(tmp_path)
    start = datetime.now(UTC) - timedelta(days=15)
    end = start + timedelta(hours=2)
    site = "site-media-001"
    with get_session(db) as session:
        for name, when in (("start", start), ("end", end), ("outside", end + timedelta(seconds=1))):
            run = media._run_record(name, site, status="failed", now=when)
            run.started_at = when
            run.ability_name = "test/text"
            run.execution_kind = "text"
            session.add(run)
        session.flush()
        for name, when in (("start", end), ("end", end + timedelta(seconds=1))):
            session.add(
                ProviderCallRecord(
                    run_id=name,
                    provider_id="fixture",
                    model_id="fixture",
                    instance_id="fixture",
                    region="fixture",
                    latency_ms=51,
                    error_code="provider.timeout",
                    created_at=when,
                )
            )
            session.add(
                UsageMeterEvent(
                    run_id=name,
                    site_id=site,
                    event_kind="test",
                    meter_key="test",
                    dedupe_key=name,
                    created_at=when,
                )
            )
        session.commit()
    params = {
        "since": start.astimezone(timezone(timedelta(hours=8))).isoformat(),
        "until": end.isoformat(),
        "site_id": site,
    }
    headers = build_internal_headers()
    summary = client.get(BASE, headers=headers, params=params).json()["data"]
    runs = client.get(BASE + "/runs", headers=headers, params=params).json()["data"]
    assert (
        summary["window"]
        == runs["window"]
        == {
            "since": start.isoformat(),
            "until": end.isoformat(),
        }
    )
    assert datetime.fromisoformat(summary["generated_at"]) > end
    assert summary["totals"]["runs"] == 2
    assert summary["totals"]["provider_calls"] == summary["totals"]["usage_meter_events"] == 1
    assert summary["provider_failures"][0]["latency_ms"] == 51
    assert summary["issue_last_seen_at"] == {
        "hosted_model.failed_runs": end.isoformat(),
        "hosted_model.provider_errors": end.isoformat(),
        "hosted_model.provider_call_gap": None,
        "hosted_model.unmetered_runs": None,
    }
    # Coverage follows durable associations, not the event display window.
    assert all(r["has_meter_event"] and r["provider_call_count"] == 1 for r in runs["items"])
    errors = client.get(
        BASE + "/runs",
        headers=headers,
        params={
            **params,
            "issue_code": "hosted_model.provider_errors",
        },
    ).json()["data"]
    assert [r["run_id"] for r in errors["items"]] == ["start"]


def test_invalid_exact_windows_fail_closed(tmp_path: Path) -> None:
    _, client = media._build_client(tmp_path)
    end = datetime.now(UTC) - timedelta(days=1)
    start = end - timedelta(days=90)
    for path in (BASE, BASE + "/runs"):
        for params in (
            {"until": end},
            {"since": end, "until": start},
            {"since": end, "until": end},
            {"since": start, "until": end, "recent_minutes": 1},
            {"since": start.replace(tzinfo=None), "until": end},
            {"since": start, "until": end.replace(tzinfo=None)},
            {"since": start - timedelta(seconds=1), "until": end},
            {"since": end, "until": end + timedelta(days=2)},
        ):
            assert (
                client.get(path, headers=build_internal_headers(), params=params).status_code == 422
            )
        assert (
            client.get(
                path,
                headers=build_internal_headers(),
                params={
                    "since": start,
                    "until": end,
                },
            ).status_code
            == 200
        )
