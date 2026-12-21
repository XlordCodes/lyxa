"""the revisit bell gets a switch

A workspace that finds the bell noisy turns it off without losing the page-view
evidence behind it: the switch silences the notification, not the record.

Revision ID: 0081_revisit_alerts_switch
Revises: 0080_page_views
"""

import sqlalchemy as sa
from alembic import op

revision = "0081_revisit_alerts_switch"
down_revision = "0080_page_views"


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column(
            "page_revisit_alerts", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
    )


def downgrade() -> None:
    op.drop_column("tenants", "page_revisit_alerts")
