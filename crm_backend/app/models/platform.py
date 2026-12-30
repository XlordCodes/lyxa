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

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, func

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


class PlatformAccessLog(Base):
    """
    Every time an owner looked at something.

    Reading a customer's data has to be answerable afterwards, so the console
    writes a row before it answers: which owner, which workspace (or none, when
    the action was listing every workspace), what they did, and when. Append-only
    by habit - nothing here is updated or deleted by the console.

    Not tenant-scoped and not RLS-protected, like the owner table: it is the
    console's own record, and a workspace must not be able to read or write it.
    """

    __tablename__ = "platform_access_log"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    #: The workspace that was opened, or NULL for an action that spans them all.
    tenant_id = Column(Integer, ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True)
    #: What the owner did: "list", "support_view", "suspend", "reinstate".
    action = Column(String(32), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_platform_access_log_owner_created", "owner_id", "created_at"),
    )
