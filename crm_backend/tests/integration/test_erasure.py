# tests/integration/test_erasure.py
"""
Erasing one customer's messages, and only theirs.

A tenant's customers have erasure rights under India's DPDP Act. What has to
hold: the erasure removes every message artefact for that customer in that
workspace, leaves every other customer and every other workspace untouched,
needs an admin, and leaves a record that it happened. A retry finds nothing and
says so rather than failing.
"""

import uuid
from datetime import datetime, timezone

import pytest
from tests.conftest import confirmed
from httpx import AsyncClient

from app.models.ai_call import AiCall
from app.models.audit import AuditLog
from app.models.bulk import BulkJob, BulkMessage
from app.models.chat import ChatMessage, Conversation, Message
from app.models.crm import Contact
from app.models.embedding import SOURCE_CHAT_MESSAGE, Embedding
from app.models.extensions import MessageStatus, ReplySuggestion

pytestmark = pytest.mark.asyncio


def _vector(seed: float) -> list:
    return [seed] + [0.0] * 1535


def _customer(db, user, name: str, phone: str):
    contact = Contact(tenant_id=user.tenant_id, name=name, phone=phone, owner_id=user.id)
    db.add(contact)
    db.commit()
    db.refresh(contact)

    convo = Conversation(tenant_id=user.tenant_id, customer_number=phone)
    db.add(convo)
    db.commit()
    db.refresh(convo)

    messages = []
    for index, body in enumerate(["do you ship to Pune?", "and to Chennai?"]):
        message = ChatMessage(
            tenant_id=user.tenant_id,
            conversation_id=convo.id,
            from_number=phone,
            text=body,
            message_id=f"wamid.{uuid.uuid4().hex}",
            created_at=datetime.now(timezone.utc),
        )
        db.add(message)
        db.commit()
        db.refresh(message)
        messages.append(message)

    db.add(MessageStatus(message_id=messages[0].id, wa_status="delivered"))
    db.add(
        ReplySuggestion(
            message_id=messages[0].id, tenant_id=user.tenant_id, suggestion="Yes, Tuesday.", rank=1
        )
    )
    db.add(
        Embedding(
            tenant_id=user.tenant_id,
            source_type=SOURCE_CHAT_MESSAGE,
            source_id=messages[0].id,
            embedding=_vector(1.0),
        )
    )
    job = BulkJob(tenant_id=user.tenant_id, template_name="stock_update")
    db.add(job)
    db.commit()
    db.refresh(job)
    db.add(BulkMessage(job_id=job.id, tenant_id=job.tenant_id, to_number=phone, status="issued"))
    db.add(
        Message(
            tenant_id=user.tenant_id,
            message_id=f"legacy.{uuid.uuid4().hex}",
            from_number=phone,
            text="legacy row",
            contact_id=contact.id,
        )
    )
    db.commit()
    return contact, convo, messages


