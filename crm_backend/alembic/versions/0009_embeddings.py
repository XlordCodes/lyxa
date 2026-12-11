"""one embeddings table for every channel

Revision ID: 0009_embeddings
Revises: 0008_ingest_keys
Create Date: 2026-12-11

message_embeddings was keyed to chat_messages by foreign key, so it could only
hold WhatsApp. Capture now stores email, calendar, notes and transcripts too, and
a question about a conversation has to search all of them in one pass.

This creates ``embeddings`` keyed by (tenant_id, source_type, source_id), copies
the existing chat vectors into it as source_type 'chat_message', and drops the
old table. The copy is the reason this is a migration and not a fresh start: the
vectors cost money and there is no reason to pay for them twice.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision: str = "0009_embeddings"
down_revision: Union[str, Sequence[str], None] = "0008_ingest_keys"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

POLICY_NAME = "tenant_isolation"
BYPASS = "bypass"
DIMENSIONS = 1536


def _predicate(column: str) -> str:
    setting = "NULLIF(current_setting('app.current_tenant', true), '')"
    branches = [f"{setting} = '{BYPASS}'"]
    branches.append(f"{column} = NULLIF({setting}, '{BYPASS}')::int")
    return "\n            OR ".join(branches)


def upgrade() -> None:
    op.create_table(
        "embeddings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=False),
        sa.Column("dims", sa.Integer(), nullable=False),
        sa.Column("embedding", Vector(DIMENSIONS), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "source_type", "source_id", name="uq_embeddings_source"),
    )
    op.create_index("ix_embeddings_id", "embeddings", ["id"])
    op.create_index("ix_embeddings_tenant_id", "embeddings", ["tenant_id"])
    op.create_index("ix_embeddings_tenant_source", "embeddings", ["tenant_id", "source_type"])

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE embeddings ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE embeddings FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON embeddings\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )

    # Keep the vectors that were already paid for.
    op.execute(
        """
        INSERT INTO embeddings (tenant_id, source_type, source_id, model, dims, embedding, created_at, updated_at)
        SELECT tenant_id, 'chat_message', message_id, 'text-embedding-3-small', 1536,
               embedding, COALESCE(created_at, now()), now()
        FROM message_embeddings
        WHERE embedding IS NOT NULL
        """
    )
    op.drop_table("message_embeddings")


def downgrade() -> None:
    op.create_table(
        "message_embeddings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("message_id", sa.Integer(), nullable=False),
        sa.Column("embedding", Vector(DIMENSIONS), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["message_id"], ["chat_messages.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("message_id"),
    )
    op.create_index("ix_message_embeddings_id", "message_embeddings", ["id"])
    op.create_index("ix_message_embeddings_tenant_id", "message_embeddings", ["tenant_id"])
    op.create_index("ix_message_embeddings_message_id", "message_embeddings", ["message_id"])
    op.execute(
        """
        INSERT INTO message_embeddings (tenant_id, message_id, embedding, created_at)
        SELECT tenant_id, source_id, embedding, created_at
        FROM embeddings WHERE source_type = 'chat_message'
        """
    )
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON embeddings")
    op.execute("ALTER TABLE embeddings NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE embeddings DISABLE ROW LEVEL SECURITY")
    op.execute("DROP INDEX IF EXISTS ix_embeddings_tenant_source")
    op.execute("DROP INDEX IF EXISTS ix_embeddings_tenant_id")
    op.execute("DROP INDEX IF EXISTS ix_embeddings_id")
    op.drop_table("embeddings")
