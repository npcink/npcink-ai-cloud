from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.core.config import Settings
from app.core.db import get_session
from app.core.models import Account, AccountSubscription
from app.domain.commercial.service import CommercialService
from tests.api.service_routes_test_support import _build_client
from tests.conftest import build_internal_headers


def test_subscription_expiry_matches_overview_before_pagination(tmp_path: Path) -> None:
    database_url, client = _build_client(tmp_path)
    now = datetime(2026, 12, 29, 14, 30, 12, 123456, tzinfo=UTC)
    cutoff = now + timedelta(days=7)
    cases = [
        ("active", cutoff),
        ("trialing", now + timedelta(days=1)),
        ("past_due", now - timedelta(days=1)),
        ("suspended", now),
        ("expired", now),
        ("canceled", now),
        ("active", None),
        ("active", cutoff + timedelta(microseconds=1)),
    ]
    with get_session(database_url) as session:
        for index, (status, end) in enumerate(cases):
            key = f"expiry-{index}"
            session.add(Account(account_id=key, name=key))
            session.add(
                AccountSubscription(
                    subscription_id=key,
                    account_id=key,
                    plan_id="expiry-plan",
                    plan_version_id="expiry-v1",
                    status=status,
                    started_at=now - timedelta(days=30),
                    current_period_start_at=now - timedelta(days=30),
                    current_period_end_at=end,
                    metadata_json={},
                )
            )
        session.commit()

    service = CommercialService(
        database_url,
        now_factory=lambda: now,
        settings=Settings(_env_file=None, environment="test", database_url=database_url),
    )
    expiry = service.get_admin_overview()["expiring_subscriptions"]
    assert isinstance(expiry, dict)
    assert expiry["within_7_days"] == 4
    assert expiry["within_7_days_expires_before"] == cutoff.isoformat()
    ids = []
    for offset in (0, 2):
        response = client.get(
            "/internal/admin/v1/subscriptions",
            headers=build_internal_headers(),
            params={
                "risk": "all",
                "status_group": "active",
                "sort": "expiry",
                "expires_before": expiry["within_7_days_expires_before"],
                "limit": 2,
                "offset": offset,
            },
        )
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["total"] == expiry["within_7_days"]
        assert data["pagination"]["has_more"] is (offset == 0)
        ids.extend(item["subscription"]["subscription_id"] for item in data["items"])
    assert ids == ["expiry-2", "expiry-3", "expiry-1", "expiry-0"]
