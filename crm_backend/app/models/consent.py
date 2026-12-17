# app/models/consent.py
"""
Consent, as events rather than a flag.

A boolean on the contact gets overwritten, and the moment it is, the workspace
can no longer show what somebody agreed to. So this table is append-only: every
grant and every revocation is a row, and the current state for a
(contact, channel, purpose) is the newest row for it.

Three purposes, because one consent does not cover another:

- ``enquiry``   implied by the person writing in. It is what the reply window is for.
- ``service``   implied by a transaction: the bill, the dispatch note, the delay notice.
                It ends with the transaction.
- ``marketing`` needs an explicit yes, recorded with the exact words the person saw.

Channels are separate because a person can agree to email and refuse WhatsApp.
"""

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.sql import func

from app.database import Base

CHANNELS = ("whatsapp", "email", "sms")
PURPOSES = ("enquiry", "service", "marketing")

GRANTED = "granted"
REVOKED = "revoked"

#: Where a yes came from, picked in one click when it is recorded. The date is
#: the event's own timestamp, so a grant always reads as "from here, on this day".
SOURCES = ("inbound", "website", "in_person", "import", "other")

BASIS_INBOUND = "implied_inbound"
BASIS_TRANSACTION = "implied_transaction"
BASIS_EXPLICIT = "explicit"


class ConsentEvent(Base):
    """One grant or revocation. Never updated, never deleted by the app."""

    __tablename__ = "consent_events"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    # Never deleted by the app, and not by the database either: the grant is the
    # evidence that we were allowed to message somebody. Removing the contact
    # unlinks it rather than destroying it.
    contact_id = Column(
        Integer, ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True
    )

    channel = Column(String(16), nullable=False)
    purpose = Column(String(16), nullable=False)
    action = Column(String(16), nullable=False)

    # Why we were allowed: implied by the inbound message, implied by a
    # transaction, or an explicit yes.
    basis = Column(String(32), nullable=True)
    # Where the yes came from: they wrote in, the site, the shop, an import,
    # something else. Null on rows written before this existed.
    source = Column(String(32), nullable=True)
    # The exact words the person was shown, on rows that recorded them. Optional
    # now: the source and the date are the evidence, and retyping a sentence was
    # friction nobody kept up with.
    wording = Column(Text, nullable=True)

    # Who recorded it. Null when the system did (an inbound message, a STOP).
    actor_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    note = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(f"channel IN {CHANNELS}", name="ck_consent_events_channel"),
        CheckConstraint(f"purpose IN {PURPOSES}", name="ck_consent_events_purpose"),
        CheckConstraint(f"action IN ('{GRANTED}', '{REVOKED}')", name="ck_consent_events_action"),
        CheckConstraint(
            "source IS NULL OR source IN ('inbound', 'website', 'in_person', 'import', 'other')",
            name="ck_consent_events_source",
        ),
        Index(
            "ix_consent_events_lookup",
            "tenant_id",
            "contact_id",
            "channel",
            "purpose",
            "created_at",
        ),
    )
