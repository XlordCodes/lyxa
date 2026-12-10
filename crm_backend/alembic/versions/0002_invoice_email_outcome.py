"""invoice: the outcome of the last email sent for it

Revision ID: 0002_invoice_email_outcome
Revises: 0001_baseline
Create Date: 2026-12-11

A sent invoice email used to leave no trace on the invoice itself. The screen
toasted "Invoice sent to customer" the moment the job was queued, and when the
worker then failed the send, nothing on the row disagreed.

These three columns are what the row needs to tell the truth: what happened,
why, and when. Nullable on purpose and with no backfill, because "never sent"
is a real state and inventing a value for the rows that predate this would be
recording a delivery nobody made.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_invoice_email_outcome"
down_revision: Union[str, Sequence[str], None] = "0001_baseline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("last_email_status", sa.String(), nullable=True))
    op.add_column("invoices", sa.Column("last_email_error", sa.Text(), nullable=True))
    op.add_column(
        "invoices",
        sa.Column("last_emailed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("invoices", "last_emailed_at")
    op.drop_column("invoices", "last_email_error")
    op.drop_column("invoices", "last_email_status")
