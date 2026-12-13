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
from app.services import export_datasets, export_guard

router = APIRouter()

# A cap with a name. A runaway export fails honestly, in the header, instead of
# quietly taking the worker's memory with it.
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


def _deliver(dataset, db, current_user, db_session_note=None) -> Response:
    """Count what it costs, write it down, then stream the pages out."""
    export_guard.consume(current_user.tenant_id)
    export_guard.record(
        db,
        tenant_id=current_user.tenant_id,
        actor_id=current_user.id,
        dataset=dataset.kind,
        row_count=dataset.row_count,
        truncated=dataset.truncated,
        filters=dataset.filters,
    )
    return _csv_response(
        dataset.filename,
        dataset.header,
        dataset.pages,
        dataset.row_for,
        dataset.truncated,
    )


# --- Contacts -------------------------------------------------------------


@router.get("/contacts/export")
async def export_contacts(
    q: Optional[str] = Query(None, description="Search name, email, phone or company"),
    current_user: User = Depends(require_viewer()),
    db: Session = Depends(get_db),
):
    """The contact list as CSV, with the same search filter as the screen."""
    dataset = await export_datasets.contacts(db, current_user.tenant_id, q=q)
    return _deliver(dataset, db, current_user)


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
    dataset = export_datasets.leads(
        db,
        current_user.tenant_id,
        statuses=statuses,
        owner_id=owner_id,
        created_after=created_after,
        q=q,
    )
    return _deliver(dataset, db, current_user)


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
    dataset = export_datasets.deals(db, current_user.tenant_id, q=q)
    return _deliver(dataset, db, current_user)


# --- Invoices -------------------------------------------------------------


@router.get("/finance/invoices/export", dependencies=[Depends(require_module("finance"))])
def export_invoices(
    current_user: User = Depends(require_viewer()),
    db: Session = Depends(get_db),
):
    """The invoice list as CSV, with paid and outstanding worked out per row."""
    dataset = export_datasets.invoices(db, current_user.tenant_id)
    return _deliver(dataset, db, current_user)
