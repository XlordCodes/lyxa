# app/models/notification.py
"""
Something that happened, for one person to read.

A notification is written when the event has already happened - a campaign that
finished, an email the provider refused - never when a job is queued. It names
one recipient, and the API only ever returns rows for the caller: a colleague in
the same workspace cannot read it, and neither can anyone in another one.
"""

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)

from app.database import Base


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )

    # What kind of thing happened, and the words the screen shows.
    kind = Column(String(48), nullable=False)
    title = Column(String(160), nullable=False)
    body = Column(Text, nullable=True)
    link = Column(String(255), nullable=True)

    read_at = Column(DateTime(timezone=True), nullable=True)

    # A key that makes a repeated event one row: one rejected credential is one
    # notification, however many messages failed on it.
    dedupe_key = Column(String(160), nullable=True)

    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        # One row per person per event, not one row per workspace: a bell that
        # goes to every admin shares the key, and a workspace-wide key meant the
        # second recipient collided with the first and the whole batch rolled back.
        Index(
            "uq_notifications_tenant_user_dedupe",
            "tenant_id",
            "user_id",
            "dedupe_key",
            unique=True,
            postgresql_where=dedupe_key.isnot(None),
        ),
        # The list a person opens, and the unread count the bell polls.
        Index(
            "ix_notifications_recipient",
            "tenant_id",
            "user_id",
            "created_at",
        ),
        Index(
            "ix_notifications_unread",
            "tenant_id",
            "user_id",
            postgresql_where=text("read_at IS NULL"),
        ),
    )
