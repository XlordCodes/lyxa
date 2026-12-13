# app/models/password_reset.py
"""
The stored half of a password reset.

Only the SHA-256 of the token is kept. The token itself exists in the email and
in the request that uses it, and nowhere else: a database read cannot hand
somebody a working reset link.
"""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, func

from app.database import Base


class PasswordReset(Base):
    __tablename__ = "password_resets"

    # No separate index on id: the primary key already has one, and an extra
    # index is a second structure to keep in step for no gain.
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    # SHA-256 hex of the token that was mailed.
    token_hash = Column(String(64), unique=True, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    requested_ip = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
