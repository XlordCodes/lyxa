# app/services/receivables.py
"""
What is owed, to whom, and for how long.

Read-only, and computed from the invoice rows on every call. Nothing is cached:
a cached total is a number that is wrong until somebody remembers to refresh it,
and this is the one screen where a wrong number costs the user credibility with a
customer. If the numbers cannot be made provably right, this returns less rather
than more.

What counts as owed: an invoice this workspace has issued (status issued, sent or
overdue) that is not cancelled, whose payments do not already cover it. The paid
part is summed from the payment rows rather than read from a status column,
because a payment recorded without the status moving is a real thing and the
board must not chase money that has already arrived.

Currency: an amount is only comparable with another amount in the same currency,
so the totals are per currency and a customer with invoices in two currencies
appears once per currency. Summing across currencies would be a number that looks
authoritative and means nothing.
"""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.services.money import credits_by_invoice
from app.models.finance import Invoice, Payment

#: Statuses that mean the document was issued and money is still expected. One
#: definition lives in app/core/invoice_status.py, because the payment path also
#: writes "partial" and a list written here by hand forgot it.
from app.core.invoice_status import OWED_STATUSES  # noqa: E402


def _reference_date(invoice: Invoice) -> Optional[datetime]:
    """The date the age is counted from: when it was due, else when it was made."""
    return invoice.due_date or invoice.issued_at or invoice.created_at


def outstanding_by_invoice(db: Session, tenant_id: int) -> List[Tuple[Invoice, Decimal]]:
    """
    Every invoice with money still on it, and how much.

    One query for the invoices, one aggregate for the payments: no per-invoice
    round trip, and no arithmetic that the database and the code could disagree
    about.
    """
    paid = (
        db.query(
            Payment.invoice_id.label("invoice_id"),
            func.sum(Payment.amount).label("paid"),
        )
        .filter(Payment.tenant_id == tenant_id)
        .group_by(Payment.invoice_id)
        .subquery()
    )
    rows = (
        db.query(Invoice, func.coalesce(paid.c.paid, 0))
        .outerjoin(paid, paid.c.invoice_id == Invoice.id)
        .filter(
            Invoice.tenant_id == tenant_id,
            Invoice.status.in_(OWED_STATUSES),
            Invoice.cancelled_at.is_(None),
        )
        .all()
    )
    # What credit notes have taken off these invoices. Without it a credited
    # invoice sits on the board at its full total, which is money the customer
    # no longer owes.
    credited = credits_by_invoice(db, tenant_id)
    owed: List[Tuple[Invoice, Decimal]] = []
    for invoice, paid_amount in rows:
        remaining = (
            Decimal(str(invoice.total_amount or 0))
            - Decimal(str(paid_amount or 0))
            - credited.get(invoice.id, Decimal("0"))
        )
        if remaining <= 0:
            continue
        owed.append((invoice, remaining))
    return owed


def board(db: Session, tenant_id: int, now: Optional[datetime] = None) -> Dict:
    """
    The board: one row per customer and currency, plus a total per currency.

    Every number here comes from the invoice and payment rows on this call.
    """
    now = now or datetime.now(timezone.utc)
    owed = outstanding_by_invoice(db, tenant_id)

    names = dict(
        db.query(Contact.id, Contact.name)
        .filter(Contact.tenant_id == tenant_id)
        .all()
    )
    phones = dict(
        db.query(Contact.id, Contact.phone)
        .filter(Contact.tenant_id == tenant_id)
        .all()
    )

    grouped: Dict[Tuple[int, str], Dict] = {}
    totals: Dict[str, Decimal] = {}
    for invoice, remaining in owed:
        currency = (invoice.currency or "").upper() or "UNKNOWN"
        key = (invoice.contact_id, currency)
        reference = _reference_date(invoice)
        age_days = max(0, (now - reference).days) if reference is not None else 0

        row = grouped.get(key)
        if row is None:
            row = {
                "contact_id": invoice.contact_id,
                "contact_name": names.get(invoice.contact_id),
                "phone": phones.get(invoice.contact_id),
                "currency": currency,
                "outstanding": Decimal("0"),
                "invoice_count": 0,
                "oldest_days": age_days,
            }
            grouped[key] = row
        row["outstanding"] += remaining
        row["invoice_count"] += 1
        row["oldest_days"] = max(row["oldest_days"], age_days)
        totals[currency] = totals.get(currency, Decimal("0")) + remaining

    rows = sorted(
        grouped.values(), key=lambda row: (row["outstanding"], row["oldest_days"]), reverse=True
    )
    return {
        "rows": rows,
        "totals": [{"currency": currency, "outstanding": amount} for currency, amount in sorted(totals.items())],
        "as_of": now,
    }
