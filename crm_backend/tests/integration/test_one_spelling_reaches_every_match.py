# tests/integration/test_one_spelling_reaches_every_match.py
"""
One number, one spelling - at every place that matches on it.

Canonicalising at the door is only half the fix. The other half is that every
place which asks "is this the same person?" asks it the same way: the follow-up
queue, consent, the activity linker, the import's duplicate check, the
assistant's labels and the retrieval fallback each compared phone strings their
own way, and two of them compared a stored value with a raw one.

Each test here writes the row the way the product wrote it before the fix - a
number stored in some other spelling - and asserts the match still lands on the
person. All of them fail on the code before it, because the query asked for one
spelling and the row held another.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.models.chat import ChatMessage, Conversation
from app.models.crm import Contact
from app.services import followup_queue
from app.services.activity_service import ActivityService
from app.services.consent_service import ConsentService
from app.services.import_service import review
from app.services.erasure_service import ErasureService
from app.services.retrieval_service import RetrievalService

#: The number the person actually has, and the shape the old webhook stored.
CANONICAL = "+919600000001"
LEGACY = "09600000001"


def _workspace(db_session):
    from app.core.roles import seed_workspace_roles
    from app.models.tenant import Tenant

    tenant = Tenant(name=f"Spellings {uuid.uuid4().hex[:6]}", currency="INR")
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    seed_workspace_roles(db_session, tenant.id)
    return tenant


def _contact(db_session, tenant_id, phone=CANONICAL, name="Priya Sharma"):
    contact = Contact(tenant_id=tenant_id, name=name, phone=phone)
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    return contact


def _thread(db_session, tenant_id, number, when, text="where is my order"):
    convo = Conversation(tenant_id=tenant_id, customer_number=number, last_message_at=when)
    db_session.add(convo)
    db_session.commit()
    db_session.refresh(convo)
    message = ChatMessage(
        tenant_id=tenant_id,
        conversation_id=convo.id,
        from_number=number,
        text=text,
        message_type="text",
        created_at=when,
    )
    db_session.add(message)
    db_session.commit()
    return convo, message


def test_the_queue_finds_the_contact_whatever_spelling_the_thread_holds(db_session):
    """
    A thread stored with the trunk zero still belongs to the customer.

    The queue matched the contact by stripping the number to digits, which made
    "+91..." and "91..." agree and left "09600000001" as a stranger - so the row
    showed a thread with no name against it and no invoice to chase.
    """
    tenant = _workspace(db_session)
    contact = _contact(db_session, tenant.id)
    now = datetime.now(timezone.utc)
    _thread(db_session, tenant.id, LEGACY, now - timedelta(days=3))

    queue = followup_queue.build(db_session, tenant.id, now=now, include_money=False)

    rows = queue[followup_queue.KIND_NEEDS_REPLY]
    assert [row.contact_id for row in rows] == [contact.id]


def test_consent_finds_the_contact_the_workspace_already_holds(db_session):
    """
    A consent check on the number as it arrives finds the stored contact.

    This is the check that decides whether a campaign may message somebody: a
    miss here is not a cosmetic one, it is either a message sent without consent
    or a customer told they never gave it.
    """
    tenant = _workspace(db_session)
    contact = _contact(db_session, tenant.id, phone="919600000001")  # stored pre-fix
    service = ConsentService(db_session)

    assert service.find_contact(tenant.id, LEGACY).id == contact.id
    assert service.find_contact(tenant.id, CANONICAL).id == contact.id

    by_number = service.contacts_by_number(tenant.id, [LEGACY, CANONICAL])
    assert {row.id for row in by_number.values() if row is not None} == {contact.id}


def test_an_activity_from_another_spelling_lands_on_the_contact(db_session):
    """An inbound SMS from the same person links to them, not to nobody."""
    tenant = _workspace(db_session)
    contact = _contact(db_session, tenant.id)

    activity, created = ActivityService(db_session).capture(
        tenant.id,
        "whatsapp",
        "is my order ready",
        participants=[{"role": "from", "phone": LEGACY}],
    )

    assert created is True
    assert activity.contact_id == contact.id


def test_import_sees_the_contact_it_already_has(db_session):
    """
    A file row written the other way is a duplicate, not a second customer.

    Importing the same person twice splits their deals, invoices and history
    across two records, which is the same failure as the two threads and harder
    to notice because the file looked clean.
    """
    tenant = _workspace(db_session)
    contact = _contact(db_session, tenant.id)

    decisions = review(
        db_session, tenant.id, "contacts", [{"name": "Priya Sharma", "phone": LEGACY}]
    )

    assert decisions[0]["action"] == "duplicate"
    assert decisions[0]["matched_id"] == contact.id


def test_the_assistant_names_the_customer_behind_another_spelling(db_session):
    """
    The assistant's "who was this with" column compares the same way.

    It compared the sender with the contact's number by deleting spaces and
    nothing else, so a number stored with the country code and a plus did not
    match the same number sent bare, and the panel showed a raw number where it
    should have shown a name.
    """
    from app.services.ai_tools import _sender_name

    tenant = _workspace(db_session)
    contact = _contact(db_session, tenant.id)
    activity, _ = ActivityService(db_session).capture(
        tenant.id,
        "whatsapp",
        "hello",
        participants=[
            # WhatsApp sends the sender bare, without the plus; the old
            # comparison deleted spaces and nothing else, so this was a miss.
            {"role": "from", "address": "919600000001", "phone": "09600000001"}
        ],
    )

    assert _sender_name(db_session, tenant.id, contact, activity) == contact.name


def test_the_fallback_search_finds_the_thread_stored_another_way(db_session):
    """
    Searching a customer's history finds their messages under any spelling.

    The fallback joins the conversation on the contact's number; a thread stored
    differently was invisible, so a workspace searching its own records was told
    the customer had never written.
    """
    tenant = _workspace(db_session)
    contact = _contact(db_session, tenant.id)
    now = datetime.now(timezone.utc)
    _thread(db_session, tenant.id, LEGACY, now - timedelta(days=1), text="where is my order")

    rows = RetrievalService(db_session)._text_search(tenant.id, "order", contact.id, 5)

    assert any("where is my order" in row[3] for row in rows), rows


def test_an_erasure_finds_every_spelling_the_messages_arrived_in(db_session):
    """
    The guarantee the whole fix exists for.

    A customer's messages arrived over months in three shapes, because the door
    used to store what was typed. An erasure that searched one shape found one
    conversation, deleted it, and reported success - while the rest of that
    person's history stayed. It now searches every shape the canonicaliser can
    produce, which is the same family the door writes.
    """
    tenant = _workspace(db_session)
    contact = _contact(db_session, tenant.id)
    now = datetime.now(timezone.utc)

    _thread(db_session, tenant.id, "+919600000001", now - timedelta(days=9), text="first")
    _thread(db_session, tenant.id, "09600000001", now - timedelta(days=6), text="second")
    _thread(db_session, tenant.id, "+09600000001", now - timedelta(days=3), text="third")

    result = ErasureService(db_session).erase_customer(tenant.id, contact.id)

    assert result.messages == 3, result.as_dict()
    assert result.conversations == 3, result.as_dict()
    left = db_session.execute(
        text("SELECT customer_number FROM conversations WHERE tenant_id = :t"),
        {"t": tenant.id},
    ).fetchall()
    assert left == []
    left_messages = db_session.execute(
        text("SELECT from_number FROM chat_messages WHERE tenant_id = :t"),
        {"t": tenant.id},
    ).fetchall()
    assert left_messages == []
