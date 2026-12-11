"""conversation id on ai_calls

Revision ID: 0010_ai_conversation
Revises: 0009_embeddings
Create Date: 2026-12-11

The assistant panel asked every question in isolation, so a follow-up ("and last
month?", "which of those is biggest?") had nothing to refer back to.

The conversation is not a new table: every question already writes an ai_calls
row with the function it ran and the arguments it ran with, and that row is
exactly what a follow-up needs. One column groups the rows into a conversation,
and the context service reads the last few back. Nullable, because rows written
before this have no conversation, and because a question asked without one is
still an independent question.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0010_ai_conversation"
down_revision: Union[str, Sequence[str], None] = "0009_embeddings"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("ai_calls", sa.Column("conversation_id", sa.String(length=64), nullable=True))
    op.create_index(
        "ix_ai_calls_tenant_conversation",
        "ai_calls",
        ["tenant_id", "conversation_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_ai_calls_tenant_conversation", table_name="ai_calls")
    op.drop_column("ai_calls", "conversation_id")
