"""Shared, cardinality-preserving yuan meter join for call-level reads."""

from sqlalchemy import BigInteger, ColumnElement, Select, case, cast, func, or_, select
from sqlalchemy.orm import aliased

from app.core.models import ProviderCallRecord, RunRecord, UsageMeterEvent
from app.domain.commercial.currency import ACCOUNTING_CURRENCY, CNY_AMOUNT_MAX
from app.domain.commercial.provider_cost import CNY_COST_METER, CNY_TICKS_PER_YUAN


def call_meter_ownership() -> tuple[ColumnElement[bool], ...]:
    call_site_id = (
        select(RunRecord.site_id)
        .where(RunRecord.run_id == ProviderCallRecord.run_id)
        .correlate(ProviderCallRecord)
        .scalar_subquery()
    )
    return (
        UsageMeterEvent.provider_call_id == ProviderCallRecord.id,
        UsageMeterEvent.site_id == call_site_id,
        or_(UsageMeterEvent.run_id.is_(None), UsageMeterEvent.run_id == ProviderCallRecord.run_id),
    )


def with_provider_cost_cny(statement: Select) -> tuple[Select, ColumnElement[int]]:
    # Use the first persisted valid snapshot for an attempt. The canonical writer
    # already dedupes; historical repeats must not multiply calls or overwrite it.
    quantity = UsageMeterEvent.quantity
    # Guard before multiplication/cast, then demand an exact Float round trip
    # at the same tick size as the native writer. Do not round invalid evidence to zero.
    tick_scale = float(CNY_TICKS_PER_YUAN)
    bounded_ticks = case(
        (quantity.between(0, CNY_AMOUNT_MAX), func.round(quantity * tick_scale)),
    )
    first_meter_id = (
        select(UsageMeterEvent.id)
        .where(
            *call_meter_ownership(),
            UsageMeterEvent.meter_key == CNY_COST_METER,
            or_(
                UsageMeterEvent.currency.is_(None), UsageMeterEvent.currency == ACCOUNTING_CURRENCY,
            ),
            quantity == bounded_ticks / tick_scale,
        )
        .order_by(UsageMeterEvent.id)
        .limit(1)
        .correlate(ProviderCallRecord)
        .scalar_subquery()
    )
    cny = aliased(UsageMeterEvent)
    ticks = cast(func.round(cny.quantity * tick_scale), BigInteger)
    return statement.select_from(ProviderCallRecord).outerjoin(cny, cny.id == first_meter_id), ticks


def provider_cost_cny_aggregates(ticks: ColumnElement[int]) -> tuple[ColumnElement, ...]:
    return (
        func.sum(ticks),
        func.count(ticks),
        func.sum(case((ticks.is_(None) & (ProviderCallRecord.cost > 0), 1), else_=0)),
    )


def legacy_call_cost_estimate_mode() -> ColumnElement[str]:
    # Only for the old USD display. Never used to supply a CNY amount or status.
    return (
        select(UsageMeterEvent.payload_json["cost_estimate_mode"].as_string())
        .where(*call_meter_ownership(), UsageMeterEvent.meter_key == "provider_calls")
        .order_by(UsageMeterEvent.id)
        .limit(1)
        .correlate(ProviderCallRecord)
        .scalar_subquery()
    )
