"""
Module: Export Jobs
Context: An export that outlives the request that asked for it

The streaming route is right for a workspace with a few thousand rows. A job is
for the workspace that would otherwise hold a connection open while fifty
thousand rows are read, and for the person who can come back to the file later.

The file lives under the storage root, under a name we chose, and the row is the
only thing that knows the name. Reading it is the download route's job: it checks
the workspace, refuses an expired job, and serves it as an attachment.

A job that fails keeps the reason on the row. The screen shows that sentence
rather than a generic failure, because "the export failed" tells nobody whether
to try again or to ask someone.
"""

from __future__ import annotations

from app.core.errors import Refusal

import asyncio
import csv
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.database import worker_session
from app.models.export_job import KINDS, ExportJob
from app.services import export_datasets, export_guard, file_store

logger = logging.getLogger(__name__)

#: How long a finished file stays fetchable. Long enough to finish what you were
#: doing, short enough that the disk does not fill with yesterday's exports.
EXPORT_TTL_HOURS = 24

#: A failure sentence shown to a person, not a stack trace.
#: The queue refused the job. Nothing will pick it up, so the row has to say so
#: rather than sit in "queued" for ever.
NOT_QUEUED_MESSAGE = (
    "The export could not be started because the background queue is not "
    "answering. Try again in a minute."
)

FAILED_MESSAGE = (
    "The export could not be built. Try again, and if it keeps failing tell "
    "whoever looks after this workspace."
)


def exports_root() -> Path:
    """The directory export files are written under, inside the file store's root."""
    root = file_store.storage_root() / "exports"
    root.mkdir(parents=True, exist_ok=True)
    return root


def path_for(job: ExportJob) -> Optional[Path]:
    """Where the job's file is, or None while it has not been written yet."""
    if not job.stored_name:
        return None
    return exports_root() / job.stored_name


