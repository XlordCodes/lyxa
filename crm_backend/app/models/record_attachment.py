# app/models/record_attachment.py
"""
Module: Record Attachment
Context: A document filed against a contact or a company.

Deals already carry files through their own link table. A customer is the other
place a document belongs - a signed order, an ID, a GST certificate - and the file
itself is the one `stored_files` already holds, so this is a link and not a second
copy: the same file attached to a contact and to a company is one set of bytes.

One row per (record, file): attaching the same file twice is one link, because two
links would show the document twice and deleting one would leave the other.
"""

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import relationship

from app.database import Base


class RecordAttachment(Base):
    """One file, filed against one contact or one company."""

    __tablename__ = "record_attachments"

    id = Column(Integer, primary_key=True)

    # Security boundary: a link belongs to one workspace.
    tenant_id = Column(
        Integer,
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # "contact" or "company". A closed pair, checked at the route.
    entity = Column(String(16), nullable=False)
    #: The contact's or company's id. Not a foreign key, because one column points
    #: at two tables; the service checks the record exists in this workspace before
    #: it writes the link.
    record_id = Column(Integer, nullable=False)

    file_id = Column(
        Integer, ForeignKey("stored_files.id", ondelete="CASCADE"), nullable=False
    )

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "entity", "record_id", "file_id", name="uq_record_attachment_once"
        ),
        Index("ix_record_attachments_record", "tenant_id", "entity", "record_id"),
    )
