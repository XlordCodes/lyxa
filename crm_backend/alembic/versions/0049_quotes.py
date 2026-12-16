"""quotes: a price offered, with a date it stops being one

Revision ID: 0049_quotes
Revises: 0048_companies
Create Date: 2026-12-16

A quote expires and can be declined, which a draft invoice cannot say. Keeping it
as its own record is what makes "what did we quote them in March" answerable
without guessing which drafts were real.

The line table copies the invoice line shape on purpose: a conversion has to
produce an invoice whose lines are the quote's lines, so the two cannot drift.
"""

from typing import Sequence, Union

from alembic import op

from app.core.rls import policy_statements

revision: str = "0049_quotes"
down_revision: Union[str, Sequence[str], None] = "0048_companies"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE quotes (
            id SERIAL PRIMARY KEY,
            tenant_id INTEGER NOT NULL,
            number VARCHAR(24),
            company_id INTEGER REFERENCES companies(id) ON DELETE SET NULL,
            contact_id INTEGER REFERENCES contacts(id) ON DELETE SET NULL,
            status VARCHAR(16) NOT NULL DEFAULT 'draft',
            valid_until DATE,
            currency VARCHAR(3) NOT NULL DEFAULT 'INR',
            subtotal NUMERIC(12, 2) NOT NULL DEFAULT 0,
            tax_total NUMERIC(12, 2) NOT NULL DEFAULT 0,
            total_amount NUMERIC(12, 2) NOT NULL DEFAULT 0,
            notes TEXT,
            invoice_id INTEGER REFERENCES invoices(id) ON DELETE SET NULL,
            accepted_at TIMESTAMPTZ,
            declined_at TIMESTAMPTZ,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ,
            CONSTRAINT ck_quotes_status
                CHECK (status IN ('draft', 'sent', 'accepted', 'declined', 'expired'))
        );

        CREATE UNIQUE INDEX uq_quotes_tenant_number
            ON quotes (tenant_id, number) WHERE number IS NOT NULL;
        CREATE INDEX ix_quotes_tenant_id ON quotes (tenant_id);
        CREATE INDEX ix_quotes_tenant_status ON quotes (tenant_id, status);

        CREATE TABLE quote_items (
            id SERIAL PRIMARY KEY,
            quote_id INTEGER NOT NULL REFERENCES quotes(id) ON DELETE CASCADE,
            description VARCHAR NOT NULL,
            quantity NUMERIC(12, 3) NOT NULL DEFAULT 1,
            unit_price NUMERIC(10, 2) NOT NULL,
            hsn_sac VARCHAR(8),
            unit VARCHAR(16),
            tax_rate_bp INTEGER NOT NULL DEFAULT 0,
            taxable_value NUMERIC(12, 2)
        );

        CREATE INDEX ix_quote_items_quote_id ON quote_items (quote_id);

        ALTER TABLE quotes ENABLE ROW LEVEL SECURITY;
        ALTER TABLE quotes FORCE ROW LEVEL SECURITY;
        """
    )
    for statement in policy_statements("quotes", "tenant_id"):
        op.execute(statement)


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS quote_items;
        DROP TABLE IF EXISTS quotes;
        """
    )
