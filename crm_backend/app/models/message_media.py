# app/models/message_media.py
"""
Module: Message Media
Context: A file a customer sent into a conversation

One row per file that arrived with a message, and the record of what happened to
it. A message can arrive with a photo, a voice note, a document or a video, and
the provider does not keep any of them: Meta's media id stops working after seven
days and the download URL it hands out stops after five minutes. What is not
fetched on arrival is gone, so the row exists before the bytes do and says which
of four things is true of the file.

- ``pending`` - the message arrived, the fetch has not finished.
- ``stored`` - the bytes are on the volume, and ``storage_key`` names them.
- ``too_large`` - it was bigger than this product keeps, and ``detail`` says so.
- ``failed`` - it could not be retrieved, and ``detail`` says that.

A row whose state is anything other than ``stored`` is still worth having: the
thread can say the customer sent a file and that this workspace does not have it,
which is a different sentence from a message with no file at all.

The wamid is unique per workspace, so a Meta redelivery of the same message
cannot produce a second row or a second copy of the file.
"""

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)

from app.database import Base

#: What a file can be. The four the Cloud API delivers, and nothing else: a
#: sticker is an image, a voice note is audio.
KINDS = ("image", "audio", "video", "document")

STATE_PENDING = "pending"
STATE_STORED = "stored"
STATE_TOO_LARGE = "too_large"
STATE_FAILED = "failed"


class MessageMedia(Base):
    __tablename__ = "message_media"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False, index=True)

    #: The message the file arrived with. Deleting the message deletes the row,
    #: which is why an erasure has to read the keys before it deletes anything.
    message_id = Column(
        Integer,
        ForeignKey("chat_messages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    #: The provider's id for the message. Unique per workspace: a redelivery of
    #: the same message finds this row instead of writing another.
    wamid = Column(String(200), nullable=False)

    #: The provider's id for the file itself. Kept because a fetch that failed
    #: can be tried again while the provider still holds it, and because it is
    #: the only handle on a file this workspace did not keep.
    provider_media_id = Column(String(200), nullable=True)

    kind = Column(String(16), nullable=False)
    mime_type = Column(String(100), nullable=True)
    byte_size = Column(Integer, nullable=True)

    #: The name the customer's file had, for documents. Shown and used only in
    #: the download's Content-Disposition, never as a path.
    filename = Column(String(200), nullable=True)

    #: Where the bytes are, in the media store's own vocabulary. NULL unless the
    #: state is ``stored``.
    storage_key = Column(String(200), nullable=True, unique=True)

    # The server default is declared as well as the Python one: the migration
    # writes it, and a row inserted by anything that is not this model - a
    # migration, a backfill - must not land with no state at all.
    state = Column(String(16), nullable=False, default=STATE_PENDING, server_default=STATE_PENDING)
    #: Why it is not stored, in a sentence a person can act on.
    detail = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("tenant_id", "wamid", name="uq_message_media_tenant_wamid"),
    )
