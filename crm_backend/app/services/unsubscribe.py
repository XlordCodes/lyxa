# app/services/unsubscribe.py
"""
Module: Unsubscribe
Context: Campaigns and consent

The link that makes "no" work without a person having to ask.

A marketing email carries a link that, when opened, records a revocation in the
consent log. Nothing else changes: the same event the STOP keyword writes is
written here, so every outbound path that already asks the consent question
stops sending, and the workspace can show when and how the person said no.

The token is signed rather than random so it needs no table: it names a
workspace, a contact and a channel, and the signature is what makes it
unforgeable. It carries no personal data beyond two integers, so a forwarded
email does not leak a name.

Two ways in, both required for a link people trust:

- ``GET``  the link a person clicks in an email; answers a small page.
- ``POST`` the one-click form a mailbox provider posts (RFC 8058); answers 200
  with no page, because a provider is not a browser.
"""

import base64
import hashlib
import hmac
import logging
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.crm import Contact
from app.services.consent_service import ConsentService

logger = logging.getLogger(__name__)

CHANNELS = ("email", "whatsapp", "sms")


class UnsubscribeError(Exception):
    """A token that cannot be read, or names something that is not here."""


def _secret() -> bytes:
    # Its own key, derived from the app's secret: rotating the JWT secret also
    # invalidates links, which is the behaviour a workspace that has had a
    # credential leak wants.
    return hashlib.sha256(f"unsubscribe:{settings.JWT_SECRET_KEY}".encode()).digest()


def _sign(payload: str) -> str:
    return hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()[:32]


def make_token(tenant_id: int, contact_id: int, channel: str) -> str:
    """A link token for one person, one workspace, one channel."""
    if channel not in CHANNELS:
        raise UnsubscribeError(f"unknown channel {channel!r}")
    payload = f"{tenant_id}.{contact_id}.{channel}"
    raw = f"{payload}.{_sign(payload)}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def read_token(token: str) -> Tuple[int, int, str]:
    """Verify a token and return what it names, or raise."""
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded.encode()).decode()
        tenant_id, contact_id, channel, signature = raw.split(".")
    except Exception as exc:  # malformed in any of a dozen ways
        raise UnsubscribeError("This unsubscribe link is not valid.") from exc

    payload = f"{tenant_id}.{contact_id}.{channel}"
    if not hmac.compare_digest(signature, _sign(payload)):
        raise UnsubscribeError("This unsubscribe link is not valid.")

    if channel not in CHANNELS:
        raise UnsubscribeError("This unsubscribe link is not valid.")

    try:
        return int(tenant_id), int(contact_id), channel
    except ValueError as exc:
        raise UnsubscribeError("This unsubscribe link is not valid.") from exc


def describe(db: Session, token: str) -> Tuple[Contact, str]:
    """
    Who a token names, without changing anything.

    The GET has to be safe to prefetch: mailbox scanners and link previewers
    fetch every URL in a message, and a link that revokes on load lets a scanner
    unsubscribe somebody who never clicked. So the GET only asks this question
    and shows a button; the revocation happens on the POST the button sends.
    """
    tenant_id, contact_id, channel = read_token(token)
    contact = (
        db.query(Contact)
        .filter(Contact.id == contact_id, Contact.tenant_id == tenant_id)
        .first()
    )
    if contact is None:
        raise UnsubscribeError("This unsubscribe link is not valid.")
    return contact, channel


def unsubscribe(db: Session, token: str, *, source: str = "link") -> dict:
    """
    Record the revocation the token asks for.

    Revocation is workspace-wide on purpose: the consent model already closes
    marketing on every channel when someone says no on one, and an unsubscribe
    that only silenced email would keep the WhatsApp messages coming.
    """
    tenant_id, contact_id, channel = read_token(token)

    contact = (
        db.query(Contact)
        .filter(Contact.id == contact_id, Contact.tenant_id == tenant_id)
        .first()
    )
    if contact is None:
        raise UnsubscribeError("This unsubscribe link is not valid.")

    service = ConsentService(db)
    already = not service.allows(tenant_id, contact_id, channel, "marketing")

    if not already:
        service.revoke_everywhere(
            tenant_id,
            contact_id,
            note=f"unsubscribed from a marketing {source} on {channel}",
        )
        logger.info(
            "Contact %s of workspace %s unsubscribed via %s", contact_id, tenant_id, source
        )

    return {
        "contact": contact.name,
        "channel": channel,
        "already": already,
        # Said plainly on the page: this is the whole promise the link makes.
        "message": (
            "You are unsubscribed. You will not receive marketing messages from this business."
            if not already
            else "You were already unsubscribed."
        ),
    }
