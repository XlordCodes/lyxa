"""a link that lets somebody set their own password once

Revision ID: 0028_password_resets
Revises: 0027_token_version
Create Date: 2026-12-13

There was no way back into an account. This table holds the other half of a
reset: the SHA-256 of the token that was mailed, never the token itself, with
the moment it stops working and the moment it was used. The row carries the
tenant so the workspace's own trail can see it, and the public endpoint reads it
through the same cross-tenant identity lookup the login route already uses.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0028_password_resets"
down_revision: Union[str, Sequence[str], None] = "0027_token_version"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

POLICY_NAME = "tenant_isolation"
BYPASS = "bypass"


def _predicate(column: str) -> str:
    setting = "NULLIF(current_setting('app.current_tenant', true), '')"
    branches = [f"{setting} = '{BYPASS}'"]
    branches.append(f"{column} = NULLIF({setting}, '{BYPASS}')::int")
    return "\n            OR ".join(branches)


def upgrade() -> None:
    op.create_table(
        "password_resets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("requested_ip", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_password_resets_tenant_id", "password_resets", ["tenant_id"])
    op.create_index("ix_password_resets_user_id", "password_resets", ["user_id"])

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE password_resets ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE password_resets FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON password_resets\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON password_resets")
    op.execute("ALTER TABLE password_resets NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE password_resets DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_password_resets_user_id", table_name="password_resets")
    op.drop_index("ix_password_resets_tenant_id", table_name="password_resets")
    op.drop_table("password_resets")
