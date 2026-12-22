# app/tasks/retention_tasks.py
"""
Delete messages past each workspace's retention window.

A workspace that sets ``message_retention_days`` is saying how long it keeps
WhatsApp history. This is the job that makes that true: once a day it walks the
workspaces that set a window and deletes the messages older than it, with their
receipts, the AI's suggested replies and the vectors built from them.

Two rules it holds to:

- A workspace that never set a window keeps everything. Null is not zero, and a
  job that treated it as zero would erase every message in the product the first
  time it ran.
- A conversation is deleted only once it has no messages left. An empty thread
  with no history is litter in the inbox; a thread that still has newer messages
  is the customer's history and stays.

It runs as a cross-tenant worker session, because it is handed no tenant: the
list of workspaces with a window is itself the work.
"""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.celery_app import celery_app
from app.database import worker_session
from app.models.activity import Activity
from app.models.ai_call import AiCall
from app.models.chat import ChatMessage, Conversation
from app.models.embedding import SOURCE_ACTIVITY, SOURCE_CHAT_MESSAGE, Embedding
from app.models.extensions import MessageStatus, ReplySuggestion
from app.models.tenant import Tenant
from app.services import inbound_media, message_tombstones

logger = logging.getLogger(__name__)


def prune_workspace(db: Session, tenant: Tenant, now: datetime | None = None) -> dict:
    """
    Delete one workspace's messages older than its window.

    Returns the counts, so the caller can log what happened per workspace rather
    than one number for the whole run.
    """
    days = tenant.message_retention_days
    if not days:
        return {"tenant_id": tenant.id, "skipped": "no retention window"}

    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)

    message_ids = [
        row[0]
        for row in db.query(ChatMessage.id)
        .filter(ChatMessage.tenant_id == tenant.id, ChatMessage.created_at < cutoff)
        .all()
    ]

    removed = {
        "tenant_id": tenant.id,
        "cutoff": cutoff.isoformat(),
        "messages": 0,
        "statuses": 0,
        "suggestions": 0,
        "embeddings": 0,
        "conversations": 0,
        "files": 0,
    }
    if not message_ids:
        return removed

    # The files that came with them, off the volume as well as out of the
    # table: a retention window that deletes the message and keeps the photo is
    # the same failure as an erasure that does.
    removed["files"] = inbound_media.erase_for_messages(db, tenant.id, message_ids)

    # The ids stay used here too: a message aged out is gone, and a redelivery of
    # it must not put it back.
    pruned = (
        db.query(ChatMessage.message_id, ChatMessage.message_type)
        .filter(ChatMessage.tenant_id == tenant.id, ChatMessage.id.in_(message_ids))
        .all()
    )
    message_tombstones.record(db, tenant.id, [(row[0], row[1]) for row in pruned])

    removed["statuses"] = (
        db.query(MessageStatus)
        .filter(MessageStatus.message_id.in_(message_ids))
        .delete(synchronize_session=False)
    )
    removed["suggestions"] = (
        db.query(ReplySuggestion)
        .filter(ReplySuggestion.message_id.in_(message_ids))
        .delete(synchronize_session=False)
    )
    removed["embeddings"] = (
        db.query(Embedding)
        .filter(
            Embedding.tenant_id == tenant.id,
            Embedding.source_type == SOURCE_CHAT_MESSAGE,
            Embedding.source_id.in_(message_ids),
        )
        .delete(synchronize_session=False)
    )
    removed["messages"] = (
        db.query(ChatMessage)
        .filter(ChatMessage.tenant_id == tenant.id, ChatMessage.id.in_(message_ids))
        .delete(synchronize_session=False)
    )

    # A thread is litter only once nothing is left in it.
    emptied = [
        row[0]
        for row in db.query(Conversation.id)
        .filter(Conversation.tenant_id == tenant.id)
        .all()
        if not db.query(ChatMessage.id)
        .filter(ChatMessage.conversation_id == row[0])
        .first()
    ]
    if emptied:
        removed["conversations"] = (
            db.query(Conversation)
            .filter(Conversation.tenant_id == tenant.id, Conversation.id.in_(emptied))
            .delete(synchronize_session=False)
        )

    db.commit()
    return removed


def prune_all(db: Session) -> dict:
    """
    Every workspace with a window, pruned.

    Takes its session so a test can hand it one, the way embed_missing does;
    the Celery task below is the thin wrapper that opens the worker session.
    """
    tenants = (
        db.query(Tenant)
        .filter(Tenant.message_retention_days.isnot(None))
        .all()
    )
    results = []
    for tenant in tenants:
        try:
            counts = prune_workspace(db, tenant)
            results.append(counts)
            logger.info(f"Retention prune for workspace {tenant.id}: {counts}")
        except Exception as exc:  # one broken workspace must not stop the rest
            db.rollback()
            logger.error(f"Retention prune failed for workspace {tenant.id}: {exc}")
            results.append({"tenant_id": tenant.id, "error": str(exc)})

    activity_tenants = (
        db.query(Tenant)
        .filter(Tenant.activity_retention_days.isnot(None))
        .all()
    )
    activity_results = []
    for tenant in activity_tenants:
        try:
            counts = prune_activities(db, tenant)
            activity_results.append(counts)
            logger.info(f"Activity retention for workspace {tenant.id}: {counts}")
        except Exception as exc:  # one broken workspace must not stop the rest
            db.rollback()
            logger.error(f"Activity retention failed for workspace {tenant.id}: {exc}")
            activity_results.append({"tenant_id": tenant.id, "error": str(exc)})

    total = sum(r.get("messages", 0) for r in results)
    activities = sum(r.get("activities", 0) for r in activity_results)
    logger.info(
        f"Retention prune finished: {total} message(s) and {activities} activity row(s) "
        f"across {len(results)} + {len(activity_results)} workspace(s)"
    )
    return {
        "workspaces": results,
        "activity_workspaces": activity_results,
        "messages_removed": total,
        "activities_removed": activities,
    }


