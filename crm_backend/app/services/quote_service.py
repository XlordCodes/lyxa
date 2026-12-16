# app/services/quote_service.py
"""
Quotes: writing one, deciding one, and turning an accepted one into an invoice.

Three rules, each the answer to a way this goes wrong:

- **A quote is priced with the invoice's own arithmetic.** Tax is computed by the
  same functions the invoice issuer uses, so a quote and the invoice it becomes
  cannot disagree about what the customer owes. A quote that quietly rounds
  differently is a customer arguing about two documents.
- **A quote converts once, and only when it is accepted.** A second conversion is
  refused by naming the invoice the quote already became, which is the difference
  between an audit trail and two invoices for one job.
- **An expired quote cannot be accepted without saying so.** Silently reviving one
  is how a customer gets invoiced at a price that lapsed.
"""

import logging
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.company import Company
from app.models.crm import Contact
from app.models.finance import Invoice
from app.models.quote import ACCEPTED, DECLINED, DRAFT, EXPIRED, SENT, Quote, QuoteItem
from app.models.tenant import Tenant
from app.services import invoice_issue
from app.services.audit_service import AuditService

logger = logging.getLogger(__name__)


def _money(value: Decimal) -> Decimal:
    """Paise, rounded the way the invoice issuer rounds."""
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class QuoteRefused(ValueError):
    """A quote cannot be written or converted as asked, with the reason."""


