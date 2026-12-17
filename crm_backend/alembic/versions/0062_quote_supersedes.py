"""A quote revision names the quote it replaces

An accepted quote is what the customer agreed to, so it does not change. The
change people need - different terms, a new price - is a new revision, and the
new row has to say which version it came from or the two are only related by a
similar number.

``supersedes_id`` is that link, and it is a foreign key rather than a string so a
deleted original cannot leave a dangling reference: it goes null instead.

Nothing is backfilled. Rows written before this have no predecessor to name, and
inventing one would be a claim about the past that nothing supports.

Revision ID: 0062_quote_supersedes
Revises: 0061_contact_delete
"""

import sqlalchemy as sa
from alembic import op

revision = "0062_quote_supersedes"
down_revision = "0061_contact_delete"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("quotes", sa.Column("supersedes_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_quotes_supersedes_id",
        "quotes",
        "quotes",
        ["supersedes_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_quotes_supersedes_id", "quotes", ["supersedes_id"])


def downgrade() -> None:
    op.drop_index("ix_quotes_supersedes_id", table_name="quotes")
    op.drop_constraint("fk_quotes_supersedes_id", "quotes", type_="foreignkey")
    op.drop_column("quotes", "supersedes_id")
