"""
Module: Export Datasets
Context: What each CSV export contains, apart from how it is delivered

A dataset is the rows an export covers: the header, the count, the filters that
were applied, and a page reader. Two callers use it - the streaming route, which
writes the pages straight into the response, and the background worker, which
writes them to a file and hands back a link. Keeping the rows in one place is
what stops the two deliveries drifting apart.

The count is taken first because both callers need it before the first row: the
route for the truncation header, the worker for the row count it reports.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Callable, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from app.services.contact_service import ContactService
from app.services.deal_service import DealService
from app.services.finance_service import FinanceService
from app.services.lead_service import LeadService

#: One page of rows held in memory at a time.
PAGE = 500

#: The most rows any single export will produce.
MAX_ROWS = 50000

CONTACT_HEADER = ["id", "name", "email", "phone", "company", "owner_id", "created_at"]
LEAD_HEADER = ["id", "name", "email", "phone", "status", "owner_id", "created_at"]
DEAL_HEADER = ["id", "lead_id", "value_cents", "seller_id", "created_at"]
INVOICE_HEADER = [
    "id",
    "contact_id",
    "total_amount",
    "amount_paid",
    "balance",
    "currency",
    "status",
    "due_date",
    "created_at",
    # An invoice we issued carries a serial and a tax breakdown. Leaving them
    # out meant an export of a workspace's invoices lost the whole GST side of
    # them: the serial a buyer quotes, and what was charged as tax at what rate.
    "invoice_number",
    "financial_year",
    "issued_at",
    "place_of_supply_state_code",
    "tax_treatment",
    "subtotal",
    "tax_total",
    "cancelled_at",
    "void_reason",
    # Who the invoice was for. contact_id goes null when a customer is deleted,
    # and an export that carried only the id lost the customer's name from a
    # money record that still has it - the same hole the delete itself closed.
    "recipient_name",
]


# A spreadsheet evaluates a cell that begins with one of these, so a contact
# named "=HYPERLINK(...)" becomes a live formula in the reviewer's sheet. The
# leading apostrophe is the spreadsheet convention for "this is text" and is
# not displayed.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def cell(value: Any) -> Any:
    """One CSV cell: enums unwrapped, dates in ISO, money as a plain decimal."""
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "value"):  # str-backed enums such as LeadStatus
        return value.value
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return f"'{value}"
    return value


@dataclass
class Dataset:
    """The rows of one export, ready to be written by whoever delivers it."""

    kind: str
    filename: str
    header: List[str]
    total: int
    truncated: bool
    filters: Dict[str, Any]
    pages: Iterable[Any]
    row_for: Callable[[Any], Iterable[Any]]
    #: True when ``pages`` is an async generator, which the contact service is.
    is_async: bool = False

    @property
    def row_count(self) -> int:
        """How many rows the file will hold: the count, capped at MAX_ROWS."""
        return min(self.total, MAX_ROWS)


def _stamp() -> str:
    """The date in the filename: the day the export was built."""
    return datetime.now().strftime("%Y-%m-%d")


def pages(fetch: Callable[[int, int], List[Any]]) -> Iterable[List[Any]]:
    """Rows a page at a time, stopping at the cap."""
    skip = 0
    produced = 0
    while produced < MAX_ROWS:
        page = fetch(skip, min(PAGE, MAX_ROWS - produced))
        if not page:
            return
        produced += len(page)
        yield page
        if len(page) < PAGE:
            return
        skip += PAGE


async def pages_async(fetch: Callable[[int, int], Any]) -> Any:
    """The same, for the contact service, whose reads are async."""
    skip = 0
    produced = 0
    while produced < MAX_ROWS:
        page = await fetch(skip, min(PAGE, MAX_ROWS - produced))
        if not page:
            return
        produced += len(page)
        yield page
        if len(page) < PAGE:
            return
        skip += PAGE


async def contacts(
    db: Session, tenant_id: int, *, q: Optional[str] = None
) -> Dataset:
    """
    Every contact in the workspace, narrowed by the list's own search term.

    The company column is read out of the contact's custom fields rather than
    from a column of its own, and is blank when those fields are not a dict.
    The contact service's reads are async, which is why this dataset is the one
    that hands the deliverers a generator they have to await.
    """
    service = ContactService(db)

    async def fetch(skip: int, limit: int):
        return await service.list_contacts(
            tenant_id=tenant_id, skip=skip, limit=limit, q=q
        )

    total = await service.count_contacts(tenant_id, q=q)
    return Dataset(
        kind="contacts",
        filename=f"contacts-{_stamp()}.csv",
        header=CONTACT_HEADER,
        total=total,
        truncated=total > MAX_ROWS,
        filters={"q": q},
        pages=pages_async(fetch),
        row_for=lambda c: (
            c.id,
            c.name,
            c.email,
            c.phone,
            (c.custom_fields or {}).get("company")
            if isinstance(c.custom_fields, dict)
            else "",
            c.owner_id,
            c.created_at,
        ),
        is_async=True,
    )


def leads(
    db: Session,
    tenant_id: int,
    *,
    statuses: Optional[List[str]] = None,
    owner_id: Optional[int] = None,
    created_after: Optional[datetime] = None,
    q: Optional[str] = None,
) -> Dataset:
    """Every lead, narrowed by the same filters the leads list offers."""
    service = LeadService(db)
    safe_statuses = statuses if statuses else None

    def fetch(skip: int, limit: int):
        return service.list_leads(
            tenant_id=tenant_id,
            limit=limit,
            skip=skip,
            statuses=safe_statuses,
            owner_id=owner_id,
            created_after=created_after,
            q=q,
        )

    total = service.count_leads(
        tenant_id=tenant_id,
        statuses=safe_statuses,
        owner_id=owner_id,
        created_after=created_after,
        q=q,
    )
    return Dataset(
        kind="leads",
        filename=f"leads-{_stamp()}.csv",
        header=LEAD_HEADER,
        total=total,
        truncated=total > MAX_ROWS,
        filters={
            "statuses": safe_statuses,
            "owner_id": owner_id,
            "created_after": created_after.isoformat() if created_after else None,
            "q": q,
        },
        pages=pages(fetch),
        row_for=lambda l: (
            l.id,
            l.name,
            l.email,
            l.phone,
            l.status,
            l.owner_id,
            l.created_at,
        ),
    )


def deals(db: Session, tenant_id: int, *, q: Optional[str] = None) -> Dataset:
    """Every deal in the workspace, narrowed by the list's search term."""
    service = DealService(db)

    def fetch(skip: int, limit: int):
        return service.list_deals(tenant_id=tenant_id, limit=limit, skip=skip, q=q)

    total = service.count_deals(tenant_id, q=q)
    return Dataset(
        kind="deals",
        filename=f"deals-{_stamp()}.csv",
        header=DEAL_HEADER,
        total=total,
        truncated=total > MAX_ROWS,
        filters={"q": q},
        pages=pages(fetch),
        row_for=lambda d: (d.id, d.lead_id, d.value_cents, d.seller_id, d.created_at),
    )


