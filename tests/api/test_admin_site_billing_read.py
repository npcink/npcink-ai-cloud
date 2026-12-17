from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import event, select

from app.adapters.repositories.commercial_repository import CommercialRepository
from app.api.routes import service as service_routes
from app.core.db import get_engine, get_session, init_schema
from app.core.models import AccountSubscription, BillingSnapshot, Site, UsageMeterEvent
from app.domain.commercial.service import CommercialService
from app.domain.runtime.provider_budget import ProviderBudgetService
from tests.api.service_routes_test_support import _build_client
from tests.conftest import build_internal_headers
from tests.domain.test_native_call_metering import finish_bound, reserve_bound, seed_metering_run
from tests.domain.test_native_provider_budget import seed_native_budget
from tests.domain.test_native_text_pricing import QUOTE
from tests.domain.test_provider_budget_postgres import (  # noqa: F401 (fixture registration)
    disposable_pg,
    disposable_pg_schema,
)
from tests.domain.test_provider_cny_reads import READ_NOW, seed_read_costs


def test_site_billing_reads_period_once_for_all_sections(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    url, client = _build_client(tmp_path)
    seed_read_costs(url)
    service = CommercialService(url, now_factory=lambda: READ_NOW)
    monkeypatch.setattr(service_routes, "_get_commercial_service", lambda _: service)
    with get_session(url) as session:
        subscription = session.scalars(select(AccountSubscription)).one()
        subscription.current_period_end_at = READ_NOW - timedelta(seconds=1)
        session.add(Site(site_id="site_other", account_id=subscription.account_id, name="Other"))
        session.commit()
    snapshot = service.rebuild_billing_snapshot("site_alpha")
    with get_session(url) as session:
        session.add(BillingSnapshot(
            snapshot_id="later-window", site_id="site_alpha",
            subscription_id=snapshot["subscription_id"], currency="CNY",
            period_start_at=READ_NOW, period_end_at=READ_NOW + timedelta(days=30),
        ))
        session.commit()

    statements = []
    settings_reads = []
    aggregations = []
    aggregate = service._aggregate_accounting_costs

    def collect_sql(conn, cursor, statement, params, context, executemany):
        statements.append(statement)
        if "FROM service_settings" in statement:
            settings_reads.append(params)

    def collect_aggregate(events, *, by_family=None):
        aggregations.append(len(events))
        return aggregate(events, by_family=by_family)

    monkeypatch.setattr(service, "_aggregate_accounting_costs", collect_aggregate)
    path = "/internal/service/admin/sites/site_alpha"
    with client:
        assert client.get(path).status_code == 401
        engine = get_engine(url)
        event.listen(engine, "before_cursor_execute", collect_sql)
        try:
            response = client.get(path, headers=build_internal_headers())
        finally:
            event.remove(engine, "before_cursor_execute", collect_sql)
        assert response.status_code == 200
        detail = response.json()["data"]
        assert len(aggregations) == 1 and aggregations[0] > 20
        assert sum("FROM usage_meter_events" in sql for sql in statements) == 1
        assert sum("FROM billing_snapshots" in sql for sql in statements) == 1
        assert sum("FROM account_subscriptions" in sql for sql in statements) == 1
        assert not any("commercial_accounting_fx" in params for params in settings_reads)
        assert "accounting_fx" not in detail["usage_meter"]
        assert all(sql.lstrip().startswith("SELECT") for sql in statements)
        other = client.get(
            path.replace("site_alpha", "site_other"), headers=build_internal_headers()
        )
        assert other.status_code == 200 and other.json()["data"]["usage_meter"]["items"] == []
        missing = client.get(path.replace("site_alpha", "absent"), headers=build_internal_headers())
        assert missing.status_code == 404

    # These independent reads still fetch just their original slice of evidence.
    event.listen(engine, "before_cursor_execute", collect_sql)
    try:
        statements.clear()
        assert detail["usage_meter"] == service.inspect_usage_meter("site_alpha", limit=20)
        assert not any(
            "FROM billing_snapshots" in sql or "FROM plan_versions" in sql for sql in statements
        )
        statements.clear()
        assert detail["billing_snapshots"] == service.list_billing_snapshots("site_alpha")
        assert len(statements) == 2  # site and snapshot list only
    finally:
        event.remove(engine, "before_cursor_execute", collect_sql)
    assert detail["commercial_policy"] == service.inspect_commercial_policy("site_alpha")
    assert detail["billing_reconciliation"] == service.reconcile_billing_snapshot("site_alpha")
    items = detail["usage_meter"]["items"]
    assert len(items) == 20
    assert items == sorted(
        items, key=lambda row: (row["created_at"], row["event_id"]), reverse=True
    )
    totals = detail["usage_meter"]["totals"]
    assert totals["provider_calls"] == 6
    assert totals["cost_cny"] == 0.00378604 and totals["cost_cny_snapshot_missing_count"] == 1
    assert detail["billing_snapshots"]["items"][0]["snapshot_id"] == "later-window"
    assert detail["billing_reconciliation"]["snapshot"]["snapshot_id"] == snapshot["snapshot_id"]


def test_site_without_subscription_resolves_a_single_rolling_period(tmp_path: Path) -> None:
    url, client = _build_client(tmp_path)
    with get_session(url) as session:
        session.add(Site(site_id="orphan", name="Orphan"))
        session.flush()
        session.add(UsageMeterEvent(
            site_id="orphan", event_kind="fixture", meter_key="runs", quantity=1,
            dedupe_key="orphan-run", created_at=READ_NOW,
        ))
        session.commit()
    times = iter((READ_NOW, READ_NOW - timedelta(seconds=1)))
    service = CommercialService(url, now_factory=lambda: next(times))
    with client:
        detail = service.get_admin_site("orphan")
    assert detail["subscription"] is None and detail["billing_reconciliation"] is None
    assert detail["usage_meter"]["period_end_at"] == detail["commercial_policy"]["period_end_at"]
    assert detail["usage_meter"]["totals"] == detail["commercial_policy"]["usage_totals"]
    assert detail["usage_meter"]["totals"]["runs"] == 1
    assert next(times) == READ_NOW - timedelta(seconds=1)


@pytest.mark.parametrize("backend", ["sqlite", "postgres"])
def test_site_billing_sections_do_not_split_when_usage_arrives_after_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest, backend: str,
) -> None:
    if backend == "postgres":
        url = request.getfixturevalue("disposable_pg")
    else:
        url = f"sqlite+pysqlite:///{tmp_path / 'site-billing.sqlite3'}"
        init_schema(url)
    seed_metering_run(url)
    service = CommercialService(url, now_factory=lambda: datetime.now(UTC))

    budget = ProviderBudgetService()
    with get_session(url) as session:
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        session.commit()

    def record(output_rate, retry):
        with get_session(url) as session:
            command, receipt = reserve_bound(
                session, budget, quote={**QUOTE, "price_output": output_rate}, retry=retry,
            )
            finish_bound(session, service, budget, command, receipt)
            session.commit()

    record(8, 0)  # 0.00182 CNY
    original = CommercialRepository.list_usage_meter_events
    reads = []

    def after_first_read(repository, *args, **kwargs):
        rows = original(repository, *args, **kwargs)
        reads.append(len(rows))
        if len(reads) == 1:
            record(79.8, 1)  # 0.009 CNY
        return rows

    monkeypatch.setattr(CommercialRepository, "list_usage_meter_events", after_first_read)
    detail = service.get_admin_site("site_alpha")
    totals = detail["usage_meter"]["totals"]
    assert totals["cost_cny"] == 0.00182
    assert totals == detail["commercial_policy"]["usage_totals"]
    assert totals == detail["billing_reconciliation"]["ledger_totals"]
    assert detail["billing_reconciliation"]["snapshot"] is None
    assert len(reads) == 1
    latest = service.inspect_usage_meter("site_alpha")
    assert latest["totals"]["cost_cny"] == 0.01082


