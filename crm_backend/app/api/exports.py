# app/api/exports.py
"""
Module: CSV exports for the list screens.

Server-side, for two reasons. A large export should not have to be assembled in
the browser, and the file should hold exactly the rows the screen is showing.
Each endpoint therefore calls the same service method as the list beside it,
with the same filters, and takes the tenant from the caller rather than from the
request, so scope cannot be widened by asking for a file instead of a page.
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Callable, Iterable, List, Optional

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.auth import User
from app.core.module_gate import require_module
from app.core.permissions import require_viewer
from app.services import export_guard
from app.services.contact_service import ContactService
from app.services.deal_service import DealService
from app.services.finance_service import FinanceService
from app.services.lead_service import LeadService

router = APIRouter()

# Rows per service call: big enough that an ordinary workspace is one round
# trip, small enough that a huge one does not hold every ORM object at once.
PAGE = 500

# A cap with a name. A runaway export fails honestly, in the header, instead of
# quietly taking the worker's memory with it.
MAX_ROWS = 50000
TRUNCATED_HEADER = "X-Export-Truncated"


# A spreadsheet evaluates a cell that begins with one of these, so a contact
# named "=HYPERLINK(...)" becomes a live formula in the reviewer's sheet. The
# leading apostrophe is the spreadsheet convention for "this is text" and is
# not displayed.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: Any) -> Any:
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


def _csv_response(
    filename: str,
    header: List[str],
    pages: Iterable[Iterable[Any]],
    row_for: Callable[[Any], Iterable[Any]],
    truncated: bool,
) -> Response:
    """
    The file, one page at a time.

    Nothing here holds the whole export: a page of rows is fetched, written into
    the response, and dropped before the next one is asked for. Before this, a
    fifty-thousand row export was fifty thousand ORM objects in memory plus the
    entire file as one string, which is what a busy workspace would have hit
    first.

    The truncation flag has to be known before the body starts, so the caller
    counts first and passes it in.
    """
    def _write_page(writer, buf, page):
        buf.seek(0)
        buf.truncate(0)
        for record in page:
            writer.writerow([_cell(cell) for cell in row_for(record)])
        return buf.getvalue().encode()

    if hasattr(pages, "__aiter__"):
        # The contact service is async, so its pages arrive from the event loop
        # and the body has to be async with them.
        async def _async_body():
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(header)
            yield buf.getvalue().encode()
            async for page in pages:
                yield _write_page(writer, buf, page)

        body = _async_body()
    else:
        # The other services read with a blocking session. A sync iterator is
        # run in a worker thread by StreamingResponse, so those reads stay off
        # the event loop instead of blocking every other request.
        def _sync_body():
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(header)
            yield buf.getvalue().encode()
            for page in pages:
                yield _write_page(writer, buf, page)

        body = _sync_body()

    return StreamingResponse(
        body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            TRUNCATED_HEADER: "1" if truncated else "0",
            # The browser has to be able to read the filename and the truncation
            # flag, and a cross-origin response hides both by default.
            "Access-Control-Expose-Headers": f"Content-Disposition, {TRUNCATED_HEADER}",
        },
    )


def _pages(fetch: Callable[[int, int], List[Any]]):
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


async def _pages_async(fetch: Callable[[int, int], Any]):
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


def _stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d")


# --- Contacts -------------------------------------------------------------


@router.get("/contacts/export")
async def export_contacts(
    q: Optional[str] = Query(None, description="Search name, email, phone or company"),
    current_user: User = Depends(require_viewer()),
    db: Session = Depends(get_db),
):
    """The contact list as CSV, with the same search filter as the screen."""
    export_guard.consume(current_user.tenant_id)
    service = ContactService(db)

    async def fetch(skip: int, limit: int):
        return await service.list_contacts(
            tenant_id=current_user.tenant_id, skip=skip, limit=limit, q=q
        )

    total = await service.count_contacts(current_user.tenant_id, q=q)
    truncated = total > MAX_ROWS
    export_guard.record(
        db,
        tenant_id=current_user.tenant_id,
        actor_id=current_user.id,
        dataset="contacts",
        row_count=min(total, MAX_ROWS),
        truncated=truncated,
        filters={"q": q},
    )
    return _csv_response(
        f"contacts-{_stamp()}.csv",
        ["id", "name", "email", "phone", "company", "owner_id", "created_at"],
        _pages_async(fetch),
        lambda c: (
            c.id,
            c.name,
            c.email,
            c.phone,
            (c.custom_fields or {}).get("company") if isinstance(c.custom_fields, dict) else "",
            c.owner_id,
            c.created_at,
        ),
        truncated,
    )


# --- Leads ----------------------------------------------------------------


@router.get("/leads/export", dependencies=[Depends(require_module("leads"))])
def export_leads(
    statuses: Optional[List[str]] = Query(default=None, alias="statuses"),
    owner_id: Optional[int] = Query(default=None),
    created_after: Optional[datetime] = Query(default=None),
    q: Optional[str] = Query(default=None, description="Search name, email or phone"),
    current_user: User = Depends(require_viewer()),
    db: Session = Depends(get_db),
):
    """The pipeline's leads as CSV, with the same filters as the pipeline."""
    export_guard.consume(current_user.tenant_id)
    header = ["id", "name", "email", "phone", "status", "owner_id", "created_at"]
    service = LeadService(db)
    safe_statuses = statuses if statuses else None

    def fetch(skip: int, limit: int):
        return service.list_leads(
            tenant_id=current_user.tenant_id,
            limit=limit,
            skip=skip,
            statuses=safe_statuses,
            owner_id=owner_id,
            created_after=created_after,
            q=q,
        )

    total = service.count_leads(
        tenant_id=current_user.tenant_id,
        statuses=safe_statuses,
        owner_id=owner_id,
        created_after=created_after,
        q=q,
    )
    truncated = total > MAX_ROWS
    export_guard.record(
        db,
        tenant_id=current_user.tenant_id,
        actor_id=current_user.id,
        dataset="leads",
        row_count=min(total, MAX_ROWS),
        truncated=truncated,
        filters={
            "statuses": safe_statuses,
            "owner_id": owner_id,
            "created_after": created_after.isoformat() if created_after else None,
            "q": q,
        },
    )
    return _csv_response(
        f"leads-{_stamp()}.csv",
        header,
        _pages(fetch),
        lambda l: (l.id, l.name, l.email, l.phone, l.status, l.owner_id, l.created_at),
        truncated,
    )


