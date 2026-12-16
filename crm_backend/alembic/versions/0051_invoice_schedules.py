"""recurring invoices: a standing instruction, and every run of it

Revision ID: 0051_invoice_schedules
Revises: 0050_payments_provider
Create Date: 2026-12-16

A schedule is not a template invoice: it holds the current price and the dates it
runs, and each run copies the lines into a real invoice through the issuer. The
run table is what makes "did March go out?" answerable, and its unique key on
(schedule, date) is what makes a retried sweep a no-op instead of a second
invoice for the same month.
"""

from typing import Sequence, Union

from alembic import op

from app.core.rls import policy_statements

revision: str = "0051_invoice_schedules"
down_revision: Union[str, Sequence[str], None] = "0050_payments_provider"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE invoice_schedules (
            id SERIAL PRIMARY KEY,
            tenant_id INTEGER NOT NULL,
            name VARCHAR(200) NOT NULL,
            contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
            frequency VARCHAR(16) NOT NULL,
            interval_count INTEGER NOT NULL DEFAULT 1,
            start_on DATE NOT NULL,
            next_run_on DATE NOT NULL,
            end_on DATE,
            due_in_days INTEGER NOT NULL DEFAULT 15,
            send_email BOOLEAN NOT NULL DEFAULT false,
            status VARCHAR(16) NOT NULL DEFAULT 'active',
            last_error TEXT,
            last_run_at TIMESTAMPTZ,
            last_invoice_id INTEGER REFERENCES invoices(id) ON DELETE SET NULL,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ,
            CONSTRAINT ck_invoice_schedules_frequency
                CHECK (frequency IN ('weekly', 'monthly', 'quarterly', 'yearly')),
            CONSTRAINT ck_invoice_schedules_status
                CHECK (status IN ('active', 'paused', 'ended')),
            CONSTRAINT ck_invoice_schedules_interval CHECK (interval_count >= 1),
            CONSTRAINT ck_invoice_schedules_due_days CHECK (due_in_days >= 0)
        );

        CREATE INDEX ix_invoice_schedules_tenant_id ON invoice_schedules (tenant_id);
        CREATE INDEX ix_invoice_schedules_contact_id ON invoice_schedules (contact_id);
        CREATE INDEX ix_invoice_schedules_next_run_on ON invoice_schedules (next_run_on);
        CREATE INDEX ix_invoice_schedules_status ON invoice_schedules (status);
        CREATE INDEX ix_invoice_schedules_due ON invoice_schedules (status, next_run_on);

        CREATE TABLE invoice_schedule_items (
            id SERIAL PRIMARY KEY,
            schedule_id INTEGER NOT NULL REFERENCES invoice_schedules(id) ON DELETE CASCADE,
            description VARCHAR NOT NULL,
            quantity NUMERIC(12, 3) NOT NULL DEFAULT 1,
            unit_price NUMERIC(10, 2) NOT NULL,
            hsn_sac VARCHAR(8),
            unit VARCHAR(16),
            tax_rate_bp INTEGER NOT NULL DEFAULT 0
        );

        CREATE INDEX ix_invoice_schedule_items_schedule_id ON invoice_schedule_items (schedule_id);

        CREATE TABLE invoice_schedule_runs (
            id SERIAL PRIMARY KEY,
            tenant_id INTEGER NOT NULL,
            schedule_id INTEGER NOT NULL REFERENCES invoice_schedules(id) ON DELETE CASCADE,
            run_on DATE NOT NULL,
            status VARCHAR(16) NOT NULL,
            invoice_id INTEGER REFERENCES invoices(id) ON DELETE SET NULL,
            detail TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_invoice_schedule_runs_schedule_date UNIQUE (schedule_id, run_on),
            CONSTRAINT ck_invoice_schedule_runs_status
                CHECK (status IN ('issued', 'failed', 'skipped'))
        );

        CREATE INDEX ix_invoice_schedule_runs_tenant_id ON invoice_schedule_runs (tenant_id);
        CREATE INDEX ix_invoice_schedule_runs_schedule_id ON invoice_schedule_runs (schedule_id);

        ALTER TABLE invoice_schedules ENABLE ROW LEVEL SECURITY;
        ALTER TABLE invoice_schedules FORCE ROW LEVEL SECURITY;
        ALTER TABLE invoice_schedule_runs ENABLE ROW LEVEL SECURITY;
        ALTER TABLE invoice_schedule_runs FORCE ROW LEVEL SECURITY;
        """
    )
    for table in ("invoice_schedules", "invoice_schedule_runs"):
        for statement in policy_statements(table, "tenant_id"):
            op.execute(statement)


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS invoice_schedule_runs;
        DROP TABLE IF EXISTS invoice_schedule_items;
        DROP TABLE IF EXISTS invoice_schedules;
        """
    )
