"""A new workspace starts in rupees

The column defaulted to USD, so a workspace created without a currency could not
issue an invoice at all: issuing is rupees only, and the first attempt was
refused with a sentence telling the person to change the currency first. Signup
also ignored a currency in its own body, which made the same workspace out of a
signup that had asked for INR.

The default is now INR. Existing rows are not touched: a workspace already on
USD has amounts stored in dollars, and rewriting the code under them would
change what the numbers mean.

Revision ID: 0059_currency_inr
Revises: 0058_offboarding
"""

import sqlalchemy as sa
from alembic import op

revision = "0059_currency_inr"
down_revision = "0058_offboarding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "tenants",
        "currency",
        existing_type=sa.String(length=3),
        existing_nullable=False,
        server_default="INR",
    )


def downgrade() -> None:
    op.alter_column(
        "tenants",
        "currency",
        existing_type=sa.String(length=3),
        existing_nullable=False,
        server_default="USD",
    )
