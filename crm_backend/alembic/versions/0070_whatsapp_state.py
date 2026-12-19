"""A number is on WhatsApp or it is not, and the record says which

Meta answers 131026 when the recipient has no WhatsApp account on that number.
The send route has turned that into a sentence since #362, but the answer lived
only in that one response: the next person opened the same thread and typed the
same message into the same void. The fact belongs on the customer record, where
the inbox and the send dialog can read it before anybody types.

Two columns rather than one, because "no" and "nobody has asked" are different
answers and only one of them is worth warning about.

Revision ID: 0070_whatsapp_state
Revises: 0069_message_tombstones
"""

import sqlalchemy as sa
from alembic import op

revision = "0070_whatsapp_state"
down_revision = "0069_message_tombstones"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("contacts", sa.Column("whatsapp_state", sa.String(16), nullable=True))
    op.add_column(
        "contacts",
        sa.Column("whatsapp_checked_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("contacts", "whatsapp_checked_at")
    op.drop_column("contacts", "whatsapp_state")
