from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.adapters.repositories.stats_repository import StatsRepository
from app.core.db import get_session, init_schema
from app.core.models import AccountSubscription, ProviderCallRecord, RunRecord, UsageMeterEvent
from app.domain.catalog.pricing import NATIVE_TEXT_COST
from app.domain.commercial.service import CommercialService
from app.domain.hosted_model_defaults import TEXT_AI_PROFILE_ID
from app.domain.usage.service import UsageService
from tests.conftest import seed_site_auth
from tests.domain.test_native_call_metering import COMMAND, RUN_ID, seed_legacy_amounts
from tests.domain.test_provider_budget_postgres import (  # noqa: F401 (fixture registration)
    disposable_pg,
    disposable_pg_schema,
)
from tests.domain.test_runtime_provider_execution import create_run

READ_NOW = datetime(2026, 12, 16, 12, tzinfo=UTC)


def add_historical_cny_call(
    session: Session, run: RunRecord, *, amount: float | None, retry: int = 0,
    error_code: str | None = None, legacy_usd: float = 0,
) -> ProviderCallRecord:
    """Seed stored evidence for reader tests without authorizing any write path."""
    call = RuntimeRepository(session).record_provider_call(
        run_id=run.run_id, provider_id=COMMAND.provider_id, model_id=COMMAND.model_id,
        instance_id=COMMAND.instance_id, region=COMMAND.region, latency_ms=COMMAND.latency_ms,
        tokens_in=COMMAND.tokens_in, tokens_out=COMMAND.tokens_out,
        cost=0, retry_count=retry,
        fallback_used=False, error_code=error_code,
    )
    metrics = {"provider_calls": 1, "tokens_in": call.tokens_in, "tokens_out": call.tokens_out,
               "tokens_total": call.tokens_in + call.tokens_out}
    if legacy_usd:
        seed_legacy_amounts(session, run, call, usd=legacy_usd, cny=amount)
    elif amount is not None:
        metrics["cost_cny"] = amount
    for meter, quantity in metrics.items():
        session.add(UsageMeterEvent(
            site_id=run.site_id, account_id=run.account_id, subscription_id=run.subscription_id,
            plan_version_id=run.plan_version_id, run_id=run.run_id, provider_call_id=call.id,
            ability_family=run.ability_family, channel=run.channel,
            execution_kind=run.execution_kind,
            event_kind="provider_call", meter_key=meter, quantity=quantity,
            currency="CNY" if meter == "cost_cny" else None,
            dedupe_key=f"provider_call:{call.id}:{meter}",
            payload_json={NATIVE_TEXT_COST: {
                "estimate_mode": "usage_missing" if amount is None else "cache_rates",
            }} if meter == "provider_calls" and not legacy_usd else {},
        ))
    return call


def seed_read_costs(database_url: str, now: datetime = READ_NOW) -> dict[str, int]:
    """Keep old fixed FX snapshots alongside stored native and missing evidence."""
    seed_site_auth(database_url, site_id="site_alpha", scopes=["stats:read"])
    ids: dict[str, int] = {}
    with get_session(database_url) as session:
        run = create_run(RuntimeRepository(session), run_id=RUN_ID)
        run.started_at = now - timedelta(minutes=10)
        run.profile_id = TEXT_AI_PROFILE_ID
        subscription = session.scalars(select(AccountSubscription)).one()
        subscription.current_period_start_at = now - timedelta(days=1)
        subscription.current_period_end_at = now + timedelta(days=20)
        run.account_id = subscription.account_id
        run.subscription_id = subscription.subscription_id
        run.plan_version_id = subscription.plan_version_id
        for i, (name, amount, usd) in enumerate([
            ("native", 0.001820, 0), ("zero", 0.0, 0), ("unknown", None, 0),
            ("historic", 0.001966, 0.000273), ("micro", 0.00000004, 0), ("missing", None, 0.000100),
        ]):
            call = add_historical_cny_call(
                session, run, amount=amount, retry=i, legacy_usd=usd,
                error_code="provider.timeout" if name == "native" else None,
            )
            call.created_at = now - timedelta(minutes=4, seconds=i)
            ids[name] = call.id
        session.flush()
        # Historical duplicate and conflicting-unit row must not become estimates.
        for name, currency in (("native", "CNY"), ("unknown", "USD")):
            session.add(UsageMeterEvent(
                site_id=run.site_id, account_id=run.account_id, subscription_id=run.subscription_id,
                run_id=run.run_id, provider_call_id=ids[name], event_kind="provider_call",
                meter_key="cost_cny", quantity=19.0, currency=currency,
                dedupe_key=f"historical-fixture:{name}", created_at=now - timedelta(minutes=3),
            ))
        for event in session.scalars(select(UsageMeterEvent)):
            event.created_at = now - timedelta(minutes=3)
            if event.provider_call_id == ids["historic"] and event.meter_key == "cost_cny":
                event.run_id = None  # valid old call ID + site, no explicit run contradiction
        session.commit()
    return ids


