"""Persist item progress for the default-off media batch pilot."""

import sqlalchemy as sa
from alembic import op

revision = "20261214_0094"
down_revision = "20261211_0093"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "media_derivative_batch_items",
        sa.Column("run_id", sa.String(191), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("source_artifact_id", sa.String(191), nullable=False),
        sa.Column("source_checksum", sa.String(128), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("error_code", sa.String(64)),
        sa.Column("result_json", sa.JSON()),
        sa.ForeignKeyConstraint(["run_id"], ["run_records.run_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("run_id", "position"),
    )
    op.create_index(
        "ix_media_derivative_batch_items_claim",
        "media_derivative_batch_items",
        ["status", "lease_until"],
    )


def downgrade() -> None:
    op.drop_table("media_derivative_batch_items")
