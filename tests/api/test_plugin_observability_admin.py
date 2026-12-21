from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import PluginObservabilityEvent, Site
from app.core.services import CloudServices
from app.domain.observability.plugin_events import (
    EXPECTED_PLUGIN_SLUGS,
    PORTAL_BASELINE_PLUGIN_SLUGS,
    PluginObservabilityService,
)
from tests.conftest import seed_site_auth


def _build_client(tmp_path: Path) -> tuple[str, TestClient]:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'plugin-obs-admin.sqlite3'}"
    init_schema(database_url)
    seed_site_auth(database_url, site_id="site-001", scopes=["stats:read"])
    seed_site_auth(database_url, site_id="site-002", scopes=["stats:read"])
    settings = Settings(
        project_name="Npcink AI Cloud Test",
        environment="test",
        database_url=database_url,
        redis_url="redis://localhost:6379/0",
    )
    return database_url, TestClient(create_app(CloudServices(settings=settings)))


def _seed_plugin_events(database_url: str) -> None:
    now = datetime.now(UTC)
    events = [
        PluginObservabilityEvent(
            dedupe_key="dedupe-admin-001",
            site_id="site-001",
            key_id="key_default",
            schema_version="2026-06-01",
            plugin_slug="npcink-abilities-toolkit",
            plugin_version="0.1.0",
            source="local",
            event_kind="abilities.callback.completed",
            event_id="evt_admin_001",
            status="ok",
            latency_ms=15,
            ability_id="npcink-abilities-toolkit/create-draft",
            captured_at=now - timedelta(minutes=5),
            received_at=now - timedelta(minutes=5),
        ),
        PluginObservabilityEvent(
            dedupe_key="dedupe-admin-002",
            site_id="site-001",
            key_id="key_default",
            schema_version="2026-06-01",
            plugin_slug="npcink-abilities-toolkit",
            plugin_version="0.1.0",
            source="local",
            event_kind="abilities.callback.failed",
            event_id="evt_admin_002",
            status="error",
            error_code="abilities.callback_timeout",
            latency_ms=5000,
            ability_id="npcink-abilities-toolkit/create-draft",
            payload_json={"sensitive": "data"},
            captured_at=now - timedelta(minutes=3),
            received_at=now - timedelta(minutes=3),
        ),
        PluginObservabilityEvent(
            dedupe_key="dedupe-admin-003",
            site_id="site-002",
            key_id="key_default",
            schema_version="2026-06-01",
            plugin_slug="npcink-governance-core",
            plugin_version="0.1.0",
            source="local",
            event_kind="core.proposal.create",
            event_id="evt_admin_003",
            status="ok",
            latency_ms=10,
            ability_id="npcink-abilities-toolkit/generate",
            captured_at=now - timedelta(minutes=10),
            received_at=now - timedelta(minutes=10),
        ),
        PluginObservabilityEvent(
            dedupe_key="dedupe-admin-004",
            site_id="site-002",
            key_id="key_default",
            schema_version="2026-06-01",
            plugin_slug="npcink-governance-core",
            plugin_version="0.1.0",
            source="local",
            event_kind="core.proposal.create",
            event_id="evt_admin_004",
            status="ok",
            latency_ms=25,
            ability_id="npcink-abilities-toolkit/generate",
            payload_json={"extra": "info"},
            captured_at=now - timedelta(minutes=8),
            received_at=now - timedelta(minutes=8),
        ),
    ]
    with get_session(database_url) as session:
        session.get(Site, "site-001").name = "Primary Support Site"
        session.get(Site, "site-001").site_url = "https://primary.example.test"
        session.get(Site, "site-002").name = "Secondary Support Site"
        session.get(Site, "site-002").site_url = "https://secondary.example.test"
        session.add_all(events)
        session.commit()


def test_plugin_observability_expected_plugins_include_cloud_addon() -> None:
    assert EXPECTED_PLUGIN_SLUGS == (
        "npcink-abilities-toolkit",
        "npcink-governance-core",
        "npcink-ai-client-adapter",
        "npcink-cloud-addon",
    )
    assert PORTAL_BASELINE_PLUGIN_SLUGS == ("npcink-cloud-addon",)


def test_failure_statuses_agree_across_summary_groups_timeline_and_history(tmp_path: Path) -> None:
    from app.domain.observability.plugin_event_history import get_plugin_event_history

    database_url, client = _build_client(tmp_path)
    now = datetime.now(UTC) - timedelta(seconds=1)
    cases = [
        ("error", "failure.error"),
        ("failed", "failure.failed"),
        ("error", None),
        ("failed", ""),
        ("ok", "diagnostic.only"),
        ("warning", "diagnostic.warning"),
    ]
    with get_session(database_url) as session:
        for index, (status, code) in enumerate(cases):
            session.add(PluginObservabilityEvent(
                dedupe_key=f"failure-status-{index}", site_id="site-001",
                key_id="key_default", schema_version="2026-06-01",
                plugin_slug="npcink-cloud-addon", event_kind="operation.completed",
                source="local", status=status, error_code=code,
                received_at=now, captured_at=now,
            ))
        session.commit()

    data = PluginObservabilityService(database_url).get_summary(site_id="site-001")
    assert data["totals"]["events_total"] == 6
    assert data["totals"]["error_total"] == 4
    assert sum(row["error_total"] for row in data["timeline"]) == 4
    assert sum(row["error_total"] for row in data["plugins"]) == 4
    assert sum(row["error_total"] for row in data["plugins"][0]["event_kinds"]) == 4
    assert sum(row["count"] for row in data["errors"]) == 4
    assert {row["error_code"] for row in data["errors"]} == {
        "failure.error", "failure.failed", "",
    }
    assert len(data["recent_errors"]) == 4
    history = get_plugin_event_history(database_url, status="failed")
    assert history["totals"]["failed"] == 4
    assert history["totals"]["events"] == 4


def test_retired_dashboard_and_workflow_are_not_routable(tmp_path: Path) -> None:
    _, client = _build_client(tmp_path)
    path = "/internal/admin/v1/plugin-observability"
    assert client.get(path).status_code == 404
    assert client.post(f"{path}/attention-state", json={}).status_code == 404
    assert client.get(f"{path}/history").status_code == 401


def test_old_mute_cannot_hide_current_site_alert(tmp_path: Path) -> None:
    from app.core.models import PluginObservabilityAttentionState

    database_url, _ = _build_client(tmp_path)
    _seed_plugin_events(database_url)
    service = PluginObservabilityService(database_url)
    now = datetime.now(UTC)
    before = service.get_summary(site_id="site-001", now=now)
    item = before["attention"][0]
    with get_session(database_url) as session:
        session.add(PluginObservabilityAttentionState(
            attention_key=item["attention_key"], attention_code=item["code"],
            site_id="site-001", workflow_status="muted", muted_until=now + timedelta(days=1),
        ))
        session.commit()
    after = service.get_summary(site_id="site-001", now=now)
    assert after == before
    assert after["attention_workflow"]["muted"] == 0
    assert after["attention_workflow"]["active"] == len(after["attention"])
