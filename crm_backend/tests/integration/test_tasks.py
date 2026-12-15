# tests/integration/test_tasks.py
"""
A thing to do, with a date on it: who may write one, who may close it, and what
the workspace is told afterwards.

The rules that matter are ownership and tenancy. A task belongs to the person who
will do it, so a colleague cannot close somebody else's work by accident; and a
task belongs to one workspace, so an id from another one is not found rather than
found and refused.
"""

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient

from app.models.audit import AuditLog
from app.models.crm import Contact
from app.models.task import Task

pytestmark = pytest.mark.asyncio


def _due_in(days: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


async def _create(client, headers, **body):
    payload = {"title": "Call the buyer back", "due_at": _due_in(2)}
    payload.update(body)
    return await client.post("/v1/api/tasks", json=payload, headers=headers)


async def test_a_task_written_down_belongs_to_its_writer(
    client: AsyncClient, make_workspace_user, headers_for, db_session
):
    owner = make_workspace_user(role="member", name="Owner")

    res = await _create(client, headers_for(owner))

    assert res.status_code == 201, res.text
    body = res.json()
    assert body["owner_id"] == owner.id
    assert body["created_by"] == owner.id
    assert body["status"] == "open"
    assert body["due_at"] is not None

    # It is on the list they will look at, and it is the only thing on it.
    listed = await client.get("/v1/api/tasks", params={"owner_id": owner.id}, headers=headers_for(owner))
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [body["id"]]

    # And the workspace trail says who wrote it down.
    audited = (
        db_session.query(AuditLog)
        .filter(AuditLog.entity == "Task", AuditLog.entity_id == body["id"], AuditLog.action == "create")
        .all()
    )
    assert len(audited) == 1
    assert audited[0].actor_id == owner.id


async def test_a_task_can_be_given_to_a_colleague(
    client: AsyncClient, make_workspace_user, headers_for
):
    writer = make_workspace_user(role="member", name="Writer")
    colleague = make_workspace_user(role="member", name="Colleague", tenant_id=writer.tenant_id)

    res = await _create(client, headers_for(writer), owner_id=colleague.id)

    assert res.status_code == 201, res.text
    assert res.json()["owner_id"] == colleague.id
    assert res.json()["created_by"] == writer.id


async def test_a_task_cannot_be_given_to_somebody_in_another_workspace(
    client: AsyncClient, make_workspace_user, headers_for
):
    writer = make_workspace_user(role="member", name="Writer")
    stranger = make_workspace_user(role="member", name="Stranger")  # its own workspace

    res = await _create(client, headers_for(writer), owner_id=stranger.id)

    assert res.status_code == 400, res.text
    assert "not in this workspace" in res.json()["detail"]


async def test_a_task_cannot_hang_off_another_workspace_contact(
    client: AsyncClient, make_workspace_user, headers_for, db_session
):
    writer = make_workspace_user(role="member", name="Writer")
    other = make_workspace_user(role="member", name="Other")  # its own workspace
    contact = Contact(tenant_id=other.tenant_id, name="Their Customer", phone="+919000001234", owner_id=other.id)
    db_session.add(contact)
    db_session.commit()

    res = await _create(client, headers_for(writer), contact_id=contact.id)

    assert res.status_code == 404, res.text
    assert "No such contact" in res.json()["detail"]


async def test_a_viewer_reads_tasks_and_writes_none(
    client: AsyncClient, make_workspace_user, headers_for, db_session
):
    member = make_workspace_user(role="member", name="Member")
    viewer = make_workspace_user(role="viewer", name="Viewer", tenant_id=member.tenant_id)

    created = await _create(client, headers_for(member))
    assert created.status_code == 201

    read = await client.get("/v1/api/tasks", headers=headers_for(viewer))
    assert read.status_code == 200
    assert [row["id"] for row in read.json()] == [created.json()["id"]]

    refused = await _create(client, headers_for(viewer), title="A viewer tries to write")
    assert refused.status_code == 403, refused.text


async def test_only_the_owner_or_an_admin_can_close_a_task(
    client: AsyncClient, make_workspace_user, headers_for
):
    owner = make_workspace_user(role="member", name="Owner")
    colleague = make_workspace_user(role="member", name="Colleague", tenant_id=owner.tenant_id)
    admin = make_workspace_user(role="admin", name="Admin", tenant_id=owner.tenant_id)

    task = (await _create(client, headers_for(owner))).json()

    refused = await client.post(f"/v1/api/tasks/{task['id']}/complete", headers=headers_for(colleague))
    assert refused.status_code == 403, refused.text
    assert "Only the person this task belongs to" in refused.json()["detail"]

    # The admin can, because a task whose owner has left still has to be closable.
    closed = await client.post(f"/v1/api/tasks/{task['id']}/complete", headers=headers_for(admin))
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "done"
    assert closed.json()["completed_at"] is not None


async def test_closing_a_task_twice_says_which_time_it_closed(
    client: AsyncClient, make_workspace_user, headers_for, db_session
):
    owner = make_workspace_user(role="member", name="Owner")
    task = (await _create(client, headers_for(owner))).json()

    first = await client.post(f"/v1/api/tasks/{task['id']}/complete", headers=headers_for(owner))
    assert first.status_code == 200
    second = await client.post(f"/v1/api/tasks/{task['id']}/complete", headers=headers_for(owner))

    assert second.status_code == 400, second.text
    assert "already done" in second.json()["detail"]

    row = db_session.query(Task).filter(Task.id == task["id"]).one()
    db_session.refresh(row)
    assert row.status == "done"


async def test_cancelling_keeps_the_row_and_records_it(
    client: AsyncClient, make_workspace_user, headers_for, db_session
):
    owner = make_workspace_user(role="member", name="Owner")
    task = (await _create(client, headers_for(owner))).json()

    cancelled = await client.post(f"/v1/api/tasks/{task['id']}/cancel", headers=headers_for(owner))
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"

    audited = (
        db_session.query(AuditLog)
        .filter(AuditLog.entity == "Task", AuditLog.entity_id == task["id"], AuditLog.action == "cancel")
        .all()
    )
    assert len(audited) == 1


async def test_the_due_list_for_one_record(
    client: AsyncClient, make_workspace_user, headers_for, db_session
):
    owner = make_workspace_user(role="member", name="Owner")
    first = Contact(tenant_id=owner.tenant_id, name="Asha", phone="+919000002222", owner_id=owner.id)
    second = Contact(tenant_id=owner.tenant_id, name="Bala", phone="+919000003333", owner_id=owner.id)
    db_session.add_all([first, second])
    db_session.commit()

    for_asha = (await _create(client, headers_for(owner), contact_id=first.id, title="Ask about the quote")).json()
    await _create(client, headers_for(owner), contact_id=second.id, title="Chase the balance")

    res = await client.get(
        "/v1/api/tasks",
        params={"record": "contact", "record_id": first.id},
        headers=headers_for(owner),
    )

    assert res.status_code == 200
    assert [row["id"] for row in res.json()] == [for_asha["id"]]


async def test_a_record_type_that_does_not_exist_is_refused(
    client: AsyncClient, make_workspace_user, headers_for
):
    owner = make_workspace_user(role="member", name="Owner")

    res = await client.get(
        "/v1/api/tasks", params={"record": "invoice", "record_id": 1}, headers=headers_for(owner)
    )

    assert res.status_code == 400, res.text


async def test_another_workspace_cannot_read_or_close_a_task(
    client: AsyncClient, make_workspace_user, headers_for
):
    owner = make_workspace_user(role="member", name="Owner")
    stranger = make_workspace_user(role="member", name="Stranger")  # its own workspace
    task = (await _create(client, headers_for(owner))).json()

    read = await client.get(f"/v1/api/tasks/{task['id']}", headers=headers_for(stranger))
    assert read.status_code == 404, read.text

    closed = await client.post(f"/v1/api/tasks/{task['id']}/complete", headers=headers_for(stranger))
    assert closed.status_code == 404, closed.text


async def test_reassigning_a_task_is_recorded_with_both_names(
    client: AsyncClient, make_workspace_user, headers_for, db_session
):
    owner = make_workspace_user(role="member", name="Owner")
    colleague = make_workspace_user(role="member", name="Colleague", tenant_id=owner.tenant_id)
    task = (await _create(client, headers_for(owner))).json()

    moved = await client.patch(
        f"/v1/api/tasks/{task['id']}",
        json={"owner_id": colleague.id, "title": "Call the buyer back tomorrow"},
        headers=headers_for(owner),
    )

    assert moved.status_code == 200, moved.text
    assert moved.json()["owner_id"] == colleague.id
    assert moved.json()["title"] == "Call the buyer back tomorrow"

    audited = (
        db_session.query(AuditLog)
        .filter(AuditLog.entity == "Task", AuditLog.entity_id == task["id"], AuditLog.action == "update")
        .one()
    )
    assert audited.changes["owner_id"] == {"old": owner.id, "new": colleague.id}
    assert audited.changes["title"]["new"] == "Call the buyer back tomorrow"


async def test_a_task_can_lose_its_date(
    client: AsyncClient, make_workspace_user, headers_for, db_session
):
    """
    Moving a reminder to "someday" is a real answer, and it is null.

    A reschedule that can only move a date forward is a reminder people stop
    writing: the thing they meant to do has slipped and they want it off today's
    list without closing it. Before this, an explicit null was indistinguishable
    from an omitted field, so the date could never be taken off.
    """
    owner = make_workspace_user(role="member")
    created = await _create(client, headers_for(owner))
    assert created.status_code == 201, created.text
    task_id = created.json()["id"]
    assert created.json()["due_at"] is not None

    res = await client.patch(
        f"/v1/api/tasks/{task_id}", json={"due_at": None}, headers=headers_for(owner)
    )

    assert res.status_code == 200, res.text
    assert res.json()["due_at"] is None
    db_session.expire_all()
    assert db_session.get(Task, task_id).due_at is None


async def test_omitting_the_date_leaves_it_alone(
    client: AsyncClient, make_workspace_user, headers_for
):
    """A patch that says nothing about the date must not clear it."""
    owner = make_workspace_user(role="member")
    created = await _create(client, headers_for(owner))
    task_id = created.json()["id"]
    before = created.json()["due_at"]

    res = await client.patch(
        f"/v1/api/tasks/{task_id}", json={"title": "Call the buyer again"}, headers=headers_for(owner)
    )

    assert res.status_code == 200, res.text
    assert res.json()["due_at"] == before
