# app/services/whatsapp_gate.py
"""
Module: WhatsApp Send Gate
Context: Pod C - Integrations

The two questions every free-form WhatsApp send has to answer before the network
call: is this person's consent on record, and is the 24-hour window open.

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
