"""invoice reminders: the cadence, and the switch that turns it on

Revision ID: 0047_invoice_reminders
Revises: 0046_consent_source
Create Date: 2026-12-16

Chasing an unpaid invoice is the thing a small business does by hand, badly and
only when it remembers. This is the table that lets software do the remembering
and a person keep the decision.

`tenants.dunning_enabled` defaults to false on purpose. Software that starts
emailing a workspace's customers the moment it is deployed is a support incident,
not a feature: a workspace turns this on after it has seen what would go out.
"""

from typing import Sequence, Union

from alembic import op

from app.core.rls import policy_statements

revision: str = "0047_invoice_reminders"
down_revision: Union[str, Sequence[str], None] = "0046_consent_source"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE tenants
            ADD COLUMN IF NOT EXISTS dunning_enabled BOOLEAN NOT NULL DEFAULT false;

        -- One invoice the workspace has decided to stop chasing by hand: a
        -- customer in a payment plan, a disputed bill, somebody whose case is
        -- being handled on the phone. Software must not argue with that.
        ALTER TABLE invoices
            ADD COLUMN IF NOT EXISTS chase_stopped_at TIMESTAMPTZ;

        CREATE TABLE invoice_reminders (
            id SERIAL PRIMARY KEY,
            tenant_id INTEGER NOT NULL,
            invoice_id INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
            contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
            step INTEGER NOT NULL,
            due_on DATE NOT NULL,
            channel VARCHAR(16) NOT NULL DEFAULT 'email',
            status VARCHAR(16) NOT NULL,
            reason TEXT,
            to_email VARCHAR(320),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_invoice_reminders_status
                CHECK (status IN ('sent', 'failed', 'skipped')),
            CONSTRAINT uq_invoice_reminders_invoice_step_due
                UNIQUE (invoice_id, step, due_on)
        );

        CREATE INDEX ix_invoice_reminders_tenant_id ON invoice_reminders (tenant_id);

        CREATE INDEX ix_invoice_reminders_tenant_created
            ON invoice_reminders (tenant_id, created_at);

        ALTER TABLE invoice_reminders ENABLE ROW LEVEL SECURITY;
        ALTER TABLE invoice_reminders FORCE ROW LEVEL SECURITY;
        """
    )
    for statement in policy_statements("invoice_reminders", "tenant_id"):
        op.execute(statement)


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS invoice_reminders;
        ALTER TABLE invoices DROP COLUMN IF EXISTS chase_stopped_at;
        ALTER TABLE tenants DROP COLUMN IF EXISTS dunning_enabled;
        """
    )
