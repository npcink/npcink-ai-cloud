from datetime import UTC, datetime
from pathlib import Path

from app.core.db import get_session
from app.core.models import Site
from tests.api.test_portal_routes import (
    _build_client,
    _grant_account_member_access,
    _portal_headers_for_access,
    _request_portal_registration_code,
    _verify_portal_registration_code,
)
from tests.conftest import seed_site_auth
from tests.domain.test_provider_cny_reads import seed_read_costs

ACCOUNT_USAGE = "/portal/v1/account/usage-summary"
SITE_USAGE = "/portal/v1/sites/{}/usage-summary"
PUBLIC_WINDOW_FIELDS = {
    "start_at", "end_at", "runs_total", "provider_calls_total", "success_total", "error_total",
    "success_rate", "avg_latency_ms", "fallback_total", "fallback_rate", "tokens_in_total",
    "tokens_out_total", "active_sites_total", "latency_ms_p50", "latency_ms_p95",
    "last_seen_at",
}


def test_portal_usage_summary_keeps_public_windows_and_site_access(tmp_path: Path) -> None:
    url, client = _build_client(tmp_path)
    now = datetime.now(UTC)
    seed_read_costs(url, now)
    own, sister, foreign, archived = "site_alpha", "site_sister", "site_foreign", "site_archive"
    for site_id in (sister, foreign, archived):
        seed_site_auth(url, site_id=site_id, key_id=f"key-{site_id}")
    with get_session(url) as session:
        owner = session.get(Site, own)
        secondary = session.get(Site, sister)
        inactive = session.get(Site, archived)
        assert owner is not None and secondary is not None and inactive is not None
        secondary.account_id = inactive.account_id = owner.account_id
        owner.created_at = secondary.created_at = now
        inactive.status = "archived"
        session.commit()
    grant = _grant_account_member_access(client, site_id=own, email="summary-owner@example.com")
    grant = _grant_account_member_access(
        client, site_id=sister, email="summary-owner@example.com", idempotency_key="summary-sister",
    )
    other = _grant_account_member_access(
        client, site_id=foreign, email="summary-other@example.com", idempotency_key="summary-other",
    )
    owner_unselected = _portal_headers_for_access(grant, site_id="")
    owner_selected = _portal_headers_for_access(grant, site_id=own)
    foreign_selected = _portal_headers_for_access(other, site_id=foreign)
    for path, headers, identity_fields, sites, calls in (
        (SITE_USAGE.format(own), owner_selected, {"site_id": own}, 1, 6),
        (ACCOUNT_USAGE, owner_unselected, {"site_ids": [own, sister]}, 2, 6),
        (ACCOUNT_USAGE, owner_selected, {"site_ids": [own, sister]}, 2, 6),
        (f"{ACCOUNT_USAGE}?site_id={own}", owner_unselected, {"site_ids": [own]}, 1, 6),
        (f"{ACCOUNT_USAGE}?site_id={sister}", owner_unselected, {"site_ids": [sister]}, 1, 0),
        (SITE_USAGE.format(foreign), foreign_selected, {"site_id": foreign}, 1, 0),
    ):
        response = client.get(path, headers=headers)
        assert response.status_code == 200
        data = response.json()["data"]
        assert set(data) == {
            "timezone",
            "generated_at",
            "totals",
            "windows",
            "health",
            *identity_fields,
        }
        assert {key: data[key] for key in identity_fields} == identity_fields
        assert data["totals"]["sites_total"] == sites
        assert set(data["windows"]) == {"today", "rolling_24h"}
        assert all(set(window) == PUBLIC_WINDOW_FIELDS for window in data["windows"].values())
        rolling = data["windows"]["rolling_24h"]
        assert rolling["provider_calls_total"] == calls
    for path, headers in (
        (SITE_USAGE.format(own), foreign_selected),
        (f"{ACCOUNT_USAGE}?site_id={foreign}", owner_selected),
    ):
        assert client.get(path, headers=headers).status_code == 403
    for path in (ACCOUNT_USAGE, SITE_USAGE.format(own)):
        assert client.get(path).status_code == 401

    # A legitimate empty account must not pick up data from the non-empty database.
    email = "summary-no-sites@example.com"
    registration = _request_portal_registration_code(
        client, email=email, headers={"x-npcink-debug-portal-link": "1"},
    )
    _verify_portal_registration_code(client, email=email, code=registration["code"])
    response = client.get(ACCOUNT_USAGE)
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["site_ids"] == [] and data["totals"]["sites_total"] == 0
    for window in data["windows"].values():
        assert set(window) == PUBLIC_WINDOW_FIELDS
        assert window["runs_total"] == window["provider_calls_total"] == 0
