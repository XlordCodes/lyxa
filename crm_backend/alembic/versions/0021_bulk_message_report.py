"""a campaign report that can say what each person actually got

Revision ID: 0021_bulk_message_report
Revises: 0020_segments_campaigns
Create Date: 2026-12-12

The report used to show counts and a list of addresses. Two things were missing
for the question a person actually asks - "what did each of them receive, and
who did not get it":

- ``contact_id`` ties a row to the person, so the report can name them and the
  row survives a later change of address.
- ``rendered`` stores the message as it went out, after personalisation and
  after the unsubscribe footer, so the report shows the words rather than a
  reconstruction of them.

``contact_id`` is ON DELETE SET NULL: deleting a customer must not delete the
record of what was sent.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0021_bulk_message_report"
down_revision: Union[str, Sequence[str], None] = "0020_segments_campaigns"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("bulk_messages", sa.Column("contact_id", sa.Integer(), nullable=True))
    op.add_column("bulk_messages", sa.Column("rendered", sa.Text(), nullable=True))
    op.create_foreign_key(
        "fk_bulk_messages_contact_id",
        "bulk_messages",
        "contacts",
        ["contact_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_bulk_messages_contact_id", "bulk_messages", ["contact_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_bulk_messages_contact_id", table_name="bulk_messages")
    op.drop_constraint("fk_bulk_messages_contact_id", "bulk_messages", type_="foreignkey")
    op.drop_column("bulk_messages", "rendered")
    op.drop_column("bulk_messages", "contact_id")
