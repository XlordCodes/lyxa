# app/models/activity.py
"""
Module: Activity Capture
Context: Pod C - AI Access.

One row per thing that was actually said or written to a customer, whatever
channel it came in on: an email, a calendar event, a note someone typed after a
call, a pasted or exported transcript. The chat tables already hold WhatsApp
and SMS in their own shape (``messages`` and ``chat_messages``); this table is
the same idea widened to the channels that carry the rest of the conversation,
so the assistant can answer about a conversation instead of only about a field.

Two deliberate choices, both from the plan:

- Store the message exactly as it arrived. Subject, body and participants are
  what the sender wrote. Anything derived (a summary, a "last activity" date, a
  next step) is computed later from these rows, because a field derived at
  ingest time is a field you cannot re-derive when the rule changes.
- ``external_id`` is unique per workspace. Every ingest path is a webhook or a
  poller, and both re-deliver: the same forwarded email can arrive twice, a
  feed can be re-read. The unique key makes a redelivery a no-op instead of a
  duplicate the assistant then counts twice.

``channel`` is one of email, calendar, note, transcript, whatsapp. ``direction``
is inbound, outbound or internal (a note or an event has no counterparty
direction to speak of). A row may point at a contact, a lead, both or neither;
an email that matches nothing is still worth keeping, and the assistant can
find it by text until someone links it.
"""

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.database import Base

CHANNELS = ("email", "calendar", "note", "transcript", "whatsapp")
DIRECTIONS = ("inbound", "outbound", "internal")


class Activity(Base):
    __tablename__ = "activities"

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, index=True, nullable=False)

    channel = Column(String(32), nullable=False)
    # The migration gives this column a server default; the model has to say the
    # same thing or the two disagree on every fresh database.
    direction = Column(String(16), nullable=False, server_default="inbound")

    # When the conversation happened, not when we captured it. A backfilled
    # mailbox must sort by the day it was sent.
    occurred_at = Column(DateTime(timezone=True), nullable=False)

    subject = Column(String(500), nullable=True)
    body = Column(Text, nullable=False)
    participants = Column(JSONB, nullable=True)

    # Threading is whatever the channel gives us: a mail thread id, an event
    # series, a transcript filename. Not a foreign key to anything.
    thread_key = Column(String(255), nullable=True)

    # The channel's own identifier for this item, so a redelivery is a no-op.
    external_id = Column(String(255), nullable=True)

    contact_id = Column(Integer, ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)
    lead_id = Column(Integer, ForeignKey("leads.id", ondelete="SET NULL"), nullable=True)
    #: The deal this was about, when it was about one. A note written on a deal
    #: belongs to that deal: the contact's record would otherwise carry it and
    #: the next deal on the same customer would read it as its own. SET NULL, so
    #: a deleted deal leaves the note with the customer instead of deleting it.
    deal_id = Column(Integer, ForeignKey("deals.id", ondelete="SET NULL"), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "external_id", name="uq_activities_tenant_external"),
        # "What happened with this customer, most recent first" is the query
        # the assistant and the contact screen both run.
        Index("ix_activities_tenant_occurred", "tenant_id", occurred_at.desc()),
        Index("ix_activities_tenant_contact", "tenant_id", "contact_id"),
        Index("ix_activities_tenant_lead", "tenant_id", "lead_id"),
        Index("ix_activities_tenant_deal", "tenant_id", "deal_id"),
        Index("ix_activities_tenant_channel", "tenant_id", "channel"),
    )
