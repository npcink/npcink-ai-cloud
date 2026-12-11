"""admin_api_tokens 远程 CLI 只读凭证

Revision ID: 20261211_0093
Revises: 20261103_0092
Create Date: 2026-12-11 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261211_0093"
down_revision = "20261103_0092"
branch_labels = None
depends_on = None


def _has_table(table_name: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    return table_name in inspector.get_table_names()


def upgrade() -> None:
    if _has_table("admin_api_tokens"):
        return
    op.create_table(
        "admin_api_tokens",
        sa.Column("token_id", sa.String(length=64), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=64), nullable=False),
        sa.Column("scope", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_by", sa.String(length=191), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.String(length=191), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_ip", sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint("token_id"),
        sa.UniqueConstraint("token_hash", name="uq_admin_api_tokens_token_hash"),
        sa.CheckConstraint(
            "scope = 'read_only'",
            name="ck_admin_api_tokens_scope_read_only",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'revoked')",
            name="ck_admin_api_tokens_status",
        ),
    )
    op.create_index(
        "ix_admin_api_tokens_status_expires",
        "admin_api_tokens",
        ["status", "expires_at"],
    )


def downgrade() -> None:
    if not _has_table("admin_api_tokens"):
        return
    op.drop_index(
        "ix_admin_api_tokens_status_expires",
        table_name="admin_api_tokens",
    )
    op.drop_table("admin_api_tokens")
