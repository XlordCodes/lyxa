# app/api/quotes.py
"""
Quotes over HTTP: write one, move its status, turn an accepted one into an invoice.

Reads are a viewer's and writes are a member's, the same as every other record.
The conversion is a POST on the quote rather than a POST to invoices, because what
is being decided is the quote's fate: it either becomes exactly one invoice or it
is refused with the reason.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.permissions import require_member, require_viewer
from app.core.reauth import CONFIRM_HEADER, require_password
from app.database import get_db
from app.models.auth import User
from app.models.quote import Quote
from app.services.quote_service import QuoteRefused, QuoteService

router = APIRouter()


def get_service(db: Session = Depends(get_db)) -> QuoteService:
    """The service for this request, on the request's session."""
    return QuoteService(db)


class QuoteLineIn(BaseModel):
    description: str = Field(..., min_length=1, max_length=500)
    quantity: Decimal = Field(Decimal("1"))
    unit_price: Decimal
    hsn_sac: Optional[str] = Field(None, max_length=8)
    unit: Optional[str] = Field(None, max_length=16)
    tax_rate_bp: int = Field(0, ge=0, le=10000)
    #: When the line names something in the price book, the book's price is the
    #: price. A line that disagrees is refused rather than quietly re-priced.
    price_book_item_id: Optional[int] = None


class QuoteLineOut(QuoteLineIn):
    """
    A line as it is read back.

    ``description`` is redeclared without a minimum for the same reason the
    invoice response model drops it: this is what the database can hold, and a
    stored line must serialize however short it is.
    """

    description: str = Field(..., max_length=500)
    id: int
    taxable_value: Optional[Decimal] = None


class QuoteIn(BaseModel):
    company_id: Optional[int] = None
    #: Required. A quote is an offer to somebody, and a quote with nobody on it
    #: could be accepted and then never become an invoice, because the conversion
    #: needs a party to bill. The form used to offer "Nobody yet" and the refusal
    #: then named an action the product did not offer, so the rule lives here.
    contact_id: int = Field(..., description="The customer this quote is for")
    valid_until: Optional[date] = None
    notes: Optional[str] = None
    items: List[QuoteLineIn] = Field(default_factory=list)


class QuoteUpdateIn(QuoteIn):
    """An edit keeps the contact rule: a quote always names somebody."""
    """
    A quote as it should be now.

    ``revision`` is the number the caller read. Sending it back is what stops
    two people editing the same quote from silently overwriting each other: a
    quote that has moved on answers 409 instead of taking the second edit.
    """

    revision: int = Field(..., ge=1)


class QuoteContactIn(BaseModel):
    """Who the quote was for, for a quote accepted before the contact rule."""

    contact_id: int


class QuoteConvertIn(BaseModel):
    """What an accepted quote becomes an invoice with. The due date is the one
    thing an invoice needs that a quote does not carry."""

    due_date: Optional[datetime] = None


class QuoteOut(BaseModel):
    id: int
    number: Optional[str] = None
    company_id: Optional[int] = None
    contact_id: Optional[int] = None
    status: str
    valid_until: Optional[date] = None
    currency: str
    subtotal: Decimal
    tax_total: Decimal
    total_amount: Decimal
    notes: Optional[str] = None
    invoice_id: Optional[int] = None
    #: The quote this one replaces, and the one that replaced it. A screen shows
    #: the second as "superseded by" with a link, so nobody reads an old
    #: agreement as the current one.
    supersedes_id: Optional[int] = None
    supersedes_number: Optional[str] = None
    superseded_by_id: Optional[int] = None
    superseded_by_number: Optional[str] = None
    is_expired: bool = False
    #: How many times this offer has been changed.
    revision: int = 1
    #: When somebody told the product they had sent it. Null means nobody said.
    last_sent_at: Optional[datetime] = None
    #: True when the quote was changed after it was marked sent: the copy a
    #: customer holds may be out of date, and every screen that shows the quote
    #: says so rather than letting the two disagree quietly.
    edited_since_sent: bool = False


class QuoteDetailOut(QuoteOut):
    items: List[QuoteLineOut] = Field(default_factory=list)


class StatusIn(BaseModel):
    status: str = Field(..., max_length=16)


def _edited_since_sent(quote) -> bool:
    """
    Whether the quote changed after somebody said they had sent it.

    Compared by revision, not by clock: the revision that was sent is recorded
    when the status becomes sent, and any edit after that leaves it behind. Two
    timestamps from the same transaction, or a database whose now() is fixed,
    would hide an edit; a number cannot.
    """
    if quote.sent_revision is None:
        return False
    return (quote.revision or 1) > quote.sent_revision


def _replacement(db: Session, tenant_id: int, quote_id: int):
    """
    The revision that replaced this quote, if one exists.

    Read here rather than stored on the row: "superseded by" is a fact about
    another row, and a column holding it would be a second copy that can drift
    when a revision is itself revised.
    """
    return (
        db.query(Quote)
        .filter(Quote.tenant_id == tenant_id, Quote.supersedes_id == quote_id)
        .order_by(Quote.id.desc())
        .first()
    )


def _original(db: Session, tenant_id: int, quote):
    """The quote this one is a revision of, when it is one."""
    if quote.supersedes_id is None:
        return None
    return (
        db.query(Quote)
        .filter(Quote.tenant_id == tenant_id, Quote.id == quote.supersedes_id)
        .first()
    )


