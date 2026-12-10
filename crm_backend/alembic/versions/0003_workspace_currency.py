"""workspace currency

Revision ID: 0003_workspace_currency
Revises: 0002_invoice_email_outcome
Create Date: 2026-12-11

A workspace had no currency of its own. Every amount without a code of its
own, which is every deal and every inventory price, was displayed with a
hardcoded dollar sign in the frontend, and an invoice created without a code
was stored as USD by a schema default nobody chose.

This adds the column, backfills every existing workspace to USD, and then
makes it NOT NULL with a server default.

Why USD is the defensible backfill: those amounts were already being shown
with a dollar sign on every screen, and the invoices that do carry their own
code keep it (an invoice's currency is part of the document, not a default).
Backfilling to anything else would relabel stored numbers as money the user
never entered. From here the workspace currency is a real setting, and a
workspace that is not dollar-based sets it once in Settings.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_workspace_currency"
down_revision: Union[str, Sequence[str], None] = "0002_invoice_email_outcome"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add it nullable so the statement works on a populated table.
    op.add_column("tenants", sa.Column("currency", sa.String(length=3), nullable=True))

    # 2. Backfill every existing workspace. USD is what their amounts were
    #    already being displayed in.
    op.execute("UPDATE tenants SET currency = 'USD' WHERE currency IS NULL")

    # 3. No workspace can be left without a currency, and a new one gets a
    #    sensible default instead of an empty string.
    op.alter_column(
        "tenants",
        "currency",
        existing_type=sa.String(length=3),
        nullable=False,
        server_default="USD",
    )


def downgrade() -> None:
    op.drop_column("tenants", "currency")
