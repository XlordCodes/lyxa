# app/models/followup.py
"""
A dismissal is a person's judgement about one row, kept as data.

The queue itself is computed, so there is nothing to delete: dismissing a row
means "do not show me this for a while", not "the customer is gone". The row
therefore carries the kind, the thread and an expiry, and the underlying
conversation, invoice and messages are never touched.
"""
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, UniqueConstraint, func

from app.database import Base


class FollowupDismissal(Base):
    __tablename__ = "followup_dismissals"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)

    # Which list the row was in, and which thread it was about. A dismissal is
    # per list: hiding "needs a reply" says nothing about "owes money".
    kind = Column(String(32), nullable=False)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True)

    dismissed_until = Column(DateTime(timezone=True), nullable=False)
    dismissed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "kind", "conversation_id", name="uq_followup_dismissal_row"),
    )
