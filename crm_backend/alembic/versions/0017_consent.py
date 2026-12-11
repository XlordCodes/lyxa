"""a consent record per contact, per channel, per purpose

Revision ID: 0017_consent
Revises: 0016_activity_retention
Create Date: 2026-12-11

Nothing recorded whether a person agreed to be messaged. A loyalty list collected
at a till is consent to the loyalty programme, not to marketing, and the product
had no way to hold that difference or show it later.

Three purposes, each with its own record per contact per channel:

- enquiry   implied by the person messaging in; this is what the reply window is for
- service   implied by a transaction: bills, dispatch notes, delay notices; it ends
            with the transaction
- marketing needs an explicit yes, recorded with the exact words shown

The table is append-only events, not a boolean and not a row that gets
overwritten. The current state is the latest event for a (contact, channel,
purpose); the history is how a tenant answers "what did this person agree to, when,
and what were they shown".

chat_messages gains ``basis`` and ``basis_at``: an inbound message records why we
are allowed to hold it, so the conversation is auditable from its first message.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0017_consent"
down_revision: Union[str, Sequence[str], None] = "0016_activity_retention"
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
        "consent_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("contact_id", sa.Integer(), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("purpose", sa.String(length=16), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("basis", sa.String(length=32), nullable=True),
        sa.Column("wording", sa.Text(), nullable=True),
        sa.Column("actor_id", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["contact_id"], ["contacts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "channel IN ('whatsapp', 'email', 'sms')", name="ck_consent_events_channel"
        ),
        sa.CheckConstraint(
            "purpose IN ('enquiry', 'service', 'marketing')", name="ck_consent_events_purpose"
        ),
        sa.CheckConstraint(
            "action IN ('granted', 'revoked')", name="ck_consent_events_action"
        ),
    )
    op.create_index("ix_consent_events_tenant_id", "consent_events", ["tenant_id"])
    op.create_index(
        "ix_consent_events_lookup",
        "consent_events",
        ["tenant_id", "contact_id", "channel", "purpose", "created_at"],
    )

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE consent_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE consent_events FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON consent_events\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )

    op.add_column("chat_messages", sa.Column("basis", sa.String(length=32), nullable=True))
    op.add_column("chat_messages", sa.Column("basis_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("chat_messages", "basis_at")
    op.drop_column("chat_messages", "basis")
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON consent_events")
    op.execute("ALTER TABLE consent_events NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE consent_events DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_consent_events_lookup", table_name="consent_events")
    op.drop_index("ix_consent_events_tenant_id", table_name="consent_events")
    op.drop_table("consent_events")
