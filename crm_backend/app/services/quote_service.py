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

from app.core.money import line_total, money
from app.services import price_book
from app.services.money import new_document_currency
from typing import Iterable, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.company import Company
from app.models.crm import Contact
from app.models.finance import Invoice
from app.models.quote import ACCEPTED, DECLINED, DRAFT, EXPIRED, SENT, Quote, QuoteItem
from app.models.tenant import Tenant
from app.services import invoice_issue
from app.services.audit_service import AuditService

logger = logging.getLogger(__name__)


def _label(quote) -> str:
    """
    How a quote is named in a sentence.

    A draft that predates numbering has no number, and "Quote None is draft" is a
    sentence nobody should have to read. The id is the thing the product uses to
    find the row, so it is what the sentence falls back to.
    """
    return quote.number or f"draft #{quote.id}"


# Paise, rounded the way the invoice issuer rounds - the same function, imported
# rather than repeated, so the two cannot drift apart. See app/core/money.py.


def _status_phrase(status: str) -> str:
    """
    A quote's state as a sentence reads it.

    "Quote draft #1 is draft" is not English, and a draft is not a state it has
    finished being in, so it is still one.
    """
    return {
        DRAFT: "is still a draft",
        SENT: "is sent",
        ACCEPTED: "is accepted",
        DECLINED: "is declined",
        EXPIRED: "has expired",
    }.get(status, f"is {status}")


class QuoteRefused(ValueError):
    """A quote cannot be written or converted as asked, with the reason."""


