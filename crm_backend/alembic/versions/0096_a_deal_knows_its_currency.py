"""a deal knows its currency

A deal's value had no code of its own, so every deal was read in whatever the
workspace's currency was at the time of reading. A workspace that changed from
dollars to rupees rewrote what last year's pipeline was worth, and no screen said
so. Invoices have carried their own code since they were written, for the same
reason: somebody was quoted a number in it.

The backfill uses each workspace's current currency, which is the only answer
available: it is what those amounts have been displayed in up to now, so it is
what they have meant.

Revision ID: 0096_a_deal_knows_its_currency
Revises: 0095_tags_on_records
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0096_a_deal_knows_its_currency"
down_revision: Union[str, None] = "0095_tags_on_records"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "deals",
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="INR"),
    )
    # What those amounts have been displayed in until now is what they meant.
    op.execute(
        "UPDATE deals SET currency = tenants.currency "
        "FROM tenants WHERE tenants.id = deals.tenant_id"
    )


def downgrade() -> None:
    op.drop_column("deals", "currency")
