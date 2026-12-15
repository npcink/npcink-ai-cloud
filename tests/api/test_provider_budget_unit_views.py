from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.db import get_session
from app.core.models import ProviderBudgetClaim, ProviderBudgetCounter, ServiceSetting
from app.domain.runtime.provider_budget import SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET
from tests.api.test_service_settings_routes import _build_client
from tests.conftest import build_internal_headers
from tests.domain.test_native_provider_budget import native_request, reserve, seed_native_budget

SETTINGS_PATH = "/internal/service/admin/service-settings"
BUDGET_PATH = SETTINGS_PATH + "/provider-account-spend-budget"
OLD_PAYLOAD = {
    "enabled": True,
    "providers": [{"provider_id": "openai", "daily_usd": 2, "monthly_usd": 12}],
}


def test_budget_views_read_current_cny_claim_at_explicit_unit_and_precision(tmp_path: Path) -> None:
    url, client = _build_client(tmp_path)
    with get_session(url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=10, daily_usd=2, monthly_usd=20)
        run, request = native_request("read-cny-budget")
        setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        # Seed the original USD in-flight counter as well, then isolate the explicit CNY policy.
        from app.domain.runtime.provider_budget import ProviderBudgetService

        usd = ProviderBudgetService().claim_before_dispatch(
            session=session,
            run=run,
            request=request,
            provider_id="openai",
            model_id=request.model_id,
        )
        assert usd is not None
        setting.config_json = {"providers": {"openai": {"daily_cny": 1, "monthly_cny": 10}}}
        claim = reserve(session, run, request)
        assert claim.estimated_cost_cny == 0.000014
        session.commit()
    response = client.get(SETTINGS_PATH, headers=build_internal_headers())
    assert response.status_code == 200
    budget = response.json()["data"]["settings"]["provider_budget"]
    (provider,) = budget["config"]["providers"]
    assert provider == {
        "provider_id": "openai",
        "account_class": "paid",
        "unit": "CNY",
        "status": "ready",
        "daily_cny": 1.0,
        "monthly_cny": 10.0,
    }
    runtime = budget["runtime"]
    assert runtime["status"] == "ok" and runtime["missing_provider_ids"] == []
    assert runtime["legacy_write_allowed"] is False
    entries = {item["period_kind"]: item for item in runtime["items"]}
    for key, limit, rest in (("day", 1, 0.999986), ("month", 10, 9.999986)):
        item = entries[key]
        assert item["unit"] == "CNY"
        assert (item["limit_cost_cny"], item["reserved_cost_cny"], item["remaining_cost_cny"]) == (
            limit,
            0.000014,
            rest,
        )
        assert not {"limit_cost_usd", "reserved_cost_usd", "remaining_cost_usd"} & item.keys()
    with get_session(url) as session:
        assert {row.unit for row in session.scalars(select(ProviderBudgetCounter))} == {
            "USD",
            "CNY",
        }
        assert len(list(session.scalars(select(ProviderBudgetClaim)))) == 4
    blocked = client.patch(
        BUDGET_PATH,
        json={"enabled": True, "providers": [{"provider_id": "openai", "daily_cny": 1}]},
        headers=build_internal_headers(idempotency_key="read-cny-write-closed"),
    )
    assert blocked.status_code == 422


@pytest.mark.parametrize(
    ("policy", "expected"),
    [
        ({"daily_cny": 1}, "missing_config"),
        ({"daily_cny": None, "monthly_cny": 10}, "invalid_config"),
        ({"daily_cny": "bad", "monthly_usd": 10}, "mixed_units"),
        ([{"daily_cny": 1}], "invalid_config"),
    ],
)
def test_incomplete_or_damaged_cny_stays_visible_and_old_patch_never_overwrites(
    tmp_path: Path,
    policy: object,
    expected: str,
) -> None:
    url, client = _build_client(tmp_path)
    config = {"providers": {"openai": policy}}
    with get_session(url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=10)
        setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        setting.config_json = config
        session.commit()
        original_updated = setting.updated_at
    response = client.get(SETTINGS_PATH, headers=build_internal_headers())
    assert response.status_code == 200
    budget = response.json()["data"]["settings"]["provider_budget"]
    (entry,) = budget["config"]["providers"]
    assert entry["status"] == expected and "daily_usd" not in entry
    runtime = budget["runtime"]
    assert runtime["status"] == "missing_config"
    assert runtime["missing_provider_ids"] == ["openai"] and runtime["items"] == []
    assert runtime["configuration_issues"][0]["status"] == expected
    for index, payload in enumerate(({}, {"enabled": False, "providers": []}, OLD_PAYLOAD)):
        result = client.patch(
            BUDGET_PATH,
            json=payload,
            headers=build_internal_headers(idempotency_key=f"legacy-form-refused-{index}"),
        )
        assert result.status_code == 409, result.text
        assert result.json()["error_code"] == "service_settings.provider_budget_cny_protected"
    with get_session(url) as session:
        setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        assert setting.config_json == config and setting.enabled
        assert setting.updated_at.replace(tzinfo=None) == original_updated.replace(tzinfo=None)
        assert not list(session.scalars(select(ProviderBudgetCounter)))
        assert not list(session.scalars(select(ProviderBudgetClaim)))


@pytest.mark.parametrize("storage", ["config_json", "metadata_json"])
def test_legacy_form_cannot_disable_or_shadow_cny_connection_fallback(
    tmp_path: Path,
    storage: str,
) -> None:
    from app.core.models import ProviderConnection

    url, client = _build_client(tmp_path)
    with get_session(url) as session:
        seed_native_budget(session)
        setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        setting.config_json = {"providers": {}}
        session.add(
            ProviderConnection(
                connection_id="openai",
                display_name="local fixture",
                provider_type="openai_compatible",
                **{storage: {"spend_budget": {"daily_cny": 1, "monthly_cny": 10}}},
            )
        )
        session.commit()
    response = client.get(SETTINGS_PATH, headers=build_internal_headers())
    runtime = response.json()["data"]["settings"]["provider_budget"]["runtime"]
    assert runtime["status"] == "ok" and runtime["legacy_write_allowed"] is False
    assert {item["limit_cost_cny"] for item in runtime["items"]} == {1, 10}
    for i, patch in enumerate(({}, OLD_PAYLOAD)):
        result = client.patch(
            BUDGET_PATH,
            json=patch,
            headers=build_internal_headers(idempotency_key=f"legacy-fallback-no-overwrite-{i}"),
        )
        assert result.status_code == 409, result.text
    with get_session(url) as session:
        setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        assert setting.config_json == {"providers": {}} and setting.enabled
        assert not list(session.scalars(select(ProviderBudgetCounter)))
