# app/services/portal_link.py
"""
The customer's own page: a link that shows them what they owe, and nothing else.

Why a signed token and not a row of links: the same reason a pay link is one. A
link that lives in a row has to be created, expired and cleaned up, and the row
is one more thing that can be read by the wrong workspace. A signed token names a
workspace, a customer and a version, and carries nothing else - no email, no
phone, no name. A portal link travels through mailboxes, forwarding and link
previewers, so a token that could be decoded into somebody's details would leak
them the first time it was forwarded.

Its key is derived separately from the pay-link key and the unsubscribe key, so
no one of those tokens can be used as another.

What a token cannot do is be guessed: the payload is signed with HMAC-SHA256 and
the signature is checked before anything is read.
"""

import base64
import hashlib
import hmac
from typing import Tuple

from app.core.config import settings

#: What this token is for. Part of the signed payload, so a token minted for
#: another purpose fails the signature check here rather than being read.
PURPOSE = "portal"


class PortalLinkError(Exception):
    """A token that cannot be read, or names a customer who is not here."""


class PortalLinkRevoked(PortalLinkError):
    """
    A link the business called back.

    Its own error because the person holding it did nothing wrong: the link was
    real, the business cancelled it, and a new one has to be sent. A page that
    says "this link may have been edited by your mail client" sends somebody to
    look for a fault that is not there.
    """


def _secret() -> bytes:
    # Its own key, derived from the app's secret, and distinct from the pay-link
    # and unsubscribe keys so neither token can be used as the other.
    return hashlib.sha256(f"portal-link:{settings.JWT_SECRET_KEY}".encode()).digest()


def _sign(payload: str) -> str:
    return hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()[:32]


def make_token(tenant_id: int, contact_id: int, version: int = 0) -> str:
    """
    A portal link for one customer in one workspace, at one version of the link.

    The version is what a cancellation increments. A link minted before the
    business moved on is refused by read_token's caller, which is how a link
    already sitting in somebody's inbox stops working.
    """
    payload = f"{PURPOSE}.{tenant_id}.{contact_id}.{int(version)}"
    raw = f"{payload}.{_sign(payload)}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def read_token(token: str) -> Tuple[int, int, int]:
    """Verify a token and return (tenant_id, contact_id, version), or raise."""
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded.encode()).decode()
        parts = raw.split(".")
    except Exception as exc:  # malformed in any of a dozen ways
        raise PortalLinkError("This link is not valid.") from exc

    if len(parts) != 5:
        raise PortalLinkError("This link is not valid.")

    purpose, tenant_id, contact_id, version, signature = parts
    if purpose != PURPOSE:
        raise PortalLinkError("This link is not valid.")

    payload = f"{purpose}.{tenant_id}.{contact_id}.{version}"
    if not hmac.compare_digest(signature, _sign(payload)):
        raise PortalLinkError("This link is not valid.")

    try:
        return int(tenant_id), int(contact_id), int(version)
    except ValueError as exc:
        raise PortalLinkError("This link is not valid.") from exc
