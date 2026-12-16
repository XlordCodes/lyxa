# alembic/versions/0057_invoice_issuer_snapshot.py
"""The supplier identity an invoice was issued under, on the invoice

The recipient's name, GSTIN, state and address were already stored on the row,
so a past invoice kept the customer it was for. The supplier's were read live
from the workspace when the document was rendered, which means renaming the
business today would reprint last month's invoices with the new name.

These four columns fix that. Existing rows are backfilled from the workspace as
it stands now - the best available answer, since the identity they were issued
under was never recorded - and every invoice issued from here writes its own.

Revision ID: 0057_invoice_issuer
Revises: 0056_tenant_plan
"""

import sqlalchemy as sa
from alembic import op

revision = "0057_invoice_issuer"
down_revision = "0056_tenant_plan"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("issuer_name", sa.String(length=160), nullable=True))
    op.add_column("invoices", sa.Column("issuer_gstin", sa.String(length=15), nullable=True))
    op.add_column("invoices", sa.Column("issuer_state_code", sa.String(length=2), nullable=True))
    op.add_column("invoices", sa.Column("issuer_address", sa.Text(), nullable=True))

    op.execute(
        """
        UPDATE invoices AS i
        SET issuer_name = COALESCE(t.legal_name, t.name),
            issuer_gstin = t.gstin,
            issuer_state_code = t.state_code,
            issuer_address = NULLIF(
                CONCAT_WS(', ', t.address_line1, t.address_line2, t.city, t.postal_code), ''
            )
        FROM tenants AS t
        WHERE t.id = i.tenant_id
        """
    )


def downgrade() -> None:
    op.drop_column("invoices", "issuer_address")
    op.drop_column("invoices", "issuer_state_code")
    op.drop_column("invoices", "issuer_gstin")
    op.drop_column("invoices", "issuer_name")