def prune_activities(db: Session, tenant: Tenant, now: datetime | None = None) -> dict:
    """
    Delete one workspace's captured activity older than its window.

    Measured from ``occurred_at``, the date the thing happened: an email from two
    years ago forwarded today is two years old, and a workspace that keeps a year
    should not keep it because it arrived this morning. The vector built from
    each activity goes with it.
    """
    days = tenant.activity_retention_days
    if not days:
        return {"tenant_id": tenant.id, "skipped": "no activity window"}

    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)

    activity_ids = [
        row[0]
        for row in db.query(Activity.id)
        .filter(Activity.tenant_id == tenant.id, Activity.occurred_at < cutoff)
        .all()
    ]
    removed = {"tenant_id": tenant.id, "cutoff": cutoff.isoformat(), "activities": 0, "embeddings": 0}
    if not activity_ids:
        return removed

    removed["embeddings"] = (
        db.query(Embedding)
        .filter(
            Embedding.tenant_id == tenant.id,
            Embedding.source_type == SOURCE_ACTIVITY,
            Embedding.source_id.in_(activity_ids),
        )
        .delete(synchronize_session=False)
    )
    removed["activities"] = (
        db.query(Activity)
        .filter(Activity.tenant_id == tenant.id, Activity.id.in_(activity_ids))
        .delete(synchronize_session=False)
    )
    db.commit()
    return removed


def expire_ai_context(db: Session, now: datetime | None = None) -> dict:
    """
    Clear the personal half of every assistant call past its window.

    The audit half stays: tenant, user, function, arguments shape (the keys, in
    the row's outcome), row count, latency and outcome are what make an answer
    traceable. The question text, the arguments themselves and the error text go,
    because they are the customer's words and the records they named.
    """
    now = now or datetime.now(timezone.utc)
    cleared = (
        db.query(AiCall)
        .filter(
            AiCall.expires_at.isnot(None),
            AiCall.expires_at <= now,
            AiCall.personal_expired_at.is_(None),
            or_(
                AiCall.question.isnot(None),
                AiCall.arguments.isnot(None),
                AiCall.error.isnot(None),
            ),
        )
        .update(
            {
                AiCall.question: None,
                AiCall.arguments: None,
                AiCall.error: None,
                AiCall.personal_expired_at: now,
            },
            synchronize_session=False,
        )
    )
    db.commit()
    logger.info(f"Assistant context expiry: cleared {cleared} row(s) as of {now.isoformat()}")
    return {"rows_cleared": cleared, "as_of": now.isoformat()}


@celery_app.task(name="expire_ai_context")
def expire_ai_context_task() -> dict:
    """Once a day, alongside the retention prune."""
    db = worker_session()
    try:
        return expire_ai_context(db)
    finally:
        db.close()


def sweep_expired_exports(db: Session, now: datetime | None = None) -> dict:
    """
    Delete the files of exports nobody can download any more.

    The row stays and keeps its row count: "you exported 12,000 contacts on
    Tuesday" is a fact worth keeping, and the file itself is the part that does
    not need to live on disk for a week.
    """
    from app.models.export_job import ExportJob
    from app.services import export_jobs

    moment = now or datetime.now(timezone.utc)
    jobs = (
        db.query(ExportJob)
        .filter(ExportJob.stored_name.isnot(None), ExportJob.expires_at <= moment)
        .all()
    )
    freed = 0
    for job in jobs:
        path = export_jobs.path_for(job)
        if path is not None and path.exists():
            freed += path.stat().st_size
            path.unlink(missing_ok=True)
        job.stored_name = None
    db.commit()
    return {"exports": len(jobs), "bytes_freed": freed}


@celery_app.task(name="sweep_expired_exports")
def sweep_expired_exports_task() -> dict:
    """Once a day, with the other retention sweeps."""
    db = worker_session()
    try:
        return sweep_expired_exports(db)
    finally:
        db.close()


@celery_app.task(name="prune_messages_past_retention")
def prune_messages_past_retention() -> dict:
    """Once a day: delete messages older than each workspace's window."""
    db = worker_session()
    try:
        return prune_all(db)
    finally:
        db.close()


@celery_app.task(name="sweep_half_written_files")
def sweep_half_written_files() -> dict:
    """
    Once a day: remove the half-written files a killed upload left behind.

    A document is written beside its name and moved into place after its row is
    committed, so a process that dies mid-write leaves a ``.part`` file that no
    row names. Nothing that deletes by row can reach it - not the download
    route, not retention, not erasure - so time is what removes it.
    """
    from app.services import file_store

    return {"removed": file_store.sweep_partials()}
