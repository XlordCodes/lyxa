"""a second factor, and the codes that get you back in without it

Revision ID: 0055_mfa
Revises: 0054_email_verified
Create Date: 2026-12-16

The secret is stored encrypted, never in clear: a database dump is a thing that
happens, and a clear TOTP secret in one is every account's second factor handed
over. Recovery codes are stored hashed, one row each, and marked used rather
than deleted, so a person can see that a code was spent.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.core.rls import policy_statements

revision: str = "0055_mfa"
down_revision: Union[str, None] = "0054_email_verified"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("mfa_secret_encrypted", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("mfa_enabled_at", sa.DateTime(timezone=True), nullable=True))
    # The TOTP step last accepted, so the same code presented twice is refused.
    op.add_column("users", sa.Column("mfa_last_step", sa.BigInteger(), nullable=True))

    op.create_table(
        "mfa_recovery_codes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_mfa_recovery_codes_tenant_id", "mfa_recovery_codes", ["tenant_id"])
    op.create_index("ix_mfa_recovery_codes_user_id", "mfa_recovery_codes", ["user_id"])
    op.create_index("ix_mfa_recovery_codes_code_hash", "mfa_recovery_codes", ["code_hash"])
    op.create_index("ix_mfa_recovery_codes_user_unused", "mfa_recovery_codes", ["user_id", "used_at"])
    for statement in policy_statements("mfa_recovery_codes", "tenant_id"):
        op.execute(statement)


def downgrade() -> None:
    from app.core.rls import drop_statements

    for statement in drop_statements("mfa_recovery_codes"):
        op.execute(statement)
    op.drop_index("ix_mfa_recovery_codes_user_unused", table_name="mfa_recovery_codes")
    op.drop_index("ix_mfa_recovery_codes_code_hash", table_name="mfa_recovery_codes")
    op.drop_index("ix_mfa_recovery_codes_user_id", table_name="mfa_recovery_codes")
    op.drop_index("ix_mfa_recovery_codes_tenant_id", table_name="mfa_recovery_codes")
    op.drop_table("mfa_recovery_codes")
    op.drop_column("users", "mfa_last_step")
    op.drop_column("users", "mfa_enabled_at")
    op.drop_column("users", "mfa_secret_encrypted")
