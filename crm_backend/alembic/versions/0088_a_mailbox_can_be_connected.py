"""a mailbox can be connected

A workspace reads its own mail. The connection is a row: which provider, which
address, the tokens to read it with, and when it last synced. The tokens are
encrypted at rest with the same helper the contact ID document uses, because a
mailbox token is a key to somebody's whole inbox.

Tenant-scoped like every other table: FORCE ROW LEVEL SECURITY with the same
tenant_isolation policy. A disconnect is a deleted_at, not a delete.

Revision ID: 0088_a_mailbox_can_be_connected
Revises: 0087_a_record_can_be_merged_away
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0088_a_mailbox_can_be_connected"
down_revision: Union[str, None] = "0087_a_record_can_be_merged_away"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

POLICY_NAME = "tenant_isolation"
BYPASS = "bypass"


def _predicate(column: str) -> str:
    setting = "NULLIF(current_setting('app.current_tenant', true), '')"
    branches = [
        f"{setting} = '{BYPASS}'",
        f"{column} = NULLIF({setting}, '{BYPASS}')::int",
    ]
    return "\n            OR ".join(branches)


def upgrade() -> None:
    op.create_table(
        "mailbox_connections",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Integer(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=20), nullable=False),
        sa.Column("address", sa.String(length=320), nullable=False),
        sa.Column("access_token_enc", sa.Text(), nullable=False),
        sa.Column("refresh_token_enc", sa.Text(), nullable=True),
        sa.Column("scopes", sa.String(length=500), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="connected"),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_mailbox_connections_tenant_id", "mailbox_connections", ["tenant_id"])
    # The list asks "the live mailboxes in this workspace" on every page, so the
    # pair it filters on is the pair that is indexed.
    op.create_index(
        "ix_mailbox_connections_tenant_deleted", "mailbox_connections", ["tenant_id", "deleted_at"]
    )

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE mailbox_connections ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE mailbox_connections FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON mailbox_connections\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON mailbox_connections")
    op.execute("ALTER TABLE mailbox_connections NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE mailbox_connections DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_mailbox_connections_tenant_deleted", table_name="mailbox_connections")
    op.drop_index("ix_mailbox_connections_tenant_id", table_name="mailbox_connections")
    op.drop_table("mailbox_connections")
