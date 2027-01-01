from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import event
from sqlalchemy.dialects import postgresql

from app.adapters.repositories.commercial_credit_repository import CommercialCreditRepository
from app.adapters.repositories.commercial_repository import CommercialRepository
from app.core.db import dispose_engine, get_session, init_schema
from app.core.models import CREDIT_LEDGER_EVENT_ADJUSTMENT, CREDIT_LEDGER_EVENT_GRANT, Account
from app.domain.commercial.service import CommercialService


class _StatementCaptureSession:
    def __init__(self) -> None:
        self.statements: list[Any] = []

    def scalar(self, statement: Any) -> None:
        self.statements.append(statement)
        return None

    def scalars(self, statement: Any) -> list[Any]:
        self.statements.append(statement)
        return []


def _create_payment_order(
    facade: CommercialRepository,
    *,
    order_id: str,
    account_id: str,
) -> None:
    facade.create_payment_order(
        order_id=order_id,
        account_id=account_id,
        site_id=None,
        subscription_id=None,
        plan_id="credit-pack",
        plan_version_id="credit-pack-v1",
        provider="alipay",
        external_order_no=f"external-{order_id}",
        status="paid",
        amount=10.0,
        currency="CNY",
        subject="Credit pack",
        checkout_url=None,
        refund_window_end_at=None,
        idempotency_key=f"payment-{order_id}",
        metadata_json=None,
    )


@pytest.mark.parametrize(
    "repository_type",
    [CommercialRepository, CommercialCreditRepository],
)
def test_credit_repository_preserves_ledger_and_paid_grant_transaction_semantics(
    tmp_path: Path,
    repository_type: type[CommercialCreditRepository],
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / repository_type.__name__}.sqlite3"
    init_schema(database_url)
    account_id = "account-credit-repository"
    now = datetime(2026, 8, 3, 12, 0, tzinfo=UTC)

    with get_session(database_url) as session:
        session.add(Account(account_id=account_id, name="Credit Account", status="active"))
        facade = CommercialRepository(session)
        for order_id in ("order-earlier", "order-later"):
            _create_payment_order(facade, order_id=order_id, account_id=account_id)
        repository = repository_type(session)

        with pytest.raises(ValueError, match="multiple of 0.01"):
            repository.record_credit_ledger_entry(
                account_id=account_id,
                site_id=None,
                subscription_id=None,
                plan_version_id=None,
                run_id=None,
                provider_call_id=None,
                source_type="runtime",
                source_id="fractional-consume",
                ai_credit_delta=-1.2500001,
                quantity=1.25,
                unit="ai_credits",
                rate=1.0,
                rate_unit="credit",
                rate_version="test-v1",
                idempotency_key="fractional-consume",
            )

        ledger = repository.record_credit_ledger_entry(
            account_id=account_id,
            site_id=None,
            subscription_id=None,
            plan_version_id=None,
            run_id=None,
            provider_call_id=None,
            event_type=CREDIT_LEDGER_EVENT_GRANT,
            source_type="operator",
            source_id="grant-source",
            ai_credit_delta=1.23456789,
            quantity=2.34567891,
            unit="ai_credits",
            rate=3.45678912,
            rate_unit="credit",
            rate_version="test-v1",
            idempotency_key="ledger-idempotency",
            created_at=now,
        )
        duplicate = repository.record_credit_ledger_entry(
            account_id="different-account",
            site_id=None,
            subscription_id=None,
            plan_version_id=None,
            run_id=None,
            provider_call_id=None,
            event_type=CREDIT_LEDGER_EVENT_GRANT,
            source_type="different",
            source_id="different",
            ai_credit_delta=99.0,
            quantity=99.0,
            unit="ai_credits",
            rate=99.0,
            rate_unit="credit",
            rate_version="different",
            idempotency_key="ledger-idempotency",
        )
        assert duplicate is ledger
        assert ledger.ai_credit_delta == 1.234568
        assert ledger.quantity == 2.345679
        assert ledger.rate == 3.456789
        assert ledger.created_at == now

        earlier = repository.upsert_paid_credit_grant(
            account_id=account_id,
            payment_order_id="order-earlier",
            original_ai_credits=4.0,
            expires_at=now + timedelta(days=1),
            metadata_json={"kind": "earlier"},
        )
        later = repository.upsert_paid_credit_grant(
            account_id=account_id,
            payment_order_id="order-later",
            original_ai_credits=5.0,
            expires_at=now + timedelta(days=2),
            metadata_json=None,
        )
        assert repository.upsert_paid_credit_grant(
            account_id=account_id,
            payment_order_id="order-earlier",
            original_ai_credits=100.0,
            expires_at=now + timedelta(days=30),
        ) is earlier
        assert repository.get_paid_credit_grant_by_order("order-earlier") is earlier
        assert repository.get_paid_credit_grant_by_order("missing") is None
        assert repository.list_available_paid_credit_grants(
            account_id=account_id, now=now
        ) == [earlier, later]
        assert repository.list_available_paid_credit_grants(
            account_id=account_id, now=now + timedelta(days=3)
        ) == []

        assert repository.consume_paid_credit_grants(
            account_id=account_id, ai_credits=6.0, now=now
        ) == 6.0
        assert earlier.remaining_ai_credits == 0.0
        assert later.remaining_ai_credits == 3.0
        assert repository.consume_paid_credit_grants(
            account_id=account_id, ai_credits=0.0, now=now
        ) == 0.0

        refunded = repository.refund_paid_credit_grant(
            payment_order_id="order-later", ai_credits=2.0
        )
        assert refunded is later
        assert later.refunded_ai_credits == 2.0
        assert later.remaining_ai_credits == 1.0
        capped = repository.refund_paid_credit_grant(
            payment_order_id="order-later", ai_credits=99.0
        )
        assert capped is later
        assert later.refunded_ai_credits == 5.0
        assert later.remaining_ai_credits == 0.0
        assert repository.refund_paid_credit_grant(
            payment_order_id="missing", ai_credits=1.0
        ) is None

    dispose_engine(database_url)


