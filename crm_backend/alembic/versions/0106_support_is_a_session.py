"""Support is a session, not an ability

Opening a workspace to look at it is a window with an end, not a permission that
stays: a reason the owner has to type, an expiry the server sets, and a row that
says who, which workspace, why and when. A forgotten tab must not stay a key.

Like the access log, this is the console's own record about a workspace rather
than a workspace's data, so the column is ``subject_tenant_id`` and the policy is
``console_only``: only the session declaring the cross-tenant bypass may read or
write it.

Revision ID: 0106_support_sessions
Revises: 0105_suspended_workspace
"""

from alembic import op
import sqlalchemy as sa

revision = "0106_support_sessions"
down_revision = "0105_suspended_workspace"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "platform_support_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "owner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "subject_tenant_id",
            sa.Integer(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("reason", sa.String(length=200), nullable=False),
        sa.Column(
            "opened_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_platform_support_sessions_owner_tenant",
        "platform_support_sessions",
        ["owner_id", "subject_tenant_id"],
    )
    op.execute("ALTER TABLE platform_support_sessions ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY console_only ON platform_support_sessions
        USING (NULLIF(current_setting('app.current_tenant', true), '') = 'bypass')
        WITH CHECK (NULLIF(current_setting('app.current_tenant', true), '') = 'bypass')
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS console_only ON platform_support_sessions")
    op.drop_index("ix_platform_support_sessions_owner_tenant", table_name="platform_support_sessions")
    op.drop_table("platform_support_sessions")
