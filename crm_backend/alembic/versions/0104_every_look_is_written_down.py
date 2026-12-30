"""Every look is written down

The console's own record: which owner, which workspace, what they did, when. An
owner reads customers' data, so the reading has to be answerable afterwards.

The workspace column is ``subject_tenant_id``, not ``tenant_id``: this row is not
a workspace's data, it is the console's record about one, and a tenant_isolation
policy here would hand the row to the workspace it names. The table gets
``console_only`` instead - only the session that declares the cross-tenant bypass,
which is the console's own connection, may read or write it.

Revision ID: 0104_platform_access_log
Revises: 0103_platform_owners
"""

from alembic import op
import sqlalchemy as sa

revision = "0104_platform_access_log"
down_revision = "0103_platform_owners"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "platform_access_log",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "owner_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "subject_tenant_id",
            sa.Integer(),
            sa.ForeignKey("tenants.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_platform_access_log_owner_created",
        "platform_access_log",
        ["owner_id", "created_at"],
    )
    #: Only the console's session, which says so by name, may touch this table.
    #: A workspace request has a tenant set, so it reads nothing and writes
    #: nothing - the record of who looked at whom is not a customer's to read.
    op.execute("ALTER TABLE platform_access_log ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY console_only ON platform_access_log
        USING (NULLIF(current_setting('app.current_tenant', true), '') = 'bypass')
        WITH CHECK (NULLIF(current_setting('app.current_tenant', true), '') = 'bypass')
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS console_only ON platform_access_log")
    op.drop_index("ix_platform_access_log_owner_created", table_name="platform_access_log")
    op.drop_table("platform_access_log")
