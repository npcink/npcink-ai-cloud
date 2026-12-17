"""Round-trip the real 0095 revision; PostgreSQL is opt-in and socket-only."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

from tests.domain.test_provider_budget_postgres import disposable_pg_schema as disposable_pg_schema

ROOT = Path(__file__).resolve().parents[2]
PARENT = "20261214_0094"
REVISION = "20261216_0095"
COUNTERS = "provider_budget_counters"
CLAIMS = "provider_budget_claims"
TABLES = (COUNTERS, CLAIMS)
RENAMES = {
    COUNTERS: {"limit_cost_usd": "limit_cost", "reserved_cost_usd": "reserved_cost"},
    CLAIMS: {"reserved_cost_usd": "reserved_cost", "actual_cost_usd": "actual_cost"},
}


def _config() -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    return config


def _migrate(engine: sa.Engine, operation: str, revision: str) -> None:
    with engine.connect() as db:
        config = _config()
        config.attributes["connection"] = db
        getattr(command, operation)(config, revision)
        db.commit()


@pytest.fixture(params=["sqlite", "postgresql"])
def parent_database(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[sa.Engine]:
    is_sqlite = request.param == "sqlite"
    url = (
        f"sqlite+pysqlite:///{tmp_path / 'budget-parent.sqlite3'}"
        if is_sqlite else request.getfixturevalue("disposable_pg_schema")
    )
    engine = sa.create_engine(url, hide_parameters=True)
    try:
        if is_sqlite:
            # SQLite does not support DDL used by unrelated ancestors (e.g. 0038).
            # Build the exact original budget tables, then run real 0094↔0095 steps.
            original = ScriptDirectory.from_config(_config()).get_revision("20260923_0084")
            assert original is not None
            with engine.begin() as db:
                db.exec_driver_sql("BEGIN IMMEDIATE")
                with Operations.context(MigrationContext.configure(db)):
                    original.module.upgrade()
            _migrate(engine, "stamp", PARENT)
        else:
            _migrate(engine, "upgrade", PARENT)
        yield engine
    finally:
        engine.dispose()


def _seed(engine: sa.Engine) -> None:
    stamp = datetime(2026, 12, 31, 23, 59, tzinfo=UTC)
    settled = datetime(2027, 1, 1, 0, 1, tzinfo=UTC)
    next_year = datetime(2027, 1, 1, tzinfo=UTC)
    with engine.begin() as db:
        metadata = sa.MetaData()
        counters = sa.Table(COUNTERS, metadata, autoload_with=db)
        claims = sa.Table(CLAIMS, metadata, autoload_with=db)
        for period, start_day, limit in [("day", 31, 0.2), ("month", 1, 0.4)]:
            scope = f"fixture:paid:{period}"
            actual = 0.001631 if period == "month" else None
            db.execute(counters.insert().values(
                scope_key=scope, provider_id="fixture", account_class="paid", period_kind=period,
                period_start_at=datetime(2026, 12, start_day, tzinfo=UTC), period_end_at=next_year,
                limit_cost_usd=limit, reserved_cost_usd=0.023471, warning_emitted=(period == "day"),
                created_at=stamp, updated_at=settled if actual is not None else stamp,
            ))
            db.execute(claims.insert().values(
                claim_id=f"fixture-{period}", dispatch_key=f"fixture:run:0:{period}",
                scope_key=scope, run_id="fixture-run", account_id="fixture-account",
                provider_id="fixture", account_class="paid", period_kind=period,
                reserved_cost_usd=0.023471, actual_cost_usd=actual,
                status="reconciled" if actual is not None else "claimed", created_at=stamp,
                reconciled_at=settled if actual is not None else None,
            ))


def _snapshot(engine: sa.Engine) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as db:
        metadata = sa.MetaData()
        tables = [sa.Table(name, metadata, autoload_with=db) for name in TABLES]
        return {
            table.name: [
                dict(row) for row in db.execute(sa.select(table).order_by(*table.primary_key))
                .mappings()
            ]
            for table in tables
        }


def _indexes(engine: sa.Engine) -> dict[str, Any]:
    inspector = sa.inspect(engine)
    return {name: (
        inspector.get_pk_constraint(name),
        sorted(inspector.get_unique_constraints(name), key=lambda row: row["name"] or ""),
        sorted(inspector.get_indexes(name), key=lambda row: row["name"]),
    ) for name in TABLES}


def _version(engine: sa.Engine) -> str:
    with engine.connect() as db:
        return db.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()


def _new_key(table: str, row: dict[str, Any]) -> dict[str, Any]:
    if table == COUNTERS:
        return {**row, "scope_key": "fixture-new-counter"}
    return {**row, "claim_id": "fixture-new-claim", "dispatch_key": "fixture-new-dispatch"}


def test_provider_budget_units_upgrade_downgrade_upgrade(parent_database: sa.Engine) -> None:
    engine = parent_database
    _seed(engine)
    before = _snapshot(engine)
    indexes = _indexes(engine)
    expected: dict[str, list[dict[str, Any]]] = {
        table: [
            {**{RENAMES[table].get(key, key): value for key, value in row.items()}, "unit": "USD"}
            for row in before[table]
        ] for table in TABLES
    }
    _migrate(engine, "upgrade", REVISION)
    assert _version(engine) == REVISION
    assert _snapshot(engine) == expected and _indexes(engine) == indexes

    for name in TABLES:
        columns = {col["name"]: col for col in sa.inspect(engine).get_columns(name)}
        assert not columns["unit"]["nullable"] and columns["unit"]["default"] is None
        assert not set(columns) & set(RENAMES[name])
        invalid = _new_key(name, expected[name][0])
        del invalid["unit"]
        for values in (invalid, {**invalid, "unit": "EUR"}):
            with pytest.raises(sa.exc.IntegrityError, match="unit"), engine.begin() as db:
                db.execute(sa.Table(name, sa.MetaData(), autoload_with=db).insert(), values)
        # Execute an old writer's insert using its original column names, not ORM aliases.
        values = _new_key(name, before[name][0])
        old_table = sa.table(name, *(sa.column(key) for key in values))
        with pytest.raises(sa.exc.DBAPIError, match="_cost_usd"), engine.begin() as db:
            db.execute(old_table.insert(), values)
    assert _snapshot(engine) == expected

    _migrate(engine, "downgrade", PARENT)
    assert _version(engine) == PARENT
    assert _snapshot(engine) == before and _indexes(engine) == indexes
    _migrate(engine, "upgrade", REVISION)
    assert _version(engine) == REVISION
    assert _snapshot(engine) == expected and _indexes(engine) == indexes


@pytest.mark.parametrize("foreign_table", TABLES)
def test_provider_budget_units_downgrade_refuses_any_cny_row(
    parent_database: sa.Engine, foreign_table: str,
) -> None:
    engine = parent_database
    _seed(engine)
    _migrate(engine, "upgrade", REVISION)
    row = _snapshot(engine)[foreign_table][0]
    with engine.begin() as db:
        table = sa.Table(foreign_table, sa.MetaData(), autoload_with=db)
        db.execute(table.insert(), {**_new_key(foreign_table, row), "unit": "CNY"})
    before = _snapshot(engine)
    indexes = _indexes(engine)
    with pytest.raises(RuntimeError, match="non-USD records"):
        _migrate(engine, "downgrade", PARENT)
    assert _version(engine) == REVISION
    assert _snapshot(engine) == before and _indexes(engine) == indexes
