"""ai call record

Revision ID: 0006_ai_calls
Revises: 0005_lead_contact
Create Date: 2026-12-11

The assistant answers from the workspace's own records, so every answer has to
be traceable: which question was asked, which function ran, with what
arguments, and how many rows came back. Without this table the only record of a
number the assistant gave was the sentence it wrote.

What is deliberately not stored: the rows themselves, and the model's full
response. The record is for tracing a claim, not a second copy of the
workspace's data or a transcript that would then need its own retention rule.

Tenant-scoped like every other table: FORCE ROW LEVEL SECURITY with the same
tenant_isolation policy, so a workspace's questions are invisible to another
workspace even if a query forgets the filter. The table is added to the static
list in 0001 for the reason the test there gives: that list is what proves a
new tenant table ships with a policy.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0006_ai_calls"
down_revision: Union[str, Sequence[str], None] = "0005_lead_contact"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

POLICY_NAME = "tenant_isolation"
BYPASS = "bypass"


def _predicate(column: str) -> str:
    setting = "NULLIF(current_setting('app.current_tenant', true), '')"
    branches = [f"{setting} = '{BYPASS}'"]
    branches.append(f"{column} = NULLIF({setting}, '{BYPASS}')::int")
    return "\n            OR ".join(branches)


def upgrade() -> None:
    op.create_table(
        "ai_calls",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("function_name", sa.String(length=64), nullable=True),
        sa.Column("arguments", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=True),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_calls_id", "ai_calls", ["id"])
    op.create_index("ix_ai_calls_tenant_id", "ai_calls", ["tenant_id"])
    op.create_index("ix_ai_calls_user_id", "ai_calls", ["user_id"])
    # "What did this workspace ask recently" is the only list query the table
    # needs, and it is always tenant first.
    op.create_index("ix_ai_calls_tenant_created", "ai_calls", ["tenant_id", "created_at"])

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE ai_calls ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_calls FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON ai_calls\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON ai_calls")
    op.execute("ALTER TABLE ai_calls NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_calls DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_ai_calls_tenant_created", table_name="ai_calls")
    op.drop_index("ix_ai_calls_user_id", table_name="ai_calls")
    op.drop_index("ix_ai_calls_tenant_id", table_name="ai_calls")
    op.drop_index("ix_ai_calls_id", table_name="ai_calls")
    op.drop_table("ai_calls")
