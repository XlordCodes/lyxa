"""a ledger entry says what the money is owed to or by

Revision ID: 0035_ledger_account
Revises: 0034_gst_tax_identity
Create Date: 2026-12-13

A credit and a debit of the same amount are not the same fact. Issuing an
invoice credits revenue for the taxable value and credits tax payable for the
tax, and only the second of those is money owed to the government. Without a
column saying which, a GST summary has to guess from the description.

Rows written before this column existed keep NULL. Backfilling them would mean
deciding what each one meant from a description string, and a wrong guess in a
tax report is worse than an empty cell: the summary reads only rows that say
what they are.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0035_ledger_account"
down_revision: Union[str, Sequence[str], None] = "0034_gst_tax_identity"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("ledger_entries", sa.Column("account", sa.String(16), nullable=True))
    # The summary reads one workspace, one account, one period.
    op.create_index(
        "ix_ledger_tenant_account_created",
        "ledger_entries",
        ["tenant_id", "account", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_ledger_tenant_account_created", table_name="ledger_entries")
    op.drop_column("ledger_entries", "account")
