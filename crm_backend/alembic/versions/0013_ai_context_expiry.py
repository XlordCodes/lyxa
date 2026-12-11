"""the assistant's conversation context expires; the audit of it does not

Revision ID: 0013_ai_context_expiry
Revises: 0012_message_retention
Create Date: 2026-12-11

One ai_calls row was doing two jobs: the audit of what the system did, and the
memory that lets a follow-up ("and last month?") refer to the question before
it. The audit has to stay - it is how a number in an answer is traced back to
the function that produced it - and the memory is personal data that has no
reason to live forever.

``expires_at`` is when this row's personal part may be cleared: the workspace's
window (default 24 hours) after the last question in that conversation, so a
conversation in active use keeps its context and an idle one does not.

``personal_expired_at`` records that the clearing happened, so the row is honest
about being a husk rather than looking like a question with no text.

``question`` becomes nullable: after expiry there is no question to keep, and an
empty string would be indistinguishable from one.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0013_ai_context_expiry"
down_revision: Union[str, Sequence[str], None] = "0012_message_retention"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column(
            "ai_context_ttl_hours",
            sa.Integer(),
            nullable=False,
            server_default="24",
        ),
    )
    op.create_check_constraint(
        "ck_tenants_ai_context_ttl_positive",
        "tenants",
        "ai_context_ttl_hours >= 1 AND ai_context_ttl_hours <= 8760",
    )

    op.add_column("ai_calls", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "ai_calls", sa.Column("personal_expired_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.alter_column("ai_calls", "question", existing_type=sa.Text(), nullable=True)
    op.create_index("ix_ai_calls_expires_at", "ai_calls", ["expires_at"])


def downgrade() -> None:
    # A row whose question was cleared cannot go back to NOT NULL with its text
    # restored, so the text is filled with an empty string and the row says so
    # through personal_expired_at being kept. Anything else would invent data.
    op.execute("UPDATE ai_calls SET question = '' WHERE question IS NULL")
    op.drop_index("ix_ai_calls_expires_at", table_name="ai_calls")
    op.alter_column("ai_calls", "question", existing_type=sa.Text(), nullable=False)
    op.drop_column("ai_calls", "personal_expired_at")
    op.drop_column("ai_calls", "expires_at")
    op.drop_constraint("ck_tenants_ai_context_ttl_positive", "tenants", type_="check")
    op.drop_column("tenants", "ai_context_ttl_hours")