# --- Deals ----------------------------------------------------------------


@router.get("/deals/export", dependencies=[Depends(require_module("deals"))])
def export_deals(
    q: Optional[str] = Query(None, description="Search the deal's lead: name, email or phone"),
    current_user: User = Depends(require_viewer()),
    db: Session = Depends(get_db),
):
    """
    Closed deals as CSV, with the same search filter as the deals list.

    Deals carry no currency of their own: the amount is in the workspace's
    currency, so the column is cents and the header says so rather than putting
    a symbol on a number nobody checked.
    """
    export_guard.consume(current_user.tenant_id)
    header = ["id", "lead_id", "value_cents", "seller_id", "created_at"]
    service = DealService(db)

    def fetch(skip: int, limit: int):
        return service.list_deals(
            tenant_id=current_user.tenant_id, limit=limit, skip=skip, q=q
        )

    total = service.count_deals(current_user.tenant_id, q=q)
    truncated = total > MAX_ROWS
    export_guard.record(
        db,
        tenant_id=current_user.tenant_id,
        actor_id=current_user.id,
        dataset="deals",
        row_count=min(total, MAX_ROWS),
        truncated=truncated,
        filters={"q": q},
    )
    return _csv_response(
        f"deals-{_stamp()}.csv",
        header,
        _pages(fetch),
        lambda d: (d.id, d.lead_id, d.value_cents, d.seller_id, d.created_at),
        truncated,
    )


# --- Invoices -------------------------------------------------------------


@router.get("/finance/invoices/export", dependencies=[Depends(require_module("finance"))])
def export_invoices(
    current_user: User = Depends(require_viewer()),
    db: Session = Depends(get_db),
):
    """The invoice list as CSV, with paid and outstanding worked out per row."""
    export_guard.consume(current_user.tenant_id)
    header = [
        "id",
        "contact_id",
        "total_amount",
        "amount_paid",
        "balance",
        "currency",
        "status",
        "due_date",
        "created_at",
    ]
    service = FinanceService(db)

    def fetch(skip: int, limit: int):
        return service.list_invoices(current_user.tenant_id, skip, limit)

    total = service.count_invoices(current_user.tenant_id)
    truncated = total > MAX_ROWS
    export_guard.record(
        db,
        tenant_id=current_user.tenant_id,
        actor_id=current_user.id,
        dataset="invoices",
        row_count=min(total, MAX_ROWS),
        truncated=truncated,
        filters={},
    )

    def line(invoice):
        paid = sum(
            (Decimal(str(p.amount)) for p in (invoice.payments or [])), Decimal("0")
        )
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
        )

    return _csv_response(
        f"invoices-{_stamp()}.csv",
        header,
        _pages(fetch),
        line,
        truncated,
    )
