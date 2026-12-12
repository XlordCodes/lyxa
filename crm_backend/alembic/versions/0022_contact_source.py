"""a contact remembers where it came from

Revision ID: 0022_contact_source
Revises: 0021_bulk_message_report
Create Date: 2026-12-12

The audit asks for provenance on every contact: where this record came from.
Without it a workspace cannot answer "who added this customer" or "was this one
imported or typed in", and a later export cannot say either.

Nullable on purpose. Rows that existed before this column genuinely have no
recorded source, and inventing one would be a worse answer than saying nothing.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0022_contact_source"
down_revision: Union[str, Sequence[str], None] = "0021_bulk_message_report"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("contacts", sa.Column("source", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("contacts", "source")
