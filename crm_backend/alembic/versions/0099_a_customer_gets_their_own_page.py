"""A customer gets their own page

A portal link is a signed token, like a pay link, so the only thing it needs
stored is the version that cancelling it increments.

Revision ID: 0099_portal_version
Revises: 0098_targets_and_closed_at
"""

from alembic import op
import sqlalchemy as sa

revision = "0099_portal_version"
down_revision = "0098_targets_and_closed_at"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Zero for every existing customer: a token minted today carries version 0,
    # and incrementing this is what makes every link already sent stop working.
    op.add_column(
        "contacts",
        sa.Column("portal_version", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("contacts", "portal_version")
