"""a retried send does not send twice

Revision ID: 0023_idempotency_keys
Revises: 0022_contact_source
Create Date: 2026-12-12

The audit asks for outbound sends to carry their own idempotency key. A client
that times out waiting for an answer cannot tell whether the message went out,
so it retries - and without a key the customer gets the same message twice.

One row per (workspace, key). The row is reserved before the provider is called,
so a second request with the same key while the first is still running is
refused rather than sent, and the stored response is what a retry gets back.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0023_idempotency_keys"
down_revision: Union[str, Sequence[str], None] = "0022_contact_source"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "idempotency_keys",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("endpoint", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("response", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "key", name="uq_idempotency_keys_tenant_key"),
    )
    op.create_index("ix_idempotency_keys_tenant_id", "idempotency_keys", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_idempotency_keys_tenant_id", table_name="idempotency_keys")
    op.drop_table("idempotency_keys")
