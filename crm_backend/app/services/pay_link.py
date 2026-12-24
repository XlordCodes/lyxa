# app/services/pay_link.py
"""
The link a customer opens to pay an invoice, and what it is allowed to say.

Why a signed token and not a table of links: a link that lives in a row is a
link that has to be created, expired and cleaned up. The token names a workspace
and an invoice, and its signature is what makes it unforgeable. Rotating the
app's secret invalidates every link, which is what a workspace that has leaked a
credential wants.

Two things this deliberately does not do:

- it carries no personal data. The token is two integers and a signature, so a
  forwarded email leaks nothing a reader did not already have;
- it is scoped to paying, by its own derived key and its own purpose word. An
  unsubscribe token must not be a pay link and a pay link must not be an
  unsubscribe: one is a link a person can be sent in a marketing message, the
  other is a link that shows what somebody owes.
"""

import base64
import hashlib
import hmac
from decimal import Decimal
from typing import Tuple

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.finance import Invoice

PURPOSE = "pay"


class PayLinkError(Exception):
    """A token that cannot be read, or names an invoice that is not here."""


class PayLinkRevoked(PayLinkError):
    """
    A link the business called back.

    Its own error rather than the invalid-link one, because the person holding it
    did nothing wrong and the next step is different: the link was real, the
    business cancelled it, and a new one has to be sent. A page that says "this
    link may have been shortened or edited by your mail client" sends somebody to
    check their email client for a fault that is not there.
    """


def _secret() -> bytes:
    # Its own key, derived from the app's secret, and distinct from the
    # unsubscribe key so neither token can be used as the other.
    return hashlib.sha256(f"pay-link:{settings.JWT_SECRET_KEY}".encode()).digest()


def _sign(payload: str) -> str:
    return hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()[:32]


def make_token(tenant_id: int, invoice_id: int, version: int = 0) -> str:
    """
    A pay link for one invoice in one workspace, at one version of the link.

    The version is what a cancellation increments. A link minted before the
    invoice moved on is refused by read_token's caller, which is how a link that
    is already in somebody's inbox stops working.
    """
    payload = f"{PURPOSE}.{tenant_id}.{invoice_id}.{int(version)}"
    raw = f"{payload}.{_sign(payload)}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def read_token(token: str) -> Tuple[int, int, int]:
    """
    Verify a token and return (tenant_id, invoice_id, version), or raise.

    A token minted before versions existed has no version field. It is read as
    version zero, which is the version a fresh invoice is on - so every link
    already in a customer's inbox keeps working until the business cancels it.
    """
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded.encode()).decode()
        parts = raw.split(".")
    except Exception as exc:  # malformed in any of a dozen ways
        raise PayLinkError("This payment link is not valid.") from exc

    if len(parts) == 4:
        # Minted before versions existed: the signed payload has no version, so
        # the signature has to be checked over exactly what was signed then.
        purpose, tenant_id, invoice_id, signature = parts
        version = "0"
        payload = f"{purpose}.{tenant_id}.{invoice_id}"
    elif len(parts) == 5:
        purpose, tenant_id, invoice_id, version, signature = parts
        payload = f"{purpose}.{tenant_id}.{invoice_id}.{version}"
    else:
        raise PayLinkError("This payment link is not valid.")

    if purpose != PURPOSE:
        raise PayLinkError("This payment link is not valid.")

    if not hmac.compare_digest(signature, _sign(payload)):
        raise PayLinkError("This payment link is not valid.")

    try:
        return int(tenant_id), int(invoice_id), int(version)
    except ValueError as exc:
        raise PayLinkError("This payment link is not valid.") from exc


def paid_amount(invoice: Invoice) -> Decimal:
    """What has been paid against the invoice, summed from its payments."""
    return sum((Decimal(str(payment.amount)) for payment in invoice.payments), start=Decimal("0"))


def amount_due(invoice: Invoice) -> Decimal:
    """What is still owed, never less than zero: an overpayment is not a credit here."""
    due = Decimal(str(invoice.total_amount)) - paid_amount(invoice)
    return due if due > 0 else Decimal("0")


def describe(db: Session, token: str) -> Tuple[Invoice, Decimal]:
    """
    The invoice a token names and what is still owed on it, changing nothing.

    The GET has to be safe to prefetch: link previewers and mail scanners fetch
    every URL in a message. Nothing here writes, so opening the link twice costs
    the customer nothing.
    """
    tenant_id, invoice_id, version = read_token(token)
    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == invoice_id, Invoice.tenant_id == tenant_id)
        .first()
    )
    if invoice is None:
        raise PayLinkError("This payment link is not valid.")
    if version != int(invoice.pay_link_version or 0):
        # A link from an older version is not a broken link: it was real, and
        # the business cancelled it.
        raise PayLinkRevoked("This payment link was cancelled.")
    return invoice, amount_due(invoice)
