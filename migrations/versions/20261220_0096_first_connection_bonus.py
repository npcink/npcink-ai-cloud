"""One expiring first-connection reward per Cloud account."""

import sqlalchemy as sa
from alembic import op

revision = "20261220_0096"
down_revision = "20261216_0095"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "first_connection_bonuses",
        sa.Column(
            "account_id", sa.String(191), sa.ForeignKey("accounts.account_id"), primary_key=True
        ),
        sa.Column("site_id", sa.String(191), nullable=False, unique=True),
        sa.Column("remaining", sa.Float(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("remaining >= 0 AND remaining <= 500", name="ck_first_bonus_remaining"),
    )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT 1 FROM first_connection_bonuses LIMIT 1")):
        raise RuntimeError("Cannot discard first connection reward history")
    op.drop_table("first_connection_bonuses")
