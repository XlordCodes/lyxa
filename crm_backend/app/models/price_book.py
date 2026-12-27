# app/models/price_book.py
"""
Module: Price Book Item
Context: The prices a workspace sells at, kept where a quote line can read them.

Before this, a quote line's price was a number somebody typed, and the same
service was a different number on the next quote. The book is the workspace's own
list of what it sells and for how much; a line that names a book item takes its
price, its tax rate and its unit from the row rather than from the form.

The item is soft-deleted rather than removed: a quote that was priced from it has
to keep reading as what it was priced at.
"""

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    func,
)
from sqlalchemy.orm import relationship

from app.database import Base


class PriceBookItem(Base):
    """One thing this workspace sells, at one price."""

    __tablename__ = "price_book_items"

    id = Column(Integer, primary_key=True)

    # Security boundary: a price list belongs to one workspace.
    tenant_id = Column(
        Integer,
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    name = Column(String(200), nullable=False)
    #: The workspace's own code for it. Optional, because not every business keeps
    #: one; when it is there, it identifies the item within the workspace.
    sku = Column(String(64), nullable=True)

    unit_price = Column(Numeric(10, 2), nullable=False)
    #: Basis points, like every rate in this product: 18% is 1800.
    tax_rate_bp = Column(Integer, nullable=False, server_default="0")
    unit = Column(String(16), nullable=True)
    hsn_sac = Column(String(8), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # One live item per code per workspace: two rows with one code is one
        # price too many, and which one a line got would be a coin toss.
        Index(
            "uq_price_book_items_tenant_sku",
            "tenant_id",
            "sku",
            unique=True,
            postgresql_where=deleted_at.is_(None) & sku.isnot(None),
        ),
        Index("ix_price_book_items_tenant_name", "tenant_id", "name"),
    )
