"""A quote that was edited after it was sent says so

A quote could not be corrected at all, so a price typed wrong meant a new quote
with a new number and the wrong one stayed in the list forever. Editing is the
fix; this migration adds the two facts the screen needs to be honest about it.

- ``revision`` starts at 1 and goes up on every edit. It is also what a client
  sends back with an edit, so two people editing the same quote cannot silently
  overwrite each other.
- ``last_sent_at`` records when the quote was marked sent. With ``updated_at``
  beside it, "edited after it was sent" is a fact on the row rather than a guess,
  and the list row, the quote screen and anything that prints the quote can say
  it.

A quote already marked sent has no record of when that happened, so the column
stays null for those rows and they do not claim to have been edited.

Revision ID: 0060_quote_revisions
Revises: 0059_currency_inr
"""

import sqlalchemy as sa
from alembic import op

revision = "0060_quote_revisions"
down_revision = "0059_currency_inr"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "quotes",
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "quotes", sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True)
    )
    #: The revision that was last marked sent. Comparing revisions is what makes
    #: "edited after it was sent" a fact rather than a comparison of two clocks:
    #: a server that reports the same timestamp twice, or a database whose now()
    #: is fixed for a transaction, would otherwise hide the edit.
    op.add_column("quotes", sa.Column("sent_revision", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("quotes", "sent_revision")
    op.drop_column("quotes", "last_sent_at")
    op.drop_column("quotes", "revision")
