"""a state is single use

The provider sign-in hands the callback a state parameter, and that parameter is
the whole security of the callback: it names the workspace that asked, and it has
to be spent the first time it is presented. A table, because "spent" has to be a
fact the database holds.

Also two columns on the connection: when its access token expires, and the last
error the provider gave. A token that stops working has to leave the connection
in a state a screen can show rather than throw.

Revision ID: 0089_a_state_is_single_use
Revises: 0088_a_mailbox_can_be_connected
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0089_a_state_is_single_use"
down_revision: Union[str, None] = "0088_a_mailbox_can_be_connected"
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
        "mailbox_oauth_states",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Integer(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=20), nullable=False),
        sa.Column("state_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_mailbox_oauth_states_tenant_id", "mailbox_oauth_states", ["tenant_id"])
    op.create_index(
        "ix_mailbox_oauth_states_state_hash", "mailbox_oauth_states", ["state_hash"], unique=True
    )

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE mailbox_oauth_states ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE mailbox_oauth_states FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON mailbox_oauth_states\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )

    # A token that has stopped working has to be visible, not thrown.
    op.add_column(
        "mailbox_connections", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "mailbox_connections", sa.Column("last_error", sa.String(length=200), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("mailbox_connections", "last_error")
    op.drop_column("mailbox_connections", "expires_at")
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON mailbox_oauth_states")
    op.execute("ALTER TABLE mailbox_oauth_states NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE mailbox_oauth_states DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_mailbox_oauth_states_state_hash", table_name="mailbox_oauth_states")
    op.drop_index("ix_mailbox_oauth_states_tenant_id", table_name="mailbox_oauth_states")
    op.drop_table("mailbox_oauth_states")
