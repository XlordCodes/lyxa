"""an invoice reads the book

A quote line can be priced from the workspace's price book; an invoice line could
not, so the same service was priced from the book on the offer and typed by hand
on the document that asks for money. This adds the reference to the invoice line,
SET NULL, so a removed item leaves the line reading as what it was priced at.

Revision ID: 0092_an_invoice_reads_the_book
Revises: 0091_a_workspace_keeps_prices
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0092_an_invoice_reads_the_book"
down_revision: Union[str, None] = "0091_a_workspace_keeps_prices"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("invoice_items", sa.Column("price_book_item_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_invoice_items_price_book_item",
        "invoice_items",
        "price_book_items",
        ["price_book_item_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_invoice_items_price_book_item", "invoice_items", type_="foreignkey")
    op.drop_column("invoice_items", "price_book_item_id")
