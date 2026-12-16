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

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.permissions import require_member, require_viewer
from app.database import get_db
from app.models.auth import User
from app.services.quote_service import QuoteRefused, QuoteService

router = APIRouter()


def get_service(db: Session = Depends(get_db)) -> QuoteService:
    return QuoteService(db)


class QuoteLineIn(BaseModel):
    description: str = Field(..., min_length=1, max_length=500)
    quantity: Decimal = Field(Decimal("1"))
    unit_price: Decimal
    hsn_sac: Optional[str] = Field(None, max_length=8)
    unit: Optional[str] = Field(None, max_length=16)
    tax_rate_bp: int = Field(0, ge=0, le=10000)


class QuoteLineOut(QuoteLineIn):
    id: int
    taxable_value: Optional[Decimal] = None


class QuoteIn(BaseModel):
    company_id: Optional[int] = None
    contact_id: Optional[int] = None
    valid_until: Optional[date] = None
    notes: Optional[str] = None
    items: List[QuoteLineIn] = Field(default_factory=list)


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
    is_expired: bool = False


class QuoteDetailOut(QuoteOut):
    items: List[QuoteLineOut] = Field(default_factory=list)


class StatusIn(BaseModel):
    status: str = Field(..., max_length=16)


def _out(quote) -> QuoteOut:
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
        is_expired=expired,
    )


def _detail(service: QuoteService, tenant_id: int, quote) -> QuoteDetailOut:
    return QuoteDetailOut(
        **_out(quote).model_dump(),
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
    return [_out(q) for q in service.list(current_user.tenant_id, status_filter)]


@router.post("/quotes", response_model=QuoteDetailOut, status_code=status.HTTP_201_CREATED)
def create_quote(
    payload: QuoteIn,
    service: QuoteService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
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
    return _detail(service, current_user.tenant_id, service.get(current_user.tenant_id, quote_id))


@router.patch("/quotes/{quote_id}/status", response_model=QuoteOut)
def set_quote_status(
    quote_id: int,
    payload: StatusIn,
    service: QuoteService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    return _out(service.set_status(current_user.tenant_id, current_user, quote_id, payload.status))


@router.post("/quotes/{quote_id}/convert", response_model=QuoteOut)
def convert_quote(
    quote_id: int,
    payload: Optional[QuoteConvertIn] = None,
    service: QuoteService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    # An accepted quote becomes an invoice with the same payment terms the
    # person would have given a hand-written one. The body is optional so an
    # existing caller that sends nothing keeps working.
    service.convert(
        current_user.tenant_id,
        current_user,
        quote_id,
        due_date=payload.due_date if payload else None,
    )
    return _out(service.get(current_user.tenant_id, quote_id))