@pytest.mark.parametrize("sample,status,amount", [
    ("zero", "complete", 0), ("unknown", "unknown", None),
    ("micro", "complete", 0.00000004), ("all", "partial", 0.00378604),
])
def test_advisor_and_image_metrics_preserve_cny_coverage(
    tmp_path: Path, sample: str, status: str, amount: float | None,
) -> None:
    from app.domain.advisor.service import InternalAIAdvisorService
    from app.domain.image_sources.metrics import ImageSourceMetricsService

    url = f"sqlite+pysqlite:///{tmp_path / 'old-readers.db'}"
    init_schema(url)
    ids = seed_read_costs(url, datetime.now(UTC))
    with get_session(url) as session:
        session.get_one(RunRecord, RUN_ID).ability_name = "npcink-toolbox/search-image-source"
        if sample != "all":
            session.execute(delete(ProviderCallRecord).where(ProviderCallRecord.id != ids[sample]))
        session.commit()
    advisor = InternalAIAdvisorService(url).get_operations_advisor(site_id="site_alpha")
    provider = advisor["source"]["provider"]
    signal = next(s for s in advisor["signals"] if s["code"] == "ops.usage_cost")
    assert signal["provider_cost"] == (amount if status == "complete" else None)
    assert signal["provider_cost_currency"] == "CNY" and signal["provider_cost_status"] == status
    assert "reported_cost" not in signal
    assert all("cost" not in row for row in [provider, *provider["providers"], *provider["models"]])
    image = ImageSourceMetricsService(url).get_summary(site_id="site_alpha")
    providers = image["providers"]
    assert isinstance(providers, list)
    (row,) = providers
    assert "cost_total" not in row
    assert row["calls"] == provider["call_count"] == (6 if sample == "all" else 1)
    cost = row["provider_cost_cny"]
    assert cost == provider["provider_cost_cny"]
    if sample == "all":
        metrics = InternalAIAdvisorService(url)._get_provider_operations_metrics
        assert metrics(site_id=None, window_hours=24)["provider_cost_cny"] == cost
        empty = metrics(site_id="site_other", window_hours=24)["provider_cost_cny"]
        assert empty["status"] == "no_samples" and empty["amount"] is None
    assert cost["status"] == status and cost["amount"] == amount
    assert cost["unknown_count"] == signal["provider_cost_unknown_count"] == (
        2 if sample == "all" else int(sample == "unknown")
    )


def test_ledger_cny_known_unknown_and_legacy_missing_survive_call_cleanup(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'cost-read-ledger.db'}"
    init_schema(url)
    seed_read_costs(url)
    commercial = CommercialService(url)
    with get_session(url) as session:
        session.execute(delete(ProviderCallRecord))
        session.execute(delete(RunRecord))
        session.commit()
        events = list(session.scalars(select(UsageMeterEvent)))
        totals = commercial._aggregate_meter_events(events)
    assert totals["cost_cny"] == 0.00378604
    assert totals["cost_cny_known_count"] == 4
    assert totals["cost_cny_unknown_count"] == 2
    assert totals["cost_cny_snapshot_missing_count"] == 1
    assert totals["cost"] == 0.000373
    assert "cost_usd" not in totals


def test_admin_account_period_preserves_subscription_scope_and_unbounded_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'account-period.db'}"
    init_schema(url)
    seed_read_costs(url)
    now = READ_NOW
    commercial = CommercialService(url, now_factory=lambda: now)
    with get_session(url) as session:
        subscription = session.scalars(select(AccountSubscription)).one()
        subscription_id, account_id = subscription.subscription_id, subscription.account_id
        subscription.current_period_end_at = now
        previous, after = now - timedelta(seconds=1), now + timedelta(microseconds=1)
        rows = [(subscription_id, previous)] * 62 + [
            (subscription_id, after), (None, previous), ("other-subscription", previous),
            (subscription_id, now - timedelta(days=31)),
        ]
        for index, (meter_subscription, created_at) in enumerate(rows):
            session.add(UsageMeterEvent(
                site_id="site_alpha", account_id=account_id, subscription_id=meter_subscription,
                created_at=created_at, event_kind="run", meter_key="runs", quantity=1,
                dedupe_key=f"scope-fixture:{index}",
            ))
        session.commit()

    detail = commercial.get_admin_subscription(subscription_id)["usage_totals"]
    account = commercial.get_admin_account_quota_summary(account_id)["totals"]
    assert detail == account
    assert account["runs"] == 62 and account["cost_cny"] == 0.00378604

    monkeypatch.setattr(commercial, "_select_primary_subscription", lambda subscriptions: None)
    unbound = commercial.get_admin_account_quota_summary(account_id)["totals"]
    assert unbound["runs"] == 64 and unbound["cost_cny"] == account["cost_cny"]