def create(
    db: Session,
    tenant_id: int,
    *,
    kind: str,
    filters: Optional[Dict[str, Any]] = None,
    requested_by: Optional[int] = None,
) -> ExportJob:
    """The row, before any work has been done for it."""
    if kind not in KINDS:
        raise Refusal(f"kind must be one of {', '.join(KINDS)}")
    job = ExportJob(
        tenant_id=tenant_id,
        kind=kind,
        status="queued",
        filters=filters or {},
        requested_by=requested_by,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def _await(coro):
    """
    Run a coroutine from sync code.

    A Celery worker has no event loop, so ``asyncio.run`` is the whole story.
    A caller that already has a loop (the test harness, and any future async
    worker) cannot nest one, so the coroutine runs on a thread of its own
    instead of being skipped or deadlocking.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def build(db: Session, job: ExportJob) -> export_datasets.Dataset:
    """The rows this job covers, from the filters it was asked with."""
    filters = job.filters if isinstance(job.filters, dict) else {}
    if job.kind == "contacts":
        # The contact service is async; the worker is not.
        return _await(export_datasets.contacts(db, job.tenant_id, q=filters.get("q")))
    if job.kind == "leads":
        created_after = filters.get("created_after")
        if isinstance(created_after, str):
            created_after = datetime.fromisoformat(created_after)
        # The screen sends one status as a bare string; the service filters on a
        # list, and a string would be read one character at a time.
        statuses = filters.get("statuses")
        if isinstance(statuses, str):
            statuses = [statuses] if statuses else None
        return export_datasets.leads(
            db,
            job.tenant_id,
            statuses=statuses,
            owner_id=filters.get("owner_id"),
            created_after=created_after,
            q=filters.get("q"),
        )
    if job.kind == "deals":
        return export_datasets.deals(db, job.tenant_id, q=filters.get("q"))
    return export_datasets.invoices(db, job.tenant_id)


def _drain_sync(writer, dataset) -> None:
    for page in dataset.pages:
        for record in page:
            writer.writerow([export_datasets.cell(c) for c in dataset.row_for(record)])


async def _drain_async(writer, dataset) -> None:
    async for page in dataset.pages:
        for record in page:
            writer.writerow([export_datasets.cell(c) for c in dataset.row_for(record)])


def write_file(path: Path, dataset) -> int:
    """Write the file a page at a time, and say how many bytes it is."""
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(dataset.header)
        if dataset.is_async:
            _await(_drain_async(writer, dataset))
        else:
            _drain_sync(writer, dataset)
    return path.stat().st_size


def run(job_id: int, db: Optional[Session] = None) -> None:
    """
    Build one job's file. Called by the worker, with its own session.

    ``db`` is for tests, which hold the whole test inside one uncommitted
    transaction and so cannot be read by a second connection. The worker never
    passes it.

    The audit row is written here rather than when the job was asked for,
    because it carries the row count and whether the cap cut the file short, and
    neither is known until the rows have been read.
    """
    owns_session = db is None
    session = db if db is not None else worker_session()
    db = session
    try:
        job = db.query(ExportJob).filter(ExportJob.id == job_id).first()
        if job is None:
            logger.warning(f"Export job {job_id} is not in the database; nothing to build.")
            return
        if job.status != "queued":
            # A retry or a duplicate delivery of the same job: the file it
            # already produced is the answer, and rebuilding it would overwrite
            # a file somebody may be downloading.
            logger.info(f"Export job {job_id} is {job.status}; not rebuilding it.")
            return

        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        db.commit()

        path = None
        try:
            dataset = build(db, job)
            stored_name = f"{uuid.uuid4().hex}.csv"
            path = exports_root() / stored_name
            byte_size = write_file(path, dataset)

            job.stored_name = stored_name
            job.byte_size = byte_size
            job.row_count = dataset.row_count
            job.truncated = dataset.truncated
            job.status = "ready"
            job.finished_at = datetime.now(timezone.utc)
            job.expires_at = job.finished_at + timedelta(hours=EXPORT_TTL_HOURS)
            db.commit()

            export_guard.record(
                db,
                tenant_id=job.tenant_id,
                actor_id=job.requested_by,
                dataset=job.kind,
                row_count=dataset.row_count,
                truncated=dataset.truncated,
                filters=job.filters if isinstance(job.filters, dict) else {},
            )
        except Exception as exc:  # noqa: BLE001 - the reason goes on the row
            db.rollback()
            if path is not None and path.exists():
                path.unlink(missing_ok=True)
            job = db.query(ExportJob).filter(ExportJob.id == job_id).first()
            if job is not None:
                job.status = "failed"
                job.error = FAILED_MESSAGE
                job.finished_at = datetime.now(timezone.utc)
                db.commit()
            logger.exception(f"Export job {job_id} failed: {exc}")
    finally:
        if owns_session:
            session.close()


def mark_failed(db: Session, job: ExportJob, message: str) -> None:
    """Record that a job will not be built, in words the person can act on."""
    job.status = "failed"
    job.error = message
    job.finished_at = datetime.now(timezone.utc)
    db.commit()


def read(db: Session, tenant_id: int, job_id: int) -> Optional[ExportJob]:
    """One job, inside the caller's workspace or not at all."""
    return (
        db.query(ExportJob)
        .filter(ExportJob.id == job_id, ExportJob.tenant_id == tenant_id)
        .first()
    )


def is_expired(job: ExportJob, now: Optional[datetime] = None) -> bool:
    """Whether the file has outlived its window. No expiry at all means it has not."""
    if job.expires_at is None:
        return False
    moment = now or datetime.now(timezone.utc)
    expires = job.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return expires <= moment


def discard(job: ExportJob) -> None:
    """Delete a job's file. The row stays, so the record of asking stays."""
    path = path_for(job)
    if path is not None and path.exists():
        path.unlink(missing_ok=True)
    job.stored_name = None
