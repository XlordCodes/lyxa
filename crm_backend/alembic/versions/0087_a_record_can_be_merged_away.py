"""a record can be merged away

A contact or a company that turns out to be the same person or firm as another
one does not disappear: it is marked as merged into the record that survives. A
delete would take the history with it - the invoices, the thread, the notes - and
the whole point of a merge is that the history moves to the record a person will
keep looking at.

So two columns on each table: `deleted_at` (the record is no longer a live record;
every list and count has to leave it out) and `merged_into_id` (which record it
became). A soft-deleted row with no pointer is a record somebody removed; a row
with a pointer is a duplicate that was folded in, and the difference is worth
keeping because one is undoable and the other is a decision.

Revision ID: 0087_a_record_can_be_merged_away
Revises: 0086_a_workspace_names_stages
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0087_a_record_can_be_merged_away"
down_revision: Union[str, None] = "0086_a_workspace_names_stages"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for table in ("contacts", "companies"):
        op.add_column(table, sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
        op.add_column(table, sa.Column("merged_into_id", sa.Integer(), nullable=True))
        op.create_foreign_key(
            f"fk_{table}_merged_into",
            table,
            table,
            ["merged_into_id"],
            ["id"],
            ondelete="SET NULL",
        )
        # The lists ask "the live records in this workspace" on every page, so the
        # pair it filters on is the pair that is indexed.
        op.create_index(f"ix_{table}_tenant_deleted", table, ["tenant_id", "deleted_at"])


def downgrade() -> None:
    for table in ("contacts", "companies"):
        op.drop_index(f"ix_{table}_tenant_deleted", table_name=table)
        op.drop_constraint(f"fk_{table}_merged_into", table, type_="foreignkey")
        op.drop_column(table, "merged_into_id")
        op.drop_column(table, "deleted_at")
