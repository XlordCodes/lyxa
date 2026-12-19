# app/models/message_tombstone.py
"""
Module: Message Tombstones
Context: A message that was deleted stays deleted

Deleting a message removes the row, and the row was the only thing that said the
provider's message id had already been handled. So a redelivery of that id - and
Meta redelivers anything it did not get a 200 for - found nothing, stored the
message again, and, for a message with a file, fetched and kept a second copy.

The tombstone is the memory that outlives the row: this workspace has already
dealt with this message id, and it was deleted on purpose. A redelivery is
acknowledged and stored nowhere.

It is written by both doors a message can leave through - the delete route and an
erasure - because they are the same promise to the person who asked.
"""

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)

from app.database import Base


class MessageTombstone(Base):
    __tablename__ = "message_tombstones"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False, index=True)

    #: The provider's id for the message that was deleted.
    wamid = Column(String(200), nullable=False)
    #: What it was, so the record says what was thrown away.
    message_type = Column(String(16), nullable=True)

    deleted_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    #: Who asked, when a person did. An erasure has an actor too; a retention
    #: sweep has none.
    deleted_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    #: One wamid per workspace, and the workspace is part of the key on purpose.
    #:
    #: A wamid is scoped to the business account that received it, so the same
    #: string in two workspaces is two different messages that happen to share a
    #: name. Keying on the wamid alone would let one workspace's delete silence
    #: another workspace's delivery - a stranger's message dropped because
    #: somebody else deleted theirs. Every lookup here is tenant-scoped for the
    #: same reason, and the row level security policy enforces it again in the
    #: database.
    __table_args__ = (
        UniqueConstraint("tenant_id", "wamid", name="uq_message_tombstones_tenant_wamid"),
    )
