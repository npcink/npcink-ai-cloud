"""Development storage only. No provider traffic."""

import pytest
from sqlalchemy import select

from app.core.db import get_session
from app.core.models import ProviderBudgetClaim, ProviderConnection, ServiceSetting
from app.domain.provider_connections.admission import saved_connection_allowed
from app.domain.provider_connections.service import (
    ProviderConnectionAdminError,
    ProviderConnectionAdminService,
)
from app.domain.provider_connections.zhipu_account import ACCOUNT, KIND, ORIGIN
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET as BUDGET,
)
from app.domain.runtime.provider_budget import ProviderBudgetService
from tests.api.test_site_knowledge_runtime import _build_client

DRAFT = dict(provider_id=ACCOUNT, provider_type=KIND, base_url=ORIGIN)


def test_development_admin_account_lifecycle(tmp_path):
    from app.domain.service_settings import ServiceSettingsAdminService
    from app.domain.service_settings_projection import provider_budget_revision
    from tests.conftest import build_internal_headers

    url, settings, _, client = _build_client(
        tmp_path, settings_overrides={"environment": "development"}
    )
    path = "/internal/admin/v1/provider-connections"

    def directory():
        return client.get(path, headers=build_internal_headers()).json()["data"]

    assert directory()["managed_agent_endpoint"] == ORIGIN
    payload = dict(
        **DRAFT,
        connection_id=ACCOUNT,
        display_name="Zhipu",
        kind=KIND,
        enabled=False,
        source_role="execution_source",
        capability_ids=[],
        runtime_profile_ids=[],
        config={},
        metadata={},
    )
    for i, patch in enumerate(
        [dict(credential="synthetic-test-key"), dict(enabled=True), dict(credential="")]
    ):
        response = client.request(
            "POST" if not i else "PATCH",
            path if not i else f"{path}/{ACCOUNT}",
            headers=build_internal_headers(idempotency_key=f"managed-account-{i}"),
            json={**payload, **patch},
        )
        assert response.status_code == 200 and "synthetic-test-key" not in response.text, (
            response.status_code
        )
        data = directory()
        assert "synthetic-test-key" not in str(data)
        (row,) = data["connections"]
        assert row["configured"] == (i != 2) and row["enabled"] == (i == 1)
        assert row["verification_status"] == "not_observed" and not row["runtime_effective"]
        with get_session(url) as db:
            account = db.get(ProviderConnection, ACCOUNT)
            assert bool(account.secret_ciphertext) == (i != 2)
            assert not saved_connection_allowed("development", account)
            budget = ProviderBudgetService().admin_projection(session=db)
            assert budget["connections"][0]["budget_selectable"]
            assert budget["connections"][0]["provider_id"] == ACCOUNT
            assert not db.scalar(select(ProviderBudgetClaim))
            if i == 0:
                assert not db.get(ServiceSetting, BUDGET)
            else:
                limits = ProviderBudgetService().native_limits(db, (ACCOUNT,))[0][ACCOUNT]
                assert limits["daily_cny"] == 1 and limits["monthly_cny"] == 2
        if i == 0:
            ServiceSettingsAdminService(url, settings).save_provider_account_spend_budget(
                {
                    "expected_revision": provider_budget_revision(None),
                    "providers": [{"provider_id": ACCOUNT, "daily_cny": 1, "monthly_cny": 2}],
                }
            )
    settings.environment = "production"
    service = ProviderConnectionAdminService(url, settings)
    assert "managed_agent_endpoint" not in service.list_connections()
    with pytest.raises(ProviderConnectionAdminError):
        service.save_connection(payload, operation="update")


@pytest.mark.parametrize(
    "patch",
    [
        dict(base_url=ORIGIN + "fake"),
        dict(provider_type="openai_compatible"),
        dict(secretless=True),
        dict(capability_ids=["text"]),
        dict(connection_id="alias"),
        dict(source_role="diagnostic_source"),
    ],
)
def test_restrict_account(tmp_path, patch):
    url, settings, _, _ = _build_client(tmp_path, settings_overrides={"environment": "development"})
    service = ProviderConnectionAdminService(url, settings)
    with pytest.raises(ProviderConnectionAdminError):
        service.save_connection({**DRAFT, **patch})
