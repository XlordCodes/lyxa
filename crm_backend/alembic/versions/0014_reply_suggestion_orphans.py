"""a suggested reply can outlive the message it was written for

Revision ID: 0014_reply_suggestion_orphans
Revises: 0013_ai_context_expiry
Create Date: 2026-12-11

reply_suggestions.message_id was NOT NULL with ON DELETE CASCADE, so deleting a
message took its suggestions with it. Erasure is now supposed to keep the row and
blank the text - the row keeps every reference it has, and nothing personal is
left - which the cascade made impossible: there was no row to keep.

Nullifying the column and switching the foreign key to SET NULL is what lets the
row survive. An orphaned suggestion has no message and no text; it exists so the
erasure is a blanking rather than a delete, as asked.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0014_reply_suggestion_orphans"
down_revision: Union[str, Sequence[str], None] = "0013_ai_context_expiry"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("reply_suggestions_message_id_fkey", "reply_suggestions", type_="foreignkey")
    op.alter_column("reply_suggestions", "message_id", existing_type=sa.Integer(), nullable=True)
    op.create_foreign_key(
        "reply_suggestions_message_id_fkey",
        "reply_suggestions",
        "chat_messages",
        ["message_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    # A suggestion with no message cannot satisfy NOT NULL again, so the orphans
    # are removed. They hold no text: that is the whole point of this migration.
    op.execute("DELETE FROM reply_suggestions WHERE message_id IS NULL")
    op.drop_constraint("reply_suggestions_message_id_fkey", "reply_suggestions", type_="foreignkey")
    op.alter_column("reply_suggestions", "message_id", existing_type=sa.Integer(), nullable=False)
    op.create_foreign_key(
        "reply_suggestions_message_id_fkey",
        "reply_suggestions",
        "chat_messages",
        ["message_id"],
        ["id"],
        ondelete="CASCADE",
    )
