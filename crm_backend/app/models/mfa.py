# app/models/mfa.py
"""
Recovery codes: the way back in when the phone is gone.

Stored hashed and marked used rather than deleted, so the list can say a code
was spent instead of quietly shrinking.
"""

from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import relationship

from app.database import Base


class MfaRecoveryCode(Base):
    __tablename__ = "mfa_recovery_codes"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)

    #: sha256 of the code, hex. The code itself is shown once and never stored.
    code_hash = Column(String(64), nullable=False, index=True)

    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), default=datetime.utcnow
    )
    used_at = Column(DateTime(timezone=True), nullable=True)

    user = relationship("User", backref="recovery_codes")

    __table_args__ = (Index("ix_mfa_recovery_codes_user_unused", "user_id", "used_at"),)
