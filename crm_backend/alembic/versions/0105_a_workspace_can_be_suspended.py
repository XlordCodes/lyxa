"""A workspace can be suspended

The console's first action on a workspace. Suspending changes nothing about the
workspace's data: every row stays, and nothing is deleted. What changes is the
door - nobody in that workspace can sign in or use the API until it is reinstated.

Two nullable columns rather than a status column. "Suspended" is a fact with a
time and a reason, and a status column invites a third value nobody has defined
and a fourth nobody agrees on. Null means open, which is every workspace today.

Revision ID: 0105_suspended_workspace
Revises: 0104_platform_access_log
"""

from alembic import op
import sqlalchemy as sa

revision = "0105_suspended_workspace"
down_revision = "0104_platform_access_log"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tenants", sa.Column("suspended_reason", sa.String(length=200), nullable=True))


def downgrade() -> None:
    op.drop_column("tenants", "suspended_reason")
    op.drop_column("tenants", "suspended_at")
