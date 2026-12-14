# app/models/legal.py
"""
What a person accepted, as a receipt.

One row per document per acceptance. Nothing updates or deletes these: a
trigger on the table refuses both, so the record is the record.
"""

from sqlalchemy import Boolean, BigInteger, Column, DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.sql import text

from app.database import Base


class LegalAcceptance(Base):
    __tablename__ = "legal_acceptances"

    id = Column(BigInteger, primary_key=True)
    tenant_id = Column(Integer, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # terms or privacy
    document = Column(String(16), nullable=False)
    version = Column(String(64), nullable=False)
    # Whether the deployment had published real text at the time. A row that
    # says false is an honest record of a signup before launch, not a gap.
    published = Column(Boolean, nullable=False, server_default=text("false"))
    accepted_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(String(255), nullable=True)

    __table_args__ = (
        Index(
            "ix_legal_acceptances_user",
            "tenant_id",
            "user_id",
            text("accepted_at DESC"),
        ),
    )
