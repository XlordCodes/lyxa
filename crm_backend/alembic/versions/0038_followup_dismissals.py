"""dismissals for the follow-up queue

Revision ID: 0038_followup_dismissals
Revises: 0037_sender_identity
Create Date: 2026-12-14

The queue is computed from the inbox, so dismissing a row cannot delete
anything: it records that a person has seen this row and does not want it back
for a while. One row per (workspace, list, thread), with an expiry, and the
conversation, invoice and messages behind it are untouched.

Tenant-scoped like every other table: FORCE ROW LEVEL SECURITY with the same
tenant_isolation policy.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0038_followup_dismissals"
down_revision: Union[str, Sequence[str], None] = "0037_sender_identity"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

POLICY_NAME = "tenant_isolation"
BYPASS = "bypass"


def _predicate(column: str, nullable: bool = False) -> str:
    setting = "NULLIF(current_setting('app.current_tenant', true), '')"
    branches = [f"{setting} = '{BYPASS}'"]
    if nullable:
        branches.append(f"{column} IS NULL")
    branches.append(f"{column} = NULLIF({setting}, '{BYPASS}')::int")
    return "\n            OR ".join(branches)


def upgrade() -> None:
    op.create_table(
        "followup_dismissals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column(
            "conversation_id",
            sa.Integer(),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("dismissed_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dismissed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", "kind", "conversation_id", name="uq_followup_dismissal_row"),
    )
    op.create_index("ix_followup_dismissals_tenant_id", "followup_dismissals", ["tenant_id"])
    op.create_index("ix_followup_dismissals_conversation_id", "followup_dismissals", ["conversation_id"])

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE followup_dismissals ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE followup_dismissals FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON followup_dismissals\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON followup_dismissals")
    op.execute("ALTER TABLE followup_dismissals NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE followup_dismissals DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_followup_dismissals_conversation_id", table_name="followup_dismissals")
    op.drop_index("ix_followup_dismissals_tenant_id", table_name="followup_dismissals")
    op.drop_table("followup_dismissals")
