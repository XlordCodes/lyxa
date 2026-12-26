"""a reminder is claimed before it is sent

The dunning sweep sent the email and then wrote the row that stops it being sent
again. A sweep that died in between left no row, so the next sweep sent the same
overdue demand a second time - and a customer reading the same demand twice is
worse than a customer who never read it, because the second copy says the system
does not know what it did.

So the row is claimed first: ``claimed_at`` is set before the send and ``sent_at``
after it. A row still claimed with no ``sent_at`` is an interrupted send. Nothing
retries it on its own; the reaper in app/services/dunning.py does, once, after a
window longer than any send takes.

Existing rows are backfilled rather than guessed: a row that says sent gets its
``sent_at`` from ``created_at``, because that is when it was written and the two
were the same moment before this change. Claimed rows cannot exist yet.

Revision ID: 0084_a_reminder_is_claimed_first
Revises: 0083_one_mailbox_one_spelling
"""

from alembic import op
import sqlalchemy as sa

revision = "0084_a_reminder_is_claimed_first"
down_revision = "0083_one_mailbox_one_spelling"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "invoice_reminders", sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "invoice_reminders", sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute(
        "UPDATE invoice_reminders SET sent_at = created_at "
        "WHERE status = 'sent' AND sent_at IS NULL"
    )
    op.drop_constraint("ck_invoice_reminders_status", "invoice_reminders", type_="check")
    op.create_check_constraint(
        "ck_invoice_reminders_status",
        "invoice_reminders",
        "status IN ('claimed', 'sent', 'failed', 'skipped')",
    )


def downgrade() -> None:
    # A row still sitting in claimed has no meaning in the old vocabulary, and the
    # old check constraint cannot hold it. It is a send that was interrupted, so it
    # goes back to being what it was before: a step with no record, which the old
    # code would try again.
    op.execute("DELETE FROM invoice_reminders WHERE status = 'claimed'")
    op.drop_constraint("ck_invoice_reminders_status", "invoice_reminders", type_="check")
    op.create_check_constraint(
        "ck_invoice_reminders_status",
        "invoice_reminders",
        "status IN ('sent', 'failed', 'skipped')",
    )
    op.drop_column("invoice_reminders", "sent_at")
    op.drop_column("invoice_reminders", "claimed_at")
