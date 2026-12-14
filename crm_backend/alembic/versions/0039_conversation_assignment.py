"""conversation assignment

Revision ID: 0039_conversation_assignment
Revises: 0038_followup_dismissals
Create Date: 2026-12-14

Who in the workspace is carrying a conversation. Nullable, because an
unassigned thread is a real state the inbox has to show: a workspace with no
members yet, or one where the assignee was removed.
"""
from alembic import op
import sqlalchemy as sa

revision = "0039_conversation_assignment"
down_revision = "0038_followup_dismissals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("assigned_user_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "conversations_assigned_user_id_fkey",
        "conversations",
        "users",
        ["assigned_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_conversations_assigned_user_id", "conversations", ["assigned_user_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_conversations_assigned_user_id", table_name="conversations")
    op.drop_constraint("conversations_assigned_user_id_fkey", "conversations", type_="foreignkey")
    op.drop_column("conversations", "assigned_user_id")
