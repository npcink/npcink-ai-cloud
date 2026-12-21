from datetime import UTC, datetime

from app.core.db import get_session
from app.core.models import RunRecord
from tests.api.service_routes_test_support import _build_client
from tests.conftest import build_auth_headers, build_internal_headers, seed_site_auth
from tests.domain.test_native_call_metering import RUN_ID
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
    assert "cost_total" not in own_window
    other = client.get(path, headers=build_auth_headers(
        "GET", path, site_id="site_other", key_id="key_site_other",
    ))
    assert other.status_code == 200
    other_window = other.json()["data"]["windows"]["rolling_24h"]
    assert other_window["provider_cost_cny"] == {
        "amount": None, "status": "no_samples", "known_count": 0, "unknown_count": 0,
        "legacy_missing_snapshot_count": 0,
    }
    assert other_window["provider_calls_total"] == 0 and "cost_total" not in other_window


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


def test_provider_resource_and_economics_routes_expose_cny_without_relabeling_usd(tmp_path):
    url, client = _build_client(tmp_path)
    now = datetime.now(UTC)
    seed_read_costs(url, now)
    headers = build_internal_headers()
    health_response = client.get("/internal/admin/v1/ai-resources", headers=headers)
    assert health_response.status_code == 200
    data = health_response.json()["data"]
    row, = data["provider_model_health"]["rows"]
    assert row["provider_cost_cny"] == {
        "amount": 0.00378604, "status": "partial", "known_count": 4, "unknown_count": 2,
        "legacy_missing_snapshot_count": 1,
    }
    assert not {"cost", "cost_currency"} & row.keys()
    features = {item["feature_id"]: item for item in data["feature_model_usage"]}
    recent = features["content_support"]["last_provider_call"]
    assert recent["provider_cost_cny"]["amount"] == 0.00182
    assert recent["provider_cost_cny"]["status"] == "complete"
    assert not {"cost", "cost_currency"} & recent.keys()
    economics_path = "/internal/admin/v1/economics/usage-by-family"
    response = client.get(economics_path, params={"month": now.strftime("%Y-%m")}, headers=headers)
    assert response.status_code == 200
    economics = response.json()["data"]
    assert economics["families"]["text"]["provider_call_count"] == 6
    assert economics["provider_cost_cny"] == row["provider_cost_cny"]
    assert "provider_call_total_usd" not in economics
    assert "provider_call_cost_usd" not in economics["families"]["text"]
    empty = client.get(economics_path, params={"month": "2001-01"}, headers=headers)
    assert empty.status_code == 200
    assert empty.json()["data"]["provider_cost_cny"]["status"] == "no_samples"


def test_runtime_cost_stays_in_existing_run_and_internal_read_scopes(tmp_path):
    url, client = _build_client(tmp_path)
    now = datetime.now(UTC)
    seed_read_costs(url, now)
    seed_site_auth(url, site_id="site_alpha", scopes=["runtime:read"], key_id="key-owner")
    seed_site_auth(url, site_id="site_other", scopes=["runtime:read"], key_id="key-other")
    with get_session(url) as session:
        run = session.get(RunRecord, RUN_ID)
        run.status, run.result_json, run.finished_at = "succeeded", {"text": "fixture"}, now
        session.commit()
    path = f"/v1/runs/{RUN_ID}/result"
    owner = build_auth_headers("GET", path, site_id="site_alpha", key_id="key-owner")
    other = build_auth_headers("GET", path, site_id="site_other", key_id="key-other")
    out = client.get(path, headers=owner)
    assert out.status_code == 200
    assert out.json()["data"]["provider_calls"][0]["provider_cost_cny"]["amount"] == 0.00182
    assert "cost" not in out.json()["data"]["provider_calls"][0]
    assert client.get(path, headers=other).status_code == 404
    assert client.get(path).status_code == 401
    for url_path in (
        "/internal/service/runtime/provider-evidence/summary",
        "/internal/admin/v1/runtime-telemetry",
    ):
        assert client.get(url_path, headers=owner).status_code == 401
        out = client.get(
            url_path, headers=build_internal_headers(), params={"site_id": "site_alpha"},
        )
        assert out.status_code == 200
        data = out.json()["data"]
        row = data["summary"] if "lanes" in data else data["profile_groups"][0]
        assert row["provider_cost_cny"]["status"] == "partial"
        assert row["provider_cost_cny"]["amount"] == 0.00378604
