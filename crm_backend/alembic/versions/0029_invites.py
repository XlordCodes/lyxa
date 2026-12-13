"""an invitation that expires, instead of a password that does not

Revision ID: 0029_invites
Revises: 0028_password_resets
Create Date: 2026-12-13

Inviting somebody used to mint a temporary password and return it in the API
response, for the admin to pass on however they could - a chat, a phone call, a
sticky note - and it never expired. This table holds the other shape: the
address, the role, the SHA-256 of a token that was emailed, when it stops
working and when it was used. The person sets their own password and no password
ever travels through a chat.

The temporary-password path stays for a workspace with no email key, because
otherwise that workspace cannot invite anybody at all.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0029_invites"
down_revision: Union[str, Sequence[str], None] = "0028_password_resets"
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
        "invites",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("role_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_invites_tenant_id", "invites", ["tenant_id"])
    op.create_index("ix_invites_email", "invites", ["email"])

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE invites ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE invites FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON invites\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON invites")
    op.execute("ALTER TABLE invites NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE invites DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_invites_email", table_name="invites")
    op.drop_index("ix_invites_tenant_id", table_name="invites")
    op.drop_table("invites")
