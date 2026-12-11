"""put the suggestion cascade back

Revision ID: 0015_restore_suggestion_cascade
Revises: 0014_reply_suggestion_orphans
Create Date: 2026-12-11

0014 switched reply_suggestions.message_id from ON DELETE CASCADE to SET NULL so
an erasure could blank a suggestion instead of deleting it. That was the wrong
trade: once the message is gone the customer's thread is gone with it, so a
suggestion with no message and no text serves nothing and only accumulates
orphans.

This restores the cascade. 0014 stays in the history rather than being rewritten
- it ran on real databases - and this revision undoes its effect. The column's
nullability is left exactly as the baseline created it, which is nullable.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0015_restore_suggestion_cascade"
down_revision: Union[str, Sequence[str], None] = "0014_reply_suggestion_orphans"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("reply_suggestions_message_id_fkey", "reply_suggestions", type_="foreignkey")
    op.create_foreign_key(
        "reply_suggestions_message_id_fkey",
        "reply_suggestions",
        "chat_messages",
        ["message_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("reply_suggestions_message_id_fkey", "reply_suggestions", type_="foreignkey")
    op.create_foreign_key(
        "reply_suggestions_message_id_fkey",
        "reply_suggestions",
        "chat_messages",
        ["message_id"],
        ["id"],
        ondelete="SET NULL",
    )
