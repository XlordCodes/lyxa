# app/services/portal.py
"""
What a customer sees on their own page.

The rule this is built on: the page shows the customer their own invoices and
what is still owed, and nothing about themselves that the link does not need to
carry. A portal link travels through mailboxes and forwarding, so the page says
the business's name and the customer's invoices - not their email, their phone,
or anything else a stranger holding the link should not learn.

Balances come from the one resolver (app/services/money.py). A credit note
therefore shows up here as a smaller balance without this module knowing what a
credit note is, which is the point of having the rule in one place.
"""

from typing import List, Tuple

from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.finance import Invoice
from app.services.money import invoice_credited, invoice_outstanding
from app.services.portal_link import PortalLinkError, PortalLinkRevoked, read_token

#: A customer's page lists what they still owe and what they have already
#: settled, newest first. Capped: a page nobody can read is not a portal.
MAX_ROWS = 50


def describe(db: Session, token: str) -> Tuple[Contact, List[dict]]:
    """
    The customer a token names, and their invoices, changing nothing.

    Safe to prefetch: link previewers and mail scanners fetch every URL in a
    message, so opening this twice costs the customer nothing and tells nobody
    that it was opened.
    """
    tenant_id, contact_id, version = read_token(token)
    contact = (
        db.query(Contact)
        .filter(Contact.id == contact_id, Contact.tenant_id == tenant_id)
        .first()
    )
    if contact is None:
        raise PortalLinkError("This link is not valid.")
    if version != int(contact.portal_version or 0):
        raise PortalLinkRevoked("This link was cancelled.")

    invoices = (
        db.query(Invoice)
        .filter(Invoice.tenant_id == tenant_id, Invoice.contact_id == contact.id)
        .order_by(Invoice.created_at.desc(), Invoice.id.desc())
        .limit(MAX_ROWS)
        .all()
    )

    rows: List[dict] = []
    for invoice in invoices:
        rows.append(
            {
                "id": invoice.id,
                "number": invoice.invoice_number or invoice.document_number or f"#{invoice.id}",
                "status": invoice.status,
                "currency": invoice.currency,
                "total": invoice.total_amount,
                "paid": sum((p.amount for p in invoice.payments), start=0),
                "credited": invoice_credited(invoice),
                # What is actually owed, from the one place that decides.
                "balance": invoice_outstanding(invoice),
                "cancelled": invoice.cancelled_at is not None,
                "issued_at": invoice.issued_at or invoice.created_at,
                "due_date": invoice.due_date,
            }
        )
    return contact, rows
