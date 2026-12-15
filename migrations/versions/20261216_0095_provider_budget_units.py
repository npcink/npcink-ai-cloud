"""Make the unit explicit in the existing Provider budget ledgers."""

import sqlalchemy as sa
from alembic import op

revision = "20261216_0095"
down_revision = "20261214_0094"
branch_labels = None
depends_on = None

_COLUMNS = {
    "provider_budget_counters": (
        ("limit_cost_usd", "limit_cost"),
        ("reserved_cost_usd", "reserved_cost"),
    ),
    "provider_budget_claims": (
        ("reserved_cost_usd", "reserved_cost"),
        ("actual_cost_usd", "actual_cost"),
    ),
}


def _lock_budget_tables() -> sa.Connection:
    if op.get_context().as_sql:
        raise RuntimeError("Provider budget unit migration requires an online database connection")
    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        # Lock both before any check or rename, in the budget service's order.
        connection.exec_driver_sql(
            "LOCK TABLE provider_budget_counters, provider_budget_claims IN ACCESS EXCLUSIVE MODE"
        )
    elif connection.dialect.name == "sqlite" and (
        not connection.connection.driver_connection.in_transaction
    ):
        # In legacy sqlite3 mode, the version-table SELECT may not have started
        # a physical transaction; include the preflight and all DDL in one write txn.
        connection.exec_driver_sql("BEGIN IMMEDIATE")
    return connection


def upgrade() -> None:
    _lock_budget_tables()
    for table_name, columns in _COLUMNS.items():
        op.add_column(table_name, sa.Column("unit", sa.String(3), nullable=True))
        table = sa.table(table_name, sa.column("unit", sa.String(3)))
        op.execute(table.update().values(unit="USD"))
        with op.batch_alter_table(table_name) as batch:
            for old, new in columns:
                batch.alter_column(old, existing_type=sa.Float(), new_column_name=new)
            batch.alter_column("unit", existing_type=sa.String(3), nullable=False)
            batch.create_check_constraint(f"ck_{table_name}_unit", "unit IN ('USD', 'CNY')")


def downgrade() -> None:
    connection = _lock_budget_tables()
    for table_name in _COLUMNS:
        table = sa.table(table_name, sa.column("unit", sa.String(3)))
        foreign_unit = connection.scalar(
            sa.select(table.c.unit).where(table.c.unit != "USD").limit(1)
        )
        if foreign_unit is not None:
            raise RuntimeError("Cannot downgrade Provider budget units with non-USD records")

    for table_name, columns in _COLUMNS.items():
        with op.batch_alter_table(table_name) as batch:
            batch.drop_constraint(f"ck_{table_name}_unit", type_="check")
            for old, new in columns:
                batch.alter_column(new, existing_type=sa.Float(), new_column_name=old)
            batch.drop_column("unit")
