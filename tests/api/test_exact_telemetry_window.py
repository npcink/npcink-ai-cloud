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
    # The first run starts in one slice but its call and meter land in the other.
    middle = start + timedelta(hours=1)
    split_totals = [
        client.get(BASE, headers=headers, params={**params, **bounds}).json()["data"]["totals"]
        for bounds in (
            {"until": middle.isoformat()},
            {"since": (middle + timedelta(microseconds=1)).isoformat()},
        )
    ]
    assert sum(row["runs"] for row in split_totals) == 2
    assert sum(row["usage_meter_events"] for row in split_totals) == 1
    assert sum(row["provider_calls"] for row in split_totals) == 0
    assert summary["provider_failures"][0]["latency_ms"] == 51
    assert summary["issue_last_seen_at"] == {
        "hosted_model.failed_runs": end.isoformat(),
        "hosted_model.provider_errors": end.isoformat(),
        "hosted_model.provider_call_gap": None,
        "hosted_model.unmetered_runs": None,
    }
    # Coverage follows durable associations, not the event display window.
    assert all(r["has_meter_event"] and r["provider_call_count"] == 1 for r in runs["items"])
    assert all("provider_calls" not in item for item in runs["items"])
    exact = {**params, "run_id": "start"}
    item = client.get(BASE + "/runs", headers=headers, params=exact).json()["data"]["items"][0]
    assert item["provider_calls"] == [{
        "provider_id": "fixture", "model_id": "fixture", "latency_ms": 51,
        "retry_count": 0, "fallback_used": False, "error_code": "provider.timeout",
        "tokens_in": 0, "tokens_out": 0,
    }]
    assert not item["provider_calls_truncated"]
    wrong_site = client.get(BASE + "/runs", headers=headers, params={**exact, "site_id": "other"})
    assert wrong_site.json()["data"]["items"] == []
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
            {"since": end - timedelta(days=180), "until": end - timedelta(days=179)},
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


def test_exact_run_provider_rows_are_bounded_and_ordered(tmp_path: Path) -> None:
    db, client = media._build_client(tmp_path)
    site = "site-media-001"
    now = datetime.now(UTC) - timedelta(minutes=5)
    with get_session(db) as session:
        session.add(media._run_record("many", site, status="failed", now=now))
        session.flush()
        for i in range(101):
            session.add(
                ProviderCallRecord(
                    run_id="many",
                    provider_id="fixture",
                    model_id=str(i),
                    instance_id="fixture",
                    region="fixture",
                    latency_ms=51,
                    retry_count=i,
                    created_at=now,
                )
            )
        session.commit()
    result = client.get(
        BASE + "/runs",
        headers=build_internal_headers(),
        params={"site_id": site, "run_id": "many"},
    ).json()["data"]["items"][0]
    assert result["provider_calls_truncated"] and result["provider_call_count"] == 101
    assert result["max_recorded_retry_count"] == 100
    assert [row["model_id"] for row in result["provider_calls"]] == [str(i) for i in range(100)]


def test_knowledge_count_requires_matching_site_and_success(tmp_path: Path) -> None:
    from app.core.models import SiteKnowledgeSearchMetric
    from app.domain.site_knowledge.contracts import SITE_KNOWLEDGE_SEARCH_ABILITY

    db, client = media._build_client(tmp_path)
    site = "site-media-001"
    now = datetime.now(UTC) - timedelta(minutes=5)
    with get_session(db) as session:
        for name in ("hit", "empty", "wrong-site", "missing", "failed"):
            run = media._run_record(name, site, status="succeeded", now=now)
            run.ability_name = SITE_KNOWLEDGE_SEARCH_ABILITY
            session.add(run)
            session.flush()
            if name != "missing":
                session.add(
                    SiteKnowledgeSearchMetric(
                        run_id=name,
                        site_id="site-media-002" if name == "wrong-site" else site,
                        status="failed" if name == "failed" else "succeeded",
                        intent="lookup",
                        result_count=0 if name == "empty" else 3,
                        embedding_provider="fixture",
                        embedding_model="fixture",
                        vector_backend="fixture",
                        query_hash="do-not-project",
                    )
                )
        session.commit()
    result = client.get(BASE + "/runs", headers=build_internal_headers(), params={"site_id": site})
    assert "do-not-project" not in result.text
    assert {i["run_id"]: i["search_result_count"] for i in result.json()["data"]["items"]} == {
        "hit": 3,
        "empty": 0,
        "wrong-site": None,
        "missing": None,
        "failed": None,
    }
