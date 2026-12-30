"""The console has its own door

One table naming the people who may look across workspaces. Not a workspace role:
a role is granted by a workspace's own admin, and this flag must not be. No tenant
column and no policy, the same as the tenants table itself - it exists outside
every workspace by design.

Revision ID: 0103_platform_owners
Revises: 0102_signup_challenges
"""

from alembic import op
import sqlalchemy as sa

revision = "0103_platform_owners"
down_revision = "0102_signup_challenges"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "platform_owners",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("platform_owners")