def _out(quote, replacement=None, original=None) -> QuoteOut:
    expired = bool(
        quote.valid_until
        and quote.valid_until < date.today()
        and quote.status in ("draft", "sent")
    )
    return QuoteOut(
        id=quote.id,
        number=quote.number,
        company_id=quote.company_id,
        contact_id=quote.contact_id,
        status=quote.status,
        valid_until=quote.valid_until,
        currency=quote.currency,
        subtotal=quote.subtotal,
        tax_total=quote.tax_total,
        total_amount=quote.total_amount,
        notes=quote.notes,
        invoice_id=quote.invoice_id,
        supersedes_id=quote.supersedes_id,
        supersedes_number=original.number if original else None,
        superseded_by_id=replacement.id if replacement else None,
        superseded_by_number=replacement.number if replacement else None,
        is_expired=expired,
        revision=quote.revision or 1,
        last_sent_at=quote.last_sent_at,
        edited_since_sent=_edited_since_sent(quote),
    )


def _detail(service: QuoteService, tenant_id: int, quote) -> QuoteDetailOut:
    return QuoteDetailOut(
        **_out(
            quote,
            _replacement(service.db, tenant_id, quote.id),
            _original(service.db, tenant_id, quote),
        ).model_dump(),
        items=[
            QuoteLineOut(
                id=line.id,
                description=line.description,
                quantity=line.quantity,
                unit_price=line.unit_price,
                hsn_sac=line.hsn_sac,
                unit=line.unit,
                tax_rate_bp=line.tax_rate_bp,
                taxable_value=line.taxable_value,
            )
            for line in service.lines(tenant_id, quote.id)
        ],
    )


@router.get("/quotes", response_model=List[QuoteOut])
def list_quotes(
    status_filter: Optional[str] = Query(None, alias="status"),
    service: QuoteService = Depends(get_service),
    current_user: User = Depends(require_viewer()),
):
    """Every quote in the workspace, optionally narrowed to one status."""
    return [_out(q) for q in service.list(current_user.tenant_id, status_filter)]


@router.post("/quotes", response_model=QuoteDetailOut, status_code=status.HTTP_201_CREATED)
def create_quote(
    payload: QuoteIn,
    service: QuoteService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """
    Write a quote.

    The body carries lines, never amounts: the totals are the server's. A
    refusal from the service comes back as a 400 carrying its sentence.
    """
    try:
        quote = service.create(current_user.tenant_id, current_user, payload)
    except QuoteRefused as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return _detail(service, current_user.tenant_id, quote)


@router.get("/quotes/{quote_id}", response_model=QuoteDetailOut)
def read_quote(
    quote_id: int,
    service: QuoteService = Depends(get_service),
    current_user: User = Depends(require_viewer()),
):
    """One quote with its lines, its customer and its revisions."""
    return _detail(service, current_user.tenant_id, service.get(current_user.tenant_id, quote_id))


@router.patch("/quotes/{quote_id}/status", response_model=QuoteOut)
def set_quote_status(
    quote_id: int,
    payload: StatusIn,
    service: QuoteService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """Move the quote's status. Which moves are allowed is the service's rule."""
    return _out(service.set_status(current_user.tenant_id, current_user, quote_id, payload.status))


@router.put("/quotes/{quote_id}", response_model=QuoteDetailOut)
def edit_quote(
    quote_id: int,
    payload: QuoteUpdateIn,
    service: QuoteService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """
    Change a draft or a sent quote.

    The totals are the server's: the body carries lines, never amounts. Editing
    a sent quote is recorded rather than refused, and the response says the
    quote was edited after it was sent so every screen can say so too.
    """
    try:
        quote = service.update(current_user.tenant_id, current_user, quote_id, payload)
    except QuoteRefused as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return _detail(service, current_user.tenant_id, quote)


@router.post("/quotes/{quote_id}/contact", response_model=QuoteDetailOut)
def attach_quote_contact(
    quote_id: int,
    payload: QuoteContactIn,
    service: QuoteService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """
    Name the customer on an accepted quote that has nobody on it.

    The one change an accepted quote allows: it identifies the party and cannot
    touch an amount, and without it a quote accepted with nobody on it can never
    become an invoice.
    """
    quote = service.attach_contact(current_user.tenant_id, current_user, quote_id, payload.contact_id)
    return _detail(service, current_user.tenant_id, quote)


@router.post("/quotes/{quote_id}/revise", response_model=QuoteDetailOut, status_code=status.HTTP_201_CREATED)
def revise_quote(
    quote_id: int,
    service: QuoteService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """
    Start a new revision of a quote. The old one keeps its status and its lines.
    """
    quote = service.revise(current_user.tenant_id, current_user, quote_id)
    return _detail(service, current_user.tenant_id, quote)


@router.delete("/quotes/{quote_id}", status_code=status.HTTP_204_NO_CONTENT)
def discard_quote(
    quote_id: int,
    confirm_password: Optional[str] = Header(None, alias=CONFIRM_HEADER),
    service: QuoteService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """
    Throw away a draft quote that was never sent.

    Same shape as the draft invoice's discard: a draft is a form somebody
    abandoned, and before this it could not be removed at all - "Declined" was
    the only way to quieten it, which records a decision the customer never made.
    A sent, accepted or declined quote is a record and stays.
    """
    require_password(current_user, confirm_password)
    service.discard_draft(current_user.tenant_id, current_user, quote_id)


@router.post("/quotes/{quote_id}/convert", response_model=QuoteOut)
def convert_quote(
    quote_id: int,
    payload: Optional[QuoteConvertIn] = None,
    service: QuoteService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """
    Turn an accepted quote into its one invoice.

    The body carries the payment terms the person would have given a
    hand-written invoice, and is optional so a caller that sends nothing keeps
    working. A second conversion is refused by the service rather than here.
    """
    # An accepted quote becomes an invoice with the same payment terms the
    # person would have given a hand-written one.
    service.convert(
        current_user.tenant_id,
        current_user,
        quote_id,
        due_date=payload.due_date if payload else None,
    )
    return _out(service.get(current_user.tenant_id, quote_id))
