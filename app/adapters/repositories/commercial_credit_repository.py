from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from itertools import batched
from uuid import uuid4

from sqlalchemy import func, select, text

from app.adapters.repositories.commercial_credit_ledger_queries import (
    TEXT_FAULT_REFUND_PREFIX,
    CommercialCreditLedgerQueries,
)
from app.core.db import begin_sqlite_write
from app.core.models import (
    CREDIT_LEDGER_EVENT_CONSUME,
    CREDIT_LEDGER_EVENT_REFUND,
    PAYMENT_REFUND_STATUS_REQUESTED,
    PAYMENT_REFUND_STATUS_UNKNOWN,
    Account,
    CreditLedgerEntry,
    FirstConnectionBonus,
    PaidCreditGrant,
    PaymentOrder,
    PaymentRefund,
    RunRecord,
    ServiceAuditEvent,
)


class CommercialCreditRepository(CommercialCreditLedgerQueries):
    def lock_runtime_credit_account(self, account_id: str) -> None:
        if self.session.get_bind().dialect.name == "postgresql":
            # NO KEY UPDATE serializes debits without blocking FK key-share locks.
            self.session.execute(
                select(Account.account_id)
                .where(Account.account_id == account_id)
                .with_for_update(key_share=True)
            )

    def record_credit_ledger_entry(
        self,
        *,
        account_id: str | None,
        site_id: str | None,
        subscription_id: str | None,
        plan_version_id: str | None,
        run_id: str | None,
        provider_call_id: int | None,
        event_type: str = CREDIT_LEDGER_EVENT_CONSUME,
        source_type: str,
        source_id: str,
        ai_credit_delta: float,
        quantity: float,
        unit: str,
        rate: float,
        rate_unit: str | None,
        rate_version: str,
        idempotency_key: str,
        metadata_json: dict[str, object] | None = None,
        created_at: datetime | None = None,
    ) -> CreditLedgerEntry:
        existing = self.session.scalar(
            select(CreditLedgerEntry).where(CreditLedgerEntry.idempotency_key == idempotency_key)
        )
        if existing is not None:
            return existing

        if event_type == CREDIT_LEDGER_EVENT_CONSUME:
            # Validate before legacy six-place normalization, never round a malformed debit.
            units = Decimal(str(ai_credit_delta)) * 100
            if not units.is_finite() or units != units.to_integral_value():
                raise ValueError("consume ai_credit_delta must be a multiple of 0.01")
        normalized_credit_delta = round(float(ai_credit_delta or 0.0), 6)

        entry = CreditLedgerEntry(
            ledger_entry_id=f"cle_{uuid4().hex}",
            account_id=account_id,
            site_id=site_id,
            subscription_id=subscription_id,
            plan_version_id=plan_version_id,
            run_id=run_id,
            provider_call_id=provider_call_id,
            event_type=event_type,
            source_type=source_type,
            source_id=source_id,
            ai_credit_delta=normalized_credit_delta,
            quantity=round(float(quantity or 0.0), 6),
            unit=unit,
            rate=round(float(rate or 0.0), 6),
            rate_unit=rate_unit,
            rate_version=rate_version,
            idempotency_key=idempotency_key,
            metadata_json=metadata_json,
            created_at=created_at or datetime.now(UTC),
        )
        self.session.add(entry)
        self.session.flush()
        return entry

    def get_credit_ledger_entry_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> CreditLedgerEntry | None:
        return self.session.scalar(
            select(CreditLedgerEntry).where(
                CreditLedgerEntry.idempotency_key == idempotency_key
            )
        )

    def get_paid_credit_grant_by_order(
        self,
        payment_order_id: str,
        *,
        for_update: bool = False,
    ) -> PaidCreditGrant | None:
        statement = select(PaidCreditGrant).where(
            PaidCreditGrant.payment_order_id == payment_order_id
        )
        if for_update:
            statement = statement.with_for_update().execution_options(populate_existing=True)
        return self.session.scalar(statement)

    def upsert_paid_credit_grant(
        self,
        *,
        account_id: str,
        payment_order_id: str,
        original_ai_credits: float,
        expires_at: datetime,
        metadata_json: dict[str, object] | None = None,
    ) -> PaidCreditGrant:
        existing = self.get_paid_credit_grant_by_order(payment_order_id)
        if existing is not None:
            return existing
        grant = self._new_paid_credit_grant(
            account_id=account_id, payment_order_id=payment_order_id,
            original_ai_credits=original_ai_credits, expires_at=expires_at,
            metadata_json=metadata_json,
        )
        self.session.add(grant)
        self.session.flush()
        return grant

    @staticmethod
    def _new_paid_credit_grant(
        *, account_id: str, payment_order_id: str, original_ai_credits: float,
        expires_at: datetime, metadata_json: dict[str, object] | None,
    ) -> PaidCreditGrant:
        normalized_credits = round(max(0.0, float(original_ai_credits or 0.0)), 6)
        return PaidCreditGrant(
            grant_id=f"pcg_{uuid4().hex}",
            account_id=account_id,
            payment_order_id=payment_order_id,
            original_ai_credits=normalized_credits,
            remaining_ai_credits=normalized_credits,
            refunded_ai_credits=0.0,
            expires_at=expires_at,
            metadata_json=metadata_json or {},
            created_at=datetime.now(UTC),
        )

    def paid_grant_refund_totals(self, account_id: str) -> dict[str, float]:
        # Include expired and exhausted grants: neither is a missing purchase.
        statement = select(
            PaidCreditGrant.payment_order_id, PaidCreditGrant.refunded_ai_credits,
        ).where(PaidCreditGrant.account_id == account_id)
        return {key: amount for key, amount in self.session.execute(statement)}

    def repair_paid_credit_grants(
        self, *, account_id: str,
        missing: dict[str, tuple[float, datetime, int]], refunds: dict[str, float],
    ) -> None:
        # Use the payment writer's lock order. Re-read after locking the orders:
        # another transaction may have created or refunded a grant since comparison.
        begin_sqlite_write(self.session)
        keys = sorted(missing.keys() | refunds.keys())
        owned: set[str] = set()
        for batch in batched(keys, 400):
            owned.update(self.session.scalars(
                select(PaymentOrder.order_id).where(
                    PaymentOrder.account_id == account_id,
                    PaymentOrder.order_id.in_(batch),
                ).order_by(PaymentOrder.order_id).with_for_update()
            ))
        grants: dict[str, PaidCreditGrant] = {}
        for batch in batched(sorted(owned), 400):
            rows = self.session.scalars(
                select(PaidCreditGrant).where(
                    PaidCreditGrant.account_id == account_id,
                    PaidCreditGrant.payment_order_id.in_(batch),
                ).order_by(PaidCreditGrant.expires_at, PaidCreditGrant.created_at)
                .with_for_update().execution_options(populate_existing=True)
            )
            grants.update((row.payment_order_id, row) for row in rows)

        # Preserve ledger insertion order for grants with the same expiry.
        for key, (amount, expiry, days) in missing.items():
            if key not in owned or key in grants:
                continue
            grants[key] = self._new_paid_credit_grant(
                account_id=account_id, payment_order_id=key,
                original_ai_credits=amount, expires_at=expiry,
                metadata_json={"validity_days": days, "source": "credit_purchase_ledger_backfill"},
            )
            self.session.add(grants[key])
        for key, total in refunds.items():
            grant = grants.get(key)
            if grant is not None and total > grant.refunded_ai_credits:
                self._apply_paid_credit_refund(grant, total - grant.refunded_ai_credits)
        self.session.flush()

    def list_available_paid_credit_grants(
        self,
        *,
        account_id: str,
        now: datetime,
        for_update: bool = False,
    ) -> list[PaidCreditGrant]:
        statement = (
            select(PaidCreditGrant)
            .where(
                PaidCreditGrant.account_id == account_id,
                PaidCreditGrant.remaining_ai_credits > 0,
                PaidCreditGrant.expires_at > now,
            )
            .order_by(PaidCreditGrant.expires_at.asc(), PaidCreditGrant.created_at.asc())
        )
        if for_update:
            statement = statement.with_for_update().execution_options(populate_existing=True)
        grants = list(self.session.scalars(statement))
        if not grants:
            return []
        # Read AFTER acquiring grant locks. A SELECT snapshot taken before a
        # concurrent refund commits could miss its requested row after waiting.
        frozen_orders = set(
            self.session.scalars(
                select(PaymentRefund.order_id).where(
                    PaymentRefund.order_id.in_([grant.payment_order_id for grant in grants]),
                    PaymentRefund.status.in_(
                        [
                            PAYMENT_REFUND_STATUS_REQUESTED,
                            PAYMENT_REFUND_STATUS_UNKNOWN,
                        ]
                    ),
                )
            )
        )
        return [grant for grant in grants if grant.payment_order_id not in frozen_orders]

    def reserve_first_connection_bonus(
        self, *, account_id: str, site_id: str, budget: int, expires_at: datetime,
    ) -> bool:
        # Exchange holds the account lock. Serialize the lifetime ceiling across accounts.
        if budget < 500 or self.session.get(FirstConnectionBonus, account_id) is not None:
            return False
        if self.session.scalar(select(ServiceAuditEvent.id).where(
            ServiceAuditEvent.account_id == account_id,
            ServiceAuditEvent.event_kind == "wordpress_addon_connection.exchange",
            ServiceAuditEvent.outcome == "succeeded",
        ).limit(1)) is not None:
            return False
        if self.session.get_bind().dialect.name == "postgresql":
            self.session.execute(text(
                "SELECT pg_advisory_xact_lock(hashtextextended('first_connection_bonus', 0))"
            ))
        issued = self.session.scalar(select(func.count()).select_from(FirstConnectionBonus)) or 0
        if (issued + 1) * 500 > budget or self.session.scalar(
            select(FirstConnectionBonus.account_id).where(FirstConnectionBonus.site_id == site_id)
        ) is not None:
            return False
        self.session.add(FirstConnectionBonus(
            account_id=account_id, site_id=site_id, remaining=500, expires_at=expires_at,
        ))
        self.session.flush()
        return True

    def available_connection_bonus(
        self, account_id: str, now: datetime, *, for_update: bool = False,
    ) -> FirstConnectionBonus | None:
        query = select(FirstConnectionBonus).where(
            FirstConnectionBonus.account_id == account_id,
            FirstConnectionBonus.expires_at > now, FirstConnectionBonus.remaining > 0,
        )
        if for_update:
            query = query.with_for_update().execution_options(populate_existing=True)
        return self.session.scalar(query)

    def consume_paid_credit_grants(
        self,
        *,
        account_id: str,
        ai_credits: float,
        now: datetime,
        allocations: dict[str, float] | None = None,
    ) -> float:
        remaining = round(max(0.0, float(ai_credits or 0.0)), 6)
        consumed = 0.0
        for grant in self.list_available_paid_credit_grants(
            account_id=account_id,
            now=now,
            for_update=True,
        ):
            if remaining <= 0:
                break
            amount = min(remaining, max(0.0, float(grant.remaining_ai_credits or 0.0)))
            grant.remaining_ai_credits = round(float(grant.remaining_ai_credits) - amount, 6)
            if allocations is not None:
                allocations[grant.grant_id] = round(amount, 6)
            consumed += amount
            remaining -= amount
        self.session.flush()
        return round(consumed, 6)

    def reverse_text_acceptance(self, run: RunRecord) -> None:
        """Reverse the original debit once, under the terminal run transaction."""
        debit = self.session.scalar(
            select(CreditLedgerEntry).where(
                CreditLedgerEntry.run_id == run.run_id,
                CreditLedgerEntry.account_id == run.account_id,
                CreditLedgerEntry.subscription_id == run.subscription_id,
                CreditLedgerEntry.site_id == run.site_id,
                CreditLedgerEntry.event_type == CREDIT_LEDGER_EVENT_CONSUME,
                CreditLedgerEntry.source_type == "runs",
                CreditLedgerEntry.provider_call_id.is_(None),
            ).with_for_update().execution_options(populate_existing=True)
        )
        if debit is None or debit.ai_credit_delta != -1:
            return
        key = TEXT_FAULT_REFUND_PREFIX + debit.ledger_entry_id
        if self.get_credit_ledger_entry_by_idempotency_key(key) is not None:
            return
        metadata = debit.metadata_json or {}
        allocations = metadata.get("paid_grant_allocations", {})
        if round(sum(allocations.values()), 6) != metadata.get("paid_credit_consumed", 0):
            # Never guess the source for an older in-flight paid debit.
            return
        bonus_amount = metadata.get("connection_bonus_consumed", 0)
        if bonus_amount:
            bonus = self.session.scalar(select(FirstConnectionBonus).where(
                FirstConnectionBonus.account_id == debit.account_id,
            ).with_for_update().execution_options(populate_existing=True))
            if bonus is None:
                raise ValueError("missing original connection bonus")
            bonus.remaining = round(bonus.remaining + bonus_amount, 6)
        if allocations:
            grants = list(self.session.scalars(
                select(PaidCreditGrant).where(
                    PaidCreditGrant.account_id == debit.account_id,
                    PaidCreditGrant.grant_id.in_(allocations),
                ).order_by(PaidCreditGrant.expires_at, PaidCreditGrant.created_at)
                .with_for_update().execution_options(populate_existing=True)
            ))
            if len(grants) != len(allocations):
                raise ValueError("missing original credit allocation")
            for grant in grants:
                # Preserve the original expiration and any payment refund freeze.
                grant.remaining_ai_credits = round(
                    grant.remaining_ai_credits + allocations[grant.grant_id], 6,
                )
        self.record_credit_ledger_entry(
            account_id=debit.account_id, site_id=debit.site_id,
            subscription_id=debit.subscription_id, plan_version_id=debit.plan_version_id,
            run_id=run.run_id, provider_call_id=None, event_type=CREDIT_LEDGER_EVENT_REFUND,
            source_type="runs", source_id=debit.ledger_entry_id, ai_credit_delta=1,
            quantity=1, unit=debit.unit, rate=debit.rate, rate_unit=debit.rate_unit,
            rate_version=debit.rate_version, idempotency_key=key,
            metadata_json={"error_code": run.error_code},
            # Attribute the reversal to the debited cycle even across renewal.
            created_at=debit.created_at,
        )

    def refund_paid_credit_grant(
        self,
        *,
        payment_order_id: str,
        ai_credits: float,
    ) -> PaidCreditGrant | None:
        grant = self.session.scalar(
            select(PaidCreditGrant)
            .where(PaidCreditGrant.payment_order_id == payment_order_id)
            .with_for_update()
        )
        if grant is None:
            return None
        self._apply_paid_credit_refund(grant, ai_credits)
        self.session.flush()
        return grant

    @staticmethod
    def _apply_paid_credit_refund(grant: PaidCreditGrant, ai_credits: float) -> None:
        normalized = round(max(0.0, float(ai_credits or 0.0)), 6)
        already_refunded = max(0.0, float(grant.refunded_ai_credits or 0.0))
        target_refunded = min(float(grant.original_ai_credits), already_refunded + normalized)
        increment = max(0.0, target_refunded - already_refunded)
        grant.refunded_ai_credits = round(target_refunded, 6)
        grant.remaining_ai_credits = round(
            max(0.0, float(grant.remaining_ai_credits or 0.0) - increment),
            6,
        )
