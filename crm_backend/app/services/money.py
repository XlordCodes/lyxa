
# app/services/money.py
"""
Module: Money
Context: Which currency a new document carries, and why it is written down.

The rule this replaces was spelled four times in four files, with two different
fallbacks: the invoice took the workspace's currency or USD, the quote took it or
INR, the assistant's tools took it or USD, and a deal took nothing at all. The
two fallbacks only disagreed in the case where the workspace row was missing -
which should not happen, and which is exactly why nobody noticed - but the deal
was the real gap: its value had no currency of its own, so every deal ever
written was read in whatever the workspace's currency happened to be today. A
workspace that changed from dollars to rupees rewrote what last year's pipeline
was worth, and no screen said so.

So: a document carries the workspace's currency at the moment it is written, and
keeps it. That is the same reasoning an invoice already had - the currency is
part of the document, because somebody was quoted a number in it.

One function answers the question for every new document, so there is one place
to change the answer.
"""

from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.tenant import Tenant

#: What a workspace gets when the row that holds its currency cannot be read. The
#: same value the tenants table defaults to, so the two cannot disagree.
DEFAULT_CURRENCY = "INR"


def new_document_currency(db: Session, tenant_id: int) -> str:
    """
    The ISO code a document created now should carry.

    Read from the workspace at this moment and stored on the row by the caller.
    Never read again afterwards: a workspace that changes its currency is changing
    what it charges from now on, not what it charged last year.
    """
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    code = (tenant.currency if tenant is not None else None) or DEFAULT_CURRENCY
    return code.upper()


def is_iso_code(value: str) -> bool:
    """Three letters, which is what every column here holds."""
    return len(value or "") == 3 and (value or "").isalpha()


def invoice_credited(invoice) -> Decimal:
    """
    What has been taken off an invoice by credit notes.

    Reads the relationship when the row has one loaded and an empty list
    otherwise, so a caller holding an invoice from a session that never asked
    for its notes does not get an AttributeError on the way to a total.
    """
    notes = getattr(invoice, "credit_notes", None) or []
    total = Decimal("0")
    for note in notes:
        total += Decimal(str(note.amount))
    return total


def invoice_outstanding(invoice) -> Decimal:
    """
    What the customer still owes: the total, less what was paid, less what was
    credited.

    One rule in one place. It used to be spelled wherever somebody needed it -
    the payment check, the response model - and a credit note had nowhere to
    land in either copy.
    """
    paid = Decimal("0")
    for payment in getattr(invoice, "payments", None) or []:
        paid += Decimal(str(payment.amount))
    return Decimal(str(invoice.total_amount)) - paid - invoice_credited(invoice)


def credits_by_invoice(db, tenant_id: int) -> dict:
    """
    What credit notes have taken off each invoice in a workspace, in one query.

    A reader that totals a page of invoices asks this once rather than per row:
    the same rule as invoice_outstanding, for the places that count in SQL
    instead of in Python.
    """
    from sqlalchemy import func

    from app.models.finance import CreditNote

    rows = (
        db.query(CreditNote.invoice_id, func.sum(CreditNote.amount))
        .filter(CreditNote.tenant_id == tenant_id)
        .group_by(CreditNote.invoice_id)
        .all()
    )
    return {invoice_id: Decimal(str(total or 0)) for invoice_id, total in rows}


def credited_expression(Invoice):
    """
    A correlated subquery: what credit notes have taken off the invoice in the
    outer query. For a query that sums invoices rather than reading them one at
    a time.
    """
    from sqlalchemy import func, select

    from app.models.finance import CreditNote

    return (
        select(func.coalesce(func.sum(CreditNote.amount), 0))
        .where(CreditNote.invoice_id == Invoice.id)
        .correlate(Invoice)
        .scalar_subquery()
    )
