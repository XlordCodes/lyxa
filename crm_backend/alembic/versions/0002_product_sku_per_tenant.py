"""product sku is unique per workspace

Revision ID: 0002_sku_per_tenant
Revises: 0001_baseline
Create Date: 2026-12-11

products.sku was globally unique, so the second workspace to use an obvious SKU
could not create the product at all. Uniqueness belongs to the workspace.
"""

from alembic import op

revision = "0002_sku_per_tenant"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_products_sku", table_name="products")
    op.create_index("ix_products_sku", "products", ["sku"], unique=False)
    op.create_unique_constraint(
        "uq_product_tenant_sku", "products", ["tenant_id", "sku"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_product_tenant_sku", "products", type_="unique")
    op.drop_index("ix_products_sku", table_name="products")
    op.create_index("ix_products_sku", "products", ["sku"], unique=True)