@pytest.mark.parametrize(
    "repository_type",
    [CommercialRepository, CommercialCreditRepository],
)
def test_credit_repository_preserves_optional_postgres_row_locks(
    repository_type: type[CommercialCreditRepository],
) -> None:
    session = _StatementCaptureSession()
    repository = repository_type(cast(Any, session))

    repository.get_paid_credit_grant_by_order("order-lock", for_update=True)
    repository.list_available_paid_credit_grants(
        account_id="account-lock",
        now=datetime(2026, 8, 3, tzinfo=UTC),
        for_update=True,
    )

    compiled = [
        str(statement.compile(dialect=postgresql.dialect())) for statement in session.statements
    ]
    assert len(compiled) == 2
    assert all("FOR UPDATE" in statement for statement in compiled)


def test_balance_batches_purchase_recovery_and_never_replays_consumption(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'recovery.sqlite3'}"
    init_schema(url)
    service = CommercialService(url)
    now = datetime(2026, 12, 21, tzinfo=UTC)
    expiry = now + timedelta(days=1)
    with get_session(url) as session:
        repo = CommercialRepository(session)
        session.add(Account(account_id="a", name="A", status="active"))
        session.add(Account(account_id="b", name="B", status="active"))
        for i in range(12):
            key = f"order-{i}"
            owner = "a" if i < 10 else "b"
            _create_payment_order(repo, order_id=key, account_id=owner)
            if i == 10:
                repo.upsert_paid_credit_grant(
                    account_id="b", payment_order_id=key,
                    original_ai_credits=100, expires_at=expiry,
                )
            # Include references to another account's orders, with and without a grant.
            for index, delta in enumerate((100, -15, -5)):
                repo.record_credit_ledger_entry(
                    account_id="a", site_id=None, subscription_id=None, plan_version_id=None,
                    run_id=None, provider_call_id=None,
                    event_type=(
                        CREDIT_LEDGER_EVENT_ADJUSTMENT if index else CREDIT_LEDGER_EVENT_GRANT
                    ),
                    source_type="credit_refund" if index else "credit_purchase",
                    source_id=f"{key}-{index}", ai_credit_delta=delta, quantity=abs(delta),
                    unit="ai_credits", rate=1, rate_unit="credit", rate_version="test",
                    idempotency_key=f"{key}-{index}", created_at=now,
                    metadata_json={"payment_order_id": key, "grant_expires_at": expiry.isoformat()},
                )
        session.commit()

    with get_session(url) as session:
        repo = CommercialRepository(session)
        reads = []

        @event.listens_for(session.connection(), "before_cursor_execute")
        def record(conn, cursor, statement, *args):
            if statement.startswith("SELECT"):
                reads.append(statement)

        def balance(at: datetime) -> object:
            return service._paid_credit_balance_in_session(
                repo, account_id="a", now=at,
            )["remaining"]

        assert balance(now) == 800
        assert len(reads) <= 7
        assert repo.paid_grant_refund_totals("b") == {"order-10": 0}
        assert repo.consume_paid_credit_grants(account_id="a", ai_credits=35, now=now) == 35
        reads.clear()
        assert balance(now) == 765
        assert len(reads) <= 6
        assert balance(expiry) == 0
        session.rollback()
        assert repo.paid_grant_refund_totals("a") == {}
    dispose_engine(url)


def test_grant_repair_rechecks_after_another_writer_settles(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'stale.sqlite3'}"
    init_schema(url)
    now = datetime(2026, 12, 21, tzinfo=UTC)
    expiry = now + timedelta(days=1)
    with get_session(url) as session:
        repo = CommercialRepository(session)
        session.add(Account(account_id="a", name="A", status="active"))
        _create_payment_order(repo, order_id="order", account_id="a")
        grant = repo.upsert_paid_credit_grant(
            account_id="a", payment_order_id="order", original_ai_credits=100, expires_at=expiry,
        )
        session.commit()
        with get_session(url) as writer:
            other = CommercialRepository(writer)
            other.refund_paid_credit_grant(payment_order_id="order", ai_credits=15)
            other.consume_paid_credit_grants(account_id="a", ai_credits=30, now=now)
            writer.commit()
        statements = []

        @event.listens_for(session, "do_orm_execute")
        def capture(state):
            statements.append(str(state.statement.compile(dialect=postgresql.dialect())))

        for _ in range(2):
            repo.repair_paid_credit_grants(
                account_id="a", missing={"order": (100, expiry, 1)}, refunds={"order": 20},
            )
            assert (grant.refunded_ai_credits, grant.remaining_ai_credits) == (20, 50)
        assert len(statements) == 4
        assert "FROM payment_orders" in statements[0] and "FROM paid_credit_grants" in statements[1]
        assert all("FOR UPDATE" in sql and ".account_id =" in sql for sql in statements)
    dispose_engine(url)
