# app/tasks/task_reminders.py
"""
Tell people what is due today.

A task with a date on it is only useful if something reads the date. Once a day
this walks every workspace's open tasks whose date has arrived and puts one
notification on the owner's bell, with a link to whatever the task is about.

Three rules:

- Only open tasks. A done or cancelled task that is overdue is history.
- One notification per task per due date, enforced by the notification's dedupe
  key rather than by a flag on the task: a retried sweep, or a sweep that runs
  twice because the beat fired twice, must not ring the bell twice.
- A workspace whose tasks nobody owns is not an error: the owner foreign key
  cascades, so those tasks are already gone.

It runs as a cross-tenant worker session, because it is handed no tenant: the
list of due tasks across all workspaces is itself the work.
"""

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.celery_app import celery_app
from app.database import worker_session
from app.models.task import Task
from app.services.notifications import notify

logger = logging.getLogger(__name__)

KIND = "task_due"


def _link_for(task: Task) -> str:
    """Where the bell's line goes: the record the task is about, or the list."""
    if task.contact_id is not None:
        return f"/contacts?contact={task.contact_id}"
    if task.deal_id is not None:
        return f"/deals?deal={task.deal_id}"
    if task.lead_id is not None:
        return f"/pipeline?lead={task.lead_id}"
    if task.conversation_id is not None:
        return f"/inbox?thread={task.conversation_id}"
    return "/tasks"


def _body_for(task: Task, now: datetime) -> str:
    due = task.due_at
    if due is None:  # pragma: no cover - the query filters these out
        return task.title
    if due.tzinfo is None:
        due = due.replace(tzinfo=timezone.utc)
    days = (now - due).days
    if days <= 0:
        return f"Due today: {task.title}"
    if days == 1:
        return f"Due yesterday: {task.title}"
    return f"Due {days} days ago: {task.title}"


def due_tasks(db: Session, now: datetime) -> list[Task]:
    """Open tasks whose date has arrived, oldest first."""
    return list(
        db.execute(
            select(Task)
            .where(
                Task.status == "open",
                Task.due_at.isnot(None),
                Task.due_at <= now,
            )
            .order_by(Task.due_at.asc())
        ).scalars()
    )


def sweep(db: Session, now: datetime | None = None) -> int:
    """
    Write one notification per due task. Returns how many were written.

    The count is what the test asserts on and what the log line carries: a sweep
    that wrote nothing is a fact worth being able to see.
    """
    moment = now or datetime.now(timezone.utc)
    written = 0
    for task in due_tasks(db, moment):
        due_stamp = task.due_at.date().isoformat() if task.due_at else "none"
        wrote = notify(
            tenant_id=task.tenant_id,
            user_ids=[task.owner_id],
            kind=KIND,
            title="A task is due",
            body=_body_for(task, moment),
            link=_link_for(task),
            dedupe_key=f"task:{task.id}:{due_stamp}",
            session=db,
        )
        if wrote:
            written += 1
    logger.info("task reminders written: %s", written)
    return written


@celery_app.task(name="notify_due_tasks")
def notify_due_tasks() -> int:
    """The daily beat. One worker session for the whole sweep."""
    db = worker_session()
    try:
        return sweep(db)
    finally:
        db.close()
