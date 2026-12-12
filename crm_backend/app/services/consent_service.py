# app/services/consent_service.py
"""
Who agreed to what, on which channel, and why we think so.

The rule this enforces is the one that decides whether a workspace may message a
person at all:

- ``enquiry``   the person wrote in. Replying to that message is allowed, and the
                window for it is the 24-hour reply window, not a consent record.
- ``service``   a transaction happened: bills, dispatch notes, delay notices.
- ``marketing`` an explicit yes, recorded with the words the person was shown.
                Nothing else grants it, and a revocation on any channel closes it
                on every channel.

``allows`` is the single question every outbound path asks. It answers from the
events, never from a boolean on the contact.
"""

import logging
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.chat import ChatMessage, Conversation
from app.models.consent import (
    BASIS_EXPLICIT,
    BASIS_INBOUND,
    BASIS_TRANSACTION,
    CHANNELS,
    GRANTED,
    PURPOSES,
    REVOKED,
    ConsentEvent,
)
from app.models.crm import Contact

logger = logging.getLogger(__name__)

# What people type when they want out. Matched on the whole message, lowercased
# and stripped of punctuation, so "STOP." and "stop" are the same thing and
# "please stop sending me the newsletter" is not silently treated as one (it is
# a request a human should read).
STOP_WORDS = {
    "stop",
    "stop all",
    "unsubscribe",
    "opt out",
    "optout",
    "cancel",
    "remove me",
}

MARKETING = "marketing"


class ConsentRefused(Exception):
    """The workspace has no basis for this message on this channel."""

    def __init__(self, channel: str, purpose: str, contact_id: Optional[int] = None):
        self.channel = channel
        self.purpose = purpose
        self.contact_id = contact_id
        super().__init__(
            f"No {purpose} consent on {channel} for this customer. "
            "Record it before sending, or send a message they asked for."
        )


def is_stop_message(text: Optional[str]) -> bool:
    """Whether an inbound message is someone asking to be left alone."""
    if not text:
        return False
    cleaned = " ".join(text.strip().lower().replace(".", "").replace("!", "").split())
    return cleaned in STOP_WORDS


