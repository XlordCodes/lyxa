"""A pay link can be called back, and the invoice says which one is live

The link is a signed token rather than a row, so there is nothing to delete when
a business sends one to the wrong address, or to a customer who then asks for it
to be cancelled. A counter on the invoice is what makes that possible: the token
carries the version it was minted at, and the invoice only honours the current
one. Cancelling is a single increment, and every link ever sent for that invoice
stops working at once, which is what "revoke" has to mean.

Zero rather than null, so an invoice that has never had a link cancelled reads
as version zero without a second state to explain.

Revision ID: 0071_pay_link_version
Revises: 0070_whatsapp_state
"""

import sqlalchemy as sa
from alembic import op

revision = "0071_pay_link_version"
down_revision = "0070_whatsapp_state"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "invoices",
        sa.Column("pay_link_version", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("invoices", "pay_link_version")
