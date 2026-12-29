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
