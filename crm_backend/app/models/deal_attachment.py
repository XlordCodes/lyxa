# app/models/deal_attachment.py
"""
Module: Deal Attachments
Context: Documents carried with a deal

One row per file attached to a deal. The bytes live in stored_files and are
served by app/services/file_store.py, the same store expense receipts use, so
this product has one file store rather than one per feature.

The link is what this table is for: deleting a deal removes its links, and
deleting a file removes the links that pointed at it. A note about a deal is a
different table with a different rule - it stays with the customer.
"""

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, UniqueConstraint, func

from app.database import Base


class DealAttachment(Base):
    __tablename__ = "deal_attachments"

    id = Column(Integer, primary_key=True)
    #: The index is declared by name below, the same name the migration
    #: created: index=True would spell it ix_deal_attachments_tenant_id and the
    #: migrated database would disagree with the model.
    tenant_id = Column(Integer, nullable=False)
    deal_id = Column(
        Integer, ForeignKey("deals.id", ondelete="CASCADE"), nullable=False
    )
    file_id = Column(
        Integer, ForeignKey("stored_files.id", ondelete="CASCADE"), nullable=False
    )
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        # The same file attached twice to the same deal is one row, not two.
        UniqueConstraint(
            "tenant_id", "deal_id", "file_id", name="uq_deal_attachments_tenant_deal_file"
        ),
        Index("ix_deal_attachments_tenant", "tenant_id"),
        Index("ix_deal_attachments_tenant_deal", "tenant_id", "deal_id"),
    )
