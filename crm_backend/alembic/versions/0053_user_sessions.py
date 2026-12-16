"""a row per signed-in device

Revision ID: 0053_user_sessions
Revises: 0052_child_tables_tenant
Create Date: 2026-12-16

A token was authority with nothing behind it: valid until it expired, and
impossible to end from anywhere but the clock. This table gives each sign-in a
row, so a person can see where they are signed in and end one device without
changing their password and without ending the others.

The token carries the row's jti. A token minted before this migration carries
none, and is left working until it expires: logging every signed-in person out
of a running product to ship a settings screen would be a worse trade than a
few hours of grandfathered tokens, and the row is written for every sign-in from
this point on.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.core.rls import policy_statements

revision: str = "0053_user_sessions"
down_revision: Union[str, None] = "0052_child_tables_tenant"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("jti", sa.String(length=64), nullable=False, unique=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_user_sessions_tenant_id", "user_sessions", ["tenant_id"])
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])
    op.create_index("ix_user_sessions_user_active", "user_sessions", ["user_id", "revoked_at"])
    for statement in policy_statements("user_sessions", "tenant_id"):
        op.execute(statement)


def downgrade() -> None:
    from app.core.rls import drop_statements

    for statement in drop_statements("user_sessions"):
        op.execute(statement)
    op.drop_index("ix_user_sessions_user_active", table_name="user_sessions")
    op.drop_index("ix_user_sessions_user_id", table_name="user_sessions")
    op.drop_index("ix_user_sessions_tenant_id", table_name="user_sessions")
    op.drop_table("user_sessions")
