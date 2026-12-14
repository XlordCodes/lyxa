# app/models/saved_reply.py
"""
A canned answer a member can drop into a reply and then edit.

The workspace writes these itself, which is the whole point: a canned answer
that the product chose would be the product's voice, not the business's. Nothing
here sends anything; a saved reply is text a person inserts and can change before
it leaves the app.
"""
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text, func

from app.database import Base


class SavedReply(Base):
    __tablename__ = "saved_replies"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(
        Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # A short name for the picker ("Delivery time", "Payment terms"). The body is
    # what the customer reads, so it is plain text and kept as typed.
    title = Column(String(80), nullable=False)
    body = Column(Text, nullable=False)

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
