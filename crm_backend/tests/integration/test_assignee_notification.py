# tests/integration/test_assignee_notification.py
"""
Telling the person a conversation landed on them.

Only a change of owner is news, never to the person who made the change, and the
bell is never allowed to cost the assignment it describes.
"""
from datetime import datetime, timezone

import pytest

from app.core.roles import ROLE_ADMIN, ROLE_MEMBER, ROLE_VIEWER
from app.models.chat import Conversation
from app.services.chat_service import ChatService

pytestmark = pytest.mark.asyncio


@pytest.fixture
def workspace(test_workspace):
    tenant, _roles = test_workspace
    return tenant


@pytest.fixture
def owner(make_workspace_user, workspace):
    return make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Owner")


@pytest.fixture
def member(make_workspace_user, workspace):
    return make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Member")


@pytest.fixture
def recorded(monkeypatch):
    """The notifications the assignment path asks for, without writing rows."""
    calls = []

    def _record(**kwargs):
        calls.append(kwargs)
        return True

    monkeypatch.setattr("app.services.notifications.notify", _record)
    return calls


def _thread(db_session, workspace, number="+919000000401", assignee=None):
    convo = Conversation(
        tenant_id=workspace.id,
        customer_number=number,
        last_message_at=datetime.now(timezone.utc),
        assigned_user_id=assignee,
    )
    db_session.add(convo)
    db_session.commit()
    db_session.refresh(convo)
    return convo


async def test_reassigning_tells_the_new_owner(
    client, headers_for, db_session, workspace, owner, member, recorded
):
    convo = _thread(db_session, workspace)

    response = await client.post(
        f"/v1/api/inbox/conversations/{convo.id}/assign",
        json={"user_id": member.id},
        headers=headers_for(owner),
    )

    assert response.status_code == 200, response.text
    assert len(recorded) == 1, recorded
    call = recorded[0]
    assert call["user_ids"] == [member.id]
    assert call["kind"] == "conversation_assigned"
    assert call["tenant_id"] == workspace.id
    assert str(convo.id) in call["link"]
    assert "+919000000401" in call["title"]
    # A hand reassignment reads as one, not as new work nobody chose.
    assert not call["title"].startswith("New conversation")


async def test_saving_the_same_owner_again_tells_nobody(
    client, headers_for, db_session, workspace, owner, member, recorded
):
    convo = _thread(db_session, workspace, assignee=member.id)

    response = await client.post(
        f"/v1/api/inbox/conversations/{convo.id}/assign",
        json={"user_id": member.id},
        headers=headers_for(owner),
    )

    assert response.status_code == 200, response.text
    assert recorded == []


async def test_assigning_a_thread_to_yourself_tells_nobody(
    client, headers_for, db_session, workspace, owner, recorded
):
    convo = _thread(db_session, workspace)

    response = await client.post(
        f"/v1/api/inbox/conversations/{convo.id}/assign",
        json={"user_id": owner.id},
        headers=headers_for(owner),
    )

    assert response.status_code == 200, response.text
    assert recorded == []


async def test_the_automatic_first_message_assignment_reads_as_new_work(
    db_session, workspace, member, owner, recorded
):
    convo = ChatService(db_session).upsert_conversation(
        tenant_id=workspace.id, customer_number="+919000000777"
    )

    assert convo.assigned_user_id is not None
    assert len(recorded) == 1, recorded
    assert recorded[0]["user_ids"] == [convo.assigned_user_id]
    assert recorded[0]["title"].startswith("New conversation")
    assert "+919000000777" in recorded[0]["title"]


async def test_the_assignment_survives_a_bell_that_cannot_be_rung(
    monkeypatch, client, headers_for, db_session, workspace, owner, member
):
    def _explode(**kwargs):
        raise RuntimeError("the notification table is unreachable")

    monkeypatch.setattr("app.services.notifications.notify", _explode)
    convo = _thread(db_session, workspace)

    response = await client.post(
        f"/v1/api/inbox/conversations/{convo.id}/assign",
        json={"user_id": member.id},
        headers=headers_for(owner),
    )

    assert response.status_code == 200, response.text
    db_session.expire_all()
    stored = db_session.query(Conversation).filter(Conversation.id == convo.id).one()
    assert stored.assigned_user_id == member.id


async def test_a_viewer_is_never_assignable_and_never_told(
    client, headers_for, db_session, workspace, owner, make_workspace_user, recorded
):
    viewer = make_workspace_user(role=ROLE_VIEWER, tenant_id=workspace.id, name="Viewer")
    convo = _thread(db_session, workspace)

    response = await client.post(
        f"/v1/api/inbox/conversations/{convo.id}/assign",
        json={"user_id": viewer.id},
        headers=headers_for(owner),
    )

    assert response.status_code == 422, response.text
    assert recorded == []