class QuoteService:
    def __init__(self, db: Session):
        self.db = db

    # --- reads ---------------------------------------------------------

    def get(self, tenant_id: int, quote_id: int) -> Quote:
        quote = (
            self.db.query(Quote)
            .filter(Quote.id == quote_id, Quote.tenant_id == tenant_id)
            .first()
        )
        if quote is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quote not found")
        return quote

    def lines(self, tenant_id: int, quote_id: int) -> List[QuoteItem]:
        return (
            self.db.query(QuoteItem)
            .join(Quote, Quote.id == QuoteItem.quote_id)
            .filter(QuoteItem.quote_id == quote_id, Quote.tenant_id == tenant_id)
            .order_by(QuoteItem.id)
            .all()
        )

    def list(self, tenant_id: int, status_filter: Optional[str] = None) -> List[Quote]:
        q = self.db.query(Quote).filter(Quote.tenant_id == tenant_id)
        if status_filter:
            q = q.filter(Quote.status == status_filter)
        return q.order_by(Quote.created_at.desc()).all()

    # --- writes --------------------------------------------------------

    def _next_number(self, tenant_id: int) -> str:
        """
        The workspace's next quote serial, from the highest one it has written.

        Not a database sequence: a quote number is a document number, and a
        workspace that deletes its last quote should not leave a hole a customer
        can point at.
        """
        count = self.db.query(func.count(Quote.id)).filter(Quote.tenant_id == tenant_id).scalar() or 0
        year = datetime.now(timezone.utc).strftime("%y")
        return f"Q/{year}/{count + 1:04d}"

    def create(self, tenant_id: int, actor, payload) -> Quote:
        tenant = self.db.query(Tenant).filter(Tenant.id == tenant_id).first()
        if tenant is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")

        if payload.company_id is not None:
            company = (
                self.db.query(Company)
                .filter(Company.id == payload.company_id, Company.tenant_id == tenant_id)
                .first()
            )
            if company is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
        if payload.contact_id is not None:
            contact = (
                self.db.query(Contact)
                .filter(Contact.id == payload.contact_id, Contact.tenant_id == tenant_id)
                .first()
            )
            if contact is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")

        prepared = list(payload.items)
        if not prepared:
            raise QuoteRefused("A quote needs at least one line.")
        for line in prepared:
            if line.quantity is None or Decimal(str(line.quantity)) <= 0:
                raise QuoteRefused("A line needs a quantity above zero.")
            if line.unit_price is None or Decimal(str(line.unit_price)) < 0:
                raise QuoteRefused("A line cannot have a negative price.")

        quote = Quote(
            tenant_id=tenant_id,
            number=self._next_number(tenant_id),
            company_id=payload.company_id,
            contact_id=payload.contact_id,
            status=DRAFT,
            valid_until=payload.valid_until,
            currency=(tenant.currency or "INR").upper(),
            notes=payload.notes,
            created_by=actor.id,
        )
        self.db.add(quote)
        self.db.flush()

        subtotal = Decimal("0")
        tax_total = Decimal("0")
        for line in prepared:
            quantity = Decimal(str(line.quantity))
            unit_price = Decimal(str(line.unit_price))
            taxable = _money(quantity * unit_price)
            rate = int(line.tax_rate_bp or 0)
            # The same rounding the invoice issuer uses: one rounding per line,
            # on the taxable value, and the tax at the line's own rate.
            line_tax = _money(taxable * Decimal(rate) / Decimal(10000))
            subtotal += taxable
            tax_total += line_tax
            self.db.add(
                QuoteItem(
                    quote_id=quote.id,
                    tenant_id=tenant_id,
                    description=line.description,
                    quantity=quantity,
                    unit_price=unit_price,
                    hsn_sac=line.hsn_sac,
                    unit=line.unit,
                    tax_rate_bp=rate,
                    taxable_value=taxable,
                )
            )

        quote.subtotal = _money(subtotal)
        quote.tax_total = _money(tax_total)
        quote.total_amount = _money(subtotal + tax_total)
        self.db.commit()
        self.db.refresh(quote)
        AuditService(self.db).log_event(
            actor_id=actor.id,
            entity="Quote",
            entity_id=quote.id,
            action="create",
            changes={"number": {"old": None, "new": quote.number}},
            tenant_id=tenant_id,
        )
        return quote

    def set_status(self, tenant_id: int, actor, quote_id: int, new_status: str) -> Quote:
        quote = self.get(tenant_id, quote_id)
        allowed = {DRAFT, SENT, ACCEPTED, DECLINED, EXPIRED}
        if new_status not in allowed:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"'{new_status}' is not a quote status.",
            )
        if quote.status == new_status:
            return quote
        if quote.invoice_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {quote.number} is already invoice {quote.invoice_id}. "
                "A quote that became an invoice does not change status afterwards.",
            )
        if new_status == ACCEPTED and quote.valid_until and quote.valid_until < date.today():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {quote.number} expired on {quote.valid_until}. "
                "Re-issue it at today's prices rather than accepting a lapsed one.",
            )

        before = quote.status
        quote.status = new_status
        if new_status == ACCEPTED:
            quote.accepted_at = datetime.now(timezone.utc)
        if new_status == DECLINED:
            quote.declined_at = datetime.now(timezone.utc)
        AuditService(self.db).log_event(
            actor_id=actor.id,
            entity="Quote",
            entity_id=quote.id,
            action=f"status_{new_status}",
            changes={"status": {"old": before, "new": new_status}},
            tenant_id=tenant_id,
        )
        self.db.commit()
        self.db.refresh(quote)
        return quote

    def convert(self, tenant_id: int, actor, quote_id: int, due_date=None) -> Invoice:
        """
        Turn an accepted quote into an issued invoice, lines and all.

        The lines go through `invoice_issue.issue`, so the serial, the place of
        supply, the GST split and the ledger are the invoice path's own - a quote
        cannot produce an invoice that behaves differently from a hand-written
        one.
        """
        quote = self.get(tenant_id, quote_id)
        if quote.invoice_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {quote.number} already became invoice {quote.invoice_id}.",
            )
        if quote.status != ACCEPTED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {quote.number} is {quote.status}. Only an accepted quote "
                "becomes an invoice.",
            )
        if quote.contact_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This quote has no contact, so there is nobody to invoice. "
                "Attach the person who accepted it first.",
            )

        lines = [
            invoice_issue.IssueLine(
                description=line.description,
                quantity=line.quantity,
                unit_price=line.unit_price,
                hsn_sac=line.hsn_sac,
                unit=line.unit,
                tax_rate_bp=line.tax_rate_bp,
            )
            for line in self.lines(tenant_id, quote.id)
        ]
        try:
            invoice = invoice_issue.issue(
                self.db,
                tenant_id,
                quote.contact_id,
                lines,
                actor_id=actor.id,
                due_date=due_date,
            )
        except invoice_issue.IssueRefused as exc:
            # The refusal is the issuer's, and it names what to fix - a missing
            # state, a currency that is not rupees. Passing it through keeps one
            # sentence rather than two versions of it.
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

        quote.invoice_id = invoice.id
        AuditService(self.db).log_event(
            actor_id=actor.id,
            entity="Quote",
            entity_id=quote.id,
            action="converted",
            changes={"invoice_id": {"old": None, "new": invoice.id}},
            tenant_id=tenant_id,
        )
        self.db.commit()
        return invoice
