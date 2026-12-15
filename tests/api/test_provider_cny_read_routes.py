from datetime import UTC, datetime

from tests.api.service_routes_test_support import _build_client
from tests.conftest import build_auth_headers, build_internal_headers, seed_site_auth
from tests.domain.test_provider_cny_reads import seed_read_costs


def test_usage_summary_cny_evidence_is_additive_and_site_scoped(tmp_path):
    url, client = _build_client(tmp_path)
    seed_read_costs(url, datetime.now(UTC))
    seed_site_auth(url, site_id="site_other", key_id="key_site_other", scopes=["stats:read"])
    path = "/v1/usage/summary"
    own = client.get(path, headers=build_auth_headers("GET", path, site_id="site_alpha"))
    assert own.status_code == 200
    own_window = own.json()["data"]["windows"]["rolling_24h"]
    assert own_window["provider_cost_cny"] == {
        "amount": 0.00378604, "status": "partial", "known_count": 4, "unknown_count": 2,
        "legacy_missing_snapshot_count": 1,
    }
    assert own_window["cost_total"] == 0.000373
    other = client.get(path, headers=build_auth_headers(
        "GET", path, site_id="site_other", key_id="key_site_other",
    ))
    assert other.status_code == 200
    other_window = other.json()["data"]["windows"]["rolling_24h"]
    assert other_window["provider_cost_cny"] == {
        "amount": None, "status": "no_samples", "known_count": 0, "unknown_count": 0,
        "legacy_missing_snapshot_count": 0,
    }
    assert other_window["provider_calls_total"] == 0


def test_commercial_meter_preserves_micro_amount_and_legacy_missing_count(tmp_path):
    url, client = _build_client(tmp_path)
    ids = seed_read_costs(url, datetime.now(UTC))
    response = client.get(
        "/internal/service/sites/site_alpha/usage-meter?limit=100",
        headers=build_internal_headers(),
    )
    assert response.status_code == 200
    payload = response.json()["data"]
    totals = payload["totals"]
    assert totals["cost_cny"] == 0.00378604
    assert (totals["cost_cny_known_count"], totals["cost_cny_unknown_count"]) == (4, 2)
    assert totals["cost_cny_snapshot_missing_count"] == 1
    micro = next(item for item in payload["items"] if (
        item["provider_call_id"] == ids["micro"] and item["meter_key"] == "cost_cny"
    ))
    assert (micro["quantity"], micro["currency"]) == (0.00000004, "CNY")
