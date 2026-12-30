"""Every look is written down

The console's own record: which owner, which workspace, what they did, when. An
owner reads customers' data, so the reading has to be answerable afterwards.

No tenant column scoping and no policy, the same as the owner table: a workspace
must not be able to read this and must not be able to write it.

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
            "tenant_id",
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


def downgrade() -> None:
    op.drop_index("ix_platform_access_log_owner_created", table_name="platform_access_log")
    op.drop_table("platform_access_log")