class QuoteService:
    def __init__(self, db: Session):
        self.db = db

    # --- reads ---------------------------------------------------------

    def get(self, tenant_id: int, quote_id: int) -> Quote:
        """The quote, or a 404. Scoped to the workspace."""
        quote = (
            self.db.query(Quote)
            .filter(Quote.id == quote_id, Quote.tenant_id == tenant_id)
            .first()
        )
        if quote is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quote not found")
        return quote

    def lines(self, tenant_id: int, quote_id: int) -> List[QuoteItem]:
        """The quote's lines in the order they were written."""
        return (
            self.db.query(QuoteItem)
            .join(Quote, Quote.id == QuoteItem.quote_id)
            .filter(QuoteItem.quote_id == quote_id, Quote.tenant_id == tenant_id)
            .order_by(QuoteItem.id)
            .all()
        )

    def list(self, tenant_id: int, status_filter: Optional[str] = None) -> List[Quote]:
        """The workspace's quotes, optionally narrowed to one status."""
        q = self.db.query(Quote).filter(Quote.tenant_id == tenant_id)
        if status_filter:
            q = q.filter(Quote.status == status_filter)
        return q.order_by(Quote.created_at.desc()).all()

    # --- writes --------------------------------------------------------

    def _next_number(self, tenant_id: int) -> str:
        """
        The workspace's next quote serial, from a counter that only goes up.

        It used to count the workspace's quotes and add one, so discarding a
        draft handed the next quote the number the discarded one had already
        used: two documents with one number, one of them in a customer's inbox.
        The counter is a row, incremented in the same statement that reads it, so
        two quotes created at once cannot take the same number either.
        """
        year = datetime.now(timezone.utc).strftime("%y")
        issued = self.db.execute(
            text(
                """
                INSERT INTO quote_counters (tenant_id, year, last_number)
                VALUES (:tenant_id, :year, 1)
                ON CONFLICT (tenant_id, year)
                DO UPDATE SET last_number = quote_counters.last_number + 1
                RETURNING last_number
                """
            ),
            {"tenant_id": tenant_id, "year": year},
        ).scalar()
        return f"Q/{year}/{issued:04d}"

    def _replace_lines(self, tenant_id: int, quote: Quote, lines: Iterable) -> None:
        """
        Write the quote's lines and recompute its totals from them.

        One place for the arithmetic, used by creating and by editing, so an
        edited quote cannot carry a total that disagrees with its own lines. The
        old lines are deleted first: a line somebody removed must not survive as
        an orphan still holding a price.
        """
        self.db.query(QuoteItem).filter(QuoteItem.quote_id == quote.id).delete(
            synchronize_session=False
        )

        subtotal = Decimal("0")
        tax_total = Decimal("0")
        for line in lines:
            # A line that names a price book item takes its price from the book.
            # A line that disagrees with the book is refused with both numbers in
            # the message, because a total that changed without being said is a
            # total somebody finds out about from the customer.
            try:
                price_book.price_line(self.db, tenant_id, line)
            except LookupError as missing:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(missing))
            except price_book.PriceRefused as refused:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(refused)
                )
            quantity = Decimal(str(line.quantity))
            unit_price = Decimal(str(line.unit_price))
            taxable = money(quantity * unit_price)
            rate = int(line.tax_rate_bp or 0)
            # The same rounding the invoice issuer uses: one rounding per line,
            # on the taxable value, and the tax at the line's own rate.
            line_tax = money(taxable * Decimal(rate) / Decimal(10000))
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
                    price_book_item_id=getattr(line, "price_book_item_id", None),
                )
            )

        quote.subtotal = money(subtotal)
        quote.tax_total = money(tax_total)
        quote.total_amount = money(subtotal + tax_total)

    def _check_customer(self, tenant_id: int, payload) -> None:
        """A company or contact from another workspace is a 404, not a guess."""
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

    def _check_lines(self, prepared: List) -> None:
        if not prepared:
            raise QuoteRefused("A quote needs at least one line.")
        for line in prepared:
            if line.quantity is None or Decimal(str(line.quantity)) <= 0:
                raise QuoteRefused("A line needs a quantity above zero.")
            if line.unit_price is None or Decimal(str(line.unit_price)) < 0:
                raise QuoteRefused("A line cannot have a negative price.")

    def create(self, tenant_id: int, actor, payload) -> Quote:
        """
        Write a quote from the lines given.

        The customer and the lines are checked before the row exists, so a quote
        that cannot be issued is refused with the reason rather than stored and
        then refused again by whoever reads it.
        """
        tenant = self.db.query(Tenant).filter(Tenant.id == tenant_id).first()
        if tenant is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")

        self._check_customer(tenant_id, payload)

        prepared = list(payload.items)
        self._check_lines(prepared)

        quote = Quote(
            tenant_id=tenant_id,
            number=self._next_number(tenant_id),
            company_id=payload.company_id,
            contact_id=payload.contact_id,
            status=DRAFT,
            valid_until=payload.valid_until,
            currency=new_document_currency(self.db, tenant_id),
            notes=payload.notes,
            created_by=actor.id,
        )
        self.db.add(quote)
        self.db.flush()

        self._replace_lines(tenant_id, quote, prepared)
        AuditService(self.db).log_event(
            actor_id=actor.id,
            entity="Quote",
            entity_id=quote.id,
            action="create",
            changes={"number": {"old": None, "new": quote.number}},
            tenant_id=tenant_id,
        )
        self.db.commit()
        self.db.refresh(quote)
        return quote

    def set_status(self, tenant_id: int, actor, quote_id: int, new_status: str) -> Quote:
        """
        Move the quote to another status.

        Marking a sent quote sent again is not a no-op: it records a new send
        time and the revision that went out, which is how somebody records that
        they re-sent a corrected copy.
        """
        quote = self.get(tenant_id, quote_id)
        allowed = {DRAFT, SENT, ACCEPTED, DECLINED, EXPIRED}
        if new_status not in allowed:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"'{new_status}' is not a quote status.",
            )
        if quote.status == new_status:
            if new_status == SENT:
                # Marking a sent quote sent again is how somebody records that
                # they re-sent the corrected copy. It is the same status and a
                # new timestamp, so it is not a no-op.
                quote.last_sent_at = datetime.now(timezone.utc)
                quote.sent_revision = quote.revision or 1
                self.db.commit()
                self.db.refresh(quote)
            return quote
        if quote.invoice_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {_label(quote)} is already invoice {quote.invoice_id}. "
                "A quote that became an invoice does not change status afterwards.",
            )
        # An accepted quote is what the customer agreed to. Walking it back to
        # draft to edit it is the same act as editing it while accepted, one
        # step later, and the one-step path was already refused: a two-step way
        # around a guard is not a different rule. A change is a new revision
        # (revise below) that names the version it supersedes.
        if quote.status == ACCEPTED and new_status != ACCEPTED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {_label(quote)} was accepted, so it is what the customer "
                "agreed to and it does not change. Create a revision to offer different "
                "terms; this one stays readable as what was agreed.",
            )
        if new_status == ACCEPTED and quote.valid_until and quote.valid_until < date.today():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {_label(quote)} expired on {quote.valid_until}. "
                "Re-issue it at today's prices rather than accepting a lapsed one.",
            )

        before = quote.status
        quote.status = new_status
        if new_status == SENT:
            # "Mark sent" is a person telling the product what they did outside
            # it, and they may do it again after editing: the timestamp is the
            # line the "edited after it was sent" marker is drawn against.
            quote.last_sent_at = datetime.now(timezone.utc)
            quote.sent_revision = quote.revision or 1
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

    #: The states a quote may be changed in. An accepted quote is what the
    #: customer agreed to and a converted one is already an invoice; editing
    #: either would rewrite an agreement after the fact.
    EDITABLE = (DRAFT, SENT)

    def update(self, tenant_id: int, actor, quote_id: int, payload) -> Quote:
        """
        Change a quote that has not been agreed yet.

        A draft or a sent quote may be edited in place. Editing a sent quote is
        allowed on purpose: the change people need is the typo they spotted after
        sending, and refusing it only moves the correction off the record. The
        revision goes up, the edit is written to the trail with its diff, and the
        row then says it was edited after it was sent - so the product admits
        that the copy a customer holds may be out of date.

        The revision the caller read comes back with the request. A quote that
        has moved on is refused rather than overwritten.
        """
        quote = self.get(tenant_id, quote_id)

        if quote.invoice_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {_label(quote)} is already invoice {quote.invoice_id}. "
                "A quote that became an invoice does not change afterwards.",
            )
        if quote.status not in self.EDITABLE:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {_label(quote)} {_status_phrase(quote.status)}. Only a draft or a sent "
                "quote can be edited; write a new quote instead.",
            )
        if payload.revision != quote.revision:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {_label(quote)} has changed since you opened it "
                f"(revision {quote.revision}, you were editing {payload.revision}). "
                "Reload it and make the change again.",
            )

        self._check_customer(tenant_id, payload)
        prepared = list(payload.items)
        self._check_lines(prepared)

        before = {
            "contact_id": quote.contact_id,
            "company_id": quote.company_id,
            "valid_until": str(quote.valid_until) if quote.valid_until else None,
            "total_amount": str(quote.total_amount),
            "lines": len(self.lines(tenant_id, quote.id)),
        }

        quote.contact_id = payload.contact_id
        quote.company_id = payload.company_id
        quote.valid_until = payload.valid_until
        quote.notes = payload.notes
        self._replace_lines(tenant_id, quote, prepared)
        quote.revision = (quote.revision or 1) + 1

        AuditService(self.db).log_event(
            actor_id=actor.id,
            entity="Quote",
            entity_id=quote.id,
            action="edit",
            changes={
                "revision": {"old": quote.revision - 1, "new": quote.revision},
                "contact_id": {"old": before["contact_id"], "new": quote.contact_id},
                "company_id": {"old": before["company_id"], "new": quote.company_id},
                "valid_until": {"old": before["valid_until"], "new": str(quote.valid_until) if quote.valid_until else None},
                "total_amount": {"old": before["total_amount"], "new": str(quote.total_amount)},
                "lines": {"old": before["lines"], "new": len(prepared)},
            },
            tenant_id=tenant_id,
        )
        self.db.commit()
        self.db.refresh(quote)
        return quote

    def attach_contact(self, tenant_id: int, actor, quote_id: int, contact_id: int) -> Quote:
        """
        Put the customer on an accepted quote that has nobody on it.

        This is the one change allowed to an accepted quote, and it is allowed
        because it identifies the party and cannot touch a single amount: the
        lines, the prices and the total are exactly what the customer agreed to.
        It exists because quotes created before the contact rule could be accepted
        with nobody on them, and such a quote can never become an invoice.

        Once, and only once: a quote with a contact is not re-addressed here. That
        would be a change to the agreement.
        """
        quote = self.get(tenant_id, quote_id)
        if quote.contact_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {_label(quote)} already names a customer. Changing who it is "
                "for is a new revision, not an edit to this one.",
            )
        if quote.status != ACCEPTED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {_label(quote)} {_status_phrase(quote.status)}. A quote that has not been "
                "accepted can simply be edited.",
            )
        contact = (
            self.db.query(Contact)
            .filter(Contact.id == contact_id, Contact.tenant_id == tenant_id)
            .first()
        )
        if contact is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")

        quote.contact_id = contact.id
        AuditService(self.db).log_event(
            actor_id=actor.id,
            entity="Quote",
            entity_id=quote.id,
            action="attach_contact",
            changes={
                "contact_id": {"old": None, "new": contact.id},
                "contact_name": {"old": None, "new": contact.name},
                "note": {
                    "old": None,
                    "new": "named the party on an accepted quote so it can be invoiced; "
                    "no amount was touched",
                },
            },
            tenant_id=tenant_id,
        )
        self.db.commit()
        self.db.refresh(quote)
        return quote

    def revise(self, tenant_id: int, actor, quote_id: int) -> Quote:
        """
        Start a new revision of a quote, naming the one it replaces.

        The old quote keeps its status and its lines: it is what the customer
        agreed to, and a record that rewrites itself is not a record. The new one
        is a draft, so the change goes through the same edit and accept path as
        any other quote.
        """
        original = self.get(tenant_id, quote_id)

        # Two drafts both claiming to supersede one agreement is two competing
        # versions of what the customer agreed to, either of which could be
        # accepted. One chain has one live revision.
        existing = (
            self.db.query(Quote)
            .filter(Quote.tenant_id == tenant_id, Quote.supersedes_id == original.id)
            .order_by(Quote.id.desc())
            .first()
        )
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {_label(original)} was already superseded by {existing.number}. "
                "Revise that one instead.",
            )

        # A revision of a revision is how a third set of terms is offered: the
        # check above refuses only when something newer already exists, which is
        # the real rule. Refusing every quote that carries a supersedes_id stopped
        # the chain at one revision and told the reader to revise the quote they
        # were already revising.

        # The existing rows are the source: the new revision starts as an exact
        # copy of what was agreed, so a revision can never quietly change a price
        # on its way to being a copy.
        prepared = list(self.lines(tenant_id, original.id))

        revised = Quote(
            tenant_id=tenant_id,
            number=self._next_number(tenant_id),
            company_id=original.company_id,
            contact_id=original.contact_id,
            status=DRAFT,
            valid_until=original.valid_until,
            currency=original.currency,
            notes=original.notes,
            supersedes_id=original.id,
            created_by=actor.id,
        )
        self.db.add(revised)
        self.db.flush()
        self._replace_lines(tenant_id, revised, prepared)

        AuditService(self.db).log_event(
            actor_id=actor.id,
            entity="Quote",
            entity_id=revised.id,
            action="revise",
            changes={
                "number": {"old": None, "new": revised.number},
                "supersedes_id": {"old": None, "new": original.id},
                "supersedes_number": {"old": None, "new": original.number},
            },
            tenant_id=tenant_id,
        )
        self.db.commit()
        self.db.refresh(revised)
        return revised

    def discard_draft(self, tenant_id: int, actor, quote_id: int) -> None:
        """
        Throw away a draft that was never sent or accepted.

        The same rule the draft invoice has: a draft is a form somebody abandoned,
        not a record of anything, and until this existed it could not be removed -
        "Declined" was the only way to quieten it, which is a lie about what
        happened. A sent, accepted or declined quote is a record and stays.
        """
        quote = self.get(tenant_id, quote_id)
        if quote.status != DRAFT:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {_label(quote)} {_status_phrase(quote.status)}, so it is a record of something "
                "that happened. Only a draft can be discarded.",
            )
        if quote.invoice_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {_label(quote)} is already invoice {quote.invoice_id}.",
            )

        AuditService(self.db).log_event(
            actor_id=actor.id,
            entity="Quote",
            entity_id=quote.id,
            action="discard_draft",
            changes={
                "number": {"old": quote.number, "new": None},
                "total_amount": {"old": str(quote.total_amount), "new": None},
                "contact_id": {"old": quote.contact_id, "new": None},
            },
            tenant_id=tenant_id,
        )
        self.db.query(QuoteItem).filter(
            QuoteItem.tenant_id == tenant_id, QuoteItem.quote_id == quote.id
        ).delete(synchronize_session=False)
        self.db.delete(quote)
        self.db.commit()

    def convert(self, tenant_id: int, actor, quote_id: int, due_date=None) -> Invoice:
        """
        Turn an accepted quote into an issued invoice, lines and all.

        The lines go through `invoice_issue.issue`, so the serial, the place of
        supply, the GST split and the ledger are the invoice path's own - a quote
        cannot produce an invoice that behaves differently from a hand-written
        one.
        """
        quote = self.get(tenant_id, quote_id)

        # A quote that was replaced is history. Invoicing it bills the terms the
        # customer no longer agreed to, and the replacement is usually sitting
        # right beside it as a draft - so this is refused here as well as on the
        # screen, because the endpoint does it with no screen involved.
        replacement = (
            self.db.query(Quote)
            .filter(Quote.tenant_id == tenant_id, Quote.supersedes_id == quote.id)
            .order_by(Quote.id.desc())
            .first()
        )
        if replacement is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {_label(quote)} was replaced by {replacement.number}. "
                "Invoice that one instead - this one is what was agreed before the change.",
            )

        if quote.invoice_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {_label(quote)} already became invoice {quote.invoice_id}.",
            )
        if quote.status != ACCEPTED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Quote {_label(quote)} {_status_phrase(quote.status)}. Only an accepted quote "
                "becomes an invoice.",
            )
        if quote.contact_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This quote has no contact, so there is nobody to invoice. "
                "Attach the person who accepted it first.",
            )

        # The conversion copies what the quote holds into an invoice, and the
        # two used to disagree about how short a description may be: a quote
        # line of "Q1" was legal, the invoice schema demanded three characters,
        # and the invoice it produced then failed to serialize - which took the
        # whole Finance list down for that workspace. The rules now match, and
        # this re-check means a row written before they matched cannot mint an
        # invoice the rest of the product cannot read.
        for line in self.lines(tenant_id, quote.id):
            if not (line.description or "").strip():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Quote {_label(quote)} has a line with no description. "
                    "Give it one before converting it into an invoice.",
                )
            if len(line.description) > 500:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Quote {_label(quote)} has a line description longer than the "
                    "500 characters an invoice line can hold. Shorten it before converting.",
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
