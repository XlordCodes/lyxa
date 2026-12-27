# app/models/mailbox_oauth_state.py
"""
Module: Mailbox OAuth State
Context: The one-use ticket a provider sign-in hands back.

A callback arrives with no session and no header a stranger could not forge, so
the state parameter is the whole security of it: it says which workspace asked,
and it is spent the first time it is presented. A row rather than a signed string,
because "spent" has to be a fact the database holds - a signed value that stays
valid for its lifetime is a value that can be replayed for that lifetime.

Only the hash is stored. The state itself exists in the URL we handed the caller
and nowhere else, so a dump of this table is not a set of live tickets.
"""

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import relationship

from app.database import Base


class MailboxOAuthState(Base):
    """One workspace's pending sign-in, usable once and only before it expires."""

    __tablename__ = "mailbox_oauth_states"

    id = Column(Integer, primary_key=True)

    # Security boundary: the state names one workspace, and the callback reads it as that one.
    tenant_id = Column(
        Integer,
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    provider = Column(String(20), nullable=False)

    # sha256 of the state we handed out, hex. Unique, so two rows can never mean
    # the same ticket and a spent one cannot be duplicated.
    state_hash = Column(String(64), nullable=False, unique=True, index=True)

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
