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
import logging
import io
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Callable, Iterable, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.auth import User
from app.core.config import settings
from app.core.module_gate import require_module
from app.core.permissions import require_member, require_viewer
from app.schemas.export_jobs import ExportJobResponse, ExportJobStart
from app.services import export_datasets, export_guard, export_jobs, module_service
from app.tasks.export_tasks import build_export_job
from app.services.export_datasets import cell as _cell

logger = logging.getLogger(__name__)

router = APIRouter()

# A cap with a name. A runaway export fails honestly, in the header, instead of
# quietly taking the worker's memory with it.
TRUNCATED_HEADER = "X-Export-Truncated"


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
    """Refuse if there is no allowance, count it, write it down, then stream."""
    # Checked before a page is read: the dataset's pages are lazy, so refusing
    # here costs no query.
    export_guard.check(current_user.tenant_id)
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
# A viewer is read-only, and handing them the whole customer list as a file
# defeats the role: everything the workspace knows about its customers, in one
# download, by an account that may not edit a single row. Export is a member's
# action.
async def export_contacts(
    q: Optional[str] = Query(None, description="Search name, email, phone or company"),
    current_user: User = Depends(require_member()),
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
    current_user: User = Depends(require_member()),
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
    current_user: User = Depends(require_member()),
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
    current_user: User = Depends(require_member()),
    db: Session = Depends(get_db),
):
    """The invoice list as CSV, with paid and outstanding worked out per row."""
    dataset = export_datasets.invoices(db, current_user.tenant_id)
    return _deliver(dataset, db, current_user)


# --- Background jobs ------------------------------------------------------


#: A job is the same dataset as the route above it, so the module gate is the
#: same one, checked here because one route serves all four kinds.
MODULE_FOR_KIND = {"leads": "leads", "deals": "deals", "invoices": "finance"}


@router.post("/exports/jobs", response_model=ExportJobResponse, status_code=201)
def start_export_job(
    payload: ExportJobStart,
    # A job writes a row and spends the workspace's hourly export allowance, so
    # it is a write even though what it produces is a file to read.
    current_user: User = Depends(require_member()),
    db: Session = Depends(get_db),
):
    """
    Build an export and answer with the job.

    With a worker behind this deployment the row is queued and the screen polls
    it. With no worker - which is what a single instance ships as - the file is
    built here, in this request, and the answer comes back ready: a job row that
    nothing will ever pick up is a promise to the person who asked for the file.

    The hourly allowance is taken before the rows are read, so a workspace over
    its limit does not make the database assemble a file it will not receive,
    and it is given back when the job turns out to have nowhere to run.
    """
    module = MODULE_FOR_KIND.get(payload.kind)
    if module and not module_service.is_enabled(db, current_user.tenant_id, module):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"The {module} module is not switched on for this workspace.",
        )

    # Refused here if the workspace has no allowance; counted once the export has
    # actually happened, so a refusal or a failure costs nothing.
    export_guard.check(current_user.tenant_id)
    job = export_jobs.create(
        db,
        current_user.tenant_id,
        kind=payload.kind,
        filters=payload.filters,
        requested_by=current_user.id,
    )

    if not settings.EVENT_BUS_BROKER_ENABLED:
        # No worker is running, so this request is the worker. It writes the
        # file, the row ends up ready or failed with its sentence, and the
        # screen downloads it without polling anything.
        export_jobs.run(job.id, db=db)
        db.refresh(job)
        if job.status == "ready":
            export_guard.consume(current_user.tenant_id)
        return job

    try:
        build_export_job.delay(job.id)
    except Exception:  # noqa: BLE001 - the row is the record, so it says so
        # The row exists. Leaving it queued would promise a file nothing is
        # building, so the failure goes on the row, the screen shows the
        # sentence, and the allowance is given back because no export happened.
        logger.exception(f"Export job {job.id} could not be queued")
        export_jobs.mark_failed(db, job, export_jobs.NOT_QUEUED_MESSAGE)
    else:
        # The queue took it, so this export is going to happen.
        export_guard.consume(current_user.tenant_id)
    return job


@router.get("/exports/jobs/{job_id}", response_model=ExportJobResponse)
def get_export_job(
    job_id: int,
    current_user: User = Depends(require_viewer()),
    db: Session = Depends(get_db),
):
    """How the export is getting on, or how it ended."""
    job = export_jobs.read(db, current_user.tenant_id, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="No such export.")
    return job


@router.get("/exports/jobs/{job_id}/download")
def download_export_job(
    job_id: int,
    current_user: User = Depends(require_viewer()),
    db: Session = Depends(get_db),
):
    """
    The finished file, as an attachment.

    Expired jobs are gone: the file is deleted by the sweep and refused here in
    the window before it runs. The row stays so the screen can say the export
    was made and has since been removed, rather than pretending it never was.
    """
    job = export_jobs.read(db, current_user.tenant_id, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="No such export.")
    if job.status != "ready":
        raise HTTPException(
            status_code=409, detail="That export is not ready to download yet."
        )
    if export_jobs.is_expired(job):
        raise HTTPException(
            status_code=410, detail="That export has expired. Run it again."
        )
    path = export_jobs.path_for(job)
    if path is None or not path.exists():
        raise HTTPException(
            status_code=410, detail="That export has expired. Run it again."
        )

    filename = f"{job.kind}-{job.created_at:%Y-%m-%d}.csv"
    return StreamingResponse(
        _read_file(path),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
            TRUNCATED_HEADER: "1" if job.truncated else "0",
            "Access-Control-Expose-Headers": f"Content-Disposition, {TRUNCATED_HEADER}",
        },
    )


def _read_file(path, chunk_size: int = 64 * 1024):
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                return
            yield chunk
