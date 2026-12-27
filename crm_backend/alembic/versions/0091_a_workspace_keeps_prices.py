"""a workspace keeps its prices

A quote line's price was a number somebody typed, so the same service was a
different number on the next quote. This is the workspace's own price list, and a
quote line that names an item takes its price, tax rate and unit from the row.

The item is soft-deleted rather than removed: a quote priced from it has to keep
reading as what it was priced at. quote_items gains the reference, SET NULL, so a
row that somehow disappears leaves the line with the price it was written with
rather than deleting the line.

Revision ID: 0091_a_workspace_keeps_prices
Revises: 0090_a_workspace_defines_fields
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0091_a_workspace_keeps_prices"
down_revision: Union[str, None] = "0090_a_workspace_defines_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

POLICY_NAME = "tenant_isolation"
BYPASS = "bypass"


def _predicate(column: str) -> str:
    setting = "NULLIF(current_setting('app.current_tenant', true), '')"
    branches = [
        f"{setting} = '{BYPASS}'",
        f"{column} = NULLIF({setting}, '{BYPASS}')::int",
    ]
    return "\n            OR ".join(branches)


def upgrade() -> None:
    op.create_table(
        "price_book_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Integer(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("sku", sa.String(length=64), nullable=True),
        sa.Column("unit_price", sa.Numeric(10, 2), nullable=False),
        sa.Column("tax_rate_bp", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unit", sa.String(length=16), nullable=True),
        sa.Column("hsn_sac", sa.String(length=8), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_price_book_items_tenant_id", "price_book_items", ["tenant_id"])
    op.create_index("ix_price_book_items_tenant_name", "price_book_items", ["tenant_id", "name"])
    op.create_index(
        "uq_price_book_items_tenant_sku",
        "price_book_items",
        ["tenant_id", "sku"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL AND sku IS NOT NULL"),
    )

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE price_book_items ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE price_book_items FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON price_book_items\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )

    op.add_column("quote_items", sa.Column("price_book_item_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_quote_items_price_book_item",
        "quote_items",
        "price_book_items",
        ["price_book_item_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_quote_items_price_book_item", "quote_items", type_="foreignkey")
    op.drop_column("quote_items", "price_book_item_id")
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON price_book_items")
    op.execute("ALTER TABLE price_book_items NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE price_book_items DISABLE ROW LEVEL SECURITY")
    op.drop_index("uq_price_book_items_tenant_sku", table_name="price_book_items")
    op.drop_index("ix_price_book_items_tenant_name", table_name="price_book_items")
    op.drop_index("ix_price_book_items_tenant_id", table_name="price_book_items")
    op.drop_table("price_book_items")
