# app/models/session.py
"""
A signed-in device.

A token used to be a bearer of authority with nothing behind it: valid until it
expired, and impossible to end from anywhere but the clock. One row per sign-in
gives a person the thing they actually want from a settings screen: the list of
where they are signed in, and a way to end one of them without changing their
password and without ending the others.
"""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import backref, relationship

from app.database import Base


class UserSession(Base):
    __tablename__ = "user_sessions"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, index=True, nullable=False)

    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)

    #: The token's own identifier. Every token minted from now on carries one,
    #: and a token whose row is revoked stops working on its next request.
    jti = Column(String(64), nullable=False, unique=True)

    #: What the person recognises in the list. Never trusted for a decision.
    user_agent = Column(Text, nullable=True)
    #: The address the sign-in came from, as the socket peer saw it.
    ip_address = Column(String(64), nullable=True)

    # server_default as well as the Python default: the migration creates it
    # with one, and a model that does not say so reads as drift.
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
    )
    last_seen_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)

    # passive_deletes hands the delete to the database's ON DELETE CASCADE
    # instead of letting SQLAlchemy null the child rows first, which it does by
    # default and which fails on a NOT NULL foreign key: that is why removing a
    # teammate who had ever signed in answered 500 while the row stayed put.
    user = relationship(
        "User",
        backref=backref("sessions", cascade="all, delete-orphan", passive_deletes=True),
    )

    __table_args__ = (
        Index("ix_user_sessions_user_active", "user_id", "revoked_at"),
    )
