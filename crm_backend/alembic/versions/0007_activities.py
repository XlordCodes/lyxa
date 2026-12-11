"""activity capture

Revision ID: 0007_activities
Revises: 0006_ai_calls
Create Date: 2026-12-11

The assistant can answer about deals, invoices and what is owed because those
are columns. It cannot answer "what did they ask for on the last call" because
nothing stores the call. This table stores what was actually said: email,
calendar events, notes and transcripts, raw, linked to a contact or a lead.

Shape follows the WhatsApp path that already exists (``messages`` and
``chat_messages``): tenant_id on every row, the channel's own identifier unique
so a webhook redelivery does not double-write, the text as it arrived, and a
nullable link to the contact. It does not replace those tables; they keep the
message-per-row chat UI, and this holds the channels that had no home.

Tenant-scoped like every other table: FORCE ROW LEVEL SECURITY with the same
tenant_isolation policy.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0007_activities"
down_revision: Union[str, Sequence[str], None] = "0006_ai_calls"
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
        "activities",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False, server_default="inbound"),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("subject", sa.String(length=500), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("participants", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("thread_key", sa.String(length=255), nullable=True),
        sa.Column("external_id", sa.String(length=255), nullable=True),
        sa.Column("contact_id", sa.Integer(), nullable=True),
        sa.Column("lead_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["contact_id"], ["contacts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "external_id", name="uq_activities_tenant_external"),
    )
    op.create_index("ix_activities_id", "activities", ["id"])
    op.create_index("ix_activities_tenant_id", "activities", ["tenant_id"])
    op.create_index(
        "ix_activities_tenant_occurred",
        "activities",
        ["tenant_id", sa.text("occurred_at DESC")],
    )
    op.create_index("ix_activities_tenant_contact", "activities", ["tenant_id", "contact_id"])
    op.create_index("ix_activities_tenant_lead", "activities", ["tenant_id", "lead_id"])
    op.create_index("ix_activities_tenant_channel", "activities", ["tenant_id", "channel"])

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE activities ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE activities FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON activities\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON activities")
    op.execute("ALTER TABLE activities NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE activities DISABLE ROW LEVEL SECURITY")
    op.execute("DROP INDEX IF EXISTS ix_activities_tenant_channel")
    op.execute("DROP INDEX IF EXISTS ix_activities_tenant_lead")
    op.execute("DROP INDEX IF EXISTS ix_activities_tenant_contact")
    op.execute("DROP INDEX IF EXISTS ix_activities_tenant_occurred")
    op.execute("DROP INDEX IF EXISTS ix_activities_tenant_id")
    op.execute("DROP INDEX IF EXISTS ix_activities_id")
    op.drop_table("activities")