def test_stats_and_usage_service_use_cny_evidence_without_multiplying_usage(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'cost-read-stats.db'}"
    init_schema(url)
    seed_read_costs(url)
    with get_session(url) as session:
        metrics = StatsRepository(session).aggregate_provider_calls_window(
            start_at=READ_NOW - timedelta(hours=1), end_at=READ_NOW, site_id="site_alpha",
        )
    assert (metrics["calls_total"], metrics["success_total"]) == (6, 5)
    assert metrics["tokens_in_total"] == 6000
    assert "cost_total" not in metrics
    assert metrics["provider_cost_cny"] == {
        "amount": 0.00378604, "status": "partial", "known_count": 4, "unknown_count": 2,
        "legacy_missing_snapshot_count": 1,
    }
    window = UsageService(url, now_factory=lambda: READ_NOW).get_usage_summary(
        site_id="site_alpha",
    )["windows"]["rolling_24h"]
    assert window["provider_cost_cny"] == metrics["provider_cost_cny"]
    assert window["provider_calls_total"] == 6 and "cost_total" not in window


@pytest.mark.parametrize("backend", ["sqlite", "postgres"])
def test_cny_snapshot_rejects_conflicting_run_and_site_but_keeps_historical_evidence(
    tmp_path: Path, request: pytest.FixtureRequest, backend: str,
) -> None:
    from app.api.routes.economics_admin import _load_usage_by_family
    from app.domain.provider_resources import _build_provider_model_health_window

    if backend == "postgres":
        url = request.getfixturevalue("disposable_pg")
    else:
        url = f"sqlite+pysqlite:///{tmp_path / 'cost-read-owner.db'}"
        init_schema(url)
    ids = seed_read_costs(url)
    seed_site_auth(url, site_id="site_other", key_id="key_site_other")
    with get_session(url) as session:
        for site, run, amount in (
            ("site_alpha", "wrong-run", 5.0),
            ("site_other", RUN_ID, 9.0),
        ):
            session.add(UsageMeterEvent(
                site_id=site, run_id=run, provider_call_id=ids["unknown"],
                event_kind="provider_call", meter_key="cost_cny", quantity=amount,
                currency="CNY", dedupe_key=f"wrong-scope:{site}",
            ))
        session.commit()
        stats = StatsRepository(session)
        for site in (None, "site_alpha"):
            result = stats.aggregate_provider_calls_window(
                start_at=READ_NOW - timedelta(hours=1), end_at=READ_NOW, site_id=site,
            )
            assert result["calls_total"] == 6
            assert result["provider_cost_cny"] == {
                "amount": 0.00378604, "status": "partial", "known_count": 4, "unknown_count": 2,
                "legacy_missing_snapshot_count": 1,
            }
        ledger = list(session.scalars(select(UsageMeterEvent)))
        assert CommercialService(url)._aggregate_accounting_costs(ledger)["cost_cny"] == 0.00378604
        result = stats.aggregate_provider_calls_window(
            start_at=READ_NOW - timedelta(hours=1), end_at=READ_NOW, site_id="site_other",
        )
        assert result["calls_total"] == 0
        assert result["provider_cost_cny"]["status"] == "no_samples"  # type: ignore[index]
    health = _build_provider_model_health_window(
        url, window_id="last_24h", label="fixture", hours=24,
        recent_call_limit=200, now=READ_NOW,
    )
    row, = health["rows"]
    assert row["provider_cost_cny"]["amount"] == 0.00378604
    economics = _load_usage_by_family(
        url, month_start=READ_NOW - timedelta(hours=1), month_end=READ_NOW,
    )
    assert economics["provider_cost_cny"] == row["provider_cost_cny"]


