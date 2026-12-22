"""Index-only spending limits, derived from the existing day side of provider claims."""

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, cast, func, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.adapters.providers.base import ProviderExecutionError
from app.core.models import AccountSubscription, PlanVersion, ProviderBudgetClaim, RunRecord, Site
from app.domain.commercial.currency import CNY_AMOUNT_DECIMAL_PLACES

INITIAL = Decimal("3")
MONTHLY = Decimal("0.30")
PLATFORM_DAY = Decimal("15")
PLATFORM_MONTH = Decimal("100")
SCALE = 10**CNY_AMOUNT_DECIMAL_PLACES
INDEX_INTENT = "knowledge_index_intent"


def _deny(reason: str) -> None:
    raise ProviderExecutionError("site_knowledge.index_budget_exhausted", reason, retryable=False)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def attribute_index_claim(
    session: Session, run: RunRecord, day: ProviderBudgetClaim, amount: Decimal, now: datetime
) -> None:
    """Called in the dispatch savepoint under the shared index lock, before any network IO."""
    day.index_bucket = check_index_budget(session, run, amount, now)
    day.index_site_id = run.site_id
    day.index_reserved_at = now


def check_index_budget(
    session: Session, run: RunRecord, amount: Decimal, now: datetime, *, intent: str | None = None
) -> str:
    """Read-only preview. Only the locked dispatch can allocate a budget bucket."""
    claim = ProviderBudgetClaim
    site = session.get(Site, run.site_id, populate_existing=True)
    sub = (
        session.get(AccountSubscription, run.subscription_id, populate_existing=True)
        if run.subscription_id
        else None
    )
    if (
        not site
        or site.status != "active"
        or not run.account_id
        or site.account_id != run.account_id
        or not sub
        or sub.account_id != run.account_id
        or sub.status not in ("active", "trialing")
        or not sub.current_period_start_at
        or not sub.current_period_end_at
        or not _utc(sub.current_period_start_at) <= now < _utc(sub.current_period_end_at)
    ):
        raise ProviderExecutionError(
            "site_knowledge.scope_invalid", "Invalid index subscription", retryable=False
        )
    version = session.get(PlanVersion, sub.plan_version_id, populate_existing=True)
    if not version or version.plan_version_id != run.plan_version_id:
        raise ProviderExecutionError(
            "site_knowledge.scope_invalid", "Index plan changed", retryable=False
        )
    seats = {"free": 1, "plus": 3, "pro": 5}.get(version.plan_id)
    # Round each existing CNY value on the native grid before summing (SQLite uses REAL).
    units = cast(
        func.round(func.coalesce(claim.actual_cost, claim.reserved_cost) * SCALE), BigInteger
    )

    def spent(*filters: ColumnElement[bool]) -> Decimal:
        total = session.scalar(
            select(func.sum(units)).where(claim.index_site_id.is_not(None), *filters)
        )
        return Decimal(total or 0) / SCALE

    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if (
        spent(claim.index_reserved_at >= start) + amount > PLATFORM_DAY
        or spent(claim.index_reserved_at >= start.replace(day=1)) + amount > PLATFORM_MONTH
    ):
        _deny("Platform index budget exhausted")

    initial = claim.index_bucket == "initial"
    same_site = claim.index_site_id == run.site_id
    # The first dispatch owns the site while its run is active, including between segments.
    if session.scalar(
        select(claim.claim_id)
        .join(RunRecord, RunRecord.run_id == claim.run_id)
        .where(same_site, claim.run_id != run.run_id, RunRecord.status == "running")
        .limit(1)
    ):
        raise ProviderExecutionError(
            "site_knowledge.index_busy", "Index already running", retryable=False
        )
    if intent is None:
        intent = (run.policy_json or {}).get(INDEX_INTENT, "initial")
    bucket = "monthly"
    if seats is None:
        # Preserve negotiated limits without granting standard seats.
        bucket = "contract"
    elif intent in ("initial", "manual"):
        owner = session.scalar(select(claim.account_id).where(same_site, initial).limit(1))
        eligible = owner == run.account_id
        if not owner:
            count = session.scalar(
                select(func.count(func.distinct(claim.index_site_id))).where(
                    initial, claim.account_id == run.account_id
                )
            )
            eligible = (count or 0) < seats
        if eligible and spent(same_site, initial) + amount <= INITIAL:
            bucket = "initial"
        elif intent != "manual":
            _deny("Initial index budget unavailable")
    elif intent != "incremental":
        _deny("Invalid index intent")
    if (
        bucket == "monthly"
        and spent(
            same_site,
            claim.index_bucket == "monthly",
            claim.index_reserved_at >= _utc(sub.current_period_start_at),
        )
        + amount
        > MONTHLY
    ):
        _deny("Monthly index budget exhausted")
    return bucket
