"""companies: a firm as a record, and the people at it

Revision ID: 0048_companies
Revises: 0047_invoice_reminders
Create Date: 2026-12-16

The workspace already knew a contact's company as free text inside
`custom_fields`. Two contacts at one firm were two unrelated strings, so nothing
could group by company and a quote had no "bill to" that was not a typed name.

This creates the record, the link, and - in the same migration - turns what is
already typed into rows. A migration that leaves the old strings behind and asks
somebody to re-enter them is a migration nobody runs.
"""

from typing import Sequence, Union

from alembic import op

from app.core.rls import policy_statements
from app.services.company_backfill import BACKFILL_SQL

revision: str = "0048_companies"
down_revision: Union[str, Sequence[str], None] = "0047_invoice_reminders"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE companies (
            id SERIAL PRIMARY KEY,
            tenant_id INTEGER NOT NULL,
            name VARCHAR(200) NOT NULL,
            domain VARCHAR(200),
            website VARCHAR(300),
            notes TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ
        );

        CREATE UNIQUE INDEX uq_companies_tenant_domain
            ON companies (tenant_id, domain) WHERE domain IS NOT NULL;
        CREATE INDEX ix_companies_tenant_id ON companies (tenant_id);
        CREATE INDEX ix_companies_tenant_name ON companies (tenant_id, name);

        CREATE TABLE contact_companies (
            id SERIAL PRIMARY KEY,
            tenant_id INTEGER NOT NULL,
            contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
            company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
            title VARCHAR(120),
            is_primary BOOLEAN NOT NULL DEFAULT false,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_contact_companies_pair UNIQUE (contact_id, company_id)
        );

        CREATE INDEX ix_contact_companies_tenant_id ON contact_companies (tenant_id);
        CREATE INDEX ix_contact_companies_company ON contact_companies (tenant_id, company_id);

        ALTER TABLE companies ENABLE ROW LEVEL SECURITY;
        ALTER TABLE companies FORCE ROW LEVEL SECURITY;
        ALTER TABLE contact_companies ENABLE ROW LEVEL SECURITY;
        ALTER TABLE contact_companies FORCE ROW LEVEL SECURITY;

        """
    )
    # What is already typed becomes a record, from the same statements the test
    # proves: see app/services/company_backfill.py.
    op.execute(BACKFILL_SQL)
    for statement in policy_statements("companies", "tenant_id"):
        op.execute(statement)
    for statement in policy_statements("contact_companies", "tenant_id"):
        op.execute(statement)


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS contact_companies;
        DROP TABLE IF EXISTS companies;
        """
    )
