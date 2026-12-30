# app/models/platform.py
"""
The console's own door: who may look across workspaces.

Deliberately not a workspace role. A role lives inside one workspace and is
granted by that workspace's admin; the owner flag has to be outside all of them,
or a customer's admin could grant themselves a view of every other customer. It
is a row in ``platform_owners`` naming a user, and there is no route that creates
one - a row is written by an operator with database access, which is the point.

The table carries no tenant column and no RLS policy, like ``tenants`` itself: it
exists before any workspace does and is not any workspace's data.
"""

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, func

from app.database import Base


class PlatformOwner(Base):
    """One person who may use the platform console."""

    __tablename__ = "platform_owners"

    id = Column(Integer, primary_key=True)
    #: The user this flag belongs to. One person, one row.
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    #: Why this person has it, in words, because "who is this?" gets asked later.
    note = Column(String(200), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
