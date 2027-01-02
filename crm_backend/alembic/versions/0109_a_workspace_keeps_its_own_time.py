"""A workspace keeps its own time

A report that groups money by month has to answer "which month" with a clock, and
until now that clock was whatever the database session happened to be set to. The
same code therefore put an invoice issued at 23:30 UTC on the 31st into January
on one deployment and December on another, and no workspace could tell which it
would get.

Established products answer this with a setting on the account rather than with
the server's default: Stripe's financial reports generate in the account's time
zone (with UTC selectable per session, and its own documentation warns that
mixing the two loses transactions at the boundary), HubSpot's account time zone
localises analytics, Xero's reports follow the organisation's financial settings,
and Salesforce carries a default zone on the organisation and on each user.

So this adds the workspace's zone. **Asia/Kolkata for every existing workspace**,
because every workspace this product launches with is an Indian shop and a UTC
default would put each of them five and a half hours out at every month boundary
without saying so. What changes for them: an invoice or a payment in the first
five and a half hours of a UTC month now counts in the local month, which is the
month their own books are kept in.

Revision ID: 0109_workspace_timezone
Revises: 0108_round_robin_covers
"""

from alembic import op
import sqlalchemy as sa

revision = "0109_workspace_timezone"
down_revision = "0108_round_robin_covers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column(
            "timezone",
            sa.String(length=64),
            nullable=False,
            server_default="Asia/Kolkata",
        ),
    )


def downgrade() -> None:
    op.drop_column("tenants", "timezone")
