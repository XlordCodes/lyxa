# tests/integration/test_task_reminders.py
"""
What is due, told to the person who has to do it.

The sweep is the half of the feature that makes a date mean something. These
tests hold the three rules that make it safe to run every day: only open tasks,
one notification per task per due date however often it runs, and the notification
belongs to the owner rather than to the workspace.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.models.crm import Contact
from app.models.notification import Notification
from app.models.task import Task
from app.tasks import task_reminders

pytestmark = pytest.mark.asyncio


def _task(db, tenant_id: int, owner_id: int, *, due_in_days: float, status: str = "open", **extra) -> Task:
    task = Task(
        tenant_id=tenant_id,
        owner_id=owner_id,
        created_by=owner_id,
        title=extra.pop("title", "Call the buyer back"),
        status=status,
        due_at=datetime.now(timezone.utc) + timedelta(days=due_in_days),
        completed_at=datetime.now(timezone.utc) if status == "done" else None,
        **extra,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def _notifications(db, tenant_id: int) -> list[Notification]:
    return (
        db.query(Notification)
        .filter(Notification.tenant_id == tenant_id, Notification.kind == task_reminders.KIND)
        .all()
    )


async def test_a_task_that_is_due_reaches_its_owner(make_workspace_user, db_session):
    owner = make_workspace_user(role="member", name="Owner")
    task = _task(db_session, owner.tenant_id, owner.id, due_in_days=-1)

    written = task_reminders.sweep(db_session)

    assert written == 1
    rows = _notifications(db_session, owner.tenant_id)
    assert len(rows) == 1
    assert rows[0].user_id == owner.id
    assert "Call the buyer back" in (rows[0].body or "")
    assert rows[0].link == "/tasks"
    assert (rows[0].dedupe_key or "").startswith(f"task:{task.id}:"), rows[0].dedupe_key


async def test_a_task_that_is_not_due_yet_is_left_alone(make_workspace_user, db_session):
    owner = make_workspace_user(role="member", name="Owner")
    _task(db_session, owner.tenant_id, owner.id, due_in_days=3)

    assert task_reminders.sweep(db_session) == 0
    assert _notifications(db_session, owner.tenant_id) == []


async def test_a_closed_task_is_not_chased(make_workspace_user, db_session):
    owner = make_workspace_user(role="member", name="Owner")
    _task(db_session, owner.tenant_id, owner.id, due_in_days=-2, status="done")
    _task(db_session, owner.tenant_id, owner.id, due_in_days=-2, status="cancelled")

    assert task_reminders.sweep(db_session) == 0


async def test_the_sweep_runs_twice_and_rings_once(make_workspace_user, db_session):
    owner = make_workspace_user(role="member", name="Owner")
    _task(db_session, owner.tenant_id, owner.id, due_in_days=-1)

    first = task_reminders.sweep(db_session)
    second = task_reminders.sweep(db_session)

    assert (first, second) == (1, 0)
    assert len(_notifications(db_session, owner.tenant_id)) == 1


async def test_the_notification_links_to_the_record_the_task_is_about(
    make_workspace_user, db_session
):
    owner = make_workspace_user(role="member", name="Owner")
    contact = Contact(
        tenant_id=owner.tenant_id, name="Asha", phone="+919000004444", owner_id=owner.id
    )
    db_session.add(contact)
    db_session.commit()
    _task(db_session, owner.tenant_id, owner.id, due_in_days=-1, contact_id=contact.id)

    task_reminders.sweep(db_session)

    row = _notifications(db_session, owner.tenant_id)[0]
    assert row.link == f"/contacts?contact={contact.id}"


async def test_one_workspace_does_not_see_another_workspaces_reminders(
    make_workspace_user, db_session
):
    first = make_workspace_user(role="member", name="First")
    second = make_workspace_user(role="member", name="Second")  # its own workspace
    _task(db_session, first.tenant_id, first.id, due_in_days=-1)

    task_reminders.sweep(db_session)

    assert len(_notifications(db_session, first.tenant_id)) == 1
    assert _notifications(db_session, second.tenant_id) == []


async def test_an_undated_task_is_never_a_reminder(make_workspace_user, db_session):
    owner = make_workspace_user(role="member", name="Owner")
    task = Task(
        tenant_id=owner.tenant_id,
        owner_id=owner.id,
        created_by=owner.id,
        title="Someday: ask about the renewal",
        status="open",
        due_at=None,
    )
    db_session.add(task)
    db_session.commit()

    assert task_reminders.sweep(db_session) == 0
