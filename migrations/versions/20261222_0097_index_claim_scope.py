"""Attribute existing provider reservations, without copying monetary amounts."""

import sqlalchemy as sa
from alembic import op

revision = "20261222_0097"
down_revision = "20261220_0096"
branch_labels = None
depends_on = None

TABLE = "provider_budget_claims"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("index_site_id", sa.String(191)))
    op.add_column(TABLE, sa.Column("index_bucket", sa.String(16)))
    op.add_column(TABLE, sa.Column("index_reserved_at", sa.DateTime(timezone=True)))
    for field in ("index_site_id", "index_reserved_at"):
        op.create_index(f"ix_{TABLE}_{field}", TABLE, [field])


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text("SELECT 1 FROM provider_budget_claims WHERE index_site_id IS NOT NULL LIMIT 1")
    ):
        raise RuntimeError("Cannot discard index subsidy history")
    for field in ("index_site_id", "index_reserved_at"):
        op.drop_index(f"ix_{TABLE}_{field}", table_name=TABLE)
    for field in ("index_site_id", "index_reserved_at", "index_bucket"):
        op.drop_column(TABLE, field)
