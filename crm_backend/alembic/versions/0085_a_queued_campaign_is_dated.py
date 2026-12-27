"""a queued campaign says since when

A campaign is committed as "queued" and then published to the broker. The publish
failure is handled - the rows are taken back and the allowance returned - but a
process that dies between the two has nothing to run, and the campaign sits at
"queued" looking like it is about to send for ever. Nothing in the codebase moves a
row out of "queued" except a worker starting it.

So a queued campaign records when it was queued, in the same commit as the status,
and a reaper stops the ones that have been waiting longer than any queue this
product runs. ``last_error`` is what it says on the campaign screen: a stopped
campaign with no reason is a support ticket.

Existing rows are left alone: there is no honest way to date a queue entry that was
never dated, and the reaper only judges rows it can date.

Revision ID: 0085_a_queued_campaign_is_dated
Revises: 0084_a_reminder_is_claimed_first
"""

from alembic import op
import sqlalchemy as sa

revision = "0085_a_queued_campaign_is_dated"
down_revision = "0084_a_reminder_is_claimed_first"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bulk_jobs", sa.Column("queued_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("bulk_jobs", sa.Column("last_error", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("bulk_jobs", "last_error")
    op.drop_column("bulk_jobs", "queued_at")
