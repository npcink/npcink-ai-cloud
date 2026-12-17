from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.adapters.providers.base import ProviderExecutionError
from app.core.db import get_session
from app.core.models import (
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderConnection,
    ServiceSetting,
)
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
    ProviderBudgetService,
)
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
        seed_native_budget(session, daily_usd=2, monthly_usd=20)
        run, request = native_request("read-cny-budget")
        setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        # Seed the original USD in-flight counter as well, then isolate the explicit CNY policy.
        usd = ProviderBudgetService().reserve_legacy(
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
def test_incomplete_or_damaged_cny_stays_visible_and_old_patch_is_rejected(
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
        assert result.status_code == 422, result.text

    with get_session(url) as session:
        setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        assert setting.config_json == config and setting.enabled
        assert setting.updated_at.replace(tzinfo=None) == original_updated.replace(tzinfo=None)
        run, request = native_request(f"damaged-budget-{expected}")
        with pytest.raises(ProviderExecutionError) as rejected:
            reserve(session, run, request)
        assert rejected.value.error_code == "provider.budget_configuration_missing"
        session.commit()
        assert not list(session.scalars(select(ProviderBudgetCounter)))
        assert not list(session.scalars(select(ProviderBudgetClaim)))


@pytest.mark.parametrize("storage", ["config_json", "metadata_json"])
def test_retired_cny_connection_budget_is_unavailable_but_still_protected(
    tmp_path: Path,
    storage: str,
) -> None:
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
    assert runtime["status"] == "missing_config"
    assert runtime["items"] == []
    assert runtime["configuration_issues"] == [
        {"provider_id": "openai", "unit": "CNY", "status": "missing_config"},
    ]
    for i, patch in enumerate(({}, OLD_PAYLOAD)):
        result = client.patch(
            BUDGET_PATH,
            json=patch,
            headers=build_internal_headers(idempotency_key=f"legacy-fallback-no-overwrite-{i}"),
        )
        assert result.status_code == 422, result.text
    with get_session(url) as session:
        setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        assert setting.config_json == {"providers": {}} and setting.enabled
        assert not list(session.scalars(select(ProviderBudgetCounter)))


@pytest.mark.parametrize(("case", "expected_caps", "issue"), [
    ("alias", None, "missing_config"),
    ("disabled_and_diagnostic", None, "missing_config"),
    ("storage_id_owned_by_another_provider", None, "missing_config"),
    ("other_provider_only", None, "missing_config"),
    ("two_enabled_sources", None, "missing_config"),
    ("explicit_settings", (4, 40), None),
    ("explicit_usd", None, "shadowed_cny"),
    ("explicit_mixed", None, "mixed_units"),
    ("explicit_wrong_unit", None, "invalid_config"),
    ("explicit_damaged_class", None, "invalid_config"),
    ("explicit_damaged_row", None, "invalid_config"),
    ("explicit_null_row", None, "invalid_config"),
    ("damaged_container", None, "invalid_config"),
    ("damaged_container_unmarked", None, "invalid_config"),
    ("metadata_is_not_a_source", None, "missing_config"),
    ("invalid_metadata", None, "missing_config"),
    ("settings_key_is_not_runtime_provider", None, "missing_config"),
    ("disabled_settings", None, None),
])
def test_runtime_read_and_isolated_reserve_agree_on_native_budget_source(
    tmp_path: Path, case: str, expected_caps: tuple[int, int] | None, issue: str | None,
) -> None:
    native = {"daily_cny": 1, "monthly_cny": 10}
    other = {"daily_cny": 2, "monthly_cny": 20}
    legacy = {"daily_usd": 3, "monthly_usd": 30}
    url, client = _build_client(tmp_path)

    def connection(
        key: str, provider_id: str = "openai", budget: dict[str, int] | None = None, **kwargs: Any,
    ) -> ProviderConnection:
        return ProviderConnection(
            connection_id=key, display_name=key, provider_type="openai_compatible",
            config_json={
                "provider_id": provider_id, "spend_budget": native if budget is None else budget,
            },
            **kwargs,
        )

    providers: object = {
        "explicit_settings": {"openai": {"daily_cny": 4, "monthly_cny": 40}},
        "explicit_usd": {"openai": legacy},
        "settings_key_is_not_runtime_provider": {"main": native},
        "disabled_settings": {"openai": native},
        "explicit_mixed": {"openai": {**native, **legacy}},
        "explicit_wrong_unit": {"openai": {**native, "unit": "USD"}},
        "explicit_damaged_class": {"openai": {**native, "account_class": False}},
        "explicit_damaged_row": {"openai": [native]},
        "explicit_null_row": {"openai": None},
        "damaged_container": [native],
        "damaged_container_unmarked": [],
    }.get(case, {})
    with get_session(url) as session:
        seed_native_budget(session, **native)
        setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        setting.config_json = {"providers": providers}
        setting.enabled = case != "disabled_settings"
        if case != "other_provider_only":
            if case == "metadata_is_not_a_source":
                session.add(connection(
                    "main", metadata_json={"spend_budget": {"daily_cny": 5, "monthly_cny": 50}},
                ))
            elif case == "invalid_metadata":
                session.add(connection("main", metadata_json={"spend_budget": None}))
            else:
                session.add(connection("main"))
        if case in {"storage_id_owned_by_another_provider", "other_provider_only"}:
            session.add(connection("openai", "deepseek", budget=other))
        elif case == "disabled_and_diagnostic":
            session.add_all([
                connection("openai", budget=other, enabled=False),
                connection("check", budget=other, source_role="diagnostic_source"),
            ])
        elif case in {"two_enabled_sources", "explicit_settings"}:
            session.add(connection("openai", budget=other, source_role="dual_source"))
        session.commit()

    response = client.get(SETTINGS_PATH, headers=build_internal_headers())
    assert response.status_code == 200
    runtime = response.json()["data"]["settings"]["provider_budget"]["runtime"]
    items = [item for item in runtime["items"] if item["provider_id"] == "openai"]
    issues = [(row["provider_id"], row["status"]) for row in runtime["configuration_issues"]]
    expected_issues: list[tuple[str | None, str]] = []
    if case in {"storage_id_owned_by_another_provider", "other_provider_only"}:
        expected_issues.append(("deepseek", "missing_config"))
    if issue is not None and case != "other_provider_only":
        expected_issues.append((None if case.startswith("damaged_container") else "openai", issue))
    assert issues == expected_issues
    if case in {"other_provider_only", "disabled_settings"}:
        assert runtime["items"] == []
    if case == "disabled_settings":
        assert runtime["status"] == "disabled"
    if case == "settings_key_is_not_runtime_provider":
        assert runtime["missing_provider_ids"] == ["openai"]
    with get_session(url) as session:
        run, request = native_request(f"budget-source-{case}")
        if expected_caps is None:
            assert items == []
            with pytest.raises(ProviderExecutionError) as rejected:
                reserve(session, run, request)
            assert rejected.value.error_code == "provider.budget_configuration_missing"
            session.commit()  # denial does not rely on rolling back the caller
            assert not list(session.scalars(select(ProviderBudgetCounter)))
            assert not list(session.scalars(select(ProviderBudgetClaim)))
        else:
            day_and_month = [(i["period_kind"], i["unit"], i["limit_cost_cny"]) for i in items]
            assert day_and_month == [
                ("day", "CNY", expected_caps[0]), ("month", "CNY", expected_caps[1]),
            ]
            receipt = reserve(session, run, request)
            session.commit()
            counters = session.scalars(select(ProviderBudgetCounter))
            assert {(row.period_kind, row.unit, row.limit_cost) for row in counters} == {
                ("day", "CNY", expected_caps[0]), ("month", "CNY", expected_caps[1]),
            }
            claims = session.scalars(select(ProviderBudgetClaim))
            assert {row.claim_id for row in claims} == set(receipt.claim_ids)


def test_cny_budget_patch_saves_exact_caps_and_rejects_stale_or_unsafe_edits(
    tmp_path: Path,
) -> None:
    url, client = _build_client(tmp_path)
    with get_session(url) as session:
        session.add(
            ProviderConnection(
                connection_id="fixture-storage",
                display_name="Fixture",
                provider_type="openai_compatible",
                config_json={"provider_id": "openai"},
            )
        )
        session.commit()
    entry = {"provider_id": "openai", "daily_cny": 1e-9, "monthly_cny": 1}
    payload = {"expected_revision": None, "providers": [entry]}

    def patch(body, key):
        return client.patch(
            BUDGET_PATH, json=body, headers=build_internal_headers(idempotency_key=key)
        )

    response = patch(payload, "cny-create")
    assert response.status_code == 200, response.text
    budget = response.json()["data"]
    revision = budget["revision"]
    assert revision and budget["enabled"] is True
    assert budget["config"]["providers"] == [
        {**entry, "unit": "CNY", "account_class": "paid", "status": "ready"}
    ]
    for i, invalid in enumerate((
        {"providers": []},
        {"providers": [{**entry, "daily_cny": False}]},
        {"providers": [{**entry, "unit": "USD"}]},
        {"providers": [{**entry, "daily_usd": 1}]},
        {"providers": [{"provider_id": "openai", "daily_cny": 1}]},
        {"providers": [{**entry, "provider_id": "fixture-storage"}]},
        {"providers": [entry, entry]},
        {"enabled": False},
        {"require_provider_configuration": False},
        {"conservative_unpriced_cost_usd": 1},
        {"providers": [{**entry, "daily_cny": 1e-10}]},
    )):
        rejected = patch(
            {"expected_revision": revision, "providers": [entry], **invalid}, f"cny-invalid-{i}"
        )
        assert rejected.status_code == 422, rejected.text
    assert patch(payload, "cny-stale").status_code == 409
    with get_session(url) as session:
        saved = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        assert saved.config_json["providers"]["openai"]["daily_cny"] == 1e-9 and saved.enabled
        assert not list(session.scalars(select(ProviderBudgetCounter)))
        assert not list(session.scalars(select(ProviderBudgetClaim)))


def test_cny_budget_save_cannot_remove_scoped_limits_or_reset_old_claims(tmp_path: Path) -> None:
    url, client = _build_client(tmp_path)
    service = ProviderBudgetService()
    run, request = native_request("before-budget-save")
    with get_session(url) as session:
        seed_native_budget(session, daily_usd=1, monthly_usd=10)
        row = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        row.config_json = {**row.config_json, "conservative_unpriced_cost_usd": 0.125}
        session.add_all(
            [
                ProviderConnection(
                    connection_id=provider_id,
                    display_name=provider_id,
                    provider_type="openai_compatible",
                )
                for provider_id in ("openai", "other")
            ]
        )
        receipt = service.claim_for_dispatch(
            session=session,
            run=run,
            request=request,
            provider_id="openai",
            model_id=request.model_id,
        )
        assert receipt is not None
        session.commit()
    budget = client.get(SETTINGS_PATH, headers=build_internal_headers()).json()["data"]["settings"][
        "provider_budget"
    ]
    assert budget["config"]["providers"] == [{"provider_id": "openai", "status": "missing_config"}]
    assert "conservative_unpriced_cost_usd" not in budget["config"]
    entry = {"provider_id": "other", "daily_cny": 1, "monthly_cny": 10}
    payload = {"expected_revision": budget["revision"], "providers": [entry]}
    denied = client.patch(
        BUDGET_PATH, json=payload, headers=build_internal_headers(idempotency_key="budget-omission")
    )
    assert denied.status_code == 422
    assert denied.json()["error_code"] == "service_settings.provider_budget_provider_required"
    payload["providers"] = [{**entry, "provider_id": "openai"}]
    headers = build_internal_headers(idempotency_key="budget-replace")
    saved = client.patch(BUDGET_PATH, json=payload, headers=headers)
    assert saved.status_code == 200, saved.text
    assert client.patch(BUDGET_PATH, json=payload, headers=headers).status_code == 409
    with get_session(url) as session:
        run, request = native_request("after-budget-save")
        with pytest.raises(ProviderExecutionError) as rejected:
            service.claim_for_dispatch(
                session=session,
                run=run,
                request=request,
                provider_id="openai",
                model_id=request.model_id,
            )
        assert rejected.value.error_code == "provider.budget_configuration_missing"
        session.commit()
        rows = list(session.scalars(select(ProviderBudgetClaim)))
        assert {r.claim_id for r in rows} == set(receipt.claim_ids) and {r.unit for r in rows} == {
            "USD"
        }
        row = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        assert row.config_json["conservative_unpriced_cost_usd"] == 0.125 and row.enabled
        assert "daily_usd" not in row.config_json["providers"]["openai"]


def test_cny_budget_save_does_not_replace_an_unreadable_saved_provider_map(tmp_path: Path) -> None:
    url, client = _build_client(tmp_path)
    config = {"providers": [{"archived": {"daily_cny": 1, "monthly_cny": 10}}]}
    with get_session(url) as session:
        session.add_all(
            [
                ProviderConnection(
                    connection_id="openai", display_name="OpenAI", provider_type="openai_compatible"
                ),
                ServiceSetting(
                    setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                    setting_kind="runtime",
                    enabled=True,
                    config_json=config,
                ),
            ]
        )
        session.commit()
    budget = client.get(SETTINGS_PATH, headers=build_internal_headers()).json()["data"]["settings"][
        "provider_budget"
    ]
    rejected = client.patch(
        BUDGET_PATH,
        json={
            "expected_revision": budget["revision"],
            "providers": [{"provider_id": "openai", "daily_cny": 1, "monthly_cny": 10}],
        },
        headers=build_internal_headers(idempotency_key="budget-unreadable"),
    )
    assert rejected.status_code == 422, rejected.text
    assert rejected.json()["error_code"] == "service_settings.provider_budget_config_invalid"
    with get_session(url) as session:
        assert (
            session.get_one(
                ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET
            ).config_json
            == config
        )


def test_cny_budget_cap_edit_preserves_the_native_counter_scope(tmp_path: Path) -> None:
    url, client = _build_client(tmp_path)
    service = ProviderBudgetService()
    run, request = native_request("native-test-scope-first")
    with get_session(url) as session:
        session.add(
            ProviderConnection(
                connection_id="openai", display_name="OpenAI", provider_type="openai_compatible"
            )
        )
        seed_native_budget(session, daily_cny=1, monthly_cny=10)
        row = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        row.config_json = {
            "providers": {
                "openai": {**row.config_json["providers"]["openai"], "account_class": "test"}
            }
        }
        claims = reserve(session, run, request, service).claim_ids
        session.commit()
    budget = client.get(SETTINGS_PATH, headers=build_internal_headers()).json()["data"]["settings"][
        "provider_budget"
    ]
    saved = client.patch(
        BUDGET_PATH,
        json={
            "expected_revision": budget["revision"],
            "providers": [{"provider_id": "openai", "daily_cny": 0.000014, "monthly_cny": 10}],
        },
        headers=build_internal_headers(idempotency_key="budget-cap-edit"),
    )
    assert (
        saved.status_code == 200
        and saved.json()["data"]["config"]["providers"][0]["account_class"] == "test"
    )
    with get_session(url) as session:
        new_run, new_request = native_request("native-test-scope-next")
        with pytest.raises(ProviderExecutionError) as rejected:
            reserve(session, new_run, new_request, service)
        assert rejected.value.error_code == "provider.budget_exceeded"
        session.commit()
        assert set(session.scalars(select(ProviderBudgetClaim.claim_id))) == set(claims)