def test_provider_health_and_recent_call_use_only_selected_cny_samples(tmp_path: Path) -> None:
    from app.domain.provider_resources import (
        _build_provider_model_health_window,
        _provider_call_evidence,
    )

    url = f"sqlite+pysqlite:///{tmp_path / 'cost-read-provider-health.db'}"
    init_schema(url)
    ids = seed_read_costs(url)
    recent = _provider_call_evidence(url, [RUN_ID])[RUN_ID]
    assert recent["provider_cost_cny"]["amount"] == 0.00182
    assert recent["provider_cost_cny"]["status"] == "complete"
    assert "cost" not in recent and recent["error_code"] == "provider.timeout"
    # Neither the legacy USD value nor the CNY amount creates a diagnostic cost alert.
    with get_session(url) as session:
        session.get(ProviderCallRecord, ids["native"]).cost = 2
        event = session.scalars(select(UsageMeterEvent).where(
            UsageMeterEvent.provider_call_id == ids["native"],
            UsageMeterEvent.meter_key == "cost_cny",
        ).order_by(UsageMeterEvent.id)).first()
        assert event is not None
        event.quantity = 1.000000001
        session.commit()
    health = _build_provider_model_health_window(
        url, window_id="last_24h", label="fixture", hours=24, recent_call_limit=3, now=READ_NOW,
    )
    row, = health["rows"]
    assert (row["call_count"], row["success_count"], row["tokens_in"]) == (3, 2, 3000)
    assert row["provider_cost_cny"] == {
        "amount": 1.000000001, "status": "partial", "known_count": 2, "unknown_count": 1,
        "legacy_missing_snapshot_count": 0,
    }
    assert health["alert_summary"]["thresholds"] == {
        "minimum_success_rate": 0.95, "p95_latency_ms": 20_000,
    }
    alert, = health["alert_summary"]["alerts"]
    assert alert["code"] == "provider_model.degraded"
    assert alert["evidence"]["provider_cost_cny"] == row["provider_cost_cny"]
    assert not {"cost", "cost_currency"} & alert["evidence"].keys()


def test_economics_real_postgres_monthly_and_native_only_window(
    request: pytest.FixtureRequest,
) -> None:
    from app.api.routes.economics_admin import _load_usage_by_family

    url = request.getfixturevalue("disposable_pg")
    seed_read_costs(url)
    month = _load_usage_by_family(
        url, month_start=READ_NOW.replace(day=1), month_end=READ_NOW,
    )
    text = month["families"]["text"]
    assert text["provider_call_count"] == 6 and text["tokens_total"] == 6600
    assert "provider_call_total_usd" not in month and "provider_call_cost_usd" not in text
    assert month["provider_cost_cny"] == text["provider_cost_cny"] == {
        "amount": 0.00378604, "status": "partial", "known_count": 4, "unknown_count": 2,
        "legacy_missing_snapshot_count": 1,
    }
    native_only = _load_usage_by_family(
        url, month_start=READ_NOW - timedelta(minutes=4),
        month_end=READ_NOW - timedelta(minutes=4) + timedelta(seconds=1),
    )
    assert "provider_call_total_usd" not in native_only
    assert native_only["families"]["text"]["provider_call_count"] == 1
    assert native_only["provider_cost_cny"]["amount"] == 0.00182
    assert native_only["provider_cost_cny"]["status"] == "complete"


@pytest.mark.parametrize("backend", ["sqlite", "postgres"])
def test_invalid_cny_meter_is_skipped_before_first_valid_evidence(
    tmp_path: Path, request: pytest.FixtureRequest, backend: str,
) -> None:
    from app.api.routes.economics_admin import _load_usage_by_family
    from app.domain.provider_resources import _build_provider_model_health_window

    if backend == "postgres":
        url = request.getfixturevalue("disposable_pg")
    else:
        url = f"sqlite+pysqlite:///{tmp_path / 'cost-read-invalid.db'}"
        init_schema(url)
    ids = seed_read_costs(url)
    with get_session(url) as session:
        commercial = CommercialService(url)
        stats = StatsRepository(session)
        for ordinal, (amount, expected, known) in enumerate([
            (1e-10, 0.00378604, 4), (1e12, 0.00378604, 4), (1e-9, 0.003786041, 5),
        ]):
            event = UsageMeterEvent(
                site_id="site_alpha", run_id=RUN_ID, provider_call_id=ids["unknown"],
                event_kind="provider_call", meter_key="cost_cny", quantity=amount,
                currency="CNY", dedupe_key=f"amount-counterexample:{ordinal}",
            )
            session.add(event)
            session.commit()
            result = stats.aggregate_provider_calls_window(
                start_at=READ_NOW - timedelta(hours=1), end_at=READ_NOW,
            )["provider_cost_cny"]
            assert (result["amount"], result["known_count"]) == (expected, known)
            events = list(session.scalars(select(UsageMeterEvent)))
            ledger = commercial._aggregate_accounting_costs(events)
            assert (ledger["cost_cny"], ledger["cost_cny_known_count"]) == (expected, known)
            item = commercial._serialize_meter_event(event)
            assert item["quantity"] == amount and item.get("cny_amount_valid", True) == (known == 5)
            health = _build_provider_model_health_window(
                url, window_id="last_24h", label="fixture", hours=24,
                recent_call_limit=200, now=READ_NOW,
            )
            row, = health["rows"]
            assert row["provider_cost_cny"] == result
            economics = _load_usage_by_family(
                url, month_start=READ_NOW - timedelta(hours=1), month_end=READ_NOW,
            )
            assert economics["provider_cost_cny"] == result
