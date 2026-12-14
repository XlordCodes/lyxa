"""saved replies

Revision ID: 0040_saved_replies
Revises: 0039_conversation_assignment
Create Date: 2026-12-14

Canned answers a workspace writes for itself, inserted into a reply and edited
before it is sent. One table, no versioning, no analytics: a saved reply is text,
and the message that eventually leaves is the message table's business.

Tenant-scoped like every other table: FORCE ROW LEVEL SECURITY with the same
tenant_isolation policy.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0040_saved_replies"
down_revision: Union[str, Sequence[str], None] = "0039_conversation_assignment"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

POLICY_NAME = "tenant_isolation"
BYPASS = "bypass"


def _predicate(column: str) -> str:
    setting = "NULLIF(current_setting('app.current_tenant', true), '')"
    branches = [
        f"{setting} = '{BYPASS}'",
        f"{column} = NULLIF({setting}, '{BYPASS}')::int",
    ]
    return "\n            OR ".join(branches)


def upgrade() -> None:
    op.create_table(
        "saved_replies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Integer(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=80), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_saved_replies_tenant_id", "saved_replies", ["tenant_id"])

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE saved_replies ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE saved_replies FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON saved_replies\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON saved_replies")
    op.execute("ALTER TABLE saved_replies NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE saved_replies DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_saved_replies_tenant_id", table_name="saved_replies")
    op.drop_table("saved_replies")