class ConsentService:
    def __init__(self, db: Session):
        self.db = db

    # --- reads ---------------------------------------------------------

    def current(self, tenant_id: int, contact_id: int, channel: str, purpose: str) -> Optional[ConsentEvent]:
        """The newest event for this contact, channel and purpose."""
        return (
            self.db.query(ConsentEvent)
            .filter(
                ConsentEvent.tenant_id == tenant_id,
                ConsentEvent.contact_id == contact_id,
                ConsentEvent.channel == channel,
                ConsentEvent.purpose == purpose,
            )
            .order_by(ConsentEvent.created_at.desc(), ConsentEvent.id.desc())
            .first()
        )

    def status(self, tenant_id: int, contact_id: int, channel: str, purpose: str) -> str:
        """'granted', 'revoked' or 'none'."""
        event = self.current(tenant_id, contact_id, channel, purpose)
        if event is None:
            return "none"
        return event.action

    def allows(self, tenant_id: int, contact_id: Optional[int], channel: str, purpose: str) -> bool:
        """
        May this workspace send this kind of message to this person on this channel?

        A marketing revocation on any channel closes marketing everywhere: a
        person who said stop on WhatsApp has said stop, and moving channel is not
        a fresh start. Enquiry and service are per channel, because they are
        tied to a message or a transaction on that channel.
        """
        if purpose == MARKETING:
            revoked = (
                self.db.query(ConsentEvent)
                .filter(
                    ConsentEvent.tenant_id == tenant_id,
                    ConsentEvent.contact_id == contact_id,
                    ConsentEvent.purpose == MARKETING,
                    ConsentEvent.action == REVOKED,
                )
                .first()
            )
            if revoked is not None and not self._regranted_after(tenant_id, contact_id, revoked):
                return False

        if contact_id is None:
            return False
        return self.status(tenant_id, contact_id, channel, purpose) == GRANTED

    def _regranted_after(self, tenant_id: int, contact_id: int, revoked: ConsentEvent) -> bool:
        """A later explicit yes on the same channel reopens marketing."""
        later = (
            self.db.query(ConsentEvent)
            .filter(
                ConsentEvent.tenant_id == tenant_id,
                ConsentEvent.contact_id == contact_id,
                ConsentEvent.purpose == MARKETING,
                ConsentEvent.action == GRANTED,
                ConsentEvent.created_at >= revoked.created_at,
                ConsentEvent.id != revoked.id,
            )
            .first()
        )
        return later is not None

    def summary(self, tenant_id: int, contact_id: int) -> dict:
        """Every purpose on every channel, for the screen that shows it."""
        out = {}
        for channel in CHANNELS:
            out[channel] = {}
            for purpose in PURPOSES:
                event = self.current(tenant_id, contact_id, channel, purpose)
                out[channel][purpose] = {
                    "status": event.action if event else "none",
                    "basis": event.basis if event else None,
                    "wording": event.wording if event else None,
                    "at": event.created_at.isoformat() if event and event.created_at else None,
                    "actor_id": event.actor_id if event else None,
                }
        return out

    def find_contact(self, tenant_id: int, number: str) -> Optional[Contact]:
        """The contact behind a phone number, if this workspace has one."""
        from app.core.phones import normalise_phone

        normalised = normalise_phone(number) if number else None
        if not normalised:
            return None
        # Contacts created before phone normalisation hold whatever was typed,
        # so both spellings are looked for: the normalised one and the raw one.
        return (
            self.db.query(Contact)
            .filter(
                Contact.tenant_id == tenant_id,
                Contact.phone.in_({normalised, number}),
            )
            .first()
        )

    def find_contact_by_email(self, tenant_id: int, address: str) -> Optional[Contact]:
        """The contact behind an email address, if this workspace has one."""
        if not address:
            return None
        return (
            self.db.query(Contact)
            .filter(
                Contact.tenant_id == tenant_id,
                func.lower(Contact.email) == str(address).strip().lower(),
            )
            .first()
        )

    # --- writes --------------------------------------------------------

    def record(
        self,
        tenant_id: int,
        contact_id: int,
        channel: str,
        purpose: str,
        action: str,
        *,
        basis: Optional[str] = None,
        wording: Optional[str] = None,
        actor_id: Optional[int] = None,
        note: Optional[str] = None,
        commit: bool = True,
    ) -> ConsentEvent:
        """Append one grant or revocation."""
        if channel not in CHANNELS:
            raise ValueError(f"unknown channel {channel!r}")
        if purpose not in PURPOSES:
            raise ValueError(f"unknown purpose {purpose!r}")
        if action not in (GRANTED, REVOKED):
            raise ValueError(f"unknown action {action!r}")
        if action == GRANTED and purpose == MARKETING and not wording:
            # An explicit yes is only explicit if we can show what was asked.
            raise ValueError("a marketing grant must record the wording the person agreed to")

        event = ConsentEvent(
            tenant_id=tenant_id,
            contact_id=contact_id,
            channel=channel,
            purpose=purpose,
            action=action,
            basis=basis,
            wording=wording,
            actor_id=actor_id,
            note=note,
        )
        self.db.add(event)
        if commit:
            self.db.commit()
            self.db.refresh(event)
        return event

    def record_inbound_enquiry(self, tenant_id: int, number: str, message: ChatMessage) -> None:
        """
        An inbound message is a basis for holding the message and replying to it.

        Recorded on the message itself (``basis``), because that is the thing it
        justifies. A contact gets an enquiry consent only if the workspace already
        has one for that number: an inbound message does not create a contact.
        """
        message.basis = BASIS_INBOUND
        message.basis_at = func.now()
        contact = self.find_contact(tenant_id, number)
        if contact is not None:
            self.record(
                tenant_id,
                contact.id,
                "whatsapp",
                "enquiry",
                GRANTED,
                basis=BASIS_INBOUND,
                note="inbound WhatsApp message",
                commit=False,
            )

    def revoke_everywhere(self, tenant_id: int, contact_id: int, *, note: str, actor_id: Optional[int] = None) -> int:
        """
        Someone said stop. Marketing closes on every channel, at once.

        Every channel gets its own revocation row so the record shows what was
        closed and why, rather than one row that a later reader has to interpret.
        """
        written = 0
        for channel in CHANNELS:
            if self.status(tenant_id, contact_id, channel, MARKETING) == REVOKED:
                continue
            self.record(
                tenant_id,
                contact_id,
                channel,
                MARKETING,
                REVOKED,
                note=note,
                actor_id=actor_id,
                commit=False,
            )
            written += 1
        self.db.commit()
        logger.info(f"Marketing consent revoked on {written} channel(s) for contact {contact_id}")
        return written