@pytest.mark.parametrize("backend", ["sqlite", "postgres"])
@pytest.mark.parametrize("sample", ["mixed", "zero", "unknown", "empty"])
def test_snapshot_projects_the_same_validated_cny_as_the_ledger(tmp_path, request, backend, sample):
    url = (request.getfixturevalue("disposable_pg") if backend == "postgres"
           else f"sqlite+pysqlite:///{tmp_path / 'snapshot.sqlite3'}")
    if backend == "sqlite":
        init_schema(url)
    ids = seed_read_costs(url)
    with get_session(url) as session:
        for row in session.scalars(select(UsageMeterEvent)):
            if sample == "empty" or (
                sample in {"zero", "unknown"} and row.provider_call_id != ids[sample]
            ):
                session.delete(row)
                continue
            if row.dedupe_key.startswith("historical-fixture"):
                row.ability_family = "duplicate-or-wrong-unit"
            elif row.provider_call_id in (ids["micro"], ids["native"]):
                row.ability_family = "text"
            else:
                row.ability_family = "tools"
        session.commit()
    service = CommercialService(url, now_factory=lambda: READ_NOW)
    snapshot = service.rebuild_billing_snapshot("site_alpha")
    inspection = service.reconcile_billing_snapshot("site_alpha")
    totals = snapshot["totals"]
    families = snapshot["breakdown"]["ability_families"]
    assert totals == inspection["ledger_totals"]
    assert "cost_usd" not in totals
    assert all("cost" not in group for group in families.values())
    if sample == "mixed":
        assert totals["cost"] == 0.000373
        assert inspection["reconciliation"]["deltas"]["cost"] == 0
    assert "accounting_fx" not in snapshot["breakdown"]
    subscription = service.get_admin_subscription(snapshot["subscription_id"])
    assert "accounting_fx" not in subscription["budget_headroom"]
    assert inspection["reconciliation"]["in_sync"] is True
    assert sum(group.get("provider_calls", 0) for group in families.values()) == totals.get(
        "provider_calls", 0
    )
    assert (totals["cost_cny"], totals["cost_cny_known_count"], totals["cost_cny_unknown_count"],
            totals["cost_cny_snapshot_missing_count"]) == {
        "mixed": (0.00378604, 4, 2, 1), "zero": (0, 1, 0, 0),
        "unknown": (0, 0, 1, 0), "empty": (0, 0, 0, 0),
    }[sample]
    assert {
        family: values["cost_cny"] for family, values in families.items() if "cost_cny" in values
    } == {
        "mixed": {"text": 0.00182004, "tools": 0.001966},
        "zero": {"tools": 0},
        "unknown": {},
        "empty": {},
    }[sample]


