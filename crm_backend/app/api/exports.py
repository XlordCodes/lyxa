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
    rows: Iterable[Iterable[Any]],
    truncated: bool,
) -> Response:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    for row in rows:
        writer.writerow([_cell(cell) for cell in row])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            TRUNCATED_HEADER: "1" if truncated else "0",
            # The browser has to be able to read the filename and the truncation
            # flag, and a cross-origin response hides both by default.
            "Access-Control-Expose-Headers": f"Content-Disposition, {TRUNCATED_HEADER}",
        },
    )


def _collect(fetch: Callable[[int, int], List[Any]]) -> tuple[List[Any], bool]:
    """
    Every row the list call would return, page by page.

    Stops on a short page, which is the only signal the list endpoints give that
    there is nothing after it.
    """
    rows: List[Any] = []
    skip = 0
    while True:
        page = fetch(skip, PAGE)
        rows.extend(page)
        if len(page) < PAGE:
            return rows, False
        skip += PAGE
        if len(rows) >= MAX_ROWS:
            return rows[:MAX_ROWS], True


async def _collect_async(fetch: Callable[[int, int], Any]) -> tuple[List[Any], bool]:
    """Same as _collect, for the contact service, whose reads are async."""
    rows: List[Any] = []
    skip = 0
    while True:
        page = await fetch(skip, PAGE)
        rows.extend(page)
        if len(page) < PAGE:
            return rows, False
        skip += PAGE
        if len(rows) >= MAX_ROWS:
            return rows[:MAX_ROWS], True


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

    rows, truncated = await _collect_async(fetch)
    export_guard.record(
        db,
        tenant_id=current_user.tenant_id,
        actor_id=current_user.id,
        dataset="contacts",
        row_count=len(rows),
        truncated=truncated,
        filters={"q": q},
    )
    return _csv_response(
        f"contacts-{_stamp()}.csv",
        ["id", "name", "email", "phone", "company", "owner_id", "created_at"],
        (
            (
                c.id,
                c.name,
                c.email,
                c.phone,
                (c.custom_fields or {}).get("company") if isinstance(c.custom_fields, dict) else "",
                c.owner_id,
                c.created_at,
            )
            for c in rows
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

    rows, truncated = _collect(fetch)
    export_guard.record(
        db,
        tenant_id=current_user.tenant_id,
        actor_id=current_user.id,
        dataset="leads",
        row_count=len(rows),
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
        (
            (l.id, l.name, l.email, l.phone, l.status, l.owner_id, l.created_at)
            for l in rows
        ),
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

    rows, truncated = _collect(fetch)
    export_guard.record(
        db,
        tenant_id=current_user.tenant_id,
        actor_id=current_user.id,
        dataset="deals",
        row_count=len(rows),
        truncated=truncated,
        filters={"q": q},
    )
    return _csv_response(
        f"deals-{_stamp()}.csv",
        header,
        ((d.id, d.lead_id, d.value_cents, d.seller_id, d.created_at) for d in rows),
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

    rows, truncated = _collect(fetch)
    export_guard.record(
        db,
        tenant_id=current_user.tenant_id,
        actor_id=current_user.id,
        dataset="invoices",
        row_count=len(rows),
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
        f"invoices-{_stamp()}.csv", header, (line(i) for i in rows), truncated
    )
