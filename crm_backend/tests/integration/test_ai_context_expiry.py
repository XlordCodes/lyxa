# tests/integration/test_ai_context_expiry.py
"""
The assistant's memory of a conversation expires; the audit of it does not.

What has to hold: a conversation in use keeps its context, an idle one stops
being able to answer "and last month?" about somebody's records, the audit half
of every row survives so an answer can still be traced, and a workspace that
never set a window gets 24 hours rather than forever.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.models.ai_call import AiCall
from app.models.tenant import Tenant
from app.services.ai_context import load_turns
from app.services.ai_query_service import _record
from app.tasks.retention_tasks import expire_ai_context

def _call(db, tenant_id, user_id, conversation_id, question, expires_in_hours: float):
    row = AiCall(
        tenant_id=tenant_id,
        user_id=user_id,
        conversation_id=conversation_id,
        question=question,
        function_name="list_deals",
        arguments={"stage": "won"},
        row_count=3,
        outcome="answered",
        model="test-model",
        latency_ms=42,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=expires_in_hours),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def test_a_workspace_gets_a_24_hour_window_by_default(db_session, make_workspace_user):
    me = make_workspace_user()
    db_session.expire_all()
    assert db_session.get(Tenant, me.tenant_id).ai_context_ttl_hours == 24


def test_a_written_call_carries_the_workspace_window(db_session, make_workspace_user):
    me = make_workspace_user()
    tenant = db_session.get(Tenant, me.tenant_id)
    tenant.ai_context_ttl_hours = 6
    db_session.commit()

    before = datetime.now(timezone.utc)
    _record(
        db_session,
        tenant_id=me.tenant_id,
        user_id=me.id,
        question="which deals closed?",
        outcome="answered",
        conversation_id="conv-window",
        function_name="list_deals",
    )

    row = (
        db_session.query(AiCall)
        .filter(AiCall.conversation_id == "conv-window")
        .one()
    )
    assert row.expires_at is not None
    delta = row.expires_at - before
    assert timedelta(hours=5, minutes=55) < delta < timedelta(hours=6, minutes=5), delta


def test_asking_again_moves_the_whole_conversations_expiry(db_session, make_workspace_user):
    me = make_workspace_user()
    first = _call(db_session, me.tenant_id, me.id, "conv-extend", "first question", expires_in_hours=0.5)
    first_expiry = first.expires_at

    _record(
        db_session,
        tenant_id=me.tenant_id,
        user_id=me.id,
        question="and last month?",
        outcome="answered",
        conversation_id="conv-extend",
        function_name="list_deals",
    )

    db_session.expire_all()
    rows = (
        db_session.query(AiCall)
        .filter(AiCall.conversation_id == "conv-extend")
        .order_by(AiCall.id)
        .all()
    )
    assert len(rows) == 2
    assert rows[0].expires_at > first_expiry, "the earlier turn must move with the conversation"
    assert rows[0].expires_at == rows[1].expires_at


def test_expiry_clears_the_personal_half_and_keeps_the_audit(db_session, make_workspace_user):
    me = make_workspace_user()
    row = _call(db_session, me.tenant_id, me.id, "conv-expire", "what did Priya buy?", expires_in_hours=-1)
    row_id = row.id

    result = expire_ai_context(db_session)
    db_session.expire_all()

    cleared = db_session.get(AiCall, row_id)
    assert result["rows_cleared"] >= 1
    assert cleared.question is None, "the question text is personal and must go"
    assert cleared.arguments is None, "the arguments name records and must go"
    assert cleared.error is None
    assert cleared.personal_expired_at is not None

    # The audit half stays, so the answer is still traceable.
    assert cleared.tenant_id == me.tenant_id
    assert cleared.user_id == me.id
    assert cleared.function_name == "list_deals"
    assert cleared.row_count == 3
    assert cleared.outcome == "answered"
    assert cleared.latency_ms == 42
    assert cleared.expires_at is not None


def test_expiry_leaves_a_conversation_still_in_use_alone(db_session, make_workspace_user):
    me = make_workspace_user()
    fresh = _call(db_session, me.tenant_id, me.id, "conv-fresh", "still talking", expires_in_hours=12)
    fresh_id = fresh.id

    expire_ai_context(db_session)
    db_session.expire_all()

    assert db_session.get(AiCall, fresh_id).question == "still talking"


def test_expiry_runs_once_and_then_finds_nothing(db_session, make_workspace_user):
    me = make_workspace_user()
    _call(db_session, me.tenant_id, me.id, "conv-twice", "old question", expires_in_hours=-1)

    first = expire_ai_context(db_session)
    second = expire_ai_context(db_session)

    assert first["rows_cleared"] >= 1
    assert second["rows_cleared"] == 0, "a second pass must not rewrite personal_expired_at"


def test_expired_turns_are_not_read_back_as_context(db_session, make_workspace_user):
    me = make_workspace_user()
    _call(db_session, me.tenant_id, me.id, "conv-read", "expired question", expires_in_hours=-1)
    live = _call(db_session, me.tenant_id, me.id, "conv-read", "live question", expires_in_hours=4)

    turns = load_turns(
        db_session, tenant_id=me.tenant_id, user_id=me.id, conversation_id="conv-read"
    )

    assert [t.question for t in turns] == ["live question"], (
        "expired context must not be readable even before the prune runs"
    )
    assert live.question == "live question"


@pytest.mark.asyncio
async def test_the_window_is_set_through_the_workspace_settings(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()

    res = await client.patch(
        f"/v1/api/tenants/{me.tenant_id}",
        json={"ai_context_ttl_hours": 72},
        headers=headers_for(me),
    )
    assert res.status_code == 200, res.text
    assert res.json()["ai_context_ttl_hours"] == 72

    db_session.expire_all()
    assert db_session.get(Tenant, me.tenant_id).ai_context_ttl_hours == 72

    bad = await client.patch(
        f"/v1/api/tenants/{me.tenant_id}",
        json={"ai_context_ttl_hours": 0},
        headers=headers_for(me),
    )
    assert bad.status_code == 422, bad.text