@pytest.mark.parametrize("difference", ["tick", "family", "missing-coverage", "wrong-coverage"])
def test_reconciliation_requires_exact_cny_and_coverage_without_rewriting_snapshot(
    tmp_path, difference
):
    url = f"sqlite+pysqlite:///{tmp_path / 'reconciliation.sqlite3'}"
    init_schema(url)
    seed_read_costs(url)
    service = CommercialService(url, now_factory=lambda: READ_NOW)
    snapshot = service.rebuild_billing_snapshot("site_alpha")
    with get_session(url) as session:
        row = session.get(BillingSnapshot, snapshot["snapshot_id"])
        totals = {**row.totals_json, "cost_usd": 0.000373}
        breakdown = {**row.breakdown_json, "accounting_fx": {"source": "historical fixture"}}
        if difference == "tick":
            totals["cost_cny"] = 0.003786041
        elif difference == "missing-coverage":
            totals.pop("cost_cny_known_count", None)
        elif difference == "wrong-coverage":
            totals["cost_cny_unknown_count"] = 3
        else:
            breakdown["ability_families"] = {"wrong-family": {"cost_cny": 0.00378604}}
        breakdown["ability_families"] = {
            **breakdown["ability_families"], "historic": {"cost": 0.000373},
        }
        row.totals_json = totals
        row.breakdown_json = breakdown
        session.commit()
    inspection = service.reconcile_billing_snapshot("site_alpha")
    assert inspection["reconciliation"]["in_sync"] is False
    if difference == "tick":
        assert inspection["reconciliation"]["deltas"]["cost_cny"] == 1e-9
    assert inspection["snapshot"]["totals"] == totals
    assert service.list_billing_snapshots("site_alpha")["items"][0]["breakdown"] == breakdown
    rebuilt = service.rebuild_billing_snapshot("site_alpha")
    assert rebuilt["snapshot_id"] == snapshot["snapshot_id"]
    assert rebuilt["breakdown"] == snapshot["breakdown"]
    assert service.reconcile_billing_snapshot("site_alpha")["reconciliation"]["in_sync"] is True


@pytest.mark.parametrize("backend", ["sqlite", "postgres"])
@pytest.mark.parametrize("currency", ["CNY", "USD", ""])
def test_reconciliation_checks_and_preserves_stored_snapshot_currency(
    tmp_path, request, backend, currency
):
    url = (request.getfixturevalue("disposable_pg") if backend == "postgres"
           else f"sqlite+pysqlite:///{tmp_path / 'snapshot-currency.sqlite3'}")
    if backend == "sqlite":
        init_schema(url)
    seed_read_costs(url)
    service = CommercialService(url, now_factory=lambda: READ_NOW)
    snapshot = service.rebuild_billing_snapshot("site_alpha")
    with get_session(url) as session:
        row = session.get(BillingSnapshot, snapshot["snapshot_id"])
        row.currency = currency
        session.commit()
    inspection = service.reconcile_billing_snapshot("site_alpha")
    assert inspection["snapshot"]["currency"] == currency
    assert service.list_billing_snapshots("site_alpha")["items"][0]["currency"] == currency
    assert inspection["reconciliation"]["in_sync"] is (currency == "CNY")
    assert ("currency" in inspection["reconciliation"]["mismatches"]) is (currency != "CNY")
    assert inspection["reconciliation"]["deltas"]["cost_cny"] == (0 if currency == "CNY" else None)
