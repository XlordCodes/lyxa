# tests/integration/test_conversation_assignment.py
"""
Conversation assignment: round-robin, the unassigned filter, reassignment, and
who may be given a thread.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.core.roles import ROLE_MEMBER, ROLE_VIEWER
from app.models.chat import Conversation
from app.services.chat_service import ChatService

pytestmark = pytest.mark.asyncio


@pytest.fixture
def workspace(test_workspace):
    tenant, _roles = test_workspace
    return tenant


@pytest.fixture
def owner(make_workspace_user, workspace):
    from app.core.roles import ROLE_ADMIN

    return make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Owner")


def test_new_conversations_go_round_robin(
    db_session, workspace, make_workspace_user
):
    """Three members, four new customers: each lands on the least loaded one."""
    first = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="First")
    second = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Second")
    third = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Third")

    service = ChatService(db_session)
    assigned = []
    for index in range(4):
        convo = service.upsert_conversation(
            tenant_id=workspace.id, customer_number=f"+9190000002{index:02d}"
        )
        assigned.append(convo.assigned_user_id)

    assert assigned == [first.id, second.id, third.id, first.id], assigned
    assert len({first.id, second.id, third.id}) == 3


def test_a_viewer_is_never_picked(db_session, workspace, make_workspace_user):
    """A viewer cannot answer, so no new thread lands on one."""
    viewer = make_workspace_user(role=ROLE_VIEWER, tenant_id=workspace.id, name="Viewer")
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Member")

    convo = ChatService(db_session).upsert_conversation(
        tenant_id=workspace.id, customer_number="+919000000299"
    )

    assert convo.assigned_user_id == member.id
    assert convo.assigned_user_id != viewer.id


async def test_reassign_and_the_unassigned_filter(
    client, headers_for, make_workspace_user, workspace, owner, db_session
):
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Member")
    convo = Conversation(
        tenant_id=workspace.id,
        customer_number="+919000000301",
        last_message_at=datetime.now(timezone.utc),
    )
    db_session.add(convo)
    db_session.commit()

    unassigned = await client.get(
        "/v1/api/inbox/conversations?assigned=unassigned", headers=headers_for(member)
    )
    assert unassigned.status_code == 200, unassigned.text
    assert any(row["id"] == convo.id for row in unassigned.json())

    given = await client.post(
        f"/v1/api/inbox/conversations/{convo.id}/assign",
        json={"user_id": member.id},
        headers=headers_for(member),
    )
    assert given.status_code == 200, given.text
    assert given.json()["assigned_user_id"] == member.id

    mine = await client.get(
        "/v1/api/inbox/conversations?assigned=me", headers=headers_for(member)
    )
    assert any(row["id"] == convo.id for row in mine.json())
    still_unassigned = await client.get(
        "/v1/api/inbox/conversations?assigned=unassigned", headers=headers_for(member)
    )
    assert all(row["id"] != convo.id for row in still_unassigned.json())

    cleared = await client.post(
        f"/v1/api/inbox/conversations/{convo.id}/assign",
        json={"user_id": None},
        headers=headers_for(member),
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["assigned_user_id"] is None


async def test_a_viewer_cannot_be_assigned(
    client, headers_for, make_workspace_user, workspace, owner, db_session
):
    viewer = make_workspace_user(role=ROLE_VIEWER, tenant_id=workspace.id, name="Viewer")
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Member")
    convo = Conversation(tenant_id=workspace.id, customer_number="+919000000302")
    db_session.add(convo)
    db_session.commit()

    refused = await client.post(
        f"/v1/api/inbox/conversations/{convo.id}/assign",
        json={"user_id": viewer.id},
        headers=headers_for(member),
    )
    assert refused.status_code == 422, refused.text

    db_session.expire_all()
    assert db_session.query(Conversation).filter_by(id=convo.id).one().assigned_user_id is None

    as_viewer = await client.post(
        f"/v1/api/inbox/conversations/{convo.id}/assign",
        json={"user_id": member.id},
        headers=headers_for(viewer),
    )
    assert as_viewer.status_code == 403, as_viewer.text


async def test_assigning_a_missing_thread_is_404(
    client, headers_for, make_workspace_user, workspace
):
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Member")
    missing = await client.post(
        "/v1/api/inbox/conversations/99999999/assign",
        json={"user_id": member.id},
        headers=headers_for(member),
    )
    assert missing.status_code == 404, missing.text
