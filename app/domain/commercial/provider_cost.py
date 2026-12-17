"""Read the persisted yuan meter; a USD amount never supplies missing CNY."""

from collections.abc import Iterable, Sequence
from decimal import InvalidOperation
from typing import Literal, TypedDict

from app.domain.commercial.currency import (
    ACCOUNTING_CURRENCY,
    CNY_AMOUNT_DECIMAL_PLACES,
    cny_amount,
)

CNY_COST_METER = "cost_cny"
CNY_TICKS_PER_YUAN = 10**CNY_AMOUNT_DECIMAL_PLACES


class ProviderCostCny(TypedDict):
    amount: float | None
    status: Literal["no_samples", "unknown", "partial", "complete"]
    known_count: int
    unknown_count: int
    legacy_missing_snapshot_count: int


def cny_meter_ticks(quantity: float, currency: str | None) -> int | None:
    # Old cost_cny meters predate an explicit currency; the meter key identifies
    # those snapshots. An explicitly conflicting currency is not CNY evidence.
    if currency not in (None, ACCOUNTING_CURRENCY):
        return None
    try:
        return int(cny_amount(quantity) * CNY_TICKS_PER_YUAN)
    except (InvalidOperation, ValueError):
        return None


def provider_cost_cny(
    ticks: int, *, known: int, samples: int, legacy_missing: int = 0,
) -> ProviderCostCny:
    status: Literal["no_samples", "unknown", "partial", "complete"]
    if not samples:
        status = "no_samples"
    elif not known:
        status = "unknown"
    else:
        status = "complete" if known == samples else "partial"
    return {
        "amount": ticks / CNY_TICKS_PER_YUAN if known else None,
        "status": status,
        "known_count": known,
        "unknown_count": samples - known,
        "legacy_missing_snapshot_count": legacy_missing,
    }


def ledger_call_owners(events: Sequence[object]) -> dict[int, tuple[str | None, str | None]]:
    """Use stored call-meter ownership even after raw run/call retention cleanup."""
    owners: dict[int, tuple[str | None, str | None]] = {}
    ranks: dict[int, tuple[bool, int]] = {}
    for event in events:
        meter = getattr(event, "meter_key", "")
        call_id = int(getattr(event, "provider_call_id", 0) or 0)
        if call_id <= 0 or meter not in ("provider_calls", "cost"):
            continue
        rank = (meter != "provider_calls", int(getattr(event, "id", 0) or 0))
        if call_id not in ranks or rank < ranks[call_id]:
            ranks[call_id] = rank
            owners[call_id] = (getattr(event, "run_id", None), getattr(event, "site_id", None))
    return owners


def contradicts_ledger_call(event: object, owner: tuple[str | None, str | None] | None) -> bool:
    return owner is not None and any(
        known is not None and carried is not None and known != carried
        for known, carried in zip(
            owner, (getattr(event, "run_id", None), getattr(event, "site_id", None)), strict=True,
        )
    )


def cny_cost_from_calls(calls: Iterable[tuple[int | None, float]]) -> ProviderCostCny:
    ticks = known = samples = legacy_missing = 0
    for amount_ticks, legacy_usd in calls:
        samples += 1
        if amount_ticks is not None:
            known += 1
            ticks += amount_ticks
        elif legacy_usd > 0:
            legacy_missing += 1
    return provider_cost_cny(ticks, known=known, samples=samples, legacy_missing=legacy_missing)