async def test_erasing_a_customer_removes_their_messages_and_nobody_elses(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    target, convo, messages = _customer(db_session, me, "Erase Me", "+919400000001")
    keep, keep_convo, keep_messages = _customer(db_session, me, "Keep Me", "+919400000002")
    # Bulk deletes expire the loaded rows; keep the ids before the request.
    target_message_id = messages[0].id
    convo_id = convo.id
    keep_convo_id = keep_convo.id
    keep_message_id = keep_messages[0].id
    target_id = target.id

    res = await client.delete(f"/v1/api/privacy/customers/{target.id}", headers=confirmed(headers_for(me)))
    assert res.status_code == 200, res.text
    removed = res.json()["removed"]
    assert removed["messages"] == 2, removed
    assert removed["conversations"] == 1, removed
    assert removed["statuses"] == 1, removed
    assert removed["suggestions"] == 1, removed
    assert removed["embeddings"] == 1, removed
    assert removed["bulk_messages"] == 1, removed
    assert removed["legacy_messages"] == 1, removed

    db_session.expire_all()
    assert db_session.query(ChatMessage).filter(ChatMessage.conversation_id == convo_id).count() == 0
    assert db_session.query(Conversation).filter(Conversation.id == convo_id).count() == 0
    assert db_session.query(MessageStatus).filter(MessageStatus.message_id == target_message_id).count() == 0
    assert db_session.query(ReplySuggestion).filter(ReplySuggestion.message_id == target_message_id).count() == 0
    assert db_session.query(Embedding).filter(Embedding.source_id == target_message_id).count() == 0
    assert db_session.query(BulkMessage).filter(BulkMessage.to_number == "+919400000001").count() == 0
    assert db_session.query(Message).filter(Message.contact_id == target_id).count() == 0

    # The other customer in the same workspace is untouched.
    assert db_session.query(ChatMessage).filter(ChatMessage.conversation_id == keep_convo_id).count() == 2
    assert db_session.query(Conversation).filter(Conversation.id == keep_convo_id).count() == 1
    assert db_session.query(MessageStatus).filter(MessageStatus.message_id == keep_message_id).count() == 1

    # The contact record itself stays: erasing messages is not deleting a contact.
    assert db_session.query(Contact).filter(Contact.id == target_id).count() == 1


async def test_the_erasure_is_recorded_in_the_audit_log(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    target, _, _ = _customer(db_session, me, "Logged", "+919400000003")

    res = await client.delete(f"/v1/api/privacy/customers/{target.id}", headers=confirmed(headers_for(me)))
    assert res.status_code == 200, res.text

    db_session.expire_all()
    log = (
        db_session.query(AuditLog)
        .filter(
            AuditLog.tenant_id == me.tenant_id,
            AuditLog.entity == "Contact",
            AuditLog.entity_id == target.id,
            AuditLog.action == "erase_messages",
        )
        .first()
    )
    assert log is not None, "an erasure with no audit row cannot be shown to anyone"
    assert log.meta["removed"]["messages"] == 2
    assert log.meta["removed"]["suggestions"] == 1


async def test_erasing_twice_refuses_the_second_time_and_names_the_number(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    A second erasure is a refusal, not a quiet success.

    "Nothing was left to erase" made an already-erased customer and a search
    that never found anything look the same, and only one of those is safe to
    tell somebody whose data may still be here. The sentence names the number it
    searched so the person can see what was looked for.
    """
    me = make_workspace_user()
    target, _, _ = _customer(db_session, me, "Twice", "+919400000004")

    first = await client.delete(f"/v1/api/privacy/customers/{target.id}", headers=confirmed(headers_for(me)))
    second = await client.delete(f"/v1/api/privacy/customers/{target.id}", headers=confirmed(headers_for(me)))

    assert first.status_code == 200, first.text
    assert second.status_code == 409, second.text
    assert "+919400000004" in second.text
    assert "Nothing was erased" in second.text


async def test_a_customer_with_no_number_is_refused_for_that_reason(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    No number on the record is a different sentence from no messages on the
    number. The search is by number; without one there is nothing to search, and
    saying "nothing was left to erase" would blame the data for a missing field.
    """
    me = make_workspace_user()
    target = Contact(tenant_id=me.tenant_id, name="No Number", phone=None, owner_id=me.id)
    db_session.add(target)
    db_session.commit()
    db_session.refresh(target)

    res = await client.delete(f"/v1/api/privacy/customers/{target.id}", headers=confirmed(headers_for(me)))

    assert res.status_code == 409, res.text
    assert "no phone number" in res.text
    assert "add that number" in res.text


async def test_tasks_written_from_the_conversation_go_with_it_and_are_counted(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    A task about a conversation that no longer exists is a dead end with a name
    on it, so it is deleted with the conversation - and the answer says how many,
    because the dialog has to disclose it.
    """
    from app.models.task import Task

    me = make_workspace_user()
    target, convo, _ = _customer(db_session, me, "Tasked", "+919400000007")
    conversation_id = convo.id
    for title in ("call them back", "send the price list"):
        db_session.add(
            Task(
                tenant_id=me.tenant_id,
                owner_id=me.id,
                title=title,
                conversation_id=conversation_id,
                status="open",
            )
        )
    db_session.commit()

    res = await client.delete(f"/v1/api/privacy/customers/{target.id}", headers=confirmed(headers_for(me)))

    assert res.status_code == 200, res.text
    assert res.json()["removed"]["tasks"] == 2, res.text
    db_session.expire_all()
    assert db_session.query(Task).filter(Task.conversation_id == conversation_id).count() == 0


async def test_the_answer_names_the_parts_it_erased(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """The counts the dialog reads are per table, so the sentence can name them."""
    me = make_workspace_user()
    target, _, _ = _customer(db_session, me, "Counted", "+919400000008")

    res = await client.delete(f"/v1/api/privacy/customers/{target.id}", headers=confirmed(headers_for(me)))

    assert res.status_code == 200, res.text
    removed = res.json()["removed"]
    assert removed["messages"] == 2
    assert removed["conversations"] == 1
    assert removed["suggestions"] == 1
    assert removed["numbers"] and "+919400000008" in removed["numbers"]


async def test_a_member_cannot_erase(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    from app.core.roles import ROLE_MEMBER

    me = make_workspace_user()
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=me.tenant_id, name="Member")
    target, _, _ = _customer(db_session, me, "Protected", "+919400000005")

    res = await client.delete(f"/v1/api/privacy/customers/{target.id}", headers=confirmed(headers_for(member)))
    assert res.status_code == 403, res.text

    db_session.expire_all()
    assert db_session.query(ChatMessage).filter(ChatMessage.from_number == "+919400000005").count() == 2


async def test_another_workspaces_customer_is_not_found(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    mine = make_workspace_user()
    theirs = make_workspace_user(name="Other")
    their_customer, _, _ = _customer(db_session, theirs, "Theirs", "+919400000006")

    res = await client.delete(f"/v1/api/privacy/customers/{their_customer.id}", headers=confirmed(headers_for(mine)))
    assert res.status_code == 404, res.text

    db_session.expire_all()
    assert db_session.query(ChatMessage).filter(ChatMessage.tenant_id == theirs.tenant_id).count() == 2


async def test_deleting_one_message_takes_its_vector_with_it(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The vector has no foreign key to the message, so nothing cascaded.

    A deleted message used to leave its embedding behind: unreachable from the
    message, still rankable by search.
    """
    me = make_workspace_user()
    contact, convo, messages = _customer(db_session, me, "One Message", "+919400000007")
    message_id = messages[0].id

    assert (
        db_session.query(Embedding)
        .filter(Embedding.source_id == message_id, Embedding.source_type == SOURCE_CHAT_MESSAGE)
        .count()
        == 1
    )

    res = await client.delete(f"/v1/api/messages/{message_id}", headers=headers_for(me))
    assert res.status_code == 200, res.text

    db_session.expire_all()
    assert db_session.query(ChatMessage).filter(ChatMessage.id == message_id).count() == 0
    assert (
        db_session.query(Embedding).filter(Embedding.source_id == message_id).count() == 0
    ), "the vector outlived the message it was built from"


async def test_a_successful_erasure_leaves_the_audit_row_it_promises(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The trail is the evidence the erasure ran.

    The route wrote the audit row after the service had committed, and nothing
    committed after it, so the row was rolled back: a workspace that had erased a
    customer's history had no record that it had. This reads the row back from
    the database rather than trusting the response.
    """
    me = make_workspace_user()
    target, _, _ = _customer(db_session, me, "Audited", "+919400000009")

    res = await client.delete(f"/v1/api/privacy/customers/{target.id}", headers=confirmed(headers_for(me)))
    assert res.status_code == 200, res.text

    db_session.expire_all()
    rows = (
        db_session.query(AuditLog)
        .filter(
            AuditLog.tenant_id == me.tenant_id,
            AuditLog.entity == "Contact",
            AuditLog.entity_id == target.id,
            AuditLog.action == "erase_messages",
        )
        .all()
    )
    assert len(rows) == 1, [row.action for row in rows]
    assert rows[0].meta["phone_searched"] == "+919400000009"
    assert rows[0].meta["removed"]["messages"] == 2


async def test_a_refused_erasure_writes_no_audit_row(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """A refusal leaves the workspace exactly as it was, including the trail."""
    me = make_workspace_user()
    target, _, _ = _customer(db_session, me, "No Trace", "+919400000010")
    first = await client.delete(f"/v1/api/privacy/customers/{target.id}", headers=confirmed(headers_for(me)))
    assert first.status_code == 200

    before = db_session.query(AuditLog).filter(AuditLog.tenant_id == me.tenant_id).count()
    second = await client.delete(f"/v1/api/privacy/customers/{target.id}", headers=confirmed(headers_for(me)))
    assert second.status_code == 409, second.text

    db_session.expire_all()
    after = db_session.query(AuditLog).filter(AuditLog.tenant_id == me.tenant_id).count()
    assert after == before, "a refused erasure wrote an audit row"

async def test_erasing_a_customer_clears_the_assistant_questions_that_named_them(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The class: an erasure that leaves the person's words in another table.

    The assistant panel answers questions about the workspace's own records, so
    "what did this number last ask about" puts the customer's number in the
    question that was typed and in the arguments the model asked for. Those rows
    were never erased: the messages went and the question that quoted them
    stayed, in a table the same workspace can read back. The personal half goes
    with the erasure now, and the audit half stays, because that is the half
    that makes an answer traceable and it names no customer.
    """
    me = make_workspace_user()
    target, convo, messages = _customer(db_session, me, "Erase Me", "+919400000005")
    target_id = target.id

    by_question = AiCall(
        tenant_id=me.tenant_id,
        user_id=me.id,
        question="what did +919400000005 last ask about?",
        function_name="search_messages",
        arguments={"phone": "+919400000005"},
        row_count=2,
        outcome="answered",
        model="test-model",
        latency_ms=120,
        cost_paise=7,
        error="upstream said 500",
    )
    # The same number without the country code, which is how a person types it.
    by_arguments = AiCall(
        tenant_id=me.tenant_id,
        user_id=me.id,
        question="show the last order",
        function_name="orders_for_customer",
        arguments={"number": "9400000005"},
        row_count=1,
        outcome="answered",
    )
    somebody_else = AiCall(
        tenant_id=me.tenant_id,
        user_id=me.id,
        question="what did +919400000077 ask about?",
        function_name="search_messages",
        arguments={"phone": "+919400000077"},
        row_count=0,
        outcome="empty",
    )
    db_session.add_all([by_question, by_arguments, somebody_else])
    db_session.commit()

    res = await client.delete(
        f"/v1/api/privacy/customers/{target_id}", headers=confirmed(headers_for(me))
    )
    assert res.status_code == 200, res.text
    assert res.json()["removed"]["ai_calls"] == 2, res.json()["removed"]

    for row in (by_question, by_arguments):
        db_session.refresh(row)
        assert row.question is None, "the question outlived the customer it named"
        assert row.arguments is None, "the arguments outlived the customer they named"
        assert row.error is None
        assert row.personal_expired_at is not None
        # The audit half is untouched: it is what makes the answer traceable.
        assert row.function_name is not None
        assert row.outcome == "answered"
        assert row.row_count is not None

    db_session.refresh(somebody_else)
    assert somebody_else.question == "what did +919400000077 ask about?"
    assert somebody_else.arguments == {"phone": "+919400000077"}
    assert somebody_else.personal_expired_at is None
