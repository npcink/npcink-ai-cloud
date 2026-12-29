"""Require explicit resource read permission for Admin CLI tokens."""

import sqlalchemy as sa
from alembic import op

revision = "20261229_0098"
down_revision = "20261222_0097"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "admin_api_tokens",
        sa.Column("resource_read", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("admin_api_tokens", "resource_read")
