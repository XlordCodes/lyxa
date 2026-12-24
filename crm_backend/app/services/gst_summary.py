# app/services/gst_summary.py
"""
Output tax for a period, which is the number a return is filled from.

A workspace that issues invoices needs to answer one question at the end of a
month: how much tax did I charge, at which rates, and how much of it went out as
CGST and SGST rather than IGST. The ledger knows the total; only the invoice
lines know the split, so the summary reads the lines.

Two rules the shape follows:

- **Issued only.** A draft or a cancelled invoice charged nothing. A cancelled
  invoice keeps its serial but contributes no tax.
- **The period is a financial year's own months, read in IST.** A document dated
  31 March at 23:00 IST belongs to March, not to April in UTC.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.finance import Invoice, InvoiceItem

IST = ZoneInfo("Asia/Kolkata")


@dataclass
class RateRow:
    """One rate, and what was charged at it."""

    tax_rate_bp: int
    taxable_value: Decimal = Decimal("0")
    cgst: Decimal = Decimal("0")
    sgst: Decimal = Decimal("0")
    igst: Decimal = Decimal("0")

    @property
    def tax(self) -> Decimal:
        """The tax charged at this rate: the three components added together."""
        return self.cgst + self.sgst + self.igst


@dataclass
class Summary:
    from_date: datetime
    to_date: datetime
    invoice_count: int = 0
    taxable_value: Decimal = Decimal("0")
    cgst: Decimal = Decimal("0")
    sgst: Decimal = Decimal("0")
    igst: Decimal = Decimal("0")
    by_rate: Dict[int, RateRow] = field(default_factory=dict)

    @property
    def tax_total(self) -> Decimal:
        """The tax on the whole period: the three components added together."""
        return self.cgst + self.sgst + self.igst

    def rows(self) -> List[RateRow]:
        """The rate rows in ascending rate order, which is how the summary is read."""
        return [self.by_rate[rate] for rate in sorted(self.by_rate)]


def _local(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(IST)


def summarise(
    db: Session, tenant_id: int, from_date: datetime, to_date: datetime
) -> Summary:
    """
    Every issued invoice in the period, summed by rate.

    The bounds are inclusive of the start and exclusive of the end, so two
    consecutive months cannot both claim the same invoice.
    """
    summary = Summary(from_date=from_date, to_date=to_date)

    invoices = (
        db.query(Invoice.id)
        .filter(
            Invoice.tenant_id == tenant_id,
            Invoice.issued_at.isnot(None),
            Invoice.issued_at >= from_date,
            Invoice.issued_at < to_date,
            Invoice.cancelled_at.is_(None),
        )
        .all()
    )
    invoice_ids = [row.id for row in invoices]
    summary.invoice_count = len(invoice_ids)
    if not invoice_ids:
        return summary

    rows = (
        db.query(
            InvoiceItem.tax_rate_bp,
            func.coalesce(func.sum(InvoiceItem.taxable_value), 0),
            func.coalesce(func.sum(InvoiceItem.cgst_amount), 0),
            func.coalesce(func.sum(InvoiceItem.sgst_amount), 0),
            func.coalesce(func.sum(InvoiceItem.igst_amount), 0),
        )
        .filter(InvoiceItem.invoice_id.in_(invoice_ids))
        .group_by(InvoiceItem.tax_rate_bp)
        .all()
    )

    for rate, taxable, cgst, sgst, igst in rows:
        row = RateRow(
            tax_rate_bp=int(rate or 0),
            taxable_value=Decimal(taxable or 0),
            cgst=Decimal(cgst or 0),
            sgst=Decimal(sgst or 0),
            igst=Decimal(igst or 0),
        )
        summary.by_rate[row.tax_rate_bp] = row
        summary.taxable_value += row.taxable_value
        summary.cgst += row.cgst
        summary.sgst += row.sgst
        summary.igst += row.igst

    return summary
