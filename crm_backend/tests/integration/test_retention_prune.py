# tests/integration/test_retention_prune.py
"""
A workspace that sets a retention window actually loses the old messages.

What has to hold: a message older than the window goes with its receipts, the
AI's suggested replies and its vector; a message inside the window stays; a
conversation is deleted only once nothing is left in it; and a workspace that
never set a window keeps everything, because null is not zero.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient

from app.models.chat import ChatMessage, Conversation
from app.models.embedding import SOURCE_CHAT_MESSAGE, Embedding
from app.models.extensions import MessageStatus, ReplySuggestion
from app.models.tenant import Tenant
from app.tasks.retention_tasks import prune_all, prune_workspace

def _vector(seed: float) -> list:
    return [seed] + [0.0] * 1535


def _message(db, tenant_id: int, number: str, body: str, when: datetime, conversation=None):
    convo = conversation or Conversation(tenant_id=tenant_id, customer_number=number)
    if conversation is None:
        db.add(convo)
        db.commit()
        db.refresh(convo)

    message = ChatMessage(
        tenant_id=tenant_id,
        conversation_id=convo.id,
        from_number=number,
        text=body,
        message_id=f"wamid.{uuid.uuid4().hex}",
        created_at=when,
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    return convo, message


def test_a_message_older_than_the_window_goes_with_its_artefacts(db_session, make_workspace_user):
    me = make_workspace_user()
    tenant = db_session.get(Tenant, me.tenant_id)
    tenant.message_retention_days = 30
    db_session.commit()

    old_when = datetime.now(timezone.utc) - timedelta(days=40)
    new_when = datetime.now(timezone.utc) - timedelta(days=1)

    old_convo, old_message = _message(db_session, me.tenant_id, "+919500000001", "old", old_when)
    new_convo, new_message = _message(db_session, me.tenant_id, "+919500000002", "new", new_when)
    # Bulk deletes expire loaded rows; keep the ids before pruning.
    old_id, old_convo_id = old_message.id, old_convo.id
    new_id, new_convo_id = new_message.id, new_convo.id
    db_session.add(MessageStatus(message_id=old_message.id, wa_status="read"))
    db_session.add(
        ReplySuggestion(message_id=old_message.id, tenant_id=me.tenant_id, suggestion="hi", rank=1)
    )
    db_session.add(
        Embedding(
            tenant_id=me.tenant_id,
            source_type=SOURCE_CHAT_MESSAGE,
            source_id=old_message.id,
            embedding=_vector(1.0),
        )
    )
    db_session.commit()

    removed = prune_workspace(db_session, tenant)
    db_session.expire_all()

    assert removed["messages"] == 1, removed
    assert removed["statuses"] == 1
    assert removed["suggestions"] == 1
    assert removed["embeddings"] == 1
    assert removed["conversations"] == 1

    assert db_session.query(ChatMessage).filter(ChatMessage.id == old_id).count() == 0
    assert db_session.query(Conversation).filter(Conversation.id == old_convo_id).count() == 0
    assert db_session.query(MessageStatus).filter(MessageStatus.message_id == old_id).count() == 0
    assert db_session.query(ReplySuggestion).filter(ReplySuggestion.message_id == old_id).count() == 0
    assert db_session.query(Embedding).filter(Embedding.source_id == old_id).count() == 0

    # The recent message and its thread stay.
    assert db_session.query(ChatMessage).filter(ChatMessage.id == new_id).count() == 1
    assert db_session.query(Conversation).filter(Conversation.id == new_convo_id).count() == 1


def test_a_thread_with_a_recent_message_survives_losing_its_old_ones(db_session, make_workspace_user):
    me = make_workspace_user()
    tenant = db_session.get(Tenant, me.tenant_id)
    tenant.message_retention_days = 30
    db_session.commit()

    convo, old_message = _message(
        db_session, me.tenant_id, "+919500000003", "old", datetime.now(timezone.utc) - timedelta(days=90)
    )
    convo_id = convo.id
    _message(
        db_session,
        me.tenant_id,
        "+919500000003",
        "recent",
        datetime.now(timezone.utc) - timedelta(days=2),
        conversation=convo,
    )

    removed = prune_workspace(db_session, tenant)
    db_session.expire_all()

    assert removed["messages"] == 1
    assert removed["conversations"] == 0, "a thread with recent messages is history, not litter"
    assert db_session.query(Conversation).filter(Conversation.id == convo_id).count() == 1


def test_a_workspace_with_no_window_keeps_everything(db_session, make_workspace_user):
    me = make_workspace_user()
    tenant = db_session.get(Tenant, me.tenant_id)
    assert tenant.message_retention_days is None

    _, message = _message(
        db_session, me.tenant_id, "+919500000004", "ancient", datetime.now(timezone.utc) - timedelta(days=900)
    )
    message_id = message.id

    removed = prune_workspace(db_session, tenant)
    db_session.expire_all()

    assert removed.get("skipped") == "no retention window"
    assert db_session.query(ChatMessage).filter(ChatMessage.id == message_id).count() == 1


def test_the_daily_task_prunes_only_the_workspaces_that_set_a_window(db_session, make_workspace_user):
    with_window = make_workspace_user(name="Window")
    without = make_workspace_user(name="No Window")

    for user in (with_window, without):
        tenant = db_session.get(Tenant, user.tenant_id)
        tenant.message_retention_days = 7 if user is with_window else None
    db_session.commit()

    old = datetime.now(timezone.utc) - timedelta(days=30)
    _, mine = _message(db_session, with_window.tenant_id, "+919500000005", "old", old)
    _, theirs = _message(db_session, without.tenant_id, "+919500000006", "old", old)
    mine_id, theirs_id = mine.id, theirs.id

    result = prune_all(db_session)
    db_session.expire_all()

    # Scoped to the workspaces this test made. The task walks every workspace
    # with a window, so a global count also picks up rows another test left
    # behind, and this assertion then fails for a reason that has nothing to do
    # with the window it is checking.
    assert [row["tenant_id"] for row in result["workspaces"] if row.get("messages")] == [
        with_window.tenant_id
    ], result
    assert result["messages_removed"] >= 1, result
    assert db_session.query(ChatMessage).filter(ChatMessage.id == mine_id).count() == 0
    assert db_session.query(ChatMessage).filter(ChatMessage.id == theirs_id).count() == 1


@pytest.mark.asyncio
async def test_the_window_is_set_through_the_workspace_settings(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()

    res = await client.patch(
        f"/v1/api/tenants/{me.tenant_id}",
        json={"message_retention_days": 90},
        headers=headers_for(me),
    )
    assert res.status_code == 200, res.text
    assert res.json()["message_retention_days"] == 90

    db_session.expire_all()
    assert db_session.get(Tenant, me.tenant_id).message_retention_days == 90

    # Zero would delete every message the moment it arrived, so it is refused.
    bad = await client.patch(
        f"/v1/api/tenants/{me.tenant_id}",
        json={"message_retention_days": 0},
        headers=headers_for(me),
    )
    assert bad.status_code == 422, bad.text


def test_activity_retention_prunes_captured_activities_and_their_vectors(db_session, make_workspace_user):
    """
    The message window covered WhatsApp only. Email, calendar and pasted notes
    were kept forever with no way to set a window.
    """
    from app.models.activity import Activity
    from app.models.embedding import SOURCE_ACTIVITY

    me = make_workspace_user()
    tenant = db_session.get(Tenant, me.tenant_id)
    tenant.activity_retention_days = 30
    db_session.commit()

    old = Activity(
        tenant_id=me.tenant_id,
        channel="email",
        direction="inbound",
        occurred_at=datetime.now(timezone.utc) - timedelta(days=90),
        body="an old email",
    )
    recent = Activity(
        tenant_id=me.tenant_id,
        channel="calendar",
        direction="inbound",
        occurred_at=datetime.now(timezone.utc) - timedelta(days=2),
        body="a meeting this week",
    )
    db_session.add_all([old, recent])
    db_session.commit()
    db_session.refresh(old)
    db_session.refresh(recent)
    old_id, recent_id = old.id, recent.id

    db_session.add(
        Embedding(
            tenant_id=me.tenant_id,
            source_type=SOURCE_ACTIVITY,
            source_id=old_id,
            embedding=_vector(1.0),
        )
    )
    db_session.commit()

    from app.tasks.retention_tasks import prune_activities

    removed = prune_activities(db_session, tenant)
    db_session.expire_all()

    assert removed["activities"] == 1, removed
    assert removed["embeddings"] == 1
    assert db_session.query(Activity).filter(Activity.id == old_id).count() == 0
    assert db_session.query(Embedding).filter(Embedding.source_id == old_id).count() == 0
    assert db_session.query(Activity).filter(Activity.id == recent_id).count() == 1


def test_activity_retention_is_off_unless_a_workspace_sets_it(db_session, make_workspace_user):
    from app.models.activity import Activity

    me = make_workspace_user()
    tenant = db_session.get(Tenant, me.tenant_id)
    assert tenant.activity_retention_days is None

    ancient = Activity(
        tenant_id=me.tenant_id,
        channel="note",
        direction="inbound",
        occurred_at=datetime.now(timezone.utc) - timedelta(days=900),
        body="an old note",
    )
    db_session.add(ancient)
    db_session.commit()
    db_session.refresh(ancient)
    ancient_id = ancient.id

    from app.tasks.retention_tasks import prune_activities

    removed = prune_activities(db_session, tenant)

    assert removed.get("skipped") == "no activity window"
    assert db_session.query(Activity).filter(Activity.id == ancient_id).count() == 1


@pytest.mark.asyncio
async def test_the_activity_window_is_set_through_the_workspace_settings(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()

    res = await client.patch(
        f"/v1/api/tenants/{me.tenant_id}",
        json={"activity_retention_days": 180},
        headers=headers_for(me),
    )
    assert res.status_code == 200, res.text
    assert res.json()["activity_retention_days"] == 180
