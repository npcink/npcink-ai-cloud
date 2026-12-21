from datetime import UTC, datetime, timedelta
from json import dumps
from pathlib import Path

import pytest
from sqlalchemy import event, select

from app.core.db import get_engine, get_session, init_schema
from app.core.models import ProviderCallRecord, RunRecord, UsageMeterEvent
from app.domain.catalog.pricing import NATIVE_TEXT_COST
from app.domain.runtime.service import RuntimeService
from tests.conftest import seed_site_auth
from tests.domain.test_native_call_metering import RUN_ID
from tests.domain.test_provider_budget_postgres import (  # noqa: F401 (fixture registration)
    disposable_pg,
    disposable_pg_schema,
)
from tests.domain.test_provider_cny_reads import seed_read_costs


@pytest.mark.parametrize("database", ["sqlite", "postgres"])
def test_runtime_readers_use_the_same_owned_cost_once(
    database: str, tmp_path: Path, request: pytest.FixtureRequest,
) -> None:
    if database == "postgres":
        url = request.getfixturevalue("disposable_pg")
    else:
        url = f"sqlite+pysqlite:///{tmp_path / 'runtime-cny-evidence.db'}"
        init_schema(url)
    now = datetime.now(UTC)
    site = "site_alpha"
    ids = seed_read_costs(url, now)
    seed_site_auth(url, site_id="other-site", key_id="other-site-key")
    with get_session(url) as session:
        run = session.get(RunRecord, RUN_ID)
        run.status, run.result_json, run.finished_at = "succeeded", {"text": "fixture"}, now
        for name in ("micro", "unknown", "zero"):
            call = session.get(ProviderCallRecord, ids[name])
            call.tokens_in = call.tokens_out = 0
            meter = session.scalar(select(UsageMeterEvent).where(
                UsageMeterEvent.provider_call_id == ids[name],
                UsageMeterEvent.meter_key == "provider_calls",
            ))
            meter.payload_json = {**meter.payload_json, "context_preflight": "rejected"}
        session.add(UsageMeterEvent(
            provider_call_id=ids["native"], run_id=RUN_ID, site_id=site,
            event_kind="provider_call", meter_key="cache_read_tokens", quantity=500,
            dedupe_key="native-cache-use", created_at=now,
        ))
        for i, (call_id, key, run_id, owner, quantity) in enumerate([
            (ids["unknown"], "cost_cny", "other-run", site, 3.0),
            (ids["unknown"], "cost_cny", RUN_ID, "other-site", 4.0),
            (ids["unknown"], "cache_read_tokens", RUN_ID, "other-site", 700.0),
            (ids["unknown"], "cost_cny", RUN_ID, site, float("nan") if database == "postgres"
             else 1e-10),
        ]):
            session.add(UsageMeterEvent(
                provider_call_id=call_id, run_id=run_id, site_id=owner,
                event_kind="provider_call", meter_key=key, quantity=quantity,
                currency="CNY" if key == "cost_cny" else None, dedupe_key=f"invalid-{i}",
                payload_json={NATIVE_TEXT_COST: {"estimate_mode": "cache_rates"}}, created_at=now,
            ))
        session.commit()
    runtime = RuntimeService(url, providers={})
    engine = get_engine(url)
    statements = []

    def collect(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", collect)
    try:
        runs = runtime.get_run_result(RUN_ID, site_id=site)["provider_calls"]
        result_queries = len(statements)
        evidence = runtime.get_provider_runtime_evidence_summary(site_id=site)
        evidence_queries = len(statements) - result_queries
        telemetry = runtime.get_runtime_telemetry_diagnostics(site_id=site)
    finally:
        event.remove(engine, "before_cursor_execute", collect)
    assert result_queries == evidence_queries == 2
    assert len(statements) - result_queries - evidence_queries == 6
    bounds = {"since": now - timedelta(hours=1), "until": now + timedelta(seconds=1)}
    full = runtime.get_runtime_telemetry_diagnostics(site_id=site, **bounds)
    compact = runtime.get_runtime_telemetry_diagnostics(
        site_id=site, projection="overview", **bounds,
    )
    statements.clear()
    event.listen(engine, "before_cursor_execute", collect)
    try:
        usage = runtime.get_runtime_telemetry_diagnostics(
            site_id=site, projection="usage", **bounds,
        )
    finally:
        event.remove(engine, "before_cursor_execute", collect)
    assert len(statements) == 2
    assert not any(
        "provider_call_records" in sql or "usage_meter_events" in sql for sql in statements
    )
    assert set(usage) == {"generated_at", "window", "site_display", "usage_statistics"}
    for key in ("window", "site_display", "usage_statistics"):
        assert usage[key] == full[key]
    assert set(compact) == {"filters", "generated_at", "totals", "boundary", "alert_summary"}
    assert compact["totals"]["provider_calls"] > 0
    for key in ("filters", "totals", "boundary", "alert_summary"):
        assert compact[key] == full[key]
    assert [row["provider_cost_cny"]["amount"] for row in runs] == [
        0.00182, 0, None, 0.001966, 4e-8, None,
    ]
    assert all("cost" not in row for row in runs)
    summary = evidence["summary"]
    expected = {"amount": 0.00378604, "status": "partial", "known_count": 4,
                "unknown_count": 2, "legacy_missing_snapshot_count": 1}
    assert summary["provider_cost_cny"] == expected
    assert evidence["lanes"][0]["provider_cost_cny"] == expected
    assert set(summary["cost"]) == {"estimate_modes", "cache_monetary_evidence_status"}
    assert summary["cost"]["estimate_modes"]["cache_rates"] == 3
    assert summary["tokens"]["cache_read"] == 500
    assert summary["cost"]["cache_monetary_evidence_status"] == "confirmed"
    assert summary["context_preflight"]["rejected_zero_usage_records"] == 1
    assert summary["context_preflight"]["rejected_usage_unknown_records"] == 1
    assert summary["context_preflight"]["rejected_usage_violation_records"] == 1
    for group in ("capability_groups", "profile_groups", "execution_kind_groups",
                  "provider_model_groups"):
        row, = [item for item in telemetry[group] if item["provider_calls"]]
        assert row["provider_cost_cny"] == expected
        assert "cost" not in row
        assert not {"cost", "cost_cny"} & row["meter_totals"].keys()
    assert telemetry["capability_groups"][0]["meter_events"] > 6
    dumps([runs, evidence, telemetry], allow_nan=False)
    empty = runtime.get_provider_runtime_evidence_summary(site_id="other-site")["summary"]
    assert empty["provider_cost_cny"]["status"] == "no_samples"


def test_telemetry_tie_is_ordered_by_group_id_not_by_old_amount(tmp_path: Path) -> None:
    runtime = RuntimeService(f"sqlite+pysqlite:///{tmp_path / 'unused.db'}", providers={})
    groups = []
    for group_id, legacy_usd, ticks in (("z", 2.0, None), ("a", 0.0, 40)):
        group = runtime._empty_hosted_governance_group(
            group_kind="provider_model", group_id=group_id
        )
        runtime._update_hosted_governance_provider_call_group(
            group, ProviderCallRecord(run_id=group_id, cost=legacy_usd), ticks,
        )
        groups.append(group)
    results = runtime._finalize_hosted_governance_groups(
        groups, limit=1, provider_call_run_ids=set(), meter_run_ids=set(),
        ai_evidence_required_run_ids=set(), provider_evidence_required_run_ids=set(),
    )
    assert [row["group_id"] for row in results] == ["a"]
    assert results[0]["provider_cost_cny"]["amount"] == 4e-8
