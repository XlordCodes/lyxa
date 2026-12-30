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

    The workspace column is ``subject_tenant_id`` rather than ``tenant_id``, and
    that is not a naming quirk. In this codebase ``tenant_id`` means "this row is
    that workspace's data", and the row level security machinery treats every
    table carrying it as data that has to be isolated per workspace. This row
    belongs to no workspace; it is the console's record *about* one. Naming it
    ``tenant_id`` would have demanded a tenant_isolation policy here, and that
    policy would have made the row readable by the very workspace it names.

    What protects it instead is ``console_only``: a policy that admits only the
    session declaring the cross-tenant bypass, which is the console's own
    connection. A workspace request reads no rows here and writes none.
    """

    __tablename__ = "platform_access_log"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    #: The workspace that was opened, or NULL for an action that spans them all.
    subject_tenant_id = Column(
        Integer, ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True
    )
    #: What the owner did: "list", "support_view", "suspend", "reinstate".
    action = Column(String(32), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_platform_access_log_owner_created", "owner_id", "created_at"),
    )


class PlatformSupportSession(Base):
    """
    One owner looking at one workspace, for a little while, for a stated reason.

    Support is the one part of the console that reads a customer's actual data, so
    it is not a permission that stays switched on: the owner types why they are
    opening it, the server sets an expiry, and the row keeps both. A view that is
    still open when the window ends answers nothing - the tab being forgotten is
    the case this exists for.

    Read only by construction: nothing in the console writes through this session,
    and there is no route that acts as the workspace. Same shape as the access log
    for the same reason - ``subject_tenant_id`` and ``console_only``, because the
    row is the console's record about a workspace, not a workspace's data.
    """

    __tablename__ = "platform_support_sessions"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    #: The workspace being looked at. Named for what it is, not for whose data it is.
    subject_tenant_id = Column(
        Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    #: Why the owner opened it. Required, because a reason nobody had to think
    #: about is not a reason.
    reason = Column(String(200), nullable=False)
    opened_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    #: When the window shuts on its own. Set by the server, never by the caller.
    expires_at = Column(DateTime(timezone=True), nullable=False)
    closed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_platform_support_sessions_owner_tenant", "owner_id", "subject_tenant_id"),
    )
