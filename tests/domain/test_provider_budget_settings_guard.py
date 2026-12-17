from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event

import pytest
from sqlalchemy import event, select

from app.core.config import Settings
from app.core.db import get_engine, get_session, init_schema
from app.core.models import ProviderBudgetCounter, ProviderConnection, ServiceSetting
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
    ProviderBudgetService,
)
from app.domain.service_settings import ServiceSettingsAdminError, ServiceSettingsAdminService
from tests.domain.test_native_provider_budget import native_request, reserve, seed_native_budget
from tests.domain.test_native_text_pricing import QUOTE
from tests.domain.test_provider_budget_postgres import (  # noqa: F401 (fixture registration)
    disposable_pg,
    disposable_pg_schema,
)

SETTING = SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET
CNY_ENTRY = {"provider_id": "openai", "daily_cny": 2e-9, "monthly_cny": 3e-9}
CNY_CONFIG = {"providers": {"openai": {"daily_cny": 3e-9, "monthly_cny": 3e-9}}}


@pytest.mark.parametrize(
    ("backend", "initial_insert"),
    [
        ("sqlite", False),
        ("postgres", False),
        ("postgres", True),
    ],
)
def test_cny_save_waits_and_rereads_before_replacing_budget(
    backend: str,
    initial_insert: bool,
    tmp_path: Path,
    request: pytest.FixtureRequest,
) -> None:
    if backend == "postgres":
        url = request.getfixturevalue("disposable_pg")
    else:
        url = f"sqlite+pysqlite:///{tmp_path / 'old-budget-write.db'}"
        init_schema(url)
    engine = get_engine(url)
    admin = ServiceSettingsAdminService(url, Settings(_env_file=None, environment="test"))
    with get_session(url) as session:
        session.add(
            ProviderConnection(
                connection_id="openai", provider_type="openai_compatible", display_name="OpenAI"
            )
        )
        session.commit()
    revision = None
    if not initial_insert:
        revision = admin.save_provider_account_spend_budget(
            {"expected_revision": None, "providers": [CNY_ENTRY]}
        )["revision"]
    waiting = Event()
    old_started = Event()

    def about_to_wait(_conn, _cursor, statement, _params, _context, _executemany):
        if old_started.is_set() and (
            (backend == "sqlite" and "BEGIN IMMEDIATE" in statement)
            or (backend == "postgres" and initial_insert and "ON CONFLICT" in statement)
            or (backend == "postgres" and not initial_insert and "FOR UPDATE" in statement)
        ):
            waiting.set()

    def stale_form() -> str:
        old_started.set()
        try:
            admin.save_provider_account_spend_budget(
                {"expected_revision": revision, "providers": [CNY_ENTRY]}
            )
        except ServiceSettingsAdminError as error:
            assert error.status_code == 409
            return error.error_code
        return "unexpected write"

    event.listen(engine, "before_cursor_execute", about_to_wait)
    try:
        with ThreadPoolExecutor(1) as pool, get_session(url) as session:
            setting = session.get(ServiceSetting, SETTING)
            if setting is None:
                setting = ServiceSetting(setting_id=SETTING, setting_kind="runtime", enabled=True)
                session.add(setting)
            setting.config_json = CNY_CONFIG
            setting.updated_at = datetime(2026, 12, 31, tzinfo=UTC)
            session.flush()
            result = pool.submit(stale_form)
            observed = waiting.wait(5)
            session.commit()
            assert observed, "the old form did not contend on the budget write boundary"
            assert result.result(timeout=5) == "service_settings.provider_budget_revision_changed"
        with get_session(url) as session:
            assert session.get_one(ServiceSetting, SETTING).config_json == CNY_CONFIG
    finally:
        event.remove(engine, "before_cursor_execute", about_to_wait)


def test_budget_read_uses_tick_precision_and_cannot_hide_a_damaged_counter(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'native-views.db'}"
    init_schema(url)
    clock = [datetime(2026, 12, 31, 23, 59, tzinfo=UTC)]
    budget = ProviderBudgetService(now_factory=lambda: clock[0])
    run, request = native_request(
        "new-budget-view",
        quote={**QUOTE, "price_input": 0, "price_output": 0.001, "price_cache_read": 0},
    )
    with get_session(url) as session:
        seed_native_budget(session, daily_cny=2e-9, monthly_cny=3e-9)
        assert reserve(session, run, request, budget).estimated_cost_cny == 1e-9
        first = budget.admin_projection(session=session)
        day, month = first["items"]
        assert (day["limit_cost_cny"], day["reserved_cost_cny"], day["remaining_cost_cny"]) == (
            2e-9,
            1e-9,
            1e-9,
        )
        assert month["limit_cost_cny"] == 3e-9
        clock[0] += timedelta(minutes=2)
        next_year = budget.admin_projection(session=session)
        assert {item["reserved_cost_cny"] for item in next_year["items"]} == {0.0}
        clock[0] -= timedelta(minutes=2)
        damaged = session.scalars(
            select(ProviderBudgetCounter).where(
                ProviderBudgetCounter.period_kind == "day",
            )
        ).one()
        damaged.unit = "USD"
        session.flush()
        projection = budget.admin_projection(session=session)
        assert projection["status"] == "missing_config"
        assert projection["configuration_issues"][0]["status"] == "invalid_counter"
        assert [item["period_kind"] for item in projection["items"]] == ["month"]
