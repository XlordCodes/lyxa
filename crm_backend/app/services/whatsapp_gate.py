# app/services/whatsapp_gate.py
"""
Module: WhatsApp Send Gate
Context: Pod C - Integrations

The questions every WhatsApp send has to answer before the network call: is this
person's consent on record, and is the 24-hour window open. A reply to somebody
who wrote in answers the first one with the window itself - WhatsApp's customer
service window does not need an opt-in - so only a message the workspace starts
(marketing, a template) asks for a recorded yes.

Both live here rather than in one route because two routes now send free-form
messages - the inbox and an invoice's own document - and a rule that exists in
one of them is a rule the other one does not have.
"""

import logging
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.services.consent_service import ConsentRefused, ConsentService

logger = logging.getLogger(__name__)

#: How long after the customer's own last message a free-form reply is allowed.
CUSTOMER_SERVICE_WINDOW = timedelta(hours=24)

WINDOW_CLOSED = (
    "This customer has not messaged in the last 24 hours, so WhatsApp only allows "
    "an approved template until they do. Send a template, or wait for their next message."
)


def require_consent(db: Session, tenant_id: int, to_number: str, purpose: str) -> None:
    """
    Refuse the send without a basis. A refusal, not a warning.

    A number with no contact is a conversation, not a customer: there is nobody
    to have consented, so only an enquiry reply is possible, and that is the
    route's own business to justify. Everything else needs a recorded yes.
    """
    service = ConsentService(db)
    contact = service.find_contact(tenant_id, to_number)
    if contact is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "No customer record for this number, so there is no consent to send under. "
                "Their own message can be answered from the inbox; a new send needs a customer."
            ),
        )
    if not service.allows(tenant_id, contact.id, "whatsapp", purpose):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(ConsentRefused("whatsapp", purpose, contact.id)),
        )


def require_consent_for_free_text(db: Session, tenant_id: int, to_number: str, purpose: str) -> None:
    """
    A reply needs no opt-in. A marketing message does.

    The 24-hour customer service window is WhatsApp's own basis for answering
    somebody who wrote in, and asking for a recorded yes first put a wall in the
    one flow that has to be fast. What still needs consent is a message the
    workspace starts: marketing, however it is typed. Outside the window nothing
    free-form leaves at all, so the window check below covers the rest.
    """
    if purpose == "marketing":
        require_consent(db, tenant_id, to_number, purpose)


def require_open_window(db: Session, tenant_id: int, to_number: str) -> None:
    """
    Refuse a free-form message outside WhatsApp's 24-hour service window.

    Meta enforces this itself and answers with an error the sender cannot act
    on. The workspace already holds the customer's messages, so the answer is
    available before the network call: no inbound message in the last 24 hours
    means only a template can reach them.
    """
    from app.services.chat_service import ChatService

    last_inbound = ChatService(db).last_inbound_at(tenant_id, to_number)
    if last_inbound is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=WINDOW_CLOSED)

    if last_inbound.tzinfo is None:
        last_inbound = last_inbound.replace(tzinfo=timezone.utc)

    if datetime.now(timezone.utc) - last_inbound > CUSTOMER_SERVICE_WINDOW:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=WINDOW_CLOSED)


#: The two answers the provider gives about a number, and the only two worth
#: storing. NULL means nobody has asked yet, which is different from "no".
WHATSAPP_ON = "on"
WHATSAPP_NOT_ON = "not_on"


def record_whatsapp_state(
    db: Session,
    tenant_id: int,
    number: str,
    state: str,
    cause: str = "",
    commit: bool = True,
):
    """
    Note what the provider just told us about this number.

    Called from both directions: an inbound message or an accepted send proves
    the number is on WhatsApp, and Meta's 131026 proves it is not. The fact lives
    on the customer record so the inbox can say "not on WhatsApp" before somebody
    types a message that cannot arrive, rather than only after a send fails.

    A number with no contact is left alone: there is no record to put it on, and
    inventing one to hold a failure would create a customer out of a typo.
    """
    from app.services.audit_service import AuditService
    from app.services.consent_service import ConsentService

    contact = ConsentService(db).find_contact(tenant_id, number)
    if contact is None:
        return None

    previous = contact.whatsapp_state
    contact.whatsapp_state = state
    contact.whatsapp_checked_at = datetime.now(timezone.utc)

    # The row keeps what is true now; the trail keeps how it came to be true.
    # Only a change is an event: every inbound message confirms a number already
    # known to be on WhatsApp, and a row for each of those would bury the two
    # entries that matter under a thousand that say nothing happened.
    if previous != state:
        AuditService(db).log_event(
            actor_id=None,
            entity="Contact",
            entity_id=contact.id,
            action="whatsapp_state_changed",
            changes={"whatsapp_state": {"old": previous, "new": state}},
            meta={"cause": cause} if cause else {},
            tenant_id=tenant_id,
        )

    if commit:
        db.commit()
    return contact


#: Meta's code for a message it could not deliver because the recipient has no
#: WhatsApp account on that number. Everything else it says is about this
#: message; this one is about the person.
NOT_ON_WHATSAPP = 131026


def send_refusal(number: str, error) -> str:
    """
    What to tell the person whose message did not go.

    Meta's text ("(#131026) Message undeliverable") names neither the number nor
    what to do about it, and every route that sends used to have its own answer -
    the inbox had this sentence and the invoice document passed Meta's through.
    One refusal, one sentence. Meta's own text stays in the log for whoever
    debugs it.
    """
    if getattr(error, "code", None) == NOT_ON_WHATSAPP:
        return (
            f"{number} is not on WhatsApp, so nothing was delivered. Check the number, "
            "use a different one, or call them instead."
        )
    return (
        f"WhatsApp would not deliver to {number}. Check the number, use a different "
        "one, or call them instead."
    )


def note_the_number(db: Session, tenant_id: int, number: str, error) -> None:
    """
    Record what the provider said about the number, on the customer record.

    A 131026 is the only refusal that is a fact about the recipient rather than
    about this message: the number has no WhatsApp account. Written here so every
    send that learns it writes it down, and the next dialog can warn instead of
    failing again. Anything else is about the message, and is not recorded as
    anything about the person.
    """
    if getattr(error, "code", None) == NOT_ON_WHATSAPP:
        record_whatsapp_state(
            db,
            tenant_id,
            number,
            WHATSAPP_NOT_ON,
            cause="WhatsApp refused a message to this number with 131026: no WhatsApp account.",
        )


def note_the_number_on(db: Session, tenant_id: int, number: str) -> None:
    """
    An accepted send proves the number is on WhatsApp, so the record says so.

    A warning learned at some past moment is only right about the past. This is
    what makes it right about now: the same sentence the inbound path writes when
    the customer writes in, written when a message the workspace sent was
    accepted.
    """
    record_whatsapp_state(
        db,
        tenant_id,
        number,
        WHATSAPP_ON,
        cause="WhatsApp accepted a message sent to this number.",
    )
