"""Shared, cardinality-preserving yuan meter join for call-level reads."""

from sqlalchemy import BigInteger, ColumnElement, Select, case, cast, func, or_, select
from sqlalchemy.orm import aliased

from app.core.models import ProviderCallRecord, RunRecord, UsageMeterEvent
from app.domain.commercial.currency import ACCOUNTING_CURRENCY
from app.domain.commercial.provider_cost import CNY_COST_METER, CNY_TICKS_PER_YUAN


def with_provider_cost_cny(statement: Select) -> tuple[Select, ColumnElement[int]]:
    # Use the first persisted valid snapshot for an attempt. The canonical writer
    # already dedupes; historical repeats must not multiply calls or overwrite it.
    call_site_id = (
        select(RunRecord.site_id)
        .where(RunRecord.run_id == ProviderCallRecord.run_id)
        .correlate(ProviderCallRecord)
        .scalar_subquery()
    )
    first_meter_id = (
        select(UsageMeterEvent.id)
        .where(
            UsageMeterEvent.provider_call_id == ProviderCallRecord.id,
            UsageMeterEvent.site_id == call_site_id,
            or_(UsageMeterEvent.run_id.is_(None), UsageMeterEvent.run_id == ProviderCallRecord.run_id),
            UsageMeterEvent.meter_key == CNY_COST_METER,
            or_(UsageMeterEvent.currency.is_(None), UsageMeterEvent.currency == ACCOUNTING_CURRENCY),
            UsageMeterEvent.quantity >= 0,
            UsageMeterEvent.quantity < float("inf"),
        )
        .order_by(UsageMeterEvent.id)
        .limit(1)
        .correlate(ProviderCallRecord)
        .scalar_subquery()
    )
    cny = aliased(UsageMeterEvent)
    ticks = cast(func.round(cny.quantity * CNY_TICKS_PER_YUAN), BigInteger)
    return statement.select_from(ProviderCallRecord).outerjoin(cny, cny.id == first_meter_id), ticks


def provider_cost_cny_aggregates(ticks: ColumnElement[int]) -> tuple[ColumnElement, ...]:
    return (
        func.sum(ticks),
        func.count(ticks),
        func.sum(case((ticks.is_(None) & (ProviderCallRecord.cost > 0), 1), else_=0)),
    )
