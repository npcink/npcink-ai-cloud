from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.main import create_app
from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import CustomerJourneyEvent
from app.core.services import CloudServices
from app.domain.customer_journey.service import CustomerJourneyService
from tests.conftest import (
    TEST_ADMIN_SESSION_SECRET,
    TEST_INTERNAL_AUTH_TOKEN,
    TEST_PORTAL_JWT_SECRET,
)


def _build_client(tmp_path: Path) -> tuple[str, TestClient]:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'customer-journey.sqlite3'}"
    init_schema(database_url)
    settings = Settings(
        project_name="Npcink AI Cloud Test",
        environment="test",
        database_url=database_url,
        redis_url="redis://localhost:6379/0",
        internal_auth_token=TEST_INTERNAL_AUTH_TOKEN,
        admin_session_secret=TEST_ADMIN_SESSION_SECRET,
        portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
    )
    return database_url, TestClient(create_app(CloudServices(settings=settings)))


def test_customer_journey_transport_is_retired(tmp_path: Path) -> None:
    database_url, client = _build_client(tmp_path)
    for method, path in (
        ("POST", "/v1/customer-journey/events"),
        ("GET", "/v1/customer-journey/summary"),
        ("POST", "/portal/v1/sites/{site_id}/customer-journey/events"),
    ):
        assert path not in client.app.openapi()["paths"]
        assert client.request(method, path.format(site_id="site_journey")).status_code == 404
    with get_session(database_url) as session:
        assert session.scalar(select(CustomerJourneyEvent)) is None


def test_customer_journey_cleanup_uses_180_day_default(tmp_path: Path) -> None:
    database_url, _client = _build_client(tmp_path)
    now = datetime.now(UTC)
    with get_session(database_url) as session:
        for event_id, age_days in (("old-event", 181), ("kept-event", 179)):
            session.add(
                CustomerJourneyEvent(
                    dedupe_key=f"dedupe-{event_id}",
                    site_id="site_journey",
                    event_id=event_id,
                    session_hash=f"hash-{event_id}",
                    surface="portal",
                    journey="login",
                    step="succeeded",
                    occurred_at=now - timedelta(days=age_days),
                    received_at=now - timedelta(days=age_days),
                )
            )
        session.commit()

    result = CustomerJourneyService(database_url).cleanup_expired_events(now=now)
    assert result["retention_days"] == 180
    assert result["purged_events"] == 1
    with get_session(database_url) as session:
        event_ids = set(session.scalars(select(CustomerJourneyEvent.event_id)))
    assert event_ids == {"kept-event"}