def _invoice_line(invoice) -> Iterable[Any]:
    """
    One invoice as a CSV row.

    Paid and balance are worked out from the invoice's payments here rather than
    read from a column, so the three cannot disagree with each other. The
    recipient name falls back to the linked contact's name when the invoice does
    not carry one of its own.
    """
    paid = sum((Decimal(str(p.amount)) for p in (invoice.payments or [])), Decimal("0"))
    total = Decimal(str(invoice.total_amount or 0))
    return (
        invoice.id,
        invoice.contact_id,
        total,
        paid,
        total - paid,
        invoice.currency,
        invoice.status,
        invoice.due_date,
        invoice.created_at,
        invoice.invoice_number,
        invoice.financial_year,
        invoice.issued_at,
        invoice.place_of_supply_state_code,
        invoice.tax_treatment,
        invoice.subtotal,
        invoice.tax_total,
        invoice.cancelled_at,
        invoice.void_reason,
        invoice.recipient_name or (invoice.contact.name if invoice.contact else ""),
    )


def invoices(db: Session, tenant_id: int) -> Dataset:
    """Every invoice in the workspace, with the GST fields and its recipient."""
    service = FinanceService(db)

    def fetch(skip: int, limit: int):
        return service.list_invoices(tenant_id, skip, limit)

    total = service.count_invoices(tenant_id)
    return Dataset(
        kind="invoices",
        filename=f"invoices-{_stamp()}.csv",
        header=INVOICE_HEADER,
        total=total,
        truncated=total > MAX_ROWS,
        filters={},
        pages=pages(fetch),
        row_for=_invoice_line,
    )
